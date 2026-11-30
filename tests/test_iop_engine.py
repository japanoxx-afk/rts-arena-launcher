"""임팩트 오브 파워: 옮겨 온 원본 런처(iop_core)와 통합런처 연결부(iop_engine) 검사."""
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from arena_games import iop_engine  # noqa: E402
import sync_iop  # noqa: E402

UP = iop_engine.upstream()
SRC = (iop_engine.CORE / "iop_launcher.py").read_text(encoding="utf-8-sig")


def can_show():
    try:
        import tkinter as tk
        r = tk.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


class CopyTests(unittest.TestCase):
    def test_vendored_copy_unmodified(self):
        for rel, digest in UP["files"].items():
            self.assertEqual(hashlib.sha256((iop_engine.CORE / rel).read_bytes()).hexdigest(), digest,
                             f"iop_core/{rel} 가 원본과 다릅니다")

    def test_closure_complete(self):
        self.assertEqual(sync_iop.module_closure(iop_engine.CORE), UP["modules"])
        self.assertIn("iop_server.protocol", UP["modules"])                 # 패키지 안 상대 import 까지
        self.assertFalse(any(f.endswith("iop.exe") for f in UP["files"]))   # 게임 실행 파일은 넣지 않는다

    def test_version_and_admin_flags_match_source(self):
        self.assertEqual(re.search(r'^VERSION = "([^"]+)"', SRC, re.M).group(1), UP["launcher_version"])
        flags = re.search(r"sys\.argv\[1\] in \(([^)]*)\)", SRC).group(1)
        self.assertEqual(tuple(re.findall(r"'([^']+)'", flags)), iop_engine.ADMIN_FLAGS)
        main = (ROOT / "arena.py").read_text(encoding="utf-8")
        for flag in iop_engine.ADMIN_FLAGS:                                   # 통합런처 exe 가 같은 인수를 받는다
            self.assertIn(f'"{flag}"', main)

    def test_resolutions_match_original(self):
        from arena_games import iop
        found = re.findall(r'\(("\d+x\d+"(?:,"\d+x\d+")+)\)', SRC.replace(" ", ""))
        self.assertEqual([tuple(re.findall(r"\d+x\d+", f)) for f in found][:2], [iop.RES_43, iop.RES_169])

    def test_bundled_graphics_verify(self):
        iop_engine.core()
        import iop_assets
        for name in ("ddraw.dll", "ddraw.ini"):
            self.assertIsNotNone(iop_assets._bundled(name), name)


@unittest.skipUnless(can_show(), "화면(Tk) 없음")
class WindowTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["LOCALAPPDATA"] = str(self.tmp / "local")
        self.game = self.tmp / "game"
        (self.game / "data").mkdir(parents=True)
        (self.game / "iop.exe").write_bytes(b"MZ")
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_window_runs_original_launcher_hidden(self):
        L = iop_engine.core()
        w = iop_engine.create(self.root, self.tmp / "module", self.game)
        try:
            self.assertEqual(w.state(), "withdrawn")
            self.assertEqual(w.game_dir, str(self.game))
            # 원본 Launcher 의 메서드를 그대로 쓴다 (바꾼 것만 예외)
            for name, fn in vars(L.Launcher).items():
                if name.startswith("__") or name in iop_engine.REPLACED:
                    continue
                self.assertIs(vars(type(w))[name], fn, name)
            for name in ("check_update", "do_update", "choose_game_dir"):
                self.assertIsNot(vars(type(w))[name], vars(L.Launcher)[name], name)   # 자체 업데이트·폴더 지정은 막음
            self.assertEqual(Path(w._launcher_home()), self.tmp / "module")         # exe 옆이 아니라 모듈 폴더
            self.assertEqual(w._server_data(), self.tmp / "module" / "server_data")
            for attr in ("mode_var", "aspect_var", "resolution_var", "mapping_ip", "connect_to", "server",
                         "hotkey_tree", "map_tree", "tree", "map_editor"):
                self.assertTrue(hasattr(w, attr), attr)
            self.assertEqual(w.game_state(), 0)
            w._launch_pending = True
            self.assertIsNone(w.game_state())
            w._launch_pending = False
            w.show()
            self.root.update()
            self.assertEqual(w.state(), "normal")
            self.root.tk.call(w.protocol("WM_DELETE_WINDOW"))                         # 닫기 = 숨기기
            self.assertEqual(w.state(), "withdrawn")
        finally:
            w.shutdown()

    def test_module(self):
        from arena_core.settings import Settings
        from arena_games.iop import ImpactOfPower
        m = ImpactOfPower(Settings(), lambda: {"games": {}})
        self.assertEqual(m.module_version(), UP["launcher_version"])
        self.assertIn(f"v{UP['launcher_version']}", m.notes())
        self.assertEqual([c[1] for c in m.radio_groups()[0]["choices"]], ["창 모드", "전체 화면"])
        self.assertEqual(m.fallback_folder, "IOP")
        with self.assertRaises(Exception):
            m.list_replays()
        json.dumps(m.report_sections(), ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
