"""천년의신화: 인터넷 대전(HQnet) 접속 주소를 통합런처 서버로 — 게임 실행 파일의 주소 4곳.

MMyth.exe (V1.070KR) 는 로비에 접속할 때 `gethostbyname("hqteam.hqteam.net")`, 실패하면 211.233.83.20 으로,
채팅은 `gethostbyname("chat.hqteam.net")`, 실패하면 211.233.83.21 로 TCP 6112 에 붙는다 (둘 다 없어진 주소).
hosts 파일을 고치지 않고 (CLAUDE.md '배틀넷 주소') 실행 파일 안의 글자를 바꾼다:

  파일 위치   원래 글자            칸   용도
  0xE1DF8   hqteam.hqteam.net   20   로비 이름      → 서버 도메인 (akansas.synology.me = 19글자, 꼭 맞는다)
  0xE1E0C   211.233.83.20       16   로비 예비 IP    → 도메인을 푼 IP
  0xE1EBC   211.233.83.21       16   채팅 예비 IP    → 같은 IP
  0x9F9B9   → 0x4E1ECC          4    채팅 이름을 가리키는 주소 → 로비 이름(0x4E1DF8)을 가리키게
            (채팅 이름 칸은 16바이트라 도메인이 들어가지 않는다. 칸 자체는 그대로 둔다)

  0x9E435   push 6112            4    로비 포트 (htons 인자)  ┐ → 서버 포트 (기본 6114)
  0x9F218   push 6112            4    채팅 포트               ┘   6112 는 같은 NAS 의 태조왕건 서버가 쓴다

위치는 원본과 1000year 런처가 만드는 실행본(MMyth.Wide/HD/SVGA/Portable.exe) 모두 같다 (뒤에 섹션만 붙는다).
바꾸기 전 글자가 원래 것(또는 우리가 넣은 것)일 때만 손댄다.
"""
import ipaddress
import struct

IMAGE_BASE = 0x400000
LOBBY_HOST = (0xE1DF8, 20, b"hqteam.hqteam.net")
LOBBY_IP = (0xE1E0C, 16, b"211.233.83.20")
CHAT_IP = (0xE1EBC, 16, b"211.233.83.21")
CHAT_HOST = (0xE1ECC, 16, b"chat.hqteam.net")
CHAT_HOST_REF = 0x9F9B9                          # push offset "chat.hqteam.net" 의 4바이트 주소
LOBBY_HOST_REFS = (0x9E3AD,)
ORIGINAL_PORT = 6112
PORT = 6114                                      # 통합런처 서버 포트 (TCP 6112 는 같은 NAS·같은 도메인의 태조왕건 서버가 쓴다)
PORT_SITES = (0x9E435, 0x9F218)                  # 68 <포트 4바이트>  = push 포트 ; call htons


class PatchError(ValueError):
    pass


def _slot(data, spec) -> bytes:
    offset, size, _ = spec
    return bytes(data[offset:offset + size]).split(b"\0", 1)[0]


def _clean(value: bytes) -> bool:
    return bool(value) and all(0x2D <= b <= 0x7A and chr(b) in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-"
                               for b in value)


def supported(data) -> bool:
    """이 실행 파일의 주소 칸이 알던 자리에 있는가 (원래 글자이거나 주소처럼 생긴 글자)."""
    if len(data) < CHAT_HOST[0] + CHAT_HOST[1]:
        return False
    if _slot(data, CHAT_HOST) != CHAT_HOST[2]:
        return False
    ref = struct.unpack_from("<I", data, CHAT_HOST_REF)[0]
    if ref not in (IMAGE_BASE + CHAT_HOST[0], IMAGE_BASE + LOBBY_HOST[0]):
        return False
    if any(struct.unpack_from("<I", data, r)[0] != IMAGE_BASE + LOBBY_HOST[0] for r in LOBBY_HOST_REFS):
        return False
    if any(data[o] != 0x68 or data[o + 3:o + 5] != b"\0\0" or data[o + 5] != 0x89 for o in PORT_SITES):
        return False                             # push imm32 ; mov [reg+..], eax(89) 가 아니면 다른 판
    return all(_clean(_slot(data, s)) for s in (LOBBY_HOST, LOBBY_IP, CHAT_IP))


def current(data) -> dict:
    return {"lobby_host": _slot(data, LOBBY_HOST).decode("ascii", "replace"),
            "lobby_ip": _slot(data, LOBBY_IP).decode("ascii", "replace"),
            "chat_ip": _slot(data, CHAT_IP).decode("ascii", "replace"),
            "chat_uses_lobby_host": struct.unpack_from("<I", data, CHAT_HOST_REF)[0] == IMAGE_BASE + LOBBY_HOST[0],
            "ports": [struct.unpack_from("<I", data, o + 1)[0] for o in PORT_SITES]}


def patched(data: bytes, host: str, ip: str, port: int = PORT) -> bytes:
    """host = 게임이 먼저 찾아볼 이름 (도메인 또는 IP), ip = 이름을 못 찾을 때 쓸 IP, port = 서버 TCP 포트."""
    if not 1 <= int(port) <= 65535:
        raise PatchError(f"포트가 올바르지 않습니다: {port}")
    if not supported(data):
        raise PatchError("지원하지 않는 천년의신화 실행 파일입니다 (접속 주소 자리를 찾지 못했습니다).")
    ip = str(ipaddress.IPv4Address(ip))
    name = (host or ip).encode("ascii", "strict")
    if not _clean(name) or len(name) >= LOBBY_HOST[1]:
        raise PatchError(f"서버 이름이 너무 깁니다 (최대 {LOBBY_HOST[1] - 1}글자): {host}")
    out = bytearray(data)
    for (offset, size, _), value in ((LOBBY_HOST, name), (LOBBY_IP, ip.encode()), (CHAT_IP, ip.encode())):
        out[offset:offset + size] = value.ljust(size, b"\0")
    struct.pack_into("<I", out, CHAT_HOST_REF, IMAGE_BASE + LOBBY_HOST[0])
    for o in PORT_SITES:
        struct.pack_into("<I", out, o + 1, int(port))
    return bytes(out)


def restored(data: bytes) -> bytes:
    if not supported(data):
        raise PatchError("지원하지 않는 천년의신화 실행 파일입니다.")
    out = bytearray(data)
    for offset, size, original in (LOBBY_HOST, LOBBY_IP, CHAT_IP):
        out[offset:offset + size] = original.ljust(size, b"\0")
    struct.pack_into("<I", out, CHAT_HOST_REF, IMAGE_BASE + CHAT_HOST[0])
    for o in PORT_SITES:
        struct.pack_into("<I", out, o + 1, ORIGINAL_PORT)
    return bytes(out)
