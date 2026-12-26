"""삼국통일 메뉴 화면(대화상자)의 입력 칸·단추를 640×480 그림에 맞추기 (arena_games/samguk_p2p/dialogs.c).

Windows 배율이 100% 가 아니면 창모드(cnc-ddraw = DPI 인식)에서 대화상자 단위가 8×16 보다 커져 컨트롤이 그림과 어긋난다
(2026-12-27 사용자 리포트). Windows 에서는 시험 프로그램이 게임처럼 CreateDialogParamA·DialogBoxParamA 를 불러 확인한다."""
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FOLDER = ROOT / "arena_games" / "samguk_p2p"
GAME = os.environ.get("SAMGUK_GAME_EXE")


class SourceTest(unittest.TestCase):
    def test_loader_fits_the_dialogs(self):
        loader = (FOLDER / "loader.c").read_text(encoding="utf-8")
        self.assertIn('#include "dialogs.c"', loader)
        self.assertIn("samguk_dialogs_install();", loader)
        src = (FOLDER / "dialogs.c").read_text(encoding="utf-8")
        self.assertRegex(src, r"#define DLG_UNIT_X 8\b")
        self.assertRegex(src, r"#define DLG_UNIT_Y 16\b")
        for name in ("CreateDialogParamA", "DialogBoxParamA"):
            self.assertIn(f'dlg_swap("{name}"', src)
        self.assertIn("-lgdi32", (FOLDER / "build.py").read_text(encoding="utf-8"))

    @unittest.skipUnless(GAME and Path(GAME).is_file(), "SAMGUK_GAME_EXE=<원본 SamKook.exe> 가 있을 때만")
    def test_the_games_menus_are_320x240_dialogs_in_the_system_font(self):
        import pefile
        pe = pefile.PE(GAME)
        user32 = next(e for e in pe.DIRECTORY_ENTRY_IMPORT if e.dll.lower() == b"user32.dll")
        names = {i.name for i in user32.imports}
        self.assertTrue({b"CreateDialogParamA", b"DialogBoxParamA"} <= names)
        self.assertNotIn(b"SetWindowPos", names)                 # 게임은 컨트롤을 스스로 옮기지 않는다
        self.assertFalse({b"CreateDialogIndirectParamA", b"DialogBoxIndirectParamA"} & names)
        dialogs = next(e for e in pe.DIRECTORY_ENTRY_RESOURCE.entries if e.id == 5)
        seen = 0
        for item in dialogs.directory.entries:
            d = item.directory.entries[0].data.struct
            data = pe.get_data(d.OffsetToData, d.Size)
            ex = struct.unpack_from("<HH", data) == (1, 0xFFFF)
            style = struct.unpack_from("<I", data, 12 if ex else 0)[0]
            size = struct.unpack_from("<hh", data, 22 if ex else 14)
            self.assertTrue(style & 0x40, item.id)               # DS_SETFONT
            self.assertEqual(size[0], 320, item.id)
            self.assertIn(size[1], (240, 242), item.id)          # × 2 = 640×480 (단위 8×16 일 때)
            self.assertIn("System".encode("utf-16-le"), data, item.id)
            seen += 1
        self.assertEqual(seen, 16)


@unittest.skipUnless(os.name == "nt", "Windows 에서만 (진짜 대화상자)")
class DialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (FOLDER / "wsock32.dll").is_file() or not (FOLDER / "test" / "dialog_host.exe").is_file():
            subprocess.run([sys.executable, str(FOLDER / "build.py")], check=True, capture_output=True)

    def run_host(self, with_loader=True, env=None):
        cmd = [str(FOLDER / "test" / "dialog_host.exe")] + ([str(FOLDER / "wsock32.dll")] if with_loader else [])
        done = subprocess.run(cmd, capture_output=True, timeout=60, env={**os.environ, **(env or {})})
        out = done.stdout.decode("ascii", "replace")
        self.assertEqual(done.returncode, 0, out)
        rows = {}
        for line in out.splitlines():
            key, _, rest = line.partition(" ")
            rows[key] = {k: tuple(int(x) for x in re.split("[x,]", v)) for k, v in (p.split("=") for p in rest.split())} \
                if "=" in rest else rest
        return rows, out

    def assertNear(self, got, want, msg=""):
        self.assertEqual(len(got), len(want), msg)
        for g, w in zip(got, want):
            self.assertLessEqual(abs(g - w), 1, f"{msg}: {got} != {want}")

    def test_controls_are_put_back_on_the_640x480_artwork(self):
        plain, _ = self.run_host(with_loader=False)
        ux, uy = plain["big"]["units"]
        self.assertTrue(ux > 8 and uy > 16, plain)                               # 시험 대화상자는 일부러 단위가 크다
        self.assertNear(plain["big"]["edit"], (100 * ux // 4, 50 * uy // 8, 80 * ux // 4, 12 * uy // 8), "손대기 전")
        rows, out = self.run_host()
        for key in ("big", "modal"):                                             # 만들어 두는 것 · 닫을 때까지 기다리는 것
            self.assertNear(rows[key]["client"], (640, 480), out)
            self.assertNear(rows[key]["edit"], (200, 100, 160, 24), out)
            self.assertNear(rows[key]["combo"], (200, 160, 160), out)
            self.assertTrue(60 <= rows[key]["drop"][0] <= 140, out)              # 콤보 상자 목록이 펼쳐질 높이가 남아 있다 (128 = 닫힌 칸 + 목록)
        self.assertEqual(rows["init"]["edit"], plain["init"]["edit"])            # 게임이 WM_INITDIALOG 를 처리한 뒤에 맞춘다
        self.assertEqual(out.strip().splitlines()[-1], "box=42 inits=3")         # 게임의 처리 함수는 그대로 불린다

    def test_nothing_changes_when_the_units_are_already_right(self):
        plain, _ = self.run_host(with_loader=False)
        rows, out = self.run_host()
        if plain["system"]["units"] == (8, 16):                                  # 배율 100% 인 PC (빌드 서버)
            self.assertEqual(rows["system"], plain["system"], out)
        else:
            self.assertNear(rows["system"]["client"], (640, 480), out)
        off, _ = self.run_host(env={"SAMGUK_DIALOG_FIT": "0"})                   # 끄는 설정
        self.assertEqual(off["big"], plain["big"])


if __name__ == "__main__":
    unittest.main()
