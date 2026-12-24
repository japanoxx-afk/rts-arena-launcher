/* ESL 런처 메뉴 확장: [ESL]Syw2plus.exe 메인 메뉴에 9번째 '리플레이' 버튼을 추가합니다.
 *
 * 런처가 게임 실행 직후 이 DLL을 주입합니다. 게임 파일은 바꾸지 않고, 실행 중인 메모리의
 * 메인 메뉴(상태 9, 494BC0) 안에서 기존 '카톡오픈방' 버튼(1050D18)을 처리하는 호출 4곳을
 * 감싸서 같은 버튼 클래스의 복사본을 하나 더 그리고 클릭을 확인합니다.
 * 호출 위치의 원래 바이트가 예상과 다르면 아무것도 바꾸지 않습니다.
 * 클릭하면 이름 있는 이벤트(Local\ESL.Launcher.OpenReplays.<pid>)로 런처에 알립니다. */
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include "esl_hook.h"


/* 게임 주소 (SHA-256 66a8d235…711e) */
#define BTN_TEMPLATE   0x01050D18u  /* 카톡오픈방 버튼 (360,488) */
#define BTN_SPRITE_W   0x01050124u
#define BTN_SPRITE_H   0x01050128u
#define FN_BTN_INIT    0x00403B20u  /* (x,y,w,h,text,flags,visible) ret 1C */
#define FN_BTN_ENABLE  0x00403C70u  /* (enabled) ret 4 */
#define FN_BTN_DRAW    0x00404070u  /* (sprite,0,1,2,1) ret 14 */
#define FN_BTN_TEXT    0x00404560u  /* (hdc,1) ret 8 */
#define FN_BTN_CLICK   0x00404C20u  /* (mouse) ret 4, 1 = 눌림 */
#define FN_TITLE_INIT  0x00494880u
#define SITE_ENABLE    0x00494C7Cu
#define SITE_CLICK     0x00494D76u
#define SITE_DRAW      0x00494E7Au
#define SITE_TEXT      0x00494F51u
#define SITE_INIT      0x004248A7u
#define BTN_SIZE       0xA0

typedef int  (THISCALL *BtnInit)(void*,int,int,int,int,const char*,int,int);
typedef void (THISCALL *BtnEnable)(void*,int);
typedef int  (THISCALL *BtnDraw)(void*,int,int,int,int,int);
typedef int  (THISCALL *BtnText)(void*,int,int);
typedef int  (THISCALL *BtnClick)(void*,int);
typedef int  (*TitleInit)(void);

static unsigned char replayButton[0x200] __attribute__((aligned(16)));
static volatile LONG buttonReady;
static HANDLE openEvent;
static int replayX=473, replayY=488;
static const char replayText[]="\xB8\xAE\xC7\xC3\xB7\xB9\xC0\xCC"; /* 리플레이 (CP949) */

void logLine(const char *fmt,...) {
    char path[MAX_PATH]; DWORD n=GetEnvironmentVariableA("LOCALAPPDATA",path,MAX_PATH);
    if(!n||n>MAX_PATH-40)return;
    strcat(path,"\\ESL\\menu-hook.log");
    FILE *f=fopen(path,"a"); if(!f)return;
    SYSTEMTIME t; GetLocalTime(&t);
    fprintf(f,"%04d-%02d-%02d %02d:%02d:%02d pid=%lu ",t.wYear,t.wMonth,t.wDay,t.wHour,t.wMinute,t.wSecond,GetCurrentProcessId());
    va_list a; va_start(a,fmt); vfprintf(f,fmt,a); va_end(a); fputc('\n',f); fclose(f);
}

/* 템플릿 버튼(가상 함수 표와 상태 포함)을 복사한 뒤 위치·글자만 다시 지정합니다. 게임 스레드에서만 호출됩니다. */
static void ensureButton(void) {
    if(buttonReady)return;
    memcpy(replayButton,(void*)BTN_TEMPLATE,BTN_SIZE);
    int w=*(int*)BTN_SPRITE_W,h=*(int*)BTN_SPRITE_H;
    ((BtnInit)FN_BTN_INIT)(replayButton,replayX,replayY,w,h,replayText,5,1);
    buttonReady=1;
}

static void THISCALL hookEnable(void *self,int enabled) {
    ((BtnEnable)FN_BTN_ENABLE)(self,enabled);
    ensureButton();
    ((BtnEnable)FN_BTN_ENABLE)(replayButton,enabled);
}

static int THISCALL hookClick(void *self,int mouse) {
    int r=((BtnClick)FN_BTN_CLICK)(self,mouse);
    if(buttonReady&&((BtnClick)FN_BTN_CLICK)(replayButton,mouse)==1) {
        logLine("replay button clicked");
        AllowSetForegroundWindow(ASFW_ANY);
        if(openEvent)SetEvent(openEvent);
    }
    return r;
}

static int THISCALL hookDraw(void *self,int a,int b,int c,int d,int e) {
    int r=((BtnDraw)FN_BTN_DRAW)(self,a,b,c,d,e);
    if(buttonReady)((BtnDraw)FN_BTN_DRAW)(replayButton,a,b,c,d,e);
    return r;
}

static int THISCALL hookText(void *self,int hdc,int f) {
    int r=((BtnText)FN_BTN_TEXT)(self,hdc,f);
    if(buttonReady)((BtnText)FN_BTN_TEXT)(replayButton,hdc,f);
    return r;
}

/* 메인 메뉴로 돌아올 때마다 템플릿이 다시 만들어지므로 복사본도 다시 만듭니다. */
static int hookTitleInit(void) {
    int r=((TitleInit)FN_TITLE_INIT)();
    buttonReady=0;
    replayOnTitle();
    return r;
}

int callTarget(DWORD site,DWORD *target) {
    const unsigned char *p=(const unsigned char*)site;
    if(IsBadReadPtr(p,5)||p[0]!=0xE8)return 0;
    *target=site+5+*(const LONG*)(p+1);
    return 1;
}

int patchCall(DWORD site,void *hook) {
    DWORD old; LONG rel=(LONG)((DWORD)hook-(site+5));
    if(!VirtualProtect((void*)site,5,PAGE_EXECUTE_READWRITE,&old))return 0;
    *(LONG*)(site+1)=rel;
    VirtualProtect((void*)site,5,old,&old);
    FlushInstructionCache(GetCurrentProcess(),(void*)site,5);
    return 1;
}

/* The "임진록2+ 조선의 반격" mark over the lower right of the battle view (0x41C246). */
#define SITE_LOGO 0x0041C27Bu
#define FN_LOGO   0x0041A550u
static void hookLogo(int x,int y,int a,int b) { (void)x; (void)y; (void)a; (void)b; }
static void logoRemove(void) {
    DWORD t;
    if(!callTarget(SITE_LOGO,&t)||t!=FN_LOGO) { logLine("logo: unexpected code; left as it is"); return; }
    if(patchCall(SITE_LOGO,(void*)hookLogo))logLine("logo: removed from the battle view");
}

static void install(void) {
    struct { DWORD site,expect; void *hook; } s[]={
        {SITE_ENABLE,FN_BTN_ENABLE,(void*)hookEnable},
        {SITE_CLICK, FN_BTN_CLICK, (void*)hookClick},
        {SITE_DRAW,  FN_BTN_DRAW,  (void*)hookDraw},
        {SITE_TEXT,  FN_BTN_TEXT,  (void*)hookText},
        {SITE_INIT,  FN_TITLE_INIT,(void*)hookTitleInit},
    };
    /* 템플릿 버튼이 그 위치를 쓰는지도 확인합니다(다른 실행 파일 방지). */
    const unsigned char *tmpl=(const unsigned char*)BTN_TEMPLATE;
    if(IsBadReadPtr(tmpl,BTN_SIZE)) { logLine("template not readable; not installed"); return; }
    for(unsigned i=0;i<sizeof s/sizeof *s;i++) {
        DWORD t;
        if(!callTarget(s[i].site,&t)||t!=s[i].expect) { logLine("unexpected code at %08lX; not installed",s[i].site); return; }
    }
    char name[64]; sprintf(name,"Local\\ESL.Launcher.OpenReplays.%lu",GetCurrentProcessId());
    openEvent=CreateEventA(NULL,FALSE,FALSE,name);
    for(unsigned i=0;i<sizeof s/sizeof *s;i++)
        if(!patchCall(s[i].site,s[i].hook)) { logLine("patch failed at %08lX",s[i].site); return; }
    logLine("menu hook installed");
    logoRemove();
    wideInstall();
    screenInstall();
    windowInstall();
    replayInstall();
}

__declspec(dllexport) DWORD WINAPI EslMenuVersion(void) { return 2; }

BOOL WINAPI DllMain(HINSTANCE inst,DWORD reason,LPVOID reserved) {
    (void)reserved;
    if(reason==DLL_PROCESS_ATTACH) { DisableThreadLibraryCalls(inst); crashInstall(); install(); netInstall(); }
    else if(reason==DLL_PROCESS_DETACH) { crashOnExit(); replayShutdown(); }
    return TRUE;
}
