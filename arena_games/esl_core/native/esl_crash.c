/* Crash record for [ESL]Syw2plus.exe.
 *
 * When the game dies with an access violation (or another fatal CPU exception) nothing was left behind
 * but "game closed" in the log: no address, no way to tell which code failed. This file writes the
 * place of the failure to menu-hook.log, saves the running recording so it comes back at the next
 * start, and keeps a copy of the save the battle was started from.
 *
 * Nothing here changes the game: the handlers only look. A vectored handler remembers the last fatal
 * exception (first chance, so also ones that some code handles itself - those are forgotten at the next
 * frame and never logged unless the process ends within a few seconds without drawing another frame). The unhandled-exception filter writes the record and then
 * hands over to the filter that was installed before (the graphics wrapper writes its own dump). */
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include "esl_hook.h"

#define TICK        0x008924B8u
#define GAME_STATE  0x004ED818u
#define SCREEN_W    0x00E5BF1Cu
#define SCREEN_H    0x00E5BF20u
#define STACK_WORDS 384
#define TRACE_MAX   20
#define RECENT_MS   8000

typedef struct {
    DWORD code,address,access,target,time,thread,tick,state;
    CONTEXT ctx;
    DWORD stack[STACK_WORDS]; int words;
} Record;

static Record last;
static volatile LONG busy,have,written;
static LPTOP_LEVEL_EXCEPTION_FILTER previous;

static int fatal(DWORD code) {
    return code==EXCEPTION_ACCESS_VIOLATION||code==EXCEPTION_ILLEGAL_INSTRUCTION||code==EXCEPTION_INT_DIVIDE_BY_ZERO
        ||code==EXCEPTION_PRIV_INSTRUCTION||code==EXCEPTION_STACK_OVERFLOW||code==EXCEPTION_IN_PAGE_ERROR
        ||code==EXCEPTION_ARRAY_BOUNDS_EXCEEDED;
}

/* "module+0xoffset" for an address inside a loaded module, the bare address otherwise. */
static int place(DWORD a,char *out,int cap) {
    MEMORY_BASIC_INFORMATION m; char path[MAX_PATH];
    if(VirtualQuery((void*)a,&m,sizeof m)&&m.State==MEM_COMMIT&&m.Type==MEM_IMAGE&&m.AllocationBase
        &&GetModuleFileNameA((HMODULE)m.AllocationBase,path,sizeof path)) {
        const char *name=strrchr(path,'\\'); name=name?name+1:path;
        snprintf(out,cap,"%s+0x%lX",name,a-(DWORD)m.AllocationBase);
        return 1;
    }
    snprintf(out,cap,"%08lX",a);
    return 0;
}

static int isCode(DWORD a) {
    MEMORY_BASIC_INFORMATION m;
    if(a<0x10000||!VirtualQuery((void*)a,&m,sizeof m)||m.State!=MEM_COMMIT||m.Type!=MEM_IMAGE)return 0;
    return (m.Protect&(PAGE_EXECUTE|PAGE_EXECUTE_READ|PAGE_EXECUTE_READWRITE|PAGE_EXECUTE_WRITECOPY))!=0;
}

/* Reads that cannot fault (the handler must not raise an exception of its own). */
static DWORD peek(DWORD a,int bytes) {
    DWORD v=0; SIZE_T got=0;
    if(!ReadProcessMemory(GetCurrentProcess(),(void*)a,&v,bytes,&got)||got!=(SIZE_T)bytes)return 0xFFFFFFFFu;
    return v;
}

static void remember(EXCEPTION_POINTERS *e) {
    const EXCEPTION_RECORD *r=e->ExceptionRecord;
    memset(&last,0,sizeof last);
    last.code=r->ExceptionCode; last.address=(DWORD)r->ExceptionAddress;
    if(r->NumberParameters>=2) { last.access=(DWORD)r->ExceptionInformation[0]; last.target=(DWORD)r->ExceptionInformation[1]; }
    last.time=GetTickCount(); last.thread=GetCurrentThreadId();
    last.tick=peek(TICK,4); last.state=peek(GAME_STATE,2);
    last.ctx=*e->ContextRecord;
    SIZE_T got=0;   /* ReadProcessMemory fails quietly on a bad stack pointer instead of faulting again */
    if(ReadProcessMemory(GetCurrentProcess(),(void*)last.ctx.Esp,last.stack,sizeof last.stack,&got)
        ||GetLastError()==ERROR_PARTIAL_COPY) last.words=(int)(got/4);
    have=1; written=0;
}

static void writeRecord(const char *what) {
    if(!have||written)return;
    written=1;
    char where[MAX_PATH+16],line[1024]; int n=0;
    place(last.address,where,sizeof where);
    const char *kind=last.code!=EXCEPTION_ACCESS_VIOLATION&&last.code!=EXCEPTION_IN_PAGE_ERROR?"":
        last.access==1?" writing ":last.access==8?" executing ":" reading ";
    if(*kind)snprintf(line,sizeof line,"%s%08lX",kind,last.target); else line[0]=0;
    logLine("crash: %s %08lX at %s%s, thread %lu, tick %lu, state %lu, screen %lux%lu",what,last.code,where,line,
        last.thread,last.tick,last.state,peek(SCREEN_W,4),peek(SCREEN_H,4));
    const CONTEXT *c=&last.ctx;
    logLine("crash: eax=%08lX ebx=%08lX ecx=%08lX edx=%08lX esi=%08lX edi=%08lX ebp=%08lX esp=%08lX",
        c->Eax,c->Ebx,c->Ecx,c->Edx,c->Esi,c->Edi,c->Ebp,c->Esp);
    /* Return addresses are among the stack words that point into code; some are stale, the order is right. */
    int found=0;
    for(int i=0;i<last.words&&found<TRACE_MAX&&n<(int)sizeof line-(MAX_PATH+32);i++) {
        if(!isCode(last.stack[i]))continue;
        place(last.stack[i],where,sizeof where);
        n+=snprintf(line+n,sizeof line-n,"%s ",where); found++;
    }
    if(found)logLine("crash: stack (code addresses, may hold old ones): %s",line);
    replayOnCrash();
}

static LONG CALLBACK firstChance(EXCEPTION_POINTERS *e) {
    if(e&&e->ExceptionRecord&&e->ContextRecord&&fatal(e->ExceptionRecord->ExceptionCode)
        &&InterlockedExchange(&busy,1)==0) {
        remember(e);
        InterlockedExchange(&busy,0);
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

static LONG WINAPI unhandled(EXCEPTION_POINTERS *e) {
    if(e&&e->ExceptionRecord&&e->ContextRecord&&InterlockedExchange(&busy,1)==0) {
        if(!have||last.address!=(DWORD)e->ExceptionRecord->ExceptionAddress||last.code!=e->ExceptionRecord->ExceptionCode)remember(e);
        writeRecord("unhandled exception");
        InterlockedExchange(&busy,0);
    }
    return previous?previous(e):EXCEPTION_CONTINUE_SEARCH;
}

/* Every frame of the menu and of a battle: the thread that had the exception is running the game again,
 * so some code handled it (a probe of bad memory, for example). It is not what closes the game later. */
void crashAlive(void) {
    if(have&&!written&&last.thread==GetCurrentThreadId())have=0;
}

/* DLL_PROCESS_DETACH: a wrapper that swallows the exception and exits never reaches our filter. */
void crashOnExit(void) {
    if(have&&!written&&GetTickCount()-last.time<RECENT_MS)writeRecord("exception shortly before the game closed");
}

void crashInstall(void) {
    AddVectoredExceptionHandler(0,firstChance);   /* last in line: after handlers that repair and continue */
    previous=SetUnhandledExceptionFilter(unhandled);
}
