"""임팩트 오브 파워 홀펀칭 (iopp2p = 게임 폴더 wsock32.dll 프록시) · NAS 서버 · CD 키 파일.

- 소스가 rkp2p 엔진 + glue.c 에서 만든 그대로인지 (tools/make_iopp2p.py --check)
- 설치: 공인 서버일 때만 프록시를 넣고 원래 wsock32.dll(IPXWrapper 등)은 wsock32_ipx.dll 로, 아니면 되돌림
- CD 키 파일(BIGBRAIN.DAT) 형식, 이미 있으면 건드리지 않음
- NAS 서버(deploy/iop-live): 홀펀칭 중개(RKP2)·방 접속 중계(TCP)·접속자 수 — 같은 방일 때만
- Windows + 빌드된 시험 파일이 있으면: 두 시험 '게임'(iop_p2p/test/harness.exe)이 실제 NAS 서버 코드를 거쳐
  방 접속(TCP 4801, 서버 중계)과 게임 데이터(UDP 4802, 홀펀칭)를 주고받는지
"""
import asyncio
import json
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "deploy" / "iop-live" / "app"))
sys.path.insert(0, str(ROOT / "arena_games" / "iop_core"))          # iop_server (원본 로비)

import make_iopp2p  # noqa: E402
import iop_nas_server as nas  # noqa: E402
from arena_games import iop_holepunch as hp  # noqa: E402
from iop_server.main import Client, Room  # noqa: E402

TEST_BIN = ROOT / "arena_games" / "iop_p2p" / "test"
FILES = ("harness.exe", "wsock32.dll")
HAVE_BIN = sys.platform == "win32" and all((TEST_BIN / f).is_file() for f in FILES)
MAGIC = b"RKP2"


class GeneratedSourceTest(unittest.TestCase):
    def test_matches_generator(self):
        argv, sys.argv = sys.argv, ["make_iopp2p.py", "--check"]
        try:
            self.assertEqual(make_iopp2p.main(), 0, "python tools/make_iopp2p.py 로 iop_p2p 를 다시 만드세요")
        finally:
            sys.argv = argv

    def test_ports_and_exports(self):
        src = (ROOT / "arena_games" / "iop_p2p" / "iopp2p.c").read_text(encoding="utf-8")
        self.assertIn("#define GAME_PORT 4802", src)
        self.assertIn("#define ROOM_PORT 4801", src)
        self.assertNotIn("TGNet", src)
        self.assertNotIn("11223", src)
        d = (ROOT / "arena_games" / "iop_p2p" / "wsock32.def").read_text(encoding="utf-8")
        for line in ("accept = t_accept @1", "sendto = t_sendto @20", "socket = t_socket @23",
                     "WSAStartup = t_WSAStartup @115", "__WSAFDIsSet = t___WSAFDIsSet @151"):
            self.assertIn(line, d)
        # 게임(iop.exe)이 WSOCK32 에서 불러 쓰는 24개가 모두 있어야 한다
        game = ("sendto ioctlsocket setsockopt getsockopt WSAGetLastError bind listen accept recvfrom inet_ntoa recv "
                "select __WSAFDIsSet socket connect send closesocket WSAStartup WSACleanup getsockname getpeername "
                "htons inet_addr shutdown").split()
        names = {n for _, n in make_iopp2p.EXPORTS}
        self.assertFalse(set(game) - names)
        self.assertEqual(len({o for o, _ in make_iopp2p.EXPORTS}), len(make_iopp2p.EXPORTS))


class InstallTest(unittest.TestCase):
    PROXY = b"MZ proxy " + hp.MARK + b"\0" * 32
    IPX = b"MZ ipxwrapper wsock32" + b"\0" * 32

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_install_chains_existing_dll_and_uninstall_restores(self):
        (self.dir / hp.DLL).write_bytes(self.IPX)
        msg = hp.install(self.dir, "112.159.73.235", proxy=self.PROXY)
        self.assertIn("켜짐", msg)
        self.assertEqual((self.dir / hp.DLL).read_bytes(), self.PROXY)
        self.assertEqual((self.dir / hp.NEXT).read_bytes(), self.IPX)
        self.assertEqual((self.dir / hp.INI).read_text(),
                         "[iopp2p]\nenabled=1\nserver=112.159.73.235:6307\nrelay_port=6307\nlog=1\n")
        self.assertEqual(hp.state(self.dir), "proxy")
        hp.install(self.dir, "112.159.73.235", proxy=self.PROXY)                 # 다시 해도 같다
        self.assertEqual((self.dir / hp.NEXT).read_bytes(), self.IPX)
        self.assertIn("원래대로", hp.uninstall(self.dir))
        self.assertEqual((self.dir / hp.DLL).read_bytes(), self.IPX)
        self.assertFalse((self.dir / hp.NEXT).exists())

    def test_install_without_existing_dll(self):
        hp.install(self.dir, "112.159.73.235", proxy=self.PROXY)
        self.assertFalse((self.dir / hp.NEXT).exists())
        hp.uninstall(self.dir)
        self.assertFalse((self.dir / hp.DLL).exists())

    def test_only_internet_servers(self):
        (self.dir / hp.DLL).write_bytes(self.IPX)
        for ip in ("", "26.157.67.215", "192.168.0.10", "127.0.0.1", "nope"):
            self.assertFalse(hp.internet(ip), ip)
            self.assertIn("꺼짐", hp.prepare(self.dir, ip))
            self.assertEqual((self.dir / hp.DLL).read_bytes(), self.IPX)             # 건드리지 않음
        self.assertTrue(hp.internet("112.159.73.235"))

    def test_module_declares_ports(self):
        from arena_games.iop import ImpactOfPower
        self.assertEqual(ImpactOfPower.p2p_ports, hp.P2P_PORTS)


class ServerChoiceTest(unittest.TestCase):
    """공용 서버가 정해져 있으면 예전 런처의 접속 주소(Radmin 등)를 공용 서버로 바꾸고, 못 붙으면 알려 준다."""

    class Var:
        def __init__(self, value): self.value = value
        def get(self): return self.value
        def set(self, value): self.value = value

    def module(self, **state):
        from arena_core.settings import Settings
        from arena_games.iop import ImpactOfPower
        m = ImpactOfPower(Settings(), lambda: {"games": {"iop": {"server_ip": "112.159.73.235"}}})
        m.state.update(state)
        m._net_status = []
        return m

    def check(self, m, old, reachable, answer=True):
        from unittest import mock
        w = mock.Mock(mapping_ip=self.Var(old))
        connect = mock.MagicMock() if reachable else mock.Mock(side_effect=OSError("timed out"))
        with mock.patch("socket.create_connection", connect), \
                mock.patch("tkinter.messagebox.askyesno", return_value=answer) as ask:
            m._check_server(w)
        return w.mapping_ip.get(), ask.called, connect.call_args

    def test_stale_address_is_replaced_by_the_public_server(self):
        m = self.module()
        address, asked, call = self.check(m, "26.157.67.215", True)
        self.assertEqual(address, "112.159.73.235")
        self.assertFalse(asked)
        self.assertEqual(call.args[0], ("112.159.73.235", 6305))
        self.assertIn("서버 연결 확인", m._net_status)

    def test_unreachable_server_is_reported(self):
        from arena_games.base import NotReady
        m = self.module()
        self.assertEqual(self.check(m, "", False, answer=True)[1], True)          # 혼자 하기로 계속
        with self.assertRaises(NotReady):
            self.check(m, "", False, answer=False)
        self.assertTrue(any("연결 실패" in line for line in m._net_status))

    def test_private_server_option_keeps_the_address(self):
        m = self.module(private_server=True)
        address, asked, call = self.check(m, "26.157.67.215", False)
        self.assertEqual((address, asked, call), ("26.157.67.215", False, None))
        labels = [o["label"] for o in m.options()]
        self.assertTrue(any("개인 서버" in x for x in labels))


class CdKeyTest(unittest.TestCase):
    KEY = "0123456789abcdef"                                      # 시험용 (실제 키 아님)

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_file_layout(self):
        data = hp.key_file_bytes(self.KEY)
        self.assertEqual(len(data), 32)
        self.assertEqual(data, b"\x01IMPACTOFPOWER\0" + b"0123456789ABCDEF\0")
        for bad in ("", "123", "0123456789abcdeg", "0123456789abcdef0"):
            with self.assertRaises(ValueError):
                hp.key_file_bytes(bad)

    def test_written_once_and_never_replaced(self):
        self.assertEqual(hp.ensure_key(self.dir, ""), "CD 키 없음 (게임에서 직접 입력)")
        self.assertFalse((self.dir / hp.KEY_FILE).exists())
        self.assertEqual(hp.ensure_key(self.dir, self.KEY), "CD 키 등록")
        self.assertTrue(hp.has_key(self.dir))
        self.assertEqual(hp.ensure_key(self.dir, "ffffffffffffffff"), "CD 키 등록됨")
        self.assertEqual((self.dir / hp.KEY_FILE).read_bytes(), hp.key_file_bytes(self.KEY))

    def test_no_key_in_repository(self):
        """키는 빌드 때 Secret(IOP_CD_KEY)으로만 들어온다."""
        tracked = subprocess.run(["git", "ls-files", "arena_games/iop_secret.py"], cwd=ROOT, capture_output=True,
                                 text=True).stdout.strip()
        self.assertEqual(tracked, "")
        self.assertIn("IOP_CD_KEY", (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))


class NasServer:
    """deploy/iop-live 의 실제 서버를 임시 포트로 띄운다. 방은 로비 객체에 직접 만든다."""

    def __init__(self, host="127.0.0.1"):
        self.tmp = Path(tempfile.mkdtemp(prefix="iopnas_"))
        self.ready = threading.Event()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.run, args=(host,), daemon=True)
        self.thread.start()
        if not self.ready.wait(10):
            raise RuntimeError("server did not start")

    def run(self, host):
        asyncio.set_event_loop(self.loop)

        def ready(ports, lobby):
            self.ports, self.lobby = ports, lobby
            self.ready.set()
        self.task = self.loop.create_task(nas.serve(host, self.tmp, lobby_ports=(0,), p2p_port=0, relay_port=0,
                                                    http_port=0, ready=ready, sync_port=0))
        try:
            self.loop.run_until_complete(self.task)
        except asyncio.CancelledError:
            pass

    def room(self, host_ip, *member_ips):
        def make():
            class W:                                              # 가짜 로비 연결
                def is_closing(self): return True
                def write(self, data): pass
                def close(self): pass
            people = [Client(W(), ip, uid=i + 1, name=b"p%d" % i) for i, ip in enumerate((host_ip, *member_ips))]
            room = Room(1, people[0], b"room", 4801, b"", 8, set(people))
            self.lobby.rooms[1] = room
            self.lobby.clients.update(people)
            self.lobby.remember()
        self.loop.call_soon_threadsafe(make)
        time.sleep(0.2)

    def close(self):
        self.loop.call_soon_threadsafe(self.task.cancel)
        self.thread.join(5)
        shutil.rmtree(self.tmp, ignore_errors=True)


def line(sock):
    out = b""
    while not out.endswith(b"\n"):
        c = sock.recv(1)
        if not c:
            break
        out += c
    return out.decode().strip()


@unittest.skipUnless(sys.platform.startswith(("linux", "win")), "loopback aliases 127.0.0.x")
class NasServerTest(unittest.TestCase):
    def setUp(self):
        self.srv = NasServer()
        self.socks = []

    def tearDown(self):
        for s in self.socks:
            s.close()
        self.srv.close()

    def tcp(self, src):
        s = socket.socket()
        s.settimeout(5)
        s.bind((src, 0))
        s.connect(("127.0.0.1", self.srv.ports["relay"]))
        self.socks.append(s)
        return s

    def udp(self, src):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(3)
        s.bind((src, 0))
        self.socks.append(s)
        return s

    # ── 로비 (원본 iop_server 위에 NAS 서버가 고친 것) ──
    def lobby(self, name):
        """로비에 접속해 가입하고 유저 목록을 받는 '게임'. (소켓, uid)"""
        s = socket.socket()
        s.settimeout(5)
        port = self.srv.ports["lobby"]
        s.connect(("127.0.0.1", port[0] if isinstance(port, (list, tuple)) else port))
        self.socks.append(s)
        s.sendall(struct.pack("<BHH", 3, 0, 5 + 42) + name.ljust(21, b"\0") + b"pw".ljust(17, b"\0") + b"\0" * 4)
        kind, status, body = self.frame(s)
        self.assertEqual((kind, status), (4, 10))
        s.sendall(struct.pack("<BHH", 14, 0, 5))
        return s, struct.unpack_from("<I", body)[0]

    @staticmethod
    def frame(s):
        head = b""
        while len(head) < 5:
            got = s.recv(5 - len(head))
            if not got:
                raise ConnectionError("server closed the lobby connection")
            head += got
        kind, value, size = struct.unpack("<BHH", head)
        body = b""
        while len(body) < size - 5:
            body += s.recv(size - 5 - len(body))
        return kind, value, body

    def frames(self, s, wait=0.4):
        out = []
        s.settimeout(wait)
        try:
            while True:
                out.append(self.frame(s))
        except (socket.timeout, TimeoutError):
            pass
        s.settimeout(5)
        return out

    def test_chat_is_not_echoed_to_the_sender(self):
        """내가 친 채팅이 두 번 보이던 문제: 게임이 자기 글을 직접 표시하므로 서버는 보낸 사람에게 되돌려 보내지 않는다."""
        a, a_uid = self.lobby(b"alpha")
        b, b_uid = self.lobby(b"bravo")
        self.frames(a), self.frames(b)                              # 유저 목록·입장 알림 비우기
        text = "안녕".encode("cp949")
        a.sendall(struct.pack("<BHH", 19, 0, 5 + 5 + len(text) + 1) + b"\0" + struct.pack("<I", 999) + text + b"\0")
        got_b = [f for f in self.frames(b) if f[0] == 19]
        got_a = [f for f in self.frames(a) if f[0] == 19]
        self.assertEqual(got_a, [])                                 # 보낸 사람: 없음
        self.assertEqual(len(got_b), 1)                             # 다른 사람: 한 번
        self.assertEqual(got_b[0][2], b"\0" + struct.pack("<I", a_uid) + text + b"\0")   # 보낸 사람 번호는 서버가 넣는다
        self.assertNotEqual(a_uid, b_uid)

    def test_lobby_connection_survives_a_long_match(self):
        """대전 중에는 로비로 아무것도 보내지 않는다. 원본은 600초 무소식이면 끊어서, 경기 뒤 로비의 유저 목록이 비었다."""
        self.assertGreaterEqual(nas.IDLE_TIMEOUT, 3 * 3600)
        self.assertIsNot(nas.ArenaLobby.connection, nas.Lobby.connection)
        source = Path(nas.__file__).read_text(encoding="utf-8")
        self.assertIn("timeout=IDLE_TIMEOUT", source)
        self.assertNotIn("timeout=600", source)
        a, a_uid = self.lobby(b"alpha")
        self.frames(a)
        with mock.patch.object(nas, "IDLE_TIMEOUT", 0.6):           # 제한 시간이 정말 이 값으로 정해지는지
            b, b_uid = self.lobby(b"bravo")
            self.frames(b, 0.2)
            time.sleep(1.2)
            gone = [f for f in self.frames(a) if f[0] == 15 and f[2][:1] == b"\x01"]
            self.assertEqual(len(gone), 1)                          # bravo 가 끊겨 목록에서 빠짐 (action 1)
            self.assertEqual(struct.unpack_from("<I", gone[0][2], 33)[0], b_uid)
        # 기본 제한에서는 조용히 있어도 끊기지 않고, 로비로 돌아와 목록을 다시 청하면 받는다
        time.sleep(1.0)
        a.sendall(struct.pack("<BHH", 14, 0, 5))
        users = [f for f in self.frames(a) if f[0] == 15]
        self.assertEqual(len(users), 1)
        self.assertEqual(users[0][1], 1)                            # 한 명 (alpha 자신)
        self.assertEqual(users[0][2][0], 0)                         # action 0 = 추가
        self.assertIn(b"alpha", users[0][2])
        sock = mock.Mock()
        writer = mock.Mock(get_extra_info=lambda name: sock)
        nas.ArenaLobby.keepalive(writer)
        self.assertIn(mock.call(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1), sock.setsockopt.call_args_list)

    def test_room_relay(self):
        self.srv.room("127.0.0.2", "127.0.0.3")
        ask = self.tcp("127.0.0.3")
        ask.sendall(b"IOPR1 ASK 127.0.0.2\n")
        self.assertEqual(line(ask), "NO")                              # 방장이 아직 중계에 등록하지 않음 → 직접 접속
        host = self.tcp("127.0.0.2")
        host.sendall(b"IOPR1 HOST\n")
        self.assertEqual(line(host), "OK 127.0.0.2")
        ask = self.tcp("127.0.0.3")
        ask.sendall(b"IOPR1 ASK 127.0.0.2\n")
        self.assertEqual(line(ask), "YES")
        stranger = self.tcp("127.0.0.4")                               # 같은 방이 아닌 사람
        stranger.sendall(b"IOPR1 JOIN 127.0.0.2\n")
        self.assertEqual(line(stranger), "NO")
        joiner = self.tcp("127.0.0.3")
        joiner.sendall(b"IOPR1 JOIN 127.0.0.2\n")
        number, who = re.fullmatch(r"OPEN (\d+) (\S+)", line(host)).groups()
        self.assertEqual(who, "127.0.0.3")
        data = self.tcp("127.0.0.2")
        data.sendall(f"IOPR1 DATA {number}\n".encode())
        self.assertEqual(line(joiner), "OK 127.0.0.3")
        joiner.sendall(b"\x01\x02join packet")
        self.assertEqual(data.recv(64), b"\x01\x02join packet")
        data.sendall(b"table" * 3000)
        got = b""
        while len(got) < 15000:
            got += joiner.recv(65536)
        self.assertEqual(got, b"table" * 3000)
        joiner.close()
        self.assertEqual(data.recv(16), b"")                           # 한쪽이 끊으면 반대쪽도 끊긴다

    def test_hole_punch_rendezvous_only_for_room_mates(self):
        self.srv.room("127.0.0.2", "127.0.0.3")
        to = ("127.0.0.1", self.srv.ports["p2p"])
        a, b, c = self.udp("127.0.0.2"), self.udp("127.0.0.3"), self.udp("127.0.0.4")
        for s in (a, b, c):
            s.sendto(MAGIC + b"\x01\x01", to)
            reply = s.recvfrom(64)[0]
            self.assertEqual(reply[:5], MAGIC + b"\x81")
            self.assertEqual(reply[5:], socket.inet_aton(s.getsockname()[0]) + struct.pack("!H", s.getsockname()[1]))
        a.sendto(MAGIC + b"\x02" + socket.inet_aton("127.0.0.3"), to)
        self.assertEqual(a.recvfrom(64)[0], MAGIC + b"\x82" + socket.inet_aton("127.0.0.3")
                         + socket.inet_aton("127.0.0.3") + struct.pack("!H", b.getsockname()[1]))
        self.assertEqual(b.recvfrom(64)[0], MAGIC + b"\x83" + socket.inet_aton("127.0.0.2")
                         + socket.inet_aton("127.0.0.2") + struct.pack("!H", a.getsockname()[1]))
        a.sendto(MAGIC + b"\x10" + socket.inet_aton("127.0.0.3") + b"game data", to)
        self.assertEqual(b.recvfrom(64)[0], MAGIC + b"\x11" + socket.inet_aton("127.0.0.2") + b"game data")
        c.sendto(MAGIC + b"\x02" + socket.inet_aton("127.0.0.3"), to)                # 같은 방이 아님
        self.assertEqual(c.recvfrom(64)[0], MAGIC + b"\x84" + socket.inet_aton("127.0.0.3"))

    def test_file_list_for_original_launcher(self):
        """원본 런처의 fetch_manifest 가 읽는 형식. 목록이 없으면 '비교 안 함' → 통합런처가 비교를 건너뛴다."""
        from arena_games import iop_engine
        iop_engine._lenient_compare()
        import iop_sync
        remote = iop_sync.fetch_manifest("127.0.0.1", self.srv.ports["sync"])
        self.assertEqual(remote, {"protocol": 1, "files": {}, "arena_nas": True})
        local = {"protocol": 1, "files": {"data/gweapon.res": "aa", "iop.exe": "bb", "feature/hill_vision": 3}}
        self.assertEqual(iop_sync.compare(local, remote), 2)
        with self.assertRaises(ValueError):                             # 보통 서버(A PC)와는 예전처럼 비교한다
            iop_sync.compare(local, {"protocol": 1, "files": {"data/gweapon.res": "zz"}})
        # 공용 서버는 파일 목록 포트가 막혀 있어도 된다 (다른 서버는 예전처럼 오류)
        closed = socket.socket()
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        closed.close()
        with self.assertRaises(OSError):
            iop_sync.fetch_manifest("127.0.0.1", port)
        iop_engine.NAS_SERVERS.add("127.0.0.1")
        try:
            self.assertEqual(iop_sync.fetch_manifest("127.0.0.1", port), remote)
        finally:
            iop_engine.NAS_SERVERS.discard("127.0.0.1")
        (self.srv.tmp / "manifest.json").write_text(json.dumps(local), encoding="utf-8")
        self.assertEqual(iop_sync.fetch_manifest("127.0.0.1", self.srv.ports["sync"]), local)

    def test_accounts_open_without_file_locking(self):
        """NAS 공유 폴더: 다른 연결이 잠금을 쥔 채여도("database is locked") 열리고, 원본 로그인 규칙은 그대로."""
        import sqlite3
        path = self.srv.tmp / "locked.sqlite3"
        holder = sqlite3.connect(path)
        holder.execute("CREATE TABLE IF NOT EXISTS accounts (id INTEGER PRIMARY KEY, name BLOB UNIQUE, salt BLOB, digest BLOB)")
        holder.commit()
        holder.execute("BEGIN EXCLUSIVE")                             # 풀리지 않는 잠금 흉내
        try:
            accounts = nas.NasAccounts(path)
            self.assertEqual(accounts.authenticate(b"seo", b"pw", register=True)[0], 10)
            self.assertEqual(accounts.authenticate(b"seo", b"pw")[0], 10)
            self.assertEqual(accounts.authenticate(b"seo", b"bad")[0], 2)
            self.assertEqual(accounts.authenticate(b"seo", b"pw", register=True)[0], 4)
            accounts.db.close()
        finally:
            holder.rollback()
            holder.close()
        again = nas.NasAccounts(path)                                 # 다시 시작해도 계정이 남아 있다
        self.assertEqual(again.authenticate(b"seo", b"pw")[0], 10)
        again.db.close()

    # ── 전적 (서버 1.3) ──
    def play(self, a, b, title=b"1:1 go"):
        """a 가 방을 만들고 b 가 들어온 뒤 a 가 경기를 시작한다."""
        body = bytearray(73)
        struct.pack_into("<H", body, 1, 4801)
        body[3:3 + len(title)] = title
        body[72] = 2
        a.sendall(struct.pack("<BHH", 7, 0, 5 + len(body)) + bytes(body))
        made = [f for f in self.frames(a) if f[0] == 8][0]
        self.assertEqual(made[1], 1)
        rid = struct.unpack_from("<I", made[2])[0]
        b.sendall(struct.pack("<BHH", 10, 0, 5 + 52) + struct.pack("<I", rid) + b"\0" * 48)
        self.assertEqual([f[1] for f in self.frames(b) if f[0] == 11], [1])
        a.sendall(struct.pack("<BHH", 12, 1, 5))                    # 방장: 경기 시작
        self.frames(a), self.frames(b)

    def matches(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.srv.ports['http']}/matches.json", timeout=5) as r:
            return json.load(r)

    def test_match_results_are_recorded(self):
        """게임이 보내는 결과(kind 13: 0 승리, 1 패배)를 matches.json 에 적는다 — 전적 사이트가 읽는 형식."""
        a, _ = self.lobby(b"alpha")
        b, _ = self.lobby(b"bravo")
        self.frames(a), self.frames(b)
        self.play(a, b)
        self.assertEqual(self.matches(), [])                        # 결과가 오기 전에는 적지 않는다
        a.sendall(struct.pack("<BHH", 13, 0, 5 + 13) + b"\0" * 13)
        b.sendall(struct.pack("<BHH", 13, 1, 5 + 13) + b"\0" * 13)
        seen = self.frames(b)
        rows = self.matches()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["players"], row["room"]), (["alpha", "bravo"], "1:1 go"))
        self.assertEqual({n: r["code"] for n, r in row["results"].items()}, {"alpha": 1, "bravo": 2})
        self.assertTrue(row["time"] and row["started"] and row["id"])
        self.assertEqual(json.loads((self.srv.tmp / "matches.json").read_text(encoding="utf-8")), rows)
        # 로비 유저 목록의 승·패 숫자 (원본은 늘 0)
        users = {rec[7:28].split(b"\0")[0]: struct.unpack_from("<HH", rec, 1) for f in seen if f[0] == 15
                 for rec in [f[2][i:i + 37] for i in range(0, len(f[2]), 37)]}
        self.assertEqual(users.get(b"alpha"), (1, 0))
        # 같은 결과를 또 보내도 한 번만
        a.sendall(struct.pack("<BHH", 13, 0, 5 + 13) + b"\0" * 13)
        self.frames(a)
        self.assertEqual(len(self.matches()), 1)
        self.assertEqual(self.srv.lobby.matches.record_of("ALPHA"), (1, 0))

    def test_result_of_a_player_who_left_is_filled_in(self):
        """1:1 에서 한쪽이 결과를 보내지 않고 나가면 상대 결과의 반대로 채운다 (dis)."""
        a, _ = self.lobby(b"alpha")
        b, _ = self.lobby(b"bravo")
        self.frames(a), self.frames(b)
        self.play(a, b)
        a.sendall(struct.pack("<BHH", 13, 0, 5 + 13) + b"\0" * 13)
        self.frames(a)
        b.close()
        time.sleep(0.4)
        res = self.matches()[0]["results"]
        self.assertEqual((res["alpha"]["code"], res["bravo"]["code"], res["bravo"].get("dis")), (1, 2, True))

    def test_results_survive_a_restart(self):
        path = self.srv.tmp / "m.json"
        m = nas.Matches(path)

        class R:
            rid, title = 3, "방".encode("cp949")
            members = [Client(None, "1.1.1.1", uid=1, name=b"alpha"), Client(None, "1.1.1.2", uid=2, name=b"bravo")]
        self.assertIsNotNone(m.start(R))
        self.assertEqual(m.report(2, 0), "bravo")
        self.assertIsNone(m.report(2, 0))
        again = nas.Matches(path)
        self.assertEqual((again.record_of("bravo"), again.record_of("alpha"), again.rows[0]["room"]), ((1, 0), (0, 0), "방"))
        R.members = R.members[:1]
        self.assertIsNone(m.start(R))                               # 혼자 한 경기는 기록하지 않는다

    def test_status_json(self):
        self.srv.room("127.0.0.2", "127.0.0.3")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.srv.ports['http']}/healthz", timeout=5) as r:
            body = json.load(r)
        self.assertEqual((body["ok"], body["online"], body["rooms"]), (True, 2, 1))


@unittest.skipUnless(HAVE_BIN, "iopp2p 시험 파일 없음 (python arena_games/iop_p2p/build.py, Windows)")
class Iopp2pLiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="iopp2p_"))
        self.records = records = []                       # 서버 기록 (실패했을 때 함께 보여 준다)

        class Keep(nas.logging.Handler):
            def emit(self, record):
                records.append(time.strftime("%H:%M:%S ") + record.getMessage())
        self.handler = Keep()
        nas.LOG.addHandler(self.handler)
        nas.LOG.setLevel(nas.logging.INFO)
        self.srv = NasServer()

    def tearDown(self):
        self.srv.close()
        nas.LOG.removeHandler(self.handler)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def play(self, enabled=1, extra=None, ms=7000):
        dirs = []
        for name, ip in (("host", "127.0.0.2"), ("join", "127.0.0.3")):
            d = self.tmp / name
            d.mkdir()
            for f in FILES:
                shutil.copy(TEST_BIN / f, d)
            conf = {"enabled": enabled, "server": f"127.0.0.1:{self.srv.ports['p2p']}",
                    "relay_port": self.srv.ports["relay"], "allow_loopback": 1, "test_bind": ip, **(extra or {})}
            (d / "iopp2p.ini").write_text("[iopp2p]\n" + "".join(f"{k}={v}\n" for k, v in conf.items()))
            dirs.append(d)
        host = subprocess.Popen([str(dirs[0] / "harness.exe"), "host", "127.0.0.2", str(ms)], cwd=dirs[0],
                                stdout=subprocess.PIPE, text=True)
        time.sleep(2.0)                                            # 방장이 중계에 등록할 시간
        join = subprocess.Popen([str(dirs[1] / "harness.exe"), "join", "127.0.0.3", "127.0.0.2", str(ms)],
                                cwd=dirs[1], stdout=subprocess.PIPE, text=True)
        out_h, _ = host.communicate(timeout=60)
        out_j, _ = join.communicate(timeout=60)

        def log(d):
            p = d / "iopp2p.log"
            return p.read_text(encoding="latin-1") if p.exists() else ""
        return out_h, out_j + "\n[server]\n" + "\n".join(self.records), log(dirs[0]), log(dirs[1])

    @staticmethod
    def got(out, src):
        return sorted(int(n) for n in re.findall(rf"recv {re.escape(src)} msg (\d+)", out))

    def test_room_through_relay_and_udp_hole_punch(self):
        self.srv.room("127.0.0.2", "127.0.0.3")
        out_h, out_j, log_h, log_j = self.play()
        both = out_h + log_h + out_j + log_j
        # 방(TCP): 서버 중계로 이어지고, 게임은 서로의 공인 주소를 본다
        self.assertIn("connect 0", out_j, both)
        self.assertIn("joined host 127.0.0.2 through the server", log_j, both)
        self.assertIn("accept 127.0.0.3", out_h, both)                 # 실제 연결은 127.0.0.1 (중계 다리)
        self.assertIn("peer 127.0.0.3:", out_h, both)
        self.assertIn("self 127.0.0.2:4801", out_h, both)              # 방장 자기 주소 = 서버가 본 주소
        self.assertIn("peer 127.0.0.2:4801", out_j, both)
        self.assertIn("self 127.0.0.3:", out_j, both)
        self.assertIn("tcp hello", out_h, both)
        self.assertIn("tcp welcome", out_j, both)
        # 게임(UDP 4802): 홀펀칭으로 직접
        self.assertEqual(self.got(out_j, "127.0.0.2:4802"), list(range(6)), both)
        self.assertEqual(self.got(out_h, "127.0.0.3:4802"), list(range(6)), both)
        self.assertIn("-> direct", log_h + log_j, both)
        self.assertNotIn("RKP2", out_h + out_j)

    def test_udp_relay_when_peers_cannot_reach_each_other(self):
        self.srv.room("127.0.0.2", "127.0.0.3")
        out_h, out_j, log_h, log_j = self.play(extra={"test_block_peers": 1})
        both = out_h + log_h + out_j + log_j
        self.assertEqual(self.got(out_j, "127.0.0.2:4802"), list(range(6)), both)
        self.assertEqual(self.got(out_h, "127.0.0.3:4802"), list(range(6)), both)
        self.assertIn("punch -> relay", log_h + log_j, both)

    def test_disabled_is_transparent(self):
        out_h, out_j, log_h, log_j = self.play(enabled=0)
        both = out_h + log_h + out_j + log_j
        self.assertIn("connect 0", out_j, both)
        self.assertIn("accept 127.0.0.", out_h, both)                  # 손대지 않은 직접 접속
        self.assertNotIn("through the server", log_h + log_j, both)
        self.assertIn("tcp welcome", out_j, both)
        # (시험 환경: 직접 접속의 출발 주소가 127.0.0.1 이라 방장은 그쪽으로 UDP 를 보낸다 — 참가자→방장만 확인)
        self.assertEqual(self.got(out_h, "127.0.0.3:4802"), list(range(6)), both)

    def test_host_not_on_relay_is_joined_directly(self):
        # 같은 방이 아니면(서버가 모르는 방) 중계하지 않는다 → 예전처럼 직접 접속
        out_h, out_j, log_h, log_j = self.play()
        both = out_h + log_h + out_j + log_j
        self.assertIn("connect 0", out_j, both)
        self.assertIn("is not on the relay -> direct", log_j, both)
        self.assertIn("tcp welcome", out_j, both)


if __name__ == "__main__":
    unittest.main()
