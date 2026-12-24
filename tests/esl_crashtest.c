/* Test for native/esl_crash.c: loads esl_menu.dll into a process that is not the game (the menu hooks
 * find no game and stay out) and then fails on purpose.
 *   crashtest <esl_menu.dll> null    write to address 0, nobody handles it  -> "unhandled exception"
 *   crashtest <esl_menu.dll> exit    a later filter swallows it and exits  -> "exception shortly before the game closed"
 * Run with LOCALAPPDATA pointing at a scratch folder and ESL_NET_SERVER=chungmugong. */
#include <windows.h>
#include <string.h>

static LONG WINAPI swallow(EXCEPTION_POINTERS *e) { (void)e; ExitProcess(3); return EXCEPTION_EXECUTE_HANDLER; }

int main(int argc,char **argv) {
    SetErrorMode(SEM_FAILCRITICALERRORS|SEM_NOGPFAULTERRORBOX|SEM_NOOPENFILEERRORBOX);
    if(argc<3||!LoadLibraryA(argv[1]))return 2;
    if(!strcmp(argv[2],"exit"))SetUnhandledExceptionFilter(swallow);
    volatile int *p=(volatile int*)(argc>100?(void*)argv:NULL);
    *p=1;
    return 1;
}
