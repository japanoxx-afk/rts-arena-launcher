/* 조선의반격(ESL) 리플레이 이식 준비 — 실행 중인 게임 코드가 파일과 어디서 달라졌는지 기록한다 (읽기만 한다).
 *
 * ESL 은 [ESL]Syw2plus.dll 이 게임 코드(.text)를 실행 중에 고친다 (자체 hook 표). 리플레이 엔진이 같은 자리를
 * 건드리면 부딪히므로, 어디가 바뀌었는지 실제 게임에서 알아야 한다. 이 DLL 은 통합런처가 mmyth_loader
 * (게임 폴더 wsock32.dll)로 불러온다 (MYTH_ENGINE). 게임 메모리는 읽기만 하고 아무것도 바꾸지 않는다.
 *
 * 남기는 것 (%MYTH_REPLAY_DIR%):
 *   probe-menu.txt   게임이 메뉴 화면에 들어가고 3초 뒤
 *   probe-battle.txt 전투(상태 3)에 들어가고 5초 뒤
 *   각 파일: 실행 파일 이름·크기, 불러온 모듈, 파일과 다른 .text 구간 ("주소 길이 바이트(앞 32)")
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <stdio.h>
#include <string.h>

static wchar_t g_dir[MAX_PATH * 2];
static unsigned char *g_file;          /* 실행 파일 내용 */
static DWORD g_file_size;
static DWORD g_text_rva, g_text_size, g_text_raw;

/* ESL 1.0 계열 [ESL]Syw2plus.exe: 상태 변수 = [0x4ED818] (MMyth 0x4DEC90 와 같은 자리, 0x4233B8 의 movsx 로 확인) */
#define STATE_SITE 0x4233B8
static const unsigned char STATE_BYTES[7] = {0x0f, 0xbf, 0x05, 0x18, 0xd8, 0x4e, 0x00};
#define STATE_VAR 0x4ED818

static int load_file(void)
{
    char path[MAX_PATH];
    HANDLE f;
    DWORD got = 0;
    IMAGE_DOS_HEADER *dos;
    IMAGE_NT_HEADERS32 *nt;
    IMAGE_SECTION_HEADER *s;
    int i;
    if (!GetModuleFileNameA(NULL, path, MAX_PATH)) return 0;
    f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    if (f == INVALID_HANDLE_VALUE) return 0;
    g_file_size = GetFileSize(f, NULL);
    if (g_file_size < 4096 || g_file_size > 64u * 1024 * 1024) { CloseHandle(f); return 0; }
    g_file = (unsigned char *)VirtualAlloc(NULL, g_file_size, MEM_COMMIT, PAGE_READWRITE);
    if (!g_file || !ReadFile(f, g_file, g_file_size, &got, NULL) || got != g_file_size) { CloseHandle(f); return 0; }
    CloseHandle(f);
    dos = (IMAGE_DOS_HEADER *)g_file;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE || (DWORD)dos->e_lfanew + sizeof(*nt) > g_file_size) return 0;
    nt = (IMAGE_NT_HEADERS32 *)(g_file + dos->e_lfanew);
    s = IMAGE_FIRST_SECTION(nt);
    for (i = 0; i < nt->FileHeader.NumberOfSections; ++i, ++s) {
        if (!memcmp(s->Name, ".text", 5)) {
            g_text_rva = s->VirtualAddress;
            g_text_size = s->Misc.VirtualSize < s->SizeOfRawData ? s->Misc.VirtualSize : s->SizeOfRawData;
            g_text_raw = s->PointerToRawData;
            return g_text_raw + g_text_size <= g_file_size;
        }
    }
    return 0;
}

static FILE *open_out(const wchar_t *name)
{
    wchar_t path[MAX_PATH * 2 + 32];
    lstrcpyW(path, g_dir);
    lstrcatW(path, L"\\");
    lstrcatW(path, name);
    return _wfopen(path, L"wb");
}

static void dump(const wchar_t *name, const char *moment)
{
    FILE *out = open_out(name);
    unsigned char *mem = (unsigned char *)GetModuleHandleA(NULL) + g_text_rva;
    unsigned char *file = g_file + g_text_raw;
    DWORD i = 0, ranges = 0, bytes = 0;
    HANDLE snap;
    MODULEENTRY32 me;
    char path[MAX_PATH];
    if (!out) return;
    GetModuleFileNameA(NULL, path, MAX_PATH);
    fprintf(out, "moment %s\nexe %s size %lu\ntext rva %08lx size %lu\n", moment, path, g_file_size, g_text_rva, g_text_size);
    snap = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, 0);
    if (snap != INVALID_HANDLE_VALUE) {
        me.dwSize = sizeof(me);
        if (Module32First(snap, &me)) do {
            fprintf(out, "module %08lx %lu %s\n", (unsigned long)(DWORD_PTR)me.modBaseAddr, me.modBaseSize, me.szModule);
        } while (Module32Next(snap, &me));
        CloseHandle(snap);
    }
    while (i < g_text_size) {
        DWORD start, len, k;
        if (mem[i] == file[i]) { ++i; continue; }
        start = i;
        while (i < g_text_size) {          /* 8바이트 안에서 다시 다르면 한 구간으로 */
            DWORD same = 0;
            while (i + same < g_text_size && mem[i + same] == file[i + same] && same < 8) ++same;
            if (same >= 8 || i + same >= g_text_size) break;
            i += same + 1;
        }
        len = i - start;
        ++ranges; bytes += len;
        if (ranges <= 4000) {
            fprintf(out, "diff %08lx %lu ", (unsigned long)(0x400000 + g_text_rva + start), len);
            for (k = 0; k < len && k < 32; ++k) fprintf(out, "%02x", mem[start + k]);
            fprintf(out, " was ");
            for (k = 0; k < len && k < 32; ++k) fprintf(out, "%02x", file[start + k]);
            fprintf(out, "\n");
        }
    }
    fprintf(out, "ranges %lu bytes %lu\nend\n", ranges, bytes);
    fclose(out);
}

static DWORD WINAPI watch(LPVOID unused)
{
    int known = !memcmp((void *)STATE_SITE, STATE_BYTES, sizeof(STATE_BYTES));
    int menu = 0, battle = 0;
    DWORD menu_since = 0, battle_since = 0, started = GetTickCount();
    (void)unused;
    if (!load_file()) {
        FILE *out = open_out(L"probe-menu.txt");
        if (out) { fputs("error cannot read executable\n", out); fclose(out); }
        return 0;
    }
    while (!(menu && battle)) {
        DWORD now = GetTickCount();
        short state = known ? *(volatile short *)STATE_VAR : 0;
        if (!menu) {
            if ((known && state > 3) || (!known && now - started > 20000)) {
                if (!menu_since) menu_since = now;
                if (now - menu_since > 3000) { dump(L"probe-menu.txt", known ? "menu" : "20s (unknown build)"); menu = 1; }
            } else menu_since = 0;
        }
        if (!battle) {
            if ((known && state == 3) || (!known && now - started > 180000)) {
                if (!battle_since) battle_since = now;
                if (now - battle_since > 5000) { dump(L"probe-battle.txt", known ? "battle" : "180s (unknown build)"); battle = 1; }
            } else battle_since = 0;
        }
        Sleep(250);
    }
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        HANDLE t;
        DisableThreadLibraryCalls(self);
        if (!GetEnvironmentVariableW(L"MYTH_REPLAY_DIR", g_dir, MAX_PATH * 2)) return TRUE;
        t = CreateThread(NULL, 0, watch, NULL, 0, NULL);
        if (t) CloseHandle(t);
    }
    return TRUE;
}
