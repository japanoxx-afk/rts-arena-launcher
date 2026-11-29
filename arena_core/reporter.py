"""에러리포트 — 문제 분석에 필요한 정보를 모아 전적 사이트(NAS)로 보낸다.

서버: rtsarena 의 POST /api/reports (X-Arena-Token = 리플레이 업로드와 같은 토큰).
보내는 것: 통합런처·게임 엔진 버전, OS, 사용자 설명, 오류(제목·메시지·traceback),
게임 모듈의 진단 정보(라크무 진단 리포트 — 비밀번호·토큰은 가려짐), 통합런처 로그 끝부분.
"""
import datetime as dt
import json
import logging
import logging.handlers
import platform
import sys
import urllib.error
import urllib.request

from . import ARENA_NAME, ARENA_VERSION
from .net import USER_AGENT
from .paths import app_data_dir

DEFAULT_REPORT_URL = "https://akansas.synology.me/api/reports"
LOG_TAIL_BYTES = 60_000
MAX_SECTION_CHARS = 400_000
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


def build(module=None, kind="manual", description="", error=None) -> dict:
    """error = {"title", "message", "traceback"} (없으면 None)."""
    sections = []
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
        "kind": kind,                                   # error | manual
        "game": getattr(module, "id", ""),
        "engine_version": module.module_version() if module is not None else "",
        "os": platform.platform(),
        "python": platform.python_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "description": description.strip(),
        "error": error or None,
        "sections": sections,
    }


def preview_text(report: dict) -> str:
    """사용자에게 보여 줄 '보낼 내용'."""
    lines = [f"통합런처 {report['app_version']} · 게임 {report['game'] or '-'} · 엔진 {report['engine_version'] or '-'}",
             f"OS {report['os']} · 보낸 시각 {report['created']}", ""]
    if report.get("description"):
        lines += ["[사용자 설명]", report["description"], ""]
    err = report.get("error") or {}
    if err:
        lines += [f"[오류] {err.get('title', '')}", err.get("message", ""), err.get("traceback", ""), ""]
    for s in report["sections"]:
        lines += [f"===== {s['name']} =====", s["text"], ""]
    return "\n".join(lines)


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
        raise RuntimeError(f"에러리포트를 보내지 못했습니다 (HTTP {e.code}). {msg}".strip())
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(f"에러리포트 서버에 연결할 수 없습니다: {getattr(e, 'reason', e)}")
    if not res.get("ok"):
        raise RuntimeError(res.get("message") or "에러리포트를 보내지 못했습니다.")
    log.info("report sent: %s", res.get("id"))
    return res.get("id", "")
