/* 시험용 '게임': 게임처럼 WSOCK32 를 이름으로 불러오고 창을 띄운 뒤 메시지를 돈다.
 * Winsock 이 실제로 되는지(WSAStartup·socket·htons) 확인해 host.txt 에 적고, 3초 뒤 끝난다. */
#include <windows.h>
#include <winsock.h>
#include <stdio.h>

static LRESULT CALLBACK proc(HWND w, UINT m, WPARAM a, LPARAM b)
{
    if (m == WM_TIMER) { DestroyWindow(w); return 0; }
    if (m == WM_DESTROY) { PostQuitMessage(0); return 0; }
    return DefWindowProcA(w, m, a, b);
}

int WINAPI WinMain(HINSTANCE inst, HINSTANCE prev, LPSTR cmd, int show)
{
    WSADATA data;
    WNDCLASSA wc = {0};
    MSG msg;
    HWND w;
    SOCKET s;
    FILE *f;
    int started = WSAStartup(0x101, &data);
    (void)prev; (void)cmd; (void)show;
    s = socket(AF_INET, SOCK_STREAM, 0);
    f = fopen("host.txt", "w");
    if (f) { fprintf(f, "startup=%d socket=%d htons=%04x\n", started, s != INVALID_SOCKET, htons(0x1234)); fclose(f); }
    if (s != INVALID_SOCKET) closesocket(s);
    Sleep(700);                               /* 창이 뜨기 전에는 엔진을 불러오면 안 된다 */
    wc.lpfnWndProc = proc; wc.hInstance = inst; wc.lpszClassName = "mmyth-loader-test";
    RegisterClassA(&wc);
    w = CreateWindowA(wc.lpszClassName, "test", WS_OVERLAPPEDWINDOW | WS_VISIBLE, 10, 10, 200, 100, NULL, NULL, inst, NULL);
    SetTimer(w, 1, 3000, NULL);
    while (GetMessageA(&msg, NULL, 0, 0) > 0) { TranslateMessage(&msg); DispatchMessageA(&msg); }
    WSACleanup();
    return 0;
}
