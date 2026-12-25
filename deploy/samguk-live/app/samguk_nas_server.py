"""삼국통일 대륙을 꿈꾸며 — FreeNet 로비 서버 (게임 안 '인터넷 플레이'의 계정·채널·채팅·방 목록).

원본: 삼국통일 FreeNet 런처(japanoxx-afk/samguk) SamKookLauncher.cs 의 LobbyServer·AccountStore·LegacyHash 를 그대로 옮겼다
([..] 표시 = 원본 이름). 원본은 런처를 켠 PC 한 대가 서버가 되고 서로 Radmin VPN 으로 붙었다 — 이 파일은 같은 규약을
NAS 에서 늘 켜 두는 서버로 돌린다 (deploy/samguk-live). 통합런처의 '이 PC 에서 서버 열기'도 이 파일을 쓴다.
Python 3.11+, 표준 라이브러리만.

  TCP 7104   로비 (게임 실행 파일에 들어 있는 포트 — 주소만 런처가 바꾼다)
  TCP 7105   상태 JSON  /healthz {"ok","online","rooms","version","relay"}   (RTS ARENA 접속자 수용, 공유기에 열 필요 없음)
  TCP·UDP 7106  경기 중계 (아래 '경기 중계' — 공유기 뒤의 사람도 포트를 열지 않고 방을 만들고 들어간다)

패킷:  E1 [종류] [전체 길이 2바이트 LE] [내용…]   (접속 직후 게임이 한 바이트 0x31 을 먼저 보낸다)

게임 → 서버                                   서버 → 게임
  (접속)                                       E1 05 04 00            안전한 첫 프레임 (게임은 무시한다)
  05 인증 난수 요청                             28 [난수 4]
  36 접속 사전 단계                             (난수를 아직 안 줬으면 28) + 36 [1]
  2A 계정 만들기 [검증값 16][토큰 4][이름\\0]     2A [1 | 0]
  29 로그인 [내 난수 4][서버 난수 4][증명 20][이름\\0]   29 [1 | 0]      증명 = LegacyHash(난수 8 + 검증값 16 + 토큰 4)
  0B 채널 목록                                  0B "FreeNet\\0\\0"
  0C 채널 들어가기                              0F [이벤트 7] … "\\0FreeNet\\0"
  0E 채팅 [글\\0]                               0F [이벤트 5] … "이름\\0글\\0"   (채널에 있는 모두에게)
  08 방 만들기·고치기 [머리 24][방 이름\\0][암호\\0][방장 맵\\0]   08 [1 | 0]
  09 방 목록 [… 16: 최대 개수]                   09 [개수 4] + 방마다 [32 + 방 이름\\0 \\0 방장 맵\\0]
  02 방 닫기 · 10 채널 나가기                     (답 없음)

비밀번호는 서버에 오지 않는다: 게임이 만든 검증값(16)·토큰(4)만 저장하고, 로그인은 난수로 만든 증명을 비교한다.
방 목록의 방장 주소 = 서버가 본 접속 주소. 실제 경기는 그 주소로 DirectPlay 직접 접속이다 (이 서버를 거치지 않는다).

경기 중계 (Relay, 1.1 — 원본에 없던 것. 천년의신화 서버의 중계와 같은 규약, 게임 쪽 = 통합런처 arena_games/samguk_p2p):
DirectPlay 는 참가자마다 TCP 2300~·UDP 2350~ 을 열고 **서로에게** 접속한다 (방장만이 아니라 모두가 들어오는 연결을 받아야 한다)
→ 공유기 뒤에서는 포트를 열지 않으면 방에 들어갈 수 없고, TCP 위주라 UDP 홀펀칭으로도 안 된다. 게임 쪽 보조 DLL 이 DirectPlay 의
소켓 호출을 받아 모든 연결을 이 서버로 돌린다 — 게임은 밖으로 나가는 연결만 쓰므로 공유기 설정이 필요 없다.
  - 조종 연결 (TCP):  게임 "CTL 1" → 서버 "OK <가상 IP> <토큰> <키> <서버가 본 IP>". 접속자마다 가상 IP(10.207.x.y)를 받고
    DirectPlay 는 서로를 그 가상 IP 로 안다.  게임 → "ENUM <방장 주소> <hex>" (방 찾기 요청; 원래 UDP 47624 로 가던 것) → 그 주소에서
    붙은 게임들에게 "ENUM <보낸 사람 가상 IP> <hex>", 보낸 쪽에는 "ENUMR <주소> <받은 게임 수> [방장 가상 IP]"
    (0 이면 그 주소에 중계를 쓰는 게임이 없다 → 게임이 원래대로 직접 보낸다: 전용 런처·같은 공유기 안·VPN).  "PING" → "PONG".
  - 연결 (TCP):  보내는 쪽 "OUT <토큰> <상대 가상 IP> <상대 포트> <내 포트>" + 자료  →  서버가 상대의 조종 연결에
    "IN <번호> <보낸 사람 가상 IP> <포트> <받는 포트>" → 상대가 새 연결로 "ACC <토큰> <번호>" → 둘을 이어 준다.
  - UDP:  "MMR" + 종류.  01 등록 [키 4][포트 2] → 02 확인.  03 보내기 [키 4][상대 가상 IP 4][상대 포트 2][내 포트 2][자료]
    → 상대에게 04 [보낸 사람 가상 IP 4][포트 2][받는 포트 2][자료].

원본에 없던 것 (늘 켜 두는 공용 서버라서): 한 주소의 접속 수·계정 만들기 수·로그인 실패 수 한도, 오래 말 없는 접속 끊기,
방장이 서버와 같은 공유기 안(사설 주소)일 때 밖의 사람에게는 서버의 공인 주소를 내주기(--public-host), 상태 JSON, 기록 파일.
"""
import argparse
import asyncio
import base64
import hmac
import ipaddress
import json
import logging
import logging.handlers
import os
import secrets
import socket
import struct
import threading
import time
from pathlib import Path

VERSION = "1.1"
LOBBY_PORT = 7104
HTTP_PORT = 7105
RELAY_PORT = 7106
VIP_NET = (10, 207)                              # 가상 IP 10.207.x.y (보조 DLL mmp2p 와 같은 값)
CHANNEL = "FreeNet"
MAX_PACKET = 8192
MAX_SESSIONS_PER_IP = 16
ACCOUNTS_PER_HOUR = 5             # 한 주소가 한 시간에 만들 수 있는 계정
AUTH_FAILS = 10                   # 10분에 이만큼 틀리면 그 주소는 잠깐 로그인 거부
AUTH_WINDOW = 600
IDLE_TIMEOUT = float(os.environ.get("SAMGUK_IDLE_TIMEOUT", 12 * 3600))
ENC = "cp949"

log = logging.getLogger("samguk")


# ── [LegacyHash] SamKook.exe 0x401C00 의 해시 — 표준 SHA-1 이 아니다 ─────────────────────────────────
def _rol(x: int, n: int) -> int:
    n &= 31
    return ((x << n) | (x >> ((32 - n) & 31))) & 0xFFFFFFFF


def legacy_hash(data: bytes) -> bytes:
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    for offset in range(0, len(data), 64):
        w = [0] * 80
        for j, b in enumerate(data[offset:offset + 64]):
            w[j // 4] |= b << ((j % 4) * 8)
        for j in range(16, 80):
            w[j] = _rol(1, w[j - 16] ^ w[j - 14] ^ w[j - 3] ^ w[j - 8])
        a, b, c, d, e = h
        for j in range(80):
            if j < 20:
                f, k = (b & c) | (~b & d), 0x5A827999
            elif j < 40:
                f, k = b ^ c ^ d, 0x6ED9EBA1
            elif j < 60:
                f, k = (b & c) | (b & d) | (c & d), 0x8F1BBCDC
            else:
                f, k = b ^ c ^ d, 0xCA62C1D6
            t = (_rol(a, 5) + (f & 0xFFFFFFFF) + e + k + w[j]) & 0xFFFFFFFF
            e, d, c, b, a = d, c, _rol(b, 30), a, t
        h = [(x + y) & 0xFFFFFFFF for x, y in zip(h, (a, b, c, d, e))]
    return struct.pack("<5I", *h)


# ── [AccountStore] 계정 파일: 줄마다 base64(이름) \t 검증값 hex \t 토큰 hex (원본 accounts.db 와 같은 형식) ─────
CREATED, EXISTING_SAME, CONFLICT, INVALID = "created", "same", "conflict", "invalid"


class AccountStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()

    @staticmethod
    def normalize(name) -> str:
        return (name or "").strip().lower()

    @staticmethod
    def valid(name: str) -> bool:
        return 2 <= len(name) <= 20 and not any(c in name for c in "\r\n\t\0")

    def load(self) -> dict:
        out = {}
        try:
            lines = self.path.read_text(encoding="utf-8-sig").splitlines()
        except OSError:
            return out
        for line in lines:
            fields = line.split("\t")
            if len(fields) != 3:
                continue
            try:
                name = base64.b64decode(fields[0], validate=True).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                continue
            out[name.lower()] = (name, fields[1], fields[2])
        return out

    def save(self, accounts: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text("".join(f"{base64.b64encode(n.encode('utf-8')).decode('ascii')}\t{v}\t{t}\n"
                                for n, v, t in accounts.values()), encoding="utf-8")
        if self.path.exists():
            try:
                os.replace(self.path, self.path.with_name(self.path.name + ".bak"))
            except OSError:
                pass
        os.replace(temp, self.path)

    def create(self, name, verifier: bytes, token: bytes) -> str:
        name = self.normalize(name)
        if not self.valid(name) or not any(verifier) or not any(token):
            return INVALID
        v, t = verifier.hex().upper(), token.hex().upper()
        with self.lock:
            accounts = self.load()
            old = accounts.get(name)
            if old:
                same = hmac.compare_digest(old[1], v) and hmac.compare_digest(old[2], t)
                return EXISTING_SAME if same else CONFLICT
            accounts[name] = (name, v, t)
            self.save(accounts)
            return CREATED

    def verify_challenge(self, name, nonces: bytes, proof: bytes) -> bool:
        with self.lock:
            account = self.load().get(self.normalize(name))
        if not account:
            return False
        stored = account[1] + account[2]
        if len(stored) != 40 or len(nonces) != 8 or len(proof) != 20:
            return False
        try:
            material = nonces + bytes.fromhex(stored)
        except ValueError:
            return False
        return hmac.compare_digest(legacy_hash(material), proof)

    def count(self) -> int:
        with self.lock:
            return len(self.load())


# ── [LobbyServer] ────────────────────────────────────────────────────────────────────────────────
def read_string(packet: bytes, offset: int) -> str:
    end = packet.find(b"\0", offset)
    raw = packet[offset:len(packet) if end < 0 else end]
    try:
        return raw.decode(ENC).strip()
    except UnicodeDecodeError:
        return raw.decode("ascii", errors="replace").strip()


def status_packet(command: int, value: int) -> bytes:
    return bytes([0xE1, command, 8, 0]) + struct.pack("<I", value & 0xFFFFFFFF)


def chat_event(kind: int, name: str, message: str) -> bytes:
    text = (name + "\0" + message + "\0").encode(ENC, errors="replace")
    head = bytearray(28)
    head[0], head[1] = 0xE1, 0x0F
    struct.pack_into("<H", head, 2, 28 + len(text))
    head[4] = kind
    return bytes(head) + text


def private_address(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_loopback or a.is_private or a.is_link_local


class Session:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        peer = writer.get_extra_info("peername") or ("?", 0)
        self.ip = str(peer[0])
        self.local_ip = str((writer.get_extra_info("sockname") or ("", 0))[0])
        self.challenge = struct.unpack("<i", secrets.token_bytes(4))[0]
        self.issued = False
        self.authenticated = False
        self.in_lobby = False
        self.id = None
        self.room = None
        self.room_packet = None
        self.write_lock = asyncio.Lock()
        self.last = time.time()

    async def send(self, data: bytes):
        async with self.write_lock:
            self.writer.write(data)
            await self.writer.drain()

    def close(self):
        try:
            self.writer.close()
        except Exception:  # noqa: BLE001 — 이미 닫힌 연결
            pass


class Limiter:
    """주소마다 일정 시간 안의 횟수."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window, self.hits = limit, window, {}

    def recent(self, key) -> list:
        now = time.time()
        hits = [t for t in self.hits.get(key, ()) if now - t < self.window]
        self.hits[key] = hits
        return hits

    def allowed(self, key) -> bool:
        return len(self.recent(key)) < self.limit

    def add(self, key):
        self.recent(key).append(time.time())


class Lobby:
    def __init__(self, accounts: AccountStore, public_host: str = "", limits: bool = True):
        self.accounts = accounts
        self.sessions = []
        self.rooms = {}                                   # 방 이름(소문자) → (방 이름, 방장 Session)
        self.public_host = public_host
        self._public = ("", 0.0)
        self.limits = limits
        self.creates = Limiter(ACCOUNTS_PER_HOUR, 3600)
        self.fails = Limiter(AUTH_FAILS, AUTH_WINDOW)
        self.started = time.time()
        self.relay = None
        self.stats = {"connections_total": 0, "logins": 0, "accounts_created": 0, "rooms_created": 0}

    # ── 상태 ──
    def online(self) -> int:
        return sum(1 for s in self.sessions if s.authenticated)

    def status(self) -> dict:
        return {"ok": True, "online": self.online(), "rooms": len(self.rooms), "version": VERSION,
                "connections": len(self.sessions), "uptime": int(time.time() - self.started), **self.stats,
                "relay": self.relay.summary() if self.relay else None}

    def public_ip(self) -> str:
        """서버의 공인 주소 (--public-host 를 푼 값, 5분 기억). 모르면 ""."""
        if not self.public_host:
            return ""
        value, when = self._public
        if time.time() - when > 300:
            try:
                value = socket.gethostbyname(self.public_host)
            except OSError:
                value = value or ""
            self._public = (value, time.time())
        return value

    def host_address(self, host: Session, requester: Session) -> str:
        """방 목록에 내줄 방장 주소. [RoomList] 는 방장이 서버와 같은 PC(127.0.0.1)면 요청자가 붙은 서버 주소를 준다.
        NAS 에서는: 방장이 서버와 같은 공유기 안(사설 주소)인데 요청자가 밖이면 서버의 공인 주소 (공유기가 같으니 공인 주소도 같다)."""
        ip = host.ip
        try:
            loopback = ipaddress.ip_address(ip).is_loopback
        except ValueError:
            return ip
        if loopback:
            return ip if requester.ip == ip else (requester.local_ip or ip)
        if private_address(ip) and not private_address(requester.ip):
            return self.public_ip() or ip
        return ip

    # ── 연결 ──
    async def connection(self, reader, writer):
        session = Session(reader, writer)
        if self.limits and sum(1 for s in self.sessions if s.ip == session.ip) >= MAX_SESSIONS_PER_IP:
            log.info("%s: 접속 수 한도", session.ip)
            session.close()
            return
        self.sessions.append(session)
        self.stats["connections_total"] += 1
        pending = bytearray()
        try:
            # 게임은 E1/05 를 무시한다 — 접속 직후 아무것도 못 받으면 멈추는 일을 피하는 안전한 첫 프레임 [AcceptLoop]
            await session.send(bytes([0xE1, 0x05, 0x04, 0x00]))
            while True:
                data = await asyncio.wait_for(reader.read(8192), IDLE_TIMEOUT)
                if not data:
                    break
                session.last = time.time()
                pending += data
                if pending and pending[0] == 0x31:        # 게임이 프레임 앞에 보내는 규약 선택 바이트 [ClientLoop]
                    del pending[0]
                while len(pending) >= 4:
                    if pending[0] != 0xE1:
                        del pending[0]
                        continue
                    length = pending[2] | (pending[3] << 8)
                    if length < 4 or length > MAX_PACKET:
                        del pending[0]
                        continue
                    if len(pending) < length:
                        break
                    packet = bytes(pending[:length])
                    del pending[:length]
                    await self.handle(session, packet)
                if len(pending) > MAX_PACKET * 2:
                    break
        except (asyncio.TimeoutError, ConnectionError, OSError, asyncio.IncompleteReadError):
            pass
        except Exception:  # noqa: BLE001 — 한 접속의 오류가 서버를 멈추지 않게
            log.exception("%s: 처리 오류", session.ip)
        finally:
            session.in_lobby = False
            if session in self.sessions:
                self.sessions.remove(session)
            self.release_room(session)
            session.close()
            if session.id:
                log.info("%s (%s) 나감", session.id, session.ip)

    def release_room(self, session: Session):
        if session.room is not None:
            owner = self.rooms.get(session.room.lower())
            if owner and owner[1] is session:
                del self.rooms[session.room.lower()]
        session.room = None
        session.room_packet = None

    # ── 요청 [HandlePacket] ──
    async def handle(self, s: Session, packet: bytes) -> bool:
        command = packet[1]
        if command == 0x09:
            await s.send(self.room_list(s, packet))
            return True
        if command == 0x0E:
            if not s.authenticated or not s.in_lobby or len(packet) < 6 or len(packet) > 165 or packet[-1] != 0:
                return True
            message = read_string(packet, 4)
            if not message or any(c in message for c in "\r\n\t"):
                return True
            talk = chat_event(5, s.id, message)
            peers = [p for p in self.sessions if p.authenticated and p.in_lobby]
            await asyncio.gather(*(self.send_chat(p, talk) for p in peers))
            return True
        if command == 0x02:
            self.release_room(s)
            return True
        if command == 0x10:
            s.in_lobby = False
            return True
        if command == 0x08:
            await s.send(status_packet(0x08, 1 if self.create_room(s, packet) else 0))
            return True
        if command == 0x05 and not s.issued:
            s.issued = True
            await s.send(status_packet(0x28, s.challenge))
            return True
        if command == 0x2A:
            await s.send(status_packet(0x2A, 1 if self.create_account(s, packet) else 0))
            return True
        if command == 0x36:
            # 로그인 전 정보. 비밀번호 증명이 아니다 (게임의 보내기 버퍼에 남은 다른 바이트가 섞여 올 수 있다)
            if not s.issued:
                s.issued = True
                await s.send(status_packet(0x28, s.challenge))
            await s.send(status_packet(0x36, 1))
            return True
        if command == 0x29:
            ok = self.login(s, packet)
            await s.send(status_packet(0x29, 1 if ok else 0))
            return True
        if command == 0x0B and s.authenticated:
            names = (CHANNEL + "\0\0").encode("ascii")
            await s.send(bytes([0xE1, 0x0B, 4 + len(names), 0]) + names)
            return True
        if command == 0x0C and s.authenticated:
            self.release_room(s)
            s.in_lobby = True
            # 게임 0x43C524: 이벤트 7 은 사용자 목록을 비우고 28 번째부터 \0 으로 끝나는 글 둘을 읽어 둘째를 보여 준다
            names = ("\0" + CHANNEL + "\0").encode("ascii")
            head = bytearray(28)
            head[0], head[1], head[2], head[4] = 0xE1, 0x0F, 28 + len(names), 7
            await s.send(bytes(head) + names)
            return True
        return False

    def create_account(self, s: Session, packet: bytes) -> bool:
        """[2A] 머리 4 + 검증값 16 + 토큰 4 + 이름\\0."""
        if len(packet) < 25:
            return False
        name = read_string(packet, 24)
        known = self.accounts.normalize(name) in self.accounts.load()
        if self.limits and not known and not self.creates.allowed(s.ip):
            log.info("%s: 계정 만들기 한도", s.ip)
            return False
        result = self.accounts.create(name, packet[4:20], packet[20:24])
        if result == CREATED:
            self.creates.add(s.ip)
            self.stats["accounts_created"] += 1
            log.info("계정 만듦: %s (%s)", safe(name), s.ip)
        return result in (CREATED, EXISTING_SAME)

    def login(self, s: Session, packet: bytes) -> bool:
        """[29] 머리 + 내 난수 4 + 서버 난수 4 + 증명 20 + 이름\\0."""
        valid = len(packet) >= 34 and s.issued and struct.unpack_from("<i", packet, 8)[0] == s.challenge
        name = read_string(packet, 32) if valid else ""
        ok = False
        if valid and (not self.limits or self.fails.allowed(s.ip)):
            ok = self.accounts.verify_challenge(name, packet[4:12], packet[12:32])
            if not ok:
                self.fails.add(s.ip)
        s.id = name if ok else None
        s.authenticated = ok
        if ok:
            self.stats["logins"] += 1
            log.info("%s (%s) 로그인", safe(name), s.ip)
        else:
            s.in_lobby = False
            self.release_room(s)
        return ok

    def create_room(self, s: Session, packet: bytes) -> bool:
        """[08] 게임 0x429900: 머리 24 + 방 이름\\0 + 암호\\0 + '방장 맵'\\0. 4번째 값 0 = 만들기, 12 = 고치기."""
        end = packet.find(b"\0", 24) if len(packet) >= 27 else -1
        pass_end = packet.find(b"\0", end + 1) if end >= 24 else -1
        info_end = packet.find(b"\0", pass_end + 1) if pass_end >= 0 else -1
        valid = (s.authenticated and len(packet) <= 512 and end > 24 and end - 24 <= 31
                 and pass_end >= 0 and pass_end - end <= 9 and info_end == len(packet) - 1)
        if not valid:
            return False
        name = read_string(packet, 24)
        operation = struct.unpack_from("<i", packet, 4)[0]
        owner = self.rooms.get(name.lower())
        if not name or operation not in (0, 12) or (owner and owner[1] is not s) or (operation != 0 and s.room != name):
            return False
        if s.room is not None and s.room != name:
            self.rooms.pop(s.room.lower(), None)
        if owner is None:
            self.stats["rooms_created"] += 1
            log.info("방 만듦: %s (%s)", safe(s.id), s.ip)
        s.room, s.room_packet = name, packet
        self.rooms[name.lower()] = (name, s)
        s.in_lobby = False
        return True

    def room_list(self, requester: Session, query: bytes) -> bytes:
        """[RoomList] 게임 0x43BF44: 줄마다 게임 종류 0, 주소 종류 8, 주소 12, 열린 방 상태 24, 글 32 부터."""
        limit = 20
        if len(query) >= 20:
            limit = max(0, min(20, struct.unpack_from("<i", query, 16)[0]))
        rows = []
        if requester.authenticated:
            for name, host in list(self.rooms.values()):
                if len(rows) >= limit:
                    break
                source = host.room_packet
                if source is None or not host.authenticated or not host.id:
                    continue
                end = source.find(b"\0", 24)
                pass_end = source.find(b"\0", end + 1)
                if pass_end != end + 1:                   # 암호 방은 내보내지 않는다 (암호 방 참가는 원본에도 없다)
                    continue
                info = read_string(source, pass_end + 1)
                space = info.find(" ")
                if space < 0:
                    continue
                game_map = info[space + 1:]
                try:
                    if len(host.id.encode(ENC)) > 20 or len(game_map.encode(ENC)) > 31:
                        continue
                    strings = (name + "\0\0" + host.id + " " + game_map + "\0").encode(ENC)
                    address = socket.inet_aton(self.host_address(host, requester))
                except (UnicodeEncodeError, OSError):
                    continue
                row = bytearray(32)
                row[0:2] = source[12:14]
                row[8] = 2
                row[12:16] = address
                row[24] = 4
                rows.append(bytes(row) + strings)
        body = struct.pack("<I", len(rows)) + b"".join(rows)
        return bytes([0xE1, 0x09]) + struct.pack("<H", (4 + len(body)) & 0xFFFF) + body

    async def send_chat(self, peer: Session, packet: bytes):
        try:
            await asyncio.wait_for(peer.send(packet), 3)
        except (asyncio.TimeoutError, ConnectionError, OSError):
            peer.close()


def safe(name) -> str:
    return (name or "(비어 있음)").replace("\r", "").replace("\n", "")


# ── 경기 중계 ────────────────────────────────────────────────────────────────────────────────────
def keepalive(writer):
    sock = writer.get_extra_info("socket")
    if sock is None:
        return
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for name, value in zip(("TCP_KEEPIDLE", "TCP_KEEPINTVL", "TCP_KEEPCNT"), (60, 20, 3)):
            if hasattr(socket, name):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
    except OSError:
        pass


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
    MAX_PER_IP = 16
    EARLY_SECONDS, EARLY_MAX = 5.0, 64

    def __init__(self, lobby=None):
        self.clients = {}                        # 가상 IP(글자) → RelayClient
        self.by_token, self.by_key = {}, {}
        self.pending = {}                        # 번호 → (받는 사람, Future)
        self.next_stream = 0
        self.next_vip = 0
        self.transport = None
        self.lobby = lobby                       # 로비 (방장 주소 ↔ 중계 접속 대조용)
        self.stats = {"streams": 0, "bytes": 0, "datagrams": 0, "enums": 0, "enum_misses": 0, "enum_orphans": 0,
                      "streams_unanswered": 0, "datagrams_early": 0, "datagrams_dropped": 0}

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
            keepalive(writer)
            line = (await asyncio.wait_for(reader.readline(), 10)).decode("ascii", "replace").split()
            if not line:
                return
            if line[0] == "CTL":
                await self._control(reader, writer, str(peer[0]))
            elif line[0] == "OUT" and len(line) >= 5:
                await self._outgoing(reader, writer, line)
            elif line[0] == "ACC" and len(line) >= 3:
                self._accepted(reader, writer, line)
                writer = None                    # 이어 준 쪽이 닫는다
        except (asyncio.TimeoutError, ConnectionError, OSError, ValueError, asyncio.LimitOverrunError):
            pass
        finally:
            if writer is not None:
                try:
                    writer.close()
                except Exception:  # noqa: BLE001
                    pass

    async def _control(self, reader, writer, public_ip):
        if len(self.clients) >= self.MAX_CLIENTS or sum(1 for c in self.clients.values() if c.public_ip == public_ip) >= self.MAX_PER_IP:
            return
        client = RelayClient(self._allocate(), public_ip, writer)
        self.clients[client.vip] = self.by_token[client.token] = self.by_key[client.key] = client
        client.tell(f"OK {client.vip} {client.token} {client.key.hex()} {public_ip}")
        log.info("relay: %s = %s", client.vip, public_ip)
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
                    # 0 = 그 주소에 중계를 쓰는 게임이 없다 → 게임이 직접 보낸다. 있으면 그 게임의 가상 IP 도 알려 준다:
                    # DirectPlay 는 방장의 주소:게임 포트로도 바로 접속한다 → 게임 쪽이 그 연결을 가상 IP(중계)로 돌린다.
                    client.tell(f"ENUMR {words[1]} {len(targets)}" + (f" {targets[0].vip}" if targets else ""))
        finally:
            for table, key in ((self.clients, client.vip), (self.by_token, client.token), (self.by_key, client.key)):
                table.pop(key, None)
            log.info("relay: %s 나감 (연결 %d개)", client.vip, client.streams)

    def same_place(self, asked: str, seen: str) -> bool:
        """방 목록이 알려 준 방장 주소(asked)와 중계가 본 주소(seen)가 같은 사람일 수 있는가. 서버와 같은 공유기 안의 방장은
        밖의 사람에게 서버의 공인 주소로 알려 준다 (Lobby.host_address) → 그 주소로 온 요청은 사설 주소의 접속에게도 간다."""
        if asked == seen:
            return True
        return bool(self.lobby and asked and asked == self.lobby.public_ip() and private_address(seen))

    def has(self, public_ip) -> bool:
        return any(c.public_ip == public_ip for c in self.clients.values())

    def orphans(self, exclude=None) -> list:
        """중계에는 붙어 있는데 그 주소가 로비 접속 주소 어느 것과도 다른 게임들 (통신사 공유 주소·이중 회선에서는 로비와 중계
        연결이 서로 다른 공인 주소로 나갈 수 있다)."""
        if self.lobby is None:
            return []
        known = {s.ip for s in self.lobby.sessions}
        return [c for c in self.clients.values() if c is not exclude and c.udp and c.public_ip not in known]

    def enum_targets(self, client, public_ip) -> list:
        """방 찾기 요청을 받을 게임들: 그 주소에서 중계에 붙은 게임. 하나도 없는데 로비에는 그 주소의 방장이 있으면, 로비 주소와
        짝이 안 맞는 중계 접속(orphans)에게 보낸다 — 방을 연 게임만 답하므로 엉뚱한 사람이 받아도 해가 없다."""
        targets = [c for c in self.clients.values()
                   if c is not client and c.udp and self.same_place(public_ip, c.public_ip)]
        if targets or self.lobby is None:
            return targets
        if any(self.same_place(public_ip, host.ip) for _, host in self.lobby.rooms.values()):
            targets = self.orphans(exclude=client)
            if targets:
                self.stats["enum_orphans"] += 1
                log.info("relay: ENUM %s → 주소가 다른 중계 접속 %d개", public_ip, len(targets))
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
        try:
            far_reader, far_writer = await asyncio.wait_for(ready, self.PENDING_SECONDS)
        except asyncio.TimeoutError:
            self.stats["streams_unanswered"] += 1
            log.info("relay: 연결 %d — %s 가 받지 않음", number, target.vip)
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
            first = from_port not in client.udp
            client.udp[from_port] = addr
            if first:
                self._flush_early(client, from_port)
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
                # 받는 쪽 게임이 그 UDP 포트를 아직 등록하지 않았다: DirectPlay 는 참가 요청(TCP)을 보낸 뒤에 UDP 를 묶는다
                # → 방장의 답이 등록보다 먼저 오면 잠깐 맡아 두었다가 등록되는 즉시 넘긴다.
                now = time.monotonic()
                queue = [x for x in target.early.get(to_port, []) if now - x[0] < self.EARLY_SECONDS]
                if len(queue) < self.EARLY_MAX:
                    queue.append((now, packet))
                    self.stats["datagrams_early"] += 1
                else:
                    self.stats["datagrams_dropped"] += 1
                target.early[to_port] = queue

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


# ── 상태 JSON ────────────────────────────────────────────────────────────────────────────────────
async def http_status(lobby: Lobby, reader, writer):
    try:
        line = await asyncio.wait_for(reader.readline(), 5)
        parts = line.decode("latin-1").split()
        path = parts[1].split("?")[0] if len(parts) >= 2 else ""
        if path in ("/", "/healthz", "/online"):
            body, code = json.dumps(lobby.status()).encode(), "200 OK"
        else:
            body, code = b'{"ok": false}', "404 Not Found"
        writer.write(f"HTTP/1.1 {code}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                     "Cache-Control: no-store\r\nConnection: close\r\n\r\n".encode() + body)
        await writer.drain()
    except (asyncio.TimeoutError, ConnectionError, OSError, IndexError):
        pass
    finally:
        try:
            writer.close()
        except Exception:  # noqa: BLE001
            pass


async def serve(lobby: Lobby, host="0.0.0.0", port=LOBBY_PORT, http_port=0, ready=None, relay_port=0):
    servers = [await asyncio.start_server(lobby.connection, host, port, limit=MAX_PACKET * 2)]
    relay_udp, relay_at = None, None
    if relay_port:                               # 0 = 끔, -1 = 빈 포트 아무거나 (시험)
        relay = Relay(lobby)
        try:
            relay_tcp = await asyncio.start_server(relay.connection, host, max(relay_port, 0), limit=8192)
            relay_at = relay_tcp.sockets[0].getsockname()[1]
            relay_udp, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda: relay, local_addr=(host, relay_at))
            servers.append(relay_tcp)
            lobby.relay = relay
            relay.port = relay_at
        except OSError as error:                 # 포트를 못 열어도 로비는 띄운다
            log.error("경기 중계 포트 %s 를 열 수 없습니다: %s", relay_port, error)
    if http_port:
        servers.append(await asyncio.start_server(lambda r, w: http_status(lobby, r, w), host, http_port))
    log.info("SamGuk FreeNet server %s: lobby TCP %s%s%s, accounts %d", VERSION,
             servers[0].sockets[0].getsockname()[1], f", status http {http_port}" if http_port else "",
             f", relay TCP+UDP {relay_at}" if relay_at else "", lobby.accounts.count())
    if ready is not None:
        ready(servers)
    try:
        await asyncio.gather(*(s.serve_forever() for s in servers))
    finally:
        for s in servers:
            s.close()
        if relay_udp is not None:
            relay_udp.close()


class LocalServer:
    """통합런처의 '이 PC 에서 서버 열기' [LauncherForm.ToggleServer]: 다른 스레드에서 같은 서버를 돌린다."""

    def __init__(self, data_dir, port=LOBBY_PORT):
        self.lobby = Lobby(AccountStore(Path(data_dir) / "accounts.db"), limits=False)
        self.port = port
        self.loop = None
        self.thread = None
        self.task = None
        self.error = None
        self.bound = threading.Event()

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, timeout=5.0):
        if self.running:
            return
        self.error = None
        self.bound.clear()

        def run():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.task = self.loop.create_task(serve(self.lobby, "0.0.0.0", self.port, 0, lambda _s: self.bound.set()))
            try:
                self.loop.run_until_complete(self.task)
            except asyncio.CancelledError:
                pass
            except OSError as exc:
                self.error = exc
            finally:
                self.bound.set()
                self.loop.close()

        self.thread = threading.Thread(target=run, name="samguk-server", daemon=True)
        self.thread.start()
        self.bound.wait(timeout)
        if self.error:
            raise self.error

    def stop(self):
        if self.running and self.loop is not None and self.task is not None:
            self.loop.call_soon_threadsafe(self.task.cancel)
            self.thread.join(3)
        self.thread = None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=LOBBY_PORT)
    parser.add_argument("--http-port", type=int, default=HTTP_PORT)
    parser.add_argument("--relay-port", type=int, default=RELAY_PORT, help="경기 중계 TCP+UDP (0 = 끔)")
    parser.add_argument("--data", default="data", help="accounts.db · server.log 를 두는 폴더")
    parser.add_argument("--public-host", default=os.environ.get("SAMGUK_PUBLIC_HOST", ""),
                        help="서버의 공인 주소(도메인). 서버와 같은 공유기 안의 방장을 밖의 사람에게 이 주소로 내준다")
    a = parser.parse_args()
    data = Path(a.data)
    data.mkdir(parents=True, exist_ok=True)
    handlers = [logging.StreamHandler()]
    try:
        handlers.append(logging.handlers.RotatingFileHandler(data / "server.log", maxBytes=2_000_000, backupCount=3,
                                                             encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=handlers)
    lobby = Lobby(AccountStore(data / "accounts.db"), a.public_host)
    try:
        asyncio.run(serve(lobby, a.host, a.port, a.http_port, relay_port=a.relay_port))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
