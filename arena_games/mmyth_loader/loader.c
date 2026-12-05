/* 천년의신화 엔진 불러오기 (게임 폴더의 wsock32.dll).
 *
 * 원본 런처(japanoxx-afk/1000year src/ReplayProcess.cs)는 게임을 띄운 뒤 다른 프로세스에서
 * OpenProcess · WriteProcessMemory · CreateRemoteThread(LoadLibraryW) 로 MythReplay.dll 을 넣는다.
 * 통합런처는 남의 프로세스에 손대지 않는다 (백신이 가장 먼저 잡는 동작). 대신 게임이 원래 불러오는
 * WSOCK32.dll 자리에 이 DLL 을 두고, 게임 프로세스 안에서 같은 일을 한다:
 *
 *   게임 창이 뜨고 메시지를 처리하기 시작하면 (원본의 WaitForInputIdle 과 같은 때)
 *   새 스레드에서 LoadLibraryW(%MYTH_ENGINE%) — 원본의 원격 스레드가 하던 것과 같은 호출.
 *
 * - 환경 변수 MYTH_ENGINE 이 없으면 아무것도 하지 않는다 (다른 런처·직접 실행 = 그냥 Winsock).
 * - Winsock 함수는 모두 그대로 넘긴다: 옆에 wsock32_org.dll (원래 있던 것, 예: IPXWrapper) 이 있으면 그쪽,
 *   없거나 거기 없는 함수는 Windows 의 wsock32.dll.
 * - 결과는 %MYTH_REPLAY_DIR%\engine.txt 에 적는다 ("OK" / "FAIL <오류>") — 통합런처가 읽는다.
 *
 * 빌드: python arena_games/mmyth_loader/build.py (zig). thunks.inc 는 build.py 가 wsock32.def 로 만든다.
 */
#include <windows.h>

const char mmyth_loader_mark[] = "RTS-Arena mmyth loader 1";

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

static void report(const char *text)
{
    wchar_t path[MAX_PATH * 2];
    DWORD n = GetEnvironmentVariableW(L"MYTH_REPLAY_DIR", path, MAX_PATH * 2 - 16), done;
    HANDLE f;
    if (!n || n >= MAX_PATH * 2 - 16) return;
    lstrcatW(path, L"\\engine.txt");
    f = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return;
    WriteFile(f, text, lstrlenA(text), &done, NULL);
    CloseHandle(f);
}

static BOOL CALLBACK find_window(HWND w, LPARAM out)
{
    DWORD pid = 0;
    GetWindowThreadProcessId(w, &pid);
    if (pid != GetCurrentProcessId() || !IsWindowVisible(w) || GetWindow(w, GW_OWNER)) return TRUE;
    *(HWND *)out = w;
    return FALSE;
}

static DWORD WINAPI load_engine(LPVOID unused)
{
    static wchar_t engine[32768];
    char text[64];
    HWND window = NULL;
    DWORD_PTR answer;
    DWORD n = GetEnvironmentVariableW(L"MYTH_ENGINE", engine, 32768);
    (void)unused;
    if (!n || n >= 32768) return 0;
    /* 원본: process.WaitForInputIdle — 게임 창이 생기고 메시지를 받기 시작할 때까지 */
    for (;;) {
        EnumWindows(find_window, (LPARAM)&window);
        if (window && SendMessageTimeoutW(window, WM_NULL, 0, 0, SMTO_NORMAL, 2000, &answer)) break;
        window = NULL;
        Sleep(50);
    }
    if (LoadLibraryW(engine)) report("OK");
    else { wsprintfA(text, "FAIL %lu", GetLastError()); report(text); }
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        HANDLE t;
        DisableThreadLibraryCalls(self);
        resolve(self);
        if (GetEnvironmentVariableW(L"MYTH_ENGINE", NULL, 0)) {
            t = CreateThread(NULL, 0, load_engine, NULL, 0, NULL);
            if (t) CloseHandle(t);
        }
    }
    return TRUE;
}
