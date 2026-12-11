"""조선의반격(ESL) 모듈 (2026-12-11 사용자 지시)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from arena_core.settings import Settings
from arena_games import MODULES, esl

ROOT = Path(__file__).resolve().parents[1]


class EslTest(unittest.TestCase):
    def game(self, dll=True):
        d = Path(tempfile.mkdtemp())
        (d / esl.EXE).write_bytes(b"MZ")
        if dll:
            (d / esl.SUPPORT_DLL).write_bytes(b"MZ")
        return d

    def test_listed_with_assets(self):
        self.assertIn(esl.JoseonEsl, MODULES)
        for name in ("icon_esl.png", "icon_esl_256.png", "logo_esl.png",
                     *(f"hero_esl_{p}.png" for p in (100, 125, 150, 200))):
            self.assertTrue((ROOT / "assets" / name).is_file(), name)

    def test_folder_needs_exe_and_dll(self):
        m = esl.JoseonEsl(Settings(), lambda: {})
        game = self.game()
        self.assertEqual(m.validate(game / esl.EXE), game.resolve())
        self.assertIsNone(m.validate(self.game(dll=False)))

    def test_launch_runs_the_exe_in_its_folder(self):
        m = esl.JoseonEsl(Settings(), lambda: {})
        game = self.game()
        m.state["game_dir"] = str(game)
        with mock.patch.object(esl, "game_running", return_value=False), \
                mock.patch.object(esl.JoseonEsl, "_popen", return_value="proc") as popen:
            self.assertEqual(m.launch("play", None), ("proc", True))
        args, cwd = popen.call_args[0]
        self.assertEqual((Path(args[0]).name, Path(cwd)), (esl.EXE, game.resolve()))

    def test_running_check(self):
        game = self.game()
        procs = [(1, "[ESL]Syw2plus.exe"), (2, "other.exe")]
        self.assertTrue(esl.game_running(game, lambda: procs, lambda pid: str(game / esl.EXE)))
        self.assertFalse(esl.game_running(game, lambda: procs, lambda pid: r"C:\elsewhere\[ESL]Syw2plus.exe"))

    def test_external_server_and_stats_link(self):
        m = esl.JoseonEsl(Settings(), lambda: {"games": {}})
        self.assertTrue(m.external_server)
        self.assertIsNone(m.online_key())
        self.assertEqual(m.stats_url(), "https://hq.cqcq.kr/ranking/syw2plus_esl")


if __name__ == "__main__":
    unittest.main()
