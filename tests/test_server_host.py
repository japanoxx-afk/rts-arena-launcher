"""배틀넷 주소 = 도메인(akansas.synology.me), hosts 파일을 고치지 않는다.

- arena_core.net: 도메인 → IPv4 (캐시·시간 제한·못 풀 때), GameModule.server_target
- 라크무: HostsManager 를 '기억만 하는' 것으로 바꾸고 프록시(rhakmu_p2p)에 lobby_from/lobby_to 를 넘긴다
- 태조왕건: wgp2p.ini 에 lobby_from/lobby_to, 프록시를 넣지 못했을 때만 hosts
- 프록시 소스: TGNet_/WGNet_ConnectToServer 를 프록시가 직접 받는다 (넘김이 아님)
- Windows + 빌드된 시험 파일: 시험 '게임'이 옛 주소로 ConnectToServer 를 부르면 원래 DLL 에는 새 주소가 간다
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_core import net  # noqa: E402
from arena_games import wanggun_holepunch as whp  # noqa: E402

HOST = "akansas.synology.me"


class ResolveTest(unittest.TestCase):
    def setUp(self):
        net._RESOLVED.clear()

    def test_ip_and_domain(self):
        calls = []
        look = lambda h: (calls.append(h), "112.159.73.235")[1]  # noqa: E731
        self.assertEqual(net.resolve_ipv4("1.2.3.4", lookup=look), "1.2.3.4")          # IP 는 그대로
        self.assertEqual(net.resolve_ipv4("", "9.9.9.9", lookup=look), "9.9.9.9")
        self.assertEqual(net.resolve_ipv4(HOST, lookup=look), "112.159.73.235")
        self.assertEqual(net.resolve_ipv4(HOST.upper(), lookup=look), "112.159.73.235")  # 캐시 (다시 묻지 않음)
        self.assertEqual(calls, [HOST])
        self.assertEqual(net.server_target(HOST, "5.5.5.5", lookup=look), ("112.159.73.235", HOST))
        self.assertEqual(net.server_target("", "5.5.5.5"), ("5.5.5.5", "5.5.5.5"))
        self.assertEqual(net.server_target("7.7.7.7", "5.5.5.5"), ("7.7.7.7", "7.7.7.7"))

    def test_failure_falls_back(self):
        def fail(h):
            raise OSError("no dns")
        self.assertEqual(net.resolve_ipv4(HOST, "5.5.5.5", lookup=fail), "5.5.5.5")
        self.assertEqual(net.server_target(HOST, "5.5.5.5", lookup=fail), ("5.5.5.5", "5.5.5.5"))   # 이름도 IP 로
        self.assertEqual(net.resolve_ipv4(HOST, "5.5.5.5", lookup=lambda h: "not an ip"), "5.5.5.5")
        net._RESOLVED[HOST] = ("8.8.4.4", time.monotonic() - net.RESOLVE_TTL - 1)       # 오래된 값: 다시 묻되 실패하면 그 값
        self.assertEqual(net.resolve_ipv4(HOST, "5.5.5.5", lookup=fail), "8.8.4.4")

    def test_slow_lookup_does_not_block(self):
        started = time.monotonic()
        self.assertEqual(net.resolve_ipv4(HOST, "5.5.5.5", timeout=0.1, lookup=lambda h: time.sleep(2) or "1.1.1.1"),
                         "5.5.5.5")
        self.assertLess(time.monotonic() - started, 1.0)

    def test_modules_use_server_host(self):
        from arena_core import updater
        from arena_core.settings import Settings
        from arena_games import MODULES
        self.assertTrue(MODULES)
        for cls in MODULES:
            if cls.external_server:                                                       # 조선의반격 ESL: 게임이 정한 서버 그대로
                continue
            game = updater.DEFAULT_CATALOG["games"][cls.id]
            self.assertEqual(game.get("server_host"), HOST, cls.id)                     # 모든 게임: 도메인
            m = cls(Settings(), lambda: updater.DEFAULT_CATALOG)
            with mock.patch.object(net, "resolve_ipv4", return_value="203.0.113.9"):
                self.assertEqual(m.server_target(), ("203.0.113.9", HOST), cls.id)
                self.assertEqual(m.server_ip(), "203.0.113.9")
            with mock.patch.object(net, "resolve_ipv4", return_value=""):                # 도메인을 못 풀면 내장 IP
                self.assertEqual(m.server_target(), (game["server_ip"], game["server_ip"]), cls.id)
        import json
        remote = json.loads((ROOT / "arena.json").read_text(encoding="utf-8"))
        for cls in MODULES:
            if not cls.external_server:
                self.assertEqual(remote["games"][cls.id].get("server_host"), HOST, cls.id)


class ProxySourceTest(unittest.TestCase):
    def test_connect_is_implemented_by_the_proxy(self):
        for folder, deff, prefix, org in (("rhakmu_p2p", "tg_net.def", "TGNet_", "TGNetOrg"),
                                          ("wanggun_p2p", "wg_net.def", "WGNet_", "WGNetOrg")):
            base = ROOT / "arena_games" / folder
            text = (base / deff).read_text(encoding="utf-8")
            self.assertRegex(text, rf"(?m)^\s+{prefix}ConnectToServer @\d+$")          # 넘김(= Org.…)이 아님
            self.assertIn(f"{prefix}InitSockAddr = {org}.{prefix}InitSockAddr", text)
            src = (base / "lobby_host.c").read_text(encoding="utf-8")
            self.assertIn(f"__cdecl {prefix}ConnectToServer(void *hwnd, const char *host, int port)", src)
            self.assertIn(f'"{org}.dll"', src)
            self.assertIn("lobby_host.c", (base / "build.py").read_text(encoding="utf-8"))
        # 라크무 프록시의 홀펀칭 부분은 원본 rkp2p.c 그대로
        mine = (ROOT / "arena_games" / "rhakmu_p2p" / "rkp2p.c").read_text(encoding="utf-8")
        original = (ROOT / "arena_games" / "rhakmu_core" / "rkp2p" / "rkp2p.c").read_text(encoding="utf-8")
        self.assertTrue(mine.endswith(original))


class WanggunTest(unittest.TestCase):
    ORIGINAL = b"MZ original WG_Net" + b"\0" * 64
    PROXY = b"MZ proxy " + whp.MARK + b"Buffer_Send2UDP" + b"\0" * 64
    DOMAINS = ["wanggun.trigger.co.kr", "king.e2soft.com", "king.trigger.co.kr"]

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / whp.DLL).write_bytes(self.ORIGINAL)
        p = mock.patch.object(whp, "ORIGINAL_SHA256", {__import__("hashlib").sha256(self.ORIGINAL).hexdigest()})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_ini_carries_the_lobby_address(self):
        text = whp.install(self.dir, True, "112.159.73.235", 9000, proxy=self.PROXY, lobby_to=HOST, lobby_from=self.DOMAINS)
        self.assertIn(f"접속 주소 {HOST}", text)
        self.assertEqual((self.dir / whp.INI).read_text(encoding="ascii"),
                         "[wgp2p]\nenabled=1\nserver=112.159.73.235:9000\nlog=1\n"
                         "lobby_from=wanggun.trigger.co.kr,king.e2soft.com,king.trigger.co.kr\n"
                         f"lobby_to={HOST}\n")
        self.assertTrue(whp.lobby_ready(self.dir, HOST))
        self.assertFalse(whp.lobby_ready(self.dir, "1.2.3.4"))
        whp.install(self.dir, False, "", 9000, proxy=self.PROXY)                        # 리플레이 재생: 주소 바꾸기 없음
        self.assertNotIn("lobby", (self.dir / whp.INI).read_text(encoding="ascii"))
        self.assertFalse(whp.lobby_ready(self.dir, HOST))

    def test_unknown_dll_is_not_ready(self):
        (self.dir / whp.DLL).write_bytes(b"MZ something else")
        with self.assertRaises(ValueError):
            whp.install(self.dir, True, "112.159.73.235", 9000, proxy=self.PROXY, lobby_to=HOST, lobby_from=self.DOMAINS)
        self.assertFalse(whp.lobby_ready(self.dir, HOST))

    def test_engine_play_uses_proxy_and_hosts_only_as_fallback(self):
        from arena_games import wanggun_engine as WE
        source = Path(WE.__file__).read_text(encoding="utf-8")
        play = source[source.index("    def play(self, mode):"):source.index("    def replays(self)")]
        self.assertLess(play.index("self.setup_holepunch("), play.index("self.apply_hosts()"))
        self.assertIn("if not self.setup_holepunch(self.game_mode_var.get(), True):", play)

        class Fake:
            setup_holepunch = WE.WangGunEngine.setup_holepunch
            base_dir, cfg, p2p_port, p2p_status = "base", {}, 9000, ""
            server_ip, server_name, domains = "112.159.73.235", HOST, self.DOMAINS
        runtime = mock.Mock()
        runtime.replay_executable.return_value = (self.dir / "WangGun-Replay-Trial.exe", {})
        with mock.patch.object(WE, "mod", return_value=runtime), mock.patch.object(whp, "proxy_path") as pp:
            pp.return_value.read_bytes.return_value = self.PROXY
            engine = Fake()
            self.assertTrue(engine.setup_holepunch("1280x720", True))                   # 프록시 준비됨 → hosts 안 씀
            self.assertIn(f"lobby_to={HOST}\n", (self.dir / whp.INI).read_text(encoding="ascii"))
            self.assertFalse(engine.setup_holepunch("1280x720", False))                 # 재생
            engine.server_name = ""
            self.assertTrue(engine.setup_holepunch("1280x720", True))                   # 도메인이 없으면 IP 로
            self.assertIn("lobby_to=112.159.73.235\n", (self.dir / whp.INI).read_text(encoding="ascii"))
            (self.dir / whp.DLL).write_bytes(b"MZ unknown")
            (self.dir / whp.INI).unlink()
            self.assertFalse(engine.setup_holepunch("1280x720", True))                  # 못 넣음 → play 가 hosts 로 대신


class RhakmuTest(unittest.TestCase):
    def setUp(self):
        try:
            from arena_games import rhakmu_engine as RE
            self.RE, self.L = RE, RE.core()
        except ImportError as exc:                                                      # tkinter 없는 환경
            self.skipTest(str(exc))
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.hp = self.L.holepunch
        self.original = b"MZ original TG_Net" + b"\0" * 64
        self.proxy = b"MZ proxy " + self.hp.MARK + b"x" + b"\0" * 64
        (self.dir / self.hp.DLL).write_bytes(self.original)
        for p in (mock.patch.object(self.hp, "_is_original", lambda data: data == self.original),
                  mock.patch.object(RE, "proxy_path", lambda: self.dir / "our-proxy.dll")):
            p.start()
            self.addCleanup(p.stop)
        (self.dir / "our-proxy.dll").write_bytes(self.proxy)
        RE.MemoryHosts.ip = None
        self.engine = RE.RhakMuEngine.__new__(RE.RhakMuEngine)                          # 화면 없이 메서드만
        self.engine.L = self.L
        self.engine.domains = [self.L.GAME_HOST]
        self.engine.server_ip, self.engine.server_name = "112.159.73.235", HOST
        self.engine.lobby_status = ""

    def test_hosts_manager_never_touches_the_hosts_file(self):
        RE, L = self.RE, self.L
        self.assertIs(L.HostsManager, RE.MemoryHosts)
        self.assertIsNot(RE.MemoryHosts.real, RE.MemoryHosts)
        with mock.patch.object(L, "HOSTS_PATH", str(self.dir / "hosts")), mock.patch("builtins.open") as opened:
            self.assertEqual(L.HostsManager.read_current_ip([L.GAME_HOST]), L.DEFAULT_IP)
            L.HostsManager.set_game_host("112.159.73.235")
            self.assertEqual(L.HostsManager.read_current_ip([L.GAME_HOST]), "112.159.73.235")
            L.HostsManager.apply_ip("26.1.2.3", [L.GAME_HOST])
            self.assertEqual(L.HostsManager.read_current_ip([L.GAME_HOST]), "26.1.2.3")
            self.assertEqual(L.HostsManager.ensure_domains("1.1.1.1", [L.GAME_HOST]), [])
            self.assertTrue(L.HostsManager.has_domain(L.GAME_HOST))
            self.assertIn("26.1.2.3", L.HostsManager.read_raw())
            opened.assert_not_called()
        self.assertFalse((self.dir / "hosts").exists())
        # 게임을 띄우는 라크무 코드(_launch_prepared_game)가 부르는 순서 그대로: 읽기 → 다르면 쓰기 → 다시 읽어 확인
        self.assertIs(RE.RhakMuEngine._pin_game_address, RE.RhakMuEngine._pin_with_lobby_host)

    def test_lobby_target(self):
        e = self.engine
        self.assertEqual(e.lobby_target("112.159.73.235"), HOST)                         # 공용 서버 → 도메인
        self.assertEqual(e.lobby_target("26.10.20.30"), "26.10.20.30")                   # Radmin·직접 정한 서버 → 그 IP
        self.assertEqual(e.lobby_target("127.0.0.1"), "127.0.0.1")
        e.server_name = ""
        self.assertEqual(e.lobby_target("112.159.73.235"), "112.159.73.235")

    def test_install_keeps_what_the_core_decided(self):
        e, hp, d = self.engine, self.hp, self.dir
        # 라크무 코드가 프록시를 빼 둔 경우 (로컬·VPN·LAN): 프록시를 넣되 홀펀칭은 끔
        text = e.install_lobby_host(d, "26.10.20.30")
        self.assertIn("끔", text)
        self.assertEqual(hp.state(d), "proxy")
        self.assertEqual((d / hp.ORG).read_bytes(), self.original)
        self.assertEqual((d / hp.INI).read_text(encoding="ascii"),
                         f"[rkp2p]\nenabled=0\nserver=:0\nlog=1\nlobby_from={self.L.GAME_HOST}\nlobby_to=26.10.20.30\n")
        # 라크무 코드가 홀펀칭을 켜 둔 경우 (공용 서버): 그 설정은 그대로, 접속 주소만 더한다
        hp.install(d, self.proxy, True, "112.159.73.235", 30012)
        text = e.install_lobby_host(d, "112.159.73.235")
        self.assertIn("켬", text)
        self.assertEqual((d / hp.INI).read_text(encoding="ascii"),
                         "[rkp2p]\nenabled=1\nserver=112.159.73.235:30012\nlog=1\n"
                         f"lobby_from={self.L.GAME_HOST}\nlobby_to={HOST}\n")
        e.install_lobby_host(d, "112.159.73.235")                                        # 두 번 불러도 같음
        self.assertEqual((d / hp.INI).read_text(encoding="ascii").count("lobby_to="), 1)

    def test_pin_adds_lobby_host_and_falls_back_to_hosts(self):
        e, RE, d = self.engine, self.RE, self.dir
        calls = []
        with mock.patch.object(RE.RhakMuEngine, "_core_pin_game_address",
                               lambda self, g, ip, m: calls.append(("core", ip, m)), create=True):
            e._pin_game_address(str(d), "112.159.73.235", True)
            self.assertEqual(calls, [("core", "112.159.73.235", True)])
            self.assertIn(f"lobby_to={HOST}\n", (d / self.hp.INI).read_text(encoding="ascii"))
            self.assertIn(HOST, e.lobby_status)
            (d / self.hp.DLL).write_bytes(b"MZ unknown TG_Net")                          # 알 수 없는 DLL → 예전 방식
            real = mock.Mock()
            with mock.patch.object(RE.MemoryHosts, "real", real):
                e._pin_game_address(str(d), "112.159.73.235", True)
            real.set_game_host.assert_called_once_with("112.159.73.235")
            self.assertIn("hosts", e.lobby_status)

    def test_saved_ip_follows_the_domain(self):
        e, RE = self.engine, self.RE
        saved = []
        e.cfg = {"last_server_ip": self.L.DEFAULT_SERVER_IP}
        e.saved_ip_var = RE.Var("")
        e.apply_resolution = lambda r: None
        e._save = lambda: saved.append(dict(e.cfg))
        e._run_reporting = lambda fn, *a: None
        e._on_multi_play = None
        e.server_ip = "203.0.113.9"                                                      # 도메인이 새 IP 를 가리킴
        e.play("multi", None)
        self.assertEqual(e.saved_ip_var.get(), "203.0.113.9")
        self.assertEqual(e.cfg["arena_server_ip"], "203.0.113.9")
        e.cfg["last_server_ip"] = "203.0.113.9"                                          # (라크무 코드가 저장)
        e.saved_ip_var.set("")
        e.server_ip = "203.0.113.77"                                                     # 또 바뀜 → 따라간다
        e.play("multi", None)
        self.assertEqual(e.saved_ip_var.get(), "203.0.113.77")
        e.cfg["last_server_ip"] = "26.10.20.30"                                          # 사용자가 직접 정한 서버는 그대로
        e.saved_ip_var.set("")
        e.play("multi", None)
        self.assertEqual(e.saved_ip_var.get(), "26.10.20.30")


class IopTest(unittest.TestCase):
    """임팩트 오브 파워: 원본이 hosts 에 적던 'iop.server' 를 메모리에만 둔다."""

    def test_virtual_hosts(self):
        try:
            from arena_games import iop_engine as E
            E._virtual_hosts()
        except ImportError as exc:                                                      # tkinter 없는 환경
            self.skipTest(str(exc))
        import iop_network
        import iop_server_tab as tab
        self.assertTrue(tab.hosts_mapping._arena)
        E._virtual_hosts()                                                              # 두 번 불러도 한 겹
        real = mock.Mock(side_effect=AssertionError("hosts 파일을 읽으면 안 된다"))
        E.VIRTUAL_HOSTS["ip"] = None
        self.assertEqual(tab.resolve_server("203.0.113.5"), "203.0.113.5")              # 원본이 서버 주소를 풂
        with mock.patch.object(iop_network, "hosts_mapping", real), mock.patch("builtins.open", real):
            self.assertEqual(tab.hosts_mapping(), "203.0.113.5")                        # hosts 확인 → 통과
            self.assertEqual(tab.resolve_server(iop_network.SERVER_NAME), "203.0.113.5")
            self.assertEqual(tab.resolve_server(" IOP.SERVER "), "203.0.113.5")
        self.assertEqual(tab.resolve_server("198.51.100.7"), "198.51.100.7")            # 서버가 바뀌면 따라간다
        self.assertEqual(tab.hosts_mapping(), "198.51.100.7")
        # 원본 게임 시작 코드의 확인이 바로 이 두 함수다 (hosts 가 다르면 관리자 작업으로 hosts 를 고친다)
        source = (Path(tab.__file__)).read_text(encoding="utf-8")
        self.assertIn("if hosts_mapping()!=ip:\n                self._admin_action('--set-hosts-auto',ip,wait=True)", source)
        self.assertIn("if hosts_mapping()!=ip or resolve_server(SERVER_NAME)!=ip:", source)
        E.VIRTUAL_HOSTS["ip"] = None

    def test_recording_setting_and_one_time_question(self):
        try:
            from arena_core.settings import Settings
            from arena_games import iop as I
            from arena_games import iop_engine
            iop_engine.core()
        except ImportError as exc:
            self.skipTest(str(exc))
        import iop_config

        class Var:
            def __init__(self): self.v = None
            def set(self, v): self.v = v

        class W:
            cfg = {"replay_record": False}
            replay_record = Var()
        m = I.ImpactOfPower(Settings(), lambda: {"games": {}})
        m._window, m._app = W(), None
        m.window = lambda: m._window
        saved = []
        answers = [False]
        with mock.patch.object(iop_config, "save", lambda path, cfg: saved.append(dict(cfg))), \
                mock.patch.object(m, "save", lambda: None), \
                mock.patch("tkinter.messagebox.askyesno", lambda *a, **k: answers.pop(0)):
            self.assertFalse(m.recording)
            self.assertIn("경기 자동 녹화", m.options()[0]["label"])
            m._ask_recording()                                   # 꺼져 있음 → 묻는다 → '아니오'
            self.assertEqual((m.recording, m.state.get("recording_off_ok")), (False, True))
            m._ask_recording()                                   # 다시 묻지 않는다 (answers 가 비어 있음)
            m.state["recording_off_ok"] = False
            answers.append(True)
            m._ask_recording()                                   # '예' → 켠다
            self.assertTrue(m.recording)
            self.assertTrue(W.replay_record.v)                   # IOP 도구의 체크박스도 같이
            self.assertEqual(saved[-1]["replay_record"], True)   # 설정 파일에 저장
            m._ask_recording()                                   # 켜져 있으면 묻지 않는다
            m.options()[0]["set"](False)                         # 톱니 메뉴에서 직접 끔 → 다음에 묻지 않음
            self.assertEqual((m.recording, m.state.get("recording_off_ok")), (False, True))
        launch = Path(I.__file__).read_text(encoding="utf-8")
        body = launch[launch.index("    def launch(self, action, resolution, ip=None):"):]
        self.assertLess(body.index("self._ask_recording()"), body.index("w.play("))


def host_bin(folder, names):
    base = ROOT / "arena_games" / folder / "test_host"
    return base if sys.platform == "win32" and all((base / n).is_file() for n in names) else None


class LiveProxyTest(unittest.TestCase):
    """실제 프록시 DLL: 옛 주소로 ConnectToServer → 원래 DLL(가짜)에는 새 주소가 간다."""

    def run_game(self, folder, dll, org, ini, section, old, extra):
        base = host_bin(folder, ("hostharness.exe", dll, org))
        if base is None:
            self.skipTest("Windows 에서 build.py 로 만든 시험 파일이 필요합니다")
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        for name in ("hostharness.exe", dll, org):
            shutil.copy(base / name, work / name)

        def call(*pairs):
            out = subprocess.run([str(work / "hostharness.exe"), *[str(x) for p in pairs for x in p]], cwd=work,
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            return out.stdout.split()

        self.assertEqual(call((old, 9000)), [f"{old}:9000"])                             # 설정이 없으면 그대로 넘김
        (work / ini).write_text(f"[{section}]\nenabled=0\nserver=:0\nlog=1\n"
                                f"lobby_from={old}, {extra}\nlobby_to={HOST}\n", encoding="ascii")
        self.assertEqual(call((old, 9000), (old.upper(), 11223), (extra, 6112), ("other.example.com", 80),
                              ("127.0.0.1", 9000)),
                         [f"{HOST}:9000", f"{HOST}:11223", f"{HOST}:6112", "other.example.com:80", "127.0.0.1:9000"])
        log = (work / ini.replace(".ini", ".log")).read_text(encoding="latin-1")
        self.assertIn(f"lobby {old}:9000 -> {HOST}", log)
        (work / ini).write_text(f"[{section}]\nenabled=0\nserver=:0\nlog=0\nlobby_from={old}\nlobby_to=\n",
                                encoding="ascii")
        self.assertEqual(call((old, 9000)), [f"{old}:9000"])                             # lobby_to 가 비면 바꾸지 않음

    def test_rhakmu_proxy(self):
        self.run_game("rhakmu_p2p", "TG_Net.dll", "TGNetOrg.dll", "rkp2p.ini", "rkp2p",
                      "rhakmugame.hangame.naver.com", "second.example.net")

    def test_wanggun_proxy(self):
        self.run_game("wanggun_p2p", "WG_Net.dll", "WGNetOrg.dll", "wgp2p.ini", "wgp2p",
                      "wanggun.trigger.co.kr", "king.e2soft.com")


if __name__ == "__main__":
    unittest.main()
