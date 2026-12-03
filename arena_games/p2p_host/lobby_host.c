/* lobby_host — 배틀넷(로비) 접속 주소를 프록시 DLL 안에서 바꾼다 (hosts 파일을 고치지 않기 위해).
 *
 * 라크무(Rhakmu.exe)·태조왕건(WangGun.exe)은 없어진 옛 주소(rhakmugame.hangame.naver.com,
 * wanggun.trigger.co.kr, king.e2soft.com)를 TGNet_ConnectToServer(hwnd, host, port) 에 넘겨 접속한다.
 * 예전에는 hosts 파일에 그 이름 → 서버 IP 를 적었다 (보안 프로그램이 hosts 변경을 악성 행위로 의심).
 * 이 파일은 프록시(TG_Net.dll / WG_Net.dll)가 그 함수를 직접 받아, 이름이 rkp2p.ini 의 lobby_from 에
 * 있으면 lobby_to(= akansas.synology.me 또는 사용자가 정한 IP)로 바꿔 원래 DLL(TGNetOrg.dll)에 넘긴다.
 *
 *   [rkp2p]
 *   lobby_from=rhakmugame.hangame.naver.com      ; 쉼표로 여러 개
 *   lobby_to=akansas.synology.me                 ; 비어 있으면 바꾸지 않는다
 *
 * 손으로 쓴 파일 (원본 rkp2p.c 와 따로). tools/make_wgp2p.py 가 rhakmu_p2p·wanggun_p2p 로 복사하며
 * 태조왕건용은 이름(TGNet_ → WGNet_, rkp2p → wgp2p)을 바꾼다. cdecl 3 인자: 게임 쪽 호출 뒤 add esp, 0xC
 * (Rhakmu.exe TG_Net.dll!TGNet_ConnectToServer import, WangGun.exe 0x40BF5C).
 */
#include <windows.h>
#include <stdio.h>
#include <string.h>

typedef void *(__cdecl *connect_t)(void *, const char *, int);

static char g_dir[MAX_PATH];
static char g_from[512];
static char g_to[128];
static int g_log = 1;
static int g_loaded;

static void lobby_log(const char *from, const char *to, int port)
{
    char path[MAX_PATH + 16];
    FILE *f;
    SYSTEMTIME t;
    if (!g_log)
        return;
    _snprintf(path, sizeof path, "%srkp2p.log", g_dir);
    path[sizeof path - 1] = 0;
    f = fopen(path, "a");
    if (!f)
        return;
    GetLocalTime(&t);
    fprintf(f, "%02d:%02d:%02d.%03d lobby %s:%d -> %s\n", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds,
            from, port, to);
    fclose(f);
}

static void lobby_load(void)
{
    HMODULE self = NULL;
    char ini[MAX_PATH + 16], *slash;
    if (g_loaded)
        return;
    g_loaded = 1;
    GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                       (LPCSTR)&lobby_load, &self);
    if (!GetModuleFileNameA(self, g_dir, sizeof g_dir - 1))
        g_dir[0] = 0;
    slash = strrchr(g_dir, '\\');
    if (slash)
        slash[1] = 0;
    else
        g_dir[0] = 0;
    _snprintf(ini, sizeof ini, "%srkp2p.ini", g_dir);
    ini[sizeof ini - 1] = 0;
    GetPrivateProfileStringA("rkp2p", "lobby_from", "", g_from, sizeof g_from, ini);
    GetPrivateProfileStringA("rkp2p", "lobby_to", "", g_to, sizeof g_to, ini);
    g_log = GetPrivateProfileIntA("rkp2p", "log", 1, ini);
}

/* host 가 lobby_from (쉼표로 나눈 목록, 대소문자 무시, 앞뒤 공백 무시) 에 있는가 */
static int lobby_listed(const char *host)
{
    const char *p = g_from;
    size_t n = strlen(host);
    while (*p) {
        const char *e;
        size_t len;
        while (*p == ' ' || *p == ',')
            p++;
        e = p;
        while (*e && *e != ',')
            e++;
        len = (size_t)(e - p);
        while (len && p[len - 1] == ' ')
            len--;
        if (len == n && n && _strnicmp(p, host, n) == 0)
            return 1;
        p = e;
    }
    return 0;
}

__declspec(dllexport) void *__cdecl TGNet_ConnectToServer(void *hwnd, const char *host, int port)
{
    static connect_t real;
    if (!real) {
        HMODULE org = GetModuleHandleA("TGNetOrg.dll");
        if (!org)
            org = LoadLibraryA("TGNetOrg.dll");
        if (org)
            real = (connect_t)GetProcAddress(org, "TGNet_ConnectToServer");
        if (!real)
            return NULL;
    }
    lobby_load();
    if (host && g_to[0] && lobby_listed(host)) {
        lobby_log(host, g_to, port);
        host = g_to;
    }
    return real(hwnd, host, port);
}
