"""삼국통일: 복사본 무수정, 이식 계약(원본 C# 글에서 확인 — 원본이 바뀌면 실패), 화면 설정·맵 내려받기, 패치 도우미, 모듈 실행 길.

SAMGUK_GAME_EXE=<원본 SamKook.exe> 를 주면 패치 도우미(원본 C# 을 컴파일한 것)로 실제 패치를 적용해 본다."""
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from arena_games import samguk_engine as E  # noqa: E402
import build_samguk_patcher as B  # noqa: E402
import sync_samguk  # noqa: E402

CORE = ROOT / "arena_games" / "samguk_core"
SRC = CORE / "src"
GAME_EXE = os.environ.get("SAMGUK_GAME_EXE", "")
CAN_RUN_PATCHER = os.name == "nt" or bool(shutil.which("mono") and shutil.which("mcs"))


def original(name) -> str:
    return (SRC / name).read_text(encoding="utf-8-sig")


class CopyTest(unittest.TestCase):
    def test_copy_is_untouched(self):
        info = json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
        self.assertTrue(info["launcher_version"])
        for rel, digest in info["files"].items():
            self.assertEqual(hashlib.sha256((CORE / rel).read_bytes()).hexdigest(), digest,
                             f"samguk_core/{rel} 는 직접 고치지 않는다 (tools/sync_samguk.py)")

    def test_ports_are_up_to_date(self):
        self.assertEqual(sync_samguk.stale_ports(), [],
                         "원본이 바뀌었다 → samguk_engine.py·samguk.py·samguk_server.py 를 맞추고 sync_samguk.py --mark-ported")

    def test_version_only_change_keeps_the_port_hash(self):
        a = b'const string LauncherVersion = "1.14.4"; // v1.14.4\r\n'
        self.assertEqual(sync_samguk.port_hash(a), sync_samguk.port_hash(a.replace(b"1.14.4", b"1.15.0").replace(b"\r\n", b"\n")))
        self.assertNotEqual(sync_samguk.port_hash(a), sync_samguk.port_hash(a.replace(b"const", b"static")))


class ContractTest(unittest.TestCase):
    """손으로 옮긴 것이 원본과 같은가."""

    def test_patch_order_is_the_launchers(self):
        """도우미 Main.cs 의 패치 순서 = 원본 StartGame 의 순서 (같은 줄이 같은 차례로)."""
        main = (ROOT / "arena_games" / "samguk_patcher" / "Main.cs").read_text(encoding="utf-8")
        body = main[main.index("var data=QueuePatch.ApplyAddress"):main.index("File.WriteAllText(result,\"OK")]
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        self.assertEqual(len(lines), 10)
        launcher = re.sub(r"\s+", "", original("SamKookLauncher.cs")).replace(".Checked", "")   # 원본은 확인란 값을 바로 쓴다
        start = launcher.index("voidStartGame(")
        at = start
        for line in lines:
            found = launcher.find(re.sub(r"\s+", "", line), at)
            self.assertGreater(found, 0, f"원본 StartGame 에 없는 줄(또는 순서가 다름): {line}")
            at = found
        # 그 사이에 원본이 부르는 다른 패치가 없어야 한다 (Profile 은 기록용 글)
        between = launcher[launcher.index("vardata=QueuePatch.ApplyAddress", start):at]
        calls = [c for c in re.findall(r"(\w+Patch)\.(\w+)\(", between) if c[1] != "Profile"]
        mine = [c for c in re.findall(r"(\w+Patch)\.(\w+)\(", re.sub(r"\s+", "", body)) if c[1] != "Profile"]
        self.assertEqual(calls, mine)
        self.assertEqual(len(mine), 9)

    def test_helper_compiles_every_patch_source_of_the_original_build(self):
        build = original("build.ps1").splitlines()
        line = next(x for x in build if "SamKookLauncher.exe" in x and "/target:winexe" in x)
        self.assertEqual(sorted(re.findall(r"\\(\w+Patch\.cs)\"", line)), [p.name for p in B.sources()])
        self.assertEqual(sorted(re.findall(r"\\([\w.]+\.manifest),", line)), [p.name for p in B.manifests()])

    def test_defaults_are_the_launchers(self):
        text = original("SamKookLauncher.cs")
        files = {"wide": "wide-screen.txt", "reduce_spin": "reduce-spin.txt", "low_latency": "low-latency.txt",
                 "select36": "selection-36.txt", "right_rally": "right-rally.txt", "timer": "game-timer.txt",
                 "rice_rally": "rice-rally.txt", "observer": "observer-mode.txt"}
        for key, name in files.items():
            m = re.search(r'LoadSetting\("%s","(true|false)"\)' % re.escape(name), text)
            self.assertIsNotNone(m, name)
            self.assertEqual(E.DEFAULTS[key], m.group(1) == "true", key)
        self.assertIn('LoadSetting("display-mode.txt","0")', text)                     # 원본 기본 = 원본 전체화면
        self.assertEqual((E.DEFAULT_DISPLAY, E.DEFAULTS["display"]), (1, 1))            # 통합런처 기본 = 창모드 (원본 전체화면이 안 뜨는 PC)
        from arena_games.samguk import Samguk
        self.assertEqual(Samguk.default_resolution, "1")
        self.assertEqual(E.settings({})["display"], 1)
        self.assertEqual(E.settings({"display": "0"})["display"], 0)                    # 고르면 원본 전체화면도 된다
        self.assertEqual(E.settings({"display": "x"})["display"], 1)
        self.assertIn('new object[]{"' + '","'.join(label for _, label in E.DISPLAY_MODES) + '"}', text)
        self.assertEqual(set(files) | {"display"}, set(E.DEFAULTS))
        self.assertEqual({key for key, _ in E.PATCH_FLAGS}, set(files) - {"wide"})
        # 동기화 프로필에 들어가는 설정
        self.assertIn("SyncSafetyPatch.Apply(data,syncLog,lowLatency.Checked,extendedSelection.Checked,riceRally.Checked,"
                      "observerMode.Checked)", text)
        self.assertEqual(E.SYNC_SETTINGS, ("low_latency", "select36", "rice_rally", "observer"))

    def test_runtime_layout_and_port(self):
        text = original("SamKookLauncher.cs")
        self.assertIn('"runtime",displayMode.SelectedIndex==0?"original":"display"', text)
        self.assertIn(f'Path.Combine(runtime, "{E.PATCHED_EXE}")', text)
        self.assertIn('new ProcessStartInfo { FileName=patched,WorkingDirectory=Path.GetDirectoryName(source),UseShellExecute=false }', text)
        self.assertIn(f"int listenPort={E.LOBBY_PORT}", text)
        self.assertIn(E.GAME_SHA256.upper(), original("QueuePatch.cs"))

    def test_display_settings_are_the_launchers(self):
        text = original("GameOptions.cs")
        self.assertIn(f'DdrawHash="{E.DDRAW_SHA256.upper()}"', text)
        self.assertEqual(E.sha256_file(CORE / "cnc-ddraw" / "ddraw.dll"), E.DDRAW_SHA256)
        # 원본 Config 의 글 조각을 이어 붙인 것과 같다
        pieces = re.findall(r'"((?:[^"\\]|\\.)*)"', text[text.index("return \"[ddraw]"):text.index("public static void Prepare")])
        tail = pieces[-1].encode().decode("unicode_escape")
        for mode, wide in ((1, True), (2, False)):
            mine = E.ddraw_config(mode, wide, 1280, 720)
            self.assertTrue(mine.endswith(tail))
            self.assertEqual(mine, "[ddraw]\r\nwidth=1280\r\nheight=720\r\nwindowed=true\r\nfullscreen="
                             + ("true" if mode == 2 else "false") + "\r\nmaintas=true\r\naspect_ratio="
                             + ("16:9" if wide else "4:3") + tail)
        with self.assertRaises(E.SamgukError):
            E.ddraw_config(0, True, 1280, 720)

    def test_window_size_rule(self):
        self.assertIn("int h=Math.Min(720,Math.Max(240,area.Height-100));int w=(int)(h*ratio);", original("SamKookLauncher.cs"))
        self.assertEqual(E.window_size((1920, 1040), True), (1280, 720))
        self.assertEqual(E.window_size((1920, 1040), False), (960, 720))
        self.assertEqual(E.window_size((1366, 728), True), (1116, 628))
        self.assertEqual(E.window_size((800, 600), True), (760, 427))

    def test_map_rules_are_the_launchers(self):
        text = original("MapDownloads.cs")
        self.assertIn(f'const string Root="{E.MAP_ROOT}"', text)
        for needle in ("size<9 || size>4*1024*1024", "list.Count>=128 || total>64*1024*1024", "name.Length>160",
                       'data[0]!=\'P\' || data[1]!=\'3\' || data[2]!=\'2\' || data[3]!=\'M\'',
                       "w<16 || h<16 || w>512 || h>512 || data.Length<9+w*h*2", '".samkook-map-"'):
            self.assertIn(needle, text)


def skm(seed=1) -> bytes:
    return b"P32M\0" + struct.pack("<HH", 16, 16) + bytes([seed]) * (16 * 16 * 2)


class MapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.game = self.tmp / "game"
        self.game.mkdir()
        (self.game / E.GAME_EXE).write_bytes(b"MZ")
        patch = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "la")})
        patch.start()
        self.addCleanup(patch.stop)
        self.maps = {"a.skm": skm(1), "(N4) 요새.skm": skm(2)}
        self.catalog = "# 목록\n" + "".join(
            f"{name}\t{name if name != 'a.skm' else '(2) 가나.skm'}\t{hashlib.sha256(data).hexdigest()}\t{len(data)}\n"
            for name, data in self.maps.items())

    def fetch(self, url, maximum):
        if "catalog.tsv" in url:
            return self.catalog.encode("utf-8")
        from urllib.parse import unquote
        return self.maps[unquote(url.rsplit("/", 1)[1])]

    def test_bundled_catalog_is_valid(self):
        entries = E.parse_catalog((CORE / "maps" / "catalog.tsv").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(entries), 1)

    def test_install_then_keep(self):
        text = E.install_maps(self.game, self.fetch)
        self.assertIn("설치·확인 2개 / 보류 0개", text)
        self.assertEqual((self.game / "Mission" / "(2) 가나.skm").read_bytes(), self.maps["a.skm"])
        self.assertEqual(sorted(p.name for p in (self.game / "Mission").iterdir()), ["(2) 가나.skm", "(N4) 요새.skm"])
        self.assertIn("맵 설치 확인", E.install_maps(self.game, self.fetch))        # 다시 받지 않는다

    def test_existing_other_map_is_not_overwritten(self):
        (self.game / "Mission").mkdir()
        (self.game / "Mission" / "(N4) 요새.skm").write_bytes(b"mine")
        text = E.install_maps(self.game, self.fetch)
        self.assertIn("보류 1개", text)
        self.assertEqual((self.game / "Mission" / "(N4) 요새.skm").read_bytes(), b"mine")

    def test_wrong_content_is_refused(self):
        self.maps["a.skm"] = skm(9)                                                  # 목록의 해시와 다름
        text = E.install_maps(self.game, self.fetch)
        self.assertIn("보류 1개", text)
        self.assertFalse((self.game / "Mission" / "(2) 가나.skm").exists())
        self.assertEqual([p.name for p in (self.game / "Mission").iterdir()], ["(N4) 요새.skm"])   # 임시 파일도 남지 않는다

    def test_bad_catalogs(self):
        good = hashlib.sha256(b"x").hexdigest()
        for bad in (f"../a.skm\ta.skm\t{good}\t100\n", f"a.skm\tsub/a.skm\t{good}\t100\n", f"a.skm\ta.exe\t{good}\t100\n",
                    f"a.skm\tCON.skm\t{good}\t100\n", f"a.skm\ta.skm\t{good.upper()}\t100\n", f"a.skm\ta.skm\t{good}\t5\n",
                    f"a.skm\ta.skm\t{good}\t100\nb.skm\tA.SKM\t{good}\t100\n", "", "# 비어 있음\n"):
            with self.assertRaises(E.SamgukError, msg=bad):
                E.parse_catalog(bad)

    def test_catalog_falls_back_to_the_bundled_one(self):
        def offline(url, maximum):
            raise OSError("offline")
        text = E.install_maps(self.game, offline)
        self.assertIn("보류", text)                                                    # 목록은 읽었고 맵만 못 받음


@unittest.skipUnless(CAN_RUN_PATCHER, "csc(Windows) 또는 mono·mcs 가 필요")
class PatcherTest(unittest.TestCase):
    """원본 C# 패치 소스를 컴파일한 도우미."""

    @classmethod
    def setUpClass(cls):
        cls.tool = Path(tempfile.mkdtemp()) / "samguk-patch.exe"
        B.build(cls.tool)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for target, value in ((E, "patcher"),):
            patch = mock.patch.object(target, value, return_value=self.tool)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "la")})
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_sync_record_means_no_report(self):
        self.assertIsNone(E.read_report(self.tmp / "none.bin"))
        broken = self.tmp / "broken.bin"
        broken.write_bytes(b"\0" * 10)
        with self.assertRaises(E.SamgukError):
            E.read_report(broken)

    def test_sync_record_is_read(self):
        record = bytearray(256)
        struct.pack_into("<IIII", record, 0, 0x314E5953, 3, 5, 12027)          # 'SYN1', 형식 3, 원인 5 = 상태 지문 불일치
        struct.pack_into("<I", record, 60, 2)
        path = self.tmp / "sync-x.bin"
        path.write_bytes(record)
        text = E.read_report(path)
        self.assertIn("게임 상태 지문 불일치", text)
        self.assertIn("유닛·건물 핵심 상태", text)
        self.assertIn("frame=12027", text)

    def test_other_game_file_is_refused(self):
        other = self.tmp / "SamKook.exe"
        other.write_bytes(b"MZ" + bytes(4096))
        with self.assertRaises(E.SamgukError) as ctx:
            E.patch(other, self.tmp / "out.exe", "1.2.3.4", self.tmp / "s.bin", E.DEFAULTS)
        self.assertIn("지원하지 않는 게임 버전", str(ctx.exception))
        self.assertFalse((self.tmp / "out.exe").exists())

    @unittest.skipUnless(GAME_EXE, "SAMGUK_GAME_EXE 없음")
    def test_real_game_is_patched(self):
        import pefile
        self.assertEqual(E.sha256_file(GAME_EXE), E.GAME_SHA256)
        game = self.tmp / "game"
        game.mkdir()
        shutil.copy(GAME_EXE, game / E.GAME_EXE)
        made = {}
        for name, s in (("default", dict(E.DEFAULTS)),
                        ("all", {**E.DEFAULTS, "select36": True, "observer": True, "display": 1}),
                        ("none", {**{k: False for k in E.DEFAULTS}, "display": 2})):
            exe, sync_log, profile = E.prepare(game, E.settings(s), "112.159.73.235", (1920, 1040))
            data = exe.read_bytes()
            made[name] = hashlib.sha256(data).hexdigest()
            pe = pefile.PE(data=data, fast_load=True)
            self.assertEqual(pe.sections[-1].Name.rstrip(b"\0"), b".fnfix")
            self.assertIn(b"112.159.73.235\0", data)
            self.assertIn(str(sync_log).encode("utf-16-le"), data)                  # 동기화 기록 경로가 실행 파일에 들어간다
            for key, word in (("low_latency", "latency"), ("select36", "selection36"), ("rice_rally", "rice"), ("observer", "observer2")):
                self.assertIn(f"{word}={bool(s[key])}", profile)
            self.assertEqual(data[0x5F670:0x5F680], hashlib.sha256(profile.encode()).digest()[:16])
            runtime = exe.parent
            self.assertEqual(runtime.name, "original" if s["display"] == 0 else "display")
            self.assertEqual((runtime / "ddraw.dll").is_file(), s["display"] != 0)
            if s["display"]:
                self.assertIn("aspect_ratio=" + ("16:9" if s["wide"] else "4:3"), (runtime / "ddraw.ini").read_text())
        self.assertEqual(len(set(made.values())), 3)
        self.assertEqual(E.sha256_file(game / E.GAME_EXE), E.GAME_SHA256)            # 원본은 그대로


class RelayLoaderTest(unittest.TestCase):
    """경기 중계 불러오기 DLL (arena_games/samguk_p2p — 패치한 실행 파일 옆의 wsock32.dll)."""

    @classmethod
    def setUpClass(cls):
        cls.folder = ROOT / "arena_games" / "samguk_p2p"
        try:
            import ziglang  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("ziglang 없음")
        if not (cls.folder / "wsock32.dll").is_file() or not (cls.folder / "test" / "host.exe").is_file():
            import subprocess
            subprocess.run([sys.executable, str(cls.folder / "build.py")], check=True, capture_output=True)

    def test_exports_are_what_the_game_imports(self):
        """SamKook.exe 가 WSOCK32.dll 에서 가져오는 14개 — 이름과 순서 번호가 Windows 것과 같아야 한다."""
        import pefile
        pe = pefile.PE(str(self.folder / "wsock32.dll"))
        mine = {s.ordinal: s.name.decode() for s in pe.DIRECTORY_ENTRY_EXPORT.symbols}
        self.assertEqual(mine, {3: "closesocket", 4: "connect", 9: "htons", 10: "inet_addr", 11: "inet_ntoa", 16: "recv",
                                19: "send", 22: "shutdown", 23: "socket", 57: "gethostname", 101: "WSAAsyncSelect",
                                111: "WSAGetLastError", 115: "WSAStartup", 116: "WSACleanup"})
        self.assertEqual(pe.FILE_HEADER.Machine, 0x14C)                              # 32비트 (게임과 같아야 한다)
        self.assertIn(E.LOADER_MARK, (self.folder / "wsock32.dll").read_bytes())
        if GAME_EXE:
            game = pefile.PE(GAME_EXE)
            wanted = {i.ordinal or i.name.decode() for e in game.DIRECTORY_ENTRY_IMPORT if e.dll.lower() == b"wsock32.dll"
                      for i in e.imports}
            self.assertTrue(wanted <= set(mine) | set(mine.values()), wanted)

    def test_relay_code_is_the_shared_one(self):
        source = (self.folder / "loader.c").read_text(encoding="utf-8")
        self.assertIn('#include "../mmyth_p2p/mmp2p.c"', source)                     # 천년의신화와 같은 중계 코드
        for name in ("SAMGUK_RELAY_SERVER", "SAMGUK_RELAY_PORT", "SAMGUK_RELAY_DIR"):
            self.assertIn(name, source)

    @unittest.skipUnless(os.name == "nt", "Windows 에서만 실행")
    def test_loader_forwards_winsock_and_starts_the_relay(self):
        import subprocess
        tmp = Path(tempfile.mkdtemp())
        shutil.copy(self.folder / "wsock32.dll", tmp / "wsock32.dll")
        shutil.copy(self.folder / "test" / "host.exe", tmp / "host.exe")
        out = tmp / "relay"
        out.mkdir()
        env = {**os.environ, "SAMGUK_RELAY_SERVER": "127.0.0.1", "SAMGUK_RELAY_PORT": "9", "SAMGUK_RELAY_NOW": "1",
               "SAMGUK_RELAY_DIR": str(out) + os.sep}
        self.assertEqual(subprocess.run([str(tmp / "host.exe")], env=env, timeout=60).returncode, 0)
        result = (out / "relay.txt").read_text()
        # 빌드 서버에는 Windows 기능 DirectPlay 가 없을 수 있다 → NODP (없는 DLL 을 부르지 않고 그만둠),
        # 파일은 있는데 기능이 꺼져 올라오지 않으면 FAIL (중계를 시작하려다 그만둠 — 게임은 그대로 돈다)
        self.assertIn(result, ("OK", "NODP", "FAIL"))
        if result != "NODP":
            self.assertIn("mmp2p 시작".encode("utf-8"), (out / "mmp2p.log").read_bytes())
        # 변수가 없으면 아무것도 하지 않는다
        (out / "relay.txt").unlink()
        quiet = {k: v for k, v in os.environ.items() if not k.startswith("SAMGUK_RELAY_")}
        self.assertEqual(subprocess.run([str(tmp / "host.exe")], env=quiet, timeout=60).returncode, 0)
        self.assertFalse((out / "relay.txt").exists())


class ModuleRunTest(unittest.TestCase):
    """모듈의 실제 실행 길 (새 모듈 메서드 이름이 GameModule 의 인스턴스 속성과 겹치지 않게 — 조선의반격 1.0.52 의 실수)."""

    def setUp(self):
        from arena_core.settings import Settings
        from arena_games.samguk import Samguk
        self.tmp = Path(tempfile.mkdtemp())
        self.game = self.tmp / "game"
        self.game.mkdir()
        (self.game / E.GAME_EXE).write_bytes(b"MZ game")
        patch = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "la")})
        patch.start()
        self.addCleanup(patch.stop)
        self.m = Samguk(Settings(), lambda: {"site_url": "https://x.test", "games": {
            "samguk": {"server_host": "", "server_ip": "112.159.73.235"}}})
        self.m.state["game_dir"] = str(self.game)
        patch = mock.patch.object(Samguk, "_install_info")                           # 이 PC 의 레지스트리는 건드리지 않는다
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(E, "QUICK_EXIT_SECONDS", 0)                        # 시험의 가짜 게임은 바로 끝난다
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_method_hides_base_attributes(self):
        from arena_games.samguk import Samguk
        for name in ("settings", "_catalog"):
            self.assertNotIn(name, vars(Samguk), name)
        self.assertTrue(self.m.stats_url().endswith("/samguk/"))                       # 전적은 리플레이로 만든다 (1.0.68)

    def test_options_and_choice_values(self):
        items = self.m.options()
        self.assertEqual({it["type"] for it in items}, {"check", "choice", "action"})
        checks = [it for it in items if it["type"] == "check"]
        self.assertEqual(len(checks), 9)                                               # 원본의 확인란 8 + 경기 자동 기록
        for it in checks:                                                              # 확인란을 바꾸면 설정이 바뀐다
            it["set"](not it["value"])
        s = self.m.prefs()
        self.assertEqual({k: s[k] for k in E.DEFAULTS if k != "display"},
                         {k: not v for k, v in E.DEFAULTS.items() if k != "display"})
        # 직접 입력한 IP 가 없으면 '직접 입력' 을 골라도 공용 서버
        self.m.state["server_mode"] = "custom"
        self.assertEqual((self.m.server_mode(), self.m.game_address()), ("public", "112.159.73.235"))
        # 공용 서버: 기본 = 서버 중계 (포트를 열지 않는다), 직접 연결을 고르면 포트를 연다
        self.assertEqual((self.m.link(), self.m.relay(), self.m.p2p_ports), ("relay", ("112.159.73.235", E.RELAY_PORT), []))
        self.m.state["link"] = "direct"
        self.assertEqual((self.m.link(), self.m.relay()), ("direct", None))
        self.assertTrue(self.m.p2p_ports)
        self.m.state["link"] = "relay"
        self.m.state["custom_ip"] = "26.1.2.3"                                         # 친구 PC·VPN: 늘 직접, 포트도 열지 않는다
        self.assertEqual((self.m.server_mode(), self.m.game_address()), ("custom", "26.1.2.3"))
        self.assertEqual((self.m.link(), self.m.relay(), self.m.p2p_ports), ("direct", None, []))

    def test_launch_and_report(self):
        started = {}

        class Proc:
            pid = 4242
            returncode = 0

            def poll(self):
                return 0

        def popen(args, cwd=None, env=None):
            started.update(args=args, cwd=cwd, env=env)
            return Proc()

        loader = self.tmp / "wsock32.dll"
        loader.write_bytes(b"MZ " + E.LOADER_MARK + b" 1")

        def fake_patch(source, dest, address, sync_log, s):
            started.update(address=address, flags=E.patch_flags(s), source=source)
            Path(dest).write_bytes(b"MZ patched")
            return "sync-safety-test"

        with mock.patch.object(E, "check_game", return_value=self.game / E.GAME_EXE), mock.patch.object(E, "patch", fake_patch), \
                mock.patch.object(E.subprocess, "Popen", popen), mock.patch.object(E, "game_running", return_value=[]), \
                mock.patch.object(E, "read_report", return_value=None), mock.patch.object(self.m, "_directplay_warning"), \
                mock.patch.object(self.m, "_maps_in_background"), mock.patch.object(E, "work_area", return_value=(1920, 1040)), \
                mock.patch.object(E, "relay_loader", return_value=loader):
            handle, direct = self.m.launch("play", "1")
            runtime = Path(started["args"][0]).parent
            # 서버 중계: 불러오기 DLL 이 실행 파일 옆에 놓이고 게임에 중계 주소가 간다 (게임 폴더는 그대로)
            self.assertEqual((runtime / "wsock32.dll").read_bytes(), loader.read_bytes())
            self.assertEqual((started["env"]["SAMGUK_RELAY_SERVER"], started["env"]["SAMGUK_RELAY_PORT"]),
                             ("112.159.73.235", str(E.RELAY_PORT)))
            self.assertTrue(started["env"]["SAMGUK_RELAY_DIR"].endswith(os.sep))
            self.assertEqual(sorted(p.name for p in self.game.iterdir()), [E.GAME_EXE])
            # 직접 연결로 바꾸면 중계 주소를 넘기지 않는다 (DLL 은 리플레이 기록 때문에 그대로 — 변수가 없으면 중계는 하지 않는다)
            self.m.state["link"] = "direct"
            self.m.launch("play", "1")
            self.assertTrue((runtime / "wsock32.dll").is_file())
            self.assertNotIn("SAMGUK_RELAY_SERVER", started["env"])
            self.assertIn("SAMGUK_REPLAY_DIR", started["env"])
            self.m.state["link"] = "relay"
        self.assertTrue(direct)
        self.assertEqual(handle.poll(), 0)
        self.assertEqual(started["address"], "112.159.73.235")
        self.assertEqual(started["flags"], "spin,latency,rally,timer,rice")
        self.assertEqual(Path(started["args"][0]).name, E.PATCHED_EXE)
        self.assertEqual(Path(started["args"][0]).parent.name, "display")
        self.assertEqual(Path(started["cwd"]).resolve(), self.game.resolve())          # 작업 폴더 = 게임 폴더
        # 게임 폴더의 DLL(_INMM.dll)을 찾게: 설치형 런처의 DLL 폴더 설정이 자식에게 물려져 작업 폴더를 찾는 길에서 뺀다 (v1.0.58 0xC0000135)
        self.assertEqual(Path(started["env"]["PATH"].split(os.pathsep)[0]).resolve(), self.game.resolve())
        self.assertIn("SetDllDirectoryW(None)", Path(E.__file__).read_text(encoding="utf-8"))
        self.assertTrue((Path(started["args"][0]).parent / "ddraw.ini").is_file())
        names = [s["name"] for s in self.m.report_sections()]
        self.assertIn("삼국통일 설치·설정", names)
        self.assertIn("삼국통일 동기화 보호 기록 (sync-logs, 최근 3개)", names)
        text = self.m.report_sections()[0]["text"]
        self.assertIn("지원하지 않는 판", text)                                          # 시험용 가짜 exe
        self.assertIn("sync-safety-test", text)

    def test_game_that_closes_at_once_is_explained(self):
        """화면을 준비하지 못한 게임은 창도 없이 종료 코드 0 으로 끝난다 → '반응 없음'으로 두지 않고 화면 모드를 바꿔 보라고 알린다."""
        import threading

        class Proc:
            pid = 1
            returncode = 0

            def poll(self):
                return 0

        notes = []
        with mock.patch.object(E, "QUICK_EXIT_SECONDS", 8), mock.patch.object(E, "read_report", return_value=None):
            E.Game(Proc(), self.tmp / "none.bin", "profile", notes.append)
            for thread in threading.enumerate():
                if thread.name == "samguk-watch":
                    thread.join(5)
        self.assertEqual(len(notes), 1)
        self.assertIn("창모드", notes[0])

    def test_sync_protection_is_reported_once(self):
        """동기화 보호 기록이 생기면 글로 풀어 .txt 로 두고 한 번 알린다 [StartGame 의 감시]."""
        import threading
        sync = self.tmp / "sync-test.bin"
        polls = iter([None, None, None, 0])

        class Proc:
            pid = 1
            returncode = 0

            def poll(self):
                return next(polls, 0)

        notes, reads = [], []

        def report(path):
            reads.append(path)
            return "frame=1\n"

        sync.write_bytes(b"x" * 256)
        with mock.patch.object(E, "read_report", report), mock.patch.object(E.time, "sleep", lambda s: None):
            game = E.Game(Proc(), sync, "profile", notes.append)
            for thread in threading.enumerate():
                if thread.name == "samguk-watch":
                    thread.join(5)
        self.assertEqual(game.exit_code, 0)
        self.assertEqual(len(notes), 1)
        self.assertIn("상태 불일치", notes[0])
        self.assertEqual(len(reads), 1)                                               # 같은 기록으로 도우미를 다시 띄우지 않는다
        self.assertEqual(sync.with_suffix(".txt").read_text(encoding="utf-8"), "frame=1\n")
        self.assertEqual([p.name for p, _ in E.recent_reports()], [])                  # (이 시험의 기록은 sync-logs 밖)

    def test_unsupported_game_file_is_explained(self):
        from arena_games.base import NotReady
        with mock.patch.object(E, "game_running", return_value=[]), mock.patch.object(self.m, "_directplay_warning"):
            with self.assertRaises(NotReady) as ctx:
                self.m.launch("play", "0")
        self.assertIn("지원하는 판이 아닙니다", str(ctx.exception))

    def test_notes_and_version(self):
        self.assertEqual(self.m.module_version(), json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))["launcher_version"])
        self.assertIn("v" + self.m.module_version(), self.m.notes())


if __name__ == "__main__":
    unittest.main()
