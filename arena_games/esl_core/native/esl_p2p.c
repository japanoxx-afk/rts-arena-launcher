/* Copied from japanoxx-afk/rts-arena-launcher arena_games/mmyth_p2p/mmp2p.c (천년의신화 경기 중계); built with MMP2P_EMBEDDED.
 * The relay protocol is shared with the ESL NAS server (game-servers/esl-live, esl_relay.py). Change it there first. */
#ifndef ESL_P2P_STANDALONE                       /* 시험(native/test)만 따로 쓰는 DLL 로 빌드한다 */
#define MMP2P_EMBEDDED
#endif
/* mmp2p — 천년의신화 경기 연결(DirectPlay TCP/IP)을 통합런처 서버로 중계한다.
 *
 * DirectPlay(dpwsockx.dll)는 참가자마다 TCP 2300~ 을 열고 UDP 2350~ 을 묶은 뒤 **서로에게** 접속한다:
 *   방 찾기   참가자 → 방장:47624 (UDP + TCP, dplaysvr.exe 가 받아 방장 게임의 UDP 소켓으로 넘긴다)
 *             방장 → 참가자의 TCP 포트로 접속해 답한다
 *   보장 글   보내는 쪽이 상대의 TCP 포트로 접속한다 (연결 하나는 한 방향만 쓴다)
 *   비보장 글 서로의 UDP 포트로 직접
 * 그래서 공유기 뒤에서는 방장뿐 아니라 참가자도 포트를 열어야 했다. 이 DLL 은 dpwsockx 의 Winsock 호출(import 표)을 받아
 * 모든 연결을 서버(deploy/mmyth-live 의 Relay)로 돌린다 — 게임은 밖으로 나가는 연결만 쓴다.
 *
 *   - 시작: 서버에 조종 연결 "CTL 1" → 가상 IP(10.207.x.y)를 받는다. DirectPlay 는 서로를 가상 IP 로 안다
 *     (주소는 받는 쪽이 '연결해 온 주소'로 채우므로 accept·recvfrom 이 돌려주는 주소만 맞추면 된다).
 *   - sendto(방장:47624)     → 조종 연결로 "ENUM <방장 공인 IP> <hex>". 서버가 "ENUMR <IP> <받은 게임 수>" 로 답한다:
 *     1 이상이면 중계로만 간다 (connect(방장:47624) 는 거절 — 직접 연결과 섞이면 서로 다른 주소로 알게 된다).
 *     0 이면 그 주소에 중계를 쓰는 게임이 없다 (같은 공유기 안·VPN·예전 런처) → 원래대로 직접 보낸다.
 *   - 방장이 "ENUM" 을 받으면 → dplaysvr 가 하듯 머리의 주소를 보낸 사람(가상 IP)으로 채워 자기 UDP 소켓으로 넣는다.
 *   - connect(가상 IP:포트)  → 그 소켓을 서버에 붙이고 "OUT <토큰> <가상 IP> <포트> <내 포트>" 를 먼저 보낸다.
 *   - 조종 연결의 "IN <번호> <가상 IP> <포트> <받는 포트>" → 서버에 "ACC" 로 붙고 127.0.0.1:<받는 포트>(게임의 listen)에
 *     접속해 둘을 잇는다. accept·getpeername 은 127.0.0.1 대신 보낸 사람의 가상 IP 를 돌려준다.
 *   - sendto(가상 IP)        → 서버로 감싸 보낸다. recvfrom 은 서버가 감싼 것을 풀어 보낸 사람의 가상 IP 로 돌려준다.
 *
 * 서버 연결은 시작하자마자 뒤에서 맺고, 끊기거나 실패하면 5초마다 다시 시도한다 (2026-12-05 — 예전에는 게임이 소켓을 처음 쓸 때
 * 한 번만 시도해서, 그때 실패한 방장은 그 판 내내 중계에 없었고 참가자는 방에 들어갈 수 없었다). 게임의 UDP 포트는 서버 연결과
 * 상관없이 기억해 두었다가 연결되는 즉시 등록한다.
 *
 * 설정: DLL 옆 mmp2p.ini  [mmp2p] server=<이름 또는 IP>  port=6116  log=1
 * 서버에 못 붙으면 아무것도 바꾸지 않는다 (원래 DirectPlay 그대로).
 * 불러오기: 게임 실행 파일(.arena 섹션, mmyth_edit_src/edit.c)이 LoadLibrary 뒤 mmp2p_start() 를 부른다.
 */
#ifdef _MSC_VER
#define _WINSOCK_DEPRECATED_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#pragma warning(disable: 4100 4127 4133 4152 4204 4221 4244 4267 4306 4311 4312 4996)
#endif
#include <winsock2.h>
#include <windows.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>

#define VIP_NET   0x0ACF0000u                    /* 10.207.0.0 (호스트 순서) */
#define VIP_MASK  0xFFFF0000u
#define DPLAY_PORT 47624
#define MAX_SOCKS 128
#define MAX_PEERS 64

typedef struct {
    SOCKET s;
    int used, stream, nonblocking;
    u_short udp_port;                            /* 서버에 등록한 UDP 포트 (호스트 순서), 0 = 아님 */
    struct sockaddr_in peer;                     /* 중계로 이어진 TCP 의 상대 (가상 주소) */
    int has_peer;
} sock_t;

#ifndef MMP2P_EMBEDDED
static HMODULE g_self;
#endif
static CRITICAL_SECTION g_cs, g_log_cs, g_ctl_cs;
static int g_inited, g_log_on = 1;
static char g_dir[MAX_PATH], g_server[128] = "akansas.synology.me";
static int g_port = 6120;                        /* ESL NAS 서버의 경기 중계 (천년의신화는 6116) */
static sock_t g_socks[MAX_SOCKS];

static volatile LONG g_active;                   /* 1 = 서버에 붙어 있다 */
static DWORD g_failed_at;
static int g_fail_reason;                        /* 마지막으로 기록한 실패 까닭 (같은 까닭은 한 번만 기록) */
static SOCKET g_ctl = INVALID_SOCKET;
static struct sockaddr_in g_relay;
static u_long g_vip;                             /* 내 가상 IP (네트워크 순서) */
static char g_token[64];
static unsigned char g_key[4];

static struct { u_short local_port; struct sockaddr_in peer; DWORD tick; } g_incoming[MAX_PEERS];

/* 방 찾기: 마지막으로 물어본 주소와 서버의 답 (0 = 기다리는 중, 1 = 중계를 쓰는 게임이 있다, 2 = 없다 → 직접) */
static u_long g_enum_ip, g_enum_vip;             /* g_enum_vip = 그 주소에서 중계에 붙은 게임(방장)의 가상 IP (서버 1.9+) */
static volatile LONG g_enum_state;
static HANDLE g_enum_event;
static char g_enum_data[1024];
static int g_enum_len;

/* ---------- 기록 ---------- */
static void say(const char *fmt, ...)
{
    char path[MAX_PATH + 16];
    va_list ap;
    FILE *f;
    SYSTEMTIME t;
    if (!g_log_on) return;
    EnterCriticalSection(&g_log_cs);
    wsprintfA(path, "%smmp2p.log", g_dir);
    f = fopen(path, "a");
    if (f) {
        GetLocalTime(&t);
        fprintf(f, "%02d:%02d:%02d.%03d [%lu] ", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds, GetCurrentThreadId());
        va_start(ap, fmt);
        vfprintf(f, fmt, ap);
        va_end(ap);
        fputc('\n', f);
        fclose(f);
    }
    LeaveCriticalSection(&g_log_cs);
}

static const char *ip_text(u_long nip, char *out)
{
    const unsigned char *b = (const unsigned char *)&nip;
    wsprintfA(out, "%u.%u.%u.%u", b[0], b[1], b[2], b[3]);
    return out;
}

static int is_vip(u_long nip) { return (ntohl(nip) & VIP_MASK) == VIP_NET; }
static void trace(const char *what, u_long vip, u_short port, const char *data, int n);

/* ---------- 소켓 표 ---------- */
static sock_t *sock_find(SOCKET s, int create)
{
    int i, free_at = -1;
    for (i = 0; i < MAX_SOCKS; i++) {
        if (g_socks[i].used && g_socks[i].s == s) return &g_socks[i];
        if (!g_socks[i].used && free_at < 0) free_at = i;
    }
    if (!create || free_at < 0) return NULL;
    memset(&g_socks[free_at], 0, sizeof g_socks[free_at]);
    g_socks[free_at].used = 1;
    g_socks[free_at].s = s;
    return &g_socks[free_at];
}

/* ---------- 서버 연결 ---------- */
static int send_all(SOCKET s, const char *b, int n)
{
    while (n > 0) {
        int r = send(s, b, n, 0);
        if (r <= 0) return -1;
        b += r;
        n -= r;
    }
    return 0;
}

static int read_line(SOCKET s, char *out, int cap, int timeout_ms)
{
    int n = 0;
    while (n < cap - 1) {
        fd_set r;
        struct timeval tv;
        char c;
        if (timeout_ms >= 0) {
            FD_ZERO(&r);
            FD_SET(s, &r);
            tv.tv_sec = timeout_ms / 1000;
            tv.tv_usec = (timeout_ms % 1000) * 1000;
            if (select(0, &r, NULL, NULL, &tv) <= 0) return -1;
        }
        if (recv(s, &c, 1, 0) != 1) return -1;
        if (c == '\n') break;
        if (c != '\r') out[n++] = c;
    }
    out[n] = 0;
    return n;
}

static SOCKET tcp_to_relay(int timeout_ms)
{
    SOCKET s = socket(AF_INET, SOCK_STREAM, 0);
    u_long nb = 1;
    fd_set w, x;
    struct timeval tv;
    BOOL on = TRUE;
    if (s == INVALID_SOCKET) return s;
    ioctlsocket(s, FIONBIO, &nb);
    connect(s, (struct sockaddr *)&g_relay, sizeof g_relay);
    FD_ZERO(&w); FD_SET(s, &w);
    FD_ZERO(&x); FD_SET(s, &x);
    tv.tv_sec = timeout_ms / 1000;
    tv.tv_usec = (timeout_ms % 1000) * 1000;
    if (select(0, NULL, &w, &x, &tv) <= 0 || !FD_ISSET(s, &w)) {
        closesocket(s);
        return INVALID_SOCKET;
    }
    nb = 0;
    ioctlsocket(s, FIONBIO, &nb);
    setsockopt(s, IPPROTO_TCP, TCP_NODELAY, (char *)&on, sizeof on);
    setsockopt(s, SOL_SOCKET, SO_KEEPALIVE, (char *)&on, sizeof on);
    return s;
}

static void ctl_send(const char *line)
{
    EnterCriticalSection(&g_ctl_cs);
    if (g_ctl != INVALID_SOCKET) send_all(g_ctl, line, lstrlenA(line));
    LeaveCriticalSection(&g_ctl_cs);
}

static void udp_register(SOCKET s, u_short port)
{
    char p[10];
    memcpy(p, "MMR\x01", 4);
    memcpy(p + 4, g_key, 4);
    p[8] = (char)(port >> 8);
    p[9] = (char)port;
    sendto(s, p, sizeof p, 0, (struct sockaddr *)&g_relay, sizeof g_relay);
}

typedef struct { int number; struct sockaddr_in from; u_short to_port; } incoming_t;

static DWORD WINAPI bridge_thread(LPVOID arg)
{
    incoming_t in = *(incoming_t *)arg;
    SOCKET far_ = INVALID_SOCKET, local = INVALID_SOCKET;
    struct sockaddr_in me, to;
    char line[160], buf[16384], a[32];
    int len = sizeof me, i, slot = -1;
    long got_in = 0, got_out = 0;
    BOOL on = TRUE;
    HeapFree(GetProcessHeap(), 0, arg);

    far_ = tcp_to_relay(8000);
    if (far_ == INVALID_SOCKET) { say("IN %d: 서버에 붙지 못함", in.number); return 0; }
    wsprintfA(line, "ACC %s %d\n", g_token, in.number);
    if (send_all(far_, line, lstrlenA(line))) { say("IN %d: ACC 를 보내지 못함", in.number); goto done; }

    local = socket(AF_INET, SOCK_STREAM, 0);
    memset(&me, 0, sizeof me);
    me.sin_family = AF_INET;
    me.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(local, (struct sockaddr *)&me, sizeof me) || getsockname(local, (struct sockaddr *)&me, &len)) {
        say("IN %d: 내부 소켓 준비 실패 (오류 %d)", in.number, WSAGetLastError());
        goto done;
    }
    EnterCriticalSection(&g_cs);                 /* 게임의 accept 가 이 포트를 보면 보낸 사람의 가상 주소로 바꾼다 */
    for (i = 0; i < MAX_PEERS; i++)
        if (!g_incoming[i].local_port || GetTickCount() - g_incoming[i].tick > 600000) { slot = i; break; }
    if (slot < 0) slot = 0;
    g_incoming[slot].local_port = me.sin_port;
    g_incoming[slot].peer = in.from;
    g_incoming[slot].tick = GetTickCount();
    LeaveCriticalSection(&g_cs);
    memset(&to, 0, sizeof to);
    to.sin_family = AF_INET;
    to.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    to.sin_port = htons(in.to_port);
    setsockopt(local, IPPROTO_TCP, TCP_NODELAY, (char *)&on, sizeof on);
    if (connect(local, (struct sockaddr *)&to, sizeof to)) {
        say("IN %d: 게임의 포트 %u 에 붙지 못함 (err %d)", in.number, in.to_port, WSAGetLastError());
        goto done;
    }
    say("IN %d: %s:%u → 내 포트 %u", in.number, ip_text(in.from.sin_addr.s_addr, a), ntohs(in.from.sin_port), in.to_port);
    for (;;) {
        fd_set r;
        int n;
        FD_ZERO(&r);
        FD_SET(far_, &r);
        FD_SET(local, &r);
        if (select(0, &r, NULL, NULL, NULL) <= 0) break;
        if (FD_ISSET(far_, &r)) {
            n = recv(far_, buf, sizeof buf, 0);
            if (n <= 0 || send_all(local, buf, n)) break;
            trace("TCP ←", in.from.sin_addr.s_addr, in.from.sin_port, buf, n);
            got_in += n;
        }
        if (FD_ISSET(local, &r)) {
            n = recv(local, buf, sizeof buf, 0);
            if (n <= 0 || send_all(far_, buf, n)) break;
            got_out += n;
        }
    }
    say("IN %d 닫힘 (받음 %ld · 보냄 %ld바이트)", in.number, got_in, got_out);
done:
    if (far_ != INVALID_SOCKET) closesocket(far_);
    if (local != INVALID_SOCKET) closesocket(local);
    return 0;
}

static int unhex(const char *text, unsigned char *out, int cap)
{
    int n = 0;
    while (text[0] && text[1] && n < cap) {
        int v, k;
        for (v = 0, k = 0; k < 2; k++) {
            char c = text[k];
            v = v * 16 + (c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 :
                          c >= 'A' && c <= 'F' ? c - 'A' + 10 : 0);
        }
        out[n++] = (unsigned char)v;
        text += 2;
    }
    return n;
}

/* 방 찾기 요청을 방장 게임의 UDP 소켓으로 넣는다 — dplaysvr.exe 가 47624 로 받은 것을 넘길 때와 같은 모양:
 * 머리 [길이 2][b0 fa→ca][sockaddr_in: 포트 = 보낸 사람의 TCP 포트, 주소 = 보낸 사람] */
static void deliver_enum(u_long from_vip, const char *hex)
{
    unsigned char p[1024];
    struct sockaddr_in to;
    SOCKET s;
    int n = unhex(hex, p, sizeof p), i, sent = 0;
    if (n < 20 || p[2] != 0xb0) return;
    p[3] = 0xca;
    memcpy(p + 8, &from_vip, 4);
    s = socket(AF_INET, SOCK_DGRAM, 0);
    memset(&to, 0, sizeof to);
    to.sin_family = AF_INET;
    to.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    EnterCriticalSection(&g_cs);
    for (i = 0; i < MAX_SOCKS; i++)
        if (g_socks[i].used && g_socks[i].udp_port) {
            to.sin_port = htons(g_socks[i].udp_port);
            sendto(s, (char *)p, n, 0, (struct sockaddr *)&to, sizeof to);
            sent++;
        }
    LeaveCriticalSection(&g_cs);
    closesocket(s);
    if (sent) { char a[32]; say("ENUM ← %s (%d바이트)", ip_text(from_vip, a), n); }
}

static DWORD WINAPI control_thread(LPVOID arg)
{
    SOCKET s = (SOCKET)(ULONG_PTR)arg;
    char line[4200];
    while (read_line(s, line, sizeof line, -1) >= 0) {
        if (!strncmp(line, "IN ", 3)) {
            int number, from_port, to_port;
            char ip[64];
            if (sscanf(line + 3, "%d %63s %d %d", &number, ip, &from_port, &to_port) == 4) {
                incoming_t *in = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof *in);
                HANDLE t;
                in->number = number;
                in->from.sin_family = AF_INET;
                in->from.sin_addr.s_addr = inet_addr(ip);
                in->from.sin_port = htons((u_short)from_port);
                in->to_port = (u_short)to_port;
                say("IN %d 받음: %s:%d → 내 포트 %d", number, ip, from_port, to_port);
                t = CreateThread(NULL, 0, bridge_thread, in, 0, NULL);
                if (t) CloseHandle(t);
            }
        } else if (!strncmp(line, "ENUMR ", 6)) {
            char ip[64], vip[64] = "";
            int count = 0;
            if (sscanf(line + 6, "%63s %d %63s", ip, &count, vip) >= 2 && inet_addr(ip) == g_enum_ip) {
                if (count && vip[0] && is_vip(inet_addr(vip))) g_enum_vip = inet_addr(vip);
                char data[sizeof g_enum_data];
                int n;
                EnterCriticalSection(&g_cs);
                n = g_enum_len;
                memcpy(data, g_enum_data, n);
                LeaveCriticalSection(&g_cs);
                if (!count && n > 0) {           /* 그 주소에는 중계를 쓰는 게임이 없다: 원래 가던 대로 */
                    struct sockaddr_in to;
                    SOCKET d = socket(AF_INET, SOCK_DGRAM, 0);
                    memset(&to, 0, sizeof to);
                    to.sin_family = AF_INET;
                    to.sin_addr.s_addr = g_enum_ip;
                    to.sin_port = htons(DPLAY_PORT);
                    sendto(d, data, n, 0, (struct sockaddr *)&to, sizeof to);
                    closesocket(d);
                    say("ENUM %s: 중계를 쓰는 게임 없음 → 직접", ip);
                }
                InterlockedExchange(&g_enum_state, count ? 1 : 2);
                SetEvent(g_enum_event);
            }
        } else if (!strncmp(line, "ENUM ", 5)) {
            char ip[64];
            const char *hex = strchr(line + 5, ' ');
            if (hex && hex - (line + 5) < 60) {
                memcpy(ip, line + 5, hex - (line + 5));
                ip[hex - (line + 5)] = 0;
                deliver_enum(inet_addr(ip), hex + 1);
            }
        }
    }
    say("서버 연결이 끊김");
    EnterCriticalSection(&g_ctl_cs);
    if (g_ctl == s) {
        g_ctl = INVALID_SOCKET;
        InterlockedExchange(&g_active, 0);
        g_failed_at = GetTickCount();
    }
    LeaveCriticalSection(&g_ctl_cs);
    closesocket(s);
    return 0;
}

static DWORD WINAPI keepalive_thread(LPVOID arg)
{
    (void)arg;
    for (;;) {
        int i;
        Sleep(8000);
        if (!g_active) continue;
        ctl_send("PING\n");
        EnterCriticalSection(&g_cs);
        for (i = 0; i < MAX_SOCKS; i++)
            if (g_socks[i].used && g_socks[i].udp_port) udp_register(g_socks[i].s, g_socks[i].udp_port);
        LeaveCriticalSection(&g_cs);
    }
}

static void register_udp_ports(void)
{
    int i;
    EnterCriticalSection(&g_cs);
    for (i = 0; i < MAX_SOCKS; i++)
        if (g_socks[i].used && g_socks[i].udp_port) {
            udp_register(g_socks[i].s, g_socks[i].udp_port);
            udp_register(g_socks[i].s, g_socks[i].udp_port);
            say("UDP 포트 %u 등록", g_socks[i].udp_port);
        }
    LeaveCriticalSection(&g_cs);
}

static void fail(int reason, const char *detail)
{
    static const char *const why[] = {"", "서버 주소를 찾지 못함", "TCP 연결 안 됨", "서버 응답이 이상함"};
    g_failed_at = GetTickCount() | 1;
    if (reason == g_fail_reason) return;         /* 다시 시도할 때마다 같은 줄을 쓰지 않는다 */
    g_fail_reason = reason;
    say("서버 %s:%d 에 붙지 못함 — %s%s (5초마다 다시 시도, 그동안은 중계 없이 원래대로)", g_server, g_port, why[reason], detail);
}

/* 서버에 붙어 있으면 1. 안 붙어 있으면 한 번 시도한다 (실패한 뒤 5초 안에는 다시 시도하지 않는다). */
static int relay_on(void)
{
    static LONG keepalive_started;
    char line[256], vip[64], key[32], pub[64], detail[64];
    struct hostent *h;
    SOCKET s;
    HANDLE t;
    int ok = 0;
    if (g_active) return 1;
    EnterCriticalSection(&g_ctl_cs);
    if (g_active || (g_failed_at && GetTickCount() - g_failed_at < 5000)) {
        LeaveCriticalSection(&g_ctl_cs);
        return g_active;
    }
    memset(&g_relay, 0, sizeof g_relay);
    g_relay.sin_family = AF_INET;
    g_relay.sin_port = htons((u_short)g_port);
    g_relay.sin_addr.s_addr = inet_addr(g_server);
    if (g_relay.sin_addr.s_addr == INADDR_NONE) {
        h = gethostbyname(g_server);
        if (h && h->h_addr_list[0]) memcpy(&g_relay.sin_addr, h->h_addr_list[0], 4);
    }
    if (g_relay.sin_addr.s_addr == INADDR_NONE) {
        wsprintfA(detail, " (오류 %d)", WSAGetLastError());
        fail(1, detail);
    } else if ((s = tcp_to_relay(4000)) == INVALID_SOCKET) {
        wsprintfA(detail, " (%s, 오류 %d)", ip_text(g_relay.sin_addr.s_addr, vip), WSAGetLastError());
        fail(2, detail);
    } else if (!send_all(s, "CTL 1\n", 6) && read_line(s, line, sizeof line, 4000) > 0 &&
               sscanf(line, "OK %63s %63s %31s %63s", vip, g_token, key, pub) == 4 && lstrlenA(key) == 8) {
        unhex(key, g_key, 4);
        g_vip = inet_addr(vip);
        g_ctl = s;
        InterlockedExchange(&g_active, 1);
        g_failed_at = 0;
        g_fail_reason = 0;
        ok = 1;
        say("서버 %s:%d 연결 — 가상 IP %s (서버가 본 주소 %s)", g_server, g_port, vip, pub);
        t = CreateThread(NULL, 0, control_thread, (LPVOID)(ULONG_PTR)s, 0, NULL);
        if (t) CloseHandle(t);
        if (!InterlockedExchange(&keepalive_started, 1)) {
            t = CreateThread(NULL, 0, keepalive_thread, NULL, 0, NULL);
            if (t) CloseHandle(t);
        }
    } else {
        closesocket(s);
        fail(3, "");
    }
    LeaveCriticalSection(&g_ctl_cs);
    if (ok) register_udp_ports();                /* 서버에 붙기 전에 게임이 묶어 둔 UDP 포트 */
    return g_active;
}

/* 시작하자마자 서버에 붙고, 끊기거나 실패하면 다시 붙는다 (방장이 방을 만들기 전에 이미 중계에 있게) */
static DWORD WINAPI connector_thread(LPVOID arg)
{
    (void)arg;
    for (;;) {
        if (!g_active) relay_on();
        Sleep(5000);
    }
}

/* 주고받은 자료의 앞부분을 16진수로 기록한다 (참가가 어디서 멈추는지 보려고 — 처음 300개만). DirectPlay 글에는
 * 플레이어 주소가 들어 있어, 어느 주소가 오가는지도 여기서 보인다. */
static void trace(const char *what, u_long vip, u_short port, const char *data, int n)
{
    static const char HEX[] = "0123456789abcdef";
    static volatile LONG count;
    char hex[2 * 96 + 1], a[32];
    int i, k = n < 96 ? n : 96;
    if (n <= 0 || InterlockedIncrement(&count) > 300) return;
    for (i = 0; i < k; i++) { hex[2 * i] = HEX[(unsigned char)data[i] >> 4]; hex[2 * i + 1] = HEX[data[i] & 15]; }
    hex[2 * k] = 0;
    say("%s %s:%u %d바이트 %s", what, ip_text(vip, a), ntohs(port), n, hex);
}

/* 중계 UDP 를 처음 주고받은 상대만 기록한다 (경기 중에는 초당 수십 개라 다 적지 않는다) */
static void udp_first(int sending, u_long vip, u_short port)
{
    static struct { u_long vip; u_short port; char dir; } seen[64];
    static int count;
    char a[32];
    int i;
    EnterCriticalSection(&g_log_cs);
    for (i = 0; i < count; i++)
        if (seen[i].vip == vip && seen[i].port == port && seen[i].dir == (char)sending) {
            LeaveCriticalSection(&g_log_cs);
            return;
        }
    if (count < 64) { seen[count].vip = vip; seen[count].port = port; seen[count].dir = (char)sending; count++; }
    LeaveCriticalSection(&g_log_cs);
    say("UDP %s %s:%u (중계, 처음)", sending ? "→" : "←", ip_text(vip, a), ntohs(port));
}

/* 중계 밖(가상 IP 가 아닌 곳)으로 가는 연결·UDP — 공유기 뒤에서는 닿지 않는다. 처음 몇 번만 기록. */
static void outside(const char *what, u_long ip, u_short port)
{
    static volatile LONG count;
    char a[32];
    if (ip == g_relay.sin_addr.s_addr || ip == htonl(INADDR_LOOPBACK) || ip == INADDR_BROADCAST) return;
    if (InterlockedIncrement(&count) > 20) return;
    say("%s %s:%u — 중계 밖 주소 (직접)", what, ip_text(ip, a), ntohs(port));
}

/* DirectPlay 는 자기 주소를 gethostname + gethostbyname 으로 알아내 방장·참가자에게 알린다 (DirectPlay 가 공유기와 안 맞는
 * 까닭). 서로 '내 주소' 로 알려 준 공유기 안쪽 주소(192.168.x.x)는 상대가 닿을 수 없다 → 중계에 붙어 있으면 가상 IP 로 답한다.
 * (2026-12-05: 방에 들어갔는데 참여자가 안 보임 — 참가 요청·답은 오갔지만 그 뒤가 끊김) */
static struct hostent *WINAPI h_gethostbyname(const char *name)
{
    static struct hostent fake;
    static char *list[2];
    static u_long addr;
    static char host[256];
    static volatile LONG told;
    struct hostent *r = gethostbyname(name);
    int mine;
    if (!g_active || !r || r->h_addrtype != AF_INET) return r;
    mine = !name || !*name;
    if (!mine && !gethostname(host, sizeof host)) mine = !lstrcmpiA(name, host);
    if (!mine && !lstrcmpiA(name, "localhost")) return r;
    if (!mine) return r;
    addr = g_vip;
    list[0] = (char *)&addr;
    list[1] = NULL;
    fake = *r;
    fake.h_addr_list = list;
    fake.h_length = 4;
    if (!InterlockedExchange(&told, 1)) {
        char a[32];
        say("내 주소 묻기(gethostbyname %s) → 가상 IP %s 로 답함", name ? name : "(없음)", ip_text(g_vip, a));
    }
    return &fake;
}

/* ---------- dpwsockx 가 부르는 Winsock ---------- */
static SOCKET WINAPI h_socket(int af, int type, int proto)
{
    SOCKET s = socket(af, type, proto);
    if (s != INVALID_SOCKET && af == AF_INET) {
        sock_t *e;
        EnterCriticalSection(&g_cs);
        e = sock_find(s, 1);
        if (e) e->stream = type == SOCK_STREAM;
        LeaveCriticalSection(&g_cs);
    }
    return s;
}

static int WINAPI h_closesocket(SOCKET s)
{
    sock_t *e;
    EnterCriticalSection(&g_cs);
    e = sock_find(s, 0);
    if (e) e->used = 0;
    LeaveCriticalSection(&g_cs);
    return closesocket(s);
}

static int WINAPI h_ioctlsocket(SOCKET s, long cmd, u_long *arg)
{
    int r = ioctlsocket(s, cmd, arg);
    if (!r && cmd == (long)FIONBIO && arg) {
        sock_t *e;
        EnterCriticalSection(&g_cs);
        e = sock_find(s, 0);
        if (e) e->nonblocking = *arg != 0;
        LeaveCriticalSection(&g_cs);
    }
    return r;
}

static int WINAPI h_bind(SOCKET s, const struct sockaddr *addr, int len)
{
    const struct sockaddr_in *in = (const void *)addr;
    int r = bind(s, addr, len), e = WSAGetLastError();
    if (!r && addr && len >= (int)sizeof *in && in->sin_family == AF_INET && in->sin_port) {
        int active = relay_on();
        sock_t *k;
        EnterCriticalSection(&g_cs);
        k = sock_find(s, 0);
        if (k && !k->stream) {                   /* 게임의 UDP 소켓 (2350~): 서버가 이 소켓으로 보내게 등록 */
            k->udp_port = ntohs(in->sin_port);  /* 서버에 아직 못 붙었어도 기억한다 — 붙는 즉시 등록 */
            if (active) {
                udp_register(s, k->udp_port);
                udp_register(s, k->udp_port);
                say("UDP 포트 %u 등록", k->udp_port);
            } else {
                say("UDP 포트 %u — 서버에 붙으면 등록", k->udp_port);
            }
        }
        LeaveCriticalSection(&g_cs);
    }
    WSASetLastError(e);
    return r;
}

static int WINAPI h_connect(SOCKET s, const struct sockaddr *name, int len)
{
    const struct sockaddr_in *to = (const void *)name;
    struct sockaddr_in me, redirected;
    char line[200], a[32];
    int nonblocking = 0, n = sizeof me, r, err = 0;
    sock_t *e;
    if (!name || len < (int)sizeof *to || to->sin_family != AF_INET || !relay_on())
        return connect(s, name, len);
    if (ntohs(to->sin_port) == DPLAY_PORT && !is_vip(to->sin_addr.s_addr) &&
        to->sin_addr.s_addr != htonl(INADDR_LOOPBACK)) {
        /* 방 찾기의 TCP 쪽. 바로 앞의 UDP 쪽(sendto)이 서버에 물었다 — 답을 잠깐 기다려 정한다.
         * 답이 없으면(예전 서버) 중계로만 간다. */
        if (to->sin_addr.s_addr != g_enum_ip) return connect(s, name, len);
        WaitForSingleObject(g_enum_event, 700);
        if (g_enum_state == 2) return connect(s, name, len);
        WSASetLastError(WSAECONNREFUSED);
        return SOCKET_ERROR;
    }
    if (!is_vip(to->sin_addr.s_addr) && g_enum_ip && to->sin_addr.s_addr == g_enum_ip) {
        /* 방장의 공인 주소:게임 포트로 바로 가는 연결 (게임이 방 목록에서 받은 주소). 직접 닿으면 방장은 나를 공인 주소로,
         * 중계로는 가상 IP 로 알게 되어 참가가 끝나지 않는다 (2026-12-06: 방에는 들어가는데 참여자가 안 보임) → 중계로 돌린다. */
        static volatile LONG told;
        if (!g_enum_state) WaitForSingleObject(g_enum_event, 700);
        if (g_enum_state == 1 && g_enum_vip) {
            char a[32], b[32];
            redirected = *to;
            redirected.sin_addr.s_addr = g_enum_vip;
            if (InterlockedIncrement(&told) <= 5)
                say("connect %s:%u → 방장의 가상 IP %s 로 돌림 (중계)", ip_text(to->sin_addr.s_addr, a), ntohs(to->sin_port),
                    ip_text(g_enum_vip, b));
            to = &redirected;
        }
    }
    if (!is_vip(to->sin_addr.s_addr)) {
        outside("connect", to->sin_addr.s_addr, to->sin_port);
        return connect(s, name, len);
    }

    EnterCriticalSection(&g_cs);
    e = sock_find(s, 0);
    if (e) nonblocking = e->nonblocking;
    LeaveCriticalSection(&g_cs);
    /* 소켓의 방식(기다림·안 기다림)은 건드리지 않는다: 붙을 때까지 select 로 기다린 뒤 첫 줄을 보낸다 */
    r = connect(s, (struct sockaddr *)&g_relay, sizeof g_relay);
    err = r ? WSAGetLastError() : 0;
    if (r && (err == WSAEWOULDBLOCK || err == WSAEINPROGRESS || err == WSAEALREADY)) {
        fd_set w, x;
        struct timeval tv = { 6, 0 };
        FD_ZERO(&w); FD_SET(s, &w);
        FD_ZERO(&x); FD_SET(s, &x);
        r = select(0, NULL, &w, &x, &tv) > 0 && FD_ISSET(s, &w) ? 0 : SOCKET_ERROR;
        if (r) err = WSAETIMEDOUT;
        nonblocking = 1;
    }
    if (!r) {
        int sent = 0, total, tries = 0;
        memset(&me, 0, sizeof me);
        getsockname(s, (struct sockaddr *)&me, &n);
        wsprintfA(line, "OUT %s %s %u %u\n", g_token, ip_text(to->sin_addr.s_addr, a), ntohs(to->sin_port),
                  ntohs(me.sin_port));
        total = lstrlenA(line);
        while (sent < total && tries < 200) {
            int k = send(s, line + sent, total - sent, 0);
            if (k > 0) { sent += k; continue; }
            err = WSAGetLastError();
            if (err != WSAEWOULDBLOCK) break;
            Sleep(10);
            tries++;
        }
        r = sent == total ? 0 : SOCKET_ERROR;
    }
    say("connect %s:%u → 서버 %s (오류 %d)", ip_text(to->sin_addr.s_addr, a), ntohs(to->sin_port), r ? "실패" : "연결",
        r ? err : 0);
    if (r) {
        WSASetLastError(WSAECONNREFUSED);
        return SOCKET_ERROR;
    }
    EnterCriticalSection(&g_cs);
    e = sock_find(s, 1);
    if (e) { e->peer = *to; e->has_peer = 1; e->stream = 1; e->nonblocking = nonblocking; }
    LeaveCriticalSection(&g_cs);
    if (nonblocking) {                           /* 게임은 '진행 중'을 기다린 뒤 select 로 확인한다 — 이미 이어져 있다 */
        WSASetLastError(WSAEWOULDBLOCK);
        return SOCKET_ERROR;
    }
    return 0;
}

static SOCKET WINAPI h_accept(SOCKET s, struct sockaddr *addr, int *len)
{
    struct sockaddr_in from;
    int n = sizeof from, i, e;
    SOCKET r;
    memset(&from, 0, sizeof from);
    r = accept(s, (struct sockaddr *)&from, &n);
    e = WSAGetLastError();
    if (r == INVALID_SOCKET) { WSASetLastError(e); return r; }
    if (from.sin_addr.s_addr == htonl(INADDR_LOOPBACK)) {
        EnterCriticalSection(&g_cs);
        for (i = 0; i < MAX_PEERS; i++)
            if (g_incoming[i].local_port && g_incoming[i].local_port == from.sin_port) {
                sock_t *k = sock_find(r, 1);
                from = g_incoming[i].peer;
                g_incoming[i].local_port = 0;
                if (k) { k->stream = 1; k->peer = from; k->has_peer = 1; }
                break;
            }
        LeaveCriticalSection(&g_cs);
    }
    if (addr && len) {
        if (*len > (int)sizeof from) *len = sizeof from;
        memcpy(addr, &from, *len);
    }
    return r;
}

static int WINAPI h_getpeername(SOCKET s, struct sockaddr *name, int *len)
{
    sock_t *e;
    struct sockaddr_in peer;
    int has = 0;
    EnterCriticalSection(&g_cs);
    e = sock_find(s, 0);
    if (e && e->has_peer) { peer = e->peer; has = 1; }
    LeaveCriticalSection(&g_cs);
    if (!has || !name || !len || *len < (int)sizeof peer) return getpeername(s, name, len);
    memcpy(name, &peer, sizeof peer);
    *len = sizeof peer;
    return 0;
}

static int WINAPI h_sendto(SOCKET s, const char *buf, int n, int flags, const struct sockaddr *to_, int tolen)
{
    const struct sockaddr_in *to = (const void *)to_;
    if (to && tolen >= (int)sizeof *to && to->sin_family == AF_INET && n > 0 && relay_on()) {
        u_long ip = to->sin_addr.s_addr;
        if (ntohs(to->sin_port) == DPLAY_PORT && ip != INADDR_BROADCAST && ip != htonl(INADDR_LOOPBACK) && !is_vip(ip)) {
            static const char HEX[] = "0123456789abcdef";            /* 방 찾기 요청 → 서버가 그 주소의 게임들에게 */
            char line[2300], a[32];
            int at, i;
            if (n > 1000) return n;
            at = wsprintfA(line, "ENUM %s ", ip_text(ip, a));
            for (i = 0; i < n; i++) {
                line[at++] = HEX[(unsigned char)buf[i] >> 4];
                line[at++] = HEX[buf[i] & 15];
            }
            line[at++] = '\n';
            line[at] = 0;
            EnterCriticalSection(&g_cs);
            g_enum_ip = ip;
            g_enum_len = n;
            memcpy(g_enum_data, buf, n);
            LeaveCriticalSection(&g_cs);
            InterlockedExchange(&g_enum_state, 0);
            ResetEvent(g_enum_event);
            ctl_send(line);
            say("ENUM → %s (%d바이트)", a, n);
            return n;
        }
        if (!is_vip(ip) && g_enum_ip && ip == g_enum_ip && g_enum_state == 1 && g_enum_vip)
            ip = g_enum_vip;                     /* 방장의 공인 주소로 가는 UDP 도 중계로 */
        if (is_vip(ip)) {
            char stack[1600], *p = n + 16 <= (int)sizeof stack ? stack : HeapAlloc(GetProcessHeap(), 0, n + 16);
            struct sockaddr_in me;
            int len = sizeof me, r, e;
            if (!p) { WSASetLastError(WSAENOBUFS); return SOCKET_ERROR; }
            memset(&me, 0, sizeof me);
            getsockname(s, (struct sockaddr *)&me, &len);
            memcpy(p, "MMR\x03", 4);
            memcpy(p + 4, g_key, 4);
            memcpy(p + 8, &ip, 4);
            memcpy(p + 12, &to->sin_port, 2);
            memcpy(p + 14, &me.sin_port, 2);
            memcpy(p + 16, buf, n);
            r = sendto(s, p, n + 16, flags, (struct sockaddr *)&g_relay, sizeof g_relay);
            e = WSAGetLastError();
            udp_first(1, ip, to->sin_port);
            trace("UDP →", ip, to->sin_port, buf, n);
            if (p != stack) HeapFree(GetProcessHeap(), 0, p);
            WSASetLastError(e);
            return r < 0 ? r : n;
        }
    }
    if (to && tolen >= (int)sizeof *to && to->sin_family == AF_INET && g_active) outside("UDP", to->sin_addr.s_addr, to->sin_port);
    return sendto(s, buf, n, flags, to_, tolen);
}

static int WINAPI h_recvfrom(SOCKET s, char *buf, int n, int flags, struct sockaddr *from_, int *fromlen)
{
    char stack[2048], *p;
    struct sockaddr_in from;
    int r, e, len;
    if (!g_active || n <= 0) return recvfrom(s, buf, n, flags, from_, fromlen);
    p = n + 12 <= (int)sizeof stack ? stack : HeapAlloc(GetProcessHeap(), 0, n + 12);
    if (!p) return recvfrom(s, buf, n, flags, from_, fromlen);
    for (;;) {
        len = sizeof from;
        memset(&from, 0, sizeof from);
        r = recvfrom(s, p, n + 12, flags, (struct sockaddr *)&from, &len);
        e = WSAGetLastError();
        if (r >= 4 && from.sin_addr.s_addr == g_relay.sin_addr.s_addr && from.sin_port == g_relay.sin_port &&
            !memcmp(p, "MMR", 3)) {
            if (p[3] != 4 || r < 12) continue;                         /* 등록 확인 등: 게임에는 보이지 않는다 */
            memcpy(&from.sin_addr, p + 4, 4);                          /* 보낸 사람의 가상 IP · 포트 */
            memcpy(&from.sin_port, p + 8, 2);
            udp_first(0, from.sin_addr.s_addr, from.sin_port);
            r -= 12;
            memcpy(buf, p + 12, r);
            trace("UDP ←", from.sin_addr.s_addr, from.sin_port, buf, r);
        } else if (r > 0) {
            if (r > n) r = n;
            memcpy(buf, p, r);
        }
        break;
    }
    if (r >= 0 && from_ && fromlen) {
        if (*fromlen > (int)sizeof from) *fromlen = sizeof from;
        memcpy(from_, &from, *fromlen);
    }
    if (p != stack) HeapFree(GetProcessHeap(), 0, p);
    WSASetLastError(e);
    return r;
}

/* ---------- WSASendTo (2026-12-06) ----------
 * 게임(MMyth.exe 0x4B5120)은 자기 글을 IDirectPlay4::SendEx 로 보낸다. dpwsockx 는 SendEx 의 UDP 를 sendto 가 아니라
 * ws2_32 의 WSASendTo(겹친 입출력)로 내보낸다 (CI 의 실제 DirectPlay 로 확인) → 위 h_sendto 를 거치지 않아
 * 가상 IP(10.207.x.y)로 그대로 나가 사라졌다. DirectPlay 자체의 글(참가 절차·핑 = Send → sendto)은 중계로 오가는데
 * 게임의 글(방 참여자 표 0x10B 등)만 한 번도 도착하지 않던 까닭이다 — '방에 들어갔는데 참여자가 안 보임'.
 * ws2_32!WSASendTo 의 첫 5바이트(mov edi,edi / push ebp / mov ebp,esp)를 이 함수로 가는 jmp 로 바꾼다. */
typedef int (WINAPI *wsasendto_t)(SOCKET, WSABUF *, DWORD, DWORD *, DWORD, const struct sockaddr *, int, WSAOVERLAPPED *,
                                  LPWSAOVERLAPPED_COMPLETION_ROUTINE);
static wsasendto_t g_real_wsasendto;             /* 원래 함수 (첫 5바이트 + 되돌아가는 jmp) */

typedef struct {
    WSAOVERLAPPED ov;                            /* 맨 앞: 완료 때 이 구조체를 되찾는다 */
    WSAOVERLAPPED *user_ov;
    LPWSAOVERLAPPED_COMPLETION_ROUTINE user_done;
    DWORD size;                                  /* 게임이 보낸 크기 (중계 머리 16바이트 제외) */
    char data[1];
} wsend_t;

static void CALLBACK wsend_done(DWORD error, DWORD moved, WSAOVERLAPPED *ov, DWORD flags)
{
    wsend_t *w = (wsend_t *)ov;
    (void)moved;
    if (w->user_ov) {
        w->user_ov->Internal = ov->Internal;
        w->user_ov->InternalHigh = w->size;
    }
    w->user_done(error, error ? 0 : w->size, w->user_ov, flags);
    HeapFree(GetProcessHeap(), 0, w);
}

static int WINAPI h_WSASendTo(SOCKET s, WSABUF *bufs, DWORD count, DWORD *sent, DWORD flags, const struct sockaddr *to_,
                              int tolen, WSAOVERLAPPED *ov, LPWSAOVERLAPPED_COMPLETION_ROUTINE done)
{
    const struct sockaddr_in *to = (const void *)to_;
    static volatile LONG told;
    u_long ip;
    DWORD i, n = 0;
    if (!to || tolen < (int)sizeof *to || to->sin_family != AF_INET || !bufs || !count || !relay_on())
        return g_real_wsasendto(s, bufs, count, sent, flags, to_, tolen, ov, done);
    ip = to->sin_addr.s_addr;
    if (!is_vip(ip) && g_enum_ip && ip == g_enum_ip && g_enum_state == 1 && g_enum_vip) ip = g_enum_vip;
    if (!is_vip(ip)) {
        if (g_active) outside("UDP(WSASendTo)", ip, to->sin_port);
        return g_real_wsasendto(s, bufs, count, sent, flags, to_, tolen, ov, done);
    }
    for (i = 0; i < count; i++) n += bufs[i].len;
    {
        wsend_t *w = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof *w + 16 + n);
        struct sockaddr_in me;
        WSABUF one;
        DWORD moved = 0, at = 16;
        int len = sizeof me, r, e;
        char *p;
        if (!w) { WSASetLastError(WSAENOBUFS); return SOCKET_ERROR; }
        p = w->data;
        memset(&me, 0, sizeof me);
        getsockname(s, (struct sockaddr *)&me, &len);
        memcpy(p, "MMR\x03", 4);
        memcpy(p + 4, g_key, 4);
        memcpy(p + 8, &ip, 4);
        memcpy(p + 12, &to->sin_port, 2);
        memcpy(p + 14, &me.sin_port, 2);
        for (i = 0; i < count; i++) { memcpy(p + at, bufs[i].buf, bufs[i].len); at += bufs[i].len; }
        one.buf = p;
        one.len = at;
        w->size = n;
        w->user_ov = ov;
        w->user_done = done;
        if (InterlockedIncrement(&told) == 1) say("게임의 글(SendEx → WSASendTo)도 중계로 보냄");
        udp_first(1, ip, to->sin_port);
        trace("UDP ⇒", ip, to->sin_port, p + 16, (int)n);
        if (done) {                              /* 완료 함수: 게임이 보낸 크기로 고쳐 넘기고 버퍼를 푼다 */
            if (ov) w->ov.hEvent = ov->hEvent;
            r = g_real_wsasendto(s, &one, 1, &moved, flags, (struct sockaddr *)&g_relay, sizeof g_relay, &w->ov, wsend_done);
            e = WSAGetLastError();
            if (r == SOCKET_ERROR && e != WSA_IO_PENDING) HeapFree(GetProcessHeap(), 0, w);   /* 완료 함수는 불리지 않는다 */
        } else {
            /* 완료 함수 없이 겹친 입출력이면 게임의 OVERLAPPED 를 그대로 쓴다. UDP 보내기는 바로 끝나므로(자료는 커널이 복사)
             * 돌아온 뒤 버퍼를 풀어도 된다 — 아주 드물게 미뤄지면(WSA_IO_PENDING) 버퍼를 남겨 둔다. */
            r = g_real_wsasendto(s, &one, 1, &moved, flags, (struct sockaddr *)&g_relay, sizeof g_relay, ov, NULL);
            e = WSAGetLastError();
            if (ov && r == 0) ov->InternalHigh = n;
            if (!(r == SOCKET_ERROR && e == WSA_IO_PENDING)) HeapFree(GetProcessHeap(), 0, w);
        }
        if (sent && r == 0) *sent = n;
        WSASetLastError(e);
        return r;
    }
}

static void hook_wsasendto(void)
{
    static const unsigned char PROLOGUE[5] = { 0x8B, 0xFF, 0x55, 0x8B, 0xEC };
    HMODULE ws2 = LoadLibraryA("ws2_32.dll");
    unsigned char *f = ws2 ? (unsigned char *)GetProcAddress(ws2, "WSASendTo") : NULL, *t;
    DWORD old;
    LONG rel;
    if (g_real_wsasendto) return;
    if (!f || memcmp(f, PROLOGUE, 5)) {
        say("WSASendTo 를 받지 못함 (%s) — 게임의 글이 중계로 가지 않을 수 있음",
            f ? "함수 머리가 예상과 다름" : "ws2_32 에 없음");
        return;
    }
    t = VirtualAlloc(NULL, 16, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    if (!t) return;
    memcpy(t, f, 5);
    t[5] = 0xE9;
    rel = (LONG)((f + 5) - (t + 10));
    memcpy(t + 6, &rel, 4);
    if (!VirtualProtect(f, 5, PAGE_EXECUTE_READWRITE, &old)) { say("WSASendTo 를 받지 못함 (쓰기 불가 %lu)", GetLastError()); return; }
    g_real_wsasendto = (wsasendto_t)t;
    rel = (LONG)((unsigned char *)h_WSASendTo - (f + 5));
    f[0] = 0xE9;
    memcpy(f + 1, &rel, 4);
    VirtualProtect(f, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), f, 5);
    say("WSASendTo 연결 (게임의 SendEx 글)");
}

/* ---------- import 표 바꾸기 ---------- */
static const struct { const char *name; void *hook; } HOOKS[] = {
    { "socket", h_socket }, { "closesocket", h_closesocket }, { "ioctlsocket", h_ioctlsocket }, { "bind", h_bind },
    { "connect", h_connect }, { "accept", h_accept }, { "getpeername", h_getpeername }, { "sendto", h_sendto },
    { "recvfrom", h_recvfrom }, { "gethostbyname", h_gethostbyname },
};
#define NCORE 9                                  /* 앞의 9개는 꼭 잡아야 한다 (gethostbyname 은 쓰지 않는 판도 있다) */
#define NHOOKS (sizeof HOOKS / sizeof HOOKS[0])

/* Windows 의 것을 먼저 불러 둔다: 게임 폴더에 대체 dpwsockx.dll (IPXWrapper 등) 이 있어도, 이름이 같은 DLL 이 이미
 * 올라와 있으면 DirectPlay 의 LoadLibrary("dpwsockx.dll") 는 그것을 쓴다 (DLL 검색 순서 — 이미 불러온 같은 이름).
 * 대체본은 Winsock 을 다른 길로 불러 9개 중 일부만 잡혔고(2026-12-05 'Winsock 함수 5개'), 방장 UDP 를 등록하지 못했다. */
static HMODULE load_system(const char *module)
{
    char path[MAX_PATH + 32];
    UINT n = GetSystemDirectoryA(path, MAX_PATH);
    HMODULE m = GetModuleHandleA(module);
    if (m) return m;                             /* 이미 올라와 있으면 그것 (너무 늦게 불렸다) */
    if (n && n < MAX_PATH) {
        wsprintfA(path + n, "\\%s", module);
        m = LoadLibraryA(path);
        if (m) return m;
    }
    return LoadLibraryA(module);
}

static int patch(const char *module)
{
    HMODULE m = load_system(module), ws2 = GetModuleHandleA("ws2_32.dll"), ws1 = GetModuleHandleA("wsock32.dll");
    IMAGE_DOS_HEADER *dos = (void *)m;
    IMAGE_NT_HEADERS *nt;
    IMAGE_IMPORT_DESCRIPTOR *imp;
    void *real[NHOOKS][2];
    int got[NHOOKS] = {0};
    char path[MAX_PATH], missing[160];
    unsigned i;
    int hooked = 0;
    if (!m) { say("%s 를 불러올 수 없음 (오류 %lu) — Windows 기능 'DirectPlay' 가 꺼져 있는지 확인", module, GetLastError()); return 0; }
    for (i = 0; i < NHOOKS; i++) {
        real[i][0] = ws2 ? (void *)GetProcAddress(ws2, HOOKS[i].name) : NULL;
        real[i][1] = ws1 ? (void *)GetProcAddress(ws1, HOOKS[i].name) : NULL;
    }
    nt = (void *)((char *)m + dos->e_lfanew);
    imp = (void *)((char *)m + nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress);
    if ((void *)imp == (void *)m) return 0;
    for (; imp->Name; imp++) {
        void **slot = (void **)((char *)m + imp->FirstThunk);
        for (; *slot; slot++)
            for (i = 0; i < NHOOKS; i++)
                if (*slot == real[i][0] || (real[i][1] && *slot == real[i][1])) {
                    DWORD old;
                    if (VirtualProtect(slot, sizeof *slot, PAGE_READWRITE, &old)) {
                        *slot = HOOKS[i].hook;
                        VirtualProtect(slot, sizeof *slot, old, &old);
                        hooked++;
                        got[i] = 1;
                    }
                    break;
                }
    }
    if (!GetModuleFileNameA(m, path, sizeof path)) lstrcpyA(path, module);
    say("%s: Winsock 함수 %d개 연결 (%s)", module, hooked, path);
    missing[0] = 0;
    for (i = 0; i < NCORE; i++)
        if (!got[i] && lstrlenA(missing) + lstrlenA(HOOKS[i].name) + 3 < (int)sizeof missing) {
            if (missing[0]) lstrcatA(missing, ", ");
            lstrcatA(missing, HOOKS[i].name);
        }
    /* bind·sendto·recvfrom 을 못 잡으면 방장 UDP 등록·방 찾기가 안 된다 — 게임 폴더의 대체 dpwsockx (IPXWrapper 등) 의심 */
    if (hooked && missing[0])
        say("일부만 연결 — 못 잡은 함수: %s (게임 폴더의 dpwsockx.dll 이 Windows 것이 아닐 수 있음)", missing);
    return hooked;
}

/* 준비: 기록·설정을 정하고 dpwsockx 의 Winsock 호출을 받는다. directory = 기록(mmp2p.log)을 둘 폴더 ('\\' 로 끝남). */
int mmp2p_start_with(const char *directory, const char *server, int port, int log)
{
    static LONG once;
    WSADATA wsa;
    if (InterlockedExchange(&once, 1)) return g_inited;
    InitializeCriticalSection(&g_cs);
    InitializeCriticalSection(&g_log_cs);
    InitializeCriticalSection(&g_ctl_cs);
    g_enum_event = CreateEventA(NULL, TRUE, FALSE, NULL);
    lstrcpynA(g_dir, directory ? directory : "", sizeof g_dir);
    if (server && *server) lstrcpynA(g_server, server, sizeof g_server);
    if (port > 0 && port < 65536) g_port = port;
    g_log_on = log;
    WSAStartup(MAKEWORD(2, 2), &wsa);
    say("mmp2p 시작 — 서버 %s:%d", g_server, g_port);
    g_inited = patch("dpwsockx.dll") > 0;
    if (g_inited) {
        hook_wsasendto();
        HANDLE t = CreateThread(NULL, 0, connector_thread, NULL, 0, NULL);
        if (t) CloseHandle(t);
    }
    return g_inited;
}

#ifndef MMP2P_EMBEDDED                           /* 따로 쓰는 DLL (게임 폴더의 mmp2p.dll + mmp2p.ini) */
__declspec(dllexport) int mmp2p_start(void)
{
    char dir[MAX_PATH], ini[MAX_PATH + 16], server[128], *slash;
    GetModuleFileNameA(g_self, dir, sizeof dir);
    slash = strrchr(dir, '\\');
    if (slash) slash[1] = 0; else dir[0] = 0;
    wsprintfA(ini, "%smmp2p.ini", dir);
    GetPrivateProfileStringA("mmp2p", "server", g_server, server, sizeof server, ini);
    return mmp2p_start_with(dir, server, GetPrivateProfileIntA("mmp2p", "port", g_port, ini),
                            GetPrivateProfileIntA("mmp2p", "log", 1, ini));
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = h;
        DisableThreadLibraryCalls(h);
    }
    return TRUE;
}
#endif
