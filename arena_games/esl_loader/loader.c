/* 조선의반격(ESL) 게임 안 DLL 불러오기 (게임 폴더의 wsock32.dll).
 *
 * 원본 ESL 런처(japanoxx-afk/esl src/GameSession.cs)는
 *   1) 게임을 멈춘 상태(CREATE_SUSPENDED)로 띄워 WriteProcessMemory 로 인트로 영상 호출 두 곳을 지우고(skipIntro)
 *      화면 모드 표를 1024×600 으로 바꾼 뒤(WideScreen.PatchDisplayMode) 재개하고,
 *   2) 게임이 메인 메뉴(상태 0x4ED818 == 9)에 오면 CreateRemoteThread(LoadLibraryW) 로 esl_menu.dll 을 넣는다.
 * 통합런처는 남의 프로세스에 손대지 않는다 (백신이 가장 먼저 잡는 동작). 대신 게임이 원래 불러오는 WSOCK32.dll 자리에
 * 이 DLL 을 두고 같은 일을 **게임 프로세스 안에서** 한다:
 *   1) DllMain(게임 코드가 돌기 전) — 같은 자리·같은 원래 바이트 확인 뒤 같은 값으로 고친다.
 *   2) 새 스레드가 메인 메뉴를 기다렸다가 LoadLibraryW(%ESL_ENGINE%).
 * - ESL_ENGINE 이 없으면 아무것도 하지 않는다 (원본 ESL 런처·직접 실행 = 그냥 Winsock).
 * - Winsock 함수는 모두 그대로 넘긴다: 옆에 wsock32_org.dll (원래 있던 것 = ESL 배포물의 IPXWrapper) 이 있으면 그쪽.
 * - 기록: %LOCALAPPDATA%\ESL\launcher.log (원본 런처와 같은 파일), 결과 %ESL_SESSION%\engine.txt ("OK"/"FAIL …").
 *
 * 주소·바이트는 원본 GameSession.cs·WideScreen.cs 와 같아야 한다 (tests/test_esl_engine.py 가 원본 글에서 확인).
 * 빌드: python arena_games/esl_loader/build.py (zig).
 */
#include <windows.h>

const char esl_loader_mark[] = "RTS-Arena esl loader 1";

#include "thunks.inc"        /* NAMES[], COUNT, void *g_real[COUNT], naked t_<이름> */

static void fail_stub(void) { SetLastError(ERROR_PROC_NOT_FOUND); }

static void resolve(HINSTANCE self)
{
    wchar_t path[MAX_PATH + 32];
    HMODULE org = NULL, sys = NULL;
    DWORD n = GetModuleFileNameW(self, path, MAX_PATH);
    int i;
    while (n && path[n - 1] != L'\\') n--;
    if (n) {
        lstrcpyW(path + n, L"wsock32_org.dll");
        if (GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES) org = LoadLibraryW(path);
    }
    n = GetSystemDirectoryW(path, MAX_PATH);
    if (n) { lstrcpyW(path + n, L"\\wsock32.dll"); sys = LoadLibraryW(path); }
    for (i = 0; i < COUNT; i++) {
        FARPROC f = org ? GetProcAddress(org, NAMES[i]) : NULL;
        if (!f && sys) f = GetProcAddress(sys, NAMES[i]);
        g_real[i] = f ? (void *)f : (void *)fail_stub;
    }
}

static void log_line(const char *text)          /* %LOCALAPPDATA%\ESL\launcher.log 에 덧붙임 (UTF-8, 글은 ASCII) */
{
    wchar_t path[MAX_PATH * 2];
    char line[256];
    SYSTEMTIME t;
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", path, MAX_PATH * 2 - 40), done;
    HANDLE f;
    if (!n || n >= MAX_PATH * 2 - 40) return;
    lstrcatW(path, L"\\ESL\\launcher.log");
    GetLocalTime(&t);
    wsprintfA(line, "%04u-%02u-%02u %02u:%02u:%02u [RTS-Arena] %s\r\n", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute,
              t.wSecond, text);
    f = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return;
    WriteFile(f, line, lstrlenA(line), &done, NULL);
    CloseHandle(f);
}

static void report(const char *text)
{
    wchar_t path[MAX_PATH * 2];
    DWORD n = GetEnvironmentVariableW(L"ESL_SESSION", path, MAX_PATH * 2 - 16), done;
    HANDLE f;
    if (!n || n >= MAX_PATH * 2 - 16) return;
    lstrcatW(path, L"\\engine.txt");
    f = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return;
    WriteFile(f, text, lstrlenA(text), &done, NULL);
    CloseHandle(f);
}

static int env_on(const wchar_t *name)
{
    wchar_t v[8];
    DWORD n = GetEnvironmentVariableW(name, v, 8);
    return n == 1 && v[0] == L'1';
}

static int same(DWORD address, const unsigned char *bytes, int n)
{
    const unsigned char *p = (const unsigned char *)(DWORD_PTR)address;
    int i;
    for (i = 0; i < n; i++) if (p[i] != bytes[i]) return 0;
    return 1;
}

static int write_code(DWORD address, const void *data, DWORD n)
{
    DWORD old;
    if (!VirtualProtect((void *)(DWORD_PTR)address, n, PAGE_EXECUTE_READWRITE, &old)) return 0;
    CopyMemory((void *)(DWORD_PTR)address, data, n);
    VirtualProtect((void *)(DWORD_PTR)address, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)(DWORD_PTR)address, n);
    return 1;
}

/* 원본 GameSession.cs IntroSites/IntroCalls/Nop5 */
static const DWORD INTRO_SITES[2] = {0x424790, 0x424760};
static const unsigned char INTRO_CALLS[2][5] = {{0xE8, 0x9B, 0x50, 0x0A, 0x00}, {0xE8, 0x4B, 0xA1, 0x0A, 0x00}};
static const unsigned char NOP5[5] = {0x0F, 0x1F, 0x44, 0x00, 0x00};

static void skip_intro(void)
{
    int k;
    for (k = 0; k < 2; k++)
        if (!same(INTRO_SITES[k], INTRO_CALLS[k], 5)) { log_line("intro: call sites differ, not skipped"); return; }
    for (k = 0; k < 2; k++)
        if (!write_code(INTRO_SITES[k], NOP5, 5)) { log_line("intro: write failed"); return; }
    log_line("intro: skipped");
}

/* 원본 WideScreen.cs: 표 0x464B68 의 모드 3·4(0x464502·0x464529)를 0x464550(원래 1280x1024)로, 그 크기를 1024x600 으로 */
#define MODE_TABLE 0x464B68
#define MODE_ENTRY 0x464550
#define ENTRY_W 0x464553
#define ENTRY_H 0x46455A
static void wide_screen(void)
{
    const DWORD *table = (const DWORD *)(DWORD_PTR)(MODE_TABLE + 8);
    const unsigned char *code = (const unsigned char *)(DWORD_PTR)MODE_ENTRY;
    static const DWORD old_table[2] = {0x464502, 0x464529};
    DWORD w = 1024, h = 600, t[2] = {MODE_ENTRY, MODE_ENTRY};
    int i;
    for (i = 0; i < 2; i++)
        if (table[i] != old_table[i] && table[i] != MODE_ENTRY) { log_line("wide: mode table differs, not applied"); return; }
    if (code[0] != 0xC7 || code[1] != 0x46 || code[2] != 0x04 || code[7] != 0xC7 || code[8] != 0x46 || code[9] != 0x08 ||
        *(const DWORD *)(code + 3) != 0x500 || *(const DWORD *)(code + 10) != 0x400) {
        log_line("wide: mode code differs, not applied");
        return;
    }
    if (write_code(ENTRY_W, &w, 4) && write_code(ENTRY_H, &h, 4) && write_code(MODE_TABLE + 8, t, 8)) log_line("wide: 1024x600");
    else log_line("wide: write failed");
}

/* 원본 GameSession.WaitForTitle: 상태 0x4ED818 == 9 (메인 메뉴) — 상태 분기 0x4233B8 의 movsx 로 주소 확인 */
#define STATE_SITE 0x4233B8
#define STATE_VAR 0x4ED818
#define TITLE_STATE 9
static const unsigned char STATE_BYTES[7] = {0x0F, 0xBF, 0x05, 0x18, 0xD8, 0x4E, 0x00};

static DWORD WINAPI load_engine(LPVOID unused)
{
    static wchar_t engine[32768];
    char text[64];
    DWORD start = GetTickCount();
    DWORD n = GetEnvironmentVariableW(L"ESL_ENGINE", engine, 32768);
    (void)unused;
    if (!n || n >= 32768) return 0;
    if (same(STATE_SITE, STATE_BYTES, 7)) {
        while (GetTickCount() - start < 60000) {
            if (*(volatile WORD *)(DWORD_PTR)STATE_VAR == TITLE_STATE) break;
            Sleep(50);
        }
        if (GetTickCount() - start >= 60000) log_line("menu not seen in 60s, loading anyway");
    } else {
        log_line("unknown game build (state site differs), loading after 15s");
        Sleep(15000);
    }
    if (LoadLibraryW(engine)) { report("OK"); log_line("esl_menu loaded"); }
    else { wsprintfA(text, "FAIL %lu", GetLastError()); report(text); log_line(text); }
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        HANDLE t;
        DisableThreadLibraryCalls(self);
        resolve(self);
        if (GetEnvironmentVariableW(L"ESL_ENGINE", NULL, 0)) {
            if (env_on(L"ESL_SKIP_INTRO")) skip_intro();
            if (env_on(L"ESL_WIDE")) wide_screen();
            t = CreateThread(NULL, 0, load_engine, NULL, 0, NULL);
            if (t) CloseHandle(t);
        }
    }
    return TRUE;
}
