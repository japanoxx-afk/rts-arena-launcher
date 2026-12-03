/* 시험용 가짜 TGNetOrg.dll — TGNet_ConnectToServer 가 받은 주소·포트를 "host:port" 글자로 돌려준다.
 * (진짜 DLL 은 소켓 객체를 돌려준다. 시험 프로그램 hostharness.c 가 이 글자를 출력한다.) */
#include <windows.h>
#include <stdio.h>

__declspec(dllexport) void *__cdecl TGNet_ConnectToServer(void *hwnd, const char *host, int port)
{
    static char seen[256];
    (void)hwnd;
    _snprintf(seen, sizeof seen, "%s:%d", host ? host : "(null)", port);
    seen[sizeof seen - 1] = 0;
    return seen;
}
