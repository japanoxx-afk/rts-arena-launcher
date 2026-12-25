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
    """화면을 만들 수 있나. Windows 는 늘 화면이 있다 — 시험을 나란히 돌릴 때(pytest -n) 여러 프로세스가 한꺼번에
    Tk 를 처음 만들다 한 번 실패해도 이 시험들을 조용히 건너뛰지 않는다 (2026-12-25 빌드 서버에서 4개가 빠졌다)."""
    import time
    import tkinter as tk
    for _ in range(5 if os.name == "nt" else 1):
        try:
            r = tk.Tk()
            r.destroy()
            return True
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    return os.name == "nt"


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
            m.list_replays()                                             # 설치 경로가 없음
        json.dumps(m.report_sections(), ensure_ascii=False)

    def test_newer_replay_hooks_are_undone(self):
        """v1.0.14·15 가 v0.042 로 패치한 exe: 지금 복사본(v0.041)이 모르는 hook 4곳을 원래대로 (안 그러면 엉뚱한 코드로 뜀)."""
        import iop_replay_patch as rp
        if any(o in rp.ORIGINAL for o in iop_engine.V042_ONLY_HOOKS):
            self.skipTest("복사본이 v0.042 이상")
        data = bytearray(0x50000)
        for offset, (patched, _) in iop_engine.V042_ONLY_HOOKS.items():
            data[offset:offset + len(patched)] = patched
        (self.game / "iop.exe").write_bytes(bytes(data))
        (self.game / rp.PLAY_EXE).write_bytes(bytes(data))
        self.assertEqual(iop_engine.undo_newer_hooks(self.game), 8)
        for name in ("iop.exe", rp.PLAY_EXE):
            fixed = (self.game / name).read_bytes()
            for offset, (_, original) in iop_engine.V042_ONLY_HOOKS.items():
                self.assertEqual(fixed[offset:offset + len(original)], original)
        self.assertEqual(iop_engine.undo_newer_hooks(self.game), 0)             # 다시 하면 할 일 없음
        clean = bytes(0x50000)
        (self.game / "iop.exe").write_bytes(clean)
        iop_engine.undo_newer_hooks(self.game)
        self.assertEqual((self.game / "iop.exe").read_bytes(), clean)           # 해당 없는 파일은 그대로

    def test_replays_list_keep_and_play_use_original_code(self):
        """원본 v0.041~ 리플레이: 목록·보관은 iop_replay, 재생은 원본 ReplayTab.play_replay 를 그대로 부른다."""
        from arena_core.settings import Settings
        from arena_games.iop import ImpactOfPower
        L = iop_engine.core()
        import iop_replay as R
        self.assertTrue(issubclass(iop_engine.window_class(), L.ReplayTab))
        m = ImpactOfPower(Settings(), lambda: {"games": {}})
        m.state["game_dir"] = str(self.game)
        auto = self.game / R.REPLAY_DIR / R.AUTO_DIR
        auto.mkdir(parents=True)
        players = [{"slot": 0, "name": "seo", "team": 0, "type": 4}, {"slot": 1, "name": "kim", "team": 1, "type": 4}]
        meta = {"format": 1, "recorded_at": "2026-11-26T21:30:05", "mode": 2, "mode_name": "멀티플레이",
                "map_name": "snowopen", "map_sha256": "ab" * 32, "players": players, "start_tick": 10,
                "end_tick": 9010, "duration_seconds": 600.0, "complete": True, "environment": {}}
        first = auto / "2026-11-26 snowopen seo vs kim.ioprep"
        first.write_bytes(R.pack(meta, b"raw"))
        (self.game / R.REPLAY_DIR / R.LAST_REPLAY).write_bytes(R.pack(meta, b"raw"))
        (auto / "broken.ioprep").write_bytes(b"not a replay")
        rows = m.list_replays()
        self.assertEqual(len(rows), 3)
        good = next(r for r in rows if r["path"].name == first.name)   # (Windows 임시 폴더는 짧은 이름일 수 있다)
        self.assertEqual((good["map"], good["date"], good["ok"]), ("snowopen", "2026-11-26 21:30", True))
        self.assertIn("seo", good["players"])
        self.assertIn("자동 저장", good["players"])
        self.assertIn("멀티플레이", good["players"])
        self.assertFalse(next(r for r in rows if r["path"].name == "broken.ioprep")["ok"])
        self.assertIn("마지막 경기", next(r for r in rows if r["path"].name == R.LAST_REPLAY)["players"])
        self.assertEqual([d.name for d in m.replay_dirs()], ["Replays"])
        kept = m.keep_replay(first)                                      # 자동 저장 → Replays 폴더에 보관
        self.assertEqual(kept.parent.name, R.REPLAY_DIR)
        self.assertEqual(R.read_meta(kept), meta)
        self.assertEqual(m.keep_replay(kept), kept)                      # 이미 보관된 것은 그대로
        info, text = m.replay_summary(first)
        self.assertEqual(len(info["key"]), 16)
        self.assertEqual(info["key"], m.replay_summary(kept)[0]["key"])  # 같은 경기 = 같은 키
        self.assertIn("snowopen", info["label"])
        self.assertIn("seo", text)
        # 재생: 원본 play_replay 에 넘긴다 (화면 모드도)
        m._app = self.root
        w = m.window()
        try:
            called = []
            w.play_replay = lambda path: called.append(path)
            handle = m.play_replay(first)
            self.assertEqual([p.name for p in called], [first.name])
            self.assertIsNone(handle.poll())                             # 원본이 뒤에서 준비하는 동안
            self.assertEqual(w.mode_var.get(), "window")

            class Proc:
                code = None
                def poll(self): return self.code
            w._replay_process = proc = Proc()
            self.assertIsNone(handle.poll())
            self.assertTrue(w.busy())
            with self.assertRaises(Exception):
                m.launch("play", "1024x768")                             # 재생 중에는 게임을 또 띄우지 않는다
            proc.code = 0
            self.assertEqual(handle.poll(), 0)
        finally:
            w.shutdown()


if __name__ == "__main__":
    unittest.main()
