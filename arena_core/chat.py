"""통합런처 채팅 — 통합런처를 켜 둔 사람끼리 나누는 간단한 대화 + 알림 글 (배틀넷 접속·방 생성).

서버 = 전적 사이트(rtsarena) /api/chat (rtsarena deploy/ONLINE.md):
  GET  ?after=N                          N 번 뒤의 글
  POST {id, nick, text, after}           글 쓰기
  POST {id, nick, event:"enter", game}   '○○ 님이 △△ 배틀넷에 접속했습니다' (게임을 멀티로 실행했을 때)
보내는 것은 익명 설치 ID(접속자 확인용, presence 와 같은 값)·닉네임·글뿐이다. 닉네임은 처음에 무작위로 만든다 (계정 아님).
방 생성 알림은 서버가 게임 서버의 방 수를 보고 직접 남긴다.

채팅 창이 열려 있으면 FAST 초, 아니면 SLOW 초마다 새 글을 읽는다 (새 글 수 표시·트레이 알림용).
화면 쪽은 version 이 바뀌었는지만 보면 된다 (스레드에서 화면을 만지지 않는다).
"""
from __future__ import annotations

import json
import logging
import random
import threading
import urllib.error
import urllib.request

from .net import USER_AGENT

log = logging.getLogger("arena")
FAST, SLOW = 3, 12
KEEP = 300
MAX_TEXT = 200

ADJECTIVES = ("용감한", "날쌘", "조용한", "씩씩한", "느긋한", "빛나는", "든든한", "재빠른", "슬기로운", "엉뚱한",
              "배고픈", "졸린", "신나는", "단단한", "수줍은", "당당한", "푸른", "붉은", "하얀", "검은")
ANIMALS = ("호랑이", "매", "늑대", "곰", "여우", "수달", "고래", "두루미", "사슴", "표범",
           "독수리", "거북", "너구리", "부엉이", "고양이", "돌고래", "까치", "토끼", "용", "해태")


def random_nick(rng=random) -> str:
    return f"{rng.choice(ADJECTIVES)} {rng.choice(ANIMALS)} {rng.randint(10, 99)}"


def mentions(text: str, nick: str) -> bool:
    """글에 '@닉네임' 이 있나 (대소문자·앞뒤 공백 무시). 닉네임 안의 공백도 그대로 맞춘다 ('@용감한 곰 12')."""
    nick = (nick or "").strip().lower()
    return bool(nick) and ("@" + nick) in str(text or "").lower()


def tag_spans(text: str, names) -> list:
    """글에서 '@닉네임' 부분의 (시작, 끝, 닉네임) — 아는 닉네임(접속자·나) 중 긴 것부터 맞춘다 ('@용감한 곰 12').
    아는 이름에 없는 '@단어' 는 공백 앞까지를 태그로 본다."""
    text, low = str(text or ""), str(text or "").lower()
    known = sorted({str(n).strip() for n in names or () if str(n).strip()}, key=len, reverse=True)
    spans, i = [], low.find("@")
    while i >= 0:
        hit = next((n for n in known if low.startswith("@" + n.lower(), i)), None)
        if hit is None:
            end = i + 1
            while end < len(text) and not text[end].isspace() and text[end] != "@":
                end += 1
            if end > i + 1:
                spans.append((i, end, text[i + 1:end]))
        else:
            end = i + 1 + len(hit)
            spans.append((i, end, hit))
        i = low.find("@", max(end, i + 1))
    return spans


def complete_candidates(names, query: str, me: str = "") -> list:
    """'@' 뒤에 친 글자로 시작하는 접속자 닉네임 (대소문자 무시, 나는 뺌, 앞에서 맞는 것 먼저·가나다순)."""
    q = str(query or "").lower()
    out = [n for n in names or () if n and n != me and n.lower().startswith(q)]
    out += [n for n in names or () if n and n != me and q and q in n.lower() and n not in out]
    return out


def nickname(settings, new=False) -> str:
    """이 PC 의 채팅 닉네임 (처음 한 번 무작위로 만들어 settings.json 에 둔다 — 그 뒤로는
    런처를 다시 켜도 그대로. 사용자가 set_nickname 으로 바꿀 수 있고, new=True 면 다시 뽑는다)."""
    nick = settings.get("chat_nick")
    if new or not (isinstance(nick, str) and 0 < len(nick.strip()) <= 16):
        nick = random_nick()
        settings.set("chat_nick", nick)
    return nick.strip()


MAX_NICK = 16


def clean_nick(text) -> str:
    """사용자가 적은 닉네임 다듬기: 줄바꿈·제어 문자를 빼고 이어진 공백은 하나로."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(text or ""))
    return " ".join(text.split())


def nick_problem(text):
    """닉네임으로 쓸 수 없으면 그 이유 (쓸 수 있으면 None)."""
    nick = clean_nick(text)
    if not nick:
        return "닉네임을 입력하세요."
    if len(nick) > MAX_NICK:
        return f"닉네임은 {MAX_NICK}자까지입니다."
    return None


def set_nickname(settings, text) -> str:
    """사용자가 정한 닉네임을 settings.json 에 저장한다 (런처를 다시 켜도 그대로). 쓸 수 없는 값이면 ValueError."""
    problem = nick_problem(text)
    if problem:
        raise ValueError(problem)
    nick = clean_nick(text)
    settings.set("chat_nick", nick)
    return nick


class ChatError(Exception):
    pass


class Chat:
    def __init__(self, url_fn, cid, nick_fn):
        self.url_fn, self.cid, self.nick_fn = url_fn, cid, nick_fn
        self.messages = []               # [{n, t, kind, nick, text, game, mine}]
        self.users = None                # 접속 중인 사람들의 닉네임 (None = 서버가 아직 주지 않음, rtsarena 0.6.0+)
        self.room, self.last = "", None  # last = 마지막으로 읽은 번호 (None = 아직 한 번도 못 읽음)
        self.read = 0                    # 사용자가 본 마지막 번호
        self.version = 0                 # 글 목록이 바뀔 때마다 +1
        self.error = ""                  # 마지막 읽기 오류 (화면 아래에 표시)
        self.active = False              # 채팅 창이 열려 있음 → 자주 읽음
        self.fresh = []                  # 방금 새로 온 글 (남이 쓴 것·알림) — 화면 쪽이 꺼내 간다 (트레이 알림)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None

    # ── 서버 ─────────────────────────────────────────────
    def _request(self, body=None, timeout=8):
        url = self.url_fn()
        if not url:
            raise ChatError("채팅 서버 주소가 없습니다.")
        if body is None:
            after = "" if self.last is None else f"?after={self.last}"
            req = urllib.request.Request(url + after, headers={"User-Agent": USER_AGENT})
        else:
            req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                         headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read(1 << 20).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                message = json.loads(exc.read(4096).decode("utf-8")).get("message")
            except Exception:  # noqa: BLE001
                message = None
            if exc.code == 404:
                message = "채팅 서버가 아직 준비되지 않았습니다."
            raise ChatError(message or f"채팅 서버 오류 ({exc.code})") from exc
        except (OSError, ValueError) as exc:
            raise ChatError("채팅 서버에 연결하지 못했습니다.") from exc

    def _merge(self, data):
        if not (isinstance(data, dict) and data.get("ok") and isinstance(data.get("messages"), list)):
            return
        with self._lock:
            users = data.get("users")
            if isinstance(users, list):
                users = [str(u)[:40] for u in users if isinstance(u, str)][:600]
                if users != self.users:
                    self.users = users
                    self.version += 1
            first = self.last is None
            if data.get("room") != self.room:                  # 서버가 다시 시작함 → 처음부터
                self.room, self.messages, self.read = data.get("room", ""), [], 0
                first = True
            have = self.messages[-1]["n"] if self.messages else 0
            added, me = [], self.nick_fn()
            for m in data["messages"]:
                if not isinstance(m, dict) or not isinstance(m.get("n"), int) or m["n"] <= have:
                    continue
                t = m.get("t", 0)
                t = t if isinstance(t, (int, float)) and 0 <= t < 4e9 else 0          # 이상한 시각으로 화면이 멈추지 않게
                row = {"n": m["n"], "t": t, "kind": str(m.get("kind", "chat"))[:16],
                       "nick": str(m.get("nick", ""))[:40], "text": str(m.get("text", ""))[:MAX_TEXT * 2],
                       "game": str(m.get("game", ""))[:40]}
                row["mine"] = row["kind"] in ("chat", "enter") and row["nick"] == me     # 닉네임이 무작위라 겹칠 일이 거의 없다
                added.append(row)
                have = row["n"]
            self.messages = (self.messages + added)[-KEEP:]
            self.last = data["last"] if isinstance(data.get("last"), int) else have
            if first:
                self.read = have                               # 처음 읽은 옛 글은 '새 글'로 세지 않는다
            else:
                self.fresh += [r for r in added if not r["mine"]]
                self.fresh = self.fresh[-20:]
            if added or first:
                self.version += 1
            self.error = ""

    def fetch(self):
        try:
            self._merge(self._request())
        except ChatError as exc:
            if self.error != str(exc):
                self.error = str(exc)
                self.version += 1
            log.debug("채팅 읽기 실패: %s", exc)

    def _post(self, body):
        body.update(id=self.cid, nick=self.nick_fn(), after=self.last or 0)
        self._merge(self._request(body))

    def send(self, text):
        """글 쓰기 (화면 스레드에서 부르지 말 것 — 네트워크). 실패하면 ChatError."""
        text = " ".join(str(text).split())[:MAX_TEXT]
        if text:
            self._post({"text": text})

    def enter(self, game_id):
        """게임을 멀티(배틀넷)로 실행했음을 알린다. 실패는 조용히 넘어간다."""
        def work():
            try:
                self._post({"event": "enter", "game": game_id})
            except ChatError as exc:
                log.debug("채팅 접속 알림 실패: %s", exc)
        threading.Thread(target=work, name="chat-enter", daemon=True).start()

    # ── 읽기 스레드 ───────────────────────────────────────
    def start(self):
        def loop():
            while not self._stop.is_set():
                self.fetch()
                self._wake.wait(FAST if self.active else SLOW)
                self._wake.clear()
        self._thread = threading.Thread(target=loop, name="chat", daemon=True)
        self._thread.start()

    def poke(self):
        self._wake.set()

    def stop(self):
        self._stop.set()
        self._wake.set()

    # ── 화면용 ───────────────────────────────────────────
    def snapshot(self) -> list:
        with self._lock:
            return list(self.messages)

    def unread(self) -> int:
        with self._lock:
            return sum(1 for m in self.messages if m["n"] > self.read and not m["mine"])

    def mark_read(self):
        with self._lock:
            if self.messages and self.read != self.messages[-1]["n"]:
                self.read = self.messages[-1]["n"]
                self.version += 1

    def take_fresh(self) -> list:
        with self._lock:
            rows, self.fresh = self.fresh, []
            return rows
