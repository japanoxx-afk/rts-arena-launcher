/* Hero profiles for [ESL]Syw2plus.exe: a small portrait with health and mana bars at the top left for
 * every living hero of the local player (replays with the whole map shown: of every player). A click
 * selects the hero and moves the view to it.
 *
 * This is drawing and local input only. A click does what recalling a unit group with a number key
 * does (0x445E30 and 0x4460A0): the same functions, at the same place in the frame, and no command is
 * sent, so network games and replays stay in sync. */
#include <stdio.h>
#include <string.h>
#include "esl_hook.h"

#define TICK            0x008924B8u
#define GFX             0x00E5BF18u
#define SCREEN_W        (GFX+4)
#define GFX_PITCH       (GFX+0x10)
#define GFX_BITS        (GFX+0x1514)
#define BACK_SURFACE    0x0104FB2Cu
#define FN_LOCK         0x00464EC0u
#define FN_UNLOCK       0x00465080u
#define LOCAL_PLAYER    0x00B63FC4u
#define UNITS           0x0066B790u  /* +0x8D type, +0x8E owner, +0xB4/+0x120 health, +0xB8/+0x124 mana, +0x29C id,
                                      * +0x2A2/+0x2A4 tile, +0x31C can be selected */
#define UNIT_STRIDE     0x758u
#define UNIT_LIMIT      1200u
#define UNIT_LIST       0x00974FA8u
#define UNIT_COUNT      0x00975908u
#define UNIT_ALIVE      0x008990C8u  /* words by unit index */
#define UNIT_TYPES      0x009B5238u  /* +0x14 flags: 8 = hero; the word at -0x10 is the frame in the portrait pack */
#define UNIT_TYPE_SIZE  0x394u
#define PORTRAIT_PACK   0x12F
#define FN_SPRITE       0x00419D80u  /* cdecl (x, y, pack, frame): draws into the locked surface */
#define PACKS           0x0051EE94u  /* picture packs, 0xBF8 bytes each: +0 width, +4 height, +0x4BC frame offsets, +0xBF0 data */
#define PACK_SIZE       0xBF8u
#define PACK_FRAMES     ((0xBF0u-0x4BCu)/4)
#define SITE_EVENT      0x0041E299u  /* only reader of the mouse and key queue */
#define FN_EVENT        0x004217B0u  /* cdecl (left*, right*, x*, y*, key*, char*); left/right: 1 down, 0 up, -1 neither */
#define FN_CLEAR_SEL    0x00417080u
#define FN_CLEAR_CMD    0x0049BA80u
#define FN_SELECT       0x0040F7D0u  /* thiscall on 0x61E36C (unit, on, with voice) */
#define UNIT_OBJ        0x0061E36Cu
#define CAMERA_X        0x00B42D7Cu
#define CAMERA_Y        0x00B42D80u
#define CAMERA_MOVED    0x00B43724u  /* byte */

#define PIC    68                 /* size in the pack */
#define SIZE   (PIC/2)
#define CELL_W (SIZE+2)           /* with a one pixel frame */
#define CELL_H (SIZE+2+8)         /* picture, then two bars */
#define LEFT   6
#define TOP    34                 /* below the resources, above the clips (y 83) */
#define MAX_CELLS 48
#define MAX_PICS  64

typedef struct { DWORD id; short x,y; } Cell;
typedef struct { int frame; BYTE pix[SIZE*SIZE],mask[SIZE*SIZE]; } Pic;
static Cell cells[MAX_CELLS]; static int cellCount;
static Pic pics[MAX_PICS]; static int picCount;
static BYTE pal[256][3]; static int havePal;
static BYTE cBlack,cGold,cEnemy,cGreen,cRed,cBlue,cDark;
static DWORD picked,lastTick; static int swallow,off;   /* off: switched off in the launcher (ESL_HERO_PROFILE=0) */

static BYTE *unitOf(DWORD id) {   /* NULL when the hero died (the id holds a serial number) */
    DWORD i=id&0xFFFF; BYTE *u=(BYTE*)(UNITS+i*UNIT_STRIDE);
    if(i>=UNIT_LIMIT||!((WORD*)UNIT_ALIVE)[i]||*(DWORD*)(u+0x29C)!=id||*(LONG*)(u+0xB4)<=0)return NULL;
    return u;
}
static int isHero(const BYTE *u) { return (*(BYTE*)(UNIT_TYPES+u[0x8D]*UNIT_TYPE_SIZE+0x14)&8)!=0; }

static void collect(int all) {
    DWORD tick=*(DWORD*)TICK,me=*(DWORD*)LOCAL_PLAYER; int n=0;
    if(tick<lastTick)cellCount=0;   /* another battle */
    lastTick=tick;
    for(int i=0;i<cellCount;i++) {  /* keep the order of appearance */
        BYTE *u=unitOf(cells[i].id);
        if(u&&isHero(u)&&(all||u[0x8E]==me))cells[n++]=cells[i];
    }
    cellCount=n;
    int count=*(short*)UNIT_COUNT; const WORD *list=(const WORD*)UNIT_LIST;
    for(int i=0;i<count&&i<(int)UNIT_LIMIT&&cellCount<MAX_CELLS;i++) {
        if(list[i]>=UNIT_LIMIT)continue;
        BYTE *u=(BYTE*)(UNITS+list[i]*UNIT_STRIDE); DWORD id=*(DWORD*)(u+0x29C); int k;
        if(!isHero(u)||(!all&&u[0x8E]!=me)||u[0x8E]>7||!unitOf(id)||(id&0xFFFF)!=list[i])continue;
        for(k=0;k<cellCount&&cells[k].id!=id;k++);
        if(k==cellCount)cells[cellCount++].id=id;
    }
    /* the local player's heroes first, then the others by player */
    int width=*(int*)SCREEN_W>=1024?1024:800,x=LEFT,y=TOP,last=-1;
    for(int p=0;p<8;p++) for(int i=0;i<cellCount;i++) {
        DWORD owner=(me+p)&7; BYTE *u=unitOf(cells[i].id);
        if(u[0x8E]!=owner)continue;
        if(last>=0&&last!=(int)owner)x+=10;
        if(x+CELL_W>width-250) { x=LEFT; y+=CELL_H+4; }
        cells[i].x=(short)x; cells[i].y=(short)y; x+=CELL_W+4; last=(int)owner;
    }
}

static BYTE nearest(int r,int g,int b) {
    int best=0,d=1<<30;
    for(int i=0;i<256;i++) {
        int a=pal[i][0]-r,c=pal[i][1]-g,e=pal[i][2]-b,q=a*a*3+c*c*4+e*e*2;
        if(q<d) { d=q; best=i; }
    }
    return (BYTE)best;
}
static void readPalette(void *surf) {
    HDC dc=NULL; void **vt=*(void***)surf; RGBQUAD q[256]; PALETTEENTRY e[256];
    if(((HRESULT (WINAPI *)(void*,HDC*))vt[0x44/4])(surf,&dc)!=0||!dc)return;
    int n=(int)GetDIBColorTable(dc,0,256,q);
    if(n==256)for(int i=0;i<256;i++) { pal[i][0]=q[i].rgbRed; pal[i][1]=q[i].rgbGreen; pal[i][2]=q[i].rgbBlue; }
    else if((n=(int)GetSystemPaletteEntries(dc,0,256,e))==256)for(int i=0;i<256;i++) { pal[i][0]=e[i].peRed; pal[i][1]=e[i].peGreen; pal[i][2]=e[i].peBlue; }
    ((HRESULT (WINAPI *)(void*,HDC))vt[0x68/4])(surf,dc);
    havePal=1;
    if(n!=256)logLine("hero: no palette");
    cBlack=nearest(0,0,0); cGold=nearest(214,170,80); cEnemy=nearest(170,60,50);
    cGreen=nearest(40,200,50); cRed=nearest(225,40,30); cBlue=nearest(60,120,240); cDark=nearest(45,40,35);
}

/* The portrait at half size: the game draws it twice over different backgrounds into a corner of the
 * locked surface (what differs is transparent), then 2x2 pixels are averaged. */
static const Pic *picture(int frame,BYTE *bits,int pitch) {
    static BYTE save[PIC*PIC],a[PIC*PIC],b[PIC*PIC];
    for(int i=0;i<picCount;i++)if(pics[i].frame==frame)return &pics[i];
    /* FN_SPRITE checks nothing: a hero type without a portrait, or a pack that is not loaded, would read
     * from a wild address. Such a hero gets an empty frame with its bars. */
    const DWORD *pack=(const DWORD*)(PACKS+PORTRAIT_PACK*PACK_SIZE);
    if(frame<0||frame>=(int)PACK_FRAMES||!pack[0xBF0/4]||(int)pack[0]<1||(int)pack[0]>PIC||(int)pack[1]<1||(int)pack[1]>PIC)return NULL;
    if(picCount==MAX_PICS)picCount=0;
    Pic *p=&pics[picCount++]; p->frame=frame;
    for(int y=0;y<PIC;y++) { memcpy(save+y*PIC,bits+y*pitch,PIC); memset(bits+y*pitch,1,PIC); }
    ((void (__cdecl *)(int,int,int,int))FN_SPRITE)(0,0,PORTRAIT_PACK,frame);
    for(int y=0;y<PIC;y++) { memcpy(a+y*PIC,bits+y*pitch,PIC); memset(bits+y*pitch,2,PIC); }
    ((void (__cdecl *)(int,int,int,int))FN_SPRITE)(0,0,PORTRAIT_PACK,frame);
    for(int y=0;y<PIC;y++) { memcpy(b+y*PIC,bits+y*pitch,PIC); memcpy(bits+y*pitch,save+y*PIC,PIC); }
    for(int y=0;y<SIZE;y++)for(int x=0;x<SIZE;x++) {
        int r=0,g=0,c=0,n=0;
        for(int k=0;k<4;k++) {
            int o=(y*2+(k>>1))*PIC+x*2+(k&1);
            if(a[o]!=b[o])continue;
            r+=pal[a[o]][0]; g+=pal[a[o]][1]; c+=pal[a[o]][2]; n++;
        }
        p->mask[y*SIZE+x]=n>1; p->pix[y*SIZE+x]=n>1?nearest(r/n,g/n,c/n):0;
    }
    return p;
}

static void box(BYTE *bits,int pitch,int x,int y,int w,int h,BYTE c) { for(int j=0;j<h;j++)memset(bits+(y+j)*pitch+x,c,w); }
static void bar(BYTE *bits,int pitch,int x,int y,LONG v,LONG max,BYTE c) {
    box(bits,pitch,x,y,CELL_W,4,cBlack); box(bits,pitch,x+1,y+1,SIZE,2,cDark);
    if(v>max)v=max;
    if(v>0&&max>0) { int w=(int)((long long)v*SIZE/max); box(bits,pitch,x+1,y+1,w?w:1,2,c); }
}

void heroHide(void) { cellCount=0; }
/* After the HUD of a battle frame, before it is shown. The surface is not locked here. */
void heroDraw(int all) {
    void *surf=*(void**)BACK_SURFACE;
    if(off||!surf) { cellCount=0; return; }
    collect(all);
    if(!cellCount)return;
    if(!havePal)readPalette(surf);
    if(((int (THISCALL *)(void*,void*))FN_LOCK)((void*)GFX,surf)!=1)return;
    BYTE *bits=*(BYTE**)GFX_BITS; int pitch=*(int*)GFX_PITCH;
    DWORD me=*(DWORD*)LOCAL_PLAYER;
    for(int i=0;i<cellCount;i++) {
        const Cell *c=&cells[i]; const BYTE *u=unitOf(c->id);
        const Pic *p=picture(*(short*)(UNIT_TYPES-0x10+u[0x8D]*UNIT_TYPE_SIZE),bits,pitch);
        box(bits,pitch,c->x,c->y,CELL_W,CELL_W,u[0x8E]==me?cGold:cEnemy);
        box(bits,pitch,c->x+1,c->y+1,SIZE,SIZE,cBlack);
        for(int y=0;y<SIZE;y++) {
            BYTE *d=bits+(c->y+1+y)*pitch+c->x+1;
            for(int x=0;p&&x<SIZE;x++)if(p->mask[y*SIZE+x])d[x]=p->pix[y*SIZE+x];
        }
        LONG hp=*(LONG*)(u+0xB4),hpMax=*(LONG*)(u+0x120),mp=*(LONG*)(u+0xB8),mpMax=*(LONG*)(u+0x124);
        bar(bits,pitch,c->x,c->y+CELL_W,hp,hpMax,(long long)hp*10<(long long)hpMax*3?cRed:cGreen);
        if(mpMax>0)bar(bits,pitch,c->x,c->y+CELL_W+4,mp,mpMax,cBlue);
    }
    ((int (THISCALL *)(void*,void*))FN_UNLOCK)((void*)GFX,surf);
}

static DWORD at(int x,int y) {
    for(int i=0;i<cellCount;i++)
        if(x>=cells[i].x&&x<cells[i].x+CELL_W&&y>=cells[i].y&&y<cells[i].y+CELL_H)return cells[i].id;
    return 0;
}
/* Clicks on a portrait never reach the map below it. */
static int __cdecl hookEvent(short *left,short *right,short *x,short *y,DWORD *key,BYTE *ch) {
    for(;;) {
        int r=((int (__cdecl *)(short*,short*,short*,short*,DWORD*,BYTE*))FN_EVENT)(left,right,x,y,key,ch);
        if(r!=1)return r;
        if(*left==1||*right==1) {
            DWORD id=at(*x,*y);
            if(!id) { swallow=0; return r; }
            if(*left==1)picked=id;
            swallow=1; continue;
        }
        if(swallow&&*left==0&&*right==0) { swallow=0; continue; }
        return r;
    }
}
/* Right after the game handled the input of this frame. */
void heroInput(void) {
    BYTE *u; DWORD id=picked;
    if(!id)return;
    picked=0;
    if(!(u=unitOf(id)))return;
    if((char)u[0x31C]==1) {
        ((void (__cdecl *)(void))FN_CLEAR_SEL)();
        ((void (__cdecl *)(void))FN_CLEAR_CMD)();
        ((int (THISCALL *)(void*,DWORD,DWORD,DWORD))FN_SELECT)((void*)UNIT_OBJ,id&0xFFFF,1,1);
    }
    *(int*)CAMERA_X=*(short*)(u+0x2A2); *(int*)CAMERA_Y=*(short*)(u+0x2A4); *(BYTE*)CAMERA_MOVED=1;
}

void heroInstall(void) {
    DWORD t; char v[8]="";
    GetEnvironmentVariableA("ESL_HERO_PROFILE",v,sizeof v); off=v[0]=='0';
    if(off) { logLine("hero: portraits switched off in the launcher"); return; }
    if(!callTarget(SITE_EVENT,&t)||t!=FN_EVENT||!patchCall(SITE_EVENT,(void*)hookEvent))logLine("hero: unexpected code at the input queue; portraits cannot be clicked");
}
