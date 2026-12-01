/* Test "game" for iopp2p: uses WSOCK32 the way iop.exe does (room TCP 4801, game UDP 4802).
 *   harness host <my ip> <ms>            listen, accept one joiner, then exchange UDP with it
 *   harness join <my ip> <host ip> <ms>  connect to the host, then exchange UDP with it
 */
#include <winsock.h>
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static SOCKET udp_open(const char *ip)
{
    SOCKET u = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in me;
    u_long nb = 1;
    memset(&me, 0, sizeof me);
    me.sin_family = AF_INET;
    me.sin_addr.s_addr = inet_addr(ip);
    me.sin_port = htons(4802);
    if (bind(u, (struct sockaddr *)&me, sizeof me) != 0)
        printf("udp bind failed %d\n", WSAGetLastError());
    ioctlsocket(u, FIONBIO, &nb);
    return u;
}

static void show(const char *what, SOCKET s, int peer)
{
    struct sockaddr_in a;
    int n = sizeof a;
    memset(&a, 0, sizeof a);
    if ((peer ? getpeername(s, (struct sockaddr *)&a, &n) : getsockname(s, (struct sockaddr *)&a, &n)) == 0)
        printf("%s %s:%d\n", what, inet_ntoa(a.sin_addr), ntohs(a.sin_port));
    else
        printf("%s error %d\n", what, WSAGetLastError());
}

static void udp_game(SOCKET u, u_long peer, int ms)
{
    DWORD end = GetTickCount() + ms, next = 0;
    int i = 0;
    while ((int)(end - GetTickCount()) > 0) {
        char buf[256];
        struct sockaddr_in from, to;
        int fl = sizeof from, n;
        if (GetTickCount() >= next && i < 6) {
            memset(&to, 0, sizeof to);
            to.sin_family = AF_INET;
            to.sin_addr.s_addr = peer;
            to.sin_port = htons(4802);
            n = sprintf(buf, "msg %d", i++);
            sendto(u, buf, n, 0, (struct sockaddr *)&to, sizeof to);
            next = GetTickCount() + 300;
        }
        n = recvfrom(u, buf, sizeof buf - 1, 0, (struct sockaddr *)&from, &fl);
        if (n > 0) {
            buf[n] = 0;
            printf("recv %s:%d %s\n", inet_ntoa(from.sin_addr), ntohs(from.sin_port), buf);
        } else {
            Sleep(20);
        }
    }
}

int main(int argc, char **argv)
{
    WSADATA w;
    SOCKET u, t, c;
    struct sockaddr_in a;
    char buf[64];
    int n, ms;
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc < 4)
        return 2;
    WSAStartup(0x0101, &w);
    u = udp_open(argv[2]);
    t = socket(AF_INET, SOCK_STREAM, 0);
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons(4801);
    if (!strcmp(argv[1], "host")) {
        fd_set r;
        struct timeval tv = { 20, 0 };
        int al = sizeof a;
        ms = atoi(argv[3]);
        if (bind(t, (struct sockaddr *)&a, sizeof a) != 0 || listen(t, 5) != 0) {
            printf("listen failed %d\n", WSAGetLastError());
            return 1;
        }
        printf("listening\n");
        FD_ZERO(&r);
        FD_SET(t, &r);
        if (select(0, &r, NULL, NULL, &tv) <= 0) {
            printf("nobody joined\n");
            return 1;
        }
        c = accept(t, (struct sockaddr *)&a, &al);
        printf("accept %s\n", inet_ntoa(a.sin_addr));
        show("peer", c, 1);
        show("self", c, 0);
        n = recv(c, buf, sizeof buf - 1, 0);
        buf[n > 0 ? n : 0] = 0;
        printf("tcp %s\n", buf);
        send(c, "welcome", 7, 0);
        memset(&a, 0, sizeof a);
        al = sizeof a;
        getpeername(c, (struct sockaddr *)&a, &al);
        udp_game(u, a.sin_addr.s_addr, ms);
        closesocket(c);
    } else {
        if (argc < 5)
            return 2;
        ms = atoi(argv[4]);
        a.sin_addr.s_addr = inet_addr(argv[3]);
        n = connect(t, (struct sockaddr *)&a, sizeof a);
        printf("connect %d\n", n);
        if (n != 0)
            return 1;
        show("peer", t, 1);
        show("self", t, 0);
        send(t, "hello", 5, 0);
        n = recv(t, buf, sizeof buf - 1, 0);
        buf[n > 0 ? n : 0] = 0;
        printf("tcp %s\n", buf);
        udp_game(u, inet_addr(argv[3]), ms);
    }
    closesocket(t);
    closesocket(u);
    WSACleanup();
    return 0;
}
