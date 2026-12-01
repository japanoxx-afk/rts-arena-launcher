"""임팩트 오브 파워 홀펀칭 설치 + CD 키 파일 — 게임 폴더의 wsock32.dll 을 iopp2p 프록시로.

임팩트 오브 파워(iop.exe)는 WSOCK32.dll 을 직접 쓴다. 방은 방장 TCP 4801 로 참가자가 접속하고, 게임 데이터는
모두가 UDP 4802 로 서로 직접 주고받는다 (tools/make_iopp2p.py 머리말). 프록시(arena_games/iop_p2p)는
- UDP 4802: 서버(NAS iop 서버 UDP 6307)의 도움으로 홀펀칭, 안 되면 서버가 대신 전달 (라크무 rkp2p 엔진 그대로),
- TCP 4801: 방장이 서버 방 중계(TCP 6307)에 등록돼 있으면 참가자는 서버를 거쳐 방장에게 붙는다,
나머지 함수는 모두 다음 wsock32 로 넘긴다. 게임 폴더에 이미 다른 wsock32.dll(IPXWrapper 등)이 있으면
wsock32_ipx.dll 로 이름을 바꿔 두고 그쪽으로 넘긴다. 공인 주소 서버(NAS)일 때만 넣고, 아니면 원래대로 되돌린다.
"""
import ipaddress
import os
import pathlib
import re
import sys

DLL = "wsock32.dll"
NEXT = "wsock32_ipx.dll"
INI = "iopp2p.ini"
LOG = "iopp2p.log"
MARK = b"iopp2p.ini"                    # 프록시에만 있는 글자
UDP_PORT = 6307                        # NAS iop 서버: 홀펀칭 중개 (UDP)
RELAY_PORT = 6307                      # NAS iop 서버: 방 접속 중계 (TCP)
P2P_PORTS = [("TCP", 4801), ("UDP", 4802)]
KEY_FILE = "BIGBRAIN.DAT"


def proxy_path() -> pathlib.Path:
    here = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent))
    return here / "iop_p2p" / DLL


def is_proxy(data: bytes) -> bool:
    return MARK in data


def internet(server_ip) -> bool:
    """공인 주소의 서버(NAS)일 때만 (Radmin 26.x·하마치 25.x·사설망은 예전처럼 직접)."""
    try:
        a = ipaddress.IPv4Address(str(server_ip).strip())
    except ValueError:
        return False
    return a.is_global and not str(a).startswith(("26.", "25."))


def _write(path, data: bytes):
    tmp = str(path) + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def state(folder) -> str:
    try:
        data = pathlib.Path(folder, DLL).read_bytes()
    except OSError:
        return "없음"
    return "proxy" if is_proxy(data) else "다른 wsock32.dll"


def uninstall(folder) -> str:
    """프록시를 빼고, 옮겨 둔 원래 wsock32.dll 이 있으면 되돌린다."""
    dll, nxt = pathlib.Path(folder, DLL), pathlib.Path(folder, NEXT)
    try:
        if dll.is_file() and is_proxy(dll.read_bytes()):
            dll.unlink()
            if nxt.is_file():
                os.replace(nxt, dll)
            return "홀펀칭 꺼짐 (원래대로)"
    except OSError as exc:
        return f"홀펀칭 DLL 을 빼지 못했습니다: {exc}"
    return "홀펀칭 꺼짐"


def install(folder, server_ip, udp_port=UDP_PORT, relay_port=RELAY_PORT, proxy: bytes | None = None) -> str:
    """프록시와 iopp2p.ini 를 넣는다. 상태 문구를 돌려준다. OSError(게임 실행 중 등)·ValueError 를 낼 수 있다."""
    proxy = proxy if proxy is not None else proxy_path().read_bytes()
    if not is_proxy(proxy):
        raise ValueError("홀펀칭 DLL 이 손상되었습니다.")
    dll, nxt = pathlib.Path(folder, DLL), pathlib.Path(folder, NEXT)
    cur = dll.read_bytes() if dll.is_file() else b""
    if cur and not is_proxy(cur):
        if nxt.is_file() and nxt.read_bytes() != cur:
            raise ValueError(f"{DLL} 과 {NEXT} 가 모두 있고 서로 다릅니다. 홀펀칭 없이 실행합니다.")
        _write(nxt, cur)                                      # 원래 것(IPXWrapper 등)은 다음 차례로
    text = ("[iopp2p]\nenabled=1\n" f"server={server_ip}:{int(udp_port)}\n" f"relay_port={int(relay_port)}\nlog=1\n")
    ini = pathlib.Path(folder, INI)
    if not ini.is_file() or ini.read_bytes() != text.encode("ascii"):
        _write(ini, text.encode("ascii"))
    if cur != proxy:
        _write(dll, proxy)
    return f"홀펀칭 켜짐 ({server_ip} UDP {udp_port} · 방 중계 TCP {relay_port})"


def prepare(folder, server_ip, udp_port=UDP_PORT, relay_port=RELAY_PORT) -> str:
    """게임 시작 전: 공인 서버면 넣고, 아니면 뺀다. 실패해도 게임은 예전처럼 실행된다 (문구만 돌려줌)."""
    try:
        if internet(server_ip):
            return install(folder, str(server_ip).strip(), udp_port, relay_port)
        return uninstall(folder)
    except (OSError, ValueError) as exc:
        return f"홀펀칭 준비 실패: {exc}"


def log_tail(folder, limit=1500) -> str:
    try:
        return pathlib.Path(folder, LOG).read_text(encoding="latin-1", errors="replace")[-limit:]
    except OSError:
        return ""


# ── CD 키 (BIGBRAIN.DAT) ────────────────────────────────────────────────
# 게임은 인터넷 대전에 처음 들어갈 때 CD 키를 묻고 .\BIGBRAIN.DAT 에 적어 둔다 (iop.exe 0x40d1d2 / 0x4159f0):
#   [0] = 1, [1:15] = "IMPACTOFPOWER\0", [15:32] = 키 16글자(대문자 16진수) + \0   → 32바이트.
# 파일이 있으면 다시 묻지 않는다. 키는 저장소에 넣지 않는다 — 빌드 때 Secret(IOP_CD_KEY)으로 iop_secret.py 를 만든다.
def cd_key() -> str:
    try:
        from . import iop_secret
    except ImportError:
        return ""
    key = str(getattr(iop_secret, "CD_KEY", "")).strip().upper()
    return key if re.fullmatch(r"[0-9A-F]{16}", key) else ""


def key_file_bytes(key: str) -> bytes:
    key = key.strip().upper()
    if not re.fullmatch(r"[0-9A-F]{16}", key):
        raise ValueError("CD 키 형식이 아닙니다 (16진수 16글자).")
    return b"\x01" + b"IMPACTOFPOWER\0" + key.encode("ascii") + b"\0"


def has_key(folder) -> bool:
    try:
        data = pathlib.Path(folder, KEY_FILE).read_bytes()
    except OSError:
        return False
    return (len(data) == 32 and data[0] == 1 and data[1:15] == b"IMPACTOFPOWER\0"
            and re.fullmatch(rb"[0-9A-Fa-f]{16}", data[15:31]) is not None)


def ensure_key(folder, key=None) -> str:
    """CD 키 파일이 없으면 만든다 (이미 등록한 키는 건드리지 않는다)."""
    if has_key(folder):
        return "CD 키 등록됨"
    key = cd_key() if key is None else key
    if not key:
        return "CD 키 없음 (게임에서 직접 입력)"
    try:
        _write(pathlib.Path(folder, KEY_FILE), key_file_bytes(key))
    except OSError as exc:
        return f"CD 키 파일을 쓰지 못했습니다: {exc}"
    return "CD 키 등록"
