/* 삼국통일 메뉴 화면(로그인·계정 만들기·방 만들기 …)의 입력 칸·단추를 그림에 맞춘다.
 *
 * 2026-12-27 사용자 리포트: 창모드에서 입력 칸·목록·단추가 그림보다 크고 아래·오른쪽으로 밀려 있다.
 *
 * 게임의 메뉴는 Win32 대화상자다 (SamKook.exe 리소스 16개, 모두 320×240 대화상자 단위 · 글꼴 "System" 10pt ·
 * WS_POPUP, CreateDialogParamA 7곳 · DialogBoxParamA 9곳). 대화상자 단위는 글꼴 크기에서 나온다: System 글꼴이
 * 8×16 픽셀일 때 320×240 단위 = 640×480 픽셀이고, 게임은 그 위에 640×480 그림을 그린다.
 * 창모드는 cnc-ddraw 를 쓰는데 cnc-ddraw 가 프로세스를 'DPI 인식'으로 바꾼다 → Windows 배율이 100% 가 아니면
 * System 글꼴이 커지고(125% = 10×20) 대화상자와 그 안의 모든 컨트롤이 그만큼(1.25배) 커진다. 그림은 그대로 640×480.
 * (원본 전체화면은 cnc-ddraw 가 없어 DPI 를 모르는 프로세스 → Windows 가 통째로 늘려 주므로 맞는다.)
 *
 * 여기서 하는 일: 게임의 import 표에서 두 함수를 받아, 대화상자가 만들어진 직후(WM_INITDIALOG 를 게임이 처리한 뒤)
 * 실제 단위(MapDialogRect)가 8×16 이 아니면 대화상자와 컨트롤의 자리·크기를 8/가로단위 · 16/세로단위 로 줄이고
 * 16픽셀 글꼴을 넣는다. 배율 100% 에서는 아무것도 하지 않는다. 게임은 컨트롤을 스스로 옮기지 않는다
 * (SetWindowPos 를 쓰지 않고, MoveWindow 는 동영상 창 한 곳뿐). */

#define DLG_UNIT_X 8
#define DLG_UNIT_Y 16
#define DLG_PROP_PROC "rtsarena.dialog.proc"
#define DLG_PROP_DONE "rtsarena.dialog.fit"

typedef INT_PTR (WINAPI *dlg_fn_box)(HINSTANCE, LPCSTR, HWND, DLGPROC, LPARAM);
typedef HWND (WINAPI *dlg_fn_create)(HINSTANCE, LPCSTR, HWND, DLGPROC, LPARAM);

static dlg_fn_box dlg_real_box;
static dlg_fn_create dlg_real_create;
static DLGPROC dlg_pending;          /* 지금 만들어지고 있는 대화상자의 원래 처리 함수 (화면 스레드 하나) */
static HFONT dlg_font;
static LONG dlg_fitted;              /* 맞춘 대화상자 수 (시험·기록용) */

struct dlg_fit { HWND dialog; int ux, uy; };

static HFONT dlg_make_font(HWND dialog)
{
    /* 100% 배율의 System 글꼴 = 칸 높이 16. 배율이 높은 PC 에서는 "System" 이 큰 것 하나뿐일 수 있다 → 굴림으로. */
    static const WCHAR gulim[] = { 0xAD74, 0xB9BC, 0 };
    HFONT font = CreateFontA(DLG_UNIT_Y, 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, 0, 0, 0, 0, "System");
    HDC dc = GetDC(dialog);
    TEXTMETRICA tm;
    int ok = 0;
    if (font && dc) {
        HGDIOBJ old = SelectObject(dc, font);
        ok = GetTextMetricsA(dc, &tm) && tm.tmHeight >= DLG_UNIT_Y - 2 && tm.tmHeight <= DLG_UNIT_Y + 1;
        SelectObject(dc, old);
    }
    if (dc) ReleaseDC(dialog, dc);
    if (ok) return font;
    if (font) DeleteObject(font);
    return CreateFontW(DLG_UNIT_Y, 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, 0, 0, 0, 0, gulim);
}

static BOOL CALLBACK dlg_fit_child(HWND child, LPARAM p)
{
    struct dlg_fit *f = (struct dlg_fit *)p;
    char cls[16];
    RECT r, drop;
    int left, top, right, bottom;
    if (GetParent(child) != f->dialog) return TRUE;          /* 콤보 상자 안의 입력 칸 등은 부모가 맞춘다 */
    GetWindowRect(child, &r);
    cls[0] = 0;
    GetClassNameA(child, cls, sizeof cls);
    if (!lstrcmpiA(cls, "ComboBox") && SendMessageA(child, CB_GETDROPPEDCONTROLRECT, 0, (LPARAM)&drop)
        && drop.bottom > r.bottom)
        r.bottom = drop.bottom;                              /* 콤보 상자의 높이 = 펼친 높이 (줄이지 않으면 목록이 안 펼쳐진다) */
    MapWindowPoints(NULL, f->dialog, (POINT *)&r, 2);
    left = MulDiv(r.left, DLG_UNIT_X, f->ux);
    right = MulDiv(r.right, DLG_UNIT_X, f->ux);
    top = MulDiv(r.top, DLG_UNIT_Y, f->uy);
    bottom = MulDiv(r.bottom, DLG_UNIT_Y, f->uy);
    if (dlg_font) SendMessageA(child, WM_SETFONT, (WPARAM)dlg_font, FALSE);
    MoveWindow(child, left, top, right - left, bottom - top, FALSE);
    return TRUE;
}

static void dlg_fit_now(HWND dialog)
{
    RECT unit = { 0, 0, 4, 8 }, window, client;
    struct dlg_fit f;
    if (!IsWindow(dialog) || GetPropA(dialog, DLG_PROP_DONE)) return;
    if (!MapDialogRect(dialog, &unit) || unit.right <= 0 || unit.bottom <= 0) return;
    if (unit.right == DLG_UNIT_X && unit.bottom == DLG_UNIT_Y) return;      /* 배율 100%: 원래 그대로 */
    SetPropA(dialog, DLG_PROP_DONE, (HANDLE)1);
    if (!dlg_font) dlg_font = dlg_make_font(dialog);
    f.dialog = dialog; f.ux = unit.right; f.uy = unit.bottom;
    EnumChildWindows(dialog, dlg_fit_child, (LPARAM)&f);
    GetWindowRect(dialog, &window);
    GetClientRect(dialog, &client);
    SetWindowPos(dialog, NULL, 0, 0,
                 MulDiv(client.right, DLG_UNIT_X, f.ux) + (window.right - window.left - client.right),
                 MulDiv(client.bottom, DLG_UNIT_Y, f.uy) + (window.bottom - window.top - client.bottom),
                 SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
    InvalidateRect(dialog, NULL, TRUE);
    if (InterlockedIncrement(&dlg_fitted) == 1)
        rp_log("dialogs: units %ldx%ld instead of %dx%d (display scaling) - controls resized to fit the 640x480 artwork",
               (long)unit.right, (long)unit.bottom, DLG_UNIT_X, DLG_UNIT_Y);
}

static INT_PTR CALLBACK dlg_proc(HWND dialog, UINT msg, WPARAM wp, LPARAM lp)
{
    DLGPROC proc = (DLGPROC)GetPropA(dialog, DLG_PROP_PROC);
    INT_PTR result;
    if (!proc) {                                 /* 이 창의 첫 메시지: 방금 요청한 대화상자다 */
        proc = dlg_pending;
        if (!proc) return 0;
        SetPropA(dialog, DLG_PROP_PROC, (HANDLE)proc);
    }
    result = proc(dialog, msg, wp, lp);
    if (msg == WM_INITDIALOG) dlg_fit_now(dialog);
    else if (msg == WM_NCDESTROY) { RemovePropA(dialog, DLG_PROP_PROC); RemovePropA(dialog, DLG_PROP_DONE); }
    return result;
}

static INT_PTR WINAPI dlg_box(HINSTANCE inst, LPCSTR name, HWND parent, DLGPROC proc, LPARAM param)
{
    if (!proc) return dlg_real_box(inst, name, parent, proc, param);
    dlg_pending = proc;
    return dlg_real_box(inst, name, parent, dlg_proc, param);
}

static HWND WINAPI dlg_create(HINSTANCE inst, LPCSTR name, HWND parent, DLGPROC proc, LPARAM param)
{
    if (!proc) return dlg_real_create(inst, name, parent, proc, param);
    dlg_pending = proc;
    return dlg_real_create(inst, name, parent, dlg_proc, param);
}

/* 실행 파일의 import 표에서 dll!name 이 들어 있는 칸 (없으면 NULL) */
static void **dlg_import_slot(const char *dll, const char *name)
{
    BYTE *base = (BYTE *)GetModuleHandleA(NULL);
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)base;
    IMAGE_NT_HEADERS *nt;
    IMAGE_IMPORT_DESCRIPTOR *imp;
    DWORD rva;
    if (!base || dos->e_magic != IMAGE_DOS_SIGNATURE) return NULL;
    nt = (IMAGE_NT_HEADERS *)(base + dos->e_lfanew);
    rva = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress;
    if (!rva) return NULL;
    for (imp = (IMAGE_IMPORT_DESCRIPTOR *)(base + rva); imp->Name; imp++) {
        IMAGE_THUNK_DATA *names, *slots;
        if (lstrcmpiA((const char *)(base + imp->Name), dll) || !imp->OriginalFirstThunk) continue;
        names = (IMAGE_THUNK_DATA *)(base + imp->OriginalFirstThunk);
        slots = (IMAGE_THUNK_DATA *)(base + imp->FirstThunk);
        for (; names->u1.AddressOfData; names++, slots++) {
            if (names->u1.Ordinal & IMAGE_ORDINAL_FLAG) continue;
            if (!lstrcmpA((const char *)((IMAGE_IMPORT_BY_NAME *)(base + names->u1.AddressOfData))->Name, name))
                return (void **)&slots->u1.Function;
        }
    }
    return NULL;
}

static int dlg_swap(const char *name, void *mine, void **real)
{
    void **slot = dlg_import_slot("USER32.dll", name);
    DWORD old;
    if (!slot || !*slot || !VirtualProtect(slot, sizeof *slot, PAGE_READWRITE, &old)) return 0;
    *real = *slot;
    *slot = mine;
    VirtualProtect(slot, sizeof *slot, old, &old);
    return 1;
}

static void samguk_dialogs_install(void)
{
    char off[4];
    if (GetEnvironmentVariableA("SAMGUK_DIALOG_FIT", off, sizeof off) && off[0] == '0') return;
    dlg_swap("CreateDialogParamA", (void *)dlg_create, (void **)&dlg_real_create);
    dlg_swap("DialogBoxParamA", (void *)dlg_box, (void **)&dlg_real_box);
}
