/* 시험용 '엔진': 불려 왔을 때 게임 창이 이미 있는지 probe.txt 에 적는다. PROBE_REJECT=1 이면 원본 엔진처럼 거부(FALSE). */
#include <windows.h>

static BOOL CALLBACK find(HWND w, LPARAM out)
{
    DWORD pid = 0;
    GetWindowThreadProcessId(w, &pid);
    if (pid == GetCurrentProcessId() && IsWindowVisible(w)) { *(int *)out = 1; return FALSE; }
    return TRUE;
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID reserved)
{
    (void)self; (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        char text[64], reject[8];
        int window = 0;
        DWORD done;
        HANDLE f = CreateFileA("probe.txt", GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        EnumWindows(find, (LPARAM)&window);
        wsprintfA(text, "window=%d thread=%lu", window, GetCurrentThreadId());
        if (f != INVALID_HANDLE_VALUE) { WriteFile(f, text, lstrlenA(text), &done, NULL); CloseHandle(f); }
        if (GetEnvironmentVariableA("PROBE_REJECT", reject, 8)) return FALSE;
    }
    return TRUE;
}
