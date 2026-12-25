/* 시험용 '게임': 옆의 wsock32.dll (불러오기)을 순서 번호로 써 본다 — SamKook.exe 가 가져오는 방식.
 * 종료 코드 0 = 14개 번호가 모두 있고 htons·inet_addr 가 Windows 것처럼 답함. 중계 시작 결과는 relay.txt 로 본다 (시험이 읽음). */
#include <windows.h>

static const WORD ORDINALS[] = {3, 4, 9, 10, 11, 16, 19, 22, 23, 57, 101, 111, 115, 116};

int main(void)
{
    char path[MAX_PATH];
    HMODULE m;
    DWORD n = GetModuleFileNameA(NULL, path, MAX_PATH);
    unsigned i;
    while (n && path[n - 1] != '\\') n--;
    lstrcpyA(path + n, "wsock32.dll");
    m = LoadLibraryA(path);
    if (!m) return 10;
    for (i = 0; i < sizeof ORDINALS / sizeof ORDINALS[0]; i++)
        if (!GetProcAddress(m, (LPCSTR)(ULONG_PTR)ORDINALS[i])) return 20 + i;
    if (((unsigned short (WINAPI *)(unsigned short))GetProcAddress(m, (LPCSTR)9))(0x1234) != 0x3412) return 11;
    if (((unsigned long (WINAPI *)(const char *))GetProcAddress(m, (LPCSTR)10))("1.2.3.4") != 0x04030201) return 12;
    Sleep(3000);                                   /* 중계 시작 스레드가 relay.txt 를 쓸 시간 */
    return 0;
}
