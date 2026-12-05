"""실시간 접속자 — 통합런처를 켜 둔 사람 수와 게임별 프리서버 접속자 수.

통합런처는 30초마다 전적 사이트(rtsarena)의 POST /api/presence 로 '살아 있음'을 알리고,
응답으로 지금 접속자 수를 받는다 (요청 하나로 보내기·받기). 보내는 것은 익명 설치 ID(무작위),
보고 있는 게임, 실행 중인 게임, 통합런처 버전뿐이다. 이름·계정·PC 정보는 보내지 않는다.
닫을 때 {"leave": true} 를 보내 바로 빠진다.

응답 형식은 rtsarena deploy/ONLINE.md:
  {"launcher": {"online": N, ...}, "servers": {"rakmu": {"online": n, "ok": true}, ...}}
게임 모듈의 server_key 가 servers 의 키다 (새 게임도 server_key 만 맞추면 표시된다).
"""
import json
import logging
import threading
import time
import urllib.request
import uuid

from . import ARENA_VERSION
from .net import USER_AGENT

log = logging.getLogger("arena")
INTERVAL = 30


def install_id(settings) -> str:
    """이 PC 의 익명 설치 ID (처음 한 번 무작위로 만들어 settings.json 에 둔다)."""
    cid = settings.get("install_id")
    if not (isinstance(cid, str) and len(cid) == 32):
        cid = uuid.uuid4().hex
        settings.set("install_id", cid)
    return cid


class Presence:
    def __init__(self, url_fn, token_fn, cid, state_fn, interval=INTERVAL, nick_fn=None):
        self.url_fn, self.token_fn, self.cid, self.state_fn = url_fn, token_fn, cid, state_fn
        self.nick_fn = nick_fn             # 채팅 닉네임 (채팅 창의 접속자 목록에 보인다 — 계정·PC 이름이 아님)
        self.interval = interval
        self.latest = None                 # 마지막으로 받은 접속자 JSON (없으면 None = 표시 안 함)
        self.updated = 0.0
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None

    def _post(self, body, timeout=8):
        url = self.url_fn()
        if not url:
            return None
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": USER_AGENT,
                                              "X-Arena-Token": self.token_fn() or ""})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(262144).decode("utf-8"))

    def beat(self):
        game, playing = self.state_fn()
        try:
            body = {"id": self.cid, "game": game, "playing": list(playing), "version": ARENA_VERSION}
            if self.nick_fn:
                body["nick"] = self.nick_fn()
            data = self._post(body)
            if isinstance(data, dict) and data.get("ok"):
                self.latest, self.updated = data, time.time()
        except Exception as exc:  # noqa: BLE001 — 서버가 없거나 끊기면 표시만 사라진다
            if self.latest is not None and time.time() - self.updated > self.interval * 3:
                self.latest = None
            log.debug("presence 실패: %s", exc)

    def poke(self):
        """게임을 바꾸거나 실행했을 때 바로 한 번 더 보낸다."""
        self._wake.set()

    def start(self):
        def loop():
            while not self._stop.is_set():
                self.beat()
                self._wake.wait(self.interval)
                self._wake.clear()
        self._thread = threading.Thread(target=loop, name="presence", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        try:
            self._post({"id": self.cid, "leave": True}, timeout=2)
        except Exception:  # noqa: BLE001
            pass

    # ── 표시용 ──────────────────────────────────────────
    def launcher_online(self):
        try:
            n = self.latest["launcher"]["online"]
            return n if isinstance(n, int) else None
        except (TypeError, KeyError):
            return None

    def has_servers(self) -> bool:
        """전적 사이트가 게임 서버 목록을 줬는가 (그런데도 어떤 게임이 없으면 사이트가 그 게임을 모르는 것)."""
        return isinstance(self.latest, dict) and isinstance(self.latest.get("servers"), dict)

    def server_online(self, key):
        """게임 서버 접속자 수. 서버 정보가 없으면 None, 확인 불가면 False."""
        try:
            s = self.latest["servers"][key]
        except (TypeError, KeyError):
            return None
        n = s.get("online")
        return n if s.get("ok") and isinstance(n, int) else False
