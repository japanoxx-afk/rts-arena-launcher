"""태조왕건 홀펀칭 (wgp2p = 라크무 rkp2p 를 WG_Net.dll·UDP 6112 로 바꾼 것).

- 소스가 rkp2p 에서 만든 그대로인지 (tools/make_wgp2p.py --check)
- 설치: 수정 게임 폴더의 원래 WG_Net.dll 을 WGNetOrg.dll 로 두고 프록시·wgp2p.ini 를 넣는지
- Windows + 빌드된 시험 파일이 있으면: 두 시험 '게임'(wanggun_p2p/test/harness.exe)이 127.0.0.2/127.0.0.3 의
  UDP 6112 로 서로 보내고, 가짜 중개 서버(태조왕건 더미서버 2.2 와 같은 규약)를 거쳐 홀펀칭·중계되는지
"""
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import make_wgp2p  # noqa: E402
from arena_games import wanggun_holepunch as hp  # noqa: E402

TEST_BIN = ROOT / "arena_games" / "wanggun_p2p" / "test"
FILES = ("harness.exe", "WGNetOrg.dll", "WG_Net.dll")
HAVE_BIN = sys.platform == "win32" and all((TEST_BIN / f).is_file() for f in FILES)
MAGIC = b"RKP2"


class GeneratedSourceTest(unittest.TestCase):
    def test_matches_rkp2p(self):
        self.assertEqual(make_wgp2p.main(check=True), 0,
                         "rkp2p 가 바뀌었습니다: python tools/make_wgp2p.py 로 wanggun_p2p 를 다시 만드세요")

    def test_names_and_port(self):
        src = (ROOT / "arena_games" / "wanggun_p2p" / "wgp2p.c").read_text(encoding="utf-8")
        self.assertIn("#define GAME_PORT 6112", src)
        self.assertIn('"WGNetOrg.dll"', src)
        self.assertIn("WGNet_CreateUDPSocket", src)
        self.assertNotIn("TGNet", src)
        self.assertNotIn("11223", src)


class InstallTest(unittest.TestCase):
    ORIGINAL = b"MZ original WG_Net" + b"\0" * 64
    PROXY = b"MZ proxy " + hp.MARK + b"Buffer_Send2UDP" + b"\0" * 64

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / hp.DLL).write_bytes(self.ORIGINAL)
        self.patch = mock.patch.object(hp, "ORIGINAL_SHA256",
                                       {__import__("hashlib").sha256(self.ORIGINAL).hexdigest()})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_install_keeps_original_and_writes_ini(self):
        msg = hp.install(self.dir, True, "112.159.73.235", 9000, proxy=self.PROXY)
        self.assertIn("켜짐", msg)
        self.assertEqual((self.dir / hp.DLL).read_bytes(), self.PROXY)
        self.assertEqual((self.dir / hp.ORG).read_bytes(), self.ORIGINAL)
        self.assertEqual((self.dir / hp.INI).read_text(),
                         "[wgp2p]\nenabled=1\nserver=112.159.73.235:9000\nlog=1\n")
        self.assertEqual(hp.state(self.dir), "proxy")
        hp.install(self.dir, False, "112.159.73.235", 9000, proxy=self.PROXY)        # 다시: 끄기만
        self.assertIn("enabled=0", (self.dir / hp.INI).read_text())
        self.assertEqual((self.dir / hp.ORG).read_bytes(), self.ORIGINAL)

    def test_unknown_dll_is_left_alone(self):
        (self.dir / hp.DLL).write_bytes(b"MZ something else")
        with self.assertRaises(ValueError):
            hp.install(self.dir, True, "112.159.73.235", proxy=self.PROXY)
        self.assertEqual((self.dir / hp.DLL).read_bytes(), b"MZ something else")
        self.assertFalse((self.dir / hp.ORG).exists())

    def test_only_internet_servers(self):
        self.assertTrue(hp.internet("112.159.73.235"))
        for ip in ("26.157.67.215", "25.1.2.3", "192.168.0.10", "127.0.0.1", "nope"):
            self.assertFalse(hp.internet(ip), ip)


class FakeRendezvous:
    """태조왕건 더미서버 2.2 의 p2p_handle 과 같은 규약 (같은 방 = rooms 에 함께 있는 IP)."""

    def __init__(self, room_of):
        self.room_of = room_of                       # ip -> 방 이름
        self.ep = {}
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.stop = False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    @staticmethod
    def pack(ep):
        return socket.inet_aton(ep[0]) + struct.pack("!H", ep[1])

    def run(self):
        while not self.stop:
            try:
                data, addr = self.sock.recvfrom(4096)
            except OSError:
                continue
            if data[:4] != MAGIC or len(data) < 5:
                continue
            kind, body = data[4], data[5:]
            if kind == 0x01:
                self.ep[addr[0]] = addr
                self.sock.sendto(MAGIC + b"\x81" + self.pack(addr), addr)
                continue
            if kind not in (0x02, 0x10) or len(body) < 4:
                continue
            self.ep[addr[0]] = addr
            game_ip = socket.inet_ntoa(body[:4])
            same = self.room_of.get(addr[0]) is not None and self.room_of.get(addr[0]) == self.room_of.get(game_ip)
            other = self.ep.get(game_ip) if same else None
            if kind == 0x02:
                if other is None:
                    self.sock.sendto(MAGIC + b"\x84" + body[:4], addr)
                else:
                    self.sock.sendto(MAGIC + b"\x82" + body[:4] + self.pack(other), addr)
                    self.sock.sendto(MAGIC + b"\x83" + socket.inet_aton(addr[0]) + self.pack(addr), other)
            elif other is not None:
                self.sock.sendto(MAGIC + b"\x11" + socket.inet_aton(addr[0]) + body[4:], other)

    def close(self):
        self.stop = True
        self.thread.join(2)
        self.sock.close()


@unittest.skipUnless(HAVE_BIN, "wgp2p 시험 파일 없음 (python arena_games/wanggun_p2p/build.py, Windows)")
class Wgp2pLiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wgp2p_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def play(self, rooms, a_ini=None, b_ini=None, count=6, ms=8000):
        srv = FakeRendezvous(rooms)
        try:
            dirs = []
            for name, ini in (("a", a_ini), ("b", b_ini)):
                d = self.tmp / name
                d.mkdir()
                for f in FILES:
                    shutil.copy(TEST_BIN / f, d)
                conf = {"enabled": 1, "server": f"127.0.0.1:{srv.port}", "allow_loopback": 1, **(ini or {})}
                (d / "wgp2p.ini").write_text("[wgp2p]\n" + "".join(f"{k}={v}\n" for k, v in conf.items()))
                dirs.append(d)
            pa = subprocess.Popen([str(dirs[0] / "harness.exe"), "127.0.0.2", "127.0.0.3", str(count), str(ms)],
                                  cwd=dirs[0], stdout=subprocess.PIPE, text=True)
            pb = subprocess.Popen([str(dirs[1] / "harness.exe"), "127.0.0.3", "127.0.0.2", str(count), str(ms)],
                                  cwd=dirs[1], stdout=subprocess.PIPE, text=True)
            out_a, _ = pa.communicate(timeout=40)
            out_b, _ = pb.communicate(timeout=40)
        finally:
            srv.close()

        def log(d):
            p = d / "wgp2p.log"
            return p.read_text(encoding="latin-1") if p.exists() else ""
        return out_a, out_b, log(dirs[0]), log(dirs[1])

    @staticmethod
    def got(out, src):
        return sorted(int(n) for n in re.findall(rf"recv {re.escape(src)} msg (\d+)", out))

    def test_direct_after_punch(self):
        out_a, out_b, log_a, log_b = self.play({"127.0.0.2": "r", "127.0.0.3": "r"})
        self.assertEqual(self.got(out_b, "127.0.0.2:6112"), list(range(6)), out_b + log_b)
        self.assertEqual(self.got(out_a, "127.0.0.3:6112"), list(range(6)), out_a + log_a)
        self.assertIn("-> direct", log_a)
        self.assertNotIn("relay", log_a + log_b)
        self.assertNotIn("RKP2", out_a + out_b)

    def test_relay_when_peers_cannot_reach_each_other(self):
        out_a, out_b, log_a, log_b = self.play({"127.0.0.2": "r", "127.0.0.3": "r"},
                                               {"test_block_peers": 1}, {"test_block_peers": 1})
        self.assertEqual(self.got(out_b, "127.0.0.2:6112"), list(range(6)), out_b + log_b)
        self.assertEqual(self.got(out_a, "127.0.0.3:6112"), list(range(6)), out_a + log_a)
        self.assertIn("punch -> relay", log_a)

    def test_not_same_room_sends_as_before(self):
        out_a, out_b, log_a, log_b = self.play({"127.0.0.2": "r1", "127.0.0.3": "r2"})
        self.assertEqual(self.got(out_b, "127.0.0.2:6112"), list(range(6)), out_b + log_b)
        self.assertIn("query -> pass", log_a)

    def test_disabled_is_transparent(self):
        out_a, out_b, log_a, log_b = self.play({}, {"enabled": 0}, {"enabled": 0})
        self.assertEqual(self.got(out_b, "127.0.0.2:6112"), list(range(6)))
        self.assertEqual(self.got(out_a, "127.0.0.3:6112"), list(range(6)))


if __name__ == "__main__":
    unittest.main()
