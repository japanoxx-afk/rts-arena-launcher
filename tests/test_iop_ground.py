"""프리베리안 지상 유닛 — 원본 런처(iop v0.041.1 iop_ground)가 직접 한다. 통합런처는 설정 전달·v1.0.19 상태 되돌리기만.
그리고 원본 런처의 새 버전 확인(tools/sync_iop.check): 따라가는 브랜치 + main, 건너뛸 버전."""
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
CORE = ROOT / "arena_games" / "iop_core"
sys.path.insert(0, str(CORE))

import iop_ground as G  # noqa: E402  (원본 복사본)
import sync_iop  # noqa: E402


class CoreGroundTest(unittest.TestCase):
    def test_core_has_ground_patch_wired(self):
        self.assertTrue((CORE / "iop_ground.py").is_file())
        server = (CORE / "iop_server_tab.py").read_text(encoding="utf-8")
        self.assertIn("iop_ground.restore(game_dir)", server)
        self.assertIn("iop_ground.apply(game_dir,exe)", server)
        self.assertIn("on_exit=", server)
        self.assertIn("feature/preverian_ground", (CORE / "iop_sync.py").read_text(encoding="utf-8"))
        self.assertIn(".arena-ground", G.LEGACY_STATE_DIRS)

    def test_module_restores_v1019_state_and_follows_settings(self):
        try:
            from arena_core.settings import Settings
            from arena_games.iop import GameHandle, ImpactOfPower
        except ImportError as exc:
            self.skipTest(str(exc))
        game = Path(tempfile.mkdtemp())
        try:
            original = b"MZ" + G.OLD_B
            (game / "iop.exe").write_bytes(original)
            G.apply(game)
            os.rename(game / G.STATE_DIR, game / ".arena-ground")            # v1.0.19 통합런처가 남긴 상태
            self.assertIn(G.NEW_B, (game / "iop.exe").read_bytes())
            m = ImpactOfPower(Settings(), lambda: {"games": {}})
            m.state["game_dir"] = str(game)
            self.assertEqual(m.restore_ground(), 1)
            self.assertEqual((game / "iop.exe").read_bytes(), original)

            self.assertTrue(m.ground_enabled)                                 # 기본 켬 (원본 설정 따름)
            m._iop_cfg = lambda: {"preverian_ground": False}
            self.assertFalse(m.ground_enabled)
            m2 = ImpactOfPower(Settings(), lambda: {"games": {"iop": {"preverian_ground": True}}})
            m2._iop_cfg = lambda: {"preverian_ground": False}
            self.assertTrue(m2.ground_enabled)                                # arena.json 이 정하면 그 값

            class W:
                cfg = {"preverian_ground": False}
            m2._sync_ground_setting(W)
            self.assertTrue(W.cfg["preverian_ground"])

            G.apply(game)                                                     # 게임이 끝나면 되돌린다
            class Win:
                state = None
                def game_state(self): return self.state
            w = Win()
            handle = GameHandle(w, on_end=m.restore_ground)
            self.assertIsNone(handle.poll())
            w.state = 0
            self.assertEqual(handle.poll(), 0)
            self.assertEqual((game / "iop.exe").read_bytes(), original)
        finally:
            shutil.rmtree(game, ignore_errors=True)


class UpstreamCheckTest(unittest.TestCase):
    def fetch(self, versions):
        def fetch(url):
            ref = url.split("/iop/", 1)[1].rsplit("/iop_launcher.py", 1)[0]
            if ref not in versions:
                raise OSError("404")
            return f'import x\nVERSION = "{versions[ref]}"\n'
        return fetch

    def test_watches_branch_and_main(self):
        info = {"ref": "preverian-ground", "launcher_version": "0.041.1"}
        self.assertEqual(sync_iop.watched_refs(info), ["preverian-ground", "main"])
        r = sync_iop.check(info, self.fetch({"preverian-ground": "0.041.1", "main": "0.040"}))
        self.assertEqual((r["ref"], r["upstream"], r["go"]), ("preverian-ground", "0.041.1", False))
        r = sync_iop.check(info, self.fetch({"preverian-ground": "0.041.2", "main": "0.040"}))
        self.assertEqual((r["ref"], r["go"]), ("preverian-ground", True))

    def test_branch_merged_and_deleted(self):
        info = {"ref": "preverian-ground", "launcher_version": "0.041.1"}
        r = sync_iop.check(info, self.fetch({"main": "0.043"}))
        self.assertEqual((r["ref"], r["upstream"], r["go"]), ("main", "0.043", True))

    def test_skips_crashing_version(self):
        info = {"ref": "main", "launcher_version": "0.041.1"}
        self.assertEqual(sync_iop.watched_refs(info), ["main"])
        r = sync_iop.check(info, self.fetch({"main": "0.042"}))
        self.assertFalse(r["go"])

    def test_recorded_ref(self):
        info = sync_iop.current()
        self.assertTrue(info.get("ref"))
        self.assertGreaterEqual(sync_iop.version_key(info["launcher_version"]), (0, 41, 1))


if __name__ == "__main__":
    unittest.main()
