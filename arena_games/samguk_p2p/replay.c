/* 삼국통일 리플레이 — 기록·재생 (원본 게임·전용 런처에 없던 기능, 통합런처가 더한 것).
 *
 * 게임(SamKook.exe, SHA-256 39a11e76…)은 혼자하기·인터넷 대전 모두 '명령 묶음'으로 진행한다: 플레이어마다 명령 고리(0x49871C + 1168×자리)가
 * 있고, 프레임의 끝에서 439DB0 이 모든 자리의 명령을 43A210(자리, 명령) 로 실행한다. 난수는 4436C0 하나 (씨앗 6124E0, 횟수 6124E8).
 *
 * 기록 (SAMGUK_REPLAY_DIR):
 *   - 전투 준비(442060)가 끝난 직후·첫 프레임 전에 게임의 저장 함수(42B250)로 '시작 상태'를 만들고 난수를 적어 둔다.
 *   - 43A12A 의 call 43A210 을 받아 실행되는 모든 명령을 (프레임, 자리, 명령 바이트)로 적는다. 자기 자리의 묶음 끝(0x8000)마다 난수 확인값.
 *   - 명령이 아닌 길로 플레이어를 빼는 곳 셋(4397EB 응답 없음 · 439BF9 제외 통보 · 443793 확인값 다름)도 적는다.
 *   - 게임 진행에는 손대지 않는다 (읽기만) → 기록하는 사람과 안 하는 사람이 함께 대전해도 된다.
 * 재생 (SAMGUK_REPLAY_PLAY):
 *   - 메인 메뉴(430B50) 대신 게임의 '저장한 게임 불러오기'와 같은 길로 시작 상태를 불러오고(611E1A |= 1, 상태 0x43), 난수를 되돌린다.
 *   - 혼자하기 프레임(442EEA~)의 명령 만들기(438A90)·실행(439DB0) 자리에서 기록한 명령을 같은 프레임에 같은 순서로 43A210 에 넣는다.
 *     보는 사람이 누른 명령은 버린다. 난수 확인값이 다르면 '어긋남'을 한 번 적는다 (재생은 계속).
 *   - 기록이 끝나면 전투를 끝내고 게임을 닫는다.
 *
 * 고치는 곳은 모두 게임 프로세스 안의 call 5바이트이고, 원래 바이트·대상이 맞을 때만 바꾼다 (다른 판이면 아무것도 하지 않는다).
 * 기록: <폴더>\replay.log. 파일 형식은 아래 REPLAY_HEAD (통합런처 arena_games/samguk_replay.py 가 읽는다).
 */
#include <windows.h>
#include <stdarg.h>
#include <string.h>

#define RP_MAGIC "SGREPLY1"
#define RP_HEAD 1024
#define RP_EXEC 1
#define RP_CHECK 2
#define RP_DROP 3
#define RP_END 4
#define RP_RESULT 5                       /* 끝 표시 뒤에 한 번: 경기가 끝났을 때의 자리 상태·동맹·남은 유닛 (전적용 — 재생은 읽지 않는다) */
#define RP_RESULT_SIZE 50

/* 게임 주소 (정확히 이 판). 시험 프로그램(test/replay_host.c)은 가짜 게임을 다른 주소에 만들어 rp_delta 만큼 옮겨 쓴다. */
#ifdef RP_TEST
static DWORD rp_delta;
#define A(x) ((DWORD)(x) + rp_delta)
#else
#define A(x) ((DWORD)(x))
#endif
#define G_FRAME (*(volatile DWORD *)A(0x5173D0))
#define G_NETWORK (*(volatile DWORD *)A(0x5173E4))
#define G_STATE (*(volatile DWORD *)A(0x611E14))
#define G_FLAGS (*(volatile WORD *)A(0x611E1A))
#define G_RNG_SEED (*(volatile DWORD *)A(0x6124E0))
#define G_RNG_COUNT (*(volatile DWORD *)A(0x6124E8))
#define G_LOCAL (*(volatile signed char *)A(0x59EE52))
#define G_MISSION (*(volatile BYTE *)A(0x59EE50))
#define G_PANEL (*(volatile WORD *)A(0x477FA8))
#define G_DELAY_SOLO (*(volatile BYTE *)A(0x47690A))
#define G_DELAY_NET (*(volatile WORD *)A(0x476904))
#define G_DIR ((const char *)A(0x476930))
#define G_NAME ((char *)A(0x59E550))
#define G_MAP ((const BYTE *)A(0x4779A0))
#define G_MAP_SIZE 0x132
#define G_PLAYERS A(0x49B028)
#define G_PLAYER_SIZE 0x464
#define G_RINGS A(0x49871C)
#define G_RING_SIZE 1168
#define G_OBSERVER ((BYTE *)A(0x63B000))

#define F_RNG A(0x4436C0)
#define F_SAVE A(0x42B250)
#define F_LOAD A(0x42B890)
#define F_MENU A(0x430B50)
#define F_SETUP A(0x442060)
#define F_MATCH A(0x443080)
#define F_EXEC A(0x43A210)
#define F_CONSUME A(0x439DB0)
#define F_BUILD A(0x438A90)
#define F_PANEL A(0x4243E0)
#define F_DROP A(0x441310)

#define S_MENU A(0x44355E)
#define S_SETUP A(0x443115)
#define S_SETUP_AGAIN A(0x443340)
#define S_MATCH A(0x44361B)
#define S_EXEC A(0x43A12A)
#define S_CONSUME A(0x442F12)
#define S_BUILD A(0x442F08)
#define S_PANEL A(0x443266)
#define S_LOAD_INGAME A(0x42DEC8)
static const DWORD S_DROPS[3] = {0x4397EB, 0x439BF9, 0x443793};

#define SAVE_NAME "~arena"
#define MAP_PATH_SIZE 0x100               /* 맵 정보 묶음(0x4779A0) 앞쪽 = 맵 파일의 전체 경로 (게임이 불러올 때 이 경로를 다시 연다) */
#define MAP_LIMIT (8u * 1024 * 1024)

#pragma pack(push, 1)
typedef struct {
    char magic[8];
    DWORD head_size, save_size, network, rng_seed, rng_count, local_slot, game_flags, delay_ms;
    FILETIME started;
    BYTE observer[16];
    BYTE slot_state[8], slot_faction[8];
    char names[8][24];
    char info[160];
    BYTE map[G_MAP_SIZE];
    BYTE mission;
    DWORD map_file_size;                 /* 맵 파일(.SKM) 그대로 — 시작 상태 바로 뒤에 붙는다 (0 = 없음: 임무·읽지 못함) */
} REPLAY_HEAD;
#pragma pack(pop)

typedef int(__cdecl *fn_void)(void);
typedef int(__cdecl *fn_exec)(int, BYTE *);
typedef int(__cdecl *fn_save)(const char *, int);
typedef int(__cdecl *fn_one)(int);

static WCHAR rp_dir[MAX_PATH];           /* 기록 폴더 (끝에 \) — 비어 있으면 기록하지 않는다 */
static WCHAR rp_play[MAX_PATH];          /* 재생할 파일 */
static char rp_info[160];
static int rp_speed = 100;
static int rp_hooked;

static fn_void o_menu, o_setup, o_setup_again, o_match, o_consume, o_build, o_panel;
static fn_exec o_exec;
static fn_one o_drop[3], o_load_ingame;

/* 기록 */
static HANDLE rec_file = INVALID_HANDLE_VALUE;
static BYTE rec_buf[65536];
static DWORD rec_used, rec_flushed_at, rec_started_at, rec_count;
static BYTE rec_slots[8];                /* 시작할 때의 자리 상태 (2 컴퓨터 · 3 사람) */
static BYTE snap_state[8];               /* 마지막으로 본 자리 상태·동맹·유닛 수 (프레임마다 — 전투 뒤 화면이 표를 지우는 경우에 쓴다) */
static WORD snap_ally[8], snap_units[8];
static int snap_have;

/* 재생 */
static BYTE *play_data;
static DWORD play_size, play_at;
static int play_pending, play_active, play_lost, play_done;
static DWORD play_checks, play_execs;

/* ── 기록 글 ─────────────────────────────────────────────────────────────── */
static void rp_log(const char *fmt, ...)
{
    WCHAR path[MAX_PATH + 16];
    char line[512];
    SYSTEMTIME t;
    DWORD done;
    HANDLE f;
    int n;
    va_list ap;
    if (!rp_dir[0]) return;
    GetLocalTime(&t);
    n = wsprintfA(line, "%04d-%02d-%02d %02d:%02d:%02d [%lu] ", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond,
                  (unsigned long)GetCurrentProcessId());
    va_start(ap, fmt);
    n += wvsprintfA(line + n, fmt, ap);
    va_end(ap);
    line[n++] = '\r';
    line[n++] = '\n';
    lstrcpyW(path, rp_dir);
    lstrcatW(path, L"replay.log");
    f = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return;
    WriteFile(f, line, n, &done, NULL);
    CloseHandle(f);
}

static int readable(DWORD address, DWORD size)
{
    MEMORY_BASIC_INFORMATION m;
    if (!VirtualQuery((LPCVOID)address, &m, sizeof m) || m.State != MEM_COMMIT) return 0;
    if (m.Protect & (PAGE_NOACCESS | PAGE_GUARD)) return 0;
    return (DWORD)m.BaseAddress + m.RegionSize >= address + size;
}

static int writable(DWORD address, DWORD size)
{
    MEMORY_BASIC_INFORMATION m;
    if (!VirtualQuery((LPCVOID)address, &m, sizeof m) || m.State != MEM_COMMIT) return 0;
    if (!(m.Protect & (PAGE_READWRITE | PAGE_EXECUTE_READWRITE | PAGE_WRITECOPY | PAGE_EXECUTE_WRITECOPY)) || (m.Protect & PAGE_GUARD)) return 0;
    return (DWORD)m.BaseAddress + m.RegionSize >= address + size;
}

/* ── 시작 상태 파일 (게임의 Save 폴더, 잠깐만 둔다) ─────────────────────────────── */
static void save_path(char *out, int folder)
{
    wsprintfA(out, folder ? "%s\\Save" : "%s\\Save\\" SAVE_NAME ".sav", G_DIR);
}

/* 재생할 때 잠깐 두는 맵 파일 (기록에 든 맵 그대로 — 보는 PC 의 같은 이름 맵과 내용이 달라도 되게) */
static void map_path(char *out, int folder)
{
    wsprintfA(out, folder ? "%s\\MISSION" : "%s\\MISSION\\" SAVE_NAME ".SKM", G_DIR);
}

static BYTE *read_file(const char *path, DWORD limit, DWORD *size);

static BYTE *read_all(HANDLE f, DWORD *size)
{
    DWORD n = GetFileSize(f, NULL), done = 0;
    BYTE *p;
    if (n == INVALID_FILE_SIZE || n == 0 || n > 64u * 1024 * 1024) return NULL;
    p = (BYTE *)HeapAlloc(GetProcessHeap(), 0, n);
    if (!p) return NULL;
    if (!ReadFile(f, p, n, &done, NULL) || done != n) { HeapFree(GetProcessHeap(), 0, p); return NULL; }
    *size = n;
    return p;
}

static BYTE *read_file(const char *path, DWORD limit, DWORD *size)
{
    HANDLE f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    BYTE *p;
    if (f == INVALID_HANDLE_VALUE) return NULL;
    p = read_all(f, size);
    CloseHandle(f);
    if (p && *size > limit) { HeapFree(GetProcessHeap(), 0, p); p = NULL; }
    return p;
}

static int write_file(const char *path, const BYTE *data, DWORD size)
{
    HANDLE f = CreateFileA(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    DWORD done = 0;
    if (f == INVALID_HANDLE_VALUE) return 0;
    WriteFile(f, data, size, &done, NULL);
    CloseHandle(f);
    return done == size;
}

/* ── 기록 ────────────────────────────────────────────────────────────────── */
static void rec_flush(void)
{
    DWORD done;
    if (rec_file != INVALID_HANDLE_VALUE && rec_used) WriteFile(rec_file, rec_buf, rec_used, &done, NULL);
    rec_used = 0;
    rec_flushed_at = GetTickCount();
}

static void rec_put(const void *data, DWORD size)
{
    if (rec_file == INVALID_HANDLE_VALUE) return;
    if (rec_used + size > sizeof rec_buf) rec_flush();
    if (size > sizeof rec_buf) return;
    CopyMemory(rec_buf + rec_used, data, size);
    rec_used += size;
}

/* 플레이어 표(0x464바이트 × 8): +0x1E 상태 (2 컴퓨터 · 3 사람 · 0xFE 나감/전멸 [441310] · 0xFD 연결 끊김), +0x20 동맹 비트(1 << 자리),
   +0xA0 + 2×종류(1~44) = 그 종류의 유닛·건물 수 (게임의 전멸 검사 4488D0 이 보는 값). */
static void read_players(BYTE *state, WORD *ally, WORD *units)
{
    int i, k;
    for (i = 0; i < 8; i++) {
        const BYTE *p = (const BYTE *)(G_PLAYERS + i * G_PLAYER_SIZE);
        DWORD n = 0;
        for (k = 1; k < 0x2D; k++) {
            short v = *(const short *)(p + 0xA0 + 2 * k);
            if (v > 0) n += (DWORD)v;
        }
        state[i] = p[0x1E];
        ally[i] = *(const WORD *)(p + 0x20);
        units[i] = n > 0xFFFF ? 0xFFFF : (WORD)n;
    }
}

static void snap_players(void)
{
    read_players(snap_state, snap_ally, snap_units);
    snap_have = 1;
}

static void rec_end(const char *why)
{
    BYTE r[1 + 4 + 4 + 8], x[RP_RESULT_SIZE];
    BYTE state[8];
    WORD ally[8], units[8];
    int i, live = 1;
    if (rec_file == INVALID_HANDLE_VALUE) return;
    read_players(state, ally, units);
    for (i = 0; i < 8; i++)               /* 참가한 자리의 상태가 게임이 쓰는 값이 아니면 표가 이미 지워진 것 → 마지막으로 본 값 */
        if ((rec_slots[i] == 2 || rec_slots[i] == 3) && state[i] != 2 && state[i] != 3 && state[i] != 0xFD && state[i] != 0xFE) live = 0;
    if (!live && snap_have) {
        CopyMemory(state, snap_state, 8);
        CopyMemory(ally, snap_ally, sizeof ally);
        CopyMemory(units, snap_units, sizeof units);
    }
    r[0] = RP_END;
    *(DWORD *)(r + 1) = G_FRAME;
    *(DWORD *)(r + 5) = GetTickCount() - rec_started_at;
    CopyMemory(r + 9, state, 8);
    rec_put(r, sizeof r);
    ZeroMemory(x, sizeof x);
    x[0] = RP_RESULT;
    *(DWORD *)(x + 1) = G_FRAME;
    x[5] = (BYTE)(live ? 0 : snap_have ? 1 : 2);
    CopyMemory(x + 6, state, 8);
    CopyMemory(x + 14, ally, 16);
    CopyMemory(x + 30, units, 16);
    *(DWORD *)(x + 46) = G_STATE;
    rec_put(x, sizeof x);
    rec_flush();
    CloseHandle(rec_file);
    rec_file = INVALID_HANDLE_VALUE;
    rp_log("record: end (%s) frame %lu, %lu commands", why, (unsigned long)G_FRAME, (unsigned long)rec_count);
}

static void rec_begin(void)
{
    static REPLAY_HEAD head;
    char path[MAX_PATH + 32];
    WCHAR out[MAX_PATH + 64];
    SYSTEMTIME t;
    BYTE *save, *map = NULL;
    DWORD size = 0, map_size = 0, done;
    int i;

    rec_end("new match");
    if (!rp_dir[0] || play_pending || play_active) return;

    ZeroMemory(&head, sizeof head);
    CopyMemory(head.magic, RP_MAGIC, 8);
    head.head_size = RP_HEAD;
    head.network = G_NETWORK ? 1 : 0;
    head.rng_seed = G_RNG_SEED;          /* 저장 함수는 난수를 건드리지 않는다 (파일 쓰기뿐) — 그래도 먼저 적는다 */
    head.rng_count = G_RNG_COUNT;
    head.local_slot = (DWORD)(int)G_LOCAL;
    head.delay_ms = head.network ? (G_DELAY_NET & 0xFF) : G_DELAY_SOLO;
    GetSystemTimeAsFileTime(&head.started);
    if (readable((DWORD)G_OBSERVER, 16)) CopyMemory(head.observer, G_OBSERVER, 16);
    for (i = 0; i < 8; i++) {
        const BYTE *p = (const BYTE *)(G_PLAYERS + i * G_PLAYER_SIZE);
        head.slot_faction[i] = p[0];
        head.slot_state[i] = p[0x1E];
        rec_slots[i] = p[0x1E];
        lstrcpynA(head.names[i], (const char *)p + 8, 22);
    }
    lstrcpynA(head.info, rp_info, sizeof head.info);
    head.mission = G_MISSION;

    if (!((fn_save)F_SAVE)(SAVE_NAME, 0)) { rp_log("record: the game could not write the start state"); return; }
    head.game_flags = G_FLAGS;
    CopyMemory(head.map, G_MAP, G_MAP_SIZE);
    save_path(path, 0);
    save = read_file(path, 64u * 1024 * 1024, &size);
    DeleteFileA(path);
    if (!save) { rp_log("record: start state file missing (%s)", path); return; }
    head.save_size = size;
    /* 맵 파일도 넣는다: 게임은 불러올 때 맵 파일을 다시 읽는다 (다른 PC·다른 폴더·맵이 바뀐 뒤에도 재생되게) */
    if (!head.mission && (head.game_flags & 2) && head.map[0] && !head.map[MAP_PATH_SIZE - 1])
        map = read_file((const char *)head.map, MAP_LIMIT, &map_size);
    head.map_file_size = map ? map_size : 0;

    GetLocalTime(&t);
    wsprintfW(out, L"%sreplay-%04d%02d%02d-%02d%02d%02d.sgreplay.raw", rp_dir, t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond);
    rec_file = CreateFileW(out, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (rec_file == INVALID_HANDLE_VALUE) {
        rp_log("record: cannot create the replay file (error %lu)", (unsigned long)GetLastError());
    } else {
        BYTE pad[RP_HEAD];
        ZeroMemory(pad, sizeof pad);
        CopyMemory(pad, &head, sizeof head);
        WriteFile(rec_file, pad, sizeof pad, &done, NULL);
        WriteFile(rec_file, save, size, &done, NULL);
        if (map) WriteFile(rec_file, map, map_size, &done, NULL);
        rec_used = 0;
        rec_count = 0;
        snap_have = 0;
        rec_started_at = rec_flushed_at = GetTickCount();
        rp_log("record: start (network %lu, slot %ld, start state %lu bytes, map %lu bytes, rng %08lX/%lu)", (unsigned long)head.network,
               (long)(int)head.local_slot, (unsigned long)size, (unsigned long)head.map_file_size, (unsigned long)head.rng_seed,
               (unsigned long)head.rng_count);
    }
    HeapFree(GetProcessHeap(), 0, save);
    if (map) HeapFree(GetProcessHeap(), 0, map);
}

/* ── 재생 ────────────────────────────────────────────────────────────────── */
static const REPLAY_HEAD *play_head(void) { return (const REPLAY_HEAD *)play_data; }

static int play_load(void)
{
    HANDLE f = CreateFileW(rp_play, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    const REPLAY_HEAD *h;
    if (f == INVALID_HANDLE_VALUE) { rp_log("play: cannot open the replay (error %lu)", (unsigned long)GetLastError()); return 0; }
    play_data = read_all(f, &play_size);
    CloseHandle(f);
    h = play_head();
    if (!play_data || play_size < RP_HEAD || memcmp(h->magic, RP_MAGIC, 8) || h->head_size != RP_HEAD || h->save_size == 0 ||
        h->save_size > play_size - RP_HEAD || h->map_file_size > play_size - RP_HEAD - h->save_size) {
        rp_log("play: not a replay file");
        return 0;
    }
    play_at = RP_HEAD + h->save_size + h->map_file_size;
    return 1;
}

/* 시작 상태를 게임의 Save 폴더에 놓는다 → 게임의 불러오기가 읽는다.
 * 저장 파일 = [자리 1][임무 1][임무 0 이면 맵 정보 0x132 — 앞쪽이 맵 파일 경로] … 게임은 불러올 때 그 경로의 맵 파일을 다시 연다
 * (441E50 → 415FE0 → 415850). 기록한 PC 의 경로 그대로면 다른 PC·다른 폴더에서 열리지 않으므로 경로를 지금 게임 폴더로 바꾼다:
 * 기록에 맵 파일이 들어 있으면 그것을 MISSION\~arena.SKM 으로 놓고 그 경로를, 없으면 같은 이름의 맵을 가리키게. */
static int play_place_save(void)
{
    const REPLAY_HEAD *h = play_head();
    BYTE *save = play_data + RP_HEAD;
    char path[MAX_PATH + 32];
    if (h->save_size > 2 + G_MAP_SIZE && save[1] == 0) {
        char *stored = (char *)save + 2, fresh[MAX_PATH + 32];
        fresh[0] = 0;
        if (h->map_file_size) {
            map_path(path, 1);
            CreateDirectoryA(path, NULL);
            map_path(fresh, 0);
            if (!write_file(fresh, save + h->save_size, h->map_file_size)) {
                rp_log("play: cannot write the map (%s, error %lu)", fresh, (unsigned long)GetLastError());
                return 0;
            }
        } else if (!stored[MAP_PATH_SIZE - 1]) {
            const char *name = stored, *p;
            for (p = stored; *p; p++)
                if (*p == '\\' || *p == '/') name = p + 1;
            if (*name && lstrlenA(G_DIR) + lstrlenA(name) + 10 < MAP_PATH_SIZE) wsprintfA(fresh, "%s\\MISSION\\%s", G_DIR, name);
            if (fresh[0] && GetFileAttributesA(fresh) == INVALID_FILE_ATTRIBUTES) {
                rp_log("play: the map is not in this game folder (%s)", fresh);
                return 0;
            }
        }
        if (fresh[0] && lstrlenA(fresh) < MAP_PATH_SIZE) {
            ZeroMemory(stored, MAP_PATH_SIZE);
            lstrcpyA(stored, fresh);
        }
    }
    save_path(path, 1);
    CreateDirectoryA(path, NULL);
    save_path(path, 0);
    if (!write_file(path, save, h->save_size)) {
        rp_log("play: cannot write the start state (%s, error %lu)", path, (unsigned long)GetLastError());
        return 0;
    }
    return 1;
}

static void play_remove_files(void)
{
    char path[MAX_PATH + 32];
    save_path(path, 0);
    DeleteFileA(path);
    map_path(path, 0);
    DeleteFileA(path);
}

static void rings_clear(void)
{
    int s;
    for (s = 0; s < 8; s++) {
        DWORD ring = G_RINGS + s * G_RING_SIZE;
        WORD at = *(WORD *)(ring + 6) & 0x7F, end = *(WORD *)(ring + 8) & 0x7F;
        while (at != end) {
            *(WORD *)(ring + 10 + at * 2) = 0;
            *(BYTE *)(ring + 0x20A + at) = 0;
            at = (at + 1) & 0x7F;
        }
        *(WORD *)(ring + 6) = end;
    }
}

static void play_finish(const char *why)
{
    if (!play_active) return;
    play_active = 0;
    play_done = 1;
    rp_log("play: end (%s) frame %lu, %lu commands, %lu checks, %s", why, (unsigned long)G_FRAME, (unsigned long)play_execs,
           (unsigned long)play_checks, play_lost ? "OUT OF SYNC" : "in sync");
    G_STATE = 0x43;                        /* 게임의 '전투 나가기' */
}

/* 이 프레임의 기록을 순서대로 실행한다 */
static void play_frame(void)
{
    static BYTE packet[512];
    DWORD frame = G_FRAME;
    rings_clear();
    for (;;) {
        const BYTE *r = play_data + play_at;
        DWORD left = play_size - play_at;
        if (left < 5) { play_finish("record stops here"); return; }
        if (*(const DWORD *)(r + 1) > frame) return;              /* 아직 그 프레임이 아니다 (끝 표시도 제 프레임에서) */
        if (r[0] == RP_EXEC) {
            DWORD len;
            if (left < 7 || left < 7u + r[6]) { play_finish("record stops here"); return; }
            len = r[6];
            ZeroMemory(packet, sizeof packet);
            CopyMemory(packet, r + 7, len);
            play_at += 7 + len;
            if (len >= 4) {
                DWORD op = *(DWORD *)packet & 0xFF00;
                if (op != 0x8000 && op != 0x8400) {       /* 묶음 끝·확인값: 대전 지연 계산뿐 */
                    ((fn_exec)F_EXEC)((int)(signed char)r[5], packet);
                    play_execs++;
                }
            }
        } else if (r[0] == RP_CHECK) {
            if (left < 13) { play_finish("record stops here"); return; }
            play_at += 13;
            play_checks++;
            if (!play_lost && (*(const DWORD *)(r + 5) != G_RNG_SEED || *(const DWORD *)(r + 9) != G_RNG_COUNT)) {
                play_lost = 1;
                rp_log("play: OUT OF SYNC at frame %lu (recorded rng %08lX/%lu, now %08lX/%lu)", (unsigned long)frame,
                       (unsigned long)*(const DWORD *)(r + 5), (unsigned long)*(const DWORD *)(r + 9), (unsigned long)G_RNG_SEED,
                       (unsigned long)G_RNG_COUNT);
            }
        } else if (r[0] == RP_DROP) {
            if (left < 6) { play_finish("record stops here"); return; }
            play_at += 6;
            ((fn_one)F_DROP)((int)(signed char)r[5]);
        } else {
            play_finish(r[0] == RP_END ? "end of record" : "unknown record");
            return;
        }
    }
}

/* ── 받는 함수 ───────────────────────────────────────────────────────────── */
static DWORD seen_menu, seen_setup;       /* 게임이 어디까지 갔는지 (닫힐 때 적는다 — 뜨자마자 꺼지는 PC 를 가르기 위해) */

static int __cdecl h_menu(void)
{
    seen_menu++;
    if (play_pending && play_place_save()) {
        lstrcpyA(G_NAME, SAVE_NAME);
        G_NETWORK = 0;
        G_FLAGS |= 1;                       /* 메인 메뉴의 '불러오기'와 같은 값 (430F5E) */
        G_MISSION = 0;
        G_STATE = 0x43;
        rp_log("play: loading the start state");
        return 0;
    }
    if (play_pending || play_done) {        /* 재생이 끝났거나 시작하지 못했다 → 게임을 닫는다 */
        if (play_pending) play_remove_files();
        play_pending = 0;
        G_STATE = 0xC0;
        return 0;
    }
    return o_menu();
}

static int after_setup(int ok)
{
    if (play_pending) {
        const REPLAY_HEAD *h = play_head();
        play_pending = 0;
        play_remove_files();
        if (!ok) { rp_log("play: the game could not start the match"); play_done = 1; return ok; }
        G_RNG_SEED = h->rng_seed;
        G_RNG_COUNT = h->rng_count;
        if (writable((DWORD)G_OBSERVER, 16)) CopyMemory(G_OBSERVER, h->observer, 9);   /* 관전자 자리·켜짐 (관전자 패치) */
        if (h->delay_ms) {
            DWORD ms = h->delay_ms * 100u / (DWORD)(rp_speed > 0 ? rp_speed : 100);
            G_DELAY_SOLO = (BYTE)(ms < 1 ? 1 : ms > 255 ? 255 : ms);
        }
        play_active = 1;
        play_lost = 0;
        play_checks = play_execs = 0;
        rp_log("play: start (recorded slot %ld, now %ld, rng %08lX/%lu)", (long)(int)h->local_slot, (long)G_LOCAL,
               (unsigned long)h->rng_seed, (unsigned long)h->rng_count);
    } else if (ok) {
        rec_begin();
    }
    return ok;
}

static int __cdecl h_setup(void)
{
    seen_setup++;
    if (play_pending) lstrcpyA(G_NAME, SAVE_NAME);
    return after_setup(o_setup());
}

static int __cdecl h_setup_again(void)
{
    return after_setup(o_setup_again());
}

static int __cdecl h_match(void)
{
    int r = o_match();
    rec_end("match over");
    if (play_active) play_finish("match over");
    if (play_done) G_STATE = 0xC0;         /* 재생이 끝나면 게임을 닫는다 (메인 루프의 끝내기 값) */
    return r;
}

static int __cdecl h_exec(int slot, BYTE *packet)
{
    if (rec_file != INVALID_HANDLE_VALUE && packet) {
        DWORD op = *(DWORD *)packet & 0xFF00, len = packet[8];
        BYTE r[7];
        if (len < 9) len = 9;
        *(DWORD *)(r + 1) = G_FRAME;
        if (op == 0x8000) {
            if ((signed char)slot == G_LOCAL) {
                BYTE c[13];
                c[0] = RP_CHECK;
                *(DWORD *)(c + 1) = G_FRAME;
                *(DWORD *)(c + 5) = G_RNG_SEED;
                *(DWORD *)(c + 9) = G_RNG_COUNT;
                rec_put(c, sizeof c);
                snap_players();
                if (GetTickCount() - rec_flushed_at > 3000) rec_flush();
            }
        } else {
            r[0] = RP_EXEC;
            r[5] = (BYTE)slot;
            r[6] = (BYTE)len;
            rec_put(r, sizeof r);
            rec_put(packet, len);
            rec_count++;
        }
    }
    return o_exec(slot, packet);
}

static void rec_drop(int slot)
{
    BYTE r[6];
    if (rec_file == INVALID_HANDLE_VALUE) return;
    r[0] = RP_DROP;
    *(DWORD *)(r + 1) = G_FRAME;
    r[5] = (BYTE)slot;
    rec_put(r, sizeof r);
    if (snap_have && (unsigned)slot < 8) snap_state[slot] = 0xFE;
    rp_log("record: player slot %d removed at frame %lu", (int)(signed char)slot, (unsigned long)G_FRAME);
}

static int __cdecl h_drop0(int slot) { rec_drop(slot); return o_drop[0](slot); }
static int __cdecl h_drop1(int slot) { rec_drop(slot); return o_drop[1](slot); }
static int __cdecl h_drop2(int slot) { rec_drop(slot); return o_drop[2](slot); }

static int __cdecl h_consume(void)
{
    if (!play_active) return o_consume();
    play_frame();
    return 1;
}

static int __cdecl h_build(void)
{
    return play_active ? 1 : o_build();
}

static int __cdecl h_panel(void)
{
    if (play_active) G_PANEL = 0;          /* 혼자하기는 시작할 때 안내 창(0x10)을 띄우고 멈춰 있다 */
    return o_panel();
}

static int __cdecl h_load_ingame(int name)
{
    rec_end("a saved game was loaded");   /* 전투 중에 다른 저장을 불러오면 그 뒤는 다른 경기다 */
    return o_load_ingame(name);
}

/* ── 설치 ────────────────────────────────────────────────────────────────── */
static DWORD call_target(DWORD site)
{
    const BYTE *p = (const BYTE *)site;
    return p[0] == 0xE8 ? site + 5 + *(const int *)(p + 1) : 0;
}

static void *hook_call(DWORD site, void *mine)
{
    DWORD old, was = call_target(site);
    if (!was || !VirtualProtect((LPVOID)site, 5, PAGE_EXECUTE_READWRITE, &old)) return NULL;
    *(int *)(site + 1) = (int)((DWORD)mine - (site + 5));
    VirtualProtect((LPVOID)site, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (LPCVOID)site, 5);
    return (void *)was;
}

static int in_image(DWORD a) { return a >= A(0x401000) && a < A(0x670000); }

static int game_matches(void)
{
    static const BYTE rng[11] = {0xA1, 0xE8, 0x24, 0x61, 0x00, 0x40, 0xA3, 0xE8, 0x24, 0x61, 0x00};
    const struct { DWORD site, target; } fixed[] = {
        {S_MENU, F_MENU}, {S_MATCH, F_MATCH}, {S_EXEC, F_EXEC}, {S_CONSUME, F_CONSUME}, {S_BUILD, F_BUILD}, {S_PANEL, F_PANEL},
        {S_LOAD_INGAME, F_LOAD}};
    int i;
    if (!readable(A(0x401000), 0x5D000) || !readable(A(0x461000), 0x1B8000)) return 0;
    if (memcmp((const void *)F_RNG, rng, sizeof rng)) return 0;
    for (i = 0; i < (int)(sizeof fixed / sizeof fixed[0]); i++)
        if (call_target(fixed[i].site) != fixed[i].target) return 0;
    /* 전투 준비 호출 둘은 동기화 보호가 먼저 받는다 (대상이 실행 파일 안이면 된다) */
    return in_image(call_target(S_SETUP)) && in_image(call_target(S_SETUP_AGAIN));
}

static void slashed(WCHAR *path)
{
    int n = lstrlenW(path);
    if (n && path[n - 1] != L'\\') { path[n] = L'\\'; path[n + 1] = 0; }
}

void samguk_replay_install(void)
{
    WCHAR speed[16];
    WCHAR info[160];
    int i;
    DWORD n = GetEnvironmentVariableW(L"SAMGUK_REPLAY_DIR", rp_dir, MAX_PATH - 2);
    if (!n || n >= MAX_PATH - 2) { rp_dir[0] = 0; return; }       /* 통합런처가 띄운 게임이 아니다 */
    slashed(rp_dir);
    n = GetEnvironmentVariableW(L"SAMGUK_REPLAY_PLAY", rp_play, MAX_PATH - 1);
    if (!n || n >= MAX_PATH - 1) rp_play[0] = 0;
    if (GetEnvironmentVariableW(L"SAMGUK_REPLAY_SPEED", speed, 15)) {
        rp_speed = 0;
        for (i = 0; speed[i] >= L'0' && speed[i] <= L'9'; i++) rp_speed = rp_speed * 10 + (speed[i] - L'0');
        if (rp_speed < 10 || rp_speed > 1600) rp_speed = 100;
    }
    n = GetEnvironmentVariableW(L"SAMGUK_REPLAY_INFO", info, 159);
    for (i = 0; i < (int)n && i < 159; i++) rp_info[i] = info[i] < 127 && info[i] >= 32 ? (char)info[i] : '?';

    if (!game_matches()) { rp_log("replay: this is not the supported game build - off"); return; }
    if (rp_play[0]) {
        if (play_load()) play_pending = 1;
        else play_done = 1;                 /* 메뉴에서 게임을 닫는다 */
    }
    o_menu = (fn_void)hook_call(S_MENU, h_menu);
    o_setup = (fn_void)hook_call(S_SETUP, h_setup);
    o_setup_again = (fn_void)hook_call(S_SETUP_AGAIN, h_setup_again);
    o_match = (fn_void)hook_call(S_MATCH, h_match);
    o_exec = (fn_exec)hook_call(S_EXEC, h_exec);
    o_consume = (fn_void)hook_call(S_CONSUME, h_consume);
    o_build = (fn_void)hook_call(S_BUILD, h_build);
    o_panel = (fn_void)hook_call(S_PANEL, h_panel);
    o_load_ingame = (fn_one)hook_call(S_LOAD_INGAME, h_load_ingame);
    {
        static int(__cdecl *const mine[3])(int) = {h_drop0, h_drop1, h_drop2};
        for (i = 0; i < 3; i++)
            if (call_target(A(S_DROPS[i])) == F_DROP) o_drop[i] = (fn_one)hook_call(A(S_DROPS[i]), mine[i]);
    }
    rp_hooked = 1;
    rp_log("replay: ready (%s)", rp_play[0] ? (play_pending ? "play" : "play - bad file") : "record");
}

void samguk_replay_close(void)
{
    if (!rp_hooked) return;
    rec_end("game closed");
    /* 메뉴 0번 = 메인 메뉴에 닿기 전에(창·화면 준비 단계에서) 끝났다 */
    rp_log("replay: game closed (state %02lX, main menu %lu times, matches %lu)", (unsigned long)G_STATE, (unsigned long)seen_menu,
           (unsigned long)seen_setup);
}
