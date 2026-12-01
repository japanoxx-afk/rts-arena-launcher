
/* =====================================================================================
 * IOP glue (hand written; tools/make_iopp2p.py appends it to the rkp2p engine above).
 *
 * Impact of Power talks to WSOCK32.dll straight from iop.exe, so the proxy IS wsock32.dll in
 * the game folder: every export is a small jump into the next wsock32 (an older proxy kept
 * as wsock32_ipx.dll, e.g. IPXWrapper, or the system DLL). Only the room sockets are touched:
 *
 *   UDP 4802 (game data, every player <-> every player): the rkp2p engine above —
 *            hole punched through the lobby server's "RKP2" rendezvous, relayed if that fails.
 *   TCP 4801 (room: joiner -> host): the host's listen() keeps a control connection to the
 *            server's room relay; a joiner whose host is registered there connects through
 *            the relay instead. The game keeps seeing the addresses the lobby gave it:
 *            connect/getpeername/accept/getsockname report the peers' PUBLIC addresses, which
 *            are exactly the addresses the UDP engine needs.
 * ===================================================================================== */
#define ROOM_PORT 4801
#define RELAY_TAG "IOPR1"

typedef SOCKET (WINAPI *accept_t)(SOCKET, struct sockaddr *, int *);
typedef int (WINAPI *connect_t)(SOCKET, const struct sockaddr *, int);
typedef int (WINAPI *listen_t)(SOCKET, int);
typedef int (WINAPI *name_t)(SOCKET, struct sockaddr *, int *);
typedef int (WINAPI *close_t)(SOCKET);

static accept_t real_accept;
static connect_t real_connect;
static listen_t real_listen;
static name_t real_getpeername, real_getsockname;
static close_t real_closesocket;

static HMODULE g_self;
static CRITICAL_SECTION g_tcs, g_init_cs;
static volatile LONG g_ready;
static struct sockaddr_in g_relay;          /* room relay (TCP) on the lobby server */
static u_long g_relay_pub;                  /* our address as the relay sees it (network order) */
static volatile SOCKET g_listen = INVALID_SOCKET, g_ctl = INVALID_SOCKET;
static volatile LONG g_host_gen;

typedef struct { SOCKET s; u_long ip; u_short port; } jmap_t;       /* joiner: socket -> host the game asked for */
typedef struct { u_short lport; u_long ip; } hmap_t;                /* host: loopback source port -> joiner address */
static jmap_t g_j[8];
static hmap_t g_h[64];
static int g_hn;
static u_long g_test_bind;                  /* test only: source address of our TCP connections (iopp2p.ini test_bind) */

void *g_real[NEXPORT];                      /* next wsock32, same order as EXPORT_NAMES (generated) */

static int is_stream(SOCKET s)
{
    int type = 0, tl = sizeof type;
    return getsockopt(s, SOL_SOCKET, SO_TYPE, (char *)&type, &tl) == 0 && type == SOCK_STREAM;
}

/* loopback, private LAN, Radmin 26.x / Hamachi 25.x */
static int is_private(u_long nip)
{
    u_long ip = ntohl(nip);
    unsigned a = ip >> 24, b = (ip >> 16) & 255;
    return a == 127 || a == 10 || a == 26 || a == 25 || a == 0 || (a == 172 && b >= 16 && b < 32)
        || (a == 192 && b == 168) || (a == 169 && b == 254);
}

/* hosts on such addresses are joined exactly as before (allow_loopback: tests on 127.x) */
static int is_local(u_long nip)
{
    if (g_allow_loopback && (ntohl(nip) >> 24) == 127)
        return 0;
    return is_private(nip);
}

static void test_bind(SOCKET s)
{
    struct sockaddr_in me;
    if (!g_test_bind)
        return;
    memset(&me, 0, sizeof me);
    me.sin_family = AF_INET;
    me.sin_addr.s_addr = g_test_bind;
    bind(s, (struct sockaddr *)&me, sizeof me);
}

void iop_ensure(void)
{
    char path[MAX_PATH + 32];
    HMODULE next = NULL;
    int i, missing = 0;
    if (g_ready)
        return;
    EnterCriticalSection(&g_init_cs);
    if (!g_ready) {
        InitializeCriticalSection(&g_cs);
        InitializeCriticalSection(&g_tcs);
        load_config(g_self);
        g_token = GetTickCount() ^ GetCurrentProcessId();
        _snprintf(path, sizeof path, "%swsock32_ipx.dll", g_dir);
        if (GetFileAttributesA(path) != INVALID_FILE_ATTRIBUTES)
            next = LoadLibraryA(path);
        if (!next) {
            UINT n = GetSystemDirectoryA(path, MAX_PATH);
            lstrcpyA(path + n, "\\wsock32.dll");
            next = LoadLibraryA(path);
        }
        for (i = 0; i < NEXPORT; i++) {
            g_real[i] = next ? (void *)GetProcAddress(next, EXPORT_NAMES[i]) : NULL;
            if (!g_real[i])
                missing++;
        }
        real_sendto = (sendto_t)g_real[X_sendto];
        real_recvfrom = (recvfrom_t)g_real[X_recvfrom];
        real_bind = (bind_t)g_real[X_bind];
        real_accept = (accept_t)g_real[X_accept];
        real_connect = (connect_t)g_real[X_connect];
        real_listen = (listen_t)g_real[X_listen];
        real_getpeername = (name_t)g_real[X_getpeername];
        real_getsockname = (name_t)g_real[X_getsockname];
        real_closesocket = (close_t)g_real[X_closesocket];
        {
            char ini[MAX_PATH + 16];
            int port;
            _snprintf(ini, sizeof ini, "%siopp2p.ini", g_dir);
            char tb[32];
            port = GetPrivateProfileIntA("iopp2p", "relay_port", 0, ini);
            GetPrivateProfileStringA("iopp2p", "test_bind", "", tb, sizeof tb, ini);
            g_test_bind = tb[0] ? inet_addr(tb) : 0;
            if (g_test_bind == INADDR_NONE)
                g_test_bind = 0;
            g_relay = g_srv;
            g_relay.sin_port = htons((u_short)port);
            if (!port)
                g_relay.sin_family = 0;
        }
        if (!real_sendto || !real_recvfrom || !real_bind || !real_connect || !real_listen || !real_accept
            || !real_getpeername || !real_getsockname || !real_closesocket) {
            g_enabled = 0;
            logf_("next wsock32 not usable (%s); hole punching off", path);
        } else if (g_enabled) {
            char a[20];
            logf_("iopp2p on: next=%s (%d exports absent), server %s udp %u, room relay tcp %u", path, missing,
                  ipstr(g_srv.sin_addr.s_addr, a), ntohs(g_srv.sin_port), ntohs(g_relay.sin_port));
        } else {
            logf_("hole punching off (iopp2p.ini)");
        }
        InterlockedExchange(&g_ready, 1);
    }
    LeaveCriticalSection(&g_init_cs);
}

/* ---------- small TCP helpers for our own sockets (ws2_32 directly) ---------- */
static SOCKET tcp_open(const struct sockaddr_in *to, int timeout_ms)
{
    SOCKET s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    u_long nb = 1;
    fd_set w, e;
    struct timeval tv;
    int one = 1;
    if (s == INVALID_SOCKET)
        return s;
    test_bind(s);
    ioctlsocket(s, FIONBIO, &nb);
    if (connect(s, (const struct sockaddr *)to, sizeof *to) != 0) {
        if (WSAGetLastError() != WSAEWOULDBLOCK)
            goto fail;
        FD_ZERO(&w);
        FD_ZERO(&e);
        FD_SET(s, &w);
        FD_SET(s, &e);
        tv.tv_sec = timeout_ms / 1000;
        tv.tv_usec = (timeout_ms % 1000) * 1000;
        if (select(0, NULL, &w, &e, &tv) <= 0 || !FD_ISSET(s, &w))
            goto fail;
    }
    nb = 0;
    ioctlsocket(s, FIONBIO, &nb);
    setsockopt(s, IPPROTO_TCP, TCP_NODELAY, (const char *)&one, sizeof one);
    return s;
fail:
    closesocket(s);
    return INVALID_SOCKET;
}

static int send_all(SOCKET s, const char *b, int n)
{
    while (n > 0) {
        int r = send(s, b, n, 0);
        if (r <= 0)
            return 0;
        b += r;
        n -= r;
    }
    return 1;
}

/* one text line, byte by byte so nothing of the game stream is swallowed. 1 = line, 0 = timeout, -1 = closed.
 * *have keeps a partly received line across timeouts (start with 0). */
static int read_line(SOCKET s, char *out, int cap, int timeout_ms, int *have)
{
    int n = *have;
    DWORD end = GetTickCount() + (DWORD)timeout_ms;
    for (;;) {
        fd_set r;
        struct timeval tv;
        int left = (int)(end - GetTickCount());
        char c;
        if (left < 0)
            left = 0;
        FD_ZERO(&r);
        FD_SET(s, &r);
        tv.tv_sec = left / 1000;
        tv.tv_usec = (left % 1000) * 1000;
        if (select(0, &r, NULL, NULL, &tv) <= 0) {
            *have = n;
            return 0;
        }
        if (recv(s, &c, 1, 0) != 1)
            return -1;
        if (c == '\n') {
            out[n] = 0;
            *have = 0;
            return 1;
        }
        if (c != '\r' && n < cap - 1)
            out[n++] = c;
    }
}

/* ---------- host side ---------- */
typedef struct { unsigned id; u_long ip; } open_t;

static void hmap_add(u_short lport, u_long ip)
{
    EnterCriticalSection(&g_tcs);
    g_h[g_hn].lport = lport;
    g_h[g_hn].ip = ip;
    g_hn = (g_hn + 1) % 64;
    LeaveCriticalSection(&g_tcs);
}

static int hmap_find(u_short lport, u_long *ip)
{
    int i, found = 0;
    EnterCriticalSection(&g_tcs);
    for (i = 0; i < 64; i++)
        if (g_h[i].lport == lport && g_h[i].ip) {
            *ip = g_h[i].ip;
            found = 1;        /* keep going: the newest entry for a reused port wins */
            if (i == (g_hn + 63) % 64)
                break;
        }
    LeaveCriticalSection(&g_tcs);
    return found;
}

static DWORD WINAPI bridge_thread(LPVOID arg)
{
    open_t o = *(open_t *)arg;
    struct sockaddr_in lo, me;
    SOCKET r = INVALID_SOCKET, l;
    char buf[16384], line[64], a[20];
    int ml = sizeof me;
    HeapFree(GetProcessHeap(), 0, arg);
    l = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    memset(&lo, 0, sizeof lo);
    lo.sin_family = AF_INET;
    lo.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (l == INVALID_SOCKET || bind(l, (struct sockaddr *)&lo, sizeof lo) != 0
        || getsockname(l, (struct sockaddr *)&me, &ml) != 0) {
        logf_("room relay: local socket failed (%d)", WSAGetLastError());
        goto done;
    }
    hmap_add(ntohs(me.sin_port), o.ip);                  /* before the game can accept() it */
    lo.sin_port = htons(ROOM_PORT);
    if (connect(l, (struct sockaddr *)&lo, sizeof lo) != 0) {
        logf_("room relay: local game port %d refused (%d)", ROOM_PORT, WSAGetLastError());
        goto done;
    }
    r = tcp_open(&g_relay, 4000);
    _snprintf(line, sizeof line, RELAY_TAG " DATA %u\n", o.id);
    if (r == INVALID_SOCKET || !send_all(r, line, (int)strlen(line))) {
        logf_("room relay: server data connection failed (%d)", WSAGetLastError());
        goto done;
    }
    {
        int one = 1;
        setsockopt(l, IPPROTO_TCP, TCP_NODELAY, (const char *)&one, sizeof one);
    }
    logf_("room relay: joiner %s connected through the server", ipstr(o.ip, a));
    for (;;) {
        fd_set f;
        int n;
        FD_ZERO(&f);
        FD_SET(r, &f);
        FD_SET(l, &f);
        if (select(0, &f, NULL, NULL, NULL) <= 0)
            break;
        if (FD_ISSET(r, &f)) {
            n = recv(r, buf, sizeof buf, 0);
            if (n <= 0 || !send_all(l, buf, n))
                break;
        }
        if (FD_ISSET(l, &f)) {
            n = recv(l, buf, sizeof buf, 0);
            if (n <= 0 || !send_all(r, buf, n))
                break;
        }
    }
    logf_("room relay: joiner %s left", ipstr(o.ip, a));
done:
    if (r != INVALID_SOCKET)
        closesocket(r);
    if (l != INVALID_SOCKET)
        closesocket(l);
    return 0;
}

static DWORD WINAPI host_thread(LPVOID arg)
{
    LONG gen = (LONG)(LONG_PTR)arg;
    char line[128], a[20];
    while (gen == g_host_gen && g_listen != INVALID_SOCKET) {
        SOCKET c = tcp_open(&g_relay, 4000);
        DWORD quiet = GetTickCount();
        int have = 0;
        if (c != INVALID_SOCKET && send_all(c, RELAY_TAG " HOST\n", (int)strlen(RELAY_TAG " HOST\n"))
            && read_line(c, line, sizeof line, 5000, &have) == 1 && !strncmp(line, "OK ", 3)) {
            g_relay_pub = inet_addr(line + 3);
            if (g_relay_pub == INADDR_NONE)
                g_relay_pub = 0;
            g_ctl = c;
            logf_("room relay: hosting as %s", ipstr(g_relay_pub, a));
            while (gen == g_host_gen && g_listen != INVALID_SOCKET) {
                int r = read_line(c, line, sizeof line, 1000, &have);
                if (r < 0) {
                    logf_("room relay: control connection lost (%d)", WSAGetLastError());
                    break;
                }
                if (r == 0) {
                    if (GetTickCount() - quiet > 60000) {    /* the server pings every 20 s */
                        logf_("room relay: server silent, reconnecting");
                        break;
                    }
                    continue;
                }
                quiet = GetTickCount();
                if (!strncmp(line, "OPEN ", 5)) {
                    open_t *o = (open_t *)HeapAlloc(GetProcessHeap(), 0, sizeof *o);
                    char ip[32];
                    if (o && sscanf(line + 5, "%u %31s", &o->id, ip) == 2 && (o->ip = inet_addr(ip)) != INADDR_NONE) {
                        HANDLE h = CreateThread(NULL, 0, bridge_thread, o, 0, NULL);
                        if (h)
                            CloseHandle(h);
                        else
                            HeapFree(GetProcessHeap(), 0, o);
                    } else {
                        logf_("room relay: bad request '%s'", line);
                        if (o)
                            HeapFree(GetProcessHeap(), 0, o);
                    }
                }
            }
            g_ctl = INVALID_SOCKET;
        }
        if (c != INVALID_SOCKET)
            closesocket(c);
        if (gen == g_host_gen && g_listen != INVALID_SOCKET)
            Sleep(2000);
    }
    return 0;
}

/* ---------- hooked exports ---------- */
/* The engine learns that the server is there (HELLO_ACK) only when the game reads its socket. A
 * game that sends before its first read would be told "no hole punching server" and keep sending
 * plainly. So, for the first seconds after the socket is bound, give the answer a moment to arrive
 * and take it — only control packets at the head of the queue; a game packet is never touched. */
static DWORD g_t_bind;

static void await_hello(SOCKET s)
{
    DWORD end = GetTickCount() + 400;
    char tmp[HDR + 4 + MAXPKT + 64];
    while (!g_hello_ok) {
        struct sockaddr_in src;
        fd_set r;
        struct timeval tv;
        int sl = sizeof src, n, left = (int)(end - GetTickCount());
        if (left <= 0)
            break;
        FD_ZERO(&r);
        FD_SET(s, &r);
        tv.tv_sec = 0;
        tv.tv_usec = left * 1000;
        if (select(0, &r, NULL, NULL, &tv) <= 0)
            break;
        n = real_recvfrom(s, tmp, sizeof tmp, MSG_PEEK, (struct sockaddr *)&src, &sl);
        if (n < HDR || memcmp(tmp, "RKP2", 4) != 0 || (unsigned char)tmp[4] != T_HELLO_ACK)
            break;
        sl = sizeof src;
        n = real_recvfrom(s, tmp, sizeof tmp, 0, (struct sockaddr *)&src, &sl);
        if (n >= HDR) {
            EnterCriticalSection(&g_cs);
            handle_ctl(tmp, n, &src, tmp, sizeof tmp);
            LeaveCriticalSection(&g_cs);
        }
    }
}

int WINAPI p_sendto(SOCKET s, const char *buf, int len, int flags, const struct sockaddr *to, int tolen)
{
    iop_ensure();
    if (g_enabled && s == g_sock && !g_hello_ok && GetTickCount() - g_t_bind < 4000)
        await_hello(s);
    return h_sendto(s, buf, len, flags, to, tolen);
}

/* iop.exe calls recvfrom with an UNINITIALISED *fromlen (0x493110: "push ecx" only reserves the
 * slot). The engine copies min(*fromlen, 16) bytes, so a negative leftover value would copy a
 * huge block over the game's memory. Give the engine a proper length and copy the address
 * ourselves; the game's buffer is a sockaddr_in. */
int WINAPI p_recvfrom(SOCKET s, char *buf, int len, int flags, struct sockaddr *from, int *fromlen)
{
    struct sockaddr_in a;
    int al = sizeof a, r;
    iop_ensure();
    if (!g_enabled || s != g_sock)
        return real_recvfrom(s, buf, len, flags, from, fromlen);
    memset(&a, 0, sizeof a);
    r = h_recvfrom(s, buf, len, flags, (struct sockaddr *)&a, &al);
    if (r >= 0 && from) {
        memcpy(from, &a, sizeof a);
        if (fromlen)
            *fromlen = sizeof a;
    }
    return r;
}

int WINAPI p_bind(SOCKET s, const struct sockaddr *addr, int len)
{
    int r;
    iop_ensure();
    r = h_bind(s, addr, len);
    if (r == 0 && s == g_sock)
        g_t_bind = GetTickCount();
    return r;
}

int WINAPI p_listen(SOCKET s, int backlog)
{
    struct sockaddr_in me;
    int ml = sizeof me, r;
    iop_ensure();
    r = real_listen(s, backlog);
    if (r == 0 && g_enabled && g_relay.sin_family == AF_INET && is_stream(s)
        && real_getsockname(s, (struct sockaddr *)&me, &ml) == 0 && me.sin_family == AF_INET
        && ntohs(me.sin_port) == ROOM_PORT && g_listen != s) {
        HANDLE h;
        g_listen = s;
        h = CreateThread(NULL, 0, host_thread, (LPVOID)(LONG_PTR)InterlockedIncrement(&g_host_gen), 0, NULL);
        if (h)
            CloseHandle(h);
    }
    return r;
}

SOCKET WINAPI p_accept(SOCKET s, struct sockaddr *addr, int *len)
{
    SOCKET r;
    iop_ensure();
    r = real_accept(s, addr, len);
    if (r != INVALID_SOCKET && addr && len && *len >= (int)sizeof(struct sockaddr_in)) {
        struct sockaddr_in *a = (struct sockaddr_in *)addr;
        u_long ip;
        if (a->sin_family == AF_INET && (ntohl(a->sin_addr.s_addr) >> 24) == 127 && hmap_find(ntohs(a->sin_port), &ip))
            a->sin_addr.s_addr = ip;
    }
    return r;
}

int WINAPI p_connect(SOCKET s, const struct sockaddr *name, int len)
{
    const struct sockaddr_in *a = (const struct sockaddr_in *)name;
    char line[96], ip[20];
    SOCKET q;
    int i, yes = 0, have = 0;
    iop_ensure();
    if (!g_enabled || g_relay.sin_family != AF_INET || !name || len < (int)sizeof *a || a->sin_family != AF_INET
        || ntohs(a->sin_port) != ROOM_PORT || is_local(a->sin_addr.s_addr) || !is_stream(s))
        return real_connect(s, name, len);
    ipstr(a->sin_addr.s_addr, ip);
    q = tcp_open(&g_relay, 2500);
    if (q != INVALID_SOCKET) {
        _snprintf(line, sizeof line, RELAY_TAG " ASK %s\n", ip);
        yes = send_all(q, line, (int)strlen(line)) && read_line(q, line, sizeof line, 3000, &have) == 1
            && !strcmp(line, "YES");
        closesocket(q);
    }
    if (!yes) {
        logf_("room: host %s is not on the relay -> direct", ip);
        return real_connect(s, name, len);
    }
    test_bind(s);
    if (real_connect(s, (const struct sockaddr *)&g_relay, sizeof g_relay) != 0)
        return SOCKET_ERROR;
    _snprintf(line, sizeof line, RELAY_TAG " JOIN %s\n", ip);
    have = 0;
    if (!send_all(s, line, (int)strlen(line)) || read_line(s, line, sizeof line, 12000, &have) != 1
        || strncmp(line, "OK ", 3)) {
        logf_("room: relay to host %s failed", ip);
        WSASetLastError(WSAECONNREFUSED);
        return SOCKET_ERROR;
    }
    EnterCriticalSection(&g_tcs);
    g_relay_pub = inet_addr(line + 3);
    if (g_relay_pub == INADDR_NONE)
        g_relay_pub = 0;
    for (i = 0; i < 8 && g_j[i].s && g_j[i].s != s; i++)
        ;
    if (i == 8)
        i = 0;
    g_j[i].s = s;
    g_j[i].ip = a->sin_addr.s_addr;
    g_j[i].port = a->sin_port;
    LeaveCriticalSection(&g_tcs);
    logf_("room: joined host %s through the server", ip);
    return 0;
}

static int jmap_find(SOCKET s, struct sockaddr_in *out)
{
    int i, found = 0;
    EnterCriticalSection(&g_tcs);
    for (i = 0; i < 8; i++)
        if (g_j[i].s == s && g_j[i].ip) {
            if (out) {
                memset(out, 0, sizeof *out);
                out->sin_family = AF_INET;
                out->sin_addr.s_addr = g_j[i].ip;
                out->sin_port = g_j[i].port;
            }
            found = 1;
            break;
        }
    LeaveCriticalSection(&g_tcs);
    return found;
}

int WINAPI p_getpeername(SOCKET s, struct sockaddr *name, int *len)
{
    struct sockaddr_in j;
    int r;
    iop_ensure();
    if (name && len && *len >= (int)sizeof j && jmap_find(s, &j)) {
        memcpy(name, &j, sizeof j);
        *len = sizeof j;
        return 0;
    }
    r = real_getpeername(s, name, len);
    if (r == 0 && name && len && *len >= (int)sizeof j) {
        struct sockaddr_in *a = (struct sockaddr_in *)name;
        u_long ip;
        if (a->sin_family == AF_INET && (ntohl(a->sin_addr.s_addr) >> 24) == 127 && hmap_find(ntohs(a->sin_port), &ip))
            a->sin_addr.s_addr = ip;
    }
    return r;
}

/* The host copies its own address from getsockname() of a room connection into the player
 * table every joiner receives; behind a router that is a LAN (or, through the relay, loopback)
 * address nobody else can use. Report the address the server sees instead. */
int WINAPI p_getsockname(SOCKET s, struct sockaddr *name, int *len)
{
    int r;
    iop_ensure();
    r = real_getsockname(s, name, len);
    if (r == 0 && g_enabled && name && len && *len >= (int)sizeof(struct sockaddr_in)) {
        struct sockaddr_in *a = (struct sockaddr_in *)name;
        u_long pub = g_relay_pub ? g_relay_pub : g_pub_ip;
        if (a->sin_family == AF_INET && pub && a->sin_addr.s_addr && is_private(a->sin_addr.s_addr)
            && (ntohs(a->sin_port) == ROOM_PORT || jmap_find(s, NULL)) && is_stream(s))
            a->sin_addr.s_addr = pub;
    }
    return r;
}

int WINAPI p_closesocket(SOCKET s)
{
    int i;
    iop_ensure();
    EnterCriticalSection(&g_tcs);
    for (i = 0; i < 8; i++)
        if (g_j[i].s == s)
            memset(&g_j[i], 0, sizeof g_j[i]);
    LeaveCriticalSection(&g_tcs);
    if (s == g_listen) {
        SOCKET c = g_ctl;
        g_listen = INVALID_SOCKET;
        InterlockedIncrement(&g_host_gen);
        if (c != INVALID_SOCKET)
            shutdown(c, SD_BOTH);                 /* wakes the host thread; it closes the socket itself */
    }
    EnterCriticalSection(&g_cs);
    if (s == g_sock)
        g_sock = INVALID_SOCKET;
    LeaveCriticalSection(&g_cs);
    return real_closesocket(s);
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r)
{
    (void)r;
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = h;
        InitializeCriticalSection(&g_init_cs);
        DisableThreadLibraryCalls(h);
    }
    return TRUE;
}
