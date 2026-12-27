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

    def test_music_setting_is_the_launchers(self):
        g = cs("GameConfig.cs")
        for name, value in (("FileName", f'"{E.CONFIG_FILE}"'), ("Size", E.CONFIG_SIZE), ("MusicOffset", E.CONFIG_MUSIC),
                            ("PlayingOffset", E.CONFIG_PLAYING)):
            self.assertRegex(g, rf"\b{name}={re.escape(str(value))}[,;]")
        self.assertIn("GameConfig.SetMusic(gameFolder,settings.Music)", cs("Program.cs"))
        tmp = Path(tempfile.mkdtemp())
        self.assertFalse(E.set_music(tmp, True))                       # 파일 없음: 게임이 기본값으로 만든다
        (tmp / E.CONFIG_FILE).write_bytes(bytes(100))
        self.assertFalse(E.set_music(tmp, True))                       # 모르는 크기: 그대로
        self.assertEqual((tmp / E.CONFIG_FILE).read_bytes(), bytes(100))
        blank = bytearray(range(256)) + bytearray(212)
        blank[8:16] = bytes(8)
        (tmp / E.CONFIG_FILE).write_bytes(bytes(blank))
        self.assertTrue(E.set_music(tmp, True))
        got = (tmp / E.CONFIG_FILE).read_bytes()
        self.assertEqual(got[8:16], b"\x01\0\0\0\x01\0\0\0")
        self.assertEqual(got[:8] + got[16:], bytes(blank[:8] + blank[16:]))   # 나머지 설정은 그대로
        self.assertFalse(E.set_music(tmp, True))                       # 이미 같은 값이면 쓰지 않는다
        self.assertTrue(E.set_music(tmp, False))
        self.assertEqual((tmp / E.CONFIG_FILE).read_bytes()[8:16], bytes(8))

    def test_settings_defaults(self):
        s = cs("Settings.cs")
        m = re.search(r'RtsArena="(\w+)",Chungmugong="(\w+)"', s)
        self.assertEqual({m.group(1), m.group(2)}, set(E.MATCH_SERVERS))
        self.assertIn("MatchServer=Chungmugong", s)
        self.assertEqual(E.DEFAULTS["match_server"], m.group(2))
        self.assertIn('lstrcmpA(choice, "chungmugong")', (CORE / "native" / "esl_net.c").read_text(encoding="utf-8"))
        for cs_name, ours in (("RecordReplays", "record"), ("SkipIntro", "skip_intro"), ("ReplaySpeed", "replay_speed"),
                              ("WideScreen", "wide"), ("Stretch", "stretch"), ("Windowed", "windowed"), ("WindowScale", "window_scale"),
                              ("LockMouse", "lock_mouse"), ("HeroProfile", "hero_profile"), ("Music", "music")):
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
            self.assertIn("flagp0=2048", t)
            E.apply_window_mode(d, dict(s, windowed=False), area=(1920, 1040))
            self.assertEqual(ini.read_bytes(), self.INI.replace("flagp0=0", "flagp0=2048").encode("cp949"))
            self.assertFalse((d / "dxwnd" / "dxwnd.ini.esl-window").exists())
            E.prepare_dxwnd(d)
            self.assertIn("flagp0=2048", ini.read_text(encoding="cp949"))

    def test_client_size_fits_screen(self):
        w, h = E.client_size(dict(E.DEFAULTS, window_scale=300), area=(1366, 728))
        self.assertLessEqual(w, 1366 - 20)
        self.assertLessEqual(h, 728 - 44)
        self.assertEqual(E.client_size(dict(E.DEFAULTS, wide=True, window_scale=100), area=(4000, 3000)), (1024, 600))

    def test_stretch_16_9(self):
        src = cs("WindowMode.cs")
        self.assertIn("Math.Round(600*percent/900.0); return new Size(n*16,n*9)", src)
        self.assertIn('v["coord"]=3; v["sizx"]=1600; v["sizy"]=900;', src)
        for scale in E.SCALES:
            for area in ((4000, 3000), (1366, 728)):
                w, h = E.client_size(dict(E.DEFAULTS, stretch=True, window_scale=scale), area=area)
                self.assertEqual(w * 9, h * 16)
        self.assertEqual(E.client_size(dict(E.DEFAULTS, stretch=True), area=(4000, 3000)), (1600, 900))
        d = Path(tempfile.mkdtemp())
        (d / "dxwnd").mkdir()
        ini = d / "dxwnd" / "dxwnd.ini"
        ini.write_bytes(self.INI.encode("cp949"))

        def value(key):
            return int(E._find(ini.read_text(encoding="cp949"), key, "0").group(1))

        s = dict(E.DEFAULTS, stretch=True)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(d / "la")}), mock.patch.object(E, "_ansi", return_value="cp949"):
            E.apply_window_mode(d, s, area=(1920, 1040))                         # 전체 화면
            self.assertEqual((value("coord"), value("sizx"), value("sizy"), value("flagp")), (3, 1600, 900, 0))
            self.assertEqual(value("flagg") & 0x18, 0x18)
            E.apply_window_mode(d, dict(s, windowed=True), area=(1920, 1040))    # 창모드
            self.assertEqual((value("coord"), value("sizx"), value("sizy"), value("flagg") & 0x18), (1, 1600, 900, 0x10))
            E.apply_window_mode(d, dict(s, stretch=False, wide=True), area=(1920, 1040))
            self.assertEqual((value("coord"), value("sizx"), value("flagp")), (0, 800, 0x800))
            E.apply_window_mode(d, s, area=(1920, 1040))
            E.apply_window_mode(d, dict(E.DEFAULTS), area=(1920, 1040))          # 기본으로 되돌리기 (ADAPTIVERATIO 는 남아도 4:3)
            self.assertEqual(ini.read_text(encoding="cp949").replace("flagp0=2048", "flagp0=0"), self.INI.replace("\r\n", "\n"))
            self.assertFalse((d / "dxwnd" / "dxwnd.ini.esl-window").exists())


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
                mock.patch.object(E.subprocess, "Popen", popen), mock.patch.object(E, "game_held", return_value=False), \
                mock.patch.object(self.m, "_directplay_warning"), mock.patch.object(E, "listen_open_replays"):
            self.m.state["resolution"] = "stretch"
            self.assertTrue(self.m.prefs()["stretch"])
            self.assertFalse(self.m.prefs()["wide"])
            self.assertIn("stretch", dict(self.m.resolutions))
            self.m.state["resolution"] = "wide"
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
            self.assertIn("조선의반격 오류 종료 기록", names)
            self.assertIn("조선의반격 마지막 실행", names)
            # 톱니 메뉴의 선택 항목: 값이 글자(대전 서버)여도 고를 수 있다 (리포트 20261224-203426-8e1efe)
            import arena
            for o in self.m.options():
                if o["type"] != "choice":
                    continue
                selected, entries = arena.choice_entries(o)
                self.assertEqual(entries[selected][2], o["value"])
                self.assertTrue(all(isinstance(i, int) for i, _, _ in entries))
                o["set"](entries[-1][2])
            self.assertEqual(self.m.prefs()["match_server"], "rtsarena")
            self.m.stop_services()


class LaunchTraceTest(unittest.TestCase):
    """게임이 메인 메뉴 전에 끝난 까닭 (2026-12-26 사용자 리포트 '먼저 켜지 않았는데 게임이 바로 종료되었습니다')."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def trace(self, code, seconds=0.5, engine="", held=False, others=()):
        with mock.patch.object(E, "game_held", return_value=held), mock.patch.object(E, "other_games", return_value=list(others)):
            t = E.LaunchTrace(self.dir)
            t.pid = 77
            t.clock -= seconds
            t.exited(code, engine)
        return t

    def test_same_as_original(self):
        g, t = cs("GameInstance.cs"), cs("LaunchTrace.cs")
        name = bytes(ints(re.search(r"MappingName=\{([^}]*)\}", g).group(1)) + [0])
        self.assertEqual(name, E.MAPPING_NAME + b"\0")
        self.assertEqual(E.MAPPING_NAME.decode("cp949"), "조선의반격")
        want = {}
        for line in re.findall(r"^\s*(case .*?return \"[^\"]*\";)", t, re.M):
            text = re.search(r'return "([^"]*)"', line).group(1)
            want.update({int(c, 0): text for c in re.findall(r"case (0x[0-9A-Fa-f]+|\d+):", line)})
        self.assertEqual(want, E.EXIT_MEANINGS)
        self.assertIn(f"ExitMs<{E.SELF_EXIT_SECONDS * 1000}", t)

    def test_other_program_is_named(self):
        t = self.trace(0, held=True, others=[(5, "Map edit3.exe", r"C:\g\Map edit3.exe")])
        self.assertTrue(t.problem and t.self_exit)
        self.assertIn("Map edit3.exe (맵 에디터)", t.reason())
        self.assertIn("Map edit3.exe pid 5", t.text())
        self.assertIn("PC를 다시 시작", self.trace(0, held=True).reason())

    def test_core_error_and_codes(self):
        (self.dir / "ESL_error.log").write_text("pid=7 owner=8 error=old\npid=77 owner=8 error=Preflight mismatch: x\n", encoding="cp949")
        t = self.trace(238, seconds=20)
        self.assertTrue(t.problem)
        self.assertIn("Preflight mismatch: x", t.reason())
        (self.dir / "ESL_error.log").unlink()
        self.assertIn("0xC0000005 · 잘못된 메모리 접근", self.trace(0xC0000005).reason())

    def test_no_warning_when_the_user_closed_it(self):
        self.assertFalse(self.trace(0, seconds=30).problem)                 # 인트로에서 직접 닫음
        self.assertFalse(self.trace(0, seconds=300, engine="ok").problem)   # 메인 메뉴까지 왔음
        self.assertFalse(self.trace(3, seconds=300, engine="ok").problem)   # 그 뒤의 오류 종료는 crash 기록이 맡는다

    def test_other_games(self):
        rows = [(1, "[HQ]Syw2plus.exe"), (2, "Map edit3.exe"), (3, "[ESL]Syw2plus.exe"), (4, "chrome.exe")]
        found = E.other_games(3, lambda: rows, lambda pid: "")
        self.assertEqual([p for p, _, _ in found], [1, 2])
        self.assertEqual(E.game_labels(found), "[HQ]Syw2plus.exe, Map edit3.exe (맵 에디터)")

    def test_close_other_games(self):
        from arena_core.settings import Settings
        from arena_games.base import NotReady
        from arena_games.esl import JoseonEsl
        m = JoseonEsl(Settings(), lambda: {})
        ended = []
        with mock.patch.object(E, "held_after", side_effect=lambda s: not ended), mock.patch.object(E, "log"), \
                mock.patch.object(E, "other_games", return_value=[(5, "Map edit3.exe", "")]):
            with self.assertRaises(NotReady):
                m._close_other_games(ask=lambda: False, terminate=ended.append)
            self.assertEqual(ended, [])
            m._close_other_games(ask=lambda: True, terminate=ended.append)
            self.assertEqual(ended, [5])

    @unittest.skipUnless(os.name == "nt", "Windows 전용")
    def test_real_mapping(self):
        import ctypes
        k = ctypes.WinDLL("kernel32")
        k.CreateFileMappingA.restype = ctypes.c_void_p
        k.CreateFileMappingA.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_char_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        self.assertFalse(E.game_held())
        h = k.CreateFileMappingA(ctypes.c_void_p(-1), None, 4, 0, 0x400, E.MAPPING_NAME)
        self.assertTrue(E.game_held())
        self.assertTrue(E.held_after(0.2))
        k.CloseHandle(h)
        self.assertFalse(E.game_held())
        self.assertTrue(E.compat_settings())


class SyncTest(unittest.TestCase):
    """대전 동기 확인 기록 (2026-12-25 사용자 지시 — 런처 사용자·미사용자, 해상도가 달라도 동기가 유지되는지 나중에 확인)."""
    LOG = ("2026-12-25 01:00:00 pid=100 sync: network battle, screen 1024x600\n"
           "2026-12-25 01:05:00 pid=100 sync: OUT OF SYNC with player slot 3 at tick 4210 (screen 1024x600)\n"
           "2026-12-25 01:09:00 pid=200 sync: battle over at tick 9000 - in sync (8990 checks, 1 other players, screen 800x600)\n"
           "2026-12-25 01:09:00 pid=200 replay: saved 9000 ticks, 40 commands (battle over)\n")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.log = self.tmp / "menu-hook.log"
        self.log.write_text(self.LOG, encoding="cp949")

    def test_lines(self):
        self.assertEqual(len(E.sync_lines(None, self.log)), 3)
        self.assertIn("slot 3 at tick 4210", E.sync_lost(E.sync_lines(100, self.log)))
        self.assertEqual(E.sync_lost(E.sync_lines(200, self.log)), "")
        self.assertEqual(E.crash_lines(100, self.log), [])

    def _replay(self, name, info):
        path = self.tmp / name
        E.write_replay(path, {"FormatVersion": 1, "Players": []}, {E.TAG_INITIAL_STATE: b"s", E.TAG_INFO: info.encode()})
        return path

    def test_replay_info(self):
        ok = self._replay("a.eslreplay", "engine=2\nnet=1\nend=battle over\nscreen=1024x600\nsync=ok\nsyncChecks=120\nsyncPlayers=1\n")
        lost = self._replay("b.eslreplay", "net=1\nscreen=800x600\nsync=lost\nsyncChecks=90\nsyncLostTick=4210\nsyncLostSlot=3\n")
        old = self._replay("c.eslreplay", "net=1\nend=battle over\n")
        single = self._replay("d.eslreplay", "net=0\n")
        self.assertEqual(E.replay_info(ok)["screen"], "1024x600")
        self.assertIn("1024x600 · 동기 유지 (검사 120번", E.sync_text(E.replay_info(ok)))
        self.assertIn("800x600 · 동기 어긋남 — 4210틱부터 (자리 3", E.sync_text(E.replay_info(lost)))
        self.assertIn("동기 기록 없음", E.sync_text(E.replay_info(old)))
        self.assertEqual(E.sync_text(E.replay_info(single)), "")
        self.assertEqual(E.replay_info(self.tmp / "none"), {})

    def test_native_source_writes_what_we_read(self):
        """게임 안 DLL 소스가 우리가 읽는 줄·키를 쓴다 (원본이 바뀌면 여기서 걸린다)."""
        src = (CORE / "native" / "esl_replay.c").read_text(encoding="utf-8")
        for needle in ('"sync: OUT OF SYNC with player slot', "screen=%lux%lu\\nsync=%s\\nsyncChecks=%lu\\nsyncPlayers=%lu\\n"
                       "syncLostTick=%lu\\nsyncLostSlot=%lu", '"lost":"ok"', "0x0043B410u"):
            self.assertIn(needle, src)
        self.assertIn(E.SYNC_LOST, src)


class CrashTest(unittest.TestCase):
    """게임이 오류로 꺼졌을 때 (리포트 20261220-135534-eaa2fc: 로그에 'game closed' 뿐이라 위치를 알 수 없었다)."""
    LOG = ("2026-12-25 01:00:00 pid=100 replay: recording from tick 1 (single, save 10 bytes, 50 ms/tick, map x)\n"
           "2026-12-25 01:30:00 pid=100 crash: unhandled exception C0000005 at [ESL]Syw2plus.exe+0x664F2 reading 00000010, "
           "thread 5, tick 36027, state 3, screen 1024x600\n"
           "2026-12-25 01:30:00 pid=100 crash: eax=00000000 ebx=1 ecx=2 edx=3 esi=4 edi=5 ebp=6 esp=7\n"
           "2026-12-25 01:31:00 pid=200 replay: saved 300 ticks, 2 commands (game closed)\n")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.log = self.tmp / "menu-hook.log"
        self.log.write_text(self.LOG, encoding="cp949")

    def test_lines_of_one_game(self):
        lines = E.crash_lines(100, self.log)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("unhandled exception C0000005"))
        self.assertEqual(E.crash_lines(200, self.log), [])              # 정상 종료
        self.assertEqual(E.crash_lines(100, self.tmp / "none.log"), [])
        self.assertEqual(len(E.crash_lines(None, self.log)), 2)
        self.assertIn("pid=100", E.crash_lines(None, self.log)[0])

    def test_summary(self):
        text = E.crash_summary(E.crash_lines(100, self.log))
        self.assertIn("[ESL]Syw2plus.exe+0x664F2 reading 00000010", text)
        self.assertNotIn("thread", text)
        self.assertEqual(E.crash_summary([]), "")

    def test_files(self):
        game = self.tmp / "game"
        (game / "CrashDumps").mkdir(parents=True)
        (game / "CrashDumps" / "a.dmp").write_bytes(b"x")
        (game / "ESL_error.log").write_text("native_exception=1", encoding="cp949")
        (game / "syw2x.ini").write_text("x")
        local = self.tmp / "la"
        (local / "ESL" / "crash").mkdir(parents=True)
        (local / "ESL" / "crash" / "start-20261225-010000-tick1.sav").write_bytes(b"save")
        (local / "CrashDumps").mkdir()
        (local / "CrashDumps" / "[ESL]Syw2plus.exe.1.dmp").write_bytes(b"d")
        (local / "CrashDumps" / "other.exe.2.dmp").write_bytes(b"d")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local)}):
            names = sorted(f.name for f, _, _ in E.crash_files(game))
        self.assertEqual(names, ["ESL_error.log", "[ESL]Syw2plus.exe.1.dmp", "a.dmp", "start-20261225-010000-tick1.sav"])

    def test_engine_writes_the_record(self):
        """원본 게임 안 DLL: 치명적 예외를 기억하고, 처리되지 않으면 위치를 적은 뒤 앞의 필터로 넘긴다."""
        c = (CORE / "native" / "esl_crash.c").read_text(encoding="utf-8")
        for needle in ("AddVectoredExceptionHandler(0,firstChance)", "previous=SetUnhandledExceptionFilter(unhandled)",
                       "return previous?previous(e):EXCEPTION_CONTINUE_SEARCH", 'logLine("crash: %s %08lX at %s%s',
                       "replayOnCrash();"):
            self.assertIn(needle, c)
        menu = (CORE / "native" / "esl_menu.c").read_text(encoding="utf-8")
        self.assertIn("crashInstall(); install();", menu)
        self.assertIn("crashOnExit(); replayShutdown();", menu)
        self.assertIn('"%~dp0esl_crash.c"', (CORE / "native" / "build.cmd").read_text(encoding="utf-8"))
        hero = (CORE / "native" / "esl_hero.c").read_text(encoding="utf-8")
        self.assertIn("frame>=(int)PACK_FRAMES||!pack[0xBF0/4]", hero)   # 그림이 없는 장수 → 그리지 않음
        self.assertIn('" pid="+pid+" crash: "', (CORE / "src" / "CrashNotice.cs").read_text(encoding="utf-8-sig"))
        self.assertEqual(E.CRASH_MARK, " crash: ")


def _zig() -> bool:
    try:
        import ziglang  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(os.name == "nt" and _zig() and (ROOT / "arena_games" / "esl_bin" / "esl_menu.dll").is_file(),
                     "Windows + zig + 빌드한 esl_menu.dll: 실제 DLL 의 오류 종료 기록")
class CrashRecordTest(unittest.TestCase):
    """실제 esl_menu.dll 을 시험 프로그램에 올리고 일부러 멈춘다 (게임이 아니라서 메뉴·리플레이 훅은 설치되지 않는다)."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        cls.dir = Path(tempfile.mkdtemp())
        cls.exe = cls.dir / "crashtest.exe"
        subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", "-O1", "-o", str(cls.exe),
                        str(ROOT / "tests" / "esl_crashtest.c")], check=True, capture_output=True)

    def crash(self, mode):
        import subprocess
        local = Path(tempfile.mkdtemp())
        (local / "ESL").mkdir()
        env = dict(os.environ, LOCALAPPDATA=str(local), ESL_NET_SERVER="chungmugong")
        done = subprocess.run([str(self.exe), str(ROOT / "arena_games" / "esl_bin" / "esl_menu.dll"), mode],
                              env=env, timeout=60, capture_output=True)
        log = local / "ESL" / "menu-hook.log"
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local)}):
            return done, E.crash_lines(done_pid(log)), (log.read_text(encoding="cp949", errors="replace") if log.is_file() else "")

    def test_unhandled_exception_is_recorded(self):
        done, lines, text = self.crash("null")
        self.assertNotIn(done.returncode, (0, 1, 2), text)
        self.assertTrue(lines, text)
        self.assertRegex(lines[0], r"^unhandled exception C0000005 at crashtest\.exe\+0x[0-9A-F]+ writing 00000000, thread \d+")
        self.assertTrue(any(x.startswith("eax=") for x in lines), text)
        self.assertIn("crashtest.exe+0x", E.crash_summary(lines))

    def test_exception_swallowed_by_a_later_filter_is_recorded_at_exit(self):
        done, lines, text = self.crash("exit")
        self.assertEqual(done.returncode, 3, text)
        self.assertTrue(lines and lines[0].startswith("exception shortly before the game closed C0000005 at crashtest.exe+0x"), text)


def done_pid(log):
    """시험 프로그램이 남긴 로그의 pid (줄마다 'pid=N')."""
    try:
        m = re.search(r" pid=(\d+) ", Path(log).read_text(encoding="cp949", errors="replace"))
    except OSError:
        return 0
    return int(m.group(1)) if m else 0
