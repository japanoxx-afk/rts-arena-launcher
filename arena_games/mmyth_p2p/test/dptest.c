/* 천년의신화 중계(mmp2p) 시험용 DirectPlay 프로그램 — 게임과 같은 방식으로 방을 열고 들어간다.
 *
 *   dptest host                 방을 열고(IDirectPlay4A, TCP/IP, DPSESSION_MIGRATEHOST|KEEPALIVE = 게임과 같음) 받은 글에 답한다
 *   dptest join <방장 주소> [초]  방을 찾아 들어가 보장(TCP)·비보장(UDP) 글을 모두에게 보내고 방장의 답을 기다린다
 *                               → 둘 다 왔으면 종료 코드 0 (정한 시간 동안 방에 남아 다른 참가자의 글도 찍는다)
 *
 * 환경 변수 MMP2P_DLL 이 있으면 그 DLL 을 먼저 불러온다 (게임에서는 실행 파일이 불러온다).
 */
#define INITGUID
#define CINTERFACE
#define COBJMACROS
#include <windows.h>
#include <objbase.h>
#include <dplay.h>
#include <dplobby.h>
#include <stdio.h>

/* {5A1D3C20-7E11-4f0b-9C55-52545341524E} */
DEFINE_GUID(APP_GUID, 0x5a1d3c20, 0x7e11, 0x4f0b, 0x9c, 0x55, 0x52, 0x54, 0x53, 0x41, 0x52, 0x4e);

static void say(const char *fmt, ...)
{
    va_list ap;
    SYSTEMTIME t;
    GetLocalTime(&t);
    printf("[%02d:%02d:%02d.%03d] ", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds);
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    printf("\n");
    fflush(stdout);
}

static GUID g_instance;
static int g_found;

static BOOL FAR PASCAL on_session(LPCDPSESSIONDESC2 sd, LPDWORD timeout, DWORD flags, LPVOID ctx)
{
    (void)timeout; (void)ctx;
    if (flags & DPESC_TIMEDOUT) return FALSE;
    g_instance = sd->guidInstance;
    g_found = 1;
    say("session found: players %lu/%lu name=%s", sd->dwCurrentPlayers, sd->dwMaxPlayers,
        sd->lpszSessionNameA ? sd->lpszSessionNameA : "");
    return FALSE;
}

static LPDIRECTPLAY4A connect_tcpip(const char *address)
{
    LPDIRECTPLAY4A dp = NULL;
    LPDIRECTPLAYLOBBY3A lobby = NULL;
    DPCOMPOUNDADDRESSELEMENT el[2];
    DWORD size = 0;
    void *buffer;
    HRESULT hr;

    hr = CoCreateInstance(&CLSID_DirectPlay, NULL, CLSCTX_INPROC_SERVER, &IID_IDirectPlay4A, (void **)&dp);
    if (FAILED(hr)) { say("CoCreateInstance(DirectPlay) %08lx", hr); return NULL; }
    hr = CoCreateInstance(&CLSID_DirectPlayLobby, NULL, CLSCTX_INPROC_SERVER, &IID_IDirectPlayLobby3A, (void **)&lobby);
    if (FAILED(hr)) { say("CoCreateInstance(Lobby) %08lx", hr); return NULL; }
    el[0].guidDataType = DPAID_ServiceProvider;
    el[0].dwDataSize = sizeof(GUID);
    el[0].lpData = (void *)&DPSPGUID_TCPIP;
    el[1].guidDataType = DPAID_INet;
    el[1].dwDataSize = lstrlenA(address) + 1;
    el[1].lpData = (void *)address;
    hr = IDirectPlayLobby_CreateCompoundAddress(lobby, el, 2, NULL, &size);
    buffer = malloc(size);
    hr = IDirectPlayLobby_CreateCompoundAddress(lobby, el, 2, buffer, &size);
    if (FAILED(hr)) { say("CreateCompoundAddress %08lx", hr); return NULL; }
    hr = IDirectPlayX_InitializeConnection(dp, buffer, 0);
    if (FAILED(hr)) { say("InitializeConnection %08lx", hr); return NULL; }
    IDirectPlayLobby_Release(lobby);
    return dp;
}

int main(int argc, char **argv)
{
    LPDIRECTPLAY4A dp;
    DPSESSIONDESC2 sd;
    DPNAME name;
    DPID me = 0;
    HRESULT hr;
    int host = argc > 1 && !strcmp(argv[1], "host");
    int got_g = 0, got_u = 0, got_x = 0, seconds = argc > 3 ? atoi(argv[3]) : 40;
    DWORD start, last_u = 0;
    const char *dll = getenv("MMP2P_DLL");

    if (argc < 2 || (!host && argc < 3)) { printf("dptest host | join <address>\n"); return 2; }
    if (dll && *dll) {
        HMODULE m = LoadLibraryA(dll);
        int (*begin)(void) = m ? (void *)GetProcAddress(m, "mmp2p_start") : NULL;
        say("%s: %s", dll, m ? "loaded" : "NOT loaded");
        if (!m) return 3;
        if (begin) say("mmp2p_start = %d", begin());
    }
    CoInitialize(NULL);
    dp = connect_tcpip(host ? "" : argv[2]);
    if (!dp) return 4;

    ZeroMemory(&sd, sizeof sd);
    sd.dwSize = sizeof sd;
    sd.guidApplication = APP_GUID;
    if (host) {
        sd.dwFlags = DPSESSION_MIGRATEHOST | DPSESSION_KEEPALIVE;
        sd.dwMaxPlayers = 8;
        sd.lpszSessionNameA = "dptest";
        hr = IDirectPlayX_Open(dp, &sd, DPOPEN_CREATE);
        say("Open(create) %08lx", hr);
        if (FAILED(hr)) return 5;
    } else {
        int i;
        for (i = 0; i < 10 && !g_found; i++) {
            hr = IDirectPlayX_EnumSessions(dp, &sd, 2000, on_session, NULL, DPENUMSESSIONS_AVAILABLE);
            say("EnumSessions %08lx found=%d", hr, g_found);
            if (FAILED(hr)) Sleep(1000);
        }
        if (!g_found) return 6;
        sd.guidInstance = g_instance;
        hr = IDirectPlayX_Open(dp, &sd, DPOPEN_JOIN);
        say("Open(join) %08lx", hr);
        if (FAILED(hr)) return 7;
    }
    ZeroMemory(&name, sizeof name);
    name.dwSize = sizeof name;
    name.lpszShortNameA = host ? "host" : "joiner";
    hr = IDirectPlayX_CreatePlayer(dp, &me, &name, NULL, NULL, 0, 0);
    say("CreatePlayer %08lx id=%08lx", hr, me);
    if (FAILED(hr)) return 8;

    if (!host) {
        hr = IDirectPlayX_Send(dp, me, DPID_ALLPLAYERS, DPSEND_GUARANTEED, "g:hello", 8);
        say("Send guaranteed %08lx", hr);
    }
    start = GetTickCount();
    while (GetTickCount() - start < (DWORD)seconds * 1000) {
        char data[2048];
        DWORD size = sizeof data;
        DPID from = 0, to = 0;
        hr = IDirectPlayX_Receive(dp, &from, &to, DPRECEIVE_ALL, data, &size);
        if (hr == DP_OK) {
            if (from == DPID_SYSMSG) {
                say("system message type %08lx", ((DPMSG_GENERIC *)data)->dwType);
                /* 게임(MMyth.exe 0x487FA0)처럼: 누가 들어오면 방장이 참여자 표를 SendEx(모두에게, 비보장)로 보낸다.
                 * dpwsockx 는 SendEx 의 UDP 를 sendto 가 아닌 WSASendTo 로 내보낸다 (2026-12-06 — 이 글만 중계를 못 탔다). */
                if (host && ((DPMSG_GENERIC *)data)->dwType == DPSYS_CREATEPLAYERORGROUP) {
                    hr = IDirectPlayX_SendEx(dp, me, DPID_ALLPLAYERS, 0, "x:table", 8, 0, 0, NULL, NULL);
                    say("SendEx (unguaranteed, all) %08lx", hr);
                }
                continue;
            }
            data[size < sizeof data ? size : sizeof data - 1] = 0;
            say("message from %08lx: %s", from, data);
            if (host) {
                DWORD flags = data[0] == 'g' ? DPSEND_GUARANTEED : 0;
                char reply[64];
                wsprintfA(reply, "%c:reply", data[0]);
                hr = IDirectPlayX_Send(dp, me, from, flags, reply, lstrlenA(reply) + 1);
                say("reply (%s) %08lx", flags ? "guaranteed" : "unguaranteed", hr);
                if (!flags) IDirectPlayX_SendEx(dp, me, DPID_ALLPLAYERS, 0, "x:table", 8, 0, 0, NULL, NULL);
            } else {                                                   /* 답(reply)만 센다 — 다른 참가자의 hello 도 온다 */
                if (!strcmp(data, "g:reply")) got_g = 1;
                if (!strcmp(data, "u:reply")) got_u = 1;
                if (!strcmp(data, "x:table")) got_x = 1;
            }
            continue;
        }
        if (!host && !(got_u && got_x) && GetTickCount() - last_u > 500) {     /* 비보장 글은 없어질 수 있다 → 답이 올 때까지 */
            last_u = GetTickCount();
            IDirectPlayX_Send(dp, me, DPID_ALLPLAYERS, 0, "u:hello", 8);
        }
        Sleep(20);
    }
    say("done: guaranteed=%d unguaranteed=%d sendex=%d", got_g, got_u, got_x);
    IDirectPlayX_Close(dp);
    IDirectPlayX_Release(dp);
    CoUninitialize();
    return host ? 0 : (got_g && got_u && got_x ? 0 : 1);
}
