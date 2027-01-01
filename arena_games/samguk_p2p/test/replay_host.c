/* 시험용 '게임': 리플레이 기록·재생 코드(../replay.c)를 가짜 게임에 붙여 돌린다.
 *
 * 가짜 게임 = 진짜 게임과 같은 주소 배치(옮긴 값 rp_delta)의 메모리 + 진짜와 같은 자리의 call 명령. replay.c 는 그 call 을 받아 일한다.
 *   replay_host record <게임 폴더>   인터넷 대전을 흉내 내 명령을 실행한다 → 기록 파일 (SAMGUK_REPLAY_DIR)
 *   replay_host play <게임 폴더>     메뉴 → 전투(혼자하기 흐름)를 흉내 낸다 → 기록을 재생 (SAMGUK_REPLAY_PLAY)
 * 실행한 명령·플레이어 빼기·끝 상태를 표준 출력에 적는다 — 시험(tests/test_samguk_replay.py)이 두 출력이 같은지 본다.
 * Windows 에서는 진짜 Win32 로, 그 밖에서는 test/windows.h (흉내) 로 빌드한다.
 */
#define RP_TEST
#include "../replay.c"
#include <stdio.h>
#include <stdlib.h>

#define SPAN 0x270000u
static BYTE *mem;
static int drift, builds, consumes, panel_seen = -1;
static BYTE *world;                      /* 가짜 '게임 상태' 64바이트 (유닛 배열 자리) */

static void thunk(DWORD at, void *fn) { BYTE *p = (BYTE *)A(at); p[0] = 0xB8; *(DWORD *)(p + 1) = (DWORD)fn; p[5] = 0xFF; p[6] = 0xE0; }
static void site(DWORD at, DWORD target, int args)
{
    BYTE *p = (BYTE *)A(at);
    int i;
    for (i = 0; i < args; i++) { BYTE *q = p - 4 * (args - i); q[0] = 0xFF; q[1] = 0x74; q[2] = 0x24; q[3] = (BYTE)(4 * args); }
    p[0] = 0xE8;
    *(int *)(p + 1) = (int)(A(target) - (A(at) + 5));
    if (args) { p[5] = 0x83; p[6] = 0xC4; p[7] = (BYTE)(4 * args); p[8] = 0xC3; }
    else p[5] = 0xC3;
}
static int run0(DWORD at) { return ((int(__cdecl *)(void))A(at))(); }
static int run1(DWORD at, int a) { return ((int(__cdecl *)(int))(A(at) - 4))(a); }
static int run2(DWORD at, int a, BYTE *b) { return ((int(__cdecl *)(int, BYTE *))(A(at) - 8))(a, b); }

static void native(char *path)             /* 게임식 경로(\) → 이 OS 의 경로 */
{
#ifndef _WIN32
    int i;
    for (i = 0; path[i]; i++) if (path[i] == '\\') path[i] = '/';
#else
    (void)path;
#endif
}

static void save_name(char *out, const char *name)
{
    sprintf(out, "%s\\Save\\%s.sav", G_DIR, name);
    native(out);
}

/* 진짜 게임처럼: 전투를 준비할 때(새 게임·불러오기 모두) 맵 정보 묶음 앞쪽의 경로로 맵 파일을 연다 */
static int open_map(void)
{
    char path[600];
    FILE *f;
    int c, sum = 0;
    strcpy(path, (const char *)G_MAP);
    native(path);
    f = fopen(path, "rb");
    if (!f) { printf("FAIL map %s\n", (const char *)G_MAP); return 0; }
    while ((c = fgetc(f)) != EOF) sum = (sum * 31 + c) & 0xFF;
    fclose(f);
    world[63] = (BYTE)sum;
    return 1;
}

/* 저장 파일의 앞부분은 진짜와 같은 배치: [자리][임무][임무 0 이면 맵 정보 0x132 (0x12E = 게임 종류 값)] 그 뒤 가짜 상태 64바이트 */
static int __cdecl g_save(const char *name, int flag)
{
    char path[600];
    FILE *f;
    (void)flag;
    save_name(path, name);
    f = fopen(path, "wb");
    if (!f) return 0;
    fputc(G_LOCAL, f);
    fputc(G_MISSION, f);
    *(WORD *)(G_MAP + 0x12E) = G_FLAGS;
    fwrite(G_MAP, 1, G_MAP_SIZE, f);
    fwrite(world, 1, 64, f);
    fclose(f);
    return 1;
}

static int g_load(const char *name)
{
    char path[600];
    FILE *f;
    save_name(path, name);
    f = fopen(path, "rb");
    if (!f) return 0;
    G_LOCAL = (signed char)fgetc(f);
    G_MISSION = (BYTE)fgetc(f);
    if (fread((void *)G_MAP, 1, G_MAP_SIZE, f) != G_MAP_SIZE || fread(world, 1, 64, f) != 64) { fclose(f); return 0; }
    fclose(f);
    G_FLAGS = *(WORD *)(G_MAP + 0x12E);
    G_FRAME = 0;
    return open_map();
}

static int __cdecl g_setup(void)
{
    int i;
    if (G_FLAGS & 1) {
        G_FLAGS &= ~1;
        G_STATE = 0x43;
        if (!g_load(G_NAME)) { printf("FAIL load %s\n", G_NAME); return 0; }
        G_STATE = 2;
        return 1;
    }
    for (i = 0; i < 64; i++) world[i] = (BYTE)(i * 7 + 3);
    G_RNG_SEED = 0x1234;
    G_RNG_COUNT = 5;
    return open_map();
}

static int __cdecl g_exec(int slot, BYTE *p)
{
    DWORD op = *(DWORD *)p & 0xFF00;
    if (op == 0x8000 || op == 0x8400) return 0;
    if (op >= 0x8100) { world[8 + (slot & 7)] = 0xFE; printf("L %lu %d\n", (unsigned long)G_FRAME, slot); return 0; }
    world[slot & 7] += p[9];
    G_RNG_SEED = G_RNG_SEED * 1103515245u + 12345u + p[9] + (drift && G_FRAME >= 30 ? 1 : 0);
    G_RNG_COUNT++;
    printf("X %lu %d %04lX %d %d %08lX\n", (unsigned long)G_FRAME, slot, (unsigned long)op, p[8], p[9], (unsigned long)G_RNG_SEED);
    return 0;
}

static int __cdecl g_drop(int slot)       /* 게임의 441310 처럼: 상태 0xFE, 모두와 동맹 */
{
    int i;
    BYTE *pl = (BYTE *)(G_PLAYERS + (slot & 7) * G_PLAYER_SIZE);
    world[16 + (slot & 7)] = 0xFD;
    pl[0x1E] = 0xFE;
    *(WORD *)(pl + 0x20) = 0xFFF;
    for (i = 0; i < 8; i++) *(WORD *)(G_PLAYERS + i * G_PLAYER_SIZE + 0x20) |= (WORD)(1 << (slot & 7));
    printf("D %lu %d\n", (unsigned long)G_FRAME, slot);
    return 0;
}
static int __cdecl g_build(void) { builds++; return 1; }
static int __cdecl g_consume(void) { consumes++; return 1; }
static int __cdecl g_panel(void) { panel_seen = G_PANEL; return 0; }
static int __cdecl g_menu(void) { printf("MENU shown\n"); G_STATE = 0xC0; return 0; }
static int __cdecl g_load_ingame(int name) { (void)name; return 0; }

static void packet(BYTE *p, DWORD op, int slot, int len, int value)
{
    memset(p, 0, 64);
    *(DWORD *)p = op | (DWORD)slot;
    *(DWORD *)(p + 4) = G_FRAME;
    p[8] = (BYTE)len;
    p[9] = (BYTE)value;
}

static void ring_push(int slot)             /* 보는 사람이 누른 명령 하나 (재생 때 버려져야 한다) */
{
    DWORD ring = G_RINGS + slot * G_RING_SIZE;
    WORD at = *(WORD *)(ring + 8);
    *(WORD *)(ring + 10 + at * 2) = 1;
    *(BYTE *)(ring + 0x20A + at) = 1;
    *(WORD *)(ring + 8) = (at + 1) & 0x7F;
}

static int __cdecl g_match(void)
{
    BYTE p[64];
    int slot;
    G_FRAME = 0;
    G_STATE = 2;
    if (!run0(0x443115)) { G_STATE = 0x41; return 0; }
    if (G_NETWORK) {                        /* 인터넷 대전: 6프레임마다 묶음 */
        while (G_FRAME < 60) {
            G_FRAME++;
            if (G_FRAME % 6) continue;
            for (slot = 0; slot < 3; slot++) {
                if (world[8 + slot] == 0xFE || world[16 + slot] == 0xFD) continue;
                if ((G_FRAME / 6 + slot) % 3 == 0) { packet(p, 0x0D00, slot, 14, (int)G_FRAME + slot); run2(0x43A12A, slot, p); }
                if (G_FRAME == 24 && slot == 2) { packet(p, 0x0300, slot, 20, 65); run2(0x43A12A, slot, p); }
                if (G_FRAME == 48 && slot == 0) { packet(p, 0x8100, slot, 10, 0); run2(0x43A12A, slot, p); continue; }
                packet(p, 0x8000, slot, 10, 0);
                run2(0x43A12A, slot, p);
            }
            if (G_FRAME == 36) run1(0x439BF9, 2);
        }
    } else {                                /* 혼자하기 흐름 (재생은 이 길로 돈다) */
        G_PANEL = 0x10;
        run0(0x443266);
        while (!(G_STATE & 0x40) && G_FRAME < 1000) {
            G_FRAME++;
            run0(0x442F08);
            ring_push(G_LOCAL);
            if (!run0(0x442F12)) G_STATE = 0x43;
        }
    }
    G_STATE = 0x41;
    return 1;
}

int main(int argc, char **argv)
{
    int i, play;
    DWORD ring;
    if (argc < 3) return 2;
    play = !strcmp(argv[1], "play");
    drift = getenv("HOST_DRIFT") != NULL;
#ifdef _WIN32
    mem = (BYTE *)VirtualAlloc(NULL, SPAN, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
#else
    mem = (BYTE *)mmap(NULL, SPAN, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == (BYTE *)MAP_FAILED) mem = NULL;
#endif
    if (!mem) return 3;
    rp_delta = (DWORD)mem - 0x400000u;
    world = (BYTE *)A(0x49E0B8);
    {
        static const BYTE rng[11] = {0xA1, 0xE8, 0x24, 0x61, 0x00, 0x40, 0xA3, 0xE8, 0x24, 0x61, 0x00};
        memcpy((void *)A(0x4436C0), rng, sizeof rng);
    }
    strcpy((char *)A(0x476930), argv[2]);
    thunk(0x42B250, g_save);   thunk(0x42B890, g_load_ingame);   thunk(0x430B50, g_menu);    thunk(0x63CA10, g_setup);
    thunk(0x443080, g_match);  thunk(0x43A210, g_exec);          thunk(0x439DB0, g_consume); thunk(0x438A90, g_build);
    thunk(0x4243E0, g_panel);  thunk(0x441310, g_drop);
    site(0x44355E, 0x430B50, 0); site(0x443115, 0x63CA10, 0); site(0x443340, 0x63CA10, 0); site(0x44361B, 0x443080, 0);
    site(0x43A12A, 0x43A210, 2); site(0x442F12, 0x439DB0, 0); site(0x442F08, 0x438A90, 0); site(0x443266, 0x4243E0, 0);
    site(0x42DEC8, 0x42B890, 1); site(0x4397EB, 0x441310, 1); site(0x439BF9, 0x441310, 1); site(0x443793, 0x441310, 1);
    for (i = 0; i < 3; i++) {
        BYTE *pl = (BYTE *)(G_PLAYERS + i * G_PLAYER_SIZE);
        pl[0] = (BYTE)i;
        pl[0x1E] = 3;
        sprintf((char *)pl + 8, "player%d", i + 1);
        *(WORD *)(pl + 0x20) = (WORD)(i < 2 ? 3 : 4);          /* 1·2 번이 한편, 3 번은 혼자 */
        *(WORD *)(pl + 0xA0 + 2 * (3 + i)) = (WORD)(5 + i);    /* 남은 유닛 */
    }
    for (i = 3; i < 8; i++) *(BYTE *)(G_PLAYERS + i * G_PLAYER_SIZE + 0x1E) = 0xFF;
    sprintf((char *)G_MAP, "%s\\MISSION\\TestMap.SKM", play ? "C:\\NoSuchFolder" : argv[2]);
    G_LOCAL = 1;
    G_DELAY_NET = 40;
    G_FLAGS = play ? 0 : 0x12;
    G_NETWORK = play ? 0 : 1;
    G_STATE = 0x41;

    samguk_replay_install();
    if (!rp_hooked) { printf("FAIL hooks\n"); return 4; }
    if (play) {
        run0(0x44355E);
        printf("M %02lX %d %s\n", (unsigned long)G_STATE, G_FLAGS & 1, G_STATE == 0x43 ? G_NAME : "-");
    } else {
        G_STATE = 2;
    }
    if (G_STATE == 2 || G_STATE == 0x43) run0(0x44361B);
    ring = G_RINGS + G_LOCAL * G_RING_SIZE;
    printf("W ");
    for (i = 0; i < 24; i++) printf("%02X", world[i]);
    printf("%02X", world[63]);
    printf(" %08lX %lu\n", (unsigned long)G_RNG_SEED, (unsigned long)G_RNG_COUNT);
    printf("E state=%02lX frame=%lu builds=%d consumes=%d panel=%d ring=%d/%d delay=%d flags=%04X local=%d\n", (unsigned long)G_STATE,
           (unsigned long)G_FRAME, builds, consumes, panel_seen, *(WORD *)(ring + 6), *(WORD *)(ring + 8), G_DELAY_SOLO, G_FLAGS, G_LOCAL);
    if (G_STATE == 0x41) { run0(0x44355E); printf("Q %02lX\n", (unsigned long)G_STATE); }
    samguk_replay_close();
    return 0;
}
