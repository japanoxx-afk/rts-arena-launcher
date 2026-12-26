"""천년의신화 NAS 서버 — HQnet 로비(게임 안 '인터넷 대전') + 전적 기록 + 접속자 수.

천년의신화(MMyth.exe V1.070KR)는 없어진 HQnet 서버(hqteam.hqteam.net / chat.hqteam.net, TCP 6112)에 접속해
로그인·채팅·방 목록을 주고받고, 실제 경기는 방장 PC 에 DirectPlay(TCP/IP)로 직접 붙는다. 이 서버는 그 로비를 대신한다.
규약은 HQnet 프로토콜 분석 문서(Jeongyong-park/hqnet-server docs/protocol.md — 조선의반격·천년의신화 공통, 게임 실행 파일을
분석해 확정한 내용)를 참고해 새로 썼다. Python 3.11+, 표준 라이브러리만.

  TCP 6114   HQnet 로비·채팅 (게임 원래 포트는 6112 인데 같은 NAS 의 태조왕건 서버가 쓴다 →
             통합런처가 게임 실행 파일의 포트를 6114 로 바꾼다, arena_games/mmyth_net.py)
  TCP 6113   상태 JSON  /healthz {"ok","online","rooms","version","relay"} , /matches.json (전적)
  TCP·UDP 6116  경기 중계 (아래 '경기 중계')

패킷:  [전체 길이 2바이트 LE][XOR 1바이트][data…]   전체 길이 = data 길이 + 3, XOR = data 모든 바이트의 XOR, data[0] = 종류.

게임 → 서버                                   서버 → 게임
  00 핸드셰이크 (+버전 3바이트; 채팅 소켓은 없음)   06 00 접속 허용
  42 채널 참가                                 92 00, 04 안내문
  12 로그인 (이름 21 + 비밀번호 21)              62 00 성공 / 02 없는 이름 / 03 비밀번호 다름 / 05 사용 중
                                              이어서 63 내 전적 · 74 대화방 목록 · 76 사용자 목록 · 75 방 목록 · 08 접속자 수 · 68 대화방 이름
  14 가입 (이름 21 + 비밀번호 21, 로그인 전)      64 00 성공 / 01 이미 있음 / 02 만들 수 없음
  16 비밀번호 변경                              66 00 / 02 비밀번호 다름 / 03 없는 이름
  02 채팅 ([길이 BE 2][종류][글]; 03 = 귓속말)     02 [모양][보낸 사람 21][길이 BE 2][글]
  18 대화방 이동 (이름 20)                       68 02 + 이름 20
  19 방 만들기 (이름 20 + 비밀번호 21 + 인원)      69 00,  모두에게 75 01 + 방 27바이트, 1초 뒤 75 00 전체 목록 (1.13)
  20 방 들어가기 (이름 20 + 비밀번호 21 + 방장 IP)  70 00 / 01 가득 참 / 02 비밀번호 다름 / 03 없는 방
  21 방 나가기·경기 뒤 복귀                       73 00  (조금 뒤 76 · 75 전체를 다시 — 1.13)
  22 경기 중 신호 (경기 화면에서 2초마다)
  23 경기 결과 ([01 승 | 02 패 | 03 무효][점수 BE 4])
  27·28·29 방·대화방·사용자 목록 다시 요청         75 · 74 · 76

전적: 23(결과)을 방 단위로 모아 data/matches.json 에 적는다 (라크무·태조왕건·임팩트 오브 파워 서버와 같은 형식 →
전적 사이트 rtsarena 가 읽는다). 혼자 만든 방·무효(03)만 있는 경기는 적지 않는다.
방 목록의 방장 주소는 서버가 본 접속 주소(공인 IP)다 → 참가자는 그 주소로 DirectPlay 접속한다.

경기 중계 (Relay, 1.3): DirectPlay 는 참가자마다 TCP 2300~·UDP 2350~ 을 열고 **서로에게** 접속한다 (방장만이 아니라
모두가 들어오는 연결을 받아야 한다) → 공유기 뒤에서는 포트를 열지 않으면 방에 들어갈 수 없다. 게임 쪽 보조 DLL
(통합런처 arena_games/mmyth_p2p, DirectPlay 의 소켓 호출을 받는다)이 모든 연결을 이 서버로 돌린다. 게임은 밖으로 나가는
연결만 쓰므로 공유기 설정이 필요 없다.
  - 조종 연결 (TCP):  게임 "CTL 1" → 서버 "OK <가상 IP> <토큰> <키> <서버가 본 IP>". 접속자마다 가상 IP(10.207.x.y)를 받고,
    DirectPlay 는 서로를 그 가상 IP 로 안다.  게임 → "ENUM <방장 공인 IP> <hex>" (방 찾기 요청; 원래 UDP 47624 로 가던 것)
    → 그 공인 IP 에서 접속한 게임들에게 "ENUM <보낸 사람 가상 IP> <hex>", 보낸 쪽에는 "ENUMR <IP> <받은 게임 수>" (1.4 —
    0 이면 그 주소에 중계를 쓰는 게임이 없으니 게임이 원래대로 직접 보낸다: 같은 공유기 안·VPN·예전 런처).  "PING" → "PONG".
  - 연결 (TCP):  보내는 쪽 "OUT <토큰> <상대 가상 IP> <상대 포트> <내 포트>" + 자료  →  서버가 상대의 조종 연결에
    "IN <번호> <보낸 사람 가상 IP> <포트> <받는 포트>" → 상대가 새 연결로 "ACC <토큰> <번호>" → 둘을 이어 준다.
  - UDP:  "MMR" + 종류.  01 등록 [키 4][포트 2] → 02 확인.  03 보내기 [키 4][상대 가상 IP 4][상대 포트 2][내 포트 2][자료]
    → 상대에게 04 [보낸 사람 가상 IP 4][포트 2][받는 포트 2][자료].
"""
import argparse
import asyncio
import hashlib
import hmac
import json
import logging
import logging.handlers
import os
import socket
import sqlite3
import struct
import time
from pathlib import Path

VERSION = "1.13"
LOG = logging.getLogger("mmyth")
LOBBY_PORT = 6114
RELAY_PORT = 6116
VIP_NET = (10, 207)                              # 가상 IP 10.207.x.y (보조 DLL 과 같은 값)
GAME_VERSION = bytes.fromhex("0d29ce")          # 천년의신화 핸드셰이크 버전
MAX_FRAME = 4096                                # 게임의 수신 버퍼 크기 — 이보다 큰 패킷은 게임이 영영 못 읽는다
USER_ENTRY, GAME_ENTRY, ROOM_ENTRY = 50, 27, 21
MAX_USERS_IN_LIST = (MAX_FRAME - 16) // USER_ENTRY
DEFAULT_ROOM = "RTS-Arena"
WIN, LOSE = 1, 2
IDLE_TIMEOUT = float(os.environ.get("MMYTH_IDLE_TIMEOUT", 12 * 3600))
KEEPALIVE = (60, 20, 4)
MATCH_KEEP = 20000
FAIL_LIMIT, FAIL_WINDOW = 10, 600.0               # 비밀번호 틀림: 10분에 10번이면 잠깐 막음
SIGNUP_PER_HOUR = 5                               # 한 주소에서 1시간에 만들 수 있는 계정 수
GAME_TTL = 12 * 3600.0
RANK_BASE = 0x00100000                          # 63 의 계급 기준값: 0 이면 모든 사람이 가장 낮은 계급으로 보인다
ROLE_SAME_GAME = 0x0F                           # 76 의 종류: 참가자 목록에 보이는 값 (0x0F·0x10)
MOTD = "RTS-Arena 천년의신화 서버입니다.\n처음이면 [등록]으로 이름과 비밀번호를 만드세요."


def text(raw: bytes) -> str:
    raw = raw.split(b"\0", 1)[0]
    try:
        return raw.decode("cp949").strip()
    except UnicodeDecodeError:
        return raw.decode("latin-1", "replace").strip()


def field(value: str, size: int) -> bytes:
    """CP949(EUC-KR 확장) 고정 길이 칸 (마지막 바이트는 항상 0, 한글이 반쪽으로 잘리지 않게)."""
    raw = b""
    for ch in value:
        enc = ch.encode("cp949", "replace")
        if len(raw) + len(enc) > size - 1:
            break
        raw += enc
    return raw.ljust(size, b"\0")


def frame(kind: int, payload: bytes = b"") -> bytes:
    data = bytes([kind]) + payload
    x = 0
    for b in data:
        x ^= b
    return struct.pack("<H", len(data) + 3) + bytes([x]) + data


async def read_frame(reader) -> bytes:
    """data (종류 바이트 포함). 길이·XOR 이 틀리면 ValueError."""
    head = await reader.readexactly(3)
    size = struct.unpack_from("<H", head)[0]
    if not 4 <= size <= MAX_FRAME:
        raise ValueError(f"bad frame length {size}")
    data = await reader.readexactly(size - 3)
    x = 0
    for b in data:
        x ^= b
    if x != head[2]:
        raise ValueError("bad checksum")
    return data


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Accounts:
    """계정 (이름 → PBKDF2). NAS 공유 폴더는 SQLite 파일 잠금이 풀리지 않아 잠금 없이 연다 (이 프로세스만 쓴다)."""

    def __init__(self, path=None):
        if path is None:
            self.db = sqlite3.connect(":memory:")
        elif os.environ.get("MMYTH_SQLITE_LOCKING") == "1":
            self.db = sqlite3.connect(path)
        else:
            path = Path(path).resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(exist_ok=True)
            self.db = sqlite3.connect(f"{path.as_uri()}?nolock=1", uri=True)
            self.db.execute("PRAGMA journal_mode=MEMORY")
        self.db.execute("CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY COLLATE NOCASE, shown TEXT, "
                        "salt BLOB, digest BLOB, created TEXT)")
        self.db.commit()

    @staticmethod
    def _digest(password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)

    def get(self, name):
        return self.db.execute("SELECT shown, salt, digest FROM accounts WHERE name=?", (name,)).fetchone()

    def create(self, name, password) -> bool:
        if not valid_name(name) or not password or len(password.encode("cp949", "replace")) > 20 or self.get(name):
            return False
        salt = os.urandom(16)
        self.db.execute("INSERT INTO accounts(name, shown, salt, digest, created) VALUES(?,?,?,?,?)",
                        (name, name, salt, self._digest(password, salt), now()))
        self.db.commit()
        return True

    def check(self, name, password) -> bool:
        row = self.get(name)
        return bool(row) and hmac.compare_digest(self._digest(password, row[1]), row[2])

    def set_password(self, name, password):
        salt = os.urandom(16)
        self.db.execute("UPDATE accounts SET salt=?, digest=? WHERE name=?", (salt, self._digest(password, salt), name))
        self.db.commit()


def valid_name(name: str) -> bool:
    raw = name.encode("cp949", "replace")
    return 0 < len(raw) <= 20 and name.lower() != "guest" and not any(ord(c) < 33 for c in name)


class Matches:
    """경기 결과 기록 (data/matches.json).

    [{"id", "time"(첫 결과 시각), "started", "room", "map": "", "players": [계정…],
      "results": {계정: {"code": 1 승 | 2 패, "at", "score"?, "dis"?: true}}}]
    "dis" = 결과를 보내지 않고 나간 사람 (1:1 에서 상대 결과의 반대로 채움). 무효(03)는 결과로 적지 않는다.
    """

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.rows = []
        self.tally = {}                          # 계정(소문자) -> [승, 패, 점수]
        if self.path:
            try:
                rows = json.loads(self.path.read_text(encoding="utf-8"))
                self.rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
            except (OSError, ValueError):
                self.rows = []
        for row in self.rows:
            for name, res in (row.get("results") or {}).items():
                if isinstance(res, dict):
                    self._count(name, res.get("code"), res.get("score", 0))

    def _count(self, name, code, score=0):
        if code in (WIN, LOSE):
            t = self.tally.setdefault(name.lower(), [0, 0, 0])
            t[code - 1] += 1
            t[2] += max(0, min(int(score or 0), 15))

    def record_of(self, name) -> tuple:
        return tuple(self.tally.get(name.lower(), (0, 0, 0)))

    def rank_of(self, name) -> int:
        mine = self.record_of(name)[2]
        return 1 + sum(1 for t in self.tally.values() if t[2] > mine) if mine else 0

    def save(self):
        if not self.path:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.rows[-MATCH_KEEP:], ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            LOG.warning("matches.json 저장 실패: %s", exc)

    def new(self, room_name) -> dict:
        return {"id": f"{int(time.time() * 1000)}", "time": "", "started": now(), "room": room_name, "map": "",
                "players": [], "results": {}, "_saved": False, "_at": time.monotonic()}

    @staticmethod
    def join(match, name):
        if name not in match["players"]:
            match["players"].append(name)

    def _write(self, match):
        public = {k: v for k, v in match.items() if not k.startswith("_")}
        if not match["_saved"]:
            match["_saved"] = True
            self.rows.append(public)
        else:
            for i in range(len(self.rows) - 1, -1, -1):
                if self.rows[i].get("id") == match["id"]:
                    self.rows[i] = public
                    break
        self.save()

    def report(self, match, name, sub, score=0, dis=False) -> bool:
        """sub 1 승 · 2 패. 사람이 둘 이상인 경기만, 한 사람에 한 번만."""
        if match is None or sub not in (WIN, LOSE) or name in match["results"] or len(match["players"]) < 2:
            return False
        self.join(match, name)
        at = now()
        match["results"][name] = {"code": sub, "at": at, "score": max(0, min(int(score), 15)),
                                  **({"dis": True} if dis else {})}
        match["time"] = match["time"] or at
        self._count(name, sub, score)
        self._write(match)
        LOG.info("MATCH result %s = %s score=%s room=%s%s", name, "win" if sub == WIN else "lose", score,
                 match["room"], " (보고 없이 나감)" if dis else "")
        return True

    def left(self, match, name) -> bool:
        """결과를 보내지 않은 채 나갔다. 1:1 이고 상대 결과가 있으면 그 반대로 채운다."""
        if match is None or name in match["results"] or len(match["players"]) != 2 or name not in match["players"]:
            return False
        other = next(n for n in match["players"] if n != name)
        res = match["results"].get(other)
        return bool(res) and self.report(match, name, LOSE if res["code"] == WIN else WIN, dis=True)


class Game:
    """방 (경기 대기실). 방 목록 항목 27바이트: 이름 20 + 상태 + 비밀번호 있음(0·1) + 방장 IP 4(뒤집어서) + 종류.

    MMyth.exe 의 방 목록 화면(0x4A9420~)은 고른 방이 '대기 중'이고 **종류가 맞을 때만 [참가] 단추를 그린다**:
    비밀번호 없는 방(21번째 바이트 0) = 종류 0x0D·0x0E, 비밀번호 방(0 아님 — 비밀번호 칸이 켜진다) = 0x0B·0x0C.
    1.4 까지는 21번째 바이트에 최대 인원을, 종류에 조선의반격 값 0x0F 를 보내서 단추가 나오지 않아 아무도 방에 들어갈 수 없었다.
    """
    TYPE_OPEN, TYPE_LOCKED = 0x0D, 0x0B

    def __init__(self, name, password, capacity, host):
        self.name, self.password, self.capacity, self.host = name, password, max(1, min(capacity, 8)), host
        self.members = [host]
        self.state = 0                           # 0 대기 중, 1 경기 중
        self.match = None

    def entry(self) -> bytes:
        return self.entry_as(self.state)

    def entry_as(self, state) -> bytes:
        try:
            ip = socket.inet_aton(self.host.ip)[::-1]     # 게임은 이 4바이트를 거꾸로 읽어 접속할 주소를 만든다
        except OSError:
            ip = b"\0" * 4
        locked = bool(self.password)
        return (field(self.name, 20)[:20] + bytes([state, 1 if locked else 0]) + ip
                + bytes([self.TYPE_LOCKED if locked else self.TYPE_OPEN]))


class Session:
    def __init__(self, lobby, reader, writer):
        self.lobby, self.reader, self.writer = lobby, reader, writer
        self.ip = writer.get_extra_info("peername")[0]
        self.name = ""
        self.authed = False
        self.chat_socket = False                 # 채팅 전용 연결 (핸드셰이크에 버전이 없다)
        self.peer = None                         # 짝이 된 다른 연결 (로비 ↔ 채팅)
        self.in_lobby = False                    # 사용자 목록에 올라 있다 (로비 연결만)
        self.room = ""                           # 대화방
        self.game = None                         # 들어가 있는 방
        self.match = None                        # 결과를 보낼 경기 (방을 나가도 남는다)
        self.result_acked = False                # 이 경기의 결과(23)를 이미 받았다 (게임은 73 을 받을 때까지 다시 보낸다)
        self.pending_notice = None               # 로비로 돌아갈 때 보여 줄 안내 (결과 기록·무효)
        self.playing_at = 0.0
        self.login_at = 0.0

    def send(self, kind, payload=b""):
        if not self.writer.is_closing():
            self.writer.write(frame(kind, payload))

    def chat(self, sender, message, style=0):
        raw = message.encode("cp949", "replace")[:900]
        self.send(0x02, bytes([style]) + field(sender, 21) + struct.pack(">H", len(raw)) + raw)

    @property
    def shown(self) -> str:
        return self.name or (self.peer.name if self.peer else "")


class Lobby:
    def __init__(self, accounts=None, matches=None, motd=MOTD):
        self.accounts = accounts or Accounts()
        self.matches = matches or Matches()
        self.motd = motd
        self.sessions = set()
        self.games = {}                          # 이름(소문자) -> Game
        self.tasks = set()
        self.started = time.time()
        self.fails = {}                          # IP -> 비밀번호를 틀린 시각들 (맞히기 막기)
        self.signups = {}                        # IP -> 계정을 만든 시각들 (계정 무더기 만들기 막기)
        self._refresh_due = False                # 방 목록 전체를 곧 다시 보낼 예정

    def _recent(self, book, ip, window):
        now = time.monotonic()
        times = book[ip] = [t for t in book.get(ip, []) if now - t < window]
        if len(book) > 20000:
            book.clear()
            book[ip] = times
        return times

    def blocked(self, ip) -> bool:
        """같은 IP 가 10분에 10번 비밀번호를 틀리면 그동안 확인하지 않는다 (비밀번호 확인은 무거워 로비 전체가 느려진다)."""
        return len(self._recent(self.fails, ip, FAIL_WINDOW)) >= FAIL_LIMIT

    def failed(self, ip):
        self._recent(self.fails, ip, FAIL_WINDOW).append(time.monotonic())

    # ── 목록 ─────────────────────────────────────────
    def members(self, room=None) -> list:
        return [s for s in self.sessions if s.in_lobby and s.authed and (room is None or s.room == room)]

    def find(self, name):
        return next((s for s in self.members() if s.name.lower() == name.lower()), None)

    def user_entry(self, s) -> bytes:
        wins, losses, score = self.matches.record_of(s.name)
        return (field(s.name, 21) + bytes(9) + struct.pack(">HHHHIHI", min(wins, 65535), min(losses, 65535), 0,
                                                           self.matches.rank_of(s.name), score, 0, 0)
                + bytes([ROLE_SAME_GAME, 0x0F]))

    def user_list(self, viewer) -> bytes:
        """76 00: 같은 대화방 사람들, 보는 사람 자신은 맨 끝 (게임이 마지막 항목을 자기 전적 칸에 쓴다)."""
        others = [s for s in self.members(viewer.room) if s is not viewer][:MAX_USERS_IN_LIST - 1]
        body = b"".join(self.user_entry(s) for s in others) + self.user_entry(viewer)
        return b"\0" + struct.pack(">H", len(body)) + body

    def room_list(self) -> bytes:
        names = sorted({s.room for s in self.members() if s.room} | {DEFAULT_ROOM})[:190]
        body = b"".join(field(n, ROOM_ENTRY) for n in names)
        return b"\0" + struct.pack(">H", len(body)) + body

    def game_list(self) -> bytes:
        body = b"".join(g.entry() for g in list(self.games.values())[:(MAX_FRAME - 16) // GAME_ENTRY])
        return b"\0" + struct.pack(">H", len(body)) + body

    def self_stats(self, s) -> bytes:
        """63: 내 전적 (승·패·무·순위·점수·주간 순위·주간 점수·이름 20·길드 9·계급 기준)."""
        wins, losses, score = self.matches.record_of(s.name)
        return (struct.pack(">HHHHIHI", min(wins, 65535), min(losses, 65535), 0, self.matches.rank_of(s.name), score, 0, 0)
                + field(s.name, 21)[:20] + bytes(9) + struct.pack(">I", RANK_BASE))

    def broadcast(self, kind, payload, room=None, exclude=None):
        for s in self.members(room):
            if s is not exclude:
                s.send(kind, payload)

    def counts(self) -> bytes:
        """08: 접속자 수 · 경기 중인 방 수 · 총 개설방 수 (게임 방 목록 화면 '총 개설방 수' = 세 번째 값, MMyth.exe 0x49F800)."""
        playing = sum(1 for g in self.games.values() if g.state)
        return struct.pack(">HHH", min(len(self.members()), 65535), playing, min(len(self.games), 65535))

    def count_changed(self):
        self.broadcast(0x08, self.counts())

    def chat_targets(self, room) -> list:
        """채팅 연결이 따로 있으면 그쪽으로, 없으면 로비 연결로."""
        return [s.peer if (s.peer and s.peer.chat_socket) else s for s in self.members(room)]

    # ── 방 목록 다시 보내기 (1.13) ─────────────────────
    # 게임(MMyth.exe 0x4A0DB0)은 방 하나의 변화(75 01 추가 · 02 삭제)를 '목록을 이미 받았다'는 표시가 있을 때만 받아들이고,
    # 추가는 **방장 주소가 같은 줄을 덮어쓴다** (같은 공유기 뒤의 두 방은 하나만 보인다). 또 경기·방에서 돌아오는 화면은
    # 목록을 스스로 비운다. 그래서 '방을 만들었는데 다른 사람 화면에 안 보인다'가 생길 수 있었다 (2026-12-26 사용자 리포트).
    # 전체 목록(75 00)은 언제나 받아들이고 고른 줄도 지켜 주므로, 변화가 있으면 조금 뒤 전체를 다시 보내고,
    # 방이 있는 동안에는 REFRESH_EVERY 초마다, 로비로 돌아온 사람에게는 REFRESH_AFTER 뒤에 또 보낸다.
    REFRESH_SOON = 1.0
    REFRESH_AFTER = (1.5, 5.0)
    REFRESH_EVERY = 15.0

    @staticmethod
    def _later(delay, fn, *args):
        try:
            asyncio.get_running_loop().call_later(delay, fn, *args)
        except RuntimeError:                      # 이벤트 루프 밖 (시험에서 직접 부를 때)
            pass

    def refresh(self, s, users=False, token=None):
        """그 사람에게 방 목록 전체(와 사용자 목록)를 다시 보낸다 — 로비에 있고 방 안이 아닐 때만."""
        if s not in self.sessions or not (s.in_lobby and s.authed) or s.game is not None:
            return
        if token is not None and getattr(s, "refresh_token", None) is not token:
            return                                # 그 뒤에 또 돌아왔다: 나중 것만 보낸다
        if users:
            s.send(0x76, self.user_list(s))
        s.send(0x75, self.game_list())
        s.send(0x08, self.counts())

    def refresh_all(self):
        self._refresh_due = False
        for s in self.members():
            self.refresh(s)

    def games_changed(self):
        if not self._refresh_due:
            self._refresh_due = True
            self._later(self.REFRESH_SOON, self.refresh_all)

    def refresh_returned(self, s):
        s.refresh_token = token = object()
        for delay in self.REFRESH_AFTER:
            self._later(delay, self.refresh, s, True, token)

    # ── 방 ───────────────────────────────────────────
    def close_game(self, game):
        if self.games.get(game.name.lower()) is game:
            del self.games[game.name.lower()]
            self.broadcast(0x75, b"\x02" + game.entry())
            self.count_changed()
            self.games_changed()
            LOG.info("ROOM closed %s", game.name)
        for m in game.members:
            m.game = None
        game.members = []

    def leave_game(self, s):
        game, s.game = s.game, None
        if game is None:
            return
        if game.host is s:
            self.close_game(game)
        elif s in game.members:
            game.members.remove(s)

    def game_changed(self, game):
        """방 상태가 바뀌었다 — 게임은 '삭제 뒤 추가'로 받아야 목록의 칸을 옮긴다."""
        self.broadcast(0x75, b"\x02" + game.entry_as(0))
        self.broadcast(0x75, b"\x01" + game.entry())
        self.games_changed()

    # ── 연결 ─────────────────────────────────────────
    @staticmethod
    def keepalive(writer):
        sock = writer.get_extra_info("socket")
        if sock is None:
            return
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            for name, value in zip(("TCP_KEEPIDLE", "TCP_KEEPINTVL", "TCP_KEEPCNT"), KEEPALIVE):
                if hasattr(socket, name):
                    sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
        except OSError:
            pass

    async def connection(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        s = Session(self, reader, writer)
        self.keepalive(writer)
        self.sessions.add(s)
        try:
            while True:
                data = await asyncio.wait_for(read_frame(reader), timeout=IDLE_TIMEOUT)
                if self.handle(s, data) is False:
                    break
                await asyncio.wait_for(writer.drain(), timeout=10)
        except (asyncio.IncompleteReadError, ConnectionError, TimeoutError, OSError):
            pass
        except ValueError as exc:
            LOG.warning("Rejected client %s: %s", s.ip, exc)
        except Exception:  # noqa: BLE001
            LOG.exception("Connection failure")
        finally:
            self.gone(s)
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass
            self.tasks.discard(task)

    def gone(self, s):
        self.sessions.discard(s)
        if s.peer is not None:
            s.peer.peer, s.peer = None, None
        if s.chat_socket:
            return
        self.leave_game(s)
        if s.match is not None and s.name:
            self.matches.left(s.match, s.name)
            s.match = None
        if s.in_lobby and s.authed:
            s.in_lobby = False
            self.broadcast(0x76, b"\x02" + self.user_entry(s), room=s.room)
            self.count_changed()
            LOG.info("LOGOUT %s", s.name)

    # ── 패킷 ─────────────────────────────────────────
    def handle(self, s, data):
        kind = data[0]
        if kind == 0x00:
            return self.handshake(s, data)
        if kind == 0x01:
            return None
        if kind == 0x07:
            return False
        if kind == 0x42:
            s.send(0x92, b"\0")
            raw = self.motd.encode("cp949", "replace") + b"\0"
            s.send(0x04, struct.pack(">H", len(raw)) + raw)
            return None
        if kind == 0x12:
            return self.login(s, data)
        if kind == 0x14 and not s.authed:
            return self.signup(s, data)
        if kind == 0x16:
            return self.change_password(s, data)
        if not s.authed:
            LOG.info("ignored 0x%02x before login from %s", kind, s.ip)
            return None
        owner = s.peer if (s.chat_socket and s.peer) else s          # 채팅 연결로 온 요청은 로비 연결의 것으로 처리
        handler = {0x02: self.chat, 0x14: lambda o, d: o.send(0x64, b"\0"), 0x18: self.move_room,
                   0x19: self.create_game, 0x20: self.join_game, 0x21: self.back_to_lobby, 0x22: self.playing,
                   0x23: self.result, 0x24: lambda o, d: o.send(0x74, self.room_list()),
                   0x26: lambda o, d: o.send(0x86, bytes(3)), 0x27: self.resync_games,
                   0x28: lambda o, d: o.send(0x74, self.room_list()),
                   0x29: lambda o, d: o.send(0x76, self.user_list(o)), 0x36: lambda o, d: None}.get(kind)
        if handler is None:
            LOG.info("unhandled 0x%02x (%d bytes) from %s", kind, len(data), s.shown)
            return None
        if kind == 0x02:
            return self.chat(s, data)
        return handler(owner, data)

    def handshake(self, s, data):
        version = data[1:4]
        s.chat_socket = not version
        if s.chat_socket:                         # 같은 주소에서 로그인을 마친 로비 연결과 짝짓는다
            for other in sorted(self.members(), key=lambda o: -o.login_at):
                if other.ip == s.ip and other.peer is None:
                    s.peer, other.peer = other, s
                    s.room = other.room
                    break
        elif version != GAME_VERSION:
            LOG.info("handshake version %s from %s (천년의신화 = %s)", version.hex(), s.ip, GAME_VERSION.hex())
        s.send(0x06, b"\0")

    def login(self, s, data):
        name, password = text(data[1:22]), text(data[22:43])
        if s.chat_socket:                         # 채팅 연결: 이름만 보낸다 — 짝인 로비 연결의 이름과 같아야 한다
            ok = s.peer is not None and s.peer.authed and s.peer.name.lower() == name.lower()
            s.authed, s.name = ok, (s.peer.name if ok else "")
            return s.send(0x62, b"\0" if ok else b"\x03")
        if s.authed and s.name.lower() != name.lower():
            return s.send(0x62, b"\x03")
        row = self.accounts.get(name)
        if row is None:
            return s.send(0x62, b"\x02")
        if self.blocked(s.ip):
            LOG.info("LOGIN blocked (too many wrong passwords) %s from %s", name, s.ip)
            return s.send(0x62, b"\x03")
        if not self.accounts.check(name, password):
            LOG.info("LOGIN bad password %s from %s", name, s.ip)
            self.failed(s.ip)
            return s.send(0x62, b"\x03")
        other = self.find(name)
        if other is not None and other is not s:
            return s.send(0x62, b"\x05")
        self.enter(s, row[0])
        s.send(0x62, b"\0")
        self.lobby_ui(s)

    def enter(self, s, name):
        first = not s.in_lobby
        s.name, s.authed, s.in_lobby = name, True, True
        s.login_at = time.monotonic()
        s.room = s.room or DEFAULT_ROOM
        if first:
            self.broadcast(0x76, b"\x01" + self.user_entry(s), room=s.room, exclude=s)
            LOG.info("LOGIN %s from %s (online %d)", name, s.ip, len(self.members()))

    def lobby_ui(self, s):
        """로그인 뒤 화면 채우기. 63(내 이름·전적)이 76(사용자 목록)보다 먼저 가야 게임이 자기 줄을 알아본다."""
        s.send(0x63, self.self_stats(s))
        s.send(0x74, self.room_list())
        s.send(0x76, self.user_list(s))
        s.send(0x75, self.game_list())
        self.count_changed()
        s.send(0x68, b"\x02" + field(s.room, 21)[:20])

    def signup(self, s, data):
        name, password = text(data[1:22]), text(data[22:43])
        if not valid_name(name) or not password:
            return s.send(0x64, b"\x02")
        if len(self._recent(self.signups, s.ip, 3600)) >= SIGNUP_PER_HOUR:
            LOG.info("SIGNUP refused (too many from one address) %s from %s", name, s.ip)
            return s.send(0x64, b"\x02")
        if not self.accounts.create(name, password):
            return s.send(0x64, b"\x01")
        self.signups[s.ip].append(time.monotonic())
        LOG.info("SIGNUP %s from %s", name, s.ip)
        if not s.chat_socket and self.find(name) is None:
            self.enter(s, name)                   # 가입하면 바로 로그인된 것으로 본다
        s.send(0x64, b"\0")

    def change_password(self, s, data):
        name, old, new = text(data[1:22]), text(data[22:43]), text(data[43:63])
        if self.accounts.get(name) is None:
            return s.send(0x66, b"\x03")
        if self.blocked(s.ip):
            return s.send(0x66, b"\x02")
        if not new or (s.authed and s.name.lower() != name.lower()) or not self.accounts.check(name, old):
            self.failed(s.ip)
            return s.send(0x66, b"\x02")
        if len(new.encode("cp949", "replace")) > 20:
            return s.send(0x66, b"\x02")
        self.accounts.set_password(name, new)
        LOG.info("PASSWORD changed %s", name)
        s.send(0x66, b"\0")

    def chat(self, s, data):
        flag = data[3] if len(data) > 3 else 0
        sender = s.shown
        room = (s.peer if (s.chat_socket and s.peer) else s).room
        if flag == 0x03:                          # 귓속말: [받는 사람 21][글]
            target, message = self.find(text(data[4:25])), text(data[25:])
            if target is not None and message:
                (target.peer if (target.peer and target.peer.chat_socket) else target).chat(sender, message, 1)
            return None
        message = text(data[4:])
        if message:
            for t in self.chat_targets(room):
                t.chat(sender, message)
        return None

    def move_room(self, s, data):
        name = text(data[1:21]) or DEFAULT_ROOM
        if name != s.room:
            self.broadcast(0x76, b"\x02" + self.user_entry(s), room=s.room, exclude=s)
            s.room = name
            if s.peer is not None:
                s.peer.room = name
            self.broadcast(0x76, b"\x01" + self.user_entry(s), room=s.room, exclude=s)
        s.send(0x68, b"\x02" + field(s.room, 21)[:20])
        s.send(0x76, self.user_list(s))

    def create_game(self, s, data):
        name, password, capacity = text(data[1:21]), text(data[21:42]), data[42] if len(data) > 42 else 2
        self.leave_game(s)
        if not name or name.lower() in self.games:
            return s.send(0x69, b"\x01")
        game = Game(name, password, capacity, s)
        game.match = self.matches.new(name)
        self.matches.join(game.match, s.name)
        self.games[name.lower()] = game
        self._enter_match(s, game)
        s.send(0x69, b"\0")
        self.broadcast(0x75, b"\x01" + game.entry(), exclude=s)
        self.count_changed()
        self.games_changed()
        if getattr(self, "relay", None):
            asyncio.get_running_loop().create_task(self._check_host_relay(game))
        seen = [m.name for m in self.members() if m is not s and m.game is None]
        LOG.info("ROOM created %s by %s (%s) max=%d — 로비에서 보는 사람 %d명%s", name, s.name, s.ip, game.capacity,
                 len(seen), (": " + ", ".join(seen[:12])) if seen else "")

    RELAY_CHECK = 8.0
    NOTICE = "안내"
    HOST_NOTICE = ("이 게임은 경기 중계 서버에 연결되지 않아 다른 사람이 방에 들어올 수 없습니다. "
                   "① 제어판 → Windows 기능 켜기/끄기 → 레거시 구성 요소 → DirectPlay 를 켜고 ② RTS-Arena 통합런처(1.0.30 이상)로 "
                   "게임을 다시 실행해 주세요.")
    JOIN_NOTICE = ("방장({host})의 게임이 경기 중계 서버에 연결되어 있지 않아 입장할 수 없습니다. 방장에게 Windows 기능 "
                   "DirectPlay 를 켜고 RTS-Arena 통합런처(1.0.30 이상)로 게임을 다시 실행해 달라고 알려 주세요.")

    def relay_missing(self, s) -> bool:
        """그 사람의 게임이 중계에 붙어 있지 않은가 (중계를 켜지 않은 서버면 False)."""
        relay = getattr(self, "relay", None)
        return bool(relay) and not relay.has(s.ip) and not relay.orphans()

    def notice(self, s, message):
        target = s.peer if (s.peer and s.peer.chat_socket) else s
        target.chat(self.NOTICE, message)

    async def _check_host_relay(self, game):
        await asyncio.sleep(self.RELAY_CHECK)             # 게임은 방을 만든 직후에 중계에 붙는다
        if self.games.get(game.name.lower()) is game and not game.state and self.relay_missing(game.host):
            LOG.info("ROOM %s: 방장 %s (%s) 가 중계에 없음", game.name, game.host.name, game.host.ip)
            self.notice(game.host, self.HOST_NOTICE)

    def _enter_match(self, s, game):
        if s.match is not None and s.match is not game.match:
            self.matches.left(s.match, s.name)    # 전 경기 결과를 안 보낸 채 새 방으로
        s.game, s.match, s.playing_at = game, game.match, 0.0
        s.result_acked = False

    def join_game(self, s, data):
        name, password = text(data[1:21]), text(data[21:42])
        game = self.games.get(name.lower())
        if game is None:
            return s.send(0x70, b"\x03")
        if game.password and password != game.password:
            return s.send(0x70, b"\x02")
        if s not in game.members and len(game.members) >= game.capacity:
            return s.send(0x70, b"\x01")
        self.leave_game(s) if s.game is not game else None
        if s not in game.members:
            game.members.append(s)
        self.matches.join(game.match, s.name)
        self._enter_match(s, game)
        s.send(0x70, b"\0")
        if game.host is not s and self.relay_missing(game.host):
            self.notice(s, self.JOIN_NOTICE.format(host=game.host.name))
            self.notice(game.host, self.HOST_NOTICE)
            LOG.info("ROOM %s: %s 입장 시도 — 방장 %s (%s) 가 중계에 없음", name, s.name, game.host.name, game.host.ip)
        LOG.info("ROOM %s joined by %s (%d/%d)", name, s.name, len(game.members), game.capacity)

    def back_to_lobby(self, s, data):
        """21: 방 취소 또는 경기 뒤 복귀 (돌아올 때까지 3초마다 다시 보낸다) → 73 00 을 받아야 로비로 돌아간다."""
        was = s.game
        self.leave_game(s)
        if was is not None:
            # 방에서 돌아온 게임은 방 목록을 비운 채로 로비를 다시 그린다 → 남아 있는 방을 다시 알려 준다
            # (2026-12-06: 참가자가 방을 나오면 방장이 지우지 않은 방이 목록에서 사라져 보였다)
            s.send(0x75, self.game_list())
            s.send(0x08, self.counts())
            LOG.info("ROOM %s: %s 나감 (%s)", was.name, s.name, "방장 — 방 닫힘" if was.host is s else "참가자")
        s.send(0x73, b"\0")
        self.refresh_returned(s)                  # 돌아온 화면이 목록을 비운 뒤에도 다시 채워지게
        note, s.pending_notice = getattr(s, "pending_notice", None), None
        if note:
            self.notice(s, note)

    def resync_games(self, s, data):
        self.leave_game(s)
        s.send(0x74, self.room_list())
        s.send(0x76, self.user_list(s))
        s.send(0x75, self.game_list())
        s.send(0x08, self.counts())
        s.send(0x73, b"\0")
        self.refresh_returned(s)

    def playing(self, s, data):
        """22: 경기 화면에 들어가 있는 동안 2초마다 온다 → 방을 '경기 중'으로."""
        s.playing_at = time.monotonic()
        game = s.game
        if game is not None and game.state == 0 and game.host is s:
            game.state = 1
            self.game_changed(game)
            LOG.info("MATCH start room=%s players=%s", game.name, ", ".join(m.name for m in game.members))

    RESULT_NOTICE = {WIN: "전적에 기록했습니다: 승리 (전과 점수 {score})", LOSE: "전적에 기록했습니다: 패배 (전과 점수 {score})"}
    VOID_NOTICE = ("이번 경기는 게임이 '무효'로 보고해 전적에 넣지 않았습니다. 천년의신화는 승리는 경기 시간 약 1분 25초, 패배는 약 "
                   "1분 15초가 지나야 기록하고, 기권해 나간 사람·관전자는 무효로 보냅니다.")
    LOST_NOTICE = "경기 결과를 받았지만 어느 방의 경기인지 몰라 전적에 넣지 못했습니다."

    def result(self, s, data):
        """23: 경기 결과 (01 승 · 02 패 · 03 무효). 게임(MMyth.exe 0x4AD820 경기 뒤 화면)은 이 보고를 3초마다 다시 보내며
        서버의 **73 00 을 받아야** 보고를 멈추고 로비로 돌아간다 — 21(방 나가기)은 보고가 끝난 뒤에야 보낸다.
        1.9 까지는 73 을 21 에만 답해 경기 뒤 화면이 로비로 돌아가지 않았다 (2026-12-06)."""
        sub = data[1] if len(data) > 1 else 0
        score = struct.unpack_from(">I", data, 2)[0] if len(data) >= 6 else 0
        match, s.match = s.match, None
        if match is not None:
            if sub in (WIN, LOSE) and self.matches.report(match, s.name, sub, score):
                self.broadcast(0x76, b"\x02" + self.user_entry(s), room=s.room, exclude=s)     # 승·패 숫자 갱신
                self.broadcast(0x76, b"\x01" + self.user_entry(s), room=s.room, exclude=s)
                s.pending_notice = self.RESULT_NOTICE[sub].format(score=max(0, min(int(score), 15)))
            else:
                LOG.info("result ignored %s sub=%s score=%s room=%s players=%s", s.name, sub, score, match["room"],
                         len(match["players"]))
                s.pending_notice = self.VOID_NOTICE if sub not in (WIN, LOSE) else None
        elif not s.result_acked:
            LOG.info("result without a match %s sub=%s score=%s", s.name, sub, score)
            s.pending_notice = self.LOST_NOTICE if sub in (WIN, LOSE) else None
        s.result_acked = True
        self.back_to_lobby(s, data)

class RelayClient:
    def __init__(self, vip, public_ip, writer):
        self.vip, self.public_ip, self.writer = vip, public_ip, writer
        self.token = os.urandom(16).hex()
        self.key = os.urandom(4)
        self.udp = {}                            # 게임의 UDP 포트 → 서버가 본 주소
        self.early = {}                          # 아직 등록 안 된 UDP 포트로 온 것 → [(시각, 자료)] (등록되면 넘긴다)
        self.streams = 0

    def tell(self, line: str):
        try:
            self.writer.write(line.encode("ascii") + b"\n")
        except (ConnectionError, OSError, RuntimeError):
            pass


class Relay(asyncio.DatagramProtocol):
    """경기 중계: DirectPlay 의 TCP 연결·UDP 를 접속자 사이에 이어 준다 (머리말 참고)."""
    MAGIC = b"MMR"
    PENDING_SECONDS = 15.0
    MAX_CLIENTS = 2000

    def __init__(self):
        self.clients = {}                        # 가상 IP(글자) → RelayClient
        self.by_token, self.by_key = {}, {}
        self.pending = {}                        # 번호 → (받는 사람, Future)
        self.next_stream = 0
        self.next_vip = 0
        self.transport = None
        self.lobby = None                        # 로비 (방장 주소 ↔ 중계 접속 대조용)
        self.stats = {"streams": 0, "bytes": 0, "datagrams": 0, "enums": 0, "enum_misses": 0, "enum_orphans": 0,
                      "streams_unanswered": 0, "datagrams_early": 0, "datagrams_dropped": 0}

    # --- 가상 IP ---
    def _allocate(self) -> str:
        for _ in range(65000):
            self.next_vip = self.next_vip % 65000 + 1
            vip = f"{VIP_NET[0]}.{VIP_NET[1]}.{self.next_vip >> 8}.{self.next_vip & 255}"
            if vip not in self.clients:
                return vip
        raise RuntimeError("가상 IP 가 모자란다")

    # --- TCP ---
    async def connection(self, reader, writer):
        peer = writer.get_extra_info("peername") or ("?", 0)
        try:
            Lobby.keepalive(writer)
            line = (await asyncio.wait_for(reader.readline(), 10)).decode("ascii", "replace").split()
            if not line:
                return
            if line[0] == "CTL":
                await self._control(reader, writer, peer[0])
            elif line[0] == "OUT" and len(line) >= 5:
                await self._outgoing(reader, writer, line)
            elif line[0] == "ACC" and len(line) >= 3:
                self._accepted(reader, writer, line)
                writer = None                    # 이어 준 쪽이 닫는다
        except (asyncio.TimeoutError, ConnectionError, OSError, ValueError, asyncio.LimitOverrunError):
            pass
        finally:
            if writer is not None:
                writer.close()

    async def _control(self, reader, writer, public_ip):
        if len(self.clients) >= self.MAX_CLIENTS:
            return
        client = RelayClient(self._allocate(), public_ip, writer)
        self.clients[client.vip] = self.by_token[client.token] = self.by_key[client.key] = client
        client.tell(f"OK {client.vip} {client.token} {client.key.hex()} {public_ip}")
        LOG.info("relay: %s = %s", client.vip, public_ip)
        try:
            while True:
                raw = await asyncio.wait_for(reader.readline(), 90)
                if not raw:
                    break
                words = raw.decode("ascii", "replace").split()
                if not words:
                    continue
                if words[0] == "PING":
                    client.tell("PONG")
                elif words[0] == "ENUM" and len(words) == 3 and len(words[2]) <= 2048:
                    self.stats["enums"] += 1
                    targets = self.enum_targets(client, words[1])
                    for other in targets:
                        other.tell(f"ENUM {client.vip} {words[2]}")
                    if not targets:
                        self.stats["enum_misses"] += 1
                    # 0 = 그 주소에 중계를 쓰는 게임이 없다 → 게임이 직접 보낸다. 있으면 그 게임의 가상 IP 도 알려 준다 (1.9):
                    # DirectPlay 는 방장의 공인 주소:게임 포트로도 바로 접속한다 → 게임 쪽이 그 연결을 가상 IP(중계)로 돌린다.
                    client.tell(f"ENUMR {words[1]} {len(targets)}" + (f" {targets[0].vip}" if targets else ""))
        finally:
            for table, key in ((self.clients, client.vip), (self.by_token, client.token), (self.by_key, client.key)):
                table.pop(key, None)
            LOG.info("relay: %s 나감 (연결 %d개)", client.vip, client.streams)

    def has(self, public_ip) -> bool:
        """그 공인 주소에서 중계에 붙어 있는 게임이 있는가."""
        return any(c.public_ip == public_ip for c in self.clients.values())

    def orphans(self, exclude=None) -> list:
        """중계에는 붙어 있는데 그 주소가 로비 접속 주소 어느 것과도 다른 게임들.
        통신사 공유 주소(CGNAT)·이중 회선에서는 로비(6114)와 중계(6116) 연결이 서로 다른 공인 주소로 나갈 수 있다."""
        if self.lobby is None:
            return []
        known = {s.ip for s in self.lobby.sessions}
        return [c for c in self.clients.values() if c is not exclude and c.udp and c.public_ip not in known]

    def enum_targets(self, client, public_ip) -> list:
        """방 찾기 요청을 받을 게임들: 그 공인 주소에서 중계에 붙은 게임. 하나도 없는데 로비에는 그 주소의 방장이 있으면,
        로비 주소와 짝이 안 맞는 중계 접속(orphans)에게 보낸다 — 방을 연 게임만 답하므로 엉뚱한 사람이 받아도 해가 없다."""
        targets = [c for c in self.clients.values() if c is not client and c.public_ip == public_ip and c.udp]
        if targets or self.lobby is None:
            return targets
        if any(g.host.ip == public_ip and not g.state for g in self.lobby.games.values()):
            targets = self.orphans(exclude=client)
            if targets:
                self.stats["enum_orphans"] += 1
                LOG.info("relay: ENUM %s → 주소가 다른 중계 접속 %d개 (%s)", public_ip, len(targets),
                         ", ".join(c.public_ip for c in targets))
        return targets

    async def _outgoing(self, reader, writer, line):
        source, target = self.by_token.get(line[1]), self.clients.get(line[2])
        if source is None or target is None:
            return
        self.next_stream += 1
        number = self.next_stream
        ready = asyncio.get_running_loop().create_future()
        self.pending[number] = (target, ready)
        target.tell(f"IN {number} {source.vip} {int(line[4])} {int(line[3])}")
        LOG.info("relay: 연결 %d %s → %s:%s", number, source.vip, target.vip, line[3])
        try:
            far_reader, far_writer = await asyncio.wait_for(ready, self.PENDING_SECONDS)
        except asyncio.TimeoutError:
            self.stats["streams_unanswered"] += 1
            LOG.info("relay: 연결 %d — %s 가 받지 않음 (%.0f초)", number, target.vip, self.PENDING_SECONDS)
            raise
        finally:
            self.pending.pop(number, None)
        source.streams += 1
        self.stats["streams"] += 1
        try:
            await asyncio.gather(self._pipe(reader, far_writer), self._pipe(far_reader, writer))
        finally:
            far_writer.close()

    def _accepted(self, reader, writer, line):
        client = self.by_token.get(line[1])
        waiting = self.pending.get(int(line[2]))
        if client is None or waiting is None or waiting[0] is not client or waiting[1].done():
            writer.close()
            return
        waiting[1].set_result((reader, writer))

    async def _pipe(self, reader, writer):
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                self.stats["bytes"] += len(data)
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                writer.close()
            except (ConnectionError, OSError, RuntimeError):
                pass

    # --- UDP ---
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if len(data) < 10 or data[:3] != self.MAGIC:
            return
        kind, client = data[3], self.by_key.get(data[4:8])
        if client is None:
            return
        if kind == 1:
            port, = struct.unpack_from(">H", data, 8)
            client.udp[port] = addr
            self.transport.sendto(self.MAGIC + b"\x02", addr)
            self._flush_early(client, port)
        elif kind == 3 and len(data) >= 16:
            target = self.clients.get(".".join(str(b) for b in data[8:12]))
            to_port, from_port = struct.unpack_from(">HH", data, 12)
            if from_port not in client.udp:
                client.udp[from_port] = addr
                self._flush_early(client, from_port)
            client.udp[from_port] = addr
            if target is None:
                self.stats["datagrams_dropped"] += 1
                return
            packet = (self.MAGIC + b"\x04" + socket.inet_aton(client.vip)
                      + struct.pack(">HH", from_port, to_port) + data[16:])
            where = target.udp.get(to_port)
            if where is not None:
                self.stats["datagrams"] += 1
                self.transport.sendto(packet, where)
            else:
                # 받는 쪽 게임이 그 UDP 포트를 아직 등록하지 않았다: DirectPlay 는 참가 요청(TCP)을 보낸 **뒤에** UDP 를 묶는다
                # → 방장의 답이 등록보다 먼저 오면 버려져 참가자가 'Host를 기다리고 있습니다' 에서 멈췄다 (2026-12-05).
                # 잠깐 맡아 두었다가 등록되는 즉시 넘긴다.
                now = time.monotonic()
                queue = [x for x in target.early.get(to_port, []) if now - x[0] < self.EARLY_SECONDS]
                if len(queue) < self.EARLY_MAX:
                    queue.append((now, packet))
                    self.stats["datagrams_early"] += 1
                else:
                    self.stats["datagrams_dropped"] += 1
                target.early[to_port] = queue

    EARLY_SECONDS, EARLY_MAX = 5.0, 64

    def _flush_early(self, client, port):
        queue = client.early.pop(port, None)
        where = client.udp.get(port)
        if not queue or where is None:
            return
        now = time.monotonic()
        for at, packet in queue:
            if now - at < self.EARLY_SECONDS:
                self.stats["datagrams"] += 1
                self.transport.sendto(packet, where)

    def summary(self) -> dict:
        return {"clients": len(self.clients), "addresses": len({c.public_ip for c in self.clients.values()}), **self.stats}


async def status(lobby, reader, writer, relay=None):
    try:
        request = await asyncio.wait_for(reader.readline(), 5)
        while (await asyncio.wait_for(reader.readline(), 5)).strip():
            pass
        path = request.split()[1].decode("ascii", "replace").split("?")[0] if len(request.split()) > 1 else "/"
        if path in ("/", "/healthz", "/online"):
            body = json.dumps({"ok": True, "version": VERSION, "online": len(lobby.members()),
                               "rooms": len(lobby.games), "relay": relay.summary() if relay else None}).encode()
            head = "200 OK"
        elif path == "/matches.json":
            body, head = json.dumps(lobby.matches.rows, ensure_ascii=False).encode(), "200 OK"
        else:
            body, head = b"{}", "404 Not Found"
        writer.write(f"HTTP/1.1 {head}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                     "Connection: close\r\n\r\n".encode() + body)
        await writer.drain()
    except (asyncio.TimeoutError, ConnectionError, OSError, IndexError):
        pass
    finally:
        writer.close()


async def serve(host, data_dir, lobby_port=LOBBY_PORT, http_port=6113, ready=None, relay_port=RELAY_PORT):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    lobby = Lobby(Accounts(data_dir / "accounts.sqlite3"), Matches(data_dir / "matches.json"),
                  os.environ.get("MMYTH_MOTD", MOTD))
    if lobby_port == 6112:
        # 스택 설정(compose)에 예전 값 --port 6112 가 남아 있는 경우: 6112 는 같은 NAS 의 태조왕건 서버가 쓰고,
        # 통합런처는 게임을 6114 로 접속시킨다 → 6112 로는 띄우지 않는다.
        LOG.warning("--port 6112 는 태조왕건 서버가 쓰는 포트입니다. %d 로 띄웁니다 (스택의 --port 값을 %d 로 바꾸세요).",
                    LOBBY_PORT, LOBBY_PORT)
        lobby_port = LOBBY_PORT
    servers = [await asyncio.start_server(lobby.connection, host, lobby_port, limit=MAX_FRAME * 2)]
    relay, relay_udp = None, None
    ports = {"lobby": servers[0].sockets[0].getsockname()[1], "http": None, "relay": None}
    if relay_port is not None:
        relay = Relay()
        try:
            relay_tcp = await asyncio.start_server(relay.connection, host, relay_port, limit=8192)
            ports["relay"] = relay_tcp.sockets[0].getsockname()[1]
            relay_udp, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: relay, local_addr=(host, ports["relay"]))
            servers.append(relay_tcp)
        except OSError as error:                 # 포트를 못 열어도 로비는 띄운다
            LOG.error("경기 중계 포트 %s 를 열 수 없습니다: %s", relay_port, error)
            relay = None
    if http_port is not None:
        http = await asyncio.start_server(lambda r, w: status(lobby, r, w, relay), host, http_port)
        servers.append(http)
        ports["http"] = http.sockets[0].getsockname()[1]
    lobby.relay = relay
    if relay is not None:
        relay.lobby = lobby
    LOG.info("MMyth NAS server %s: HQnet lobby TCP %s, status http %s, relay TCP+UDP %s", VERSION, ports["lobby"],
             ports["http"], ports["relay"])
    if ready is not None:
        ready(ports, lobby)

    async def keep_lists_fresh():                # 방이 있는 동안 로비 사람들의 방 목록을 주기적으로 맞춘다
        while True:
            await asyncio.sleep(lobby.REFRESH_EVERY)
            if lobby.games:
                lobby.refresh_all()
    fresh = asyncio.get_running_loop().create_task(keep_lists_fresh())
    try:
        await asyncio.Future()
    finally:
        fresh.cancel()
        for srv in servers:
            srv.close()
        if relay_udp is not None:
            relay_udp.close()
        for s in list(lobby.sessions):
            s.writer.close()
        lobby.accounts.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--port", type=int, default=LOBBY_PORT)
    parser.add_argument("--http-port", type=int, default=6113)
    parser.add_argument("--relay-port", type=int, default=RELAY_PORT, help="경기 중계 TCP+UDP (0 = 끔)")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.handlers.RotatingFileHandler(args.data / "server.log", maxBytes=2_000_000,
                                                                       backupCount=3, encoding="utf-8")])
    try:
        asyncio.run(serve(args.host, args.data, lobby_port=args.port, http_port=args.http_port,
                          relay_port=args.relay_port or None))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
