"""천년의신화: 인터넷 대전(HQnet) 화면의 입력 칸이 보이지 않는 문제 — 게임 실행 파일 2곳 + 코드 섹션 하나.

게임(MMyth.exe V1.070KR)은 이름·암호·채팅을 **진짜 Win32 "Edit" 자식 창**으로 받는다 (만들기 0x4A4D40,
매 프레임 `MoveWindow(edit, x, y, w, h, 0)` 0x4A4EA0, 크기 176x24 등 게임 좌표). 원래는 전체 화면 640x480 이라
그대로 맞았지만 cnc-ddraw 로 띄우면 두 가지가 어긋난다:

  1. 게임 창에 WS_CLIPCHILDREN 이 없다 → 렌더러(Direct3D·OpenGL)가 초당 60번 창 전체를 덮어 그려 Edit 가 가려진다.
     입력 칸 그림(어두운 상자)만 보이고 친 글자는 보이지 않는다.
  2. 화면을 늘려도 Edit 는 게임 좌표·크기 그대로다 → 입력 칸 그림과 다른 자리에 작게 놓인다.
     (cnc-ddraw 는 "Edit" 를 자식 창 처리에서 빼고, Age of Empires 2 용으로 Edit **하나만** 자리를 맞춰 준다.)

고치는 곳:

  파일 위치   원래                         바꾼 뒤
  0x71599   push 0x80000000 (WS_POPUP)   push 0x82000000 (+ WS_CLIPCHILDREN)   게임 창 만들기
  0xA4EC0   call [MoveWindow]            call <새 섹션> ; nop                  입력 칸 놓기
  새 섹션    —                            mmyth_edit_src/edit.c (실제 창 크기 / 게임 해상도 비율로 위치·크기·글꼴)

배율이 1 이면(창 = 게임 해상도, cnc-ddraw 없이 실행) 원래 MoveWindow 를 그대로 부른다.
위치는 원본과 1000year 실행본(MMyth.Wide/HD/SVGA/Portable.exe) 모두 같다. 섹션은 맨 뒤에 붙인다.
"""
import struct

from arena_games.mmyth_edit_blob import BLOB

IMAGE_BASE = 0x400000
STYLE_SITE = 0x71599
STYLE_BEFORE = bytes.fromhex("6800000080")       # push WS_POPUP
STYLE_AFTER = bytes.fromhex("6800000082")        # push WS_POPUP | WS_CLIPCHILDREN
MOVE_SITE = 0xA4EC0
MOVE_BEFORE = bytes.fromhex("ff1520024d00")      # call dword ptr [MoveWindow]
MOVE_CONTEXT = (0xA4EB9, bytes.fromhex("8b461c894e0450"))   # mov eax,[esi+1C] ; mov [esi+4],ecx ; push eax
SECTION = b".arena\0\0"
RWX_CODE = 0xE0000060                            # 코드 + 초기값 있는 자료, 읽기·쓰기·실행 (함수 주소를 기억한다)


class PatchError(ValueError):
    pass


def _header(data):
    if data[:2] != b"MZ":
        raise PatchError("실행 파일이 아니다")
    pe, = struct.unpack_from("<I", data, 0x3C)
    if data[pe:pe + 4] != b"PE\0\0":
        raise PatchError("PE 머리가 없다")
    count, = struct.unpack_from("<H", data, pe + 6)
    optional_size, = struct.unpack_from("<H", data, pe + 20)
    optional = pe + 24
    return pe, count, optional, optional + optional_size


def _sections(data):
    _pe, count, _optional, table = _header(data)
    return [struct.unpack_from("<8sIIIIIIHHI", data, table + i * 40) for i in range(count)]


def applied(data) -> bool:
    try:
        return any(s[0] == SECTION for s in _sections(data))
    except (PatchError, struct.error):
        return False


def supported(data) -> bool:
    """알던 자리에 알던 코드가 있는가 (아직 안 고친 실행 파일)."""
    try:
        _header(data)
    except (PatchError, struct.error):
        return False
    if len(data) < MOVE_SITE + 6 or applied(data):
        return False
    offset, context = MOVE_CONTEXT
    return (data[MOVE_SITE:MOVE_SITE + 6] == MOVE_BEFORE and data[offset:offset + len(context)] == context
            and data[STYLE_SITE:STYLE_SITE + 5] == STYLE_BEFORE)


def patched(data) -> bytes:
    """입력 칸이 보이게 고친 실행 파일. 이미 고쳤으면 그대로, 모르는 실행 파일이면 PatchError."""
    if applied(data):
        return bytes(data)
    if not supported(data):
        raise PatchError("천년의신화 V1.070KR 실행 파일이 아니다 (입력 칸 코드가 알던 자리에 없다)")
    out = bytearray(data)
    pe, count, optional, table = _header(out)
    section_align, file_align = struct.unpack_from("<II", out, optional + 32)
    headers_size, = struct.unpack_from("<I", out, optional + 60)
    sections = _sections(out)
    entry = table + count * 40
    first_raw = min(s[4] for s in sections if s[4])
    if entry + 40 > min(headers_size, first_raw) or any(out[entry:entry + 40]):
        raise PatchError("섹션 표에 빈 자리가 없다")

    def up(value, align):
        return (value + align - 1) // align * align

    last = max(sections, key=lambda s: s[2])
    rva = up(last[2] + max(last[1], last[3]), section_align)
    raw = up(len(out), file_align)
    raw_size = up(len(BLOB), file_align)
    out += b"\0" * (raw - len(out)) + BLOB + b"\0" * (raw_size - len(BLOB))
    struct.pack_into("<8sIIIIIIHHI", out, entry, SECTION, raw_size, rva, raw_size, raw, 0, 0, 0, 0, RWX_CODE)
    struct.pack_into("<H", out, pe + 6, count + 1)
    struct.pack_into("<I", out, optional + 56, rva + up(raw_size, section_align))      # SizeOfImage

    target = IMAGE_BASE + rva                                                          # BLOB 맨 앞 = entry
    site = IMAGE_BASE + (MOVE_SITE - 0x1000 + 0x1000)                                  # .text: 파일 위치 = RVA
    out[MOVE_SITE:MOVE_SITE + 6] = b"\xE8" + struct.pack("<i", target - (site + 5)) + b"\x90"
    out[STYLE_SITE:STYLE_SITE + 5] = STYLE_AFTER
    return bytes(out)
