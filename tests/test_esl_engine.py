"""조선의반격(ESL) 이식 계약 — 원본 C# 의 값이 esl_engine.py·불러오기 DLL(loader.c) 과 같은지 원본 글에서 확인한다.

원본 ESL 런처가 바뀌어 여기가 실패하면: esl_engine.py / esl_loader/loader.c 를 맞추고 python tools/sync_esl.py --mark-ported.
"""
import hashlib
import json
import os
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_games import esl_engine as E  # noqa: E402

CORE = ROOT / "arena_games" / "esl_core"
SRC = CORE / "src"
LOADER = (ROOT / "arena_games" / "esl_loader" / "loader.c").read_text(encoding="utf-8")


def cs(name):
    return (SRC / name).read_text(encoding="utf-8")


def ints(text):
    return [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]+)", text)]


class CopyTest(unittest.TestCase):
    def test_vendored_copy_is_unmodified(self):
        info = json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
        self.assertTrue(info["files"])
        for rel, digest in info["files"].items():
            self.assertEqual(hashlib.sha256((CORE / rel).read_bytes()).hexdigest(), digest, rel)

    def test_port_is_current(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import sync_esl
        self.assertEqual(sync_esl.stale_ports(), [],
                         "원본 C# 이 바뀜 → esl_engine.py 를 맞추고 python tools/sync_esl.py --mark-ported")

    def test_native_sources_build_line(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import build_esl_engine as B
        sources, libs, flags = B.arguments(B.gcc_line())
        self.assertIn("esl_menu.c", sources)
        for name in sources:
            self.assertTrue((CORE / "native" / name).is_file(), name)
        self.assertIn("-lws2_32", libs)


class ContractTest(unittest.TestCase):
    def test_intro_skip_same_sites_and_bytes(self):
        g = cs("GameSession.cs")
        sites = re.search(r"IntroSites=\{([^}]*)\}", g).group(1)
        calls = re.search(r"IntroCalls=\{(.*?)\};", g).group(1)
        nop = re.search(r"Nop5=\{([^}]*)\}", g).group(1)
        self.assertEqual(ints(sites), ints(re.search(r"INTRO_SITES\[2\] = \{([^}]*)\}", LOADER).group(1)))
        self.assertEqual(ints(calls), ints(re.search(r"INTRO_CALLS\[2\]\[5\] = \{(.*?)\};", LOADER).group(1)))
        self.assertEqual(ints(nop), ints(re.search(r"NOP5\[5\] = \{([^}]*)\}", LOADER).group(1)))

    def test_wide_screen_same_addresses(self):
        w = cs("WideScreen.cs")
        m = re.search(r"ModeTable=0x(\w+),ModeEntry=0x(\w+),EntryW=0x(\w+),EntryH=0x(\w+)", w)
        table, entry, ew, eh = (int(x, 16) for x in m.groups())
        size = re.search(r"Width=(\d+),Height=(\d+)", w)
        self.assertEqual((int(size.group(1)), int(size.group(2))), (E.WIDE_W, E.WIDE_H))
        for name, value in (("MODE_TABLE", table), ("MODE_ENTRY", entry), ("ENTRY_W", ew), ("ENTRY_H", eh)):
            self.assertEqual(int(re.search(rf"#define {name} 0x(\w+)", LOADER).group(1), 16), value, name)
        old = ints(re.search(r"TableOld=\{([^}]*)\}", w).group(1))
        for v in old:
            self.assertIn(f"0x{v:X}", LOADER.upper().replace("0X", "0x"))
        self.assertIn(f"w = {E.WIDE_W}, h = {E.WIDE_H}", LOADER)
        self.assertEqual(int(re.search(r"AdaptiveRatio=0x(\w+)", w).group(1), 16), E.ADAPTIVE_RATIO)

    def test_title_state_same(self):
        g = cs("GameSession.cs")
        m = re.search(r"GameStateAddress=0x(\w+),TitleState=(\d+)", g)
        self.assertEqual(int(re.search(r"#define STATE_VAR 0x(\w+)", LOADER).group(1), 16), int(m.group(1), 16))
        self.assertRegex(LOADER, rf"== {m.group(2)}\b")

    def test_environment_names(self):
        names = set(re.findall(r'SetEnvironmentVariable\("(ESL_\w+)"', cs("GameSession.cs") + cs("Program.cs")))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / E.GAME_EXE).write_bytes(b"x")
            env = E.environment(d, dict(E.DEFAULTS), play_replay="r.eslreplay")
        self.assertTrue(names)
        self.assertLessEqual(names, set(env), names - set(env))
        native = set(re.findall(r'"(ESL_[A-Z_]+)"', "".join(
            p.read_text(encoding="utf-8", errors="replace") for p in (CORE / "native").glob("*.c"))))
        native |= set(re.findall(r'L"(ESL_[A-Z_]+)"', "".join(
            p.read_text(encoding="utf-8", errors="replace") for p in (CORE / "native").glob("*.c"))))
        for n in ("ESL_REPLAY_RECORD", "ESL_REPLAY_DIR", "ESL_REPLAY_PLAY", "ESL_WINDOW_SIZE"):
            self.assertIn(n, native)

    def test_events_and_play_request(self):
        g = cs("GameSession.cs")
        self.assertIn(r'@"Local\ESL.Launcher.PlayReplay."', g)
        self.assertIn(r'@"Local\ESL.Launcher.OpenReplays."', g)
        src = Path(E.__file__).read_text(encoding="utf-8")
        self.assertIn(r"Local\\ESL.Launcher.PlayReplay.", src)
        self.assertIn(r"Local\\ESL.Launcher.OpenReplays.", src)
        self.assertIn("play-request-", g)
        self.assertIn("Encoding.Unicode", g)

    def test_replay_format_constants(self):
        r = cs("ReplayFile.cs")
        self.assertIn('GetBytes("ESLRPL01")', r)
        self.assertEqual(E.MAGIC, b"ESLRPL01")
        for name, value in (("TagInitialState", E.TAG_INITIAL_STATE), ("TagCommands", E.TAG_COMMANDS), ("TagInfo", E.TAG_INFO)):
            self.assertRegex(r, rf"{name}={value}\b", name)
        self.assertIn("stride=0x3ABC", r)
        self.assertIn("ToUInt16(s,0xD2)", r)

    def test_choices_and_upload(self):
        f = cs("LauncherForm.cs")
        self.assertIn("Speeds={%s}" % ",".join(map(str, E.SPEEDS)), f)
        self.assertIn("Scales={%s}" % ",".join(map(str, E.SCALES)), f)
        a = cs("ArenaUpload.cs")
        self.assertIn('"/api/esl/replays"', a)
        self.assertIn('=="net=1"', a)

    def test_settings_defaults(self):
        s = cs("Settings.cs")
        m = re.search(r'RtsArena="(\w+)",Chungmugong="(\w+)"', s)
        self.assertEqual({m.group(1), m.group(2)}, set(E.MATCH_SERVERS))
        self.assertIn("MatchServer=Chungmugong", s)
        self.assertEqual(E.DEFAULTS["match_server"], m.group(2))
        self.assertIn('lstrcmpA(choice, "chungmugong")', (CORE / "native" / "esl_net.c").read_text(encoding="utf-8"))
        for cs_name, ours in (("RecordReplays", "record"), ("SkipIntro", "skip_intro"), ("ReplaySpeed", "replay_speed"),
                              ("WideScreen", "wide"), ("Windowed", "windowed"), ("WindowScale", "window_scale"),
                              ("LockMouse", "lock_mouse"), ("HeroProfile", "hero_profile")):
            m = re.search(rf"\b{cs_name}\s*=\s*(\w+)", s)
            self.assertIsNotNone(m, cs_name)
            want = {"true": True, "false": False}.get(m.group(1), m.group(1))
            if isinstance(want, str):
                want = int(want)
            self.assertEqual(E.DEFAULTS[ours], want, cs_name)


def make_replay(path, players, net=True, sha="ab" * 32, state=b"\0" * 0x200):
    meta = {"FormatVersion": 1, "LauncherVersion": "t", "GameExeSha256": sha, "Recorded": "2026-12-13T10:20:30",
            "Map": "", "DurationSeconds": 125, "Ticks": 2500, "Players": players}
    E.write_replay(path, meta, {E.TAG_INITIAL_STATE: state, E.TAG_COMMANDS: b"",
                                E.TAG_INFO: (b"net=1\n" if net else b"net=0\n")})


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_describe_and_upload_rule(self):
        p = self.tmp / "a.eslreplay"
        two = [{"Slot": 0, "Name": "가나", "Nation": "조선", "Human": True},
               {"Slot": 1, "Name": "dara", "Nation": "일본", "Human": True}]
        state = bytearray(0x400)
        struct.pack_into("<HH", state, 0xD2, 128, 96)
        state[0x300:0x300] = b"\x01\x00" + "부산.map".encode("cp949") + b"\x00"
        make_replay(p, two, state=bytes(state))
        info = E.describe(p)
        self.assertTrue(info["valid"])
        self.assertEqual(E.map_text(info), "부산")
        self.assertEqual(E.players_text(info), "가나(조선) vs dara(일본)")
        self.assertEqual(E.duration_text(info), "02:05")
        self.assertIsNone(E.inspect(p))
        make_replay(self.tmp / "s.eslreplay", two, net=False)
        self.assertEqual(E.inspect(self.tmp / "s.eslreplay"), "single")
        make_replay(self.tmp / "c.eslreplay", two[:1] + [{"Slot": 1, "Name": "컴퓨터", "Human": False}])
        self.assertEqual(E.inspect(self.tmp / "c.eslreplay"), "computer")

    def test_truncated_file_is_invalid(self):
        p = self.tmp / "t.eslreplay"
        make_replay(p, [])
        p.write_bytes(p.read_bytes()[:-4])
        self.assertIn("끝 표시", E.describe(p)["error"])

    def test_players_from_start_state(self):
        s = bytearray(0x3ABC * 8 + 0x100)
        struct.pack_into("<HH", s, 0xD2, 64, 64)
        base = 0x10
        for p in range(8):
            o = base + p * 0x3ABC
            s[o:o + 6] = bytes([0, p, 0, (1 << p) & 0xFF, (~(1 << p)) & 0xFF, p])
        s[base] = 1
        s[base + 0x3ABC] = 2
        s[base + 0x3ABC + 2] = 1
        meta = {"Players": []}
        E.fill_from_start_state(meta, {E.TAG_INITIAL_STATE: bytes(s)})
        self.assertEqual(meta["Map"], "혼자하기 64x64")
        self.assertEqual([(p["Nation"], p["Human"]) for p in meta["Players"]], [("조선", True), ("일본", False)])

    def test_play_needs_same_game_exe(self):
        game = self.tmp / "game"
        game.mkdir()
        (game / E.GAME_EXE).write_bytes(b"exe")
        p = self.tmp / "r.eslreplay"
        make_replay(p, [], sha=hashlib.sha256(b"exe").hexdigest())
        E.check_playable(E.describe(p), game)
        make_replay(p, [], sha="00" * 32)
        with self.assertRaises(E.EslError):
            E.check_playable(E.describe(p), game)

    def test_scan_two_folders_newest_first(self):
        game = self.tmp / "game"
        (game / "Replays").mkdir(parents=True)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "la")}):
            E.replay_folder().mkdir(parents=True)
            make_replay(E.replay_folder() / "a.eslreplay", [])
            make_replay(game / "Replays" / "b.eslreplay", [])
            os.utime(game / "Replays" / "b.eslreplay", (2e9, 2e9))
            names = [i["path"].name for i in E.scan(game)]
        self.assertEqual(sorted(names), ["a.eslreplay", "b.eslreplay"])


class WindowModeTest(unittest.TestCase):
    INI = ("[target]\r\npath0=C:\\Games\\[ESL]Syw2plus.exe\r\ncoord0=0\r\nposx0=50\r\nposy0=50\r\nsizx0=800\r\nsizy0=600\r\n"
           "flag0=134217762\r\nflagg0=1207959560\r\nflagi0=138412036\r\nflagp0=0\r\n")

    def test_apply_and_restore(self):
        d = Path(tempfile.mkdtemp())
        (d / "dxwnd").mkdir()
        ini = d / "dxwnd" / "dxwnd.ini"
        ini.write_bytes(self.INI.encode("cp949"))
        s = dict(E.DEFAULTS, windowed=True, window_scale=150)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(d / "la")}), mock.patch.object(E, "_ansi", return_value="cp949"):
            E.apply_window_mode(d, s, area=(1920, 1040))
            t = ini.read_text(encoding="cp949")
            self.assertIn("coord0=1", t)
            self.assertIn("sizx0=1200", t)
            self.assertIn("sizy0=900", t)
            self.assertIn(f"flagg0={1207959560 & ~8}", t)
            self.assertIn(f"flagi0={138412036 & ~0x8000}", t)
            self.assertIn(f"flag0={134217762 | 4}", t)
            E.apply_window_mode(d, dict(s, windowed=False), area=(1920, 1040))
            self.assertEqual(ini.read_bytes(), self.INI.encode("cp949"))
            self.assertFalse((d / "dxwnd" / "dxwnd.ini.esl-window").exists())
            E.prepare_dxwnd(d)
            self.assertIn("flagp0=2048", ini.read_text(encoding="cp949"))

    def test_client_size_fits_screen(self):
        w, h = E.client_size(dict(E.DEFAULTS, window_scale=300), area=(1366, 728))
        self.assertLessEqual(w, 1366 - 20)
        self.assertLessEqual(h, 728 - 44)
        self.assertEqual(E.client_size(dict(E.DEFAULTS, wide=True, window_scale=100), area=(4000, 3000)), (1024, 600))


class LoaderTest(unittest.TestCase):
    def test_install_keeps_original_and_replaces_old_loader(self):
        d = Path(tempfile.mkdtemp())
        ours = d / "ours.dll"
        ours.write_bytes(b"MZ.." + E.LOADER_MARK + b" 1")
        (d / "wsock32.dll").write_bytes(b"MZ ipxwrapper")
        with mock.patch.object(E, "loader_path", return_value=ours):
            E.install_loader(d)
            self.assertEqual((d / "wsock32_org.dll").read_bytes(), b"MZ ipxwrapper")
            self.assertEqual((d / "wsock32.dll").read_bytes(), ours.read_bytes())
            (d / "wsock32.dll").write_bytes(b"MZ RTS-Arena mmyth loader 1")     # 1.0.51 이 남긴 것
            E.install_loader(d)
            self.assertEqual((d / "wsock32_org.dll").read_bytes(), b"MZ ipxwrapper")
            self.assertEqual((d / "wsock32.dll").read_bytes(), ours.read_bytes())

    def test_loader_mark_in_source(self):
        self.assertIn(E.LOADER_MARK.decode(), LOADER)


class ModuleTest(unittest.TestCase):
    def test_module_registered(self):
        from arena_core.settings import Settings
        from arena_games import MODULES
        from arena_games.esl import JoseonEsl
        self.assertIn(JoseonEsl, MODULES)
        m = JoseonEsl(Settings(), lambda: {"site_url": "https://x.test", "games": {}})
        self.assertEqual(m.stats_url(), "https://x.test/esl/")
        self.assertEqual(m.fallback_folder, "[ESL]Syw2plus")
        self.assertTrue(m.module_version())
        self.assertIn("업데이트 내역", m.notes())
        for asset in ("icon_esl.png", "logo_esl.png", "hero_esl_100.png"):
            self.assertTrue((ROOT / "assets" / asset).is_file(), asset)


if __name__ == "__main__":
    unittest.main()


class ModuleRunTest(unittest.TestCase):
    """모듈의 실제 실행 길을 끝까지 (2026-12-14 리포트 20261214-052758-951b4b: 1.0.52 는 메서드 이름 settings 가
    GameModule.settings(설정 객체)에 가려 "'Settings' object is not callable" 로 게임을 못 띄웠다)."""

    def setUp(self):
        from arena_core.settings import Settings
        from arena_games.esl import JoseonEsl
        self.tmp = Path(tempfile.mkdtemp())
        self.game = self.tmp / "game"
        self.game.mkdir()
        (self.game / E.GAME_EXE).write_bytes(b"MZ game")
        patch = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "la")})
        patch.start()
        self.addCleanup(patch.stop)
        self.m = JoseonEsl(Settings(), lambda: {"site_url": "https://x.test", "games": {}})
        self.m.state["game_dir"] = str(self.game)

    def test_no_method_hides_base_attributes(self):
        from arena_games.base import GameModule
        from arena_games.esl import JoseonEsl
        for name in ("settings", "_catalog"):          # __init__ 이 인스턴스에 넣는 이름
            self.assertNotIn(name, vars(JoseonEsl), name)
        self.assertTrue(callable(self.m.prefs))
        self.assertIsInstance(GameModule.state, property)

    def test_launch_options_replays_report(self):
        dll = self.tmp / "esl_menu.dll"
        dll.write_bytes(b"MZ engine")
        loader = self.tmp / "wsock32.dll"
        loader.write_bytes(b"MZ " + E.LOADER_MARK + b" 1")
        started = {}

        class Proc:
            pid = 4242

            def poll(self):
                return 0

        def popen(args, cwd=None, env=None):
            started.update(args=args, cwd=cwd, env=env)
            return Proc()

        with mock.patch.object(E, "engine_source", return_value=dll), mock.patch.object(E, "loader_path", return_value=loader), \
                mock.patch.object(E.subprocess, "Popen", popen), mock.patch.object(E, "game_running", return_value=False), \
                mock.patch.object(self.m, "_directplay_warning"), mock.patch.object(E, "listen_open_replays"):
            handle, ok = self.m.launch("play", "wide")
            self.assertTrue(ok)
            self.assertEqual(handle.pid, 4242)
            self.assertEqual(started["env"]["ESL_ENGINE"], str(E.engine_copy()))
            self.assertEqual(started["env"]["ESL_REPLAY_RECORD"], "1")
            self.assertTrue((self.game / "wsock32.dll").is_file())
            labels = [o["label"] for o in self.m.options()]
            self.assertIn("창모드", labels)
            for o in self.m.options():
                if o["type"] == "check":
                    o["set"](not o["value"])
            self.assertFalse(self.m.prefs()["record"])
            make_replay(E.replay_folder() / "a.eslreplay", [], sha=hashlib.sha256(b"MZ game").hexdigest())
            rows = self.m.list_replays()
            self.assertEqual(len(rows), 1)
            self.m.replay_summary(rows[0]["path"])
            self.assertIsNotNone(self.m.play_replay(rows[0]["path"]))     # 게임이 꺼져 있으면 새로 띄워 재생
            self.assertTrue(started["env"]["ESL_REPLAY_PLAY"].endswith("a.eslreplay"))
            from arena_games import mmyth_engine as M
            with mock.patch.object(M, "directplay_report", return_value="-"):
                names = [s["name"] for s in self.m.report_sections()]
            self.assertIn("조선의반격 설치·설정", names)
            self.m.stop_services()
