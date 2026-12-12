/* Wide screen (1024x600) support for [ESL]Syw2plus.exe.
 *
 * The launcher switches the display mode to 1024x600 before the game starts (src/WideScreen.cs).
 * The game then lays out its UI from the screen size, but a battle still shows only 832x512 of the
 * map (the rest is meant to be under the 800 px command panel) and the panel stays at the left.
 * Once the main menu is up (before any battle) this file changes three things:
 *
 * 1. Terrain. It is cached in a fixed 832x512 buffer (0xBA3D30, blocks of 64x32 px with dirty flags
 *    at 0x105796C, flags[column*16+row]). The buffer moves to a 1024x608 block and the flags to a
 *    table with 32 rows a column, the clip becomes 1024x600, and the tile loops around the camera
 *    reach 4 tiles further down so the bottom corners are filled. The view rectangle gets top -88 /
 *    bottom 599: its centre, which is where the camera tile is drawn, stays at y 256 as before. The
 *    cache's incremental scroll (hard-coded for 832) is skipped: when the camera moves a tile, the
 *    whole view is marked dirty and redrawn.
 * 2. Command panel. Everything belonging to it is drawn by a few consecutive calls. Before them the
 *    finished map picture is slid left by HUD_X, the calls draw at their usual coordinates, and then
 *    the picture is slid back, so the panel ends up HUD_X to the right, over the map.
 * 3. Mouse. The panel's hit tests read the mouse x from hudMouseX (= mouse x - HUD_X; -1 to the right of it).
 *
 * All of this only changes drawing and local input; the game state is untouched (replays stay in
 * sync). Every site is checked against the expected bytes first; on any mismatch nothing is changed. */
#include <stdio.h>
#include <string.h>
#include "esl_hook.h"

#define GFX           0x00E5BF18u
#define SCREEN_W      (GFX+4)
#define SCREEN_H      (GFX+8)
#define GFX_PITCH     (GFX+0x10)
#define GFX_BITS      (GFX+0x1514)
#define VIEW_TOP      0x00B3AC84u   /* battle view rectangle */
#define VIEW_RIGHT    0x00B3AC88u
#define VIEW_BOTTOM   0x00B3AC8Cu
#define MOUSE_X       0x004ED814u
#define BACK_SURFACE  0x0104FB2Cu
#define OLD_BUFFER    0x00BA3D30u
#define OLD_FLAGS     0x0105796Cu
#define WIDE_W        1024
#define WIDE_H        600
#define BUF_H         608
#define ROWS          19            /* 600/32, rounded up */
#define REACH         0x14          /* tiles drawn past the camera tile (was 0x10) */
#define HUD_W         800
#define HUD_X         ((WIDE_W-HUD_W)/2)

#define FN_LOCK       0x00464EC0u   /* (surface) ret 4, 1 = locked */
#define FN_UNLOCK     0x00465080u   /* (surface) ret 4 */
#define SITE_PANEL    0x0041C299u   /* first panel call: background and minimap follow */
#define FN_PANEL      0x0041C5C0u
#define SITE_WEATHER  0x0041C311u   /* last call of the group */
#define FN_WEATHER    0x004B3780u
#define SITE_HINT     0x0041C32Cu   /* name of the pointed unit, drawn on the panel's roof;
                                     * a game plugin may have hooked it, so its current target is kept */
#define SITE_MOUSE    0x0041E2C7u   /* mov word ptr [MOUSE_X],si */

typedef int (THISCALL *SurfaceCall)(void*,void*);
typedef int (THISCALL *WeatherDraw)(void*,void*);
typedef int (*PanelDraw)(void);
typedef void (*HintDraw)(void*);

typedef struct { DWORD at; BYTE len; BYTE old[7]; BYTE neu[7]; } Patch;

static BYTE flags[16*32+32];
static BYTE frame[WIDE_W*WIDE_H];
static short hudMouseX __asm__("_hudMouseX") __attribute__((used));
static int hudOpen;
static DWORD hintTarget;

static void put32(BYTE *p,DWORD v) { memcpy(p,&v,4); }

static int writeCode(DWORD at,const BYTE *b,int n) {
    DWORD old;
    if(!VirtualProtect((void*)at,n,PAGE_EXECUTE_READWRITE,&old))return 0;
    memcpy((void*)at,b,n);
    VirtualProtect((void*)at,n,old,&old);
    FlushInstructionCache(GetCurrentProcess(),(void*)at,n);
    return 1;
}

static int lockBack(void)    { return ((SurfaceCall)FN_LOCK)((void*)GFX,*(void**)BACK_SURFACE)==1; }
static void unlockBack(void) { ((SurfaceCall)FN_UNLOCK)((void*)GFX,*(void**)BACK_SURFACE); }

static void hudBegin(void) {
    hudOpen=0;
    if(!lockBack())return;
    BYTE *p=*(BYTE**)GFX_BITS; int pitch=*(int*)GFX_PITCH;
    for(int y=0;y<WIDE_H;y++,p+=pitch) {
        memcpy(frame+y*WIDE_W,p,WIDE_W);
        memcpy(p,frame+y*WIDE_W+HUD_X,HUD_W);
    }
    unlockBack(); hudOpen=1;
}

static void hudEnd(void) {
    if(!hudOpen)return;
    hudOpen=0;
    if(!lockBack())return;
    BYTE *p=*(BYTE**)GFX_BITS; int pitch=*(int*)GFX_PITCH;
    for(int y=0;y<WIDE_H;y++,p+=pitch) {
        memcpy(frame+y*WIDE_W+HUD_X,p,HUD_W);
        memcpy(p,frame+y*WIDE_W,WIDE_W);
    }
    unlockBack();
}

static int hookPanel(void) { hudBegin(); return ((PanelDraw)FN_PANEL)(); }

static int THISCALL hookWeather(void *self,void *surface) {
    int r=((WeatherDraw)FN_WEATHER)(self,surface);
    ((HintDraw)hintTarget)(surface);   /* moved here from SITE_HINT so one slide covers it too */
    hudEnd();
    return r;
}

static void hookHint(void *surface) { (void)surface; }

/* Replaces "mov [MOUSE_X],si"; the flags of the compare before it are still needed after it. */
void hookMouse(void) __asm__("_hookMouse");
__asm__(".text\n_hookMouse:\n"
    "pushfl\n"
    "movw %si,0x4ED814\n"
    "pushl %eax\n"
    "movswl %si,%eax\n"
    "subl $112,%eax\n"
    "cmpl $800,%eax\n"
    "jl 1f\n"
    "orl $-1,%eax\n"      /* right of the panel: its picture goes on there but is not shown */
    "1:\n"
    "movw %ax,_hudMouseX\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n");
_Static_assert(HUD_X==112&&HUD_W==800,"hookMouse uses HUD_X and HUD_W");

void wideInstall(void) {
    if(*(DWORD*)SCREEN_W!=WIDE_W||*(DWORD*)SCREEN_H!=WIDE_H)return;
    BYTE *buf=(BYTE*)VirtualAlloc(NULL,WIDE_W*BUF_H+0x1000,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    if(!buf) { logLine("wide: no memory for the terrain buffer"); return; }
    static Patch p[128]; int n=0; DWORD bad=0;
#define PUT(a,l,o,v) do{ p[n].at=(a); p[n].len=(l); memcpy(p[n].old,(o),(l)); memcpy(p[n].neu,(v),(l)); n++; }while(0)
#define IMM(a,o,v) do{ DWORD o_=(o),v_=(v); PUT(a,4,&o_,&v_); }while(0)
#define IMM8(a,o,v) do{ BYTE o_=(o),v_=(v); PUT(a,1,&o_,&v_); }while(0)
    IMM(0x0041BF40u,OLD_BUFFER,(DWORD)buf);      /* terrain -> back buffer */
    IMM(0x0041BF45u,0x200,WIDE_H);          IMM(0x0041BF4Au,0x340,WIDE_W);
    IMM(0x0043291Cu,OLD_BUFFER,(DWORD)buf);      /* draw target for tiles */
    IMM(0x00432912u,0x200,BUF_H);           IMM(0x00432917u,0x340,WIDE_W);
    static const DWORD right[]={0x0041B516u,0x00432491u,0x0043295Au,0x00433007u,0x0041B533u,0x0043249Du};
    for(unsigned i=0;i<sizeof right/sizeof *right;i++) IMM(right[i],0x33F,WIDE_W-1);
    static const DWORD bottom[]={0x00432955u,0x00433002u,0x0041B511u,0x0041B547u};
    for(unsigned i=0;i<sizeof bottom/sizeof *bottom;i++) IMM(bottom[i],0x1FF,WIDE_H-1);
    IMM(0x0041B53Du,0,(DWORD)(512-WIDE_H));      /* 0x41B510 sets the view and the clip again for every battle */

    /* dirty flags: set/clear loops (lea eax,[edx+flags]; mov ecx,columns; add eax,stride; cmp edx,rows) */
    static const DWORD loops[][4]={{0x00432996u,0x0043299Bu,0x004329A4u,0x004329ABu},
                                   {0x00432F97u,0x00432F9Cu,0x00432FA5u,0x00432FACu},
                                   {0x00432FB5u,0x00432FBAu,0x00432FC3u,0x00432FCAu}};
    for(unsigned i=0;i<3;i++) {
        IMM(loops[i][0],OLD_FLAGS,(DWORD)flags); IMM(loops[i][1],0x0D,0x10);
        IMM8(loops[i][2],0x10,0x20);             IMM8(loops[i][3],0x10,ROWS);
    }
    /* ... and the tests before drawing a tile (shl edx,4; lea edx,[edx+eax+flags]; add edx,stride) */
    static const DWORD tests[][3]={{0x0043535Au,0x0043535Eu,0x00435377u},{0x004357F3u,0x004357F7u,0x00435810u},
                                   {0x00435DB2u,0x00435DB6u,0x00435DCFu},{0x00436062u,0x00436066u,0x0043607Fu},
                                   {0x0043630Au,0x0043630Eu,0x00436327u}};
    for(unsigned i=0;i<5;i++) { IMM8(tests[i][0],4,5); IMM(tests[i][1],OLD_FLAGS,(DWORD)flags); IMM8(tests[i][2],0x10,0x20); }

    /* upper ends of the loops over the tiles around the camera, and the near-map-edge checks */
    static const DWORD reach[]={
        0x00432526u,0x00432540u,0x004325CEu,0x004325E2u,0x004325FEu,0x00432612u,0x00432827u,0x00432839u,
        0x00432864u,0x0043287Cu,0x004328E8u,0x00432902u,0x0043303Du,0x00433051u,0x0043328Eu,0x004332AAu,
        0x00433318u,0x0043333Eu,0x00433482u,0x0043349Fu,0x004334BFu,0x004334E2u,0x0043378Eu,0x004337A7u,
        0x004337C7u,0x004337EAu,0x004338F0u,0x00433906u,0x00433990u,0x004339AFu,0x00433A3Fu,0x00433A54u,
        0x00433A70u,0x00433A93u,0x00433E44u,0x00433E61u,
        0x004329C4u,0x004329E5u,0x00432FDFu,0x00432FF8u};
    for(unsigned i=0;i<sizeof reach/sizeof *reach;i++) {
        BYTE op=*(BYTE*)reach[i];   /* 83 /0 or /5 ib, or 8D /r ib: the constant is the third byte */
        if((op!=0x83&&op!=0x8D)&&!bad)bad=reach[i];
        IMM8(reach[i]+2,0x10,REACH);
    }
    /* 0x432A09: lea ebx,[ecx+1]; cmp eax,ebx  ->  jmp 0x432F82 (same tile: keep; else redraw all) */
    { BYTE j[5]={0xE9}; put32(j+1,0x00432F82u-(0x00432A09u+5)); PUT(0x00432A09u,5,"\x8D\x59\x01\x3B\xC3",j); }

    /* panel hit tests: address of the mouse x operand */
    static const struct { DWORD at; BYTE skip; } mouse[]={
        {0x0041E455u,3},{0x0041E4C8u,2},                                     /* minimap, panel or map */
        {0x00498BB9u,3},{0x00498BDDu,3},{0x00498C96u,3},{0x00498D3Eu,3},{0x00498DDFu,3},{0x0041FA65u,3}, /* buttons */
        {0x00420830u,2},{0x00420860u,3},{0x00420876u,3},{0x004208C0u,3},{0x004208D5u,3},{0x00420930u,3},
        {0x00420945u,3},{0x004209DCu,2},{0x00420D02u,3}};                    /* list above the panel */
    for(unsigned i=0;i<sizeof mouse/sizeof *mouse;i++) IMM(mouse[i].at+mouse[i].skip,MOUSE_X,(DWORD)&hudMouseX);
    { BYTE c[7]={0xE8,0,0,0,0,0x66,0x90}; put32(c+1,(DWORD)hookMouse-(SITE_MOUSE+5));
      PUT(SITE_MOUSE,7,"\x66\x89\x35\x14\xD8\x4E\x00",c); }

    if(!callTarget(SITE_HINT,&hintTarget)&&!bad)bad=SITE_HINT;
    const struct { DWORD site,target; void *hook; } calls[]={
        {SITE_PANEL,FN_PANEL,(void*)hookPanel},{SITE_WEATHER,FN_WEATHER,(void*)hookWeather},{SITE_HINT,hintTarget,(void*)hookHint}};
    for(int i=0;i<3;i++) {
        BYTE o[5]={0xE8},c[5]={0xE8};
        put32(o+1,calls[i].target-(calls[i].site+5)); put32(c+1,(DWORD)calls[i].hook-(calls[i].site+5));
        PUT(calls[i].site,5,o,c);
    }
#undef IMM8
#undef IMM
#undef PUT

    for(int i=0;i<n&&!bad;i++)
        if(IsBadReadPtr((void*)p[i].at,p[i].len)||memcmp((void*)p[i].at,p[i].old,p[i].len))bad=p[i].at;
    if(bad) { logLine("wide: unexpected code at %08lX; battle view stays 832 px wide",bad); VirtualFree(buf,0,MEM_RELEASE); return; }
    for(int i=0;i<n;i++)
        if(!writeCode(p[i].at,p[i].neu,p[i].len)) { logLine("wide: patch failed at %08lX",p[i].at); return; }
    /* as 0x41B510 does */
    *(int*)VIEW_RIGHT=WIDE_W-1; *(int*)VIEW_TOP=512-WIDE_H; *(int*)VIEW_BOTTOM=WIDE_H-1;
    hudMouseX=-1;   /* until the mouse moves */
    logLine("wide: %dx%d, map behind a centred panel (%d sites)",WIDE_W,WIDE_H,n);
}
