/* dialogs.c 시험 (Windows): 게임처럼 CreateDialogParamA · DialogBoxParamA 를 import 해서 부르는 프로그램.
 * 인수 = wsock32.dll 경로. 불러온 뒤 대화상자를 만들어 컨트롤 자리를 적는다 (tests/test_samguk_dialogs.py 가 읽는다). */
#include <windows.h>
#include <stdio.h>

static void show(const char *what, HWND dialog)
{
    RECT unit = { 0, 0, 4, 8 }, c, r, drop;
    HWND edit = GetDlgItem(dialog, 1001), combo = GetDlgItem(dialog, 1002);
    MapDialogRect(dialog, &unit);
    GetClientRect(dialog, &c);
    GetWindowRect(edit, &r);
    MapWindowPoints(NULL, dialog, (POINT *)&r, 2);
    printf("%s units=%ldx%ld client=%ldx%ld edit=%ld,%ld,%ld,%ld", what, unit.right, unit.bottom, c.right, c.bottom,
           r.left, r.top, r.right - r.left, r.bottom - r.top);
    if (combo) {
        GetWindowRect(combo, &r);
        SendMessageA(combo, CB_GETDROPPEDCONTROLRECT, 0, (LPARAM)&drop);
        MapWindowPoints(NULL, dialog, (POINT *)&r, 2);
        printf(" combo=%ld,%ld,%ld drop=%ld", r.left, r.top, r.right - r.left, drop.bottom - drop.top);
    }
    printf("\n");
}

static int inits;
static INT_PTR CALLBACK proc(HWND dialog, UINT msg, WPARAM wp, LPARAM lp)
{
    (void)wp;
    if (msg == WM_INITDIALOG) { inits++; if (lp == 7) { show("init", dialog); } return TRUE; }
    if (msg == WM_TIMER) { show("modal", dialog); EndDialog(dialog, 42); return TRUE; }
    return FALSE;
}

static INT_PTR CALLBACK modal(HWND dialog, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_INITDIALOG) SetTimer(dialog, 1, 50, NULL);
    return proc(dialog, msg, wp, lp);
}

int main(int argc, char **argv)
{
    HINSTANCE me = GetModuleHandleA(NULL);
    HWND d;
    INT_PTR r;
    if (argc > 1 && !LoadLibraryA(argv[1])) { printf("load failed %lu\n", GetLastError()); return 2; }
    d = CreateDialogParamA(me, MAKEINTRESOURCEA(101), NULL, proc, 7);
    if (!d) { printf("create failed %lu\n", GetLastError()); return 3; }
    show("big", d);
    DestroyWindow(d);
    d = CreateDialogParamA(me, MAKEINTRESOURCEA(102), NULL, proc, 0);
    if (!d) { printf("create failed %lu\n", GetLastError()); return 3; }
    show("system", d);
    DestroyWindow(d);
    r = DialogBoxParamA(me, MAKEINTRESOURCEA(101), NULL, modal, 0);
    printf("box=%ld inits=%d\n", (long)r, inits);
    return 0;
}
