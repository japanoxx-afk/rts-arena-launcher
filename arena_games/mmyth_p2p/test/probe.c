/* 시험용: DirectPlay(dplayx·dpwsockx)가 Winsock 을 어떻게 부르는지 기록한다. MMP2P_LOG = 기록 파일. */
#include <winsock2.h>
#include <windows.h>
#include <stdio.h>

static CRITICAL_SECTION cs;
static char g_log[MAX_PATH];

static void logf_(const char *fmt, ...)
{
    va_list ap;
    FILE *f;
    EnterCriticalSection(&cs);
    f = fopen(g_log, "a");
    if (f) {
        fprintf(f, "%6lu t%-5lu ", GetTickCount() % 1000000, GetCurrentThreadId());
        va_start(ap, fmt);
        vfprintf(f, fmt, ap);
        va_end(ap);
        fputc('\n', f);
        fclose(f);
    }
    LeaveCriticalSection(&cs);
}

static const char *sa(const struct sockaddr *a, char *out)
{
    const struct sockaddr_in *in = (const void *)a;
    if (!a) return "-";
    sprintf(out, "%s:%u", inet_ntoa(in->sin_addr), ntohs(in->sin_port));
    return out;
}

static void hex(const char *tag, SOCKET s, const char *b, int n, const char *peer)
{
    char line[400], *p = line;
    int i;
    for (i = 0; i < n && i < 96; i++) p += sprintf(p, "%02x", (unsigned char)b[i]);
    logf_("%s s=%u n=%d %s %s", tag, (unsigned)s, n, peer, line);
}

#define REAL(name) real_##name
static SOCKET (WINAPI *real_socket)(int, int, int);
static int (WINAPI *real_bind)(SOCKET, const struct sockaddr *, int);
static int (WINAPI *real_listen)(SOCKET, int);
static SOCKET (WINAPI *real_accept)(SOCKET, struct sockaddr *, int *);
static int (WINAPI *real_connect)(SOCKET, const struct sockaddr *, int);
static int (WINAPI *real_closesocket)(SOCKET);
static int (WINAPI *real_send)(SOCKET, const char *, int, int);
static int (WINAPI *real_recv)(SOCKET, char *, int, int);
static int (WINAPI *real_sendto)(SOCKET, const char *, int, int, const struct sockaddr *, int);
static int (WINAPI *real_recvfrom)(SOCKET, char *, int, int, struct sockaddr *, int *);
static int (WINAPI *real_getsockname)(SOCKET, struct sockaddr *, int *);
static int (WINAPI *real_getpeername)(SOCKET, struct sockaddr *, int *);
static int (WINAPI *real_select)(int, fd_set *, fd_set *, fd_set *, const struct timeval *);
static int (WINAPI *real_WSAAsyncSelect)(SOCKET, HWND, unsigned, long);
static int (WINAPI *real_WSAEventSelect)(SOCKET, WSAEVENT, long);
static int (WINAPI *real_ioctlsocket)(SOCKET, long, u_long *);
static int (WINAPI *real_setsockopt)(SOCKET, int, int, const char *, int);
static struct hostent *(WINAPI *real_gethostbyname)(const char *);
static int (WINAPI *real_gethostname)(char *, int);

static SOCKET WINAPI h_socket(int af, int type, int proto)
{
    SOCKET s = real_socket(af, type, proto);
    logf_("socket(%d,%s,%d) = %u", af, type == SOCK_STREAM ? "TCP" : type == SOCK_DGRAM ? "UDP" : "?", proto, (unsigned)s);
    return s;
}
static int WINAPI h_bind(SOCKET s, const struct sockaddr *a, int n)
{
    char t[64], u[64];
    struct sockaddr_in got;
    int len = sizeof got, r = real_bind(s, a, n), e = WSAGetLastError();
    memset(&got, 0, sizeof got);
    real_getsockname(s, (void *)&got, &len);
    logf_("bind s=%u %s = %d err=%d bound=%s", (unsigned)s, sa(a, t), r, r ? e : 0, sa((void *)&got, u));
    WSASetLastError(e);
    return r;
}
static int WINAPI h_listen(SOCKET s, int b)
{
    int r = real_listen(s, b);
    logf_("listen s=%u backlog=%d = %d", (unsigned)s, b, r);
    return r;
}
static SOCKET WINAPI h_accept(SOCKET s, struct sockaddr *a, int *n)
{
    char t[64];
    SOCKET r = real_accept(s, a, n);
    int e = WSAGetLastError();
    logf_("accept s=%u = %u from %s", (unsigned)s, (unsigned)r, r != INVALID_SOCKET && a ? sa(a, t) : "-");
    WSASetLastError(e);
    return r;
}
static int WINAPI h_connect(SOCKET s, const struct sockaddr *a, int n)
{
    char t[64];
    int r = real_connect(s, a, n), e = WSAGetLastError();
    logf_("connect s=%u %s = %d err=%d", (unsigned)s, sa(a, t), r, r ? e : 0);
    WSASetLastError(e);
    return r;
}
static int WINAPI h_closesocket(SOCKET s)
{
    logf_("closesocket s=%u", (unsigned)s);
    return real_closesocket(s);
}
static int WINAPI h_send(SOCKET s, const char *b, int n, int f)
{
    int r = real_send(s, b, n, f), e = WSAGetLastError();
    hex("send", s, b, n, "");
    WSASetLastError(e);
    return r;
}
static int WINAPI h_recv(SOCKET s, char *b, int n, int f)
{
    int r = real_recv(s, b, n, f), e = WSAGetLastError();
    if (r > 0) hex("recv", s, b, r, "");
    else logf_("recv s=%u = %d err=%d", (unsigned)s, r, r < 0 ? e : 0);
    WSASetLastError(e);
    return r;
}
static int WINAPI h_sendto(SOCKET s, const char *b, int n, int f, const struct sockaddr *to, int tl)
{
    char t[64];
    int r = real_sendto(s, b, n, f, to, tl), e = WSAGetLastError();
    hex("sendto", s, b, n, sa(to, t));
    if (r < 0) logf_("sendto failed err=%d", e);
    WSASetLastError(e);
    return r;
}
static int WINAPI h_recvfrom(SOCKET s, char *b, int n, int f, struct sockaddr *from, int *fl)
{
    char t[64];
    int r = real_recvfrom(s, b, n, f, from, fl), e = WSAGetLastError();
    if (r > 0) hex("recvfrom", s, b, r, from ? sa(from, t) : "-");
    else if (e != WSAEWOULDBLOCK) logf_("recvfrom s=%u = %d err=%d", (unsigned)s, r, e);
    WSASetLastError(e);
    return r;
}
static int WINAPI h_getsockname(SOCKET s, struct sockaddr *a, int *n)
{
    char t[64];
    int r = real_getsockname(s, a, n);
    logf_("getsockname s=%u = %s", (unsigned)s, r ? "error" : sa(a, t));
    return r;
}
static int WINAPI h_getpeername(SOCKET s, struct sockaddr *a, int *n)
{
    char t[64];
    int r = real_getpeername(s, a, n);
    logf_("getpeername s=%u = %s", (unsigned)s, r ? "error" : sa(a, t));
    return r;
}
static int WINAPI h_select(int nfds, fd_set *r, fd_set *w, fd_set *x, const struct timeval *tv)
{
    static LONG count;
    int rc = real_select(nfds, r, w, x, tv);
    if (InterlockedIncrement(&count) <= 40 || rc > 0)
        logf_("select r=%u w=%u x=%u tv=%ld.%06ld = %d", r ? r->fd_count : 0, w ? w->fd_count : 0, x ? x->fd_count : 0,
              tv ? tv->tv_sec : -1, tv ? tv->tv_usec : 0, rc);
    return rc;
}
static int WINAPI h_WSAAsyncSelect(SOCKET s, HWND w, unsigned m, long ev)
{
    logf_("WSAAsyncSelect s=%u hwnd=%p msg=%u events=%lx", (unsigned)s, w, m, ev);
    return real_WSAAsyncSelect(s, w, m, ev);
}
static int WINAPI h_WSAEventSelect(SOCKET s, WSAEVENT ev, long mask)
{
    logf_("WSAEventSelect s=%u events=%lx", (unsigned)s, mask);
    return real_WSAEventSelect(s, ev, mask);
}
static int WINAPI h_ioctlsocket(SOCKET s, long cmd, u_long *arg)
{
    int r = real_ioctlsocket(s, cmd, arg);
    logf_("ioctlsocket s=%u cmd=%lx arg=%lu = %d", (unsigned)s, cmd, arg ? *arg : 0, r);
    return r;
}
static int WINAPI h_setsockopt(SOCKET s, int level, int name, const char *v, int n)
{
    int r = real_setsockopt(s, level, name, v, n);
    logf_("setsockopt s=%u level=%x name=%x value=%d = %d", (unsigned)s, level, name, v && n >= 4 ? *(int *)v : 0, r);
    return r;
}
static struct hostent *WINAPI h_gethostbyname(const char *name)
{
    struct hostent *h = real_gethostbyname(name);
    logf_("gethostbyname(%s) = %s", name ? name : "(null)",
          h && h->h_addr_list[0] ? inet_ntoa(*(struct in_addr *)h->h_addr_list[0]) : "-");
    return h;
}
static int WINAPI h_gethostname(char *name, int n)
{
    int r = real_gethostname(name, n);
    logf_("gethostname = %s", r ? "error" : name);
    return r;
}

static struct { const char *name; void *hook; void **real; } HOOKS[] = {
#define H(n) { #n, h_##n, (void **)&real_##n }
    H(socket), H(bind), H(listen), H(accept), H(connect), H(closesocket), H(send), H(recv), H(sendto), H(recvfrom),
    H(getsockname), H(getpeername), H(select), H(WSAAsyncSelect), H(WSAEventSelect), H(ioctlsocket), H(setsockopt),
    H(gethostbyname), H(gethostname),
};
#define NHOOKS (sizeof HOOKS / sizeof HOOKS[0])

static void patch(const char *module)
{
    HMODULE m = LoadLibraryA(module), ws2 = GetModuleHandleA("ws2_32.dll"), ws1 = LoadLibraryA("wsock32.dll");
    IMAGE_DOS_HEADER *dos = (void *)m;
    IMAGE_NT_HEADERS *nt;
    IMAGE_IMPORT_DESCRIPTOR *imp;
    char path[MAX_PATH] = "";
    unsigned i;
    if (!m) { logf_("%s: not loaded (err %lu)", module, GetLastError()); return; }
    GetModuleFileNameA(m, path, sizeof path);
    logf_("%s = %s", module, path);
    nt = (void *)((char *)m + dos->e_lfanew);
    imp = (void *)((char *)m + nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress);
    for (; imp->Name; imp++) {
        void **slot = (void **)((char *)m + imp->FirstThunk);
        int count = 0, hooked = 0;
        for (; *slot; slot++, count++) {
            for (i = 0; i < NHOOKS; i++) {
                void *a = ws2 ? (void *)GetProcAddress(ws2, HOOKS[i].name) : NULL;
                void *b = ws1 ? (void *)GetProcAddress(ws1, HOOKS[i].name) : NULL;
                if (*slot && (*slot == a || *slot == b)) {
                    DWORD old;
                    if (!*HOOKS[i].real) *HOOKS[i].real = a ? a : b;
                    VirtualProtect(slot, sizeof *slot, PAGE_READWRITE, &old);
                    *slot = HOOKS[i].hook;
                    VirtualProtect(slot, sizeof *slot, old, &old);
                    hooked++;
                    break;
                }
            }
        }
        logf_("  imports %s: %d functions, %d hooked", (char *)m + imp->Name, count, hooked);
    }
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r)
{
    (void)h; (void)r;
    if (reason == DLL_PROCESS_ATTACH) {
        unsigned i;
        HMODULE ws2 = LoadLibraryA("ws2_32.dll");
        InitializeCriticalSection(&cs);
        GetEnvironmentVariableA("MMP2P_LOG", g_log, sizeof g_log);
        if (!g_log[0]) lstrcpyA(g_log, "mmp2p-probe.log");
        for (i = 0; i < NHOOKS; i++) *HOOKS[i].real = (void *)GetProcAddress(ws2, HOOKS[i].name);
        patch("dplayx.dll");
        patch("dpwsockx.dll");
    }
    return TRUE;
}
