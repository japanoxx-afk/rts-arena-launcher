"""카탈로그(게임 목록·주소) 조회와 통합런처 자체 업데이트."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import ARENA_VERSION, CATALOG_URL
from .net import download, fetch_json
from .paths import app_data_dir

# 네트워크가 안 될 때 사용하는 내장 기본값. 원격 arena.json이 있으면 덮어쓴다.
DEFAULT_CATALOG = {
    "arena_version": ARENA_VERSION,
    "site_url": "https://akansas.synology.me",                 # 전적 사이트 (리플레이 업로드)
    "report_url": "https://akansas.synology.me/api/reports",   # 에러리포트 받는 곳 (전적 사이트)
    "games": {
        "rhakmu": {
            "version_url": "https://raw.githubusercontent.com/japanoxx-afk/new-rakum/main/version.json",
            "setup_url": "https://akansas.synology.me:5001/sharing/TQcoAipwf",
            "server_host": "akansas.synology.me",                  # 배틀넷 주소 (도메인 — hosts 파일 대신 프록시 DLL 이 바꿔 접속)
            "server_ip": "112.159.73.235",                         # 도메인을 풀지 못할 때 쓰는 주소
        },
        "wanggeon": {
            "version_url": "https://raw.githubusercontent.com/japanoxx-afk/wanggun/main/version.json",
            "setup_url": "https://akansas.synology.me:5001/sharing/0dlak4HGr",
            "server_host": "akansas.synology.me",                  # 배틀넷 주소 (도메인 — hosts 파일 대신 프록시 DLL 이 바꿔 접속)
            "server_ip": "112.159.73.235",                         # 도메인을 풀지 못할 때 쓰는 주소
            "p2p_port": 9000,                                      # 홀펀칭 중개 (더미서버 2.2+ UDP)
        },
        "cheonmyeong2": {
            "setup_url": "https://akansas.synology.me:5001/sharing/0LEC3l6Km",   # Samchun2_setup.zip
            "server_host": "akansas.synology.me",                  # 배틀넷 주소 (도메인을 풀어 게임 실행 파일에 넣는다)
            "server_ip": "112.159.73.235",                         # 도메인을 풀지 못할 때 쓰는 주소
        },
        "iop": {
            "setup_url": "https://akansas.synology.me:5001/sharing/WASQj8cDc",   # IOP_Win.zip
            "server_host": "akansas.synology.me",                  # 배틀넷 주소 (도메인을 풀어 게임 실행 파일에 넣는다)
            "server_ip": "112.159.73.235",                         # NAS iop 서버 (도메인을 풀지 못할 때. deploy/iop-live)
        },
        "mmyth": {
            "setup_url": "https://akansas.synology.me:5001/sharing/DwoKa400W",   # 천년의신화 설치본
            "server_host": "akansas.synology.me",                  # 인터넷 대전(HQnet) 주소 — 엔진이 게임 메모리에 넣는다
            "server_ip": "112.159.73.235",                         # 도메인을 풀지 못할 때 쓰는 주소
            "lobby_port": 6114,                                    # deploy/mmyth-live 로비
            "relay_port": 6116,                                    # 경기 중계 (TCP+UDP)
        },
        "esl": {
            "server_host": "akansas.synology.me",
            "server_ip": "112.159.73.235",                         # 로비 6118·중계 6120 은 게임 안 DLL(esl_net.c)이 정함
            "setup_url": "https://akansas.synology.me:5001/sharing/VULMU00Y0",   # 조선의반격(ESL) 설치본
        },
        "samguk": {
            "setup_url": "https://akansas.synology.me:5001/sharing/mXG0x0YNC",   # 삼국통일 대륙을 꿈꾸며 설치본
            "server_host": "akansas.synology.me",                  # 로비 서버 (도메인을 풀어 게임 실행 파일에 넣는다, TCP 7104)
            "server_ip": "112.159.73.235",                         # 도메인을 풀지 못할 때 쓰는 주소 (deploy/samguk-live)
            "relay_port": 7106,                                    # 경기 중계 (TCP+UDP)
        },
    },
}


def version_key(value) -> tuple:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", str(value or "")):
        return (0,)
    return tuple(int(p) for p in str(value).split("."))


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in extra.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_catalog(online=True):
    """원격 → 캐시 → 내장 기본값 순서로 카탈로그를 만든다. (catalog, online여부)"""
    cache = app_data_dir() / "catalog_cache.json"
    if online:
        try:
            remote = fetch_json(CATALOG_URL)
            if isinstance(remote, dict):
                cache.write_text(json.dumps(remote, ensure_ascii=False, indent=2), encoding="utf-8")
                return _merge(DEFAULT_CATALOG, remote), True
        except Exception:
            pass
    try:
        cached = json.loads(cache.read_text(encoding="utf-8"))
        return _merge(DEFAULT_CATALOG, cached), False
    except (OSError, ValueError):
        return DEFAULT_CATALOG, False


# ── 통합런처 자체 업데이트 ─────────────────────────────────────
# 설치형 (v1.0.26~): 통합런처는 폴더(RTS-Arena.exe + _internal)로 설치돼 있다. 업데이트 = 새 설치 프로그램
# (RTS-Arena-Setup.exe, arena.json arena_url·arena_sha256)을 받아 /SILENT 로 실행하고 런처를 끝낸다 → 설치 프로그램이
# 런처가 꺼지기를 기다렸다가 파일을 바꾸고 다시 띄운다 (installer/RTSArena.iss).
# 예전 단일 exe (v1.0.25 까지)는 받은 파일로 자기 exe 를 바꾸고 실행했다 → 그 자리에 설치 프로그램이 놓여 설치 화면이 뜬다.
MUTEX_NAME = "RTSArenaLauncher"            # 설치 프로그램이 '런처가 켜져 있나' 를 보는 이름
SETUP_ARGS = ("/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
_mutex = None


def update_dir() -> Path:
    from .paths import app_data_dir
    return app_data_dir() / "update"


def hold_running_mutex():
    """켜져 있는 동안 이름 있는 뮤텍스를 쥔다 (설치 프로그램이 기다리는 신호). 권한이 다른 프로세스도 볼 수 있게 연다."""
    global _mutex
    if os.name != "nt" or _mutex:
        return
    try:
        import ctypes
        from ctypes import wintypes

        class SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                        ("bInheritHandle", wintypes.BOOL)]
        adv, k32 = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32")
        sd = ctypes.create_string_buffer(64)
        attrs = None
        if adv.InitializeSecurityDescriptor(sd, 1) and adv.SetSecurityDescriptorDacl(sd, True, None, False):
            attrs = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), ctypes.addressof(sd), False)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        _mutex = k32.CreateMutexW(ctypes.byref(attrs) if attrs else None, False, MUTEX_NAME)
    except Exception:  # noqa: BLE001 — 없어도 런처는 돈다 (설치 프로그램이 기다리지 못할 뿐)
        _mutex = None


def is_installed() -> bool:
    """폴더형으로 설치된 통합런처인가 (exe 옆에 _internal)."""
    return bool(getattr(sys, "frozen", False)) and (Path(sys.executable).parent / "_internal").is_dir()


def cleanup_old_binaries():
    """지난 업데이트가 남긴 것: 받은 설치 프로그램, 예전 단일 exe 방식의 *.old."""
    if not getattr(sys, "frozen", False):
        return
    for old in Path(sys.executable).parent.glob("*.old"):
        try:
            old.unlink()
        except OSError:
            pass
    try:
        for f in update_dir().iterdir():
            if f.is_file():
                f.unlink()
    except OSError:
        pass


def retire_single_exe(source, tries=40, wait=3.0) -> list:
    """설치 프로그램이 넘겨준 자기 경로(--installed-from). 예전 단일 exe 가 자체 업데이트로 설치 프로그램이 된 것이면
    (이름이 RTS-Arena.exe 이고 옆에 RTS-Arena.exe.old) 그 둘을 지운다 — 바탕화면에 '설치 프로그램이 된 옛 런처'가 남아
    눌러도 설치 화면만 뜨는 일이 없게. 사용자가 직접 받은 설치 프로그램(RTS-Arena-Setup.exe)은 건드리지 않는다. 지운 파일 목록."""
    import time
    src = Path(str(source))
    old = src.with_name(src.name + ".old")
    try:
        mine = Path(sys.executable).resolve().parent
        if src.name.lower() != "rts-arena.exe" or not old.is_file() or src.resolve().parent == mine:
            return []
    except OSError:
        return []
    gone = []
    for _ in range(tries):                       # 설치 프로그램이 아직 끝나지 않았으면 못 지운다 → 잠깐씩 다시
        for f in (src, old):
            if f not in gone:
                try:
                    f.unlink()
                    gone.append(f)
                except FileNotFoundError:
                    gone.append(f)
                except OSError:
                    pass
        if len(gone) == 2:
            break
        time.sleep(wait)
    return gone


# 자체 업데이트를 받을 수 있는 곳 (카탈로그가 바꿔치기돼도 엉뚱한 곳의 실행 파일을 받지 않게).
UPDATE_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
                "akansas.synology.me")


def check_update_source(catalog) -> str:
    """자체 업데이트 정보가 믿을 만한지: 버전 형식, https + 정해 둔 주소, SHA-256 (64자리) 필수. 문제가 있으면 까닭 글."""
    import urllib.parse
    version = str(catalog.get("arena_version") or "")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
        return f"버전 형식이 올바르지 않습니다: {version[:40]!r}"
    url = urllib.parse.urlsplit(str(catalog.get("arena_url") or ""))
    host = (url.hostname or "").lower()
    if url.scheme != "https" or not any(host == h or host.endswith("." + h) for h in UPDATE_HOSTS):
        return f"업데이트 주소가 허용된 곳이 아닙니다: {url.scheme}://{host}"
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(catalog.get("arena_sha256") or "")):
        return "업데이트 파일의 SHA-256 값이 없습니다."
    return ""


def arena_update_available(catalog):
    latest = catalog.get("arena_version", ARENA_VERSION)
    if catalog.get("arena_url") and version_key(latest) > version_key(ARENA_VERSION) and not check_update_source(catalog):
        return latest
    return None


def apply_arena_update(catalog, progress=None):
    """새 설치 프로그램을 받아(크기·SHA-256 확인) 조용히 실행한다. 호출한 쪽은 곧바로 런처를 끝낸다 —
    설치 프로그램이 런처가 꺼지기를 기다렸다가 파일을 바꾸고 새 런처를 띄운다."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("개발 모드(python 실행)에서는 자체 업데이트를 하지 않습니다.")
    problem = check_update_source(catalog)
    if problem:
        raise RuntimeError("업데이트를 받지 않았습니다 — " + problem)
    folder = update_dir()
    folder.mkdir(parents=True, exist_ok=True)
    setup = folder / f"RTS-Arena-Setup-{catalog.get('arena_version', 'new')}.exe"
    setup.unlink(missing_ok=True)
    download(catalog["arena_url"], setup, progress,
             expected_size=int(catalog.get("arena_size") or 0),
             sha256=catalog.get("arena_sha256", ""))
    if setup.read_bytes()[:2] != b"MZ":
        setup.unlink(missing_ok=True)
        raise RuntimeError("받은 파일이 실행 파일이 아닙니다.")
    args = [str(setup), *SETUP_ARGS]
    if is_installed():                            # 지금 설치된 폴더에 그대로 (사용자가 다른 곳에 설치했어도)
        args.append(f"/DIR={Path(sys.executable).parent}")
    subprocess.Popen(args, cwd=str(folder), close_fds=True,
                     env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    return setup