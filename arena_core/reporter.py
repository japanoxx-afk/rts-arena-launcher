"""에러리포트 — 문제 분석에 필요한 정보를 모아 전적 사이트(NAS)로 보낸다.

서버: rtsarena 의 POST /api/reports (X-Arena-Token = 리플레이 업로드와 같은 토큰).
보내는 것: 통합런처·게임 엔진 버전, OS, 사용자 설명, 오류(제목·메시지·traceback),
게임 모듈의 진단 정보(라크무 진단 리포트 — 비밀번호·토큰은 가려짐), 통합런처 로그 끝부분,
고른 경기 리플레이(첨부 + 요약 + 경기 키). 같은 경기를 한 사람들이 각자 보내면 서버가 경기 키로 묶고
두 리플레이의 동기화 검사값을 비교해 처음 어긋난 프레임을 보여 준다 (/admin/reports).
"""
import base64
import hashlib
import datetime as dt
import json
import logging
import logging.handlers
import platform
import sys
import time
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from . import ARENA_NAME, ARENA_VERSION
from .net import USER_AGENT
from .paths import app_data_dir

DEFAULT_REPORT_URL = "https://akansas.synology.me/api/reports"
LOG_TAIL_BYTES = 60_000
MAX_SECTION_CHARS = 400_000
MAX_ATTACH_BYTES = 1_400_000        # 서버 한도: 필드 하나 2,000,000자(base64 ≈ 1.87MB), 요청 4MB
KINDS = {"desync": "게임 중 튕김·무승부", "join": "방 입장 튕김", "error": "실행 오류", "other": "기타"}
log = logging.getLogger("arena")


def setup_logging():
    """%LOCALAPPDATA%\\RTS-Arena\\arena.log (1MB × 3). 리포트에 끝부분이 들어간다."""
    path = app_data_dir() / "arena.log"
    if any(isinstance(h, logging.handlers.RotatingFileHandler) for h in log.handlers):
        return path
    try:
        h = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    except OSError:
        return path
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    return path


def log_tail(limit=LOG_TAIL_BYTES) -> str:
    path = app_data_dir() / "arena.log"
    try:
        data = path.read_bytes()
    except OSError:
        return "(없음)"
    return data[-limit:].decode("utf-8", "replace")


def upload_token() -> str:
    """빌드 때 GitHub Secret 으로 만들어지는 arena_secret.py (리플레이 업로드와 같은 토큰)."""
    try:
        from arena_games import rhakmu_engine  # rhakmu_core 를 import 경로에 올린다
        if str(rhakmu_engine.CORE) not in sys.path:
            sys.path.insert(0, str(rhakmu_engine.CORE))
        from arena_secret import ARENA_TOKEN  # type: ignore
        return ARENA_TOKEN
    except Exception:
        return ""


def replay_evidence(module, path):
    """(경기 정보, 요약 section, 첨부 | None). 실패해도 리포트는 보낼 수 있게 요약에 사유를 남긴다."""
    from pathlib import Path
    path = Path(path)
    try:
        match, text = module.replay_summary(path)
    except Exception as exc:  # noqa: BLE001
        match, text = {"key": "", "label": path.name}, f"파일: {path.name}\n요약 실패: {exc!r}"
    att = None
    try:
        raw = path.read_bytes()
        if len(raw) <= MAX_ATTACH_BYTES:
            att = {"name": path.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                   "data": base64.b64encode(raw).decode("ascii")}
        else:
            text += f"\n(파일이 커서 첨부하지 않음: {len(raw):,} 바이트 > {MAX_ATTACH_BYTES:,})"
    except OSError as exc:
        text += f"\n(파일을 읽지 못함: {exc})"
    return match, {"name": "첨부한 경기 요약", "text": text}, att


def build(module=None, kind="manual", description="", error=None, replay=None) -> dict:
    """error = {"title", "message", "traceback"} (없으면 None). replay = 첨부할 리플레이 경로 (없으면 None)."""
    sections, match, attachments = [], None, []
    if module is not None and replay:
        match, summary, att = replay_evidence(module, replay)
        sections.append(summary)
        attachments = [att] if att else []
    if module is not None:
        try:
            sections.extend(module.report_sections())
        except Exception as exc:  # noqa: BLE001 — 진단 수집 실패도 리포트에 남긴다
            sections.append({"name": f"{module.name} 진단 수집 실패", "text": repr(exc)})
    sections.append({"name": "통합런처 로그 (끝부분)", "text": log_tail()})
    for s in sections:
        s["text"] = str(s.get("text", ""))[-MAX_SECTION_CHARS:]
    return {
        "app": ARENA_NAME,
        "app_version": ARENA_VERSION,
        "created": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "kind": kind,                                   # desync | join | error | other | manual
        "game": getattr(module, "id", ""),
        "engine_version": module.module_version() if module is not None else "",
        "os": platform.platform(),
        "python": platform.python_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "description": description.strip(),
        "error": error or None,
        "match": match,
        "sections": sections,
        "attachments": attachments,
    }


def preview_text(report: dict) -> str:
    """사용자에게 보여 줄 '보낼 내용'."""
    lines = [f"통합런처 {report['app_version']} · 게임 {report['game'] or '-'} · 엔진 {report['engine_version'] or '-'}",
             f"OS {report['os']} · 보낸 시각 {report['created']} · 종류 {KINDS.get(report['kind'], report['kind'])}", ""]
    for a in report.get("attachments") or []:
        lines.append(f"[첨부] {a['name']} ({a['size']:,} 바이트)")
    if report.get("match"):
        lines += [f"[경기] {report['match'].get('label', '')}  (경기 키 {report['match'].get('key') or '-'})", ""]
    if report.get("description"):
        lines += ["[사용자 설명]", report["description"], ""]
    err = report.get("error") or {}
    if err:
        lines += [f"[오류] {err.get('title', '')}", err.get("message", ""), err.get("traceback", ""), ""]
    for s in report["sections"]:
        lines += [f"===== {s['name']} =====", s["text"], ""]
    return "\n".join(lines)


class Sent(str):
    """보낸 리포트 번호. .share = 분석 링크 (로그인 없이 리포트 글을 보는 주소, 서버 0.7.0+ — 없으면 "")."""
    share = ""


def save_unsent(report: dict, folder=None):
    """보내지 못한 리포트를 다운로드 폴더에 파일로 남긴다 (서버에 못 붙는 PC 도 디스코드로 전할 수 있게). 실패하면 None."""
    try:
        folder = Path(folder) if folder else Path.home() / "Downloads"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / time.strftime("RTS-Arena-error-report-%Y%m%d-%H%M%S.json")
        path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        log.info("unsent report saved: %s", path)
        return path
    except Exception as exc:  # noqa: BLE001
        log.warning("could not save unsent report: %r", exc)
        return None


def send(report: dict, url: str = DEFAULT_REPORT_URL, token: str | None = None, timeout=30) -> str:
    """보내고 리포트 번호를 돌려준다. 실패하면 RuntimeError (사용자에게 보여 줄 문장)."""
    body = json.dumps(report, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json; charset=utf-8", "User-Agent": USER_AGENT,
        "X-Arena-Token": upload_token() if token is None else token})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("message", "")
        except Exception:
            msg = ""
        if e.code == 404:
            msg = "서버에 에러리포트 받기 기능이 아직 없습니다 (NAS 업데이트 필요)."
        elif e.code == 401:
            msg = "서버가 토큰을 요구하는 예전 버전입니다 (NAS 의 전적 사이트 업데이트 필요)."
        raise RuntimeError(f"에러리포트를 보내지 못했습니다 (HTTP {e.code}). {msg}".strip())
    except (urllib.error.URLError, OSError) as e:
        saved = save_unsent(report)
        raise RuntimeError(f"에러리포트 서버에 연결할 수 없습니다: {getattr(e, 'reason', e)}"
                           + (f"\n\n리포트를 파일로 저장했습니다 — 디스코드에 이 파일을 올려 주세요:\n{saved}" if saved else ""))
    if not res.get("ok"):
        raise RuntimeError(res.get("message") or "에러리포트를 보내지 못했습니다.")
    log.info("report sent: %s", res.get("id"))
    sent = Sent(res.get("id", ""))
    share = res.get("share") or ""
    if isinstance(share, str) and share.startswith("/r/"):
        share = urllib.parse.urljoin(url, share)              # 서버는 경로만 준다 → 리포트 주소의 사이트에 붙인다
    sent.share = share if isinstance(share, str) and share.startswith(("https://", "http://")) else ""
    return sent
