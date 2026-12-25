"""삼국통일 로비 서버 (arena_games/samguk_server.py — 원본 C# LobbyServer 이식): 게임 흉내 클라이언트로 규약을 확인한다.
SAMGUK_GAME_EXE=<원본 SamKook.exe> 를 주면 서버 응답을 실제 게임의 받는 코드(0x43BE20)에 넣어 본다 (원본 lobby_client_test.py 와 같은 방식)."""
import asyncio
import filecmp
import json
import os
import socket
import struct
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_games import samguk_server as S  # noqa: E402

GAME_EXE = os.environ.get("SAMGUK_GAME_EXE", "")


def packet(command, body=b""):
    return bytes([0xE1, command]) + struct.pack("<H", 4 + len(body)) + body


class Client:
    """게임이 하는 대로: 접속 → 0x31 → 05 → 2A(계정) → 36 → 29(증명) → 0B → 0C."""

    def __init__(self, port):
        self.port = port
        self.buffer = b""

    async def open(self):
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", self.port)
        assert await self.read() == bytes([0xE1, 0x05, 0x04, 0x00])
        self.writer.write(b"\x31")
        return self

    async def read(self, timeout=3):
        while True:
            if len(self.buffer) >= 4:
                n = struct.unpack_from("<H", self.buffer, 2)[0]
                if len(self.buffer) >= n:
                    out, self.buffer = self.buffer[:n], self.buffer[n:]
                    return out
            data = await asyncio.wait_for(self.reader.read(4096), timeout)
            if not data:
                raise ConnectionError("closed")
            self.buffer += data

    async def ask(self, command, body=b""):
        self.writer.write(packet(command, body))
        return await self.read()

    async def silent(self, command, body=b""):
        self.writer.write(packet(command, body))
        await self.writer.drain()
        await asyncio.sleep(0.05)

    async def login(self, name, verifier=bytes(range(1, 17)), token=b"\x09\x08\x07\x06", create=True, wrong=False):
        answer = await self.ask(0x05)
        assert answer[1] == 0x28
        challenge = answer[4:8]
        if create:
            created = await self.ask(0x2A, verifier + token + name.encode("cp949") + b"\0")
            if created[4] != 1:
                return False
        assert (await self.ask(0x36, b"\0" * 8))[:2] == bytes([0xE1, 0x36])
        mine = b"\x11\x22\x33\x44"
        proof = S.legacy_hash(mine + challenge + (bytes(16) if wrong else verifier) + token)
        return (await self.ask(0x29, mine + challenge + proof + name.encode("cp949") + b"\0"))[4] == 1

    async def enter(self):
        assert (await self.ask(0x0B))[4:] == b"FreeNet\0\0"
        event = await self.ask(0x0C)
        assert event[1] == 0x0F and event[4] == 7 and event[28:] == b"\0FreeNet\0"

    def close(self):
        self.writer.close()


def room_request(name, info, password=b"", operation=0, kind=3):
    head = bytearray(20)
    struct.pack_into("<i", head, 0, operation)
    struct.pack_into("<H", head, 8, kind)                  # 패킷 12 번째 = 게임 종류 (방 목록 줄 맨 앞으로 간다)
    return bytes(head) + name.encode("cp949") + b"\0" + password + b"\0" + info.encode("cp949") + b"\0"


class ServerCase(unittest.IsolatedAsyncioTestCase):
    limits = False

    async def asyncSetUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lobby = S.Lobby(S.AccountStore(self.tmp / "accounts.db"), limits=self.limits)
        ready = asyncio.get_running_loop().create_future()
        self.task = asyncio.create_task(S.serve(self.lobby, "127.0.0.1", 0, 0, ready.set_result))
        self.servers = await ready
        self.port = self.servers[0].sockets[0].getsockname()[1]
        self.clients = []

    async def asyncTearDown(self):
        for c in self.clients:
            c.close()
        self.task.cancel()
        try:
            await self.task
        except asyncio.CancelledError:
            pass

    async def client(self):
        c = await Client(self.port).open()
        self.clients.append(c)
        return c


class LobbyTest(ServerCase):
    async def test_account_login_channel(self):
        a = await self.client()
        self.assertTrue(await a.login("Hong"))
        await a.enter()
        self.assertEqual(self.lobby.online(), 1)
        # 같은 이름·같은 값으로 다시 만들면 성공(재전송), 다른 값이면 거부, 틀린 증명은 로그인 실패
        b = await self.client()
        self.assertTrue(await b.login("hong"))
        c = await self.client()
        self.assertFalse(await c.login("HONG", verifier=bytes(range(2, 18))))
        d = await self.client()
        self.assertFalse(await d.login("Hong", create=False, wrong=True))
        # 계정 파일은 원본 accounts.db 와 같은 형식 (base64 이름, 검증값·토큰 hex 대문자)
        line = (self.tmp / "accounts.db").read_text(encoding="utf-8").strip()
        self.assertEqual(line, "aG9uZw==\t0102030405060708090A0B0C0D0E0F10\t09080706")

    async def test_wrong_server_nonce_is_refused(self):
        a = await self.client()
        self.assertTrue(await a.login("first"))
        b = await self.client()
        await b.ask(0x05)
        proof = S.legacy_hash(b"\x11\x22\x33\x44" + b"\0\0\0\0" + bytes(range(1, 17)) + b"\x09\x08\x07\x06")
        self.assertEqual((await b.ask(0x29, b"\x11\x22\x33\x44" + b"\0\0\0\0" + proof + b"first\0"))[4], 0)

    async def test_chat_reaches_everyone_in_the_channel(self):
        a, b, c = await self.client(), await self.client(), await self.client()
        for cl, name in ((a, "aaa"), (b, "bbb"), (c, "ccc")):
            self.assertTrue(await cl.login(name))
        await a.enter()
        await b.enter()                                       # c 는 채널에 들어가지 않았다
        a.writer.write(packet(0x0E, "안녕하세요".encode("cp949") + b"\0"))
        for cl in (a, b):
            event = await cl.read()
            self.assertEqual((event[1], event[4]), (0x0F, 5))
            self.assertEqual(event[28:], "aaa\0안녕하세요\0".encode("cp949"))
        with self.assertRaises(asyncio.TimeoutError):
            await c.read(0.2)
        # 로그인하지 않은 접속의 채팅은 버린다
        d = await self.client()
        d.writer.write(packet(0x0E, b"hi\0"))
        with self.assertRaises(asyncio.TimeoutError):
            await a.read(0.2)

    async def test_room_create_list_release(self):
        host, guest = await self.client(), await self.client()
        self.assertTrue(await host.login("hostuser"))
        self.assertTrue(await guest.login("guest"))
        await host.enter()
        await guest.enter()
        self.assertEqual((await host.ask(0x08, room_request("Test room", "hostuser Map01")))[4], 1)
        # 다른 사람이 같은 이름으로 만들면 거부, 방장이 고치기(12)는 승인
        self.assertEqual((await guest.ask(0x08, room_request("test ROOM", "guest Map02")))[4], 0)
        self.assertEqual((await host.ask(0x08, room_request("Test room", "hostuser Map03", operation=12)))[4], 1)
        rooms = await guest.ask(0x09, bytes(12) + struct.pack("<i", 20))
        self.assertEqual(struct.unpack_from("<I", rooms, 4)[0], 1)
        row = rooms[8:]
        self.assertEqual((row[0], row[8], row[24]), (3, 2, 4))
        self.assertEqual(row[12:16], bytes([127, 0, 0, 1]))
        self.assertEqual(row[32:], b"Test room\0\0hostuser Map03\0")
        # 암호 방은 목록에 내보내지 않는다, 로그인하지 않은 사람에게는 빈 목록
        self.assertEqual((await guest.ask(0x08, room_request("secret", "guest Map02", password=b"pw")))[4], 1)
        self.assertEqual(struct.unpack_from("<I", await host.ask(0x09, bytes(12) + struct.pack("<i", 20)), 4)[0], 1)
        stranger = await self.client()
        self.assertEqual(struct.unpack_from("<I", await stranger.ask(0x09, bytes(12) + struct.pack("<i", 20)), 4)[0], 0)
        self.assertEqual(struct.unpack_from("<I", await host.ask(0x09, bytes(12) + struct.pack("<i", 0)), 4)[0], 0)   # 0개 요청
        # 방 닫기(02) · 접속이 끊기면 방도 사라진다
        await host.silent(0x02)
        self.assertEqual(sorted(self.lobby.rooms), ["secret"])
        guest.close()
        await asyncio.sleep(0.1)
        self.assertEqual(self.lobby.rooms, {})

    async def test_garbage_does_not_stop_the_server(self):
        a = await self.client()
        a.writer.write(b"\x00\x01\x02" + bytes([0xE1, 0x05, 0xFF, 0xFF]) + b"zz" + packet(0x7F) + packet(0x08, b"\0" * 5))
        self.assertEqual((await a.read())[:2], bytes([0xE1, 0x08]))   # 형식이 틀린 방 만들기 = 거부(0)
        b = await self.client()
        self.assertTrue(await b.login("still"))

    async def test_host_behind_the_servers_router(self):
        """방장이 서버와 같은 공유기 안(사설 주소)이면 밖의 사람에게는 서버의 공인 주소를 준다."""
        host, inside, outside = (S.Session.__new__(S.Session) for _ in range(3))
        host.ip, inside.ip, outside.ip = "192.168.0.7", "192.168.0.9", "58.29.97.183"
        for s in (host, inside, outside):
            s.local_ip = "192.168.0.2"
        self.lobby.public_host = "nas.example"
        self.lobby._public = ("112.159.73.235", 1e18)
        self.assertEqual(self.lobby.host_address(host, outside), "112.159.73.235")
        self.assertEqual(self.lobby.host_address(host, inside), "192.168.0.7")
        host.ip = "211.248.245.185"
        self.assertEqual(self.lobby.host_address(host, outside), "211.248.245.185")
        self.assertEqual(self.lobby.host_address(host, inside), "211.248.245.185")


class LimitTest(ServerCase):
    limits = True

    async def test_account_and_login_limits(self):
        made = []
        for i in range(S.ACCOUNTS_PER_HOUR + 2):
            c = await self.client()
            made.append(await c.login(f"user{i}"))
            c.close()
        self.assertEqual(made, [True] * S.ACCOUNTS_PER_HOUR + [False, False])
        # 이미 있는 계정으로는 한도와 상관없이 들어간다
        c = await self.client()
        self.assertTrue(await c.login("user0"))
        for _ in range(S.AUTH_FAILS):
            c = await self.client()
            self.assertFalse(await c.login("user0", create=False, wrong=True))
            c.close()
        c = await self.client()
        self.assertFalse(await c.login("user0", create=False))    # 너무 많이 틀려 잠깐 막힘


class RelayTest(unittest.IsolatedAsyncioTestCase):
    """경기 중계 (천년의신화 서버와 같은 규약 — 게임 쪽 mmp2p 가 그대로 붙는다): 가상 IP, TCP 이어 주기, UDP, 방 찾기 요청."""

    async def asyncSetUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lobby = S.Lobby(S.AccountStore(self.tmp / "accounts.db"), limits=False)
        ready = asyncio.get_running_loop().create_future()
        self.task = asyncio.create_task(S.serve(self.lobby, "127.0.0.1", 0, 0, ready.set_result, relay_port=-1))
        await ready
        self.port = self.lobby.relay.port
        self.opened = []

    async def asyncTearDown(self):
        for w in self.opened:
            w.close()
        self.task.cancel()
        try:
            await self.task
        except asyncio.CancelledError:
            pass

    async def tcp(self, first: bytes):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.opened.append(writer)
        writer.write(first)
        return reader, writer

    async def control(self):
        reader, writer = await self.tcp(b"CTL 1\n")
        ok, vip, token, key, public = (await asyncio.wait_for(reader.readline(), 3)).decode().split()
        self.assertEqual((ok, public), ("OK", "127.0.0.1"))
        self.assertTrue(vip.startswith("10.207."))
        return {"reader": reader, "writer": writer, "vip": vip, "token": token, "key": bytes.fromhex(key)}

    async def udp(self, client, port):
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()

        class Proto(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                queue.put_nowait(data)
        transport, _ = await loop.create_datagram_endpoint(Proto, remote_addr=("127.0.0.1", self.port))
        self.opened.append(transport)
        transport.sendto(b"MMR\x01" + client["key"] + struct.pack(">H", port))
        self.assertEqual(await asyncio.wait_for(queue.get(), 3), b"MMR\x02")
        return transport, queue

    async def test_tcp_stream_between_two_players(self):
        a, b = await self.control(), await self.control()
        self.assertNotEqual(a["vip"], b["vip"])
        out_r, out_w = await self.tcp(f"OUT {a['token']} {b['vip']} 2300 61000\n".encode() + b"first bytes")
        word, number, source, source_port, to_port = (await asyncio.wait_for(b["reader"].readline(), 3)).decode().split()
        self.assertEqual((word, source, source_port, to_port), ("IN", a["vip"], "61000", "2300"))
        acc_r, acc_w = await self.tcp(f"ACC {b['token']} {number}\n".encode())
        self.assertEqual(await asyncio.wait_for(acc_r.read(100), 3), b"first bytes")
        acc_w.write(b"back")
        self.assertEqual(await asyncio.wait_for(out_r.read(100), 3), b"back")
        out_w.close()                                                   # 보낸 쪽이 닫으면 받는 쪽도 닫힌다
        self.assertEqual(await asyncio.wait_for(acc_r.read(100), 3), b"")
        self.assertEqual(self.lobby.status()["relay"]["streams"], 1)

    async def test_stream_needs_the_right_player(self):
        a, b, c = await self.control(), await self.control(), await self.control()
        await self.tcp(f"OUT {a['token']} {b['vip']} 2300 61000\n".encode())
        number = (await asyncio.wait_for(b["reader"].readline(), 3)).decode().split()[1]
        thief_r, _ = await self.tcp(f"ACC {c['token']} {number}\n".encode())      # 다른 사람이 가로채려 함
        self.assertEqual(await asyncio.wait_for(thief_r.read(10), 3), b"")
        bad_r, _ = await self.tcp(f"OUT {'0' * 32} {b['vip']} 2300 1\n".encode())  # 모르는 토큰
        self.assertEqual(await asyncio.wait_for(bad_r.read(10), 3), b"")

    async def test_udp_between_two_players_and_early_packets(self):
        a, b = await self.control(), await self.control()
        ua, qa = await self.udp(a, 2350)
        # b 가 포트를 등록하기 전에 온 것은 맡아 두었다가 등록되는 즉시 넘긴다 (DirectPlay 는 참가 요청 뒤에 UDP 를 묶는다)
        ua.sendto(b"MMR\x03" + a["key"] + socket.inet_aton(b["vip"]) + struct.pack(">HH", 2351, 2350) + b"early")
        await asyncio.sleep(0.1)
        ub, qb = await self.udp(b, 2351)
        self.assertEqual(await asyncio.wait_for(qb.get(), 3),
                         b"MMR\x04" + socket.inet_aton(a["vip"]) + struct.pack(">HH", 2350, 2351) + b"early")
        ub.sendto(b"MMR\x03" + b["key"] + socket.inet_aton(a["vip"]) + struct.pack(">HH", 2350, 2351) + b"answer")
        self.assertEqual((await asyncio.wait_for(qa.get(), 3))[12:], b"answer")
        ua.sendto(b"MMR\x03" + b"\0\0\0\0" + socket.inet_aton(b["vip"]) + struct.pack(">HH", 2351, 2350) + b"x")   # 모르는 키
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(qb.get(), 0.3)

    async def test_enum_goes_to_players_at_that_address(self):
        host, joiner = await self.control(), await self.control()
        await self.udp(host, 2350)                                       # DirectPlay 를 연 게임만 받는다
        joiner["writer"].write(b"ENUM 127.0.0.1 3400b0fa\n")
        self.assertEqual((await asyncio.wait_for(host["reader"].readline(), 3)).decode().split(),
                         ["ENUM", joiner["vip"], "3400b0fa"])
        self.assertEqual((await asyncio.wait_for(joiner["reader"].readline(), 3)).decode().split(),
                         ["ENUMR", "127.0.0.1", "1", host["vip"]])
        joiner["writer"].write(b"ENUM 9.9.9.9 00\n")                    # 그 주소에 중계를 쓰는 게임이 없다 → 게임이 직접 보낸다
        self.assertEqual((await asyncio.wait_for(joiner["reader"].readline(), 3)).decode().split(), ["ENUMR", "9.9.9.9", "0"])
        joiner["writer"].write(b"PING\n")
        self.assertEqual(await asyncio.wait_for(joiner["reader"].readline(), 3), b"PONG\n")

    def test_enum_targets_by_address(self):
        """방 목록이 알려 준 방장 주소 ↔ 중계가 본 주소: 같은 주소, 서버와 같은 공유기 안의 방장(사설 주소 ↔ 서버 공인 주소),
        로비와 중계가 다른 주소로 보이는 방장(통신사 공유 주소)."""
        class Sess:
            def __init__(self, ip):
                self.ip = ip

        class C:
            def __init__(self, ip, udp=True):
                self.public_ip, self.udp = ip, {2350: 1} if udp else {}
        lobby = S.Lobby(S.AccountStore(self.tmp / "a.db"), public_host="nas.example")
        lobby._public = ("112.159.73.235", 1e18)
        relay = S.Relay(lobby)
        joiner, same, inside, elsewhere, idle = C("1.1.1.1"), C("3.3.3.3"), C("192.168.0.7"), C("9.9.9.9"), C("3.3.3.3", udp=False)
        relay.clients = {"a": joiner, "b": same, "c": inside, "e": idle}
        self.assertEqual(relay.enum_targets(joiner, "3.3.3.3"), [same])                  # DirectPlay 를 안 연 접속(idle)은 빼고
        self.assertEqual(relay.enum_targets(joiner, "112.159.73.235"), [inside])         # 서버와 같은 공유기 안의 방장
        self.assertEqual(relay.enum_targets(joiner, "192.168.0.7"), [inside])
        self.assertEqual(relay.enum_targets(joiner, "7.7.7.7"), [])
        # 방장의 로비 주소(2.2.2.2)와 중계 주소(9.9.9.9)가 다르다 → 로비 주소와 짝 없는 중계 접속에게
        host = Sess("2.2.2.2")
        lobby.sessions = [Sess("1.1.1.1"), host, Sess("3.3.3.3"), Sess("192.168.0.7")]
        lobby.rooms = {"room": ("room", host)}
        relay.clients["d"] = elsewhere
        self.assertEqual(relay.enum_targets(joiner, "2.2.2.2"), [elsewhere])
        self.assertEqual(relay.enum_targets(joiner, "7.7.7.7"), [])                      # 로비에 그런 방장이 없으면 보내지 않는다


class StatusTest(unittest.IsolatedAsyncioTestCase):
    async def test_healthz(self):
        tmp = Path(tempfile.mkdtemp())
        lobby = S.Lobby(S.AccountStore(tmp / "accounts.db"))
        server = await asyncio.start_server(lambda r, w: S.http_status(lobby, r, w), "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            fetch = lambda path: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5).read())  # noqa: E731
            data = await asyncio.to_thread(fetch, "/healthz")
            self.assertEqual((data["ok"], data["online"], data["rooms"], data["version"]), (True, 0, 0, S.VERSION))
            self.assertIsNone(data["relay"])                               # 중계를 끈 서버
        finally:
            server.close()


class LocalServerTest(unittest.TestCase):
    def test_start_and_stop_in_a_thread(self):
        import socket
        tmp = tempfile.mkdtemp()
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        server = S.LocalServer(tmp, port)
        server.start()
        try:
            self.assertTrue(server.running)
            with socket.create_connection(("127.0.0.1", port), timeout=3) as c:
                self.assertEqual(c.recv(4), bytes([0xE1, 0x05, 0x04, 0x00]))
        finally:
            server.stop()
        self.assertFalse(server.running)


class DeployCopyTest(unittest.TestCase):
    def test_nas_file_is_the_same_server(self):
        nas = ROOT / "deploy" / "samguk-live" / "app" / "samguk_nas_server.py"
        self.assertTrue(filecmp.cmp(nas, ROOT / "arena_games" / "samguk_server.py", shallow=False),
                        "arena_games/samguk_server.py 를 고쳤으면 deploy/samguk-live/app/samguk_nas_server.py 에도 복사")

    def test_hash_is_the_games_hash(self):
        # 원본 C# LegacyHash.Compute 의 결과 (mono 로 계산)
        self.assertEqual(S.legacy_hash(b"abc").hex(), "7a7af57b99e91bcce6dc75f981fe2255d6c878ab")
        self.assertEqual(S.legacy_hash(bytes(range(28))).hex(), "bc2974a7df5aa62bf66e8b6e114daf4c2c0b5532")
        self.assertEqual(S.legacy_hash(bytes(range(200))).hex(), "41f5cbcd7fa94af91ee0b6f704d5b91fcf4f8d14")


@unittest.skipUnless(GAME_EXE, "SAMGUK_GAME_EXE 없음")
class RealGameParserTest(ServerCase):
    """서버가 보낸 방 목록·채팅을 실제 게임의 받는 코드에 넣는다 (GUI 호출만 흉내)."""

    def run_game(self, response: bytes):
        import pefile
        from unicorn import UC_ARCH_X86, UC_HOOK_CODE, UC_MODE_32, Uc
        from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_EIP, UC_X86_REG_ESP
        u = Uc(UC_ARCH_X86, UC_MODE_32)
        u.mem_map(0x400000, 0x400000)
        u.mem_write(0x400000, pefile.PE(GAME_EXE).get_memory_mapped_image())
        u.mem_map(0x1000000, 0x100000)
        pkt, stack, done, allocated = 0x1000000, 0x1080000, 0x1090000, 0x1070000
        u.mem_write(pkt, response)
        u.mem_write(0x4782A8, struct.pack("<I", 2))
        u.mem_write(stack, struct.pack("<II", done, pkt))
        u.reg_write(UC_X86_REG_ESP, stack)
        u.mem_write(0x45F240, struct.pack("<I", 0x1092000))
        u.mem_write(0x45F214, struct.pack("<I", 0x1093000))
        seen = []

        def text(addr):
            out = bytearray()
            while True:
                c = u.mem_read(addr + len(out), 1)[0]
                if not c or len(out) > 1024:
                    return bytes(out)
                out.append(c)

        def hook(uc, addr, size, _):
            if addr not in (0x44C3F0, 0x416320, 0x44C4E0, 0x44C510, 0x1092000, 0x1093000):
                return
            sp = uc.reg_read(UC_X86_REG_ESP)
            pop, value = 4, 0
            if addr == 0x44C4E0:
                value = allocated
            if addr == 0x1093000:
                dest, fmt, user, body = struct.unpack("<IIII", uc.mem_read(sp + 4, 16))
                uc.mem_write(dest, text(user) + b"> " + text(body) + b"\0")
            if addr == 0x1092000:
                _hwnd, _control, msg, _w, lparam = struct.unpack("<IIIII", uc.mem_read(sp + 4, 20))
                pop = 24
                if msg == 0x180:
                    seen.append(text(lparam))
            uc.reg_write(UC_X86_REG_EIP, struct.unpack("<I", uc.mem_read(sp, 4))[0])
            uc.reg_write(UC_X86_REG_ESP, sp + pop)
            uc.reg_write(UC_X86_REG_EAX, value)
        u.hook_add(UC_HOOK_CODE, hook)
        u.emu_start(0x43BE20, done, count=50000)
        return seen, lambda off: text(allocated + off), bytes(u.mem_read(allocated + 8, 4))

    async def test_room_list_and_chat_are_shown_by_the_game(self):
        host, guest = await self.client(), await self.client()
        self.assertTrue(await host.login("testuser"))
        self.assertTrue(await guest.login("guest"))
        await host.enter()
        await guest.enter()
        self.assertEqual((await host.ask(0x08, room_request("Test room", "testuser Map01")))[4], 1)
        rooms = await guest.ask(0x09, bytes(12) + struct.pack("<i", 20))
        seen, at, address = self.run_game(rooms)
        self.assertEqual(seen, [b"Test room"])
        self.assertEqual((at(12), at(43), address), (b"testuser", b"Map01", bytes([127, 0, 0, 1])))
        guest.writer.write(packet(0x0E, "안녕하세요".encode("cp949") + b"\0"))
        seen, _, _ = self.run_game(await guest.read())
        self.assertEqual(seen, ["guest> 안녕하세요".encode("cp949")])


if __name__ == "__main__":
    unittest.main()
