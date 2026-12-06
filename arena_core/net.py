"""HTTP 유틸: JSON 조회, 이어받기 다운로드, Synology NAS 공유 링크 해석."""
import hashlib
import http.cookiejar
import ipaddress
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RTS-Arena-Launcher"
CHUNK = 1024 * 512


def use_system_trust(windows=None) -> bool:
    """HTTPS 인증서를 Windows 가 직접 확인하게 한다 (truststore — 프로세스 안의 모든 ssl 기본 설정에 적용).
    Python 은 Windows 인증서 저장소에 '이미 들어 있는' 루트만 읽는다. Windows 는 루트·중간 인증서를 처음 필요할 때 내려받는데
    (자동 루트 업데이트·AIA), Python 은 그 과정을 거치지 않아 새 PC 에서 'CERTIFICATE_VERIFY_FAILED unable to get issuer
    certificate' 로 전적 사이트·에러리포트 서버에 못 붙었다 (2026-12-05 실제). Windows 의 확인을 쓰면 브라우저와 같이 붙는다.
    검사를 끄지는 않는다. Windows 가 아니거나 truststore 가 없으면 그대로 둔다."""
    if not (os.name == "nt" if windows is None else windows):
        return False
    try:
        import truststore
        truststore.inject_into_ssl()
        return True
    except Exception as exc:  # noqa: BLE001 — 없거나 실패하면 Python 기본 확인 그대로
        logging.getLogger("arena").warning("system trust store unavailable: %r", exc)
        return False


class DownloadError(Exception):
    pass


class Cancelled(Exception):
    pass


# ── 게임 서버 주소 (도메인 → IPv4) ──────────────────────────────────────────
# 배틀넷 서버는 도메인(arena.json games.<id>.server_host = akansas.synology.me)으로 찾는다.
# 게임에는 IP 만 넣을 수 있는 곳이 많아(실행 파일의 15글자 자리 등) 런처가 풀어서 넘긴다. hosts 파일은 고치지 않는다.
_RESOLVED: dict = {}          # host -> (ip, 시각)
RESOLVE_TTL = 300


def is_ipv4(text) -> bool:
    try:
        ipaddress.IPv4Address(str(text).strip())
        return True
    except ValueError:
        return False


def resolve_ipv4(host, fallback: str = "", timeout: float = 3.0, lookup=None) -> str:
    """host(도메인 또는 IPv4)의 IPv4 주소. 못 풀면 지난번에 푼 값, 그것도 없으면 fallback.
    풀이는 따로 스레드에서 하고 timeout 초만 기다린다 (화면이 멈추지 않게)."""
    host = str(host or "").strip()
    if not host:
        return fallback
    if is_ipv4(host):
        return host
    now = time.monotonic()
    cached = _RESOLVED.get(host.lower())
    if cached and now - cached[1] < RESOLVE_TTL:
        return cached[0]
    lookup = lookup or (lambda h: socket.getaddrinfo(h, None, socket.AF_INET, socket.SOCK_STREAM)[0][4][0])
    box = []

    def work():
        try:
            ip = lookup(host)
            if is_ipv4(ip):
                box.append(ip)
        except (OSError, IndexError, UnicodeError):
            pass
    t = threading.Thread(target=work, name="resolve", daemon=True)
    t.start()
    t.join(timeout)
    if box:
        _RESOLVED[host.lower()] = (box[0], now)
        return box[0]
    return cached[0] if cached else fallback


def server_target(host, fallback_ip: str = "", **kw) -> tuple:
    """(IP, 게임에 넘길 이름). 도메인이 풀리면 (푼 IP, 도메인), 아니면 (fallback_ip, fallback_ip)."""
    host = str(host or "").strip()
    if host and not is_ipv4(host):
        ip = resolve_ipv4(host, "", **kw)
        if ip:
            return ip, host
        return fallback_ip, fallback_ip
    ip = host or fallback_ip
    return ip, ip


def require_https(url: str) -> str:
    """받는 주소는 https 만 (가로채기·바꿔치기 방지). localhost 는 시험용으로 허용."""
    parts = urllib.parse.urlsplit(str(url))
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")):
        return url
    if parts.scheme == "file" and os.environ.get("ARENA_TEST_FILE_URLS") == "1":     # 시험(tests/conftest.py)만
        return url
    raise DownloadError(f"안전하지 않은 주소입니다 (https 가 아님): {parts.scheme}://{parts.hostname or ''}")


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """https 에서 http 로 내려가는 되돌리기(redirect)는 따르지 않는다 — 중간에서 바꿔치기할 틈."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(req.full_url).scheme == "https" and \
                urllib.parse.urlsplit(newurl).scheme != "https":
            raise urllib.error.HTTPError(newurl, code, "https → http 되돌리기를 거부했습니다", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def make_opener():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(_HttpsOnlyRedirect(), urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", USER_AGENT)]
    return opener


def no_cache(url: str) -> str:
    return url + ("&" if "?" in url else "?") + "t=" + str(time.time_ns())


def fetch_json(url: str, timeout=8):
    req = urllib.request.Request(no_cache(url), headers={"User-Agent": USER_AGENT,
                                                         "Cache-Control": "no-cache"})
    with make_opener().open(req, timeout=timeout) as resp:          # https → http 되돌리기는 따르지 않는다
        return json.loads(resp.read(8 << 20).decode("utf-8-sig"))


# ── Synology ───────────────────────────────────────────────────
_SHARE_RE = re.compile(r"^/(?:sharing|d/s)/([A-Za-z0-9_-]+)")


def is_synology_share(url: str) -> bool:
    return bool(_SHARE_RE.match(urllib.parse.urlparse(url).path))


def _json_string(raw: str) -> str:
    try:
        return json.loads('"' + raw + '"')
    except ValueError:
        return raw


def _find_filename(text: str):
    m = re.search(r'"filename"\s*:\s*"((?:[^"\\]|\\.)+)"', text)
    return _json_string(m.group(1)) if m else None


def resolve_synology(url: str, opener) -> str:
    """Synology 파일 공유 링크(/sharing/<id>)를 실제 다운로드 주소로 바꾼다.

    1) 공유 페이지를 열어 세션 쿠키(sharing_sid)를 받는다.
    2) 페이지/세션 API에서 파일명을 찾는다.
    3) /fsdownload/<id>/<파일명> 으로 받는다 (같은 쿠키 필요).
    """
    parsed = urllib.parse.urlparse(url)
    share_id = _SHARE_RE.match(parsed.path).group(1)
    base = f"{parsed.scheme}://{parsed.netloc}"
    try:
        with opener.open(f"{base}/sharing/{share_id}", timeout=20) as resp:
            html = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise DownloadError("NAS 공유 링크를 찾을 수 없습니다.\n"
                                "링크가 만료되었거나 공유가 해제되었는지 NAS 관리자에게 확인하세요.")
        raise DownloadError(f"NAS 공유 페이지 오류 (HTTP {e.code})")
    except urllib.error.URLError as e:
        raise DownloadError(f"NAS 서버에 연결할 수 없습니다: {e.reason}")

    filename = _find_filename(html)
    if not filename:
        # DSM 7: 세션 API가 JSON이 아니라 'SYNO.SDS.Session = {...}' 스크립트로 파일명을 준다
        api = (f"{base}/sharing/webapi/entry.cgi?api=SYNO.Core.Sharing.Session"
               f"&version=1&method=get&sharing_id=%22{share_id}%22")
        try:
            with opener.open(api, timeout=15) as resp:
                filename = _find_filename(resp.read().decode("utf-8", "replace"))
        except OSError:
            filename = None
    if filename:
        return f"{base}/fsdownload/{share_id}/{urllib.parse.quote(filename)}"
    # 파일명을 끝내 못 찾았을 때만 비밀번호 공유를 의심한다. DSM 7 공유 페이지에는 공개 링크여도
    # NAS 로그인 칸(<input type="password">)이 늘 들어 있어서, 'password' 글자만으로는 판단할 수 없다.
    if re.search(r"sharing[_-]?(?:password|passwd)|share_pass|password_protect", html, re.I):
        raise DownloadError("비밀번호가 걸린 공유 링크는 지원하지 않습니다.")
    return f"{base}/fsdownload/{share_id}/"


# ── 다운로드 ───────────────────────────────────────────────────
def download(url: str, dest: Path, progress=None, cancel=None,
             expected_size: int = 0, sha256: str = "", expect_zip=False, allow_html=False) -> Path:
    """dest로 다운로드. .part 파일로 이어받기 지원, 크기/해시/ZIP 서명 검증. https 만."""
    require_https(url)
    opener = make_opener()
    if is_synology_share(url):
        if progress:
            progress(0, 0, "NAS 공유 링크 확인 중…")
        url = resolve_synology(url, opener)

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    headers = {"Cache-Control": "no-cache"}
    if have:
        headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(url, headers=headers)
    try:
        resp = opener.open(req, timeout=30)
    except urllib.error.HTTPError as e:
        if e.code == 416 and have:          # 이미 다 받은 상태
            part.unlink(missing_ok=True)
            return download(url, dest, progress, cancel, expected_size, sha256, expect_zip, allow_html)
        raise DownloadError(f"다운로드 실패 (HTTP {e.code})")
    except urllib.error.URLError as e:
        raise DownloadError(f"서버에 연결할 수 없습니다: {e.reason}")

    with resp:
        ctype = resp.headers.get("Content-Type", "")
        if "text/html" in ctype and not allow_html:
            raise DownloadError("파일 대신 웹페이지가 내려왔습니다. 공유 링크 설정(공개/만료)을 확인하세요.")
        if resp.status != 206:
            have = 0                          # 서버가 이어받기를 지원하지 않음
        length = int(resp.headers.get("Content-Length") or 0)
        total = have + length if length else expected_size
        done = have
        last = 0.0
        with open(part, "ab" if have else "wb") as out:
            while True:
                if cancel and cancel():
                    raise Cancelled()
                block = resp.read(CHUNK)
                if not block:
                    break
                out.write(block)
                done += len(block)
                now = time.monotonic()
                if progress and now - last > 0.15:
                    last = now
                    progress(done, total, None)
    if progress:
        progress(done, total, None)
    if total and done != total:
        raise DownloadError(f"다운로드가 중간에 끊겼습니다 ({done:,}/{total:,} bytes). 다시 시도하면 이어받습니다.")
    if expected_size and done != expected_size:
        part.unlink(missing_ok=True)
        raise DownloadError("파일 크기가 예상과 다릅니다.")
    if sha256:
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for block in iter(lambda: f.read(CHUNK * 4), b""):
                h.update(block)
        if h.hexdigest().lower() != sha256.lower():
            part.unlink(missing_ok=True)
            raise DownloadError("파일 무결성(SHA256) 검증에 실패했습니다.")
    with open(part, "rb") as f:
        head = f.read(4)
    if expect_zip and head[:2] != b"PK":
        part.unlink(missing_ok=True)
        raise DownloadError("받은 파일이 ZIP 형식이 아닙니다.")
    dest.unlink(missing_ok=True)
    part.replace(dest)
    return dest
