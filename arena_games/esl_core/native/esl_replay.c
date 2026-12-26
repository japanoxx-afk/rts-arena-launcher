/* ESL launcher replay engine: records a battle and plays it back inside [ESL]Syw2plus.exe.
 *
 * How it works (addresses are for SHA-256 66a8d235...711e; see docs/REPLAY.md):
 *  - Every player command, local or from the network, goes through one queue
 *    (8 slots x 50 entries x 0x3C bytes at 0x8931E8). The consumer 0x4AE800 runs once per
 *    simulation tick and executes the entries that are due. A detour at 0x4AE8E1 sees each
 *    entry right before its "due" test; we store the due ones as (tick, slot, index, 60 bytes).
 *    (ESL's own core hooks 0x4AE8EF a few bytes later, so it still filters as usual.)
 *  - At the first battle frame we write the game's own save (0x440C20) to a private file and,
 *    in single player, load it straight back (0x440FF0) so the recorded game and the replay
 *    start from exactly the same loaded state.
 *  - Every HASH_EVERY ticks we hash the memory blocks the save writes, in chunks, so playback
 *    can tell where it diverges.
 *  - Playback starts from the main menu: we answer the menu with "load" (0x22), make the load
 *    dialog (0x493CA0) load our file instead, then each tick replace the queue with the
 *    recorded entries for that tick and drop local input.
 * The launcher turns recording on with ESL_REPLAY_RECORD=1 and starts playback with
 * ESL_REPLAY_PLAY=<file> or, while the game runs, with a request file plus a named event. */
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "esl_hook.h"

/* game addresses */
#define TICK            0x008924B8u  /* simulation tick, dword */
#define QUEUE           0x008931E8u  /* command queue */
#define QUEUE_SLOT      0xBB8u
#define QUEUE_ENTRY     0x3Cu
#define QUEUE_BYTES     (8u*QUEUE_SLOT)
#define PENDING_FLAG    0x008931E4u  /* word: local command waiting */
#define NET_A           0x00B93960u
#define NET_B           0x00B93964u
#define NET_C           0x00B93968u
#define NET_LATENCY     0x006376CCu
#define LOAD_FLAG       0x00B93984u  /* word, cleared after an in-battle load */
#define POSTLOAD_OBJ    0x008925E0u
#define FN_CONSUMER     0x004AE800u
#define FN_BATTLE_FRAME 0x0041C770u
#define FN_TITLE_MENU   0x00494BC0u
#define FN_LOAD_DIALOG  0x00493CA0u
#define FN_SAVE_PATH    0x00440A80u
#define FN_SAVE         0x00440C20u
#define FN_LOAD         0x00440FF0u
#define FN_POSTLOAD     0x004C70D0u
#define SITE_CONSUMER   0x0041C86Cu
#define FN_BATTLE_CLEAR 0x0041CA80u
#define GAME_STATE      0x004ED818u
#define STATE_WON       0x18
#define STATE_LOST      0x1A
#define HQNET_ON        0x00C4B7E0u  /* 1 while logged in to HQNET */
#define WIN_TIME        0x0097590Cu  /* set when the battle is decided, some seconds before it ends */
#define LOSE_TIME       0x00975910u
#define CONNECTION_LOST 0x00B93970u
#define SITE_BATTLE     0x004245D2u
#define SITE_TITLE_MENU 0x004248C0u
#define SITE_LOAD_DLG   0x004A3001u
#define SITE_PATH_SAVE  0x00440C31u
#define SITE_PATH_LOAD  0x00441001u
#define SITE_MENU_LOAD  0x004D6B98u
#define DETOUR_EXEC     0x004AE8E1u  /* mov edx,[TICK] right before the "due" test; ESL hooks 0x4AE8EF */
#define DETOUR_BACK     0x004AE8E7u
#define TITLE_CODE_LOAD 0x22
#define FN_TICK_GATE    0x0041C970u  /* returns 1 when the next simulation tick is due */
#define SITE_TICK_GATE  0x0041C879u
#define FN_PRESENT      0x0041C370u  /* blits the finished battle frame to the screen */
#define SITE_PRESENT    0x004246C8u
#define FN_TICK_MS      0x004165C0u  /* thiscall on 0x669590: milliseconds per tick at the current game speed */
#define TICK_MS_OBJ     0x00669590u
#define BACK_SURFACE    0x0104FB2Cu  /* IDirectDrawSurface* the battle frame is drawn into */
#define GAME_CLOCK      0x009B5210u
#define GATE_LAST       0x0061D9C0u
#define PLAYER_NAMES    0x006374C4u  /* 8 x 15 bytes, CP949 */
#define PLAYER_NAME_LEN 15u
#define PLAYER_TABLE    0x00956770u  /* 8 x 0x3ABC: +0 nation (1 Joseon, 2 Japan, 3 Ming), +2 computer */
#define PLAYER_STRIDE   0x3ABCu
#define MAP_WIDTH       0x00B3DE34u  /* words */
#define MAP_HEIGHT      0x00B3DE36u
#define SCENARIO_NO     0x009E1DD8u
/* Battle setup block 0x632C9C (copied to 0x632F7C at battle start by 0x41B9B0 / 0x41BC40). 0x424D55 picks the map:
 * word [0x632D54]==1 -> 0x41BC40 loads <game>\cusmap\<name> with name = CP949 [0x632D56] ("xxx.map", written by
 * sprintf("%s.map") at 0x4B798D, buffer up to 0x632D92); otherwise 0x41B9B0 generates a random map whose size comes from
 * [0x632D4A] (0 = 100x100, 1 = 140x140, 2 = custom). */
#define MAP_USE_FILE    0x00632D54u
#define MAP_FILE_NAME   0x00632D56u
#define MAP_FILE_LEN    60u
#define VISION_GRID     0x0089D58Eu  /* 8 vision groups x 180 x 180 bytes: 0 seen, 1 explored (fog), 2 never seen */
#define VISION_GROUP    32400u
#define LOCAL_PLAYER    0x00B63FC4u
#define FN_MINIMAP      0x004324E0u  /* thiscall on 0xB3DDA8, redraws the minimap from the local vision */
#define SITE_MINIMAP    0x0041C85Du
#define FN_HAS_MAP      0x0041C450u  /* returns 1 when the local player may see the minimap */
#define FN_MAP_PANEL    0x0041C490u  /* opens, redraws or closes the minimap panel */
#define SITE_MAP_PANEL  0x0041C294u
#define MAP_SHOWN       0x00975980u  /* dword: the panel is open (hashed) */
#define MAP_REDRAWN     0x00975984u  /* dword: tick of its last redraw (hashed) */
#define UNITS           0x0066B790u
#define UNIT_STRIDE     0x758u
#define UNIT_LIMIT      1200u
#define UNIT_LIST       0x00974FA8u  /* words: indices of the living units */
#define UNIT_COUNT      0x00975908u
#define FN_SOUND        0x004AC3E0u  /* cdecl (sound, x, y): queues a sound */
#define FN_NOTICE_A     0x004A98D0u  /* cdecl (text, player or 0xFFFF, sound): screen message with a sound */
#define FN_NOTICE_B     0x004A9A40u
#define FN_HIDDEN       0x004A3340u  /* thiscall on 0x892410 (x, y): 1 when the local player never saw the tile */
#define SITE_INPUT      0x0041C81Eu  /* mouse and keyboard of the battle screen, in front of the simulation step */
#define SITE_UNIT_PANEL 0x0049ACFDu  /* status panel of the selected unit: thiscall on 0x61E36C (unit, surface) */
#define SITE_HUD        0x004246A5u  /* everything drawn over the map except pointer and tooltip */
#define SITE_MAP_TEXT   0x0041C383u  /* cdecl (surface): more text over the finished frame */
#define CLIP_PLAYER     0x0061E370u
#define FN_CLIP_ACTIVE  0x004D3EF0u
#define FN_CLIP_DRAW    0x004D4620u  /* (surface) */
#define TOOLTIP_FLAG    0x00B65070u  /* word: a tooltip is waiting to be drawn */
#define MAP_PIXELS_H    0x0041BF45u  /* operand: height of the map picture copied to the screen */
#define FN_PLAY_CLIP    0x004D45F0u  /* thiscall on 0x61E370 (channel, text, 0xFF, name, clip file) */
#define UNIT_TYPES      0x009B5238u
#define UNIT_TYPE_SIZE  0x394u

#define SLOT_RECORD     7771
#define SLOT_PLAY       7772
#define HASH_EVERY      10
#define HASH_CHUNKS     64
#define START_TICK      1
#define MIN_TICKS       40
#define DESYNC_CHECKS   10   /* consecutive differing hash checks (100 ticks) that count as a desync */

#define TAG_START  1u
#define TAG_CMDS   2u
#define TAG_HASHES 3u
#define TAG_INFO   4u
#define TAG_END    0xFFFFFFFFu
#define HASH_VERSION 8      /* bump when hashRanges/hashSkip change: older files only warn on a mismatch */

/* journal records (tmp\\session-<pid>.dat), used to rebuild a recording after a crash */
#define JR_CMDS    2u
#define JR_HASHES  3u
#define JR_TICK    5u
#define JOURNAL_FLUSH_MS 2000

#pragma pack(push,1)
typedef struct { DWORD tick; BYTE slot,index; WORD size; BYTE data[QUEUE_ENTRY]; } Cmd;
typedef struct { DWORD tick,count; DWORD h[HASH_CHUNKS]; } HashRec;
#pragma pack(pop)

typedef struct { BYTE *p; DWORD n,cap; } Buf;

typedef int  (*Fn0)(void);
typedef int  (*FnSlot)(int);
typedef int  (*FnPath)(int,char*);
typedef void (THISCALL *FnThis)(void*);

typedef DWORD (THISCALL *FnThisRet)(void*);

/* Everything needed to write a .eslreplay; filled live while recording, or from a journal. */
typedef struct {
    DWORD startTick,lastTick,tickMs; int reload,net;
    SYSTEMTIME started;
    char ver[32],sha[80];
    char map[96];            /* UTF-8 */
    char players[1024];      /* UTF-8 JSON array */
    char result[128];        /* "server=..\nme=..\nresult=..\nteams=..\n", empty when the game was not on HQNET */
    WCHAR dir[MAX_PATH];     /* output folder ("" = default) */
    Buf start,cmds,hashes;
} Session;

static struct {
    int enabled,active;
    DWORD lastHashTick,lastFlush,flushedCmds,flushedHashes;
    Session s;
    HANDLE journal; WCHAR journalW[MAX_PATH];
    char pathA[MAX_PATH]; WCHAR pathW[MAX_PATH];
} rec;

static struct {
    int pending;           /* 1 = answer the menu with "load", 2 = waiting for the load dialog */
    int active,finished;
    BYTE *file; DWORD fileSize;
    const Cmd *cmds; DWORD ncmds,cur;
    const HashRec *hashes; DWORD nhashes,hcur;
    DWORD lastTick,lastCmdTick,checks,bad,firstBad,streak,diverged;
    DWORD chunkBad[HASH_CHUNKS];
    int bootOnly;          /* test: load the start state but do not inject (lets the run be recorded) */
    int hashVersion;       /* from the info section; mismatches stop playback only for the current version */
    int paused,step,speed; /* speed in percent */
    int fogOff;            /* spectator view: show the whole map (V toggles) */
    int notice;            /* 0 none, 1 reached the end, 2 stopped on a desync */
    DWORD noticeSince;
    int hideHud;           /* only the map (U toggles) */
    DWORD gateClock,tickMs,keys;
    HFONT font,small;
    WCHAR names[8][32];    /* player names from the info section */
    char pathA[MAX_PATH]; WCHAR pathW[MAX_PATH];
    HANDLE requestEvent;
} play;

static int installed;
static void revealOn(void);
static void revealOff(void);
static int inCommands;

/* The "under attack" alert (0x48B7A0) has an 8-second cooldown measured with the wall clock
 * [0x9B5210] and stores its time and place in hashed memory (0x9741FC, 0x664E00, message text).
 * Whether it fires then depends on real time, so a replay at another speed - or the same game a
 * second later - saw different memory. Both reads go to a clock derived from the tick instead. */
static DWORD tickClock;
static const DWORD clockSites[]={0x0048B8EBu,0x0048B914u};
static int patchClockReads(void) {
    static const BYTE expect[2][6]={{0x8B,0x15,0x10,0x52,0x9B,0x00},{0x8B,0x0D,0x10,0x52,0x9B,0x00}};
    for(int i=0;i<2;i++) if(memcmp((void*)clockSites[i],expect[i],6)) return 0;
    for(int i=0;i<2;i++) {
        BYTE *p=(BYTE*)clockSites[i]; DWORD old;
        if(!VirtualProtect(p,6,PAGE_EXECUTE_READWRITE,&old))return 0;
        *(DWORD*)(p+2)=(DWORD)&tickClock;
        VirtualProtect(p,6,old,&old); FlushInstructionCache(GetCurrentProcess(),p,6);
    }
    return 1;
}

/* ---------- small helpers ---------- */

static int bufAdd(Buf *b,const void *d,DWORD n) {
    if(b->n+n>b->cap) {
        DWORD c=b->cap?b->cap*2:65536; while(c<b->n+n)c*=2;
        BYTE *p=(BYTE*)realloc(b->p,c); if(!p)return 0;
        b->p=p; b->cap=c;
    }
    memcpy(b->p+b->n,d,n); b->n+=n; return 1;
}
static void bufFree(Buf *b) { free(b->p); b->p=NULL; b->n=b->cap=0; }

static int dataDir(WCHAR *out,const WCHAR *sub) {
    DWORD n=GetEnvironmentVariableW(L"LOCALAPPDATA",out,MAX_PATH);
    if(!n||n>MAX_PATH-60)return 0;
    wcscat(out,L"\\ESL"); CreateDirectoryW(out,NULL);
    if(sub) { wcscat(out,L"\\"); wcscat(out,sub); CreateDirectoryW(out,NULL); }
    return 1;
}

/* The game builds save paths in a 256-byte ANSI buffer: use the 8.3 form of our folder. */
static int ansiPath(const WCHAR *dir,const char *name,char *out) {
    WCHAR shortDir[MAX_PATH];
    DWORD n=GetShortPathNameW(dir,shortDir,MAX_PATH);
    if(!n||n>=MAX_PATH)wcscpy(shortDir,dir);
    char a[MAX_PATH]; BOOL lossy=FALSE;
    if(!WideCharToMultiByte(CP_ACP,0,shortDir,-1,a,sizeof a,NULL,&lossy)||lossy)return 0;
    if(strlen(a)+strlen(name)+2>200)return 0;
    sprintf(out,"%s\\%s",a,name);
    return 1;
}

static BYTE *readAll(const WCHAR *path,DWORD *size,DWORD limit) {
    HANDLE h=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE,NULL,OPEN_EXISTING,0,NULL);
    if(h==INVALID_HANDLE_VALUE)return NULL;
    DWORD hi=0,n=GetFileSize(h,&hi),got=0;
    BYTE *p=NULL;
    if(!hi&&n&&n<=limit&&(p=(BYTE*)malloc(n))) {
        if(!ReadFile(h,p,n,&got,NULL)||got!=n) { free(p); p=NULL; }
    }
    CloseHandle(h);
    if(p)*size=n;
    return p;
}

static int writeAll(HANDLE h,const void *d,DWORD n) { DWORD w; return WriteFile(h,d,n,&w,NULL)&&w==n; }

static int isNetGame(void) {
    return *(int*)NET_A==1||(*(int*)NET_B==1&&*(int*)NET_C==0);
}

/* ---------- the game's own sync check ----------
 * Every turn message of a network game carries the frame (20 bits) and the low 4 bits of the random
 * state at the start of that tick ([0x8924C8], sent by 0x43ACAC). The receiver keeps the last 15 of each
 * player (0x43B360) and compares them with its own (0x43B410, thiscall on 0x632C08, 1 = equal); when they
 * differ it shows "the computers are out of sync" (0x4390A0). We ask the same function once a frame and
 * keep the first tick it failed, so a recording and the log say whether a game stayed in sync - with
 * the screen size, because the wide screen is the one thing that differs between two players' pictures. */
#define SYNC_OBJ        0x00632C08u
#define SYNC_ACTIVE     0x00632CA0u  /* dword per slot: that player is in the game */
#define FN_SYNC_CHECK   0x0043B410u
#define SCREEN_SIZE     0x00E5BF1Cu  /* dwords: width, height */
typedef int (THISCALL *FnSyncCheck)(void*,int);
static struct { int usable,battle; DWORD lastTick,players,checks,lost,lostTick,lostSlot,w,h; } sync;

static void syncInstall(void) {
    static const BYTE head[12]={0x53,0x8B,0x5C,0x24,0x08,0x55,0x8B,0x2D,0xC4,0x3F,0xB6,0x00};
    sync.usable=!IsBadReadPtr((void*)FN_SYNC_CHECK,sizeof head)&&!memcmp((void*)FN_SYNC_CHECK,head,sizeof head);
    if(!sync.usable)logLine("sync: unexpected code at %08lX; the game's sync check is not watched",(DWORD)FN_SYNC_CHECK);
}
static void syncEnd(const char *why) {
    if(!sync.battle)return;
    sync.battle=0;
    if(sync.lost) logLine("sync: %s at tick %lu - OUT OF SYNC since tick %lu (player slot %lu, %lu of %lu checks, screen %lux%lu)",
        why,sync.lastTick,sync.lostTick,sync.lostSlot,sync.lost,sync.checks,sync.w,sync.h);
    else logLine("sync: %s at tick %lu - in sync (%lu checks, %lu other players, screen %lux%lu)",why,sync.lastTick,sync.checks,sync.players,sync.w,sync.h);
}
/* After every battle frame. */
static void syncWatch(void) {
    if(!sync.usable||*(WORD*)GAME_STATE!=3||!isNetGame())return;
    DWORD tick=*(DWORD*)TICK,me=*(DWORD*)LOCAL_PLAYER;
    if(me>=8)return;
    if(sync.battle&&tick<sync.lastTick)syncEnd("next battle");
    if(!sync.battle) {
        memset(&sync.lastTick,0,sizeof sync-((char*)&sync.lastTick-(char*)&sync));
        sync.battle=1; sync.w=((DWORD*)SCREEN_SIZE)[0]; sync.h=((DWORD*)SCREEN_SIZE)[1];
        logLine("sync: network battle, screen %lux%lu",sync.w,sync.h);
    }
    sync.lastTick=tick;
    DWORD others=0;
    for(DWORD i=0;i<8;i++) {
        if(i==me||!*(DWORD*)(SYNC_ACTIVE+i*4))continue;
        others++; sync.checks++;
        if(((FnSyncCheck)FN_SYNC_CHECK)((void*)SYNC_OBJ,(int)i))continue;
        if(!sync.lost++) {
            sync.lostTick=tick; sync.lostSlot=i;
            logLine("sync: OUT OF SYNC with player slot %lu at tick %lu (screen %lux%lu)",i,tick,sync.w,sync.h);
        }
    }
    if(others>sync.players)sync.players=others;
}

/* ---------- state hash ---------- */

static const struct { DWORD addr,len,chunks; } hashRanges[]={
    {0x00892410u,0x000E397Cu,32},  /* world block (units, tick, queue...) */
    {0x00639350u,0x00030238u,8},
    {0x00B3DDA8u,0x0000597Eu,8},   /* nation tables */
    {0x00B437A8u,0x0000FD20u,8},
    {0x00B5B358u,0x00007E90u,8},
};
/* Memory that is not simulation state and legitimately differs between the live game and the replay:
 * command queue and local input, unit selection, camera, the minimap (drawn around the camera of
 * the local player, 0x4324E0) and wall-clock timers. Found by diffing recorded vs replayed memory. */
static const struct { DWORD lo,hi; } hashSkip[]={
    {0x008929A0u,0x008929C0u},  /* selection helper */
    {0x00892EB0u,0x00892F00u},  /* on-screen message: countdown (decremented per drawn frame, 0x4A9E64) and text */
    {0x00892F00u,0x00899400u},  /* pending command, queue, selection list */
    {0x008DCA0Eu,0x008F45BEu},  /* minimap colours (180x180 words) + redraw flags (180x180) */
    {0x00664E00u,0x00664E10u},  /* seen changing only together with the "under attack" alert */
    {0x009741FCu,0x00974214u},  /* "under attack" alert: time and place (depends on where the viewer looks), camera jump request */
    {0x00975918u,0x00975924u},  /* timers */
    {0x00B42D7Cu,0x00B42D84u},  /* camera tile */
    {0x00B43724u,0x00B43726u},  /* camera moved flags */
};
/* On-screen message lines: count, countdown (one step per drawn frame, 0x4A9BB8), texts, colours. Any
 * local notice, also one added by a game plugin, changes them and the text stays behind. Hashed as zero,
 * which is what they hold when no message was shown, so the hashes of older files stay comparable. */
#define MSG_LO 0x008929DAu
#define MSG_HI 0x00892EB0u
/* Click marker of a move order (object 0x8929B4): shown flag and animation frame, one step per drawn
 * frame (0x438840); the last frame number stays behind. Only the player who clicked has it. */
#define CLICK_MARK 0x008929C0u
/* What the command panel shows of a selected hero: the four items and a shown flag (0x49B6D0, 0x498F3D).
 * Only written, never read, and different as soon as the viewer selects another unit. Hashed as zero
 * since version 8; in older files chunk ITEM_CHUNK is not compared. */
#define ITEM_LO 0x00975968u
#define ITEM_HI 0x0097597Cu
#define ITEM_CHUNK 31
static int skipped(DWORD a) {
    for(unsigned i=0;i<sizeof hashSkip/sizeof *hashSkip;i++)if(a>=hashSkip[i].lo&&a<hashSkip[i].hi)return 1;
    return 0;
}

static void hashState(DWORD *out,int asVersion6) {
    int k=0;
    for(unsigned r=0;r<sizeof hashRanges/sizeof *hashRanges;r++) {
        DWORD step=hashRanges[r].len/hashRanges[r].chunks;
        for(DWORD c=0;c<hashRanges[r].chunks;c++,k++) {
            DWORD a=hashRanges[r].addr+c*step;
            DWORD e=c+1==hashRanges[r].chunks?hashRanges[r].addr+hashRanges[r].len:a+step;
            DWORD h=2166136261u;
            for(;a+4<=e;a+=4) {
                if(skipped(a)||skipped(a+1)||skipped(a+2)||skipped(a+3)) {  /* a dword that touches a skipped range: hash its kept bytes */
                    for(int i=0;i<4;i++)if(!skipped(a+i))h=(h^*(const BYTE*)(a+i))*16777619u;
                    continue;
                }
                DWORD v=*(const DWORD*)a;
                if(!asVersion6&&a==CLICK_MARK)v=0;
                else if(!asVersion6&&a+3>=MSG_LO&&a<MSG_HI)v=a>=MSG_LO?0:v&(0xFFFFFFFFu>>(8*(a+4-MSG_LO)));
                if(a+3>=ITEM_LO&&a<ITEM_HI)for(int i=0;i<4;i++)if(a+i>=ITEM_LO&&a+i<ITEM_HI)v&=~(0xFFu<<(8*i));
                h=(h^v)*16777619u;
            }
            for(;a<e;a++)if(!skipped(a))h=(h^*(const BYTE*)a)*16777619u;
            out[k]=h;
        }
    }
}

static DWORD dumpTick,testStopTick;
/* diagnostics: ESL_REPLAY_DUMP=<tick> writes the hashed memory to tmp\\dump-*.bin */
static int testRecPlay;  /* test: record while a replay plays (re-records its commands through the record path) */
static void dumpState(const char *kind,DWORD tick) {
    WCHAR dir[MAX_PATH],f[MAX_PATH];
    if(!dataDir(dir,L"tmp"))return;
    swprintf(f,MAX_PATH,L"%ls\\dump-%hs-%lu.bin",dir,kind,tick);
    HANDLE h=CreateFileW(f,GENERIC_WRITE,0,NULL,CREATE_ALWAYS,0,NULL);
    if(h==INVALID_HANDLE_VALUE)return;
    for(unsigned r=0;r<sizeof hashRanges/sizeof *hashRanges;r++)writeAll(h,(void*)hashRanges[r].addr,hashRanges[r].len);
    CloseHandle(h); logLine("replay: dumped %s state at tick %lu",kind,tick);
}

/* ---------- recording ---------- */

static void sessionFree(Session *s) { bufFree(&s->start); bufFree(&s->cmds); bufFree(&s->hashes); }

/* CP949 game text -> JSON string body in UTF-8 */
static void jsonText(char *out,int cap,const char *cp949,int maxLen) {
    char raw[64]; int n=0;
    while(n<maxLen&&n<(int)sizeof raw-1&&cp949[n])n++;
    memcpy(raw,cp949,n); raw[n]=0;
    WCHAR w[64]; int wl=MultiByteToWideChar(949,0,raw,-1,w,64); if(wl<=0)w[0]=0;
    char u[192]; if(WideCharToMultiByte(CP_UTF8,0,w,-1,u,sizeof u,NULL,NULL)<=0)u[0]=0;
    int o=0;
    for(const unsigned char *c=(const unsigned char*)u;*c&&o<cap-7;c++) {
        if(*c=='"'||*c=='\\') { out[o++]='\\'; out[o++]=*c; }
        else if(*c<0x20) o+=sprintf(out+o,"\\u%04x",*c);
        else out[o++]=*c;
    }
    out[o]=0;
}

static const char *nationName(int n) {
    return n==1?"\xEC\xA1\xB0\xEC\x84\xA0":n==2?"\xEC\x9D\xBC\xEB\xB3\xB8":n==3?"\xEB\xAA\x85":"";  /* 조선 일본 명 (UTF-8) */
}

/* Who plays and on what map, read from the running game for the replay list. */
static void describeGame(Session *s) {
    int o=sprintf(s->players,"[");
    for(int i=0;i<8;i++) {
        const BYTE *row=(const BYTE*)(PLAYER_TABLE+i*PLAYER_STRIDE);
        if(row[0]<1||row[0]>3)continue;
        char name[96]; jsonText(name,sizeof name,(const char*)(PLAYER_NAMES+i*PLAYER_NAME_LEN),PLAYER_NAME_LEN);
        o+=snprintf(s->players+o,sizeof s->players-o,"%s{\"Slot\":%d,\"Name\":\"%s\",\"Nation\":\"%s\",\"Human\":%s}",
            o>1?",":"",i,name,nationName(row[0]),row[2]?"false":"true");
        if(o>=(int)sizeof s->players-200)break;
    }
    snprintf(s->players+o,sizeof s->players-o,"]");
    int w=*(WORD*)MAP_WIDTH,h=*(WORD*)MAP_HEIGHT,sc=*(WORD*)SCENARIO_NO;
    char file[MAP_FILE_LEN+1]; memcpy(file,(const void*)MAP_FILE_NAME,MAP_FILE_LEN); file[MAP_FILE_LEN]=0;
    int nl=(int)strlen(file);
    if(nl>4&&_stricmp(file+nl-4,".map")==0) file[nl-=4]=0;   /* "독도.map" -> "독도" */
    if(sc) sprintf(s->map,"\xEC\x8B\x9C\xEB\x82\x98\xEB\xA6\xAC\xEC\x98\xA4 %d\xEC\x9E\xA5",sc);  /* 시나리오 N장 */
    else if(*(WORD*)MAP_USE_FILE==1&&nl>0) jsonText(s->map,sizeof s->map,file,MAP_FILE_LEN);   /* 사용자 지도: 파일 이름 */
    else if(w>0&&w<=1024&&h>0&&h<=1024) sprintf(s->map,"\xEB\x9E\x9C\xEB\x8D\xA4\xEB\xA7\xB5 %dx%d",w,h);  /* 랜덤맵 WxH (지도를 고르지 않은 경기) */
    else s->map[0]=0;
}

static int writeReplay(Session *s,const char *why) {
    DWORD ticks=s->lastTick>s->startTick?s->lastTick-s->startTick:0;
    if(ticks<MIN_TICKS) { logLine("replay: recording dropped (%s, %lu ticks)",why,ticks); return 0; }
    DWORD secs=(DWORD)((unsigned long long)ticks*(s->tickMs?s->tickMs:60)/1000);
    WCHAR dir[MAX_PATH],path[MAX_PATH],tmp[MAX_PATH];
    if(s->dir[0]&&wcslen(s->dir)<MAX_PATH-40) { wcscpy(dir,s->dir); CreateDirectoryW(dir,NULL); }
    else if(!dataDir(dir,L"Replays")) return 0;
    SYSTEMTIME *t=&s->started;
    swprintf(path,MAX_PATH,L"%ls\\%04d%02d%02d-%02d%02d%02d.eslreplay",dir,t->wYear,t->wMonth,t->wDay,t->wHour,t->wMinute,t->wSecond);
    swprintf(tmp,MAX_PATH,L"%ls.partial",path);
    for(char *c=s->ver;*c;c++)if(*c=='"'||*c=='\\'||*c<0x20)*c='_';
    for(char *c=s->sha;*c;c++)if(*c=='"'||*c=='\\'||*c<0x20)*c='_';
    char meta[2048],info[768],state[160]="";
    if(s==&rec.s&&s->net&&sync.battle)   /* a recovered recording does not know */
        sprintf(state,"screen=%lux%lu\nsync=%s\nsyncChecks=%lu\nsyncPlayers=%lu\nsyncLostTick=%lu\nsyncLostSlot=%lu\n",
            sync.w,sync.h,!sync.usable?"unknown":sync.lost?"lost":"ok",sync.checks,sync.players,sync.lostTick,sync.lostSlot);
    int ml=snprintf(meta,sizeof meta,"{\"FormatVersion\":1,\"LauncherVersion\":\"%s\",\"GameExeSha256\":\"%s\",\"Recorded\":\"%04d-%02d-%02dT%02d:%02d:%02d\",\"Map\":\"%s\",\"DurationSeconds\":%lu,\"Ticks\":%lu,\"Players\":%s}",
        s->ver,s->sha,t->wYear,t->wMonth,t->wDay,t->wHour,t->wMinute,t->wSecond,s->map,secs,ticks,s->players[0]?s->players:"[]");
    if(ml<0||ml>=(int)sizeof meta) { logLine("replay: meta too long"); return 0; }
    int il=sprintf(info,"engine=2\nhashv=%d\nstartTick=%lu\nlastTick=%lu\nhashEvery=%d\nhashChunks=%d\nreload=%d\nnet=%d\ntickMs=%lu\nend=%s\n%s%s",
        HASH_VERSION,s->startTick,s->lastTick,HASH_EVERY,HASH_CHUNKS,s->reload,s->net,s->tickMs,why,s->result,state);

    HANDLE h=CreateFileW(tmp,GENERIC_WRITE,0,NULL,CREATE_ALWAYS,0,NULL);
    if(h==INVALID_HANDLE_VALUE) { logLine("replay: cannot create output (%lu)",GetLastError()); return 0; }
    DWORD tag,len; int ok=writeAll(h,"ESLRPL01",8);
    len=ml; ok=ok&&writeAll(h,&len,4)&&writeAll(h,meta,ml);
    struct { DWORD tag; const void *p; DWORD n; } sec[]={
        {TAG_START,s->start.p,s->start.n},{TAG_CMDS,s->cmds.p,s->cmds.n},
        {TAG_HASHES,s->hashes.p,s->hashes.n},{TAG_INFO,info,(DWORD)il}};
    for(unsigned i=0;i<4&&ok;i++) {
        tag=sec[i].tag; len=sec[i].n;
        ok=writeAll(h,&tag,4)&&writeAll(h,&len,4)&&(!len||writeAll(h,sec[i].p,len));
    }
    tag=TAG_END; ok=ok&&writeAll(h,&tag,4);
    ok=ok&&FlushFileBuffers(h);
    CloseHandle(h);
    if(!ok||!MoveFileExW(tmp,path,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)) {
        logLine("replay: writing failed (%lu)",GetLastError()); DeleteFileW(tmp); return 0;
    }
    logLine("replay: saved %lu ticks, %lu commands (%s)",ticks,s->cmds.n/(DWORD)sizeof(Cmd),why);
    return 1;
}

/* ---------- crash journal ---------- */

#pragma pack(push,1)
typedef struct {
    char magic[8]; DWORD size;           /* size of this header */
    DWORD startTick,tickMs; int reload,net;
    SYSTEMTIME started;
    char ver[32],sha[80],map[96],players[1024];
    WCHAR dir[MAX_PATH];
    DWORD startLen;                      /* followed by the start save, then records */
} JournalHead;
#pragma pack(pop)

static int journalRecord(DWORD type,const void *p,DWORD n) {
    return writeAll(rec.journal,&type,4)&&writeAll(rec.journal,&n,4)&&(!n||writeAll(rec.journal,p,n));
}

static void journalOpen(void) {
    WCHAR dir[MAX_PATH];
    if(!dataDir(dir,L"tmp"))return;
    swprintf(rec.journalW,MAX_PATH,L"%ls\\session-%lu.dat",dir,GetCurrentProcessId());
    rec.journal=CreateFileW(rec.journalW,GENERIC_WRITE,FILE_SHARE_READ,NULL,CREATE_ALWAYS,0,NULL);
    if(rec.journal==INVALID_HANDLE_VALUE) { rec.journal=NULL; return; }
    JournalHead *j=(JournalHead*)calloc(1,sizeof *j); if(!j) { CloseHandle(rec.journal); rec.journal=NULL; return; }
    Session *s=&rec.s;
    memcpy(j->magic,"ESLSES01",8); j->size=sizeof *j;
    j->startTick=s->startTick; j->tickMs=s->tickMs; j->reload=s->reload; j->net=s->net; j->started=s->started;
    memcpy(j->ver,s->ver,sizeof j->ver); memcpy(j->sha,s->sha,sizeof j->sha);
    memcpy(j->map,s->map,sizeof j->map); memcpy(j->players,s->players,sizeof j->players);
    memcpy(j->dir,s->dir,sizeof j->dir); j->startLen=s->start.n;
    int ok=writeAll(rec.journal,j,sizeof *j)&&writeAll(rec.journal,s->start.p,s->start.n);
    free(j);
    rec.flushedCmds=rec.flushedHashes=0; rec.lastFlush=GetTickCount();
    if(!ok) { CloseHandle(rec.journal); rec.journal=NULL; DeleteFileW(rec.journalW); }
}

static void journalFlush(void) {
    if(!rec.journal)return;
    int ok=1;
    if(rec.s.cmds.n>rec.flushedCmds) { ok=ok&&journalRecord(JR_CMDS,rec.s.cmds.p+rec.flushedCmds,rec.s.cmds.n-rec.flushedCmds); rec.flushedCmds=rec.s.cmds.n; }
    if(rec.s.hashes.n>rec.flushedHashes) { ok=ok&&journalRecord(JR_HASHES,rec.s.hashes.p+rec.flushedHashes,rec.s.hashes.n-rec.flushedHashes); rec.flushedHashes=rec.s.hashes.n; }
    ok=ok&&journalRecord(JR_TICK,&rec.s.lastTick,4);
    rec.lastFlush=GetTickCount();
    if(!ok) { logLine("replay: journal write failed (%lu)",GetLastError()); CloseHandle(rec.journal); rec.journal=NULL; }
}

static void journalClose(void) {
    if(rec.journal) { CloseHandle(rec.journal); rec.journal=NULL; }
    if(rec.journalW[0]) { DeleteFileW(rec.journalW); rec.journalW[0]=0; }
}

static int processAlive(DWORD pid) {
    HANDLE h=OpenProcess(SYNCHRONIZE|PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid);
    if(!h)return 0;
    int alive=WaitForSingleObject(h,0)==WAIT_TIMEOUT;
    if(alive) {
        WCHAR img[MAX_PATH]; DWORD n=MAX_PATH;
        if(QueryFullProcessImageNameW(h,0,img,&n)&&!wcsstr(img,L"Syw2plus"))alive=0;  /* the pid was reused */
    }
    CloseHandle(h);
    return alive;
}

/* Rebuild recordings from journals left by a game that crashed or was killed. */
static void recoverJournals(void) {
    WCHAR dir[MAX_PATH],pat[MAX_PATH],f[MAX_PATH];
    if(!dataDir(dir,L"tmp"))return;
    swprintf(pat,MAX_PATH,L"%ls\\session-*.dat",dir);
    WIN32_FIND_DATAW fd; HANDLE fh=FindFirstFileW(pat,&fd);
    if(fh!=INVALID_HANDLE_VALUE) do {
        DWORD pid=wcstoul(fd.cFileName+8,NULL,10);
        if(!pid||pid==GetCurrentProcessId()||processAlive(pid))continue;
        swprintf(f,MAX_PATH,L"%ls\\%ls",dir,fd.cFileName);
        DWORD n=0; BYTE *p=readAll(f,&n,512u<<20);
        int done=0;
        if(p&&n>=sizeof(JournalHead)&&!memcmp(p,"ESLSES01",8)&&((JournalHead*)p)->size==sizeof(JournalHead)) {
            JournalHead *j=(JournalHead*)p;
            Session s; memset(&s,0,sizeof s);
            s.startTick=s.lastTick=j->startTick; s.tickMs=j->tickMs; s.reload=j->reload; s.net=j->net; s.started=j->started;
            memcpy(s.ver,j->ver,sizeof s.ver); memcpy(s.sha,j->sha,sizeof s.sha); memcpy(s.map,j->map,sizeof s.map); memcpy(s.players,j->players,sizeof s.players);
            memcpy(s.dir,j->dir,sizeof s.dir);
            s.ver[sizeof s.ver-1]=s.sha[sizeof s.sha-1]=s.map[sizeof s.map-1]=s.players[sizeof s.players-1]=0; s.dir[MAX_PATH-1]=0;
            DWORD pos=sizeof *j;
            if(j->startLen<=n-pos) {
                bufAdd(&s.start,p+pos,j->startLen); pos+=j->startLen;
                /* records; a torn last record (crash mid-write) is ignored */
                while(pos+8<=n) {
                    DWORD type=*(DWORD*)(p+pos),len=*(DWORD*)(p+pos+4);
                    if(len>n-pos-8)break;
                    const BYTE *d=p+pos+8;
                    if(type==JR_CMDS&&len%sizeof(Cmd)==0) bufAdd(&s.cmds,d,len);
                    else if(type==JR_HASHES&&len%sizeof(HashRec)==0) bufAdd(&s.hashes,d,len);
                    else if(type==JR_TICK&&len==4) s.lastTick=*(DWORD*)d;
                    else break;
                    pos+=8+len;
                }
                logLine("replay: recovering a recording left by process %lu",pid);
                writeReplay(&s,"recovered after a crash");
                done=1;
            }
            sessionFree(&s);
        }
        free(p);
        if(!done)logLine("replay: unreadable journal %ls removed",fd.cFileName);
        DeleteFileW(f);
    } while(FindNextFileW(fh,&fd));
    if(fh!=INVALID_HANDLE_VALUE)FindClose(fh);
    /* start saves of games that are gone */
    swprintf(pat,MAX_PATH,L"%ls\\rec-*.dat",dir);
    fh=FindFirstFileW(pat,&fd);
    if(fh==INVALID_HANDLE_VALUE)return;
    do {
        DWORD pid=wcstoul(fd.cFileName+4,NULL,10);
        if(!pid||pid==GetCurrentProcessId()||processAlive(pid))continue;
        swprintf(f,MAX_PATH,L"%ls\\%ls",dir,fd.cFileName); DeleteFileW(f);
    } while(FindNextFileW(fh,&fd));
    FindClose(fh);
}

/* Who won, for the record site: the server of the match keeps its own records, so the replay carries
 * the result the game itself would report to HQNET (0x424EF0, 0x425650): win, loss, or void for an
 * observer, a lost connection or a battle of a minute and a half. Teams are the alliance numbers. */
static void describeResult(Session *s) {
    s->result[0]=0;
    if(!s->net||*(int*)HQNET_ON!=1)return;
    DWORD me=*(DWORD*)LOCAL_PLAYER,tick=*(DWORD*)TICK; WORD state=*(WORD*)GAME_STATE;
    if(me>=8)return;
    int nation=*(BYTE*)(PLAYER_TABLE+me*PLAYER_STRIDE);
    int won=state==STATE_WON||(state!=STATE_LOST&&*(int*)WIN_TIME&&!*(int*)LOSE_TIME);
    const char *r=won?(tick>1700?"win":"void"):tick>1500&&*(int*)CONNECTION_LOST!=1?"lose":"void";
    if(nation<1||nation>3)r="void";
    int o=sprintf(s->result,"server=%s\nme=%lu\nresult=%s\nteams=",netOriginal?"chungmugong":"rtsarena",me,r);
    for(int i=0;i<8;i++) {
        const BYTE *row=(const BYTE*)(PLAYER_TABLE+i*PLAYER_STRIDE);
        o+=sprintf(s->result+o,i?",%d":"%d",row[0]>=1&&row[0]<=3?row[5]:-1);
    }
    strcpy(s->result+o,"\n");
}

static void recordFinish(const char *why) {
    if(!rec.active)return;
    rec.active=0;
    writeReplay(&rec.s,why);
    sessionFree(&rec.s);
    journalClose();
    DeleteFileW(rec.pathW);
}

/* The game clears the battle here on every way out of it: won, lost, left, or closed. */
static void (*battleClear)(void);
static void hookBattleClear(void) {
    if(rec.active) { describeResult(&rec.s); recordFinish("battle over"); }
    syncEnd("battle over");
    battleClear();
}

/* Returns 1 when this frame must be skipped (the state was just reloaded). */
static int recordStart(void) {
    rec.enabled=0;  /* until the save works */
    if(!((FnSlot)FN_SAVE)(SLOT_RECORD)) { logLine("replay: start save failed"); return 0; }
    int net=isNetGame();
    if(!net) {
        /* load the save straight back: the recording then starts from a loaded state, just like playback */
        if(!((FnSlot)FN_LOAD)(SLOT_RECORD)) { logLine("replay: reload failed"); DeleteFileW(rec.pathW); return 0; }
        *(WORD*)LOAD_FLAG=0;
        ((FnThis)FN_POSTLOAD)((void*)POSTLOAD_OBJ);
    }
    DWORD n=0; BYTE *p=readAll(rec.pathW,&n,64u<<20);
    rec.enabled=1;
    if(!p) { logLine("replay: cannot read start save"); return !net; }
    Session *s=&rec.s;
    sessionFree(s); memset(s,0,sizeof *s);
    s->start.p=p; s->start.n=s->start.cap=n;
    s->reload=!net; s->net=net;
    s->startTick=s->lastTick=*(DWORD*)TICK;
    s->tickMs=((FnThisRet)FN_TICK_MS)((void*)TICK_MS_OBJ);
    GetLocalTime(&s->started);
    GetEnvironmentVariableA("ESL_LAUNCHER_VERSION",s->ver,sizeof s->ver);
    GetEnvironmentVariableA("ESL_GAME_SHA256",s->sha,sizeof s->sha);
    DWORD dl=GetEnvironmentVariableW(L"ESL_REPLAY_DIR",s->dir,MAX_PATH);
    if(!dl||dl>=MAX_PATH)s->dir[0]=0;
    describeGame(s);
    rec.active=1; rec.lastHashTick=0xFFFFFFFFu;
    journalOpen();
    logLine("replay: recording from tick %lu (%s, save %lu bytes, %lu ms/tick, map %s)",s->startTick,net?"network":"single",n,s->tickMs,s->map);
    return !net;
}

/* Called by the detour for every queue entry; due = frame + latency. */
void __attribute__((used,cdecl)) eslOnExecEntry(const BYTE *entry,DWORD due) {
    if(!rec.active||due!=*(DWORD*)TICK)return;
    DWORD off=(DWORD)entry-QUEUE;
    if(off>=QUEUE_BYTES)return;
    Cmd c; c.tick=*(DWORD*)TICK; c.slot=(BYTE)(off/QUEUE_SLOT); c.index=(BYTE)(off%QUEUE_SLOT/QUEUE_ENTRY);
    c.size=QUEUE_ENTRY; memcpy(c.data,entry,QUEUE_ENTRY);
    bufAdd(&rec.s.cmds,&c,sizeof c);
}

DWORD eslExecBack=DETOUR_BACK;
__asm__(
    ".text\n"
    ".globl _eslExecStub\n"
    "_eslExecStub:\n"
    "  pushfl\n"
    "  pushal\n"
    "  pushl %ecx\n"
    "  pushl %ebp\n"
    "  call _eslOnExecEntry\n"
    "  addl $8,%esp\n"
    "  popal\n"
    "  popfl\n"
    "  movl 0x8924B8,%edx\n"
    "  jmp *_eslExecBack\n");
void eslExecStub(void);

/* ---------- playback ---------- */

static void logChunkStats(void) {
    char line[HASH_CHUNKS*16+1]; int len=0;
    for(int i=0;i<HASH_CHUNKS;i++)
        if(play.chunkBad[i])len+=sprintf(line+len,"%d:%lu ",i,play.chunkBad[i]);
    if(len)logLine("replay: differing chunks (chunk:count) %s",line);
}

static void playStop(const char *why) {
    if(play.active&&!play.finished)logChunkStats();
    if(play.active||play.pending)
        logLine("replay: playback %s (checks %lu, mismatches %lu%s%lu)",why,play.checks,play.bad,play.bad?", first at tick ":"",play.bad?play.firstBad:0);
    play.active=play.pending=0;
}

/* Player names from the header ("Slot":n,"Name":"..."); the game's own name table holds the last lobby. */
static void readNames(const char *json,DWORD n) {
    memset(play.names,0,sizeof play.names);
    char *t=malloc(n+1); if(!t)return;
    memcpy(t,json,n); t[n]=0;
    for(const char *p=t;(p=strstr(p,"\"Slot\":"))!=NULL;) {
        int slot=atoi(p+=7); const char *v=strstr(p,"\"Name\":\"");
        if(!v)break;
        char name[96]; int o=0;
        for(v+=8;*v&&*v!='"'&&o<(int)sizeof name-1;v++) { if(*v=='\\'&&v[1])v++; name[o++]=*v; }
        name[o]=0; p=v;
        if(slot>=0&&slot<8&&!MultiByteToWideChar(CP_UTF8,0,name,-1,play.names[slot],32))play.names[slot][0]=0;
    }
    free(t);
}

static int playOpen(const WCHAR *file) {
    playStop("replaced");
    free(play.file); play.file=NULL; play.fileSize=0;
    play.cmds=NULL; play.hashes=NULL; play.ncmds=play.nhashes=play.cur=play.hcur=0; play.hashVersion=0;
    DWORD size=0; BYTE *p=readAll(file,&size,256u<<20);
    if(!p) { logLine("replay: cannot read %ls",file); return 0; }
    const BYTE *start=NULL; DWORD startLen=0;
    if(size<16||memcmp(p,"ESLRPL01",8)) goto bad;
    DWORD pos=12+*(DWORD*)(p+8);
    if(pos<12||pos>size) goto bad;
    readNames((const char*)p+12,pos-12);
    for(;;) {
        if(pos+4>size) goto bad;
        DWORD tag=*(DWORD*)(p+pos); pos+=4;
        if(tag==TAG_END)break;
        if(pos+4>size) goto bad;
        DWORD len=*(DWORD*)(p+pos); pos+=4;
        if(len>size-pos) goto bad;
        if(tag==TAG_START) { start=p+pos; startLen=len; }
        else if(tag==TAG_CMDS) { play.cmds=(const Cmd*)(p+pos); play.ncmds=len/sizeof(Cmd); }
        else if(tag==TAG_HASHES) { play.hashes=(const HashRec*)(p+pos); play.nhashes=len/sizeof(HashRec); }
        else if(tag==TAG_INFO) {
            char info[512]; DWORD m=len<sizeof info-1?len:sizeof info-1;
            memcpy(info,p+pos,m); info[m]=0;
            const char *v=strstr(info,"hashv="); if(v)play.hashVersion=atoi(v+6);
        }
        pos+=len;
    }
    if(!start) goto bad;
    WCHAR dir[MAX_PATH];
    if(!dataDir(dir,L"tmp")||!ansiPath(dir,"play.dat",play.pathA)) { logLine("replay: no temp path"); free(p); return 0; }
    swprintf(play.pathW,MAX_PATH,L"%ls\\play.dat",dir);
    HANDLE h=CreateFileW(play.pathW,GENERIC_WRITE,0,NULL,CREATE_ALWAYS,0,NULL);
    int ok=h!=INVALID_HANDLE_VALUE&&writeAll(h,start,startLen);
    if(h!=INVALID_HANDLE_VALUE)CloseHandle(h);
    if(!ok) { logLine("replay: cannot write start state"); free(p); return 0; }
    play.file=p; play.fileSize=size;
    play.lastCmdTick=play.ncmds?play.cmds[play.ncmds-1].tick:0;
    if(play.nhashes&&play.hashes[play.nhashes-1].tick>play.lastCmdTick)play.lastCmdTick=play.hashes[play.nhashes-1].tick;
    play.pending=1;
    logLine("replay: opened %ls (%lu commands, %lu hashes)",file,play.ncmds,play.nhashes);
    return 1;
bad:
    logLine("replay: invalid file %ls",file);
    free(p); play.cmds=NULL; play.hashes=NULL; play.ncmds=play.nhashes=0;
    return 0;
}

/* The launcher writes the replay path (UTF-16) to play-request-<pid>.txt and sets the event. */
static void pollRequest(void) {
    if(!play.requestEvent||WaitForSingleObject(play.requestEvent,0)!=WAIT_OBJECT_0)return;
    WCHAR dir[MAX_PATH],req[MAX_PATH];
    if(!dataDir(dir,NULL))return;
    swprintf(req,MAX_PATH,L"%ls\\play-request-%lu.txt",dir,GetCurrentProcessId());
    DWORD n=0; BYTE *p=readAll(req,&n,8192);
    DeleteFileW(req);
    if(!p)return;
    WCHAR path[MAX_PATH]; DWORD chars=n/2, off=0;
    if(chars&&((WCHAR*)p)[0]==0xFEFF)off=1;
    if(chars-off>=MAX_PATH) { free(p); return; }
    memcpy(path,(WCHAR*)p+off,(chars-off)*2); path[chars-off]=0;
    free(p);
    for(WCHAR *c=path+wcslen(path);c>path&&(c[-1]=='\r'||c[-1]=='\n'||c[-1]==' ');)*--c=0;
    recordFinish("replay requested");
    playOpen(path);
}

static void playTick(DWORD tick) {
    *(WORD*)PENDING_FLAG=0;  /* no local input while watching */
    if(tick==play.lastTick)return;
    play.lastTick=tick;
    memset((void*)QUEUE,0,QUEUE_BYTES);
    DWORD lat=isNetGame()?*(DWORD*)NET_LATENCY:1;
    while(play.cur<play.ncmds&&play.cmds[play.cur].tick<tick)play.cur++;
    for(;play.cur<play.ncmds&&play.cmds[play.cur].tick==tick;play.cur++) {
        const Cmd *c=&play.cmds[play.cur];
        if(c->slot>=8||c->index>=QUEUE_SLOT/QUEUE_ENTRY)continue;
        BYTE *dst=(BYTE*)QUEUE+c->slot*QUEUE_SLOT+c->index*QUEUE_ENTRY;
        memcpy(dst,c->data,QUEUE_ENTRY);
        *(DWORD*)(dst+0x10)=tick-lat;  /* execute this tick */
    }
    if(dumpTick&&tick==dumpTick)dumpState("play",tick);
    while(play.hcur<play.nhashes&&play.hashes[play.hcur].tick<tick)play.hcur++;
    if(play.hcur<play.nhashes&&play.hashes[play.hcur].tick==tick) {
        DWORD h[HASH_CHUNKS],old[HASH_CHUNKS]; hashState(h,0);
        const HashRec *r=&play.hashes[play.hcur];
        if(play.hashVersion==6)hashState(old,1);   /* recorded with the message lines and click marker */
        char diff[HASH_CHUNKS*3+1]; int nd=0,len=0;
        for(int i=0;i<HASH_CHUNKS&&i<(int)r->count;i++) {
            if(i==ITEM_CHUNK&&play.hashVersion<8)continue;
            if(h[i]!=r->h[i]&&(play.hashVersion!=6||old[i]!=r->h[i])) { nd++; len+=sprintf(diff+len,"%d,",i); play.chunkBad[i]++; }
        }
        play.checks++;
        /* A few UI values differ for a moment (selection, camera); a real desync stays different. */
        if(nd) {
            if(!play.bad++)play.firstBad=tick;
            if(play.bad<=5)logLine("replay: tick %lu differs in %d chunks: %s",tick,nd,diff);
            if(++play.streak==DESYNC_CHECKS&&!play.diverged) {
                play.diverged=tick;
                logLine("replay: DESYNC - state differs for %d checks in a row since tick %lu (chunks %s)",DESYNC_CHECKS,tick-(DESYNC_CHECKS-1)*HASH_EVERY,diff);
                /* A real desync means what follows is no longer the recorded game: stop and say so.
                 * Files from an older hash layout only log it (their hashes cover different memory);
                 * version 6 differs only in chunk 0, which holds the message lines and the click marker. */
                if(play.hashVersion>=7||(play.hashVersion==6&&strcmp(diff,"0,"))) { play.paused=1; play.notice=2; }
            }
        } else play.streak=0;
    }
    if(!play.finished&&tick>play.lastCmdTick) {
        play.finished=1;
        logLine("replay: reached the end of the recording at tick %lu (checks %lu, mismatches %lu, %s)",tick,play.checks,play.bad,play.diverged?"DESYNC":"in sync");
        logChunkStats();
        play.paused=1; if(play.notice!=2)play.notice=1;
    }
}

/* ---------- hooks ---------- */

static int hookConsumer(void) {
    DWORD tick=*(DWORD*)TICK;
    tickClock=tick*50;
    if(play.active) playTick(tick);
    if(rec.active&&(!play.active||testRecPlay)) {
        if(tick<rec.s.lastTick) recordFinish("tick went back");
        else {
            rec.s.lastTick=tick;
            if(dumpTick&&tick==dumpTick)dumpState("rec",tick);
            if(testStopTick&&tick>=testStopTick) { recordFinish("test stop"); rec.enabled=0; return ((Fn0)FN_CONSUMER)(); }
            if(tick!=rec.lastHashTick&&(tick-rec.s.startTick)%HASH_EVERY==0) {
                HashRec r; r.tick=tick; r.count=HASH_CHUNKS; hashState(r.h,0);
                bufAdd(&rec.s.hashes,&r,sizeof r); rec.lastHashTick=tick;
            }
            if(GetTickCount()-rec.lastFlush>=JOURNAL_FLUSH_MS)journalFlush();
        }
    }
    inCommands=1;
    int r=((Fn0)FN_CONSUMER)();
    inCommands=0;
    return r;
}

static int hookBattleFrame(void) {
    crashAlive();
    revealOff();   /* the simulation step below must see the real vision */
    if(rec.enabled&&!rec.active&&(!play.active||testRecPlay)&&*(DWORD*)TICK>=START_TICK) {
        if(recordStart())return 0;
    }
    int r=((Fn0)FN_BATTLE_FRAME)();
    if(!play.active)syncWatch();
    revealOn();    /* drawing until the next frame call shows the whole map */
    return r;
}

/* ---------- playback controls and overlay ---------- */

/* Spectator view. The vision grid and the visibility fields of the units are simulation state (they
 * are saved and hashed), so they are only changed while the frame is drawn and put back before the
 * next simulation step. */
static BYTE fogSave[VISION_GROUP];
static BYTE *fogGrid;
static struct { BYTE *unit; DWORD inSight; BYTE visible,seen,fade; } unitSave[UNIT_LIMIT];
static unsigned unitSaved,unitGroup;

static void revealOff(void) {
    if(!fogGrid)return;
    memcpy(fogGrid,fogSave,VISION_GROUP); fogGrid=NULL;
    for(unsigned i=0;i<unitSaved;i++) {
        BYTE *u=unitSave[i].unit;
        u[0x34]=unitSave[i].visible; u[0x5A+unitGroup]=unitSave[i].seen; u[0x62+unitGroup]=unitSave[i].fade;
        *(DWORD*)(u+0x38)=unitSave[i].inSight;
    }
    unitSaved=0;
}
static void revealOn(void) {
    if(fogGrid||!play.active||!play.fogOff||*(WORD*)0x004ED818!=3)return;
    DWORD me=*(DWORD*)LOCAL_PLAYER; if(me>=8)return;
    BYTE g=*(BYTE*)(PLAYER_TABLE+me*PLAYER_STRIDE+5); if(g>=8)return;
    fogGrid=(BYTE*)(VISION_GRID+g*VISION_GROUP);
    memcpy(fogSave,fogGrid,VISION_GROUP);
    memset(fogGrid,0,VISION_GROUP);
    /* The simulation decides per unit and vision group whether it is drawn (0x48D402). */
    unsigned n=*(WORD*)UNIT_COUNT; if(n>UNIT_LIMIT)n=UNIT_LIMIT;
    unitGroup=g; unitSaved=0;
    for(unsigned i=0;i<n;i++) {
        WORD k=((WORD*)UNIT_LIST)[i]; if(k>=UNIT_LIMIT)continue;
        BYTE *u=(BYTE*)(UNITS+k*UNIT_STRIDE);
        unitSave[unitSaved].unit=u;
        unitSave[unitSaved].visible=u[0x34]; unitSave[unitSaved].seen=u[0x5A+g]; unitSave[unitSaved].fade=u[0x62+g];
        unitSave[unitSaved++].inSight=*(DWORD*)(u+0x38);
    }
    for(unsigned i=0;i<unitSaved;i++) {   /* after all saves, so that a unit listed twice is restored correctly */
        BYTE *u=unitSave[i].unit;
        u[0x34]=1; u[0x5A+g]=1; u[0x62+g]=0; *(DWORD*)(u+0x38)=1;
    }
}

/* The minimap needs a building or a technology in the game; a spectator always gets it. */
static int hookHasMap(void) {
    return play.active&&play.fogOff?1:((Fn0)FN_HAS_MAP)();
}
/* The panel keeps two hashed values. The spectator's panel works on its own copy, and the game's
 * values change as they did for the recorded player. */
static int hookMapPanel(void) {
    static DWORD shown,redrawn;
    static int own;
    if(!play.active||!(play.fogOff||own)) { own=0; return ((Fn0)FN_MAP_PANEL)(); }
    DWORD *pShown=(DWORD*)MAP_SHOWN,*pDrawn=(DWORD*)MAP_REDRAWN,keepShown=*pShown,keepDrawn=*pDrawn,tick=*(DWORD*)TICK;
    if(!own) { own=1; shown=1; redrawn=tick-1000; }
    *pShown=shown; *pDrawn=redrawn;
    int r=((Fn0)FN_MAP_PANEL)();
    shown=*pShown; redrawn=*pDrawn;
    if(((Fn0)FN_HAS_MAP)()) {
        if(keepShown) { LONG d=(LONG)(tick-keepDrawn); if((d<0?-d:d)>=0x1E)keepDrawn=tick; }
        keepShown=1;
    } else keepShown=0;
    *pShown=keepShown; *pDrawn=keepDrawn;
    if(!play.fogOff&&shown==keepShown)own=0;
    return r;
}

/* ---------- sounds, messages and hero clips during playback ---------- */

static int inCommands;     /* the command executor is running */
static int testSound;      /* test: log every sound */
static BYTE *soundOrig,*noticeAOrig,*noticeBOrig;

/* Acknowledgements ("rally point set", unit voices) belong to the recorded player, not to the viewer. */
static int __cdecl hookSound(DWORD id,DWORD x,DWORD y) {
    if(testSound&&play.active)logLine("sound: %lX tick %lu commands %d from %p",id,*(DWORD*)TICK,inCommands,__builtin_return_address(0));
    if(play.active&&inCommands)return 1;
    return ((int (__cdecl *)(DWORD,DWORD,DWORD))soundOrig)(id,x,y);
}
/* Messages of one player: addressed to that player, the answer to a command, or - with 0xFFFF but no
 * sound of their own - errors such as "not enough rice", which the game sends after its own test for
 * the local player. What is left is for everybody. */
static int privateNotice(DWORD player,DWORD sound) {
    return (WORD)player!=0xFFFF||!(WORD)sound||inCommands;
}
static int __cdecl hookNoticeA(DWORD text,DWORD player,DWORD sound) {
    if(testSound&&play.active)logLine("notice: '%.80s' player %d sound %lX tick %lu commands %d from %p",text?(const char*)text:"",(short)player,sound,*(DWORD*)TICK,inCommands,__builtin_return_address(0));
    if(play.active&&privateNotice(player,sound))return 0;
    return ((int (__cdecl *)(DWORD,DWORD,DWORD))noticeAOrig)(text,player,sound);
}
static int __cdecl hookNoticeB(DWORD text,DWORD player,DWORD sound) {
    if(testSound&&play.active)logLine("notice: '%.80s' player %d sound %lX tick %lu commands %d from %p",text?(const char*)text:"",(short)player,sound,*(DWORD*)TICK,inCommands,__builtin_return_address(0));
    if(play.active&&privateNotice(player,sound))return 0;
    return ((int (__cdecl *)(DWORD,DWORD,DWORD))noticeBOrig)(text,player,sound);
}

/* The game plays the sounds of a unit, and lets it be clicked, only on tiles the local player has seen. */
static BYTE *hiddenOrig;
static int THISCALL hookHidden(void *self,DWORD x,DWORD y) {
    if(play.active&&play.fogOff)return 0;
    return ((int (THISCALL *)(void*,DWORD,DWORD))hiddenOrig)(self,x,y);
}
static DWORD inputOrig,unitPanelOrig,hudOrig,mapTextOrig;
static int hookInput(void) {   /* pointing at and selecting units of the other players */
    revealOn();
    int r=((Fn0)inputOrig)();
    heroInput();
    revealOff();
    return r;
}
/* Production, research and the queue are drawn only for the owner (0x4799B0, 0x479FE0), so the panel
 * is drawn as the owner. */
static int THISCALL hookUnitPanel(void *self,DWORD unit,void *surface) {
    DWORD *local=(DWORD*)LOCAL_PLAYER,me=*local,id=(WORD)unit;
    if(play.active&&play.fogOff&&id<UNIT_LIMIT) { BYTE o=*(BYTE*)(UNITS+id*UNIT_STRIDE+0x8E); if(o<8)*local=o; }
    int r=((int (THISCALL *)(void*,DWORD,void*))unitPanelOrig)(self,unit,surface);
    *local=me;
    return r;
}
static int hookHud(void) {
    if(!play.active) { int r=((Fn0)hudOrig)(); heroDraw(0); return r; }
    heroHide();   /* no hero portraits during playback */
    if(!play.hideHud)return ((Fn0)hudOrig)();
    void *surf=*(void**)BACK_SURFACE; HDC dc;
    if(!surf)return 0;
    /* Outside 1024x600 the map ends above the command panel; clear what the panel left there. */
    DWORD h=*(DWORD*)MAP_PIXELS_H;
    if(h<600) {
        void **vt=*(void***)surf;
        if(((HRESULT (WINAPI *)(void*,HDC*))vt[0x44/4])(surf,&dc)==0&&dc) {
            PatBlt(dc,0,(int)h,GetDeviceCaps(dc,HORZRES),600-(int)h,BLACKNESS);
            ((HRESULT (WINAPI *)(void*,HDC))vt[0x68/4])(surf,dc);
        }
    }
    if(((int (THISCALL *)(void*))FN_CLIP_ACTIVE)((void*)CLIP_PLAYER)==1)((int (THISCALL *)(void*,void*))FN_CLIP_DRAW)((void*)CLIP_PLAYER,surf);
    return 0;
}
static int __cdecl hookMapText(void *surface) {
    if(play.active&&play.hideHud)return 0;
    return ((int (__cdecl *)(void*))mapTextOrig)(surface);
}

/* Hero clips (trained, died, back again: gamejvi\train*, die*, recover*) are not shown during
 * playback: they cover the battle a spectator wants to watch. The game picks the clip as before
 * (0x445930) and only the player is skipped, so nothing the simulation reads changes. */
static DWORD clipOrig[3];
static const DWORD clipSite[3]={0x00409C5Eu,0x0043FF56u,0x0047F774u};   /* died (event 4), back (5), trained (6) */
#define HOOK_CLIP(n) static int THISCALL hookClip##n(void *self,DWORD channel,char *text,DWORD colour,DWORD name,char *clip) { \
    if(play.active) { if(testSound)logLine("hero: clip %s skipped, tick %lu",clip?clip:"",*(DWORD*)TICK); return 0; } \
    return ((int (THISCALL *)(void*,DWORD,char*,DWORD,DWORD,char*))clipOrig[n])(self,channel,text,colour,name,clip); }
HOOK_CLIP(0) HOOK_CLIP(1) HOOK_CLIP(2)

/* The command buttons at the bottom right (12 slots of 0x892410, set by 0x4A3B00) are filled only for
 * units of the local player, so a spectator saw them for the recorded player and for nobody else.
 * During playback no slot is filled: 0x498E60 adds a button through this one call, the two other
 * callers only clear. The slots are local input (not hashed, see hashSkip). */
#define SITE_CMD_SLOT   0x00498E9Au
#define FN_CMD_SLOT     0x004A3B00u  /* thiscall on 0x892410 (slot, command, three values) */
static DWORD cmdSlotOrig;
static int THISCALL hookCmdSlot(void *self,DWORD slot,DWORD command,DWORD a,DWORD b,DWORD c) {
    if(play.active)return 0;
    return ((int (THISCALL *)(void*,DWORD,DWORD,DWORD,DWORD,DWORD))cmdSlotOrig)(self,slot,command,a,b,c);
}

/* Replaces the first n bytes (whole instructions without relative addresses) by a jump to hook and
 * returns code that runs the original function. */
static BYTE *detourEntry(DWORD at,const BYTE *expect,int n,void *hook) {
    BYTE *p=(BYTE*)at,*t; DWORD old;
    if(memcmp(p,expect,n))return NULL;
    t=VirtualAlloc(NULL,32,MEM_COMMIT|MEM_RESERVE,PAGE_EXECUTE_READWRITE); if(!t)return NULL;
    memcpy(t,p,n); t[n]=0xE9; *(LONG*)(t+n+1)=(LONG)(at+n-(DWORD)(t+n+5));
    if(!VirtualProtect(p,n,PAGE_EXECUTE_READWRITE,&old))return NULL;
    p[0]=0xE9; *(LONG*)(p+1)=(LONG)((DWORD)hook-(at+5)); for(int i=5;i<n;i++)p[i]=0x90;
    VirtualProtect(p,n,old,&old); FlushInstructionCache(GetCurrentProcess(),p,n);
    return t;
}

/* Everything here only changes what a spectator sees and hears; a game build that differs at one of
 * these places loses that part, not the replay. */
static void installSpectator(void) {
    static const BYTE sound[7]={0x66,0x8B,0x15,0xFE,0xAA,0x05,0x01},notice[5]={0x66,0x8B,0x44,0x24,0x08};
    static const DWORD hasMap[]={0x0041C29Eu,0x0041C490u,0x0041C544u,0x0041E43Du};
    DWORD t; int ok=callTarget(SITE_MAP_PANEL,&t)&&t==FN_MAP_PANEL;
    for(int i=0;i<4;i++)ok=ok&&callTarget(hasMap[i],&t)&&t==FN_HAS_MAP;
    if(ok) { patchCall(SITE_MAP_PANEL,(void*)hookMapPanel); for(int i=0;i<4;i++)patchCall(hasMap[i],(void*)hookHasMap); }
    else logLine("replay: unexpected code at the minimap; it follows the recorded player");
    if(!(soundOrig=detourEntry(FN_SOUND,sound,7,(void*)hookSound))||!(noticeAOrig=detourEntry(FN_NOTICE_A,notice,5,(void*)hookNoticeA))
        ||!(noticeBOrig=detourEntry(FN_NOTICE_B,notice,5,(void*)hookNoticeB)))logLine("replay: unexpected code at the sounds; command voices stay on");
    static const BYTE hidden[6]={0x8B,0x15,0xC4,0x3F,0xB6,0x00};
    if(!(hiddenOrig=detourEntry(FN_HIDDEN,hidden,6,(void*)hookHidden)))logLine("replay: unexpected code at the fog test; sounds in the fog stay off");
    struct { DWORD site,*orig; void *hook; } kept[]={   /* a game plugin may have hooked these: keep their targets */
        {SITE_INPUT,&inputOrig,(void*)hookInput},{SITE_UNIT_PANEL,&unitPanelOrig,(void*)hookUnitPanel},
        {SITE_HUD,&hudOrig,(void*)hookHud},{SITE_MAP_TEXT,&mapTextOrig,(void*)hookMapText}};
    for(int i=0;i<4;i++)
        if(!callTarget(kept[i].site,kept[i].orig)||!patchCall(kept[i].site,kept[i].hook))logLine("replay: no call at %08lX",kept[i].site);
    heroInstall();
    if(!callTarget(SITE_CMD_SLOT,&cmdSlotOrig)||cmdSlotOrig!=FN_CMD_SLOT||!patchCall(SITE_CMD_SLOT,(void*)hookCmdSlot))
        logLine("replay: unexpected code at the command buttons; they stay on for the recorded player");
    static void *const clipHook[3]={(void*)hookClip0,(void*)hookClip1,(void*)hookClip2};
    for(int i=0;i<3;i++)   /* a game plugin may have hooked these too: keep its target */
        if(!callTarget(clipSite[i],&clipOrig[i])||!patchCall(clipSite[i],clipHook[i]))logLine("replay: no call at %08lX; that hero clip stays on",clipSite[i]);
}

static int THISCALL hookMinimap(void *self) {
    revealOn();
    int r=((int (THISCALL *)(void*))FN_MINIMAP)(self);
    revealOff();
    return r;
}

static int foreground(void) {
    DWORD pid=0; HWND w=GetForegroundWindow();
    if(w)GetWindowThreadProcessId(w,&pid);
    return pid==GetCurrentProcessId();
}

/* Space pause, '.' one tick, 1/2/3/4 = 1x/2x/4x/8x, V whole map, U no HUD. Edge-triggered. */
static void playKeys(void) {
    static const int vk[]={VK_SPACE,VK_OEM_PERIOD,'1','2','3','4','V','U'};
    DWORD now=0;
    if(foreground())
        for(int i=0;i<8;i++) if(GetAsyncKeyState(vk[i])&0x8000) now|=1u<<i;
    DWORD down=now&~play.keys; play.keys=now;
    if(down&1) { play.paused=!play.paused; play.step=0; if(play.notice==2&&!play.paused)play.notice=0; }
    if(down&2) { play.paused=1; play.step=1; }
    for(int i=2;i<6;i++) if(down&(1u<<i)) play.speed=100<<(i-2);
    if(down&64) play.fogOff=!play.fogOff;
    if(down&128) play.hideHud=!play.hideHud;
}

static int hookGate(void) {
    if(!play.active) return ((Fn0)FN_TICK_GATE)();
    playKeys();
    DWORD now=GetTickCount();
    if(!play.tickMs||play.tickMs>1000) play.tickMs=60;
    if(play.paused) {
        play.gateClock=now;
        if(play.step&&!play.finished) { play.step=0; *(DWORD*)GATE_LAST=*(DWORD*)GAME_CLOCK; return 1; }
        return 0;
    }
    DWORD iv=play.tickMs*100/(DWORD)play.speed; if(!iv)iv=1;
    if(now-play.gateClock<iv) return 0;
    play.gateClock+=iv;
    if(now-play.gateClock>iv*4) play.gateClock=now;  /* do not race to catch up after a stall */
    *(DWORD*)GATE_LAST=*(DWORD*)GAME_CLOCK;
    return 1;
}

static void shadowText(HDC dc,int x,int y,const WCHAR *t,COLORREF c) {
    int n=(int)wcslen(t);
    SetTextColor(dc,RGB(0,0,0));
    TextOutW(dc,x+1,y+1,t,n); TextOutW(dc,x-1,y+1,t,n); TextOutW(dc,x+1,y-1,t,n); TextOutW(dc,x-1,y-1,t,n);
    SetTextColor(dc,c); TextOutW(dc,x,y,t,n);
}

typedef HRESULT (WINAPI *SurfGetDC)(void*,HDC*);
typedef HRESULT (WINAPI *SurfReleaseDC)(void*,HDC);

/* Rice, wood and upkeep of every player, right aligned below the game clock. The game's own display
 * (top left) shows only the recorded player. */
static void drawResources(HDC dc,int width) {
    static const WCHAR *const head[5]={L"",L"",L"쌀",L"나무",L"전비"};   /* 쌀 나무 전비 */
    static const int right[5]={0,0,150,90,8};    /* distance of each right edge from the screen edge */
    int y=44; SIZE sz;
    SelectObject(dc,play.small);
    for(int c=2;c<5;c++) {
        GetTextExtentPoint32W(dc,head[c],(int)wcslen(head[c]),&sz);
        shadowText(dc,width-right[c]-sz.cx,y,head[c],RGB(200,200,200));
    }
    y+=16;
    /* Allies (the same alliance number, +5) stand together under a team line as soon as one team has
     * two players; with everybody alone the list is as before. */
    static const COLORREF teamColour[4]={RGB(255,230,150),RGB(150,215,255),RGB(170,240,170),RGB(255,180,170)};
    int order[8],team[8],n=0,teams=0,shared=0;
    for(int i=0;i<8;i++) {
        const BYTE *row=(const BYTE*)(PLAYER_TABLE+i*PLAYER_STRIDE); int k;
        if(row[0]<1||row[0]>3)continue;
        for(k=0;k<n&&((const BYTE*)(PLAYER_TABLE+order[k]*PLAYER_STRIDE))[5]!=row[5];k++);
        if(k<n) { int t=team[k]; shared=1; while(k<n&&team[k]<=t)k++; memmove(order+k+1,order+k,(n-k)*sizeof(int)); memmove(team+k+1,team+k,(n-k)*sizeof(int)); order[k]=i; team[k]=t; }
        else { order[n]=i; team[n]=teams++; }
        n++;
    }
    for(int j=0;j<n;j++) {
        int i=order[j]; const BYTE *row=(const BYTE*)(PLAYER_TABLE+i*PLAYER_STRIDE);
        static const WCHAR *const nation[4]={L"",L"조선",L"일본",L"명"};   /* 조선 일본 명 */
        COLORREF colour=shared?teamColour[team[j]&3]:teamColour[0];
        WCHAR t[5][64];
        if(shared&&(!j||team[j]!=team[j-1])) {
            if(j)y+=4;
            swprintf(t[0],64,L"%d팀",team[j]+1);
            GetTextExtentPoint32W(dc,t[0],(int)wcslen(t[0]),&sz);
            shadowText(dc,width-200-sz.cx,y,t[0],colour);
            for(int x=width-196;x<width-8;x+=2)SetPixel(dc,x,y+7,colour);
            y+=15;
        }
        swprintf(t[1],64,play.names[i][0]?L"%ls (%ls)":L"%ls%ls",play.names[i],nation[row[0]]);
        swprintf(t[2],64,L"%ld",*(LONG*)(row+0x14)); swprintf(t[3],64,L"%ld",*(LONG*)(row+0x18));
        swprintf(t[4],64,L"%ld/%d",*(LONG*)(row+0x1C)+*(short*)(row+0x200C),*(short*)(row+0x2012));
        for(int c=1;c<5;c++) {
            GetTextExtentPoint32W(dc,t[c],(int)wcslen(t[c]),&sz);
            shadowText(dc,width-(c==1?200:right[c])-sz.cx,y,t[c],c==1?colour:RGB(240,240,240));
        }
        y+=16;
    }
}

static void drawOverlay(void) {
    void *surf=*(void**)BACK_SURFACE;
    if(!surf)return;
    void **vt=*(void***)surf;
    HDC dc=NULL;
    if(((SurfGetDC)vt[0x44/4])(surf,&dc)!=0||!dc)return;
    if(!play.font) {
        play.font=CreateFontW(-15,0,0,0,FW_BOLD,0,0,0,HANGEUL_CHARSET,0,0,NONANTIALIASED_QUALITY,0,L"굴림");   /* 굴림 */
        play.small=CreateFontW(-12,0,0,0,FW_NORMAL,0,0,0,HANGEUL_CHARSET,0,0,NONANTIALIASED_QUALITY,0,L"굴림");
    }
    int width=GetDeviceCaps(dc,HORZRES);
    RECT clip; if(GetClipBox(dc,&clip)!=ERROR&&clip.right>0)width=clip.right;
    if(width<1024)width=800;   /* at 800x600 the buffer is a tile wider than the picture */
    SetBkMode(dc,TRANSPARENT);
    HGDIOBJ old=SelectObject(dc,play.font);
    drawResources(dc,width);
    /* No playback bar (the viewer asked for a clean picture); only why playback stopped, for a moment. */
    if(!play.notice)play.noticeSince=0;
    else {
        if(!play.noticeSince)play.noticeSince=GetTickCount()|1;
        if(GetTickCount()-play.noticeSince<6000) {
            SelectObject(dc,play.font);
            const WCHAR *msg=play.notice==1?L"리플레이가 끝났습니다. 게임 메뉴에서 나가세요."
                :L"기록과 게임 상태가 달라져 재생을 멈췄습니다 (Space: 계속)";
            SIZE sz; GetTextExtentPoint32W(dc,msg,(int)wcslen(msg),&sz);
            shadowText(dc,(width-sz.cx)/2,200,msg,play.notice==1?RGB(140,230,140):RGB(255,120,100));
        }
    }
    SelectObject(dc,old);
    ((SurfReleaseDC)vt[0x68/4])(surf,dc);
}

static int hookPresent(void) {
    if(play.active&&play.hideHud) *(WORD*)TOOLTIP_FLAG=0;
    else if(play.active) drawOverlay();
    return ((Fn0)FN_PRESENT)();
}


/* Playback goes from the main menu through the load screen without running either of them, so what
 * they do when they are left has to be done here. Otherwise their pictures stay loaded and the next
 * menu that wants the same slot complains: the game menu (Esc) at the end of a replay showed a
 * message box "GAMEMENU000" (0x493FF0: picture 0x9E1DE0 still loaded), a second load screen
 * "GAMEMENU0000001" (0x4D60B0).
 *   0x4950D0  what the main menu (0x494BC0) calls at 0x4950B4 once an entry was chosen
 *   0x4D6BE0  what the load screen (0x493D81) calls once a save was chosen */
#define FN_TITLE_LEAVE  0x004950D0u
#define FN_LOAD_LEAVE   0x004D6BE0u
static int menuLeave;   /* both are the code we expect */
static void menuLeaveInstall(void) {
    static const BYTE title[6]={0xB9,0xA0,0x0F,0x05,0x01,0xE8},load[6]={0xB9,0x78,0x62,0x08,0x01,0xE9};
    menuLeave=!memcmp((void*)FN_TITLE_LEAVE,title,6)&&!memcmp((void*)FN_LOAD_LEAVE,load,6);
    if(!menuLeave)logLine("replay: unexpected code where the menus are left; a message box may show after a replay");
}

static int hookTitleMenu(void) {
    crashAlive();
    if(!play.pending)pollRequest();
    if(play.pending==1) {
        play.pending=2; logLine("replay: opening the load screen");
        if(menuLeave)((void(*)(void))FN_TITLE_LEAVE)();
        return TITLE_CODE_LOAD;
    }
    static int testDone;
    if(!testDone) {  /* test hook: ESL_REPLAY_TEST_MENU=<title code> picks a menu entry once */
        char v[16]=""; testDone=1;
        if(GetEnvironmentVariableA("ESL_REPLAY_TEST_MENU",v,sizeof v)&&atoi(v)>0) { logLine("replay: test menu %s",v); return atoi(v); }
    }
    return ((Fn0)FN_TITLE_MENU)();
}

static int hookLoadDialog(void) {
    if(play.pending==2) {
        play.pending=0;
        int loaded=((FnSlot)FN_LOAD)(SLOT_PLAY);
        if(loaded&&menuLeave)((void(*)(void))FN_LOAD_LEAVE)();
        if(play.bootOnly&&loaded) { logLine("replay: test boot loaded"); return 3; }
        if(!play.bootOnly&&loaded) {
            play.active=1; play.finished=0; play.cur=play.hcur=0; play.lastTick=0xFFFFFFFFu;
            play.checks=play.bad=play.firstBad=play.streak=play.diverged=0; memset(play.chunkBad,0,sizeof play.chunkBad);
            play.paused=play.step=play.notice=0; play.speed=100; play.keys=0; play.fogOff=1; play.hideHud=0;
            { char v[16]=""; GetEnvironmentVariableA("ESL_REPLAY_SPEED",v,sizeof v); int sp=atoi(v); if(sp>=25&&sp<=1600)play.speed=sp; }
            play.tickMs=((FnThisRet)FN_TICK_MS)((void*)TICK_MS_OBJ); play.gateClock=GetTickCount();

            logLine("replay: playback started at tick %lu",*(DWORD*)TICK);
            return 3;
        }
        logLine("replay: loading the start state failed");
    }
    return ((Fn0)FN_LOAD_DIALOG)();
}

static int hookSavePath(int slot,char *buf) {
    if(slot==SLOT_RECORD&&rec.pathA[0]) { strcpy(buf,rec.pathA); return 1; }
    if(slot==SLOT_PLAY&&play.pathA[0]) { strcpy(buf,play.pathA); return 1; }
    return ((FnPath)FN_SAVE_PATH)(slot,buf);
}

static int hookMenuLoad(int slot) {
    revealOff();
    int r=((FnSlot)FN_LOAD)(slot);
    if(r) { recordFinish("game loaded"); playStop("ended by a load"); }
    return r;
}

void replayOnTitle(void) {
    if(!installed)return;
    fogGrid=NULL; unitSaved=0;  /* the battle is gone; nothing to put back */
    recordFinish("back to menu");
    if(play.active)playStop("ended at the main menu");
}

static int crashed;
void replayShutdown(void) {
    if(!installed)return;
    if(crashed) {   /* the journal holds the recording: the next start turns it into a replay */
        if(rec.journal) { CloseHandle(rec.journal); rec.journal=NULL; }
        rec.active=0; play.active=play.pending=0;
        return;
    }
    revealOff();
    recordFinish("game closed");
    syncEnd("game closed");
    playStop("ended by exit");
}

/* Called from the crash record (esl_crash.c), on the failing thread. Writes what is recorded so far to
 * the journal and keeps a copy of the save this battle started from (the newest three), so a crash
 * that repeats can be looked at even when the recording itself is too short to keep. */
#define CRASH_KEEP 3
void replayOnCrash(void) {
    if(!installed||crashed)return;
    crashed=1;
    logLine("crash: %s, battle tick %lu..%lu, %lu commands",play.active?"playing a replay":rec.active?"recording":"not recording",
        rec.active?rec.s.startTick:0,rec.active?rec.s.lastTick:0,rec.active?rec.s.cmds.n/(DWORD)sizeof(Cmd):0);
    if(!rec.active)return;
    journalFlush();
    if(rec.journal)FlushFileBuffers(rec.journal);
    WCHAR dir[MAX_PATH],to[MAX_PATH],pat[MAX_PATH];
    if(!dataDir(dir,L"crash"))return;
    /* names sort by time: remove all but the newest CRASH_KEEP-1 before adding one */
    WCHAR names[32][40]; int n=0;
    swprintf(pat,MAX_PATH,L"%ls\\start-*.sav",dir);
    WIN32_FIND_DATAW fd; HANDLE fh=FindFirstFileW(pat,&fd);
    if(fh!=INVALID_HANDLE_VALUE) {
        do if(n<32&&wcslen(fd.cFileName)<40)wcscpy(names[n++],fd.cFileName); while(FindNextFileW(fh,&fd));
        FindClose(fh);
    }
    for(int i=0;i<n;i++) {
        int newer=0;
        for(int k=0;k<n;k++)if(wcscmp(names[k],names[i])>0)newer++;
        if(newer>=CRASH_KEEP-1) { swprintf(to,MAX_PATH,L"%ls\\%ls",dir,names[i]); DeleteFileW(to); }
    }
    SYSTEMTIME t; GetLocalTime(&t);
    swprintf(to,MAX_PATH,L"%ls\\start-%04d%02d%02d-%02d%02d%02d-tick%lu.sav",dir,t.wYear,t.wMonth,t.wDay,t.wHour,t.wMinute,t.wSecond,rec.s.startTick);
    if(CopyFileW(rec.pathW,to,FALSE))logLine("crash: start save of this battle kept as %ls",to);
}

static int detourExec(void) {
    static const BYTE expect[6]={0x8B,0x15,0xB8,0x24,0x89,0x00};
    BYTE *p=(BYTE*)DETOUR_EXEC; DWORD old;
    if(memcmp(p,expect,6))return 0;
    if(!VirtualProtect(p,6,PAGE_EXECUTE_READWRITE,&old))return 0;
    p[0]=0xE9; *(LONG*)(p+1)=(LONG)((DWORD)eslExecStub-(DETOUR_EXEC+5)); p[5]=0x90;
    VirtualProtect(p,6,old,&old);
    FlushInstructionCache(GetCurrentProcess(),p,6);
    return 1;
}

void replayInstall(void) {
    struct { DWORD site,expect; void *hook; } s[]={
        {SITE_CONSUMER,  FN_CONSUMER,    (void*)hookConsumer},
        {SITE_BATTLE,    FN_BATTLE_FRAME,(void*)hookBattleFrame},
        {SITE_TITLE_MENU,FN_TITLE_MENU,  (void*)hookTitleMenu},
        {SITE_LOAD_DLG,  FN_LOAD_DIALOG, (void*)hookLoadDialog},
        {SITE_PATH_SAVE, FN_SAVE_PATH,   (void*)hookSavePath},
        {SITE_PATH_LOAD, FN_SAVE_PATH,   (void*)hookSavePath},
        {SITE_MENU_LOAD, FN_LOAD,        (void*)hookMenuLoad},
        {SITE_TICK_GATE, FN_TICK_GATE,   (void*)hookGate},
        {SITE_PRESENT,   FN_PRESENT,     (void*)hookPresent},
        {SITE_MINIMAP,   FN_MINIMAP,     (void*)hookMinimap},
    };
    for(unsigned i=0;i<sizeof s/sizeof *s;i++) {
        DWORD t;
        if(!callTarget(s[i].site,&t)||t!=s[i].expect) { logLine("replay: unexpected code at %08lX; replay disabled",s[i].site); return; }
    }
    WCHAR dir[MAX_PATH];
    if(!dataDir(dir,L"tmp")) { logLine("replay: no data folder; replay disabled"); return; }
    char name[64]; sprintf(name,"rec-%lu.dat",GetCurrentProcessId());
    if(!ansiPath(dir,name,rec.pathA)) { logLine("replay: data path too long; replay disabled"); return; }
    swprintf(rec.pathW,MAX_PATH,L"%ls\\rec-%lu.dat",dir,GetCurrentProcessId());
    if(!detourExec()) { logLine("replay: unexpected code at %08lX; replay disabled",DETOUR_EXEC); return; }
    if(!patchClockReads()) logLine("replay: alert clock not patched (unexpected code); alerts may cause false desync reports");
    for(unsigned i=0;i<sizeof s/sizeof *s;i++)
        if(!patchCall(s[i].site,s[i].hook)) { logLine("replay: patch failed at %08lX",s[i].site); return; }
    sprintf(name,"Local\\ESL.Launcher.PlayReplay.%lu",GetCurrentProcessId());
    play.requestEvent=CreateEventA(NULL,FALSE,FALSE,name);
    installSpectator();
    static const BYTE clear[5]={0xA1,0x98,0x95,0x66,0x00};
    battleClear=(void(*)(void))detourEntry(FN_BATTLE_CLEAR,clear,5,(void*)hookBattleClear);
    if(!battleClear)logLine("replay: unexpected code at the end of the battle; replays carry no result");
    installed=1;
    menuLeaveInstall();
    syncInstall();
    recoverJournals();

    char flag[8]="";
    GetEnvironmentVariableA("ESL_REPLAY_RECORD",flag,sizeof flag);
    rec.enabled=flag[0]=='1';
    WCHAR file[MAX_PATH];
    DWORD n=GetEnvironmentVariableW(L"ESL_REPLAY_PLAY",file,MAX_PATH);
    if(n&&n<MAX_PATH)playOpen(file);
    else if((n=GetEnvironmentVariableW(L"ESL_REPLAY_BOOT",file,MAX_PATH))&&n<MAX_PATH) { play.bootOnly=playOpen(file); }
    flag[0]=0; GetEnvironmentVariableA("ESL_REPLAY_DUMP",flag,sizeof flag); dumpTick=strtoul(flag,NULL,10);
    flag[0]=0; GetEnvironmentVariableA("ESL_REPLAY_TEST_STOP",flag,sizeof flag); testStopTick=strtoul(flag,NULL,10);
    flag[0]=0; GetEnvironmentVariableA("ESL_REPLAY_TEST_RECPLAY",flag,sizeof flag); testRecPlay=flag[0]=='1';
    flag[0]=0; GetEnvironmentVariableA("ESL_REPLAY_TEST_SOUND",flag,sizeof flag); testSound=flag[0]=='1';
    logLine("replay: installed (record %s)",rec.enabled?"on":"off");
}
