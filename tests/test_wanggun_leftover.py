"""태조왕건 배경음악 겹침 (2026-12-15): 이미 떠 있는 태조왕건 위에 또 띄우지 않는다."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_core.settings import Settings  # noqa: E402
from arena_games.base import NotReady  # noqa: E402
from arena_games.wanggun import TaejoWanggeon  # noqa: E402


def module():
    return TaejoWanggeon(Settings(), lambda: {"games": {}})


class LeftoverTest(unittest.TestCase):
    PROCS = [(10, "explorer.exe"), (20, "WangGun-Replay-Trial.exe"), (30, "wanggun.EXE"), (40, "WangGunEditor.exe")]

    def test_finds_only_the_game(self):
        self.assertEqual(module().leftover_games(lambda: self.PROCS), [(20, "WangGun-Replay-Trial.exe"), (30, "wanggun.EXE")])

    def test_nothing_running_does_not_ask(self):
        module()._close_leftover_games(lambda: [(10, "explorer.exe")], ask=lambda: self.fail("asked"))

    def test_declined_does_not_start(self):
        killed = []
        with self.assertRaises(NotReady):
            module()._close_leftover_games(lambda: self.PROCS, ask=lambda: False, terminate=killed.append)
        self.assertEqual(killed, [])

    def test_accepted_ends_them(self):
        alive = list(self.PROCS)

        def terminate(pid):
            alive[:] = [p for p in alive if p[0] != pid]
            return True
        module()._close_leftover_games(lambda: list(alive), ask=lambda: True, terminate=terminate)
        self.assertEqual([p[0] for p in alive], [10, 40])

    def test_could_not_end(self):
        with self.assertRaises(NotReady) as ctx:
            module()._close_leftover_games(lambda: self.PROCS, ask=lambda: True, terminate=lambda pid: False)
        self.assertIn("작업 관리자", str(ctx.exception))

    def test_without_a_window_it_refuses(self):
        with self.assertRaises(NotReady):
            module()._close_leftover_games(lambda: self.PROCS)

    def test_both_start_paths_check(self):
        src = (ROOT / "arena_games" / "wanggun.py").read_text(encoding="utf-8")
        launch = src[src.index("    def launch("):src.index("    GAME_PROCESSES")]
        replay = src[src.index("    def play_replay("):]
        self.assertIn("self._close_leftover_games()", launch)
        self.assertIn("self._close_leftover_games()", replay[:600])


if __name__ == "__main__":
    unittest.main()
