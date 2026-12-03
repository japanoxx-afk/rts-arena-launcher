/* 시험용 '게임': 프록시 TG_Net.dll 의 TGNet_ConnectToServer 를 게임처럼(cdecl 3 인자) 부르고,
 * 원래 DLL 까지 간 주소를 한 줄씩 출력한다.   hostharness.exe <host> <port> [<host> <port> ...] */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

typedef void *(__cdecl *connect_t)(void *, const char *, int);

int main(int argc, char **argv)
{
    HMODULE dll = LoadLibraryA("TG_Net.dll");
    connect_t fn = dll ? (connect_t)GetProcAddress(dll, "TGNet_ConnectToServer") : NULL;
    int i;
    if (!fn) {
        printf("no TGNet_ConnectToServer (%lu)\n", GetLastError());
        return 2;
    }
    for (i = 1; i + 1 < argc; i += 2) {
        const char *got = (const char *)fn(NULL, argv[i], atoi(argv[i + 1]));
        printf("%s\n", got ? got : "(null)");
    }
    return 0;
}
