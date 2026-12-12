/* Alt+Enter: window <-> full screen while the game runs.
 *
 * The game's window is made and scaled by the DxWnd copy that ships with it (dxwnd\dxwnd.dll).
 * DxWnd has a full screen key of its own, but that one changes the monitor's resolution. The launcher's
 * two modes are a framed window (coord 1) and a borderless one that covers the desktop with black
 * bars beside it (coord 3), so this switches between exactly those, with DxWnd's own routines.
 * DxWnd exports none of this: the routines are checked byte for byte first, and with any other
 * version of the file the key does nothing. The launcher's setting is not changed. */
#include <string.h>
#include <stdlib.h>
#include "esl_hook.h"

/* offsets in dxwnd.dll (preferred base 0x10000000) */
#define DX_FIX_FRAME   0x041980u   /* thiscall(core,hwnd): applies the frame style below */
#define DX_ADJUST_POS  0x040C50u   /* thiscall(core,hwnd,w,h): place by coord; shows the black backdrop */
#define DX_CLIP_SET    0x043AF0u   /* thiscall(core) */
#define DX_CLIP_ERASE  0x041230u   /* thiscall(core) */
#define DX_CORE        0x1137A8u
#define DX_COORD       0x113CCAu   /* word: 0 given place, 1 centred, 3 whole desktop */
#define DX_RECT        0x113890u   /* picture's x,y,w,h on the desktop */
#define DX_FRAME       0x114024u   /* 0 leave, 1 none, 2 normal frame */
#define DX_FLAG        0x113834u   /* 0x4 keep the mouse inside */
#define DX_FLAGG       0x113838u   /* 0x8 no frame */
#define DX_FLAGI       0x113840u   /* 0x8000 black backdrop */
#define DX_BACKDROP    0x110328u   /* its window */
#define SCREEN_W       0x00E5BF1Cu
#define SCREEN_H       0x00E5BF20u

#define SITE_SYSKEY    0x00424300u /* WM_SYSKEYDOWN: mov edi,[esp+18h]; cmp edi,79h */
#define SYSKEY_NEXT    0x00424307u
#define SYSKEY_DONE    0x00424343u /* return 0 */

typedef void (THISCALL *Fn1)(void*);
typedef void (THISCALL *Fn2)(void*,HWND);
typedef void (THISCALL *Fn4)(void*,HWND,int,int);

static BYTE *dx;
#define DW(o) (*(DWORD*)(dx+(o)))

static int dxFind(void) {
    static int state;                       /* 0 not looked, 1 usable, -1 not */
    if(state)return state>0;
    state=-1;
    BYTE *m=(BYTE*)GetModuleHandleA("dxwnd.dll");
    if(!m) { logLine("window: no dxwnd.dll; Alt+Enter off"); return 0; }
    IMAGE_NT_HEADERS *nt=(IMAGE_NT_HEADERS*)(m+((IMAGE_DOS_HEADER*)m)->e_lfanew);
    if(nt->OptionalHeader.SizeOfImage<0x118000u
       ||memcmp(m+DX_FIX_FRAME,"\x55\x8B\xEC\x83\x3D",5)||*(DWORD*)(m+DX_FIX_FRAME+5)!=(DWORD)m+0x11403C
       ||memcmp(m+DX_ADJUST_POS,"\x55\x8B\xEC\x83\xEC\x44\xA1",7)||memcmp(m+DX_ADJUST_POS+11,"\x33\xC5\x89",3)
       ||memcmp(m+DX_CLIP_SET,"\x55\x8B\xEC\x83\xEC\x1C\xA1",7)
       ||memcmp(m+DX_CLIP_ERASE,"\x83\x3D",2)||*(DWORD*)(m+DX_CLIP_ERASE+2)!=(DWORD)m+0x11403C) {
        logLine("window: another version of dxwnd.dll; Alt+Enter off"); return 0;
    }
    dx=m; state=1; return 1;
}

static void toggle(HWND h) {
    static int saved,lock; static RECT win;     /* the window to go back to: x,y,w,h in a RECT */
    if(!dxFind())return;
    void *core=dx+DX_CORE; WORD *coord=(WORD*)(dx+DX_COORD);
    int *r=(int*)(dx+DX_RECT),toFull=*coord!=3,w=*(int*)SCREEN_W,hh=*(int*)SCREEN_H;
    ((Fn1)(dx+DX_CLIP_ERASE))(core);
    if(toFull) {
        memcpy(&win,r,sizeof win); lock=DW(DX_FLAG)&4; saved=1;
        *coord=3; DW(DX_FLAG)|=4; DW(DX_FLAGG)|=8; DW(DX_FLAGI)|=0x8000; DW(DX_FRAME)=1;
    } else {
        if(!saved) {                        /* started full screen: the size chosen in the launcher, centred */
            char v[32]=""; int sw=0,sh=0;
            GetEnvironmentVariableA("ESL_WINDOW_SIZE",v,sizeof v);
            char *x=strchr(v,'x'); if(x) { sw=atoi(v); sh=atoi(x+1); }
            if(sw<200||sh<150||sw>16000||sh>16000) { sw=w; sh=hh; }
            RECT a; SystemParametersInfoA(SPI_GETWORKAREA,0,&a,0);
            int top=(a.top+a.bottom-sh)/2; if(top<a.top+32)top=a.top+32;
            win.left=(a.left+a.right-sw)/2; win.top=top; win.right=sw; win.bottom=sh;
            GetEnvironmentVariableA("ESL_WINDOW_LOCK",v,sizeof v); lock=v[0]!='0'; saved=1;
        }
        *coord=0;
        if(lock)DW(DX_FLAG)|=4; else DW(DX_FLAG)&=~4u;
        DW(DX_FLAGG)&=~8u; DW(DX_FLAGI)&=~0x8000u; DW(DX_FRAME)=2;
        if(DW(DX_BACKDROP))ShowWindow((HWND)DW(DX_BACKDROP),SW_HIDE);
    }
    ((Fn2)(dx+DX_FIX_FRAME))(core,h);
    if(!toFull)memcpy(r,&win,sizeof win);   /* the new frame made DxWnd store the old place again */
    DW(DX_FRAME)=0;                         /* as DxWnd had it: later style changes are left alone */
    ((Fn4)(dx+DX_ADJUST_POS))(core,h,w,hh);
    if(DW(DX_FLAG)&4)((Fn1)(dx+DX_CLIP_SET))(core);
    logLine("window: Alt+Enter -> %s (%d,%d %dx%d)",toFull?"full screen":"window",r[0],r[1],r[2],r[3]);
}

/* 1: the key was used here, the game does not see it */
int __cdecl sysKey(HWND h,WPARAM key,LPARAM l) __asm__("_sysKey") __attribute__((used));
int __cdecl sysKey(HWND h,WPARAM key,LPARAM l) {
    if(key!=VK_RETURN)return 0;
    if(!(l&0x40000000))toggle(h);           /* not while the key repeats */
    return 1;
}
void hookSysKey(void) __asm__("_hookSysKey");
__asm__(".text\n_hookSysKey:\n"
    "movl 0x18(%esp),%edi\n"
    "pushl 0x1C(%esp)\n"
    "pushl %edi\n"
    "pushl %ebx\n"
    "call _sysKey\n"
    "addl $12,%esp\n"
    "testl %eax,%eax\n"
    "jnz 1f\n"
    "cmpl $0x79,%edi\n"
    "pushl $0x00424307\n"
    "ret\n"
    "1: pushl $0x00424343\n"
    "ret\n");

void windowInstall(void) {
    BYTE c[7]={0xE9}; DWORD prot,d=(DWORD)hookSysKey-(SITE_SYSKEY+5);
    if(IsBadReadPtr((void*)SITE_SYSKEY,7)||memcmp((void*)SITE_SYSKEY,"\x8B\x7C\x24\x18\x83\xFF\x79",7)) { logLine("window: unexpected code at %08X; Alt+Enter off",SITE_SYSKEY); return; }
    memcpy(c+1,&d,4); c[5]=c[6]=0x90;
    if(!VirtualProtect((void*)SITE_SYSKEY,7,PAGE_EXECUTE_READWRITE,&prot))return;
    memcpy((void*)SITE_SYSKEY,c,7);
    VirtualProtect((void*)SITE_SYSKEY,7,prot,&prot);
    FlushInstructionCache(GetCurrentProcess(),(void*)SITE_SYSKEY,7);
}
