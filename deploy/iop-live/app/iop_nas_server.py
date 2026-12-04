"""임팩트 오브 파워 NAS 서버 — 로비(원본 iop_server) + 홀펀칭 중개 + 방 접속 중계 + 접속자 수.

원본 런처(japanoxx-afk/iop)의 로비 서버 `iop_server`(같은 폴더에 그대로 둔다)를 고치지 않고 불러 쓰고,
NAS 에서 여러 사람이 공유기 설정 없이 대전할 수 있게 세 가지를 더한다 (통합런처의 wsock32 프록시 iopp2p 와 짝):

  TCP 6300·6302·6305  로비 (게임이 번호를 고정해서 쓴다)
  UDP 6307            홀펀칭 중개 "RKP2" — 게임 UDP 4802 끼리 직접 뚫고, 안 뚫리면 서버가 대신 전달
  TCP 6307            방 접속 중계 — 참가자가 방장 TCP 4801 에 직접 못 붙을 때 서버가 이어 준다
  TCP 6306            게임 파일 목록 (원본 런처가 게임 시작 전에 서버와 비교하는 것. data/manifest.json 이 있으면 그것,
                      없으면 '비교 안 함' 표시 — 통합런처가 알아본다)
  TCP 6308            상태 JSON  /healthz  {"ok", "online", "rooms", "version"} , /matches.json (전적)

전적 (1.3): 게임은 경기가 끝나면 로비에 결과(kind 13: value 0 = 승리, 1 = 패배)를 보낸다 — 사람끼리 한 경기이고
3분쯤(2700틱) 넘었을 때만. 원본 서버는 받기만 하고 버렸다. 여기서는 방장이 경기를 시작할 때(kind 12) 방에 있던
사람들을 기억해 두었다가 결과를 data/matches.json 에 적는다 (라크무·태조왕건 서버와 같은 형식 → 전적 사이트 rtsarena 가 읽음).
로비 유저 목록의 승·패 숫자도 이 기록에서 센다.

같은 방에 있(었)던 사람끼리만 중개한다. Python 3.11+, 표준 라이브러리만.
"""
import argparse
import asyncio
import itertools
import json
import logging
import logging.handlers
import os
import socket
import sqlite3
import struct
import time
from pathlib import Path

from iop_server.main import Accounts, Client, Lobby
from iop_server.protocol import cstring, packet, read_packet

VERSION = "1.3"
LOG = logging.getLogger("iop")
LOBBY_PORTS = (6300, 6302, 6305)
P2P_MAGIC = b"RKP2"
HELLO, QUERY, RELAY, DELIVER = 0x01, 0x02, 0x10, 0x11
HELLO_ACK, ENDPOINT, PUNCH_REQ, UNKNOWN = 0x81, 0x82, 0x83, 0x84
EP_TTL = 60.0                 # DLL 은 10초마다 HELLO 를 보낸다
PAIR_TTL = 6 * 3600.0         # 같은 방에 있었던 두 주소는 이 시간 동안 중개 (게임 중에 방 기록이 지워져도 유지)
MAX_PAYLOAD = 1100
RELAY_MAGIC = "IOPR1"
RELAY_WAIT = 8.0
RELAY_LIMIT_PER_IP = 16
# 로비 연결을 끊는 무소식 시간. 원본 iop_server 는 600초인데, 게임은 대전 중에 로비로 아무것도 보내지 않는다 →
# 10분 넘는 경기 뒤 로비로 돌아오면 연결이 이미 끊겨 있어 유저 목록이 비어 보였다 (1.2 에서 고침).
# 죽은 연결은 TCP keepalive (1분 무소식 뒤 20초 간격 4번) 로 알아낸다.
IDLE_TIMEOUT = float(os.environ.get("IOP_IDLE_TIMEOUT", 12 * 3600))
KEEPALIVE = (60, 20, 4)       # 처음 확인까지(초), 간격(초), 횟수
WIN, LOSE = 1, 2              # matches.json 결과 코드 (3 = 무승부는 게임이 보내지 않는다)
GAME_TTL = 12 * 3600.0        # 시작만 하고 결과가 안 온 경기를 기억하는 시간
MATCH_KEEP = 20000            # matches.json 에 남기는 경기 수


def _text(raw: bytes) -> str:
    try:
        return raw.decode("cp949").strip()
    except UnicodeDecodeError:
        return raw.decode("latin-1", "replace").strip()


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Matches:
    """경기 결과 기록 (data/matches.json).

    [{"id", "time"(첫 결과 시각), "started", "room", "map": "", "players": [계정…],
      "results": {계정: {"code": 1 승 | 2 패, "at": 시각, "dis"?: true}}}]
    "dis" = 결과를 보내지 않고 나간 사람 (1:1 에서 상대 결과의 반대로 채움).
    """

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.rows = []
        self.tally = {}                         # 계정(소문자) -> [승, 패]
        self.pending = {}                       # uid -> 진행 중 경기 (같은 dict 를 참가자들이 함께 가리킨다)
        if self.path:
            try:
                rows = json.loads(self.path.read_text(encoding="utf-8"))
                self.rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
            except (OSError, ValueError):
                self.rows = []
        for row in self.rows:
            for name, res in (row.get("results") or {}).items():
                self._count(name, res.get("code") if isinstance(res, dict) else None)

    def _count(self, name, code, sign=1):
        if code in (WIN, LOSE):
            self.tally.setdefault(name.lower(), [0, 0])[code - 1] += sign

    def record_of(self, name: str):
        return tuple(self.tally.get(name.lower(), (0, 0)))

    def save(self):
        if not self.path:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.rows[-MATCH_KEEP:], ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            LOG.warning("matches.json 저장 실패: %s", exc)

    def start(self, room):
        """방장이 경기를 시작했다. 사람이 둘 이상일 때만 기억한다."""
        members = [m for m in room.members if m.uid]
        if len(members) < 2:
            return None
        now = time.monotonic()
        for uid, game in list(self.pending.items()):
            if now - game["_at"] > GAME_TTL:
                del self.pending[uid]
        game = {"id": f"{int(time.time())}-{room.rid}", "time": "", "started": _now(), "room": _text(room.title),
                "map": "", "players": sorted(_text(m.name) for m in members), "results": {},
                "_at": now, "_uids": {m.uid: _text(m.name) for m in members}, "_saved": False}
        for m in members:
            self.close(m.uid)                   # 전 경기 결과를 안 보낸 채 새 경기를 시작한 사람
            self.pending[m.uid] = game
        LOG.info("MATCH start room=%s players=%s", game["room"], ", ".join(game["players"]))
        return game

    def _set(self, game, name, code, dis=False):
        if name in game["results"]:
            return False
        at = _now()
        game["results"][name] = {"code": code, "at": at, **({"dis": True} if dis else {})}
        game["time"] = game["time"] or at
        self._count(name, code)
        if not game["_saved"]:
            game["_saved"] = True
            self.rows.append({k: v for k, v in game.items() if not k.startswith("_")})
        self.rows[self._index(game)] = {k: v for k, v in game.items() if not k.startswith("_")}
        self.save()
        return True

    def _index(self, game):
        for i in range(len(self.rows) - 1, -1, -1):
            if self.rows[i].get("id") == game["id"]:
                return i
        self.rows.append({})
        return len(self.rows) - 1

    def report(self, uid, value):
        """게임이 보낸 결과. value 0 = 승리, 1 = 패배. 반환: 그 계정 이름 (기록했을 때)."""
        game = self.pending.pop(uid, None)
        if game is None or value not in (0, 1):
            return None
        name = game["_uids"][uid]
        if not self._set(game, name, WIN if value == 0 else LOSE):
            return None
        LOG.info("MATCH result %s = %s (room=%s)", name, "win" if value == 0 else "lose", game["room"])
        return name

    def close(self, uid):
        """결과를 보내지 않은 채 로비를 떠났거나 다른 방으로 갔다. 1:1 이고 상대 결과가 있으면 그 반대로 채운다."""
        game = self.pending.pop(uid, None)
        if game is None:
            return None
        name = game["_uids"][uid]
        others = [n for n in game["players"] if n != name]
        if len(game["players"]) == 2 and others[0] in game["results"]:
            code = LOSE if game["results"][others[0]]["code"] == WIN else WIN
            if self._set(game, name, code, dis=True):
                LOG.info("MATCH result %s = %s (보고 없이 나감, 상대 결과의 반대)", name, "win" if code == WIN else "lose")
                return name
        return None


class ArenaClient(Client):
    """원본 Client + 유저 목록에 승·패 숫자 (원본은 0 으로 보낸다)."""
    stats = None                                # Matches

    def user_record(self, action=0):
        data = bytearray(super().user_record(action))
        if self.stats is not None and self.name:
            wins, losses = self.stats.record_of(_text(self.name))
            struct.pack_into("<HH", data, 1, min(wins, 65535), min(losses, 65535))
        return bytes(data)


class NasAccounts(Accounts):
    """원본 계정 저장소를 NAS 공유 폴더에서 쓰기.

    NAS/VM 공유 폴더는 SQLite 파일 잠금이 풀리지 않아 "database is locked" 로 서버가 시작도 못 한다
    (삼국지천명2 서버 1.3.60 과 같은 문제). 이 프로세스만 파일을 쓰므로 파일 잠금 없이 연다 (nolock=1).
    IOP_SQLITE_LOCKING=1 이면 원본처럼 잠금을 쓴다 (로컬 디스크).
    """

    def __init__(self, path):
        if os.environ.get("IOP_SQLITE_LOCKING") == "1":
            super().__init__(path)
            return
        path = Path(path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.touch()                           # nolock 으로 열 때는 파일이 먼저 있어야 한다
        self.db = sqlite3.connect(f"{path.as_uri()}?nolock=1", uri=True)
        self.db.execute("PRAGMA journal_mode=MEMORY")   # 공유 폴더에 -journal 파일을 만들고 지우지 않는다
        self.db.execute("CREATE TABLE IF NOT EXISTS accounts (id INTEGER PRIMARY KEY, name BLOB UNIQUE, salt BLOB, digest BLOB)")
        self.db.commit()


class ArenaLobby(Lobby):
    """원본 로비 + '같은 방이었던 주소 쌍' 기록 (홀펀칭·중계 허용 범위)."""

    def __init__(self, accounts, matches=None):
        super().__init__(accounts)
        self.pairs = {}                        # frozenset({ip, ip}) -> 마지막 시각
        self.matches = matches or Matches()

    def remember(self):
        now = time.monotonic()
        for room in self.rooms.values():
            ips = {m.ip for m in room.members}
            for a, b in itertools.combinations(sorted(ips), 2):
                self.pairs[frozenset((a, b))] = now
        if len(self.pairs) > 4096:
            self.pairs = {k: t for k, t in self.pairs.items() if now - t < PAIR_TTL}

    async def handle(self, client, kind, value, body, port):
        if kind == 19 and client.uid:          # 채팅: 원본은 보낸 사람에게도 되돌려 보낸다
            return self.chat(client, value, body)
        if kind == 13 and client.uid:          # 경기 결과 (원본은 받기만 한다)
            return self.result(client, value)
        room = self.rooms.get(client.room) if kind == 12 else None
        before = room.state if room else 0
        await super().handle(client, kind, value, body, port)
        if kind in (7, 10):                    # 방 만들기·들어가기
            self.remember()
            if client.room and self.matches.close(client.uid):
                self.users_update(client)
        elif room and room.host is client and not before and room.state:
            self.matches.start(room)           # 방장이 경기를 시작

    def result(self, client, value):
        if self.matches.report(client.uid, value):
            self.users_update(client)          # 유저 목록의 승·패 숫자
        else:
            LOG.info("Match result ignored uid=%s value=%s (시작 기록 없음)", client.uid, value)

    def chat(self, client, value, body):
        """채팅을 보낸 사람을 뺀 모두에게. 게임은 자기가 친 글을 직접 화면에 넣으므로, 서버가 되돌려 보내면
        내 글만 두 번 보인다 (삼국지천명2 서버 1.3.63 과 같은 문제). 나머지 검사·형식은 원본과 같다."""
        if len(body) < 6 or len(body) > 1024 or b"\0" not in body[5:]:
            raise ValueError("malformed chat")
        if body[0] != 0:
            raise ValueError("unsupported chat scope")
        data = packet(19, value, body[:1] + struct.pack("<I", client.uid) + cstring(body[5:]) + b"\0")
        for other in self.clients:
            if other.uid and other is not client:
                other.send(data)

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
        """원본 Lobby.connection 과 같다 — 다른 점: 무소식 제한 600초 → IDLE_TIMEOUT, TCP keepalive.
        (대전 중에는 로비 연결이 조용하다. 600초에 끊으면 그 사람이 목록에서 빠지고, 경기 뒤 로비가 빈 화면이 된다.)"""
        task = asyncio.current_task()
        self.tasks.add(task)
        client = ArenaClient(writer, writer.get_extra_info("peername")[0])
        client.stats = self.matches
        if client.ip.startswith("127.") and self.advertised_ip:
            client.ip = self.advertised_ip
        port = writer.get_extra_info("sockname")[1]
        self.keepalive(writer)
        self.clients.add(client)
        LOG.info("Connected port=%s", port)
        try:
            while True:
                kind, value, body = await asyncio.wait_for(read_packet(reader), timeout=IDLE_TIMEOUT)
                await self.handle(client, kind, value, body, port)
                await asyncio.wait_for(writer.drain(), timeout=10)
        except (asyncio.IncompleteReadError, ConnectionError, TimeoutError, OSError):
            pass
        except ValueError as exc:
            LOG.warning("Rejected client: %s", exc)
        except Exception:  # noqa: BLE001
            LOG.exception("Connection failure")
        finally:
            self.leave(client)
            self.clients.discard(client)
            if client.uid:
                self.matches.close(client.uid)
                self.users_update(client, 1)
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass
            LOG.info("Disconnected uid=%s", client.uid)
            self.tasks.discard(task)

    def allowed(self, a, b):
        t = self.pairs.get(frozenset((a, b)))
        return bool(t and time.monotonic() - t < PAIR_TTL)

    def hosting(self, ip):
        """그 주소의 사람이 방장인 방이 있는가 (중계 접속 허용 조건)."""
        return any(r.host.ip == ip for r in self.rooms.values())

    def member_of_host(self, joiner_ip, host_ip):
        return any(r.host.ip == host_ip and any(m.ip == joiner_ip for m in r.members) for r in self.rooms.values())


class Rendezvous(asyncio.DatagramProtocol):
    """RKP2 (라크무 P2PRendezvous·태조왕건 더미서버와 같은 규약)."""

    def __init__(self, lobby):
        self.lobby = lobby
        self.endpoints = {}                    # 공인 IP -> ((ip, port), 시각)
        self.seen = set()
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def endpoint(self, ip):
        e = self.endpoints.get(ip)
        return e[0] if e and time.monotonic() - e[1] <= EP_TTL else None

    @staticmethod
    def pack(ep):
        return socket.inet_aton(ep[0]) + struct.pack("!H", ep[1])

    def note(self, key, text):
        if key not in self.seen:
            if len(self.seen) > 2048:
                self.seen.clear()
            self.seen.add(key)
            LOG.info(text)

    def datagram_received(self, data, addr):
        try:
            self.handle(data, addr)
        except Exception:  # noqa: BLE001 — 한 패킷의 오류가 중개를 멈추게 하지 않는다
            LOG.exception("P2P packet error from %s", addr)

    def handle(self, data, addr):
        if len(data) < 5 or data[:4] != P2P_MAGIC:
            return
        kind, body, src = data[4], data[5:], addr[0]
        send = self.transport.sendto
        if kind == HELLO:
            if self.endpoint(src) != addr:
                LOG.info("P2P %s endpoint %s:%s", src, *addr)
            self.endpoints[src] = (addr, time.monotonic())
            send(P2P_MAGIC + bytes([HELLO_ACK]) + self.pack(addr), addr)
            return
        if kind not in (QUERY, RELAY) or len(body) < 4:
            return
        self.endpoints[src] = (addr, time.monotonic())
        game_ip = socket.inet_ntoa(body[:4])
        other = self.endpoint(game_ip) if self.lobby.allowed(src, game_ip) else None
        if kind == QUERY:
            if other is None:
                self.note(("unknown", src, game_ip), f"P2P {src} asked for {game_ip}: 같은 방 상대가 아니거나 아직 등록 전")
                send(P2P_MAGIC + bytes([UNKNOWN]) + body[:4], addr)
                return
            send(P2P_MAGIC + bytes([ENDPOINT]) + body[:4] + self.pack(other), addr)
            send(P2P_MAGIC + bytes([PUNCH_REQ]) + socket.inet_aton(src) + self.pack(addr), other)
            self.note(("punch", src, game_ip), f"P2P PUNCH {addr[0]}:{addr[1]} <-> {other[0]}:{other[1]}")
            return
        payload = body[4:]
        if other is None or not payload or len(payload) > MAX_PAYLOAD:
            return
        send(P2P_MAGIC + bytes([DELIVER]) + socket.inet_aton(src) + payload, other)
        self.note(("relay", src, game_ip), f"P2P RELAY {src} -> {game_ip} (홀펀칭 실패, 서버가 전달)")


class RoomRelay:
    """방 접속(TCP 4801) 중계.

    방장 프록시:  'IOPR1 HOST'            → 'OK <방장 공인 IP>' , 이후 'OPEN <번호> <참가자 IP>' / 'PING'
    참가자 프록시: 'IOPR1 ASK <방장 IP>'    → 'YES' / 'NO' (NO 면 예전처럼 방장에게 직접 접속)
    참가자 프록시: 'IOPR1 JOIN <방장 IP>'   → 'OK <참가자 공인 IP>' 뒤로는 방장 게임과 주고받는 그대로
    방장 프록시:  'IOPR1 DATA <번호>'      → 이 연결이 그 참가자와 이어진다
    """

    def __init__(self, lobby):
        self.lobby = lobby
        self.hosts = {}                        # 방장 공인 IP -> writer
        self.pending = {}                      # 번호 -> Future((reader, writer))
        self.ids = itertools.count(1)
        self.active = {}                       # IP -> 진행 중 연결 수

    async def connection(self, reader, writer):
        ip = writer.get_extra_info("peername")[0]
        self.active[ip] = self.active.get(ip, 0) + 1
        try:
            if self.active[ip] > RELAY_LIMIT_PER_IP:
                return
            line = await asyncio.wait_for(reader.readline(), 10)
            words = line.decode("ascii", "replace").split()
            if len(words) < 2 or words[0] != RELAY_MAGIC:
                return
            if words[1] == "HOST":
                await self.host(ip, reader, writer)
            elif words[1] == "ASK" and len(words) == 3:      # 중계로 들어갈 수 있는 방장인가 (참가자 프록시가 먼저 묻는다)
                writer.write(b"YES\n" if self.ready(ip, words[2]) else b"NO\n")
                await writer.drain()
            elif words[1] == "JOIN" and len(words) == 3:
                await self.join(ip, words[2], reader, writer)
            elif words[1] == "DATA" and len(words) == 3 and words[2].isdigit():
                future = self.pending.get(int(words[2]))
                if future and not future.done():
                    done = asyncio.get_running_loop().create_future()
                    future.set_result((reader, writer, done))
                    await done                  # 참가자 쪽 작업이 두 연결을 이어 준 뒤 끝낸다
        except (asyncio.TimeoutError, ConnectionError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            self.active[ip] -= 1
            if not self.active[ip]:
                del self.active[ip]
            writer.close()

    async def host(self, ip, reader, writer):
        old = self.hosts.get(ip)
        if old:
            old.close()
        self.hosts[ip] = writer
        writer.write(f"OK {ip}\n".encode())
        LOG.info("RELAY host ready %s", ip)
        try:
            while True:
                try:
                    data = await asyncio.wait_for(reader.read(64), 20)
                    if not data:
                        break
                except asyncio.TimeoutError:
                    writer.write(b"PING\n")
                    await writer.drain()
        finally:
            if self.hosts.get(ip) is writer:
                del self.hosts[ip]
            LOG.info("RELAY host gone %s", ip)

    def ready(self, ip, host_ip):
        host = self.hosts.get(host_ip)
        return bool(host and not host.is_closing() and self.lobby.member_of_host(ip, host_ip))

    async def join(self, ip, host_ip, reader, writer):
        host = self.hosts.get(host_ip)
        if not self.ready(ip, host_ip):
            LOG.info("RELAY join refused %s -> %s (host ready=%s)", ip, host_ip, bool(host))
            writer.write(b"NO\n")
            await writer.drain()
            return
        rid = next(self.ids)
        future = self.pending[rid] = asyncio.get_running_loop().create_future()
        try:
            host.write(f"OPEN {rid} {ip}\n".encode())
            await host.drain()
            h_reader, h_writer, done = await asyncio.wait_for(future, RELAY_WAIT)
        except (asyncio.TimeoutError, ConnectionError, OSError):
            writer.write(b"NO\n")
            await writer.drain()
            return
        finally:
            self.pending.pop(rid, None)
        try:
            writer.write(f"OK {ip}\n".encode())
            LOG.info("RELAY %s <-> host %s (#%s)", ip, host_ip, rid)
            await asyncio.gather(self.pipe(reader, h_writer), self.pipe(h_reader, writer))
        finally:
            h_writer.close()
            if not done.done():
                done.set_result(None)

    @staticmethod
    async def pipe(reader, writer):
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                if writer.can_write_eof():
                    writer.write_eof()
            except (OSError, RuntimeError):
                writer.close()


async def status(lobby, reader, writer):
    try:
        request = await asyncio.wait_for(reader.readline(), 5)
        while (await asyncio.wait_for(reader.readline(), 5)).strip():
            pass
        path = request.split()[1].decode("ascii", "replace") if len(request.split()) > 1 else "/"
        if path.split("?")[0] in ("/", "/healthz", "/online"):
            body = json.dumps({"ok": True, "version": VERSION, "online": sum(1 for c in lobby.clients if c.uid),
                               "rooms": len(lobby.rooms)}).encode()
            head = "200 OK"
        elif path.split("?")[0] == "/matches.json":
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


async def sync(data_dir, reader, writer):
    """원본 런처의 '서버와 게임 파일 비교'(iop_sync.fetch_manifest): [길이 4바이트][JSON]."""
    try:
        try:
            payload = json.dumps(json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))).encode()
        except (OSError, ValueError):
            payload = json.dumps({"protocol": 1, "files": {}, "arena_nas": True}).encode()
        writer.write(struct.pack("<I", len(payload)) + payload)
        await asyncio.wait_for(writer.drain(), 5)
    except (asyncio.TimeoutError, ConnectionError, OSError):
        pass
    finally:
        writer.close()


async def serve(host, data_dir, lobby_ports=LOBBY_PORTS, p2p_port=6307, relay_port=6307, http_port=6308, ready=None,
                sync_port=6306):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    accounts = NasAccounts(data_dir / "accounts.sqlite3")
    lobby = ArenaLobby(accounts, Matches(data_dir / "matches.json"))
    relay = RoomRelay(lobby)
    loop = asyncio.get_running_loop()
    servers = [await asyncio.start_server(lobby.connection, host, port, limit=4096) for port in lobby_ports]
    servers.append(await asyncio.start_server(relay.connection, host, relay_port, limit=256))
    sync_server = await asyncio.start_server(lambda r, w: sync(data_dir, r, w), host, sync_port)
    if http_port is not None:
        servers.append(await asyncio.start_server(lambda r, w: status(lobby, r, w), host, http_port))
    transport, _ = await loop.create_datagram_endpoint(lambda: Rendezvous(lobby), local_addr=(host, p2p_port))
    ports = dict(lobby=[s.sockets[0].getsockname()[1] for s in servers[:len(lobby_ports)]],
                 relay=servers[len(lobby_ports)].sockets[0].getsockname()[1],
                 p2p=transport.get_extra_info("sockname")[1],
                 http=servers[-1].sockets[0].getsockname()[1] if http_port is not None else None,
                 sync=sync_server.sockets[0].getsockname()[1])
    servers.append(sync_server)
    LOG.info("IOP NAS server %s: lobby TCP %s, file list TCP %s, relay TCP %s, hole punching UDP %s, status http %s",
             VERSION, ports["lobby"], ports["sync"], ports["relay"], ports["p2p"], ports["http"])
    if ready is not None:
        ready(ports, lobby)
    try:
        await asyncio.Future()
    finally:
        transport.close()
        for s in servers:
            s.close()
        for c in list(lobby.clients):
            c.writer.close()
        accounts.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--p2p-port", type=int, default=6307)
    parser.add_argument("--relay-port", type=int, default=6307)
    parser.add_argument("--http-port", type=int, default=6308)
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.handlers.RotatingFileHandler(args.data / "server.log", maxBytes=2_000_000,
                                                                       backupCount=3, encoding="utf-8")])
    try:
        asyncio.run(serve(args.host, args.data, p2p_port=args.p2p_port, relay_port=args.relay_port,
                          http_port=args.http_port))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
