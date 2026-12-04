"""경기 리플레이 자동 업로드 (전적 사이트 rtsarena POST /api/<게임 키>/replays).

라크무는 라크무 런처 코드(arena_upload.ArenaUploader)가 올린다. 이 모듈은 자체 업로더가 없는 게임용
(태조왕건 .wgr). 통합런처가 켜져 있는 동안 리플레이 폴더를 지켜보다 새 파일을 올린다.

- 올린 결과는 <상태 폴더>/uploads.json 에 파일 SHA-256 으로 기억한다 (같은 파일은 다시 안 올림).
- 서버가 받았거나(created·merged·duplicate) 받을 수 없다고 한 파일(rejected: 혼자 한 경기 등)은 끝.
  연결 실패·서버 오류는 다음에 다시 시도. 토큰 오류(401)는 런처를 다시 켤 때까지 멈춘다 (로그에 남김).
- 처음 켤 때는 최근 RECENT_DAYS 일 안의 파일만 올린다 (예전 경기를 한꺼번에 올리지 않게).
"""
import hashlib
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .net import USER_AGENT

log = logging.getLogger("arena")
RECENT_DAYS = 3
SCAN_SECONDS = 30
SETTLE_SECONDS = 5          # 막 쓰는 중인 파일은 건너뛴다 (이 시간 동안 안 바뀐 파일만)
FINAL = ("created", "merged", "duplicate", "rejected")


class ReplayUploader:
    def __init__(self, game_key, dirs, ext, url, token, state_dir, uploader=lambda: "", accept=None):
        """dirs() = 리플레이 폴더 목록, url = 사이트 주소(…/api/<key>/replays 를 붙임) 또는 None,
        token() = 업로드 토큰, uploader() = 올린 사람 이름 (없으면 빈 값),
        accept(path) = 올릴 파일인가 (없으면 모두. 혼자 한 경기처럼 서버가 받지 않을 파일을 미리 거른다)."""
        self.accept = accept
        self._skipped = {}                    # 경로 -> (크기, 수정 시각): accept 가 거른 파일
        self.key, self.dirs, self.ext = game_key, dirs, ext.lower()
        self.endpoint = url.rstrip("/") + f"/api/{game_key}/replays" if url else ""
        self.token, self.uploader = token, uploader
        self.state_path = Path(state_dir) / "uploads.json"
        self.state = self._load()
        self.blocked = ""                     # 토큰 오류 등으로 멈춘 이유
        self.last = ""                        # 마지막 결과 (진단 리포트용)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

    # ── 상태 ─────────────────────────────────────────
    def _load(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("files"), dict):
                return data
        except (OSError, ValueError):
            pass
        return {"files": {}, "since": time.time() - RECENT_DAYS * 86400}

    def _save(self):
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError as exc:
            log.warning("업로드 기록 저장 실패: %s", exc)

    # ── 찾기·올리기 ─────────────────────────────────
    def pending(self) -> list[Path]:
        out, now = [], time.time()
        for d in self.dirs():
            try:
                files = [p for p in Path(d).iterdir() if p.suffix.lower() == self.ext and p.is_file()]
            except OSError:
                continue
            for p in files:
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_mtime < self.state.get("since", 0) or now - st.st_mtime < SETTLE_SECONDS:
                    continue
                done = self.state["files"].get(p.name)
                if done and done.get("size") == st.st_size and done.get("status") in FINAL:
                    continue
                if self.accept is not None:
                    mark = (st.st_size, st.st_mtime)
                    if self._skipped.get(str(p)) == mark:
                        continue
                    try:
                        ok = self.accept(p)
                    except Exception:  # noqa: BLE001 — 읽을 수 없는 파일은 올리지 않는다
                        ok = False
                    if not ok:
                        self._skipped[str(p)] = mark
                        continue
                out.append(p)
        return sorted(out, key=lambda p: p.stat().st_mtime)

    def upload(self, path: Path) -> dict:
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        for rec in self.state["files"].values():
            if rec.get("sha256") == sha and rec.get("status") in FINAL:
                return {"ok": True, "status": "duplicate", "message": "이미 올린 파일"}
        req = urllib.request.Request(self.endpoint, data=data, method="POST", headers={
            "Content-Type": "application/octet-stream", "User-Agent": USER_AGENT,
            "X-Arena-Token": self.token() or "", "X-Filename": urllib.parse.quote(path.name),
            "X-Uploader": urllib.parse.quote((self.uploader() or "")[:32])})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                res = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                res = json.loads(e.read().decode("utf-8"))
            except Exception:  # noqa: BLE001
                res = {}
            res.setdefault("status", "error")
            res["http"] = e.code
        res["sha256"] = sha
        return res

    def run_once(self) -> list[tuple[str, dict]]:
        """새 파일을 모두 올려 본다. [(파일 이름, 서버 응답)]"""
        if not self.endpoint or self.blocked:
            return []
        done = []
        with self._lock:
            for p in self.pending():
                try:
                    res = self.upload(p)
                except (urllib.error.URLError, OSError, ValueError) as exc:
                    self.last = f"{p.name}: 연결 실패 {getattr(exc, 'reason', exc)}"
                    log.info("리플레이 업로드 연결 실패 (%s): %s", p.name, exc)
                    break                                        # 다음 주기에 다시
                status = res.get("status", "")
                self.last = f"{p.name}: {status} {res.get('message', '')}".strip()
                log.info("리플레이 업로드 %s → %s %s", p.name, status, res.get("message", ""))
                done.append((p.name, res))
                if res.get("http") == 401:
                    self.blocked = res.get("message") or "업로드 토큰이 맞지 않습니다"
                    break
                if status in FINAL:
                    self.state["files"][p.name] = {"size": p.stat().st_size, "sha256": res.get("sha256"),
                                                   "status": status, "message": res.get("message", ""),
                                                   "match": res.get("match", ""), "at": int(time.time())}
                    self._save()
        return done

    # ── 백그라운드 ───────────────────────────────────
    def start(self):
        if self._thread is None and self.endpoint:
            self._thread = threading.Thread(target=self._loop, name=f"{self.key}-replay-upload", daemon=True)
            self._thread.start()

    def poke(self):
        """경기가 끝났을 때 바로 확인."""
        self._wake.set()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception as exc:  # noqa: BLE001 — 업로드 실패가 런처를 멈추면 안 된다
                log.warning("리플레이 업로드 오류: %r", exc)
            self._wake.wait(SCAN_SECONDS)
            self._wake.clear()

    def describe(self) -> str:
        ok = sum(1 for r in self.state["files"].values() if r.get("status") in ("created", "merged", "duplicate"))
        return (f"리플레이 자동 업로드: {self.endpoint or '(주소 없음)'} · 올린 파일 {ok}개 · "
                f"토큰 {'있음' if self.token() else '없음'}"
                + (f" · 멈춤: {self.blocked}" if self.blocked else "") + (f" · 마지막: {self.last}" if self.last else ""))
