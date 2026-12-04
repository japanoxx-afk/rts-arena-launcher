/* 천년의신화 (MMyth.exe V1.070KR) — 인터넷 대전 화면의 입력 칸(Win32 "Edit")을 화면 배율에 맞춘다.
 *
 * 게임은 이름·암호·채팅 입력을 진짜 Edit 자식 창으로 만들고 매 프레임
 * MoveWindow(edit, x, y, w, h, 0) 로 게임 좌표(640x480 등)에 놓는다 (0x4A4EA0).
 * cnc-ddraw 로 화면을 늘리면 그림은 커지는데 Edit 는 원래 좌표·크기에 남아
 * 입력 칸 그림과 어긋난다. 이 코드는 그 MoveWindow 호출을 대신 받아
 * 실제 창 크기 / 게임 해상도 비율로 위치·크기·글꼴을 맞춘다.
 *
 * 위치와 상관없이 실행되는 코드(-fpie)로 만들어 새 PE 섹션에 넣는다.
 * 만들기: python tools/make_mmyth_edit.py  (→ arena_games/mmyth_edit_blob.py)
 */
typedef void *H;
typedef unsigned int U;
#define STD __attribute__((stdcall))
#define HID __attribute__((visibility("hidden")))

typedef struct { int l, t, r, b; } RECT;
typedef struct { U size; RECT window, client; U rest[6]; } WINDOWINFO;   /* 60바이트 */
typedef struct { int h, w, esc, ori, weight; unsigned char f[8]; char face[32]; } LOGFONT;

/* 게임 import 표 (V1.070KR — 1000year 실행본도 같은 자리) */
#define IAT(addr, type) (*(type *)(addr))
typedef H   STD (*fn_module)(const char *);
typedef H   STD (*fn_proc)(H, const char *);
typedef int STD (*fn_move)(H, int, int, int, int, int);
typedef int STD (*fn_send)(H, U, U, U);
typedef int STD (*fn_metric)(int);
typedef int STD (*fn_delete)(H);
#define GetModuleHandleA IAT(0x4D00FC, fn_module)
#define GetProcAddress   IAT(0x4D0124, fn_proc)
#define LoadLibraryA     IAT(0x4D0128, fn_module)
#define SendMessageA     IAT(0x4D01C0, fn_send)
#define MoveWindow       IAT(0x4D0220, fn_move)
#define GetSystemMetrics IAT(0x4D0244, fn_metric)   /* cnc-ddraw 아래에서는 게임 해상도 */
#define DeleteObject     IAT(0x4D003C, fn_delete)
#define MAIN_HWND        IAT(0x7A2CE0, H)

static struct {
    int state;                                   /* 0 = 처음, 1 = 준비됨, -1 = 못 씀 */
    /* 실제 창 크기. GetClientRect 는 쓸 수 없다: 게임이 ddraw.dll 을 직접 import 하면 cnc-ddraw 가 hook=3 으로 바뀌어
     * GetProcAddress 로 받아도 게임 해상도를 돌려주는 가짜가 온다 (2026-12-05 실제 화면에서 배율이 안 먹음).
     * GetWindowInfo 는 cnc-ddraw 가 건드리지 않는다. */
    int STD (*GetWindowInfo)(H, WINDOWINFO *);
    int STD (*SetWindowPos)(H, H, int, int, int, int, U);
    H   STD (*GetPropA)(H, const char *);
    int STD (*SetPropA)(H, const char *, H);
    int STD (*GetObjectA)(H, int, void *);
    H   STD (*CreateFontIndirectA)(const LOGFONT *);
    U   STD (*GetModuleFileNameA)(H, char *, U);
    U   STD (*GetPrivateProfileStringA)(const char *, const char *, const char *, char *, U, const char *);
    int maintas, boxing;
} S HID;

static int yes(const char *path, const char *key)
{
    char v[8];
    v[0] = 0;
    S.GetPrivateProfileStringA("ddraw", key, "", v, sizeof v, path);
    char c = v[0] | 0x20;
    return c == 't' || c == 'y' || v[0] == '1';
}

static int prepare(void)
{
    /* 경기 중계 DLL (arena_games/mmyth_p2p — DirectPlay 연결을 서버로 돌린다). 인터넷 대전 화면에 처음 들어올 때
     * = DirectPlay 가 소켓을 열기 전. 게임 폴더에 DLL 이 없으면 원래대로 (직접 연결). */
    H relay = LoadLibraryA("mmp2p.dll");
    if (relay) {
        int (*start)(void) = (void *)GetProcAddress(relay, "mmp2p_start");
        if (start) start();
    }

    H user = GetModuleHandleA("user32.dll"), gdi = GetModuleHandleA("gdi32.dll"),
      kernel = GetModuleHandleA("kernel32.dll");
    if (!user || !gdi || !kernel) return -1;
    S.GetWindowInfo = (void *)GetProcAddress(user, "GetWindowInfo");
    S.SetWindowPos = (void *)GetProcAddress(user, "SetWindowPos");
    S.GetPropA = (void *)GetProcAddress(user, "GetPropA");
    S.SetPropA = (void *)GetProcAddress(user, "SetPropA");
    S.GetObjectA = (void *)GetProcAddress(gdi, "GetObjectA");
    S.CreateFontIndirectA = (void *)GetProcAddress(gdi, "CreateFontIndirectA");
    S.GetModuleFileNameA = (void *)GetProcAddress(kernel, "GetModuleFileNameA");
    S.GetPrivateProfileStringA = (void *)GetProcAddress(kernel, "GetPrivateProfileStringA");
    if (!S.GetWindowInfo || !S.SetWindowPos || !S.GetPropA || !S.SetPropA || !S.GetObjectA ||
        !S.CreateFontIndirectA || !S.GetModuleFileNameA || !S.GetPrivateProfileStringA)
        return -1;

    /* cnc-ddraw 설정: 비율 유지(maintas)·정수 배율(boxing) 이면 검은 띠만큼 밀린다 */
    char path[300];
    U n = S.GetModuleFileNameA(0, path, 260);
    while (n && path[n - 1] != '\\' && path[n - 1] != '/') n--;
    const char *name = "ddraw.ini";
    for (int i = 0; i < 10; i++) path[n + i] = name[i];
    S.maintas = yes(path, "maintas");
    S.boxing = yes(path, "boxing");
    return 1;
}

static void font(H edit, H original, int key, int vw, int gw, int vh, int gh)
{
    if ((int)(U)S.GetPropA(edit, "ArenaEditScale") == key) return;
    H old = S.GetPropA(edit, "ArenaEditFont"), made = 0;
    if (key) {
        LOGFONT lf;
        if (S.GetObjectA(original, sizeof lf, &lf) == sizeof lf) {
            lf.h = lf.h * vh / gh;
            lf.w = lf.w * vw / gw;
            made = S.CreateFontIndirectA(&lf);
        }
    }
    SendMessageA(edit, 0x30 /* WM_SETFONT */, (U)(made ? made : original), 1);
    if (old) DeleteObject(old);
    S.SetPropA(edit, "ArenaEditFont", made);
    S.SetPropA(edit, "ArenaEditScale", (H)(U)key);
}

/* 0x4A4EC0 의 call [MoveWindow] 자리에서 부른다. object = 게임의 입력 칸 객체 (esi) */
int STD HID hook(char *object, H edit, int x, int y, int w, int h, int repaint)
{
    if (!S.state) S.state = prepare();
    if (S.state < 0) return MoveWindow(edit, x, y, w, h, repaint);

    WINDOWINFO wi;
    RECT c;
    int gw = GetSystemMetrics(0), gh = GetSystemMetrics(1);
    H original = *(H *)(object + 0x24);
    wi.size = sizeof wi;
    wi.client.l = wi.client.r = wi.client.t = wi.client.b = 0;
    int known = S.GetWindowInfo(MAIN_HWND, &wi);
    c.r = wi.client.r - wi.client.l;
    c.b = wi.client.b - wi.client.t;
    if (gw <= 0 || gh <= 0 || !known || c.r <= 0 || c.b <= 0 ||
        (c.r == gw && c.b == gh)) {
        font(edit, original, 0, 1, 1, 1, 1);
        return MoveWindow(edit, x, y, w, h, repaint);
    }

    int vw = c.r, vh = c.b;
    if (S.boxing) {
        for (int i = 20; i > 0; i--)
            if (gw * i <= c.r && gh * i <= c.b) { vw = gw * i; vh = gh * i; break; }
    } else if (S.maintas) {
        if (c.r * gh <= c.b * gw) vh = c.r * gh / gw;
        else vw = c.b * gw / gh;
    }
    int vx = (c.r - vw) / 2, vy = (c.b - vh) / 2;

    font(edit, original, vw * 4096 + vh, vw, gw, vh, gh);
    return S.SetWindowPos(edit, 0, vx + x * vw / gw, vy + y * vh / gh, w * vw / gw, h * vh / gh,
                          0x14 /* SWP_NOZORDER | SWP_NOACTIVATE */);
}

/* 맨 앞: 돌아갈 주소 아래에 esi(객체)를 끼워 넣고 hook 으로 */
__asm__(".section .text.entry,\"ax\"\n"
        ".globl entry\n"
        "entry:\n"
        "  pop %eax\n"
        "  push %esi\n"
        "  push %eax\n"
        "  jmp hook\n");
