/* 시험 전용: replay.c 를 Windows 가 아닌 곳(개발·CI 의 Linux, 32비트)에서 돌려 보기 위한 아주 작은 Win32 흉내.
 * test/replay_host.c 를 `zig cc -target x86-linux-musl -fshort-wchar -Itest` 로 빌드할 때만 쓰인다 (배포물에는 들어가지 않는다). */
#ifndef RP_FAKE_WINDOWS_H
#define RP_FAKE_WINDOWS_H
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/mman.h>

typedef uint8_t BYTE;
typedef uint16_t WORD;
typedef uint32_t DWORD;
typedef int BOOL;
typedef unsigned short WCHAR;
typedef void *HANDLE, *LPVOID;
typedef const void *LPCVOID;
typedef struct { DWORD dwLowDateTime, dwHighDateTime; } FILETIME;
typedef struct { WORD wYear, wMonth, wDayOfWeek, wDay, wHour, wMinute, wSecond, wMilliseconds; } SYSTEMTIME;
typedef struct { void *BaseAddress; DWORD RegionSize, State, Protect; } MEMORY_BASIC_INFORMATION;
#define __cdecl __attribute__((cdecl))
#define MAX_PATH 260
#define INVALID_HANDLE_VALUE ((HANDLE)(intptr_t)-1)
#define INVALID_FILE_SIZE 0xFFFFFFFFu
#define MEM_COMMIT 0x1000
#define PAGE_NOACCESS 1
#define PAGE_READWRITE 4
#define PAGE_WRITECOPY 8
#define PAGE_EXECUTE_READWRITE 0x40
#define PAGE_EXECUTE_WRITECOPY 0x80
#define PAGE_GUARD 0x100
#define GENERIC_READ 0x80000000u
#define GENERIC_WRITE 0x40000000u
#define FILE_APPEND_DATA 4
#define FILE_SHARE_READ 1
#define FILE_SHARE_WRITE 2
#define CREATE_ALWAYS 2
#define OPEN_EXISTING 3
#define OPEN_ALWAYS 4
#define FILE_ATTRIBUTE_NORMAL 0x80
#define CopyMemory memcpy
#define ZeroMemory(p, n) memset((p), 0, (n))

static void fk_path(char *out, const char *in) { int i = 0; for (; in[i] && i < 1000; i++) out[i] = in[i] == '\\' ? '/' : in[i]; out[i] = 0; }
static void fk_narrow(char *out, const WCHAR *in) { int i = 0; for (; in[i] && i < 1000; i++) out[i] = (char)in[i]; out[i] = 0; }
static int lstrlenW(const WCHAR *s) { int n = 0; while (s[n]) n++; return n; }
static void lstrcpyW(WCHAR *d, const WCHAR *s) { while ((*d++ = *s++)) {} }
static void lstrcatW(WCHAR *d, const WCHAR *s) { lstrcpyW(d + lstrlenW(d), s); }
static void lstrcpyA(char *d, const char *s) { strcpy(d, s); }
static void lstrcpynA(char *d, const char *s, int n) { if (n > 0) { strncpy(d, s, n - 1); d[n - 1] = 0; } }
static int wvsprintfA(char *out, const char *fmt, va_list ap) { return vsprintf(out, fmt, ap); }
static int wsprintfA(char *out, const char *fmt, ...) { va_list ap; int n; va_start(ap, fmt); n = vsprintf(out, fmt, ap); va_end(ap); return n; }
/* replay.c 가 쓰는 한 가지 꼴뿐: L"%sreplay-%04d%02d%02d-%02d%02d%02d.sgreplay.raw" */
static int wsprintfW(WCHAR *out, const WCHAR *fmt, const WCHAR *dir, int y, int mo, int d, int h, int mi, int s)
{
    char name[64]; int i, n = lstrlenW(dir);
    (void)fmt;
    lstrcpyW(out, dir);
    sprintf(name, "replay-%04d%02d%02d-%02d%02d%02d.sgreplay.raw", y, mo, d, h, mi, s);
    for (i = 0; name[i]; i++) out[n + i] = (WCHAR)name[i];
    out[n + i] = 0;
    return n + i;
}
static void GetLocalTime(SYSTEMTIME *t) { time_t now = time(NULL); struct tm *m = localtime(&now); memset(t, 0, sizeof *t);
    t->wYear = m->tm_year + 1900; t->wMonth = m->tm_mon + 1; t->wDay = m->tm_mday; t->wHour = m->tm_hour; t->wMinute = m->tm_min; t->wSecond = m->tm_sec; }
static void GetSystemTimeAsFileTime(FILETIME *f) { uint64_t v = ((uint64_t)time(NULL) + 11644473600ull) * 10000000ull; f->dwLowDateTime = (DWORD)v; f->dwHighDateTime = (DWORD)(v >> 32); }
static DWORD GetTickCount(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (DWORD)(t.tv_sec * 1000 + t.tv_nsec / 1000000); }
static DWORD GetCurrentProcessId(void) { return (DWORD)getpid(); }
static DWORD GetLastError(void) { return 0; }
static HANDLE GetCurrentProcess(void) { return 0; }
static HANDLE GetProcessHeap(void) { return 0; }
static void *HeapAlloc(HANDLE h, DWORD f, size_t n) { (void)h; (void)f; return malloc(n); }
static BOOL HeapFree(HANDLE h, DWORD f, void *p) { (void)h; (void)f; free(p); return 1; }
static size_t VirtualQuery(LPCVOID a, MEMORY_BASIC_INFORMATION *m, size_t n) { (void)n; m->BaseAddress = (void *)((uintptr_t)a & ~0xFFFu);
    m->RegionSize = 0xFFFFF000u - (DWORD)(uintptr_t)m->BaseAddress; m->State = MEM_COMMIT; m->Protect = PAGE_EXECUTE_READWRITE; return sizeof *m; }
static BOOL VirtualProtect(LPVOID a, size_t n, DWORD p, DWORD *old) { (void)a; (void)n; (void)p; *old = PAGE_EXECUTE_READWRITE; return 1; }
static BOOL FlushInstructionCache(HANDLE h, LPCVOID a, size_t n) { (void)h; (void)a; (void)n; return 1; }
static DWORD GetEnvironmentVariableW(const WCHAR *name, WCHAR *out, DWORD size)
{
    char key[128]; const char *v; DWORD i;
    fk_narrow(key, name);
    v = getenv(key);
    if (!v) return 0;
    if (strlen(v) + 1 > size) return (DWORD)strlen(v) + 1;
    for (i = 0; v[i]; i++) out[i] = (WCHAR)(unsigned char)v[i];
    out[i] = 0;
    return i;
}
static HANDLE fk_open(const char *raw, DWORD access, DWORD how)
{
    char path[1024]; FILE *f;
    fk_path(path, raw);
    if (access & FILE_APPEND_DATA) f = fopen(path, "ab");
    else if (access & GENERIC_WRITE) f = fopen(path, "wb");
    else f = fopen(path, "rb");
    (void)how;
    return f ? (HANDLE)f : INVALID_HANDLE_VALUE;
}
static HANDLE CreateFileA(const char *p, DWORD access, DWORD share, void *sa, DWORD how, DWORD attr, HANDLE t) { (void)share; (void)sa; (void)attr; (void)t; return fk_open(p, access, how); }
static HANDLE CreateFileW(const WCHAR *p, DWORD access, DWORD share, void *sa, DWORD how, DWORD attr, HANDLE t) { char n[1024]; (void)share; (void)sa; (void)attr; (void)t; fk_narrow(n, p); return fk_open(n, access, how); }
static BOOL WriteFile(HANDLE f, const void *d, DWORD n, DWORD *done, void *o) { (void)o; *done = (DWORD)fwrite(d, 1, n, (FILE *)f); fflush((FILE *)f); return *done == n; }
static BOOL ReadFile(HANDLE f, void *d, DWORD n, DWORD *done, void *o) { (void)o; *done = (DWORD)fread(d, 1, n, (FILE *)f); return 1; }
static DWORD GetFileSize(HANDLE f, DWORD *hi) { long at = ftell((FILE *)f), n; (void)hi; fseek((FILE *)f, 0, SEEK_END); n = ftell((FILE *)f); fseek((FILE *)f, at, SEEK_SET); return (DWORD)n; }
static BOOL CloseHandle(HANDLE f) { return fclose((FILE *)f) == 0; }
static BOOL DeleteFileA(const char *p) { char n[1024]; fk_path(n, p); return unlink(n) == 0; }
#define INVALID_FILE_ATTRIBUTES 0xFFFFFFFFu
static DWORD GetFileAttributesA(const char *p) { char n[1024]; struct stat st; fk_path(n, p); return stat(n, &st) ? INVALID_FILE_ATTRIBUTES : 0x80; }
static int lstrlenA(const char *s) { return (int)strlen(s); }
static BOOL CreateDirectoryA(const char *p, void *sa) { char n[1024]; (void)sa; fk_path(n, p); return mkdir(n, 0777) == 0; }
#endif
