"""태조왕건 홀펀칭·접속 주소 설치 — 수정 게임 폴더(.wanggun-launcher\\…\\replay-<해상도>)의 WG_Net.dll 을 wgp2p 프록시로.

라크무 런처의 holepunch.py 와 같은 방식이다: 원래 WG_Net.dll 은 WGNetOrg.dll 로 두고, 그 자리에 프록시
(arena_games/wanggun_p2p, tools/make_wgp2p.py 가 rkp2p 에서 만듦)를 넣는다. 프록시는 다른 함수는 모두 원래
DLL 로 넘기고, 게임 UDP 6112 의 송수신만 서버(태조왕건 더미서버 2.2+ UDP 9000)의 도움으로 홀펀칭·중계한다.
또 게임이 접속하는 옛 주소(wanggun.trigger.co.kr·king.e2soft.com)를 서버 주소(akansas.synology.me)로 바꿔 준다
(WGNet_ConnectToServer, p2p_host/lobby_host.c) — 예전에는 hosts 파일에 적었다. 설정은 같은 폴더의 wgp2p.ini. 원본 게임 폴더는 건드리지 않는다 (수정 게임 폴더에만).
"""
import hashlib
import ipaddress
import os
import pathlib
import sys

DLL = "WG_Net.dll"
ORG = "WGNetOrg.dll"
INI = "wgp2p.ini"
LOG = "wgp2p.log"
MARK = b"WGNetOrg.WGNet_"              # 프록시에만 있는 넘김(forwarder) 문자열
ORIGINAL_SHA256 = {"3d83a7e0aec8c534d240fc6ee76ab15cbe77594408f1d7f1233c2a65dd67cd00"}   # 태조왕건 WG_Net.dll (2001)
SERVER_UDP_PORT = 9000                 # 더미서버 UDP (NAS 공유기에서 이미 열림)


def proxy_path() -> pathlib.Path:
    here = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent))
    return here / "wanggun_p2p" / DLL


def is_proxy(data: bytes) -> bool:
    return MARK in data


def is_original(data: bytes) -> bool:
    return hashlib.sha256(data).hexdigest() in ORIGINAL_SHA256


def internet(server_ip) -> bool:
    """공인 주소의 서버(NAS)일 때만 홀펀칭 (Radmin 26.x·하마치 25.x·사설망은 예전처럼 직접)."""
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


def write_ini(folder, enabled, server_ip="", port=SERVER_UDP_PORT, lobby_to="", lobby_from=()):
    """lobby_to 가 있으면 게임이 접속하는 옛 주소(lobby_from)를 프록시가 그 주소로 바꾼다 (lobby_host.c, hosts 파일 대신)."""
    text = "[wgp2p]\n" f"enabled={1 if enabled else 0}\n" f"server={server_ip}:{port}\n" "log=1\n"
    if lobby_to and lobby_from:
        text += f"lobby_from={','.join(lobby_from)}\n" f"lobby_to={lobby_to}\n"
    path = pathlib.Path(folder, INI)
    try:
        if path.read_text(encoding="ascii") == text:
            return
    except (OSError, ValueError):
        pass
    _write(path, text.encode("ascii"))


def state(folder) -> str:
    try:
        data = pathlib.Path(folder, DLL).read_bytes()
    except OSError:
        return "없음"
    return "proxy" if is_proxy(data) else "original" if is_original(data) else "unknown"


def lobby_ready(folder, lobby_to) -> bool:
    """프록시가 들어 있고 wgp2p.ini 가 접속 주소를 lobby_to 로 바꾸게 되어 있는가 (아니면 접속할 수 없다)."""
    try:
        text = pathlib.Path(folder, INI).read_text(encoding="ascii")
    except (OSError, ValueError):
        return False
    return bool(lobby_to) and state(folder) == "proxy" and f"\nlobby_to={lobby_to}\n" in text


def install(folder, enabled, server_ip="", port=SERVER_UDP_PORT, proxy: bytes | None = None,
            lobby_to="", lobby_from=()) -> str:
    """프록시를 넣고(원래 DLL 은 WGNetOrg.dll) wgp2p.ini 를 쓴다. 상태 문구를 돌려준다.
    lobby_to = 배틀넷 접속 주소(도메인 또는 IP): 게임의 옛 주소 lobby_from 을 프록시가 이 주소로 바꾼다.
    OSError(게임 실행 중 등), ValueError(알 수 없는 WG_Net.dll) 를 낼 수 있다."""
    proxy = proxy if proxy is not None else proxy_path().read_bytes()
    if not is_proxy(proxy):
        raise ValueError("홀펀칭 DLL 이 손상되었습니다.")
    dll, org = pathlib.Path(folder, DLL), pathlib.Path(folder, ORG)
    cur = dll.read_bytes()
    if not is_proxy(cur):
        if not is_original(cur):
            raise ValueError(f"지원하지 않는 {DLL} 입니다 ({len(cur)}B). 홀펀칭 없이 실행합니다.")
        if not org.exists() or org.read_bytes() != cur:
            _write(org, cur)
    elif not (org.exists() and is_original(org.read_bytes())):
        raise ValueError(f"{ORG} (원래 {DLL}) 가 없거나 다릅니다.")
    write_ini(folder, enabled, server_ip, port, lobby_to, lobby_from)
    if cur != proxy:
        _write(dll, proxy)
    text = f"홀펀칭 켜짐 ({server_ip}:{port})" if enabled else "홀펀칭 꺼짐"
    return text + (f", 접속 주소 {lobby_to}" if lobby_to and lobby_from else "")


def log_tail(folder, limit=1500) -> str:
    try:
        return pathlib.Path(folder, LOG).read_text(encoding="latin-1", errors="replace")[-limit:]
    except OSError:
        return ""
