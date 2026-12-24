/* Shared helpers for the ESL launcher hook DLL. */
#ifndef ESL_HOOK_H
#define ESL_HOOK_H
#include <windows.h>

#define THISCALL __attribute__((thiscall))

void logLine(const char *fmt,...);
int  callTarget(DWORD site,DWORD *target);
int  patchCall(DWORD site,void *hook);

void replayInstall(void);   /* after the menu hooks are in place */
void replayOnTitle(void);   /* every time the main menu is (re)built */
void replayShutdown(void);  /* DLL_PROCESS_DETACH */
void replayOnCrash(void);   /* fatal exception: keep the recording and the start save (esl_replay.c) */

void crashInstall(void);    /* writes the place of a fatal exception to the log (esl_crash.c) */
void crashAlive(void);      /* every frame: an exception this thread got before was handled */
void crashOnExit(void);     /* DLL_PROCESS_DETACH, before replayShutdown */

void heroInstall(void);     /* hero portraits at the top left (esl_hero.c) */
void heroDraw(int all);
void heroHide(void);
void heroInput(void);

void wideInstall(void);     /* 1024x600: full-size map view, centred command panel (esl_wide.c) */
void screenInstall(void);   /* stretched menu screens, no Windows pointer over the game (esl_screen.c) */
void windowInstall(void);   /* Alt+Enter: window <-> full screen (esl_window.c) */
extern int netOriginal;     /* 1 = the original HQNET server, not the NAS server */
void netInstall(void);      /* HQNET -> NAS server + DirectPlay relay (esl_net.c, esl_p2p.c) */
#endif
