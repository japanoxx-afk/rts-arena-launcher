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
        m.state["probe"] = False
        import subprocess
        with mock.patch.object(esl, "game_running", return_value=False), \
                mock.patch.object(subprocess, "Popen", return_value="proc") as popen:
            self.assertEqual(m.launch("play", None), ("proc", True))
        args = popen.call_args
        self.assertEqual((Path(args[0][0][0]).name, Path(args[1]["cwd"])), (esl.EXE, game.resolve()))
        self.assertNotIn("MYTH_ENGINE", args[1]["env"])

    def test_running_check(self):
        game = self.game()
        procs = [(1, "[ESL]Syw2plus.exe"), (2, "other.exe")]
        self.assertTrue(esl.game_running(game, lambda: procs, lambda pid: str(game / esl.EXE)))
        self.assertFalse(esl.game_running(game, lambda: procs, lambda pid: r"C:\elsewhere\[ESL]Syw2plus.exe"))

    def test_probe_env_and_report(self):
        """코드 변경 기록: 불러오기 DLL 을 게임 폴더에 두고 MYTH_ENGINE·MYTH_REPLAY_DIR 를 넘긴다. 결과는 진단 리포트로."""
        from arena_games import mmyth_engine as E
        m = esl.JoseonEsl(Settings(), lambda: {})
        game = self.game()
        (game / "wsock32.dll").write_bytes(b"IPXWrapper")
        tmp = Path(tempfile.mkdtemp())
        src = tmp / "esl_probe" / "esl_probe.dll"
        src.parent.mkdir()
        src.write_bytes(b"probe")
        loader = tmp / "mmyth_loader" / E.LOADER_NAME
        loader.parent.mkdir()
        loader.write_bytes(b"x" + E.LOADER_MARK)
        with mock.patch.object(E, "bundled", side_effect=lambda *p: tmp.joinpath(*p)), \
                mock.patch.object(esl.JoseonEsl, "probe_root", staticmethod(lambda: tmp / "esl" / "probe")):
            (tmp / "esl" / "probe").mkdir(parents=True)
            env = m._probe_env(game)
            self.assertEqual(Path(env["MYTH_ENGINE"]).read_bytes(), b"probe")
            self.assertEqual((game / E.LOADER_ORIGINAL).read_bytes(), b"IPXWrapper")    # 원래 것은 넘겨받는 자리로
            self.assertTrue(E.is_loader((game / E.LOADER_NAME).read_bytes()))
            self.assertIn("기록 없음", m.probe_report())
            (Path(env["MYTH_REPLAY_DIR"]) / "probe-menu.txt").write_text("moment menu\ndiff 004ae8ef 6 e9")
            self.assertIn("diff 004ae8ef", m.probe_report())
        m.state.pop("probe", None)
        self.assertTrue(m.probe_enabled())                                          # 기본 켬
        with mock.patch.object(m, "save"):
            m.options()[0]["set"](False)
        self.assertFalse(m.probe_enabled())

    def test_probe_source_reads_only(self):
        """기록 DLL 은 게임 메모리를 읽기만 한다 (쓰기·보호 변경 API 를 쓰지 않음)."""
        text = (ROOT / "arena_games" / "esl_probe" / "probe.c").read_text(encoding="utf-8")
        for api in ("WriteProcessMemory", "VirtualProtect", "memcpy((void *)0x"):
            self.assertNotIn(api, text)
        self.assertIn("0x4ED818", text)

    def test_external_server_and_stats_link(self):
        m = esl.JoseonEsl(Settings(), lambda: {"games": {}})
        self.assertTrue(m.external_server)
        self.assertIsNone(m.online_key())
        self.assertEqual(m.stats_url(), "https://hq.cqcq.kr/ranking/syw2plus_esl")


if __name__ == "__main__":
    unittest.main()
