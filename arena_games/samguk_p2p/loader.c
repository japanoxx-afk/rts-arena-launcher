/* 삼국통일 경기 중계·리플레이 불러오기 (패치한 게임 실행 파일 옆의 wsock32.dll — 게임 폴더에는 두지 않는다).
 *
 * 삼국통일의 대전은 DirectPlay(TCP/IP)로 서로의 PC 에 직접 붙는다 → 공유기 뒤에서는 방장도 참가자도 포트를 열어야 했다.
 * 이 DLL 은 게임이 원래 불러오는 WSOCK32.dll (로비 접속용, 14개 함수) 자리에 놓여:
 *   - Winsock 함수는 모두 Windows 의 wsock32.dll 로 그대로 넘긴다 (게임의 로비 접속은 바뀌지 않는다).
 *   - 환경 변수 SAMGUK_RELAY_SERVER 가 있으면, 게임 창이 뜨고 메시지를 처리하기 시작한 뒤 경기 중계(mmp2p — 천년의신화와 같은
 *     코드, ../mmyth_p2p/mmp2p.c 를 그대로 넣어 컴파일)를 시작한다: DirectPlay(dpwsockx.dll)의 소켓 호출을 받아 모든 경기 연결을
 *     통합런처 서버(deploy/samguk-live 의 Relay, TCP·UDP 7106)로 돌린다. 게임은 밖으로 나가는 연결만 쓴다.
 *   - 환경 변수 SAMGUK_REPLAY_DIR 가 있으면 리플레이를 기록하고, SAMGUK_REPLAY_PLAY 가 있으면 그 파일을 재생한다 (replay.c).
 *   - 변수가 없으면 아무것도 하지 않는다 (그냥 Winsock).
 *   - Windows 기능 DirectPlay 가 꺼져 있으면(dpwsockx.dll 없음) 시작하지 않는다 — 없는 DLL 을 불러 Windows 의 설치 안내를 띄우지 않게.
 * 결과는 %SAMGUK_RELAY_DIR%relay.txt ("OK" / "NODP" / "FAIL"), 기록은 같은 폴더의 mmp2p.log.
 *
 * 남의 프로세스에 손대지 않는다 (백신 규칙): 게임이 스스로 불러오는 DLL 이고, 게임 프로세스 안에서만 일한다.
 * 빌드: python arena_games/samguk_p2p/build.py (zig). thunks.inc 는 build.py 가 wsock32.def 로 만든다.
 */
#define MMP2P_EMBEDDED
#include "../mmyth_p2p/mmp2p.c"

#include "replay.c"          /* 리플레이 기록·재생 (SAMGUK_REPLAY_DIR 가 있을 때만) */
#include "dialogs.c"         /* 메뉴 화면의 입력 칸·단추를 그림에 맞춘다 (Windows 배율이 100% 가 아닐 때) */

const char samguk_loader_mark[] = "RTS-Arena samguk relay loader 3";

#include "thunks.inc"        /* ORDINALS[], COUNT, void *g_real[COUNT], naked t_<이름> */

static void fail_stub(void) { SetLastError(ERROR_PROC_NOT_FOUND); }

static void resolve(void)
{
    char path[MAX_PATH + 32];
    HMODULE sys = NULL;
    UINT n = GetSystemDirectoryA(path, MAX_PATH);
    int i;
    if (n && n < MAX_PATH) { lstrcpyA(path + n, "\\wsock32.dll"); sys = LoadLibraryA(path); }
    for (i = 0; i < COUNT; i++) {
        FARPROC f = sys ? GetProcAddress(sys, (LPCSTR)(ULONG_PTR)ORDINALS[i]) : NULL;
        g_real[i] = f ? (void *)f : (void *)fail_stub;
    }
}

static char g_relay_dir[MAX_PATH];

static void report(const char *text)
{
    char path[MAX_PATH + 16];
    DWORD done;
    HANDLE f;
    if (!g_relay_dir[0]) return;
    wsprintfA(path, "%srelay.txt", g_relay_dir);
    f = CreateFileA(path, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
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

static DWORD WINAPI start_relay(LPVOID unused)
{
    char server[128], port[16], now[4], path[MAX_PATH + 32];
    HWND window = NULL;
    DWORD_PTR answer;
    UINT n;
    (void)unused;
    if (!GetEnvironmentVariableA("SAMGUK_RELAY_SERVER", server, sizeof server)) return 0;
    if (!GetEnvironmentVariableA("SAMGUK_RELAY_PORT", port, sizeof port)) lstrcpyA(port, "7106");
    n = GetEnvironmentVariableA("SAMGUK_RELAY_DIR", g_relay_dir, sizeof g_relay_dir - 2);
    if (!n || n >= sizeof g_relay_dir - 2) g_relay_dir[0] = 0;
    else if (g_relay_dir[n - 1] != '\\') lstrcatA(g_relay_dir, "\\");
    /* 게임 창이 생기고 메시지를 받기 시작할 때까지 (시험 프로그램은 창이 없다 → SAMGUK_RELAY_NOW) */
    if (!GetEnvironmentVariableA("SAMGUK_RELAY_NOW", now, sizeof now))
        for (;;) {
            EnumWindows(find_window, (LPARAM)&window);
            if (window && SendMessageTimeoutA(window, WM_NULL, 0, 0, SMTO_NORMAL, 2000, &answer)) break;
            window = NULL;
            Sleep(50);
        }
    n = GetSystemDirectoryA(path, MAX_PATH);
    if (!n || n >= MAX_PATH) { report("FAIL"); return 0; }
    lstrcpyA(path + n, "\\dpwsockx.dll");
    if (GetFileAttributesA(path) == INVALID_FILE_ATTRIBUTES) { report("NODP"); return 0; }
    report(mmp2p_start_with(g_relay_dir, server, atoi(port), 1) ? "OK" : "FAIL");
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        HANDLE t;
        DisableThreadLibraryCalls(self);
        resolve();
        samguk_replay_install();
        samguk_dialogs_install();
        if (GetEnvironmentVariableA("SAMGUK_RELAY_SERVER", NULL, 0)) {
            t = CreateThread(NULL, 0, start_relay, NULL, 0, NULL);
            if (t) CloseHandle(t);
        }
    } else if (reason == DLL_PROCESS_DETACH) {
        samguk_replay_close();
    }
    return TRUE;
}
