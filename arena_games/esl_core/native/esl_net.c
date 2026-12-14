/* 인터넷 대전(HQNET)을 NAS 서버(akansas.synology.me)로 — 실행 중인 메모리만 바꿉니다. 게임 파일은 그대로입니다.
 *
 * 게임은 HQNET 버튼을 누르면 gethostbyname(로비 이름)으로, 실패하면 예비 IP 로 TCP 6112 에 붙습니다. 채팅도 같습니다.
 * 같은 NAS 의 6112 는 태조왕건, 6114·6116 은 천년의신화 서버가 쓰므로 ESL 서버는 6118(로비)·6120(경기 중계)입니다.
 *
 *   주소       원래 값(ESL)            바꾸는 값
 *   4F0BB4    hqnet.cqcq.kr  (20칸)   로비 이름 → akansas.synology.me
 *   4F0BC8    168.110.111.49 (16칸)   로비 예비 IP → 서버 이름을 푼 IP
 *   4F0C84    168.110.111.49 (16칸)   채팅 예비 IP → 같은 IP
 *   453B49    push 4F0C94             채팅 이름(16칸이라 도메인이 안 들어감) → 로비 이름 칸 4F0BB4 를 가리키게
 *   4521D6    push 6112               로비 포트 → 6118
 *   4533A9    push 6112               채팅 포트 → 6118
 *   4396DE    push 6 / 43B218 push 6 / 46A454 78   DirectPlay IPX → TCP/IP (05 / 05 / 88)
 *             경기 중계(esl_p2p.c, 천년의신화 mmp2p 와 같은 코드)는 DirectPlay TCP/IP 의 소켓만 받기 때문입니다.
 *             TCP/IP 와 중계를 쓰면 공유기 포트를 열지 않아도 방을 만들고 들어갈 수 있습니다.
 *
 * 각 자리의 바이트가 원래 값(또는 이미 바꾼 값)일 때만 바꿉니다. 하나라도 다르면 아무것도 바꾸지 않습니다.
 * 게임 폴더의 esl_net.ini 로 바꿀 수 있습니다:
 *   [net] enabled=1  server=akansas.synology.me  port=6118  relay=1  relay_port=6120  log=1
 *   enabled=0 이면 원래 서버(충무공넷)·IPX 그대로, relay=0 이면 주소만 바꾸고 IPX 그대로 둡니다. */
#include <winsock2.h>
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include "esl_hook.h"

#define VA_LOBBY_HOST  0x004F0BB4u
#define VA_LOBBY_IP    0x004F0BC8u
#define VA_CHAT_IP     0x004F0C84u
#define VA_CHAT_HOST   0x004F0C94u
#define SITE_CHAT_REF  0x00453B49u
#define SITE_PORT_A    0x004521D6u
#define SITE_PORT_B    0x004533A9u
#define HOST_SIZE      20
#define IP_SIZE        16
#define ORIGINAL_PORT  6112

int mmp2p_start_with(const char *directory, const char *server, int port, int log);   /* esl_p2p.c */

static const struct { DWORD at; BYTE ipx, tcp; } DP_SP[] = {
    { 0x004396DEu, 0x06, 0x05 },     /* 방장 SP 찾기 push */
    { 0x0043B218u, 0x06, 0x05 },     /* 참가자 SP 찾기 push */
    { 0x0046A454u, 0x78, 0x88 },     /* DPCONNECTION 의 SP GUID 주소 */
};

static char g_server[128] = "akansas.synology.me", g_dir[MAX_PATH];
static int g_port = 6118, g_relay = 1, g_relay_port = 6120, g_log = 1;

static int knownHost(const char *s)
{
    return !strcmp(s, "hqnet.cqcq.kr") || !strcmp(s, "hqteam.hqteam.net") || !strcmp(s, g_server);
}

static int ipText(const char *s)
{
    int dots = 0;
    if (!*s) return 0;
    for (; *s; s++) { if (*s == '.') dots++; else if (*s < '0' || *s > '9') return 0; }
    return dots == 3;
}

static int writeBytes(DWORD at, const void *data, int n)
{
    DWORD old;
    if (!VirtualProtect((void *)at, n, PAGE_EXECUTE_READWRITE, &old)) return 0;
    memcpy((void *)at, data, n);
    VirtualProtect((void *)at, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)at, n);
    return 1;
}

static int pushValue(DWORD site, DWORD *value)
{
    if (IsBadReadPtr((void *)(site - 1), 5) || *(BYTE *)(site - 1) != 0x68) return 0;   /* 68 imm32 = push */
    *value = *(DWORD *)site;
    return 1;
}

static int check(void)
{
    DWORD v;
    unsigned i;
    if (IsBadReadPtr((void *)VA_LOBBY_HOST, 0x100)) return 0;
    if (!knownHost((const char *)VA_LOBBY_HOST)) { logLine("net: lobby host '%.20s' unexpected", (const char *)VA_LOBBY_HOST); return 0; }
    if (!ipText((const char *)VA_LOBBY_IP) || !ipText((const char *)VA_CHAT_IP)) { logLine("net: fallback IP unexpected"); return 0; }
    if (!pushValue(SITE_CHAT_REF, &v) || (v != VA_CHAT_HOST && v != VA_LOBBY_HOST)) { logLine("net: chat host push unexpected"); return 0; }
    if (!pushValue(SITE_PORT_A, &v) || (v != ORIGINAL_PORT && v != (DWORD)g_port)) { logLine("net: lobby port push unexpected"); return 0; }
    if (!pushValue(SITE_PORT_B, &v) || (v != ORIGINAL_PORT && v != (DWORD)g_port)) { logLine("net: chat port push unexpected"); return 0; }
    for (i = 0; i < sizeof DP_SP / sizeof *DP_SP; i++) {
        BYTE b = *(BYTE *)DP_SP[i].at;
        if (b != DP_SP[i].ipx && b != DP_SP[i].tcp) { logLine("net: DirectPlay byte at %08lX unexpected (%02X)", DP_SP[i].at, b); return 0; }
    }
    return 1;
}

/* 서버 이름을 IP 로 풀어 예비 IP 칸에 넣는다 (게임 쪽 DNS 가 막혀도 붙도록). 못 풀면 예비 IP 는 그대로. */
static void fallbackIp(void)
{
    char ip[IP_SIZE];
    struct hostent *h = gethostbyname(g_server);
    if (!h || h->h_addrtype != AF_INET || !h->h_addr_list[0]) { logLine("net: could not resolve %s; fallback IP left as it is", g_server); return; }
    memset(ip, 0, sizeof ip);
    lstrcpynA(ip, inet_ntoa(*(struct in_addr *)h->h_addr_list[0]), IP_SIZE);
    writeBytes(VA_LOBBY_IP, ip, IP_SIZE);
    writeBytes(VA_CHAT_IP, ip, IP_SIZE);
    logLine("net: fallback IP %s", ip);
}

static DWORD WINAPI netThread(LPVOID unused)
{
    char host[HOST_SIZE];
    DWORD lobbyHost = VA_LOBBY_HOST, port = (DWORD)g_port;
    WSADATA wsa;
    unsigned i;
    (void)unused;
    WSAStartup(MAKEWORD(2, 2), &wsa);
    if (!check()) { logLine("net: game code differs; server address left as it is"); return 0; }
    if (lstrlenA(g_server) < HOST_SIZE) {
        memset(host, 0, sizeof host);
        lstrcpynA(host, g_server, HOST_SIZE);
        writeBytes(VA_LOBBY_HOST, host, HOST_SIZE);
        writeBytes(SITE_CHAT_REF, &lobbyHost, 4);
    } else {
        logLine("net: server name longer than %d; using its IP only", HOST_SIZE - 1);
    }
    writeBytes(SITE_PORT_A, &port, 4);
    writeBytes(SITE_PORT_B, &port, 4);
    fallbackIp();
    if (lstrlenA(g_server) >= HOST_SIZE) {                 /* 이름이 칸에 안 들어가면 IP 를 이름 칸에 */
        memset(host, 0, sizeof host);
        lstrcpynA(host, (const char *)VA_LOBBY_IP, HOST_SIZE);
        writeBytes(VA_LOBBY_HOST, host, HOST_SIZE);
        writeBytes(SITE_CHAT_REF, &lobbyHost, 4);
    }
    logLine("net: HQNET -> %s:%d", g_server, g_port);
    if (!g_relay) return 0;
    for (i = 0; i < sizeof DP_SP / sizeof *DP_SP; i++) writeBytes(DP_SP[i].at, &DP_SP[i].tcp, 1);
    logLine("net: DirectPlay TCP/IP, relay %s:%d -> %s", g_server, g_relay_port,
            mmp2p_start_with(g_dir, g_server, g_relay_port, g_log) ? "ready" : "not hooked (direct connection)");
    return 0;
}

int netOriginal;

void netInstall(void)
{
    char ini[MAX_PATH + 16], choice[32] = "", *slash;
    HANDLE t;
    /* 런처의 '대전 서버' 선택. 충무공넷이면 게임의 원래 서버·IPX 를 그대로 둔다. */
    GetEnvironmentVariableA("ESL_NET_SERVER", choice, sizeof choice);
    if (!lstrcmpA(choice, "chungmugong")) { netOriginal = 1; logLine("net: original server (hqnet.cqcq.kr) chosen in the launcher"); return; }
    GetModuleFileNameA(NULL, g_dir, sizeof g_dir);             /* 게임 폴더 (mmp2p.log 도 여기에) */
    slash = strrchr(g_dir, '\\');
    if (slash) slash[1] = 0; else g_dir[0] = 0;
    wsprintfA(ini, "%sesl_net.ini", g_dir);
    if (!GetPrivateProfileIntA("net", "enabled", 1, ini)) { netOriginal = 1; logLine("net: disabled by esl_net.ini"); return; }
    GetPrivateProfileStringA("net", "server", g_server, g_server, sizeof g_server, ini);
    g_port = GetPrivateProfileIntA("net", "port", g_port, ini);
    g_relay = GetPrivateProfileIntA("net", "relay", g_relay, ini);
    g_relay_port = GetPrivateProfileIntA("net", "relay_port", g_relay_port, ini);
    g_log = GetPrivateProfileIntA("net", "log", g_log, ini);
    if (g_port <= 0 || g_port > 65535) g_port = 6118;
    /* DllMain 안(로더 잠금)에서는 DNS·LoadLibrary 를 하지 않는다. 사용자가 HQNET 을 누르기 전에 끝난다. */
    t = CreateThread(NULL, 0, netThread, NULL, 0, NULL);
    if (t) CloseHandle(t);
}
