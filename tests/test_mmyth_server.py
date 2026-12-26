"""천년의신화 NAS 서버 (deploy/mmyth-live): HQnet 로비 — 가입·로그인·목록·채팅·방·경기 결과(matches.json)."""
import asyncio
import json
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "deploy" / "mmyth-live" / "app"))

import mmyth_nas_server as srv  # noqa: E402


class Server:
    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mmyth_"))
        self.ready = threading.Event()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        if not self.ready.wait(10):
            raise RuntimeError("server did not start")

    def run(self):
        asyncio.set_event_loop(self.loop)

        def ready(ports, lobby):
            self.ports, self.lobby = ports, lobby
            self.ready.set()
        self.task = self.loop.create_task(srv.serve("127.0.0.1", self.tmp, lobby_port=0, http_port=0, ready=ready, relay_port=0))
        try:
            self.loop.run_until_complete(self.task)
        except asyncio.CancelledError:
            pass

    def close(self):
        self.loop.call_soon_threadsafe(self.task.cancel)
        self.thread.join(5)
        shutil.rmtree(self.tmp, ignore_errors=True)


class Game:
    """게임 흉내: 실제 게임이 보내는 순서대로 보낸다."""

    def __init__(self, test, port, chat=False):
        self.t = test
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        test.addCleanup(self.s.close)
        self.send(0x00, b"" if chat else srv.GAME_VERSION)
        test.assertEqual(self.read(), bytes([0x06, 0]))

    def send(self, kind, payload=b""):
        self.s.sendall(srv.frame(kind, payload))

    def read(self):
        head = b""
        while len(head) < 3:
            got = self.s.recv(3 - len(head))
            if not got:
                raise ConnectionError("closed")
            head += got
        size = struct.unpack_from("<H", head)[0]
        data = b""
        while len(data) < size - 3:
            data += self.s.recv(size - 3 - len(data))
        x = 0
        for b in data:
            x ^= b
        self.t.assertEqual(x, head[2], "XOR")
        self.t.assertLessEqual(size, srv.MAX_FRAME)
        return data

    def drain(self, wait=0.3):
        out = []
        self.s.settimeout(wait)
        try:
            while True:
                out.append(self.read())
        except (socket.timeout, TimeoutError):
            pass
        self.s.settimeout(5)
        return out

    def expect(self, kind):
        for _ in range(40):
            data = self.read()
            if data[0] == kind:
                return data
        self.t.fail(f"no 0x{kind:02x}")

    @staticmethod
    def cred(name, password):
        return srv.field(name, 21) + srv.field(password, 21)

    def join_channel(self):
        self.send(0x42, bytes(16))
        self.t.assertEqual(self.read(), bytes([0x92, 0]))
        self.t.assertEqual(self.read()[0], 0x04)

    def signup_login(self, name, password="pw"):
        self.join_channel()
        self.send(0x14, self.cred(name, password))
        self.t.assertEqual(self.expect(0x64), bytes([0x64, 0]))
        self.send(0x12, self.cred(name, password))
        self.t.assertEqual(self.expect(0x62), bytes([0x62, 0]))
        return self.drain()


class LobbyTest(unittest.TestCase):
    def setUp(self):
        self.srv = Server()
        self.addCleanup(self.srv.close)
        self.port = self.srv.ports["lobby"]

    def game(self, **kw):
        return Game(self, self.port, **kw)

    def http(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.srv.ports['http']}{path}", timeout=5) as r:
            return json.load(r)

    def test_wire_format(self):
        self.assertEqual(srv.frame(0x00, srv.GAME_VERSION), bytes.fromhex("0700ea000d29ce"))   # 실제 게임의 첫 패킷
        self.assertEqual(srv.frame(0x06, b"\0"), bytes.fromhex("0500060600"))
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(bytes.fromhex("0700ff000d29ce"))                 # XOR 틀림 → 끊는다
        self.assertEqual(s.recv(16), b"")

    def test_password_guessing_and_signup_flood_are_limited(self):
        a = self.game()
        a.join_channel()
        a.send(0x14, a.cred("주인", "real"))
        self.assertEqual(a.expect(0x64), bytes([0x64, 0]))
        b = self.game()
        b.join_channel()
        for _ in range(srv.FAIL_LIMIT):
            b.send(0x12, b.cred("주인", "guess"))
            self.assertEqual(b.expect(0x62), bytes([0x62, 3]))
        b.send(0x12, b.cred("주인", "real"))                                    # 잠깐 막힘: 맞아도 거절
        self.assertEqual(b.expect(0x62), bytes([0x62, 3]))
        for i in range(srv.SIGNUP_PER_HOUR):                                     # 위에서 하나 만들었음 → 마지막은 거절
            c = self.game()
            c.join_channel()
            c.send(0x14, c.cred(f"new{i}", "pw"))
            self.assertEqual(c.expect(0x64), bytes([0x64, 0 if i < srv.SIGNUP_PER_HOUR - 1 else 2]))

    def test_extended_hangul_name(self):
        """게임(Windows 한국어 = CP949)은 EUC-KR 밖의 한글(똠·햏 등)도 보낸다. 서버도 CP949 로 읽고 써야 한다 (1.11)."""
        name = "똠방햏자"
        raw = name.encode("cp949")
        with self.assertRaises(UnicodeDecodeError):                            # 1.10 까지: 읽지 못해 깨진 이름
            raw.decode("euc-kr")
        a = self.game()
        a.join_channel()
        a.send(0x14, raw.ljust(21, b"\0") + srv.field("pw", 21))
        self.assertEqual(a.expect(0x64), bytes([0x64, 0]))
        a.send(0x12, raw.ljust(21, b"\0") + srv.field("pw", 21))
        self.assertEqual(a.expect(0x62), bytes([0x62, 0]))
        self.assertEqual(srv.text(raw), name)
        self.assertEqual(srv.field(name, 21)[:len(raw)], raw)

    def test_signup_login_and_lobby_screen(self):
        a = self.game()
        a.join_channel()
        a.send(0x12, a.cred("왕건", "pw"))
        self.assertEqual(a.expect(0x62), bytes([0x62, 2]))                     # 없는 이름
        a.send(0x14, a.cred("왕건", "pw"))
        self.assertEqual(a.expect(0x64), bytes([0x64, 0]))
        a.send(0x12, a.cred("왕건", "틀림"))
        self.assertEqual(a.expect(0x62), bytes([0x62, 3]))                     # 비밀번호 다름
        a.send(0x12, a.cred("왕건", "pw"))
        self.assertEqual(a.expect(0x62), bytes([0x62, 0]))
        got = a.drain()
        kinds = [d[0] for d in got]
        self.assertLess(kinds.index(0x63), kinds.index(0x76))                  # 내 전적이 사용자 목록보다 먼저
        for k in (0x74, 0x75, 0x08, 0x68):
            self.assertIn(k, kinds)
        me = next(d for d in got if d[0] == 0x63)
        self.assertEqual(len(me), 52)
        self.assertEqual(srv.text(me[19:39]), "왕건")
        self.assertEqual(struct.unpack(">I", me[48:52])[0], srv.RANK_BASE)
        users = next(d for d in got if d[0] == 0x76)
        self.assertEqual((users[1], struct.unpack(">H", users[2:4])[0], len(users)), (0, 50, 54))
        self.assertEqual((srv.text(users[4:25]), users[52], users[53]), ("왕건", 0x0F, 0x0F))
        # 같은 이름으로 또 로그인 → 사용 중, 가입 중복 → 01
        b = self.game()
        b.join_channel()
        b.send(0x12, b.cred("왕건", "pw"))
        self.assertEqual(b.expect(0x62), bytes([0x62, 5]))
        b.send(0x14, b.cred("왕건", "x"))
        self.assertEqual(b.expect(0x64), bytes([0x64, 1]))
        self.assertEqual(self.http("/healthz")["online"], 1)

    def test_users_see_each_other_and_chat(self):
        a, b = self.game(), self.game()
        a.signup_login("alpha")
        seen = b.signup_login("bravo")
        users = next(d for d in seen if d[0] == 0x76 and d[1] == 0)
        names = [srv.text(users[4 + i:25 + i]) for i in range(0, len(users) - 4, 50)]
        self.assertEqual(names, ["alpha", "bravo"])                            # 자기 자신이 맨 끝
        joined = [d for d in a.drain() if d[0] == 0x76 and d[1] == 1]
        self.assertEqual(srv.text(joined[0][2:23]), "bravo")
        text = "안녕하세요".encode("euc-kr")
        a.send(0x02, struct.pack(">H", len(text) + 1) + b"\x02" + text + b"\0")
        chat = b.expect(0x02)
        self.assertEqual((srv.text(chat[2:23]), struct.unpack(">H", chat[23:25])[0], chat[25:]), ("alpha", len(text), text))
        a.send(0x02, struct.pack(">H", 30) + b"\x03" + srv.field("bravo", 21) + b"psst\0")     # 귓속말
        whisper = b.expect(0x02)
        self.assertEqual((whisper[1], whisper[25:]), (1, b"psst"))
        b.s.close()
        time.sleep(0.3)
        left = [d for d in a.drain() if d[0] == 0x76 and d[1] == 2]
        self.assertEqual(srv.text(left[0][2:23]), "bravo")
        self.assertEqual(self.http("/healthz")["online"], 1)

    def test_chat_socket_pairs_with_the_lobby_socket(self):
        a, b = self.game(), self.game()
        a.signup_login("alpha")
        b.signup_login("bravo")
        chat = self.game(chat=True)                                           # 채팅 전용 연결 (버전 없는 핸드셰이크)
        chat.send(0x12, srv.field("bravo", 21))
        self.assertEqual(chat.expect(0x62), bytes([0x62, 0]))
        a.drain(), b.drain()
        a.send(0x02, struct.pack(">H", 3) + b"\x02hi\0")
        self.assertEqual(chat.expect(0x02)[25:], b"hi")                        # 채팅은 채팅 연결로 온다
        self.assertEqual([d for d in b.drain() if d[0] == 0x02], [])
        self.assertEqual(a.expect(0x02)[25:], b"hi")                           # 보낸 사람에게도 온다 (게임이 서버가 준 글을 그린다)
        chat.send(0x02, struct.pack(">H", 3) + b"\x00yo\0")
        got = a.expect(0x02)
        self.assertEqual((srv.text(got[2:23]), got[25:]), ("bravo", b"yo"))

    def play(self, a, b, room="1:1 초보만"):
        a.send(0x19, srv.field(room, 21)[:20] + srv.field("", 21) + bytes([2]))
        self.assertEqual(a.expect(0x69), bytes([0x69, 0]))
        seen = b.drain()
        added = next(d for d in seen if d[0] == 0x75 and d[1] == 1)
        entry = added[2:]
        self.assertEqual(len(entry), 27)
        self.assertEqual((srv.text(entry[:20]), entry[20], entry[21], entry[22:26], entry[26]),
                         (room, 0, 0, socket.inet_aton("127.0.0.1")[::-1], 0x0D))             # 방장 주소는 뒤집어서
        # ↑ 게임은 '대기 중 + 비밀번호 없음(0) + 종류 0x0D·0x0E' 인 방에만 [참가] 단추를 그린다 (MMyth.exe 0x4A94D6~)
        counts = [d for d in seen if d[0] == 0x08][-1]
        self.assertEqual(struct.unpack(">HHH", counts[1:7])[2], 1)             # 총 개설방 수
        b.send(0x20, entry[:20] + srv.field("", 21) + entry[22:26])
        self.assertEqual(b.expect(0x70), bytes([0x70, 0]))
        a.send(0x22)                                                          # 방장이 경기 화면에 들어감
        moved = [d for d in b.drain() if d[0] == 0x75]
        self.assertEqual([(d[1], d[22]) for d in moved], [(2, 0), (1, 1)])    # 대기 중 칸에서 빼고 경기 중 칸에 넣는다
        return entry

    def test_password_room_entry(self):
        """비밀번호 방: 21번째 바이트 1(게임이 비밀번호 칸을 켠다) + 종류 0x0B·0x0C 여야 [참가] 단추가 나온다."""
        a, b = self.game(), self.game()
        a.signup_login("alpha")
        b.signup_login("bravo")
        a.drain(), b.drain()
        a.send(0x19, srv.field("비번방", 21)[:20] + srv.field("1234", 21) + bytes([4]))
        self.assertEqual(a.expect(0x69), bytes([0x69, 0]))
        entry = next(d for d in b.drain() if d[0] == 0x75 and d[1] == 1)[2:]
        self.assertEqual((entry[20], entry[21], entry[26]), (0, 1, 0x0B))
        b.send(0x20, entry[:20] + srv.field("0000", 21) + entry[22:26])
        self.assertEqual(b.expect(0x70), bytes([0x70, 2]))                    # 비밀번호 다름
        b.send(0x20, entry[:20] + srv.field("1234", 21) + entry[22:26])
        self.assertEqual(b.expect(0x70), bytes([0x70, 0]))
        a.send(0x21)                                                          # 방장이 방을 닫음 → 목록에서 빠지고 방 수 0
        a.expect(0x73)
        got = b.drain()
        self.assertIn(bytes([0x75, 2]) + entry, got)
        self.assertEqual(struct.unpack(">HHH", [d for d in got if d[0] == 0x08][-1][1:7])[2], 0)

    def test_players_are_told_when_the_host_is_not_on_the_relay(self):
        """방장 게임이 중계에 붙어 있지 않으면(중계 없는 실행 파일 등) 들어가려는 사람·방장에게 채팅 안내가 간다."""
        a, b = self.game(), self.game()
        a.signup_login("alpha")
        b.signup_login("bravo")
        a.drain(), b.drain()
        a.send(0x19, srv.field("안내방", 21)[:20] + srv.field("", 21) + bytes([2]))
        a.expect(0x69)
        entry = next(d for d in b.drain() if d[0] == 0x75 and d[1] == 1)[2:]
        b.send(0x20, entry[:20] + srv.field("", 21) + entry[22:26])
        self.assertEqual(b.expect(0x70), bytes([0x70, 0]))
        told = [d for d in b.drain() if d[0] == 0x02]
        self.assertEqual(len(told), 1)
        self.assertIn("alpha", told[0][25:].decode("euc-kr"))
        self.assertIn("중계", told[0][25:].decode("euc-kr"))
        self.assertTrue([d for d in a.drain() if d[0] == 0x02 and "중계" in d[25:].decode("euc-kr")])
        # 방장 주소에서 중계에 붙은 게임이 있으면 안내하지 않는다
        relay = socket.create_connection(("127.0.0.1", self.srv.ports["relay"]), timeout=5)
        self.addCleanup(relay.close)
        relay.sendall(b"CTL 1\n")
        relay.makefile("rb").readline()
        b.send(0x21)
        b.expect(0x73)
        b.drain()
        b.send(0x20, entry[:20] + srv.field("", 21) + entry[22:26])
        self.assertEqual(b.expect(0x70), bytes([0x70, 0]))
        self.assertEqual([d for d in b.drain() if d[0] == 0x02], [])

    def test_room_match_and_results(self):
        a, b, c = self.game(), self.game(), self.game()
        a.signup_login("alpha")
        b.signup_login("bravo")
        c.signup_login("charlie")
        a.drain(), b.drain()
        self.play(a, b)
        c.drain()
        c.send(0x20, srv.field("1:1 초보만", 21)[:20] + srv.field("", 21) + bytes(4))
        self.assertEqual(c.expect(0x70), bytes([0x70, 1]))                    # 가득 참
        c.send(0x20, srv.field("없는 방", 21)[:20] + srv.field("", 21) + bytes(4))
        self.assertEqual(c.expect(0x70), bytes([0x70, 3]))
        self.assertEqual(self.http("/matches.json"), [])                      # 결과 전에는 적지 않는다
        a.send(0x23, bytes([1]) + struct.pack(">I", 12))
        b.send(0x23, bytes([2]) + struct.pack(">I", 99))
        a.send(0x21)
        self.assertEqual(a.expect(0x73), bytes([0x73, 0]))
        b.send(0x21)
        b.expect(0x73)
        time.sleep(0.2)
        rows = self.http("/matches.json")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["room"], rows[0]["players"]), ("1:1 초보만", ["alpha", "bravo"]))
        self.assertEqual({n: (r["code"], r["score"]) for n, r in rows[0]["results"].items()},
                         {"alpha": (1, 12), "bravo": (2, 15)})                 # 점수는 15 까지만
        self.assertEqual(json.loads((self.srv.tmp / "matches.json").read_text(encoding="utf-8")), rows)
        self.assertEqual(self.srv.lobby.matches.record_of("ALPHA"), (1, 0, 12))
        self.assertEqual(self.http("/healthz")["rooms"], 0)                   # 방장이 나가면 방이 없어진다
        gone = [d for d in c.drain() if d[0] == 0x75 and d[1] == 2]
        self.assertTrue(gone)
        a.send(0x23, bytes([1]) + struct.pack(">I", 5))                       # 같은 결과를 또 보내도 한 번만
        a.drain()
        self.assertEqual(len(self.http("/matches.json")), 1)
        # 다시 로그인하면 승·패가 사용자 목록에 보인다
        c.send(0x29)
        users = c.expect(0x76)
        rec = {srv.text(users[4 + i:25 + i]): struct.unpack(">HH", users[34 + i:38 + i]) for i in range(0, len(users) - 4, 50)}
        self.assertEqual((rec["alpha"], rec["bravo"]), ((1, 0), (0, 1)))

    def rooms_in(self, packets):
        """받은 패킷들 가운데 전체 방 목록(75 00)들: [방 이름들, …]."""
        out = []
        for d in packets:
            if d[0] == 0x75 and d[1] == 0:
                body = d[4:4 + struct.unpack(">H", d[2:4])[0]]
                out.append([srv.text(body[i:i + 20]) for i in range(0, len(body), srv.GAME_ENTRY)])
        return out

    def test_whole_room_list_follows_every_change(self):
        """방 하나의 변화(75 01·02)를 놓친 게임도 볼 수 있게 조금 뒤 전체 목록(75 00)이 따라온다 (1.13)."""
        lobby = self.srv.lobby
        lobby.REFRESH_SOON, lobby.REFRESH_AFTER = 0.15, (0.2, 0.5)
        a, b, c = self.game(), self.game(), self.game()
        a.signup_login("alpha"), b.signup_login("bravo"), c.signup_login("charlie")
        a.drain(), b.drain(), c.drain()
        a.send(0x19, srv.field("같이 해요", 21)[:20] + srv.field("", 21) + bytes([4]))
        self.assertEqual(a.expect(0x69), bytes([0x69, 0]))
        got = b.drain(0.6)
        self.assertTrue(any(d[0] == 0x75 and d[1] == 1 for d in got))          # 바로: 방 하나 추가
        self.assertEqual(self.rooms_in(got), [["같이 해요"]])                   # 조금 뒤: 전체 목록 (한 번)
        self.assertEqual(self.rooms_in(a.drain(0.1)), [])                      # 방 안에 있는 사람에게는 보내지 않는다
        # 방에 들어갔다 나온 사람: 73 뒤에 사용자 목록·방 목록이 다시 온다 (돌아오는 화면이 목록을 비운다)
        b.send(0x20, srv.field("같이 해요", 21)[:20] + srv.field("", 21) + bytes(4))
        self.assertEqual(b.expect(0x70), bytes([0x70, 0]))
        b.drain(0.1)
        b.send(0x21)
        b.expect(0x73)
        later = b.drain(0.9)
        self.assertEqual(self.rooms_in(later), [["같이 해요"], ["같이 해요"]])
        self.assertEqual(len([d for d in later if d[0] == 0x76 and d[1] == 0]), 2)
        # 방이 이미 닫혀 서버가 그 사람을 방 밖으로 본 뒤에 온 21 에도 (1.12 까지는 73 만 보냈다)
        c.send(0x21)
        c.expect(0x73)
        self.assertEqual(self.rooms_in(c.drain(0.9)), [["같이 해요"], ["같이 해요"]])
        # 방이 닫히면 빈 목록
        a.send(0x21)
        a.expect(0x73)
        self.assertEqual(self.rooms_in(b.drain(0.5))[-1], [])
        # 방이 있는 동안에는 주기적으로도 맞춘다
        time.sleep(0.1)
        a.drain(1.0)
        a.send(0x19, srv.field("둘째 방", 21)[:20] + srv.field("", 21) + bytes([2]))
        a.expect(0x69)
        # 주기(REFRESH_EVERY)는 serve 의 반복 작업이 부른다 → 여기서는 같은 함수를 직접 한 번 돌린다
        self.srv.loop.call_soon_threadsafe(lobby.refresh_all)
        self.assertIn(["둘째 방"], self.rooms_in(c.drain(0.6)))

    def test_void_and_solo_games_are_not_recorded(self):
        a, b = self.game(), self.game()
        a.signup_login("alpha")
        b.signup_login("bravo")
        a.drain(), b.drain()
        a.send(0x19, srv.field("혼자", 21)[:20] + srv.field("", 21) + bytes([2]))
        a.expect(0x69)
        a.send(0x23, bytes([1]) + struct.pack(">I", 15))                      # 혼자 만든 방의 승리
        a.send(0x21)
        a.expect(0x73)
        b.drain()
        self.play(a, b, "무효")
        a.send(0x23, bytes([3]) + bytes(4))                                   # 무효(짧은 경기·관전)
        b.send(0x23, bytes([3]) + bytes(4))
        a.drain(), b.drain()
        self.assertEqual(self.http("/matches.json"), [])

    def test_result_is_acknowledged_without_leaving_first(self):
        """MMyth.exe 는 경기 뒤 23 을 3초마다 다시 보내고, 73 00 을 받아야 멈추고 로비로 돌아간다 (21 은 그 뒤에야 보낸다)."""
        a, b = self.game(), self.game()
        a.signup_login("alpha")
        b.signup_login("bravo")
        a.drain(), b.drain()
        self.play(a, b)
        a.send(0x23, bytes([1]) + struct.pack(">I", 7))
        a.send(0x23, bytes([1]) + struct.pack(">I", 7))                       # 답을 받기 전에 또 보낸 것
        b.send(0x23, bytes([3]) + bytes(4))                                   # 무효 (짧은 경기·기권)
        time.sleep(0.3)
        got_a, got_b = a.drain(), b.drain()
        self.assertEqual([d for d in got_a if d[0] == 0x73], [bytes([0x73, 0])] * 2)   # 21 없이 바로, 보낼 때마다
        self.assertEqual([d for d in got_b if d[0] == 0x73], [bytes([0x73, 0])])
        rows = self.http("/matches.json")
        self.assertEqual({n: r["code"] for n, r in rows[0]["results"].items()}, {"alpha": 1})
        self.assertEqual(self.http("/healthz")["rooms"], 0)                   # 방장이 결과를 보내면 방이 닫힌다
        said = b"".join(d for d in got_a + got_b if d[0] == 0x02)
        self.assertIn("전적에 기록했습니다: 승리".encode("cp949"), said)
        self.assertIn("무효".encode("cp949"), said)

    def test_leaver_gets_the_opposite_result(self):
        a, b = self.game(), self.game()
        a.signup_login("alpha")
        b.signup_login("bravo")
        a.drain(), b.drain()
        self.play(a, b)
        a.send(0x23, bytes([1]) + struct.pack(">I", 3))
        a.drain()
        b.s.close()
        time.sleep(0.4)
        res = self.http("/matches.json")[0]["results"]
        self.assertEqual((res["alpha"]["code"], res["bravo"]["code"], res["bravo"].get("dis")), (1, 2, True))

    def test_password_change_and_rooms(self):
        a = self.game()
        a.signup_login("alpha", "old")
        a.send(0x16, srv.field("alpha", 21) + srv.field("wrong", 21) + srv.field("new", 21))
        self.assertEqual(a.expect(0x66), bytes([0x66, 2]))
        a.send(0x16, srv.field("alpha", 21) + srv.field("old", 21) + srv.field("new", 21))
        self.assertEqual(a.expect(0x66), bytes([0x66, 0]))
        async def check():
            return self.srv.lobby.accounts.check("alpha", "new"), self.srv.lobby.accounts.check("alpha", "old")
        self.assertEqual(asyncio.run_coroutine_threadsafe(check(), self.srv.loop).result(5), (True, False))
        a.send(0x18, srv.field("고수방", 21)[:20])
        moved = a.expect(0x68)
        self.assertEqual((moved[1], srv.text(moved[2:22])), (2, "고수방"))
        a.send(0x24)
        rooms = a.expect(0x74)
        names = [srv.text(rooms[4 + i:25 + i]) for i in range(0, len(rooms) - 4, 21)]
        self.assertEqual(sorted(names), sorted([srv.DEFAULT_ROOM, "고수방"]))

    def test_accounts_survive_restart_and_names_are_checked(self):
        acc = srv.Accounts(self.srv.tmp / "a.sqlite3")
        self.assertTrue(acc.create("궁예", "pw"))
        self.assertFalse(acc.create("궁예", "pw2"))
        self.assertFalse(acc.create("guest", "pw"))
        self.assertFalse(acc.create("a b", "pw"))
        self.assertFalse(acc.create("가" * 11, "pw"))                          # EUC-KR 22바이트 > 20
        acc.db.close()
        again = srv.Accounts(self.srv.tmp / "a.sqlite3")
        self.assertTrue(again.check("궁예", "pw"))
        self.assertFalse(again.check("궁예", "x"))
        again.db.close()


if __name__ == "__main__":
    unittest.main()


class RelayTest(unittest.TestCase):
    """경기 중계: 가상 IP, TCP 이어 주기, UDP, 방 찾기 요청."""

    @classmethod
    def setUpClass(cls):
        cls.server = Server()
        cls.port = cls.server.ports["relay"]

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def control(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(sock.close)
        sock.sendall(b"CTL 1\n")
        reader = sock.makefile("rb")
        ok, vip, token, key, public = reader.readline().decode().split()
        self.assertEqual((ok, public), ("OK", "127.0.0.1"))
        self.assertTrue(vip.startswith("10.207."))
        return {"sock": sock, "reader": reader, "vip": vip, "token": token, "key": bytes.fromhex(key)}

    def udp(self, client, port):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(sock.close)
        sock.settimeout(5)
        sock.sendto(b"MMR\x01" + client["key"] + struct.pack(">H", port), ("127.0.0.1", self.port))
        self.assertEqual(sock.recvfrom(100)[0], b"MMR\x02")
        return sock

    def test_enum_reaches_a_host_whose_relay_address_differs_from_its_lobby_address(self):
        """통신사 공유 주소(CGNAT): 로비와 중계 연결이 다른 공인 주소로 보일 수 있다 → 로비 주소와 짝 없는 중계 접속에게 보낸다."""
        class S:
            def __init__(self, ip): self.ip = ip
        class G:
            def __init__(self, host, state=0): self.host, self.state = host, state
        class L:
            pass
        class C:
            def __init__(self, ip, udp=True): self.public_ip, self.udp = ip, {2350: 1} if udp else {}
        relay, lobby = srv.Relay(), L()
        joiner_s, host_s, other_s = S("1.1.1.1"), S("2.2.2.2"), S("3.3.3.3")
        lobby.sessions, lobby.games = {joiner_s, host_s, other_s}, {"room": G(host_s)}
        relay.lobby = lobby
        joiner, host_elsewhere, other = C("1.1.1.1"), C("9.9.9.9"), C("3.3.3.3")
        relay.clients = {"a": joiner, "b": host_elsewhere, "c": other}
        self.assertEqual(relay.enum_targets(joiner, "2.2.2.2"), [host_elsewhere])   # 짝 없는 접속만 (3.3.3.3 은 다른 사람)
        self.assertEqual(relay.enum_targets(joiner, "3.3.3.3"), [other])             # 주소가 맞으면 그 사람만
        self.assertEqual(relay.enum_targets(joiner, "7.7.7.7"), [])                  # 로비에 그런 방장이 없으면 보내지 않는다
        lobby.games["room"].state = 1
        self.assertEqual(relay.enum_targets(joiner, "2.2.2.2"), [])                  # 경기 중인 방
        self.assertTrue(relay.has("9.9.9.9") and not relay.has("2.2.2.2"))
        self.assertEqual(relay.orphans(), [host_elsewhere])

    def test_tcp_stream_between_two_players(self):
        a, b = self.control(), self.control()
        self.assertNotEqual(a["vip"], b["vip"])
        out = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(out.close)
        out.sendall(f"OUT {a['token']} {b['vip']} 2300 61000\n".encode() + b"first bytes")
        word, number, source, source_port, to_port = b["reader"].readline().decode().split()
        self.assertEqual((word, source, source_port, to_port), ("IN", a["vip"], "61000", "2300"))
        acc = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(acc.close)
        acc.sendall(f"ACC {b['token']} {number}\n".encode())
        acc.settimeout(5)
        self.assertEqual(acc.recv(100), b"first bytes")
        acc.sendall(b"back")
        out.settimeout(5)
        self.assertEqual(out.recv(100), b"back")
        out.close()                                                     # 보낸 쪽이 닫으면 받는 쪽도 닫힌다
        self.assertEqual(acc.recv(100), b"")

    def test_stream_needs_the_right_player(self):
        a, b, c = self.control(), self.control(), self.control()
        out = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(out.close)
        out.sendall(f"OUT {a['token']} {b['vip']} 2300 61000\n".encode())
        number = b["reader"].readline().decode().split()[1]
        thief = socket.create_connection(("127.0.0.1", self.port), timeout=5)   # 다른 사람이 가로채려 함
        self.addCleanup(thief.close)
        thief.sendall(f"ACC {c['token']} {number}\n".encode())
        thief.settimeout(5)
        self.assertEqual(thief.recv(10), b"")
        bad = socket.create_connection(("127.0.0.1", self.port), timeout=5)     # 모르는 토큰
        self.addCleanup(bad.close)
        bad.sendall(f"OUT {'0' * 32} {b['vip']} 2300 1\n".encode())
        bad.settimeout(5)
        self.assertEqual(bad.recv(10), b"")

    def test_udp_between_two_players(self):
        a, b = self.control(), self.control()
        ua, ub = self.udp(a, 2350), self.udp(b, 2351)
        ua.sendto(b"MMR\x03" + a["key"] + socket.inet_aton(b["vip"]) + struct.pack(">HH", 2351, 2350) + b"payload",
                  ("127.0.0.1", self.port))
        self.assertEqual(ub.recvfrom(100)[0],
                         b"MMR\x04" + socket.inet_aton(a["vip"]) + struct.pack(">HH", 2350, 2351) + b"payload")
        ub.sendto(b"MMR\x03" + b["key"] + socket.inet_aton(a["vip"]) + struct.pack(">HH", 2350, 2351) + b"answer",
                  ("127.0.0.1", self.port))
        self.assertEqual(ua.recvfrom(100)[0][12:], b"answer")
        ua.sendto(b"MMR\x03" + b"\0\0\0\0" + socket.inet_aton(b["vip"]) + struct.pack(">HH", 2351, 2350) + b"x",
                  ("127.0.0.1", self.port))                             # 모르는 키는 버린다
        ub.settimeout(0.3)
        with self.assertRaises(socket.timeout):
            ub.recvfrom(100)

    def test_udp_waits_for_the_port_to_be_registered(self):
        """방장의 답(UDP)이 참가자의 UDP 등록보다 먼저 오면 맡아 두었다가 등록되는 즉시 넘긴다 (참가 직후 경합, 2026-12-05)."""
        a, b = self.control(), self.control()
        ua = self.udp(a, 2350)
        ua.sendto(b"MMR\x03" + a["key"] + socket.inet_aton(b["vip"]) + struct.pack(">HH", 2560, 2350) + b"early",
                  ("127.0.0.1", self.port))
        time.sleep(0.2)
        ub = self.udp(b, 2560)                                           # 이제 등록 → 맡아 둔 것이 온다
        self.assertEqual(ub.recvfrom(100)[0][12:], b"early")

    def test_enum_goes_to_players_at_that_address(self):
        host, joiner = self.control(), self.control()
        self.udp(host, 2350)                                            # DirectPlay 를 연 게임만 받는다
        joiner["sock"].sendall(b"ENUM 127.0.0.1 3400b0fa\n")
        self.assertEqual(host["reader"].readline().decode().split(), ["ENUM", joiner["vip"], "3400b0fa"])
        self.assertEqual(joiner["reader"].readline().decode().split(), ["ENUMR", "127.0.0.1", "1", host["vip"]])   # 방장의 가상 IP 도 (1.9)
        joiner["sock"].sendall(b"ENUM 9.9.9.9 3400b0fa\nPING\n")       # 그 주소에 아무도 없으면 아무에게도 안 간다
        self.assertEqual(joiner["reader"].readline().decode().split(), ["ENUMR", "9.9.9.9", "0"])   # → 게임이 직접 보낸다
        self.assertEqual(joiner["reader"].readline().strip(), b"PONG")
        host["sock"].sendall(b"PING\n")
        self.assertEqual(host["reader"].readline().strip(), b"PONG")

    def test_status_shows_relay(self):
        self.control()
        with urllib.request.urlopen(f"http://127.0.0.1:{self.server.ports['http']}/healthz", timeout=5) as r:
            body = json.loads(r.read())
        self.assertGreaterEqual(body["relay"]["clients"], 1)


class PortTest(unittest.TestCase):
    def test_old_stack_setting_does_not_take_the_wanggun_port(self):
        """스택에 예전 --port 6112 가 남아 있어도 6114 로 뜬다 (6112 = 같은 NAS 의 태조왕건 서버)."""
        seen = {}

        async def run():
            task = asyncio.ensure_future(srv.serve("127.0.0.1", tempfile.mkdtemp(prefix="mmyth_"), lobby_port=6112,
                                                   http_port=None, relay_port=None,
                                                   ready=lambda ports, lobby: seen.update(ports)))
            for _ in range(50):
                if seen:
                    break
                await asyncio.sleep(0.05)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        try:
            asyncio.run(run())
        except OSError as exc:                                               # 이 PC 에서 6114 를 이미 쓰는 경우
            self.skipTest(str(exc))
        self.assertEqual(seen.get("lobby"), srv.LOBBY_PORT)
        self.assertEqual(srv.LOBBY_PORT, 6114)
