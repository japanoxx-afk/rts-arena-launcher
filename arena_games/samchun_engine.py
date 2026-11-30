"""삼국지천명2 런처(C#) 기능을 통합런처(Python)로 옮긴 것 + 리플레이 엔진(Python 원본 그대로) 실행.

원본: arena_games/samchun_core/src/*.cs (tools/sync_samchun.py 가 복사, UPSTREAM.json "ported" = 이식 기준 해시).
C# 은 통합런처 프로세스에서 돌릴 수 없어 같은 동작을 Python 으로 옮겼다 (게임 파일 패치는 바이트 단위로 같게).
함수 이름 옆 [파일.cs 메서드] = 원본 위치.

- 게임 실행 [Launcher.LaunchCompat]: 서버 IPv4 확인 → 게임 종료 확인 → 화면 설정(InstallWindow) →
  리플레이 엔진 'record' (원본 1.20g 검사 → 게임 패치 exe(3kd2-replay-base.exe) → 엔진이 기록용 실행 파일을 만들고
  `--patch-replay-network` 로 서버 주소를 넣은 뒤 게임을 띄워 경기를 자동 기록).
- 리플레이 엔진: 원래 PyInstaller exe 였던 tools/replay_engine.py 를 통합런처 exe 가 `--samchun-replay <인수>` 로 실행
  (run_replay_engine). 엔진이 부르는 네트워크 패치 도우미 = 통합런처 exe `--patch-replay-network <파일> <IP>`.
- 관전 도구 samchun-replay-controls.exe: 엔진이 _MEIPASS 에서 찾는다 → 빌드 때 원본 C# 을 컴파일해 넣는다.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import ipaddress
import json
import os
import shutil
import struct
import subprocess
import sys
import uuid
from pathlib import Path

CORE = Path(__file__).resolve().parent / "samchun_core"
TOOLS = CORE / "tools"
ASSETS = CORE / "assets"

GAME_HASH = "A0EE96931B3B74FCE739062D8E58253892510EF863E9127648AC38FD4D515F99"      # 원본 1.20g 3kd2.exe
DEFAULT_SERVER = "112.159.73.235"
GAME_NAMES = ("3kd2-modern", "3kd2-record", "3kd2-playback", "3kd2-replay")
# [Launcher.Resolutions] 출력 해상도 (게임 시야는 원본과 같고 화면만 확대)
RESOLUTIONS = [("1280x720", "1280×720 (16:9)"), ("1600x900", "1600×900 (16:9)"), ("1920x1080", "1920×1080 (16:9)"),
               ("2560x1440", "2560×1440 (16:9)"), ("3840x2160", "3840×2160 (16:9)"), ("1280x960", "1280×960 (4:3)")]
# [VideoMode] 이름 순서 = 화면 번호, option.ini 값 = VALUES.
VIDEO_NAMES = ["자동 감지", "Direct3D", "Voodoo", "Software"]
VIDEO_VALUES = [0, 1, 3, 2]
VIDEO_OFFERED = (0, 1, 2, 3)
VIDEO_HARDWARE = (1, 2)            # Direct3D·Voodoo = dgVoodoo 필요
# dgVoodoo: 여러 프로그램용 런처에 넣어 배포할 수 없어(라이선스) 통합런처 exe 에는 없다. 사용자가 Direct3D·Voodoo 를
# 고르면 그 PC 에서 공식 배포처의 원본 압축 파일을 받아(SHA-256 확인) 필요한 DLL 3개만 꺼내 쓴다.
# 버전·DLL 해시는 리플레이 엔진(samchun_core/tools/hardware_video.py)과 같아야 한다 (테스트가 확인).
DGVOODOO_VERSION = "2.87.6"
DGVOODOO_URL = "https://github.com/dege-diosg/dgVoodoo2/releases/download/2.87.6/dgVoodoo2_87_6.zip"
DGVOODOO_ZIP_SHA256 = "9afa493396feec7108f42a2d97661eef96bbaac5addf0dfb5cfbc3001cd76a0a"
DGVOODOO_SIZE = 9244362
DGVOODOO_FILES = {    # 이름: (압축 파일 안 경로, SHA-256)
    "DDraw.dll": ("MS/x86/DDraw.dll", "f68cd82bfb585c9b6676c6282b0fac713c9567eae624bc991c5bcfe5881c7bef"),
    "D3DImm.dll": ("MS/x86/D3DImm.dll", "85aa1d15d6880dbe927458f6a045a631264ba128528010b7296ec5c3a640e0ac"),
    "Glide2x.dll": ("3Dfx/x86/Glide2x.dll", "e629a3a1c82d7fa72fb3c264805c2bc1eb193430ed9483e91ab1db902307c637"),
}


class SamchunError(Exception):
    """사용자에게 그대로 보여 줄 오류 (원본 런처의 Exception 메시지)."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def file_hash(path) -> str:
    return sha(Path(path).read_bytes())


def launcher_version() -> str:
    try:
        return json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))["launcher_version"]
    except (OSError, ValueError, KeyError):
        return ""


def local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


def samchun_dir() -> Path:
    """원본 런처와 같은 작업 폴더 (%LOCALAPPDATA%\\SamchunLauncher) — 리플레이 세션·오류 로그·그래픽 파일."""
    return local_appdata() / "SamchunLauncher"


# ── 바이트 도우미 ──────────────────────────────────────
def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def i32(b, o):
    return struct.unpack_from("<i", b, o)[0]


def put(b: bytearray, o: int, n: int):
    struct.pack_into("<I", b, o, n & 0xFFFFFFFF)


def align(n, a):
    return (n + a - 1) // a * a


# ── 게임 패치 [GamePatches.Build] ──────────────────────
def _hook(b: bytearray, offset: int, target: int, expected: bytes):
    if bytes(b[offset:offset + len(expected)]) != expected:
        raise SamchunError("패치 대상 명령이 다릅니다.")
    b[offset] = 0xE8
    put(b, offset + 1, target - (0x400000 + offset + 5))
    for i in range(5, len(expected)):
        b[offset + i] = 0x90


def build_game_patch(original, output) -> Path:
    """원본 1.20g 에 랠리·자동채집·입력창·F2/일꾼 선택·64기 선택 패치(.rally 섹션)를 붙인 실행 파일을 만든다."""
    original, output = Path(original), Path(output)
    if os.path.normcase(os.path.abspath(original)) == os.path.normcase(os.path.abspath(output)):
        raise SamchunError("원본과 패치 출력 경로는 달라야 합니다.")
    b = bytearray(original.read_bytes())
    if sha(bytes(b)) != GAME_HASH:
        raise SamchunError("지원하는 원본 1.20g 실행 파일과 SHA256이 다릅니다. 게임 패치를 중단했습니다.")
    payload = (ASSETS / "rally.bin").read_bytes()
    pe = i32(b, 60)
    optional = pe + 24
    count = u16(b, pe + 6)
    table = optional + u16(b, pe + 20)
    section = table + count * 40
    sa, fa = i32(b, optional + 32), i32(b, optional + 36)
    end = 0
    for i in range(count):
        o = table + i * 40
        end = max(end, i32(b, o + 12) + max(i32(b, o + 8), i32(b, o + 16)))
    rva, raw, raw_size = align(end, sa), align(len(b), fa), align(len(payload), fa)
    if rva != 0x780000 or section + 40 > i32(b, optional + 60):
        raise SamchunError("PE 패치 섹션 구조 불일치")
    b = b[:raw + raw_size] + bytes(max(0, raw + raw_size - len(b)))
    b[raw:raw + len(payload)] = payload
    b[section:section + 6] = b".rally"
    put(b, section + 8, len(payload))
    put(b, section + 12, rva)
    put(b, section + 16, raw_size)
    put(b, section + 20, raw)
    put(b, section + 36, 0xE0000020)
    struct.pack_into("<H", b, pe + 6, count + 1)
    put(b, optional + 4, i32(b, optional + 4) + raw_size)
    put(b, optional + 56, align(rva + len(payload), sa))
    put(b, optional + 64, 0)
    _hook(b, 0x12C000, 0xB80D00, bytes([0xE8, 0x9B, 0x77, 0x04, 0]))
    _hook(b, 0x117AC0, 0xB80F00, bytes([0xA0, 0xF8, 0xD7, 0x8C, 0]))
    b[0x117AC0] = 0xE9
    if i32(b, 0x12B5AE) != 0x52AD50 or i32(b, 0x12B632) != 0x52ABB0:
        raise SamchunError("F2 binding mismatch")
    put(b, 0x12B5AE, 0xB80E00)
    put(b, 0x12B632, 0xB80E00)
    _hook(b, 0x659BA, 0xB80C00, bytes([0xE8, 0x41, 0x11, 0xFE, 0xFF]))
    _hook(b, 0xF5793, 0xB80800, bytes([0xE8, 0x88, 0x9F, 0xF5, 0xFF]))
    _hook(b, 0x130BB0, 0xB80000, bytes([0xFF, 0x90, 0xE8, 1, 0, 0]))
    _hook(b, 0x12F3F0, 0xB80000, bytes([0xFF, 0x90, 0xE8, 1, 0, 0]))
    _hook(b, 0x12F1F5, 0xB80100, bytes([0xFF, 0x92, 0xEC, 1, 0, 0]))
    _hook(b, 0xF5843, 0xB80400, bytes([0xE8, 0xA8, 0xA6, 0x05, 0]))
    _hook(b, 0xF5887, 0xB80400, bytes([0xE8, 0x64, 0xA6, 0x05, 0]))
    _hook(b, 0xF58BC, 0xB80550, bytes([0xE8, 0xDF, 0x9C, 0x05, 0]))
    _hook(b, 0x118731, 0xB80600, bytes([0xE8, 0x4A, 0x7C, 0xFE, 0xFF]))
    _hook(b, 0x1664D0, 0xB80700, bytes([0x56, 0x8B, 0xF1, 0x8B, 0x06]))
    b[0x1664D0] = 0xE9
    _hook(b, 0x118206, 0xB82D00, bytes([0xE8, 0xE5, 0x15, 0x01, 0]))   # Shift+숫자: 선택한 유닛을 그 부대에 추가
    apply_selection(b, (ASSETS / "selection.bin").read_bytes())
    tmp = output.with_name(output.name + ".tmp")
    tmp.write_bytes(bytes(b))
    if output.exists():
        output.unlink()
    tmp.rename(output)
    return output


def apply_selection(b: bytearray, data: bytes):
    """64기 선택 패치 목록: [개수:4] + ([위치:4][길이:4][원래 바이트][바꿀 바이트]) × 개수."""
    r = io.BytesIO(data)
    total = struct.unpack("<i", r.read(4))[0]
    for _ in range(total):
        offset, length = struct.unpack("<ii", r.read(8))
        expected, replacement = r.read(length), r.read(length)
        if bytes(b[offset:offset + length]) != expected:
            raise SamchunError(f"Selection patch mismatch: {offset:X}")
        b[offset:offset + length] = replacement


# ── 인터넷 서버 주소 [NetworkPatch.Validate · CompatPatch.Apply] ─
def parse_ipv4(ip: str) -> str:
    try:
        a = ipaddress.IPv4Address(str(ip).strip())
    except ValueError:
        raise SamchunError("호환 서버의 IPv4 주소를 입력하세요.") from None
    if int(a) in (0, 0xFFFFFFFF):
        raise SamchunError("호환 서버의 IPv4 주소를 입력하세요.")
    return str(a)


def compat_patch(file, ip: str):
    """기록용 실행 파일의 INTERNET 메뉴를 호환 서버(IP)로 돌린다. 리플레이 엔진이 `--patch-replay-network` 로 부른다."""
    ip = parse_ipv4(ip)
    path = Path(file)
    b = bytearray(path.read_bytes())
    pe = i32(b, 60)
    opt = pe + 24
    table = opt + u16(b, pe + 20)
    section = -1
    for i in range(u16(b, pe + 6)):
        if bytes(b[table + i * 40:table + i * 40 + 6]) == b".rally":
            section = table + i * 40
            break
    if section < 0:
        raise SamchunError("호환 서버 패치 영역 없음")
    if i32(b, section + 8) != 0x10000 or b[0x60AD9] != 0xE8 or i32(b, 0x60ADA) != 0x4F6460 - 0x460ADE:
        raise SamchunError("호환 서버 패치 대상 불일치")
    raw = i32(b, section + 20)
    if len(b) < raw + 0x10000:
        raise SamchunError("Incomplete game payload")
    ipb = ip.encode("ascii") + b"\0"
    b[raw + 0x1500:raw + 0x1500 + len(ipb)] = ipb
    for p in (0x2BAB6, 0x2BABD, 0x2BAD2):
        put(b, p, 0xB81500)

    w = bytearray()
    base = 0xB81400

    def rel(target, at_base):
        return struct.pack("<I", (target - (at_base + len(w) + 4)) & 0xFFFFFFFF)

    for target in (0x42B710, 0x4F6B40, 0x42BEE0):
        w += b"\xE8"
        w += rel(target, base)
        w += bytes([0x85, 0xC0, 0x0F, 0x84])
        w += rel(0xB81460, base)
    w += bytes([0x6A, 0, 0x6A, 0x16, 0xE8])
    w += rel(0x465B90, base)
    w += bytes([0x83, 0xC4, 8, 0xE9])
    w += rel(0x460E82, base)
    b[raw + 0x1400:raw + 0x1400 + len(w)] = w

    w = bytearray()
    base = 0xB81460
    w += bytes([0xC7, 5]) + struct.pack("<ii", 0x8517FC, 2)
    w += bytes([0x6A, 1, 0x6A, 0x33, 0xE8])
    w += rel(0x465B90, base)
    w += bytes([0x83, 0xC4, 8, 0xE9])
    w += rel(0x460E82, base)
    b[raw + 0x1460:raw + 0x1460 + len(w)] = w
    b[0x60AD9] = 0xE9
    put(b, 0x60ADA, 0xB81400 - 0x460ADE)

    if b[0xAD148] != 3 or b[0xAE3D0] != 0x74 or b[0xAE41A] != 0x74:
        raise SamchunError("회원가입 패치 대상 불일치")
    b[0xAD148] = 1
    if b[0xF7B6A] != 3:
        raise SamchunError("전적 전송 패치 대상 불일치")
    b[0xF7B6A] = 1
    b[0xAE3D0] = b[0xAE3D1] = b[0xAE41A] = b[0xAE41B] = 0x90
    if b[0x898B3] != 0xBF or i32(b, 0x898B4) != 1:
        raise SamchunError("인터넷 방 기본 설정 패치 대상 불일치")
    if any(b[raw + 0x1600:raw + 0x1640]):
        raise SamchunError("인터넷 방 기본 설정 패치 영역 사용 중")
    w = bytearray()
    base = 0xB81600
    w += bytes([0x9C, 0xC7, 0x80]) + struct.pack("<ii", 0x212, 0)
    w += bytes([0xC7, 0x80]) + struct.pack("<ii", 0x21A, 255)
    w += bytes([0xC7, 0x80]) + struct.pack("<ii", 0x232, 1)
    w += bytes([0x9D, 0xBF, 1, 0, 0, 0, 0xE9])
    w += rel(0x4898B8, base)
    b[raw + 0x1600:raw + 0x1600 + len(w)] = w
    b[0x898B3] = 0xE9
    put(b, 0x898B4, 0xB81600 - 0x4898B8)
    path.write_bytes(bytes(b))


# ── 실행 중 확인 [Launcher.Running] ──────────────────────
def running(game) -> bool:
    game = Path(game)
    names = {game.stem.lower(), *GAME_NAMES}
    try:
        import psutil
    except ImportError:
        return False
    for p in psutil.process_iter(["name", "exe"]):
        try:
            name = os.path.splitext(p.info["name"] or "")[0].lower()
            if name not in names:
                continue
            exe = p.info["exe"]
            if not exe or os.path.normcase(os.path.dirname(exe)) == os.path.normcase(str(game.parent)):
                return True                                  # 경로를 못 읽으면 실행 중으로 본다 (원본과 같음)
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except psutil.AccessDenied:
            return True
    return False


# ── 화면 설정 [VideoMode · GraphicsRuntime · Launcher.InstallWindow/ConfigureDisplay] ─
def read_video(game) -> int:
    try:
        f = Path(game).parent / "option.ini"
        if not f.is_file() or f.stat().st_size > 32:
            return 0
        v = int(f.read_text(encoding="ascii", errors="ignore").strip())
        return VIDEO_VALUES.index(v) if v in VIDEO_VALUES else 0
    except (OSError, ValueError):
        return 0


def save_video(game, index: int):
    if not 0 <= index < len(VIDEO_VALUES):
        raise SamchunError("비디오 모드 번호 오류")
    game = Path(game)
    if not game.is_file():
        raise SamchunError(f"게임 파일을 찾을 수 없습니다.\n{game}")
    d = game.parent
    f, backup = d / "option.ini", d / "launcher-backup" / "option.ini"
    if f.exists() and not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, backup)
    tmp = f.with_name(f"option.ini.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(f"{VIDEO_VALUES[index]}\r\n".encode("ascii"))
        os.replace(tmp, f)
    finally:
        tmp.unlink(missing_ok=True)


def graphics_dir() -> Path:
    """cnc-ddraw (창모드·화면 확대) 를 %LOCALAPPDATA%\\SamchunLauncher\\graphics\\<버전> 에 둔다."""
    d = samchun_dir() / "graphics" / f"{launcher_version()}.0"
    d.mkdir(parents=True, exist_ok=True)
    for name, src in (("ddraw.dll", ASSETS / "cnc-ddraw.dll"), ("ddraw.ini", ASSETS / "cnc-ddraw.ini"),
                      ("cnc-ddraw-LICENSE.txt", CORE / "licenses" / "cnc-ddraw-LICENSE.txt")):
        data = src.read_bytes()
        f = d / name
        if not f.is_file() or f.read_bytes() != data:
            tmp = f.with_name(f"{name}.{uuid.uuid4().hex}.tmp")
            try:
                tmp.write_bytes(data)
                os.replace(tmp, f)
            finally:
                tmp.unlink(missing_ok=True)
    return d


def write_ini(path, section: str, key: str, value: str):
    """WritePrivateProfileString 과 같은 결과 (Windows 에서는 그 함수를 그대로 쓴다)."""
    if os.name == "nt":
        import ctypes
        f = ctypes.windll.kernel32.WritePrivateProfileStringW
        f.argtypes = [ctypes.c_wchar_p] * 4
        if not f(section, key, value, str(path)):
            raise SamchunError("ddraw.ini 설정 저장 실패")
        return
    path = Path(path)
    lines = path.read_text(encoding="latin-1").splitlines() if path.exists() else []
    cur, sec_end, done = None, None, False
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if cur == section.lower() and not done:
                sec_end = i
                break
            cur = s[1:-1].strip().lower()
        elif cur == section.lower() and "=" in s and s.split("=", 1)[0].strip().lower() == key.lower():
            lines[i] = f"{key}={value}"
            done = True
            break
    if not done:
        if cur == section.lower() and sec_end is None:
            lines.append(f"{key}={value}")
        elif sec_end is not None:
            lines.insert(sec_end, f"{key}={value}")
        else:
            lines += [f"[{section}]", f"{key}={value}"]
    path.write_text("\r\n".join(lines) + "\r\n", encoding="latin-1")


def configure_display(ini, index: int, fill: bool, windowed: bool):
    w, h = (int(x) for x in RESOLUTIONS[index][0].split("x"))
    settings = [("windowed", "true" if windowed else "false"), ("fullscreen", "false"), ("width", str(w)),
                ("height", str(h)), ("maintas", "false" if fill else "true"), ("aspect_ratio", ""),
                ("boxing", "false"), ("border", "true"), ("renderer", "auto"), ("shader", ""),
                ("savesettings", "0"), ("adjmouse", "true")]
    for section in ("ddraw", "3kd2", "3kd2.exe", "3kd2-modern", "3kd2-modern.exe"):
        for k, v in settings:
            write_ini(ini, section, k, v)


def _backup(d: Path, name: str):
    f, b = d / name, d / "launcher-backup" / name
    b.parent.mkdir(parents=True, exist_ok=True)
    if f.exists() and not b.exists():
        shutil.copyfile(f, b)


def install_window(game, resolution: int, fill: bool, windowed: bool, video: int):
    """화면 설정 적용: option.ini(비디오 모드), cnc-ddraw(ddraw.dll·ddraw.ini, 원래 것은 launcher-backup)."""
    game = Path(game)
    if not game.is_file():
        raise SamchunError("게임 파일(3kd2.exe)을 찾을 수 없습니다. 설치 경로를 다시 지정하세요.")
    if running(game):
        raise SamchunError("게임을 종료한 뒤 설정하세요.")
    save_video(game, video)
    g = graphics_dir()
    d = game.parent
    _backup(d, "ddraw.dll")
    _backup(d, "ddraw.ini")
    backup = d / "launcher-backup"
    if not (d / "ddraw.ini").exists() and not (backup / "ddraw.ini").exists():
        (backup / "ini-was-absent").write_text("")
    shutil.copyfile(g / "ddraw.dll", d / "ddraw.dll")
    ini = d / "ddraw.ini"
    if not ini.exists():
        shutil.copyfile(g / "ddraw.ini", ini)
    configure_display(ini, resolution, fill, windowed)


def restore_graphics(game):
    """[Launcher '기존 그래픽 DLL / 설정 복원']"""
    game = Path(game)
    d, backup = game.parent, game.parent / "launcher-backup"
    if running(game):
        raise SamchunError("게임을 종료한 뒤 복원하세요.")
    if not (backup / "ddraw.dll").exists():
        raise SamchunError("복원할 백업이 없습니다.")
    shutil.copyfile(backup / "ddraw.dll", d / "ddraw.dll")
    if (backup / "ddraw.ini").exists():
        shutil.copyfile(backup / "ddraw.ini", d / "ddraw.ini")
    elif (backup / "ini-was-absent").exists():
        (d / "ddraw.ini").unlink(missing_ok=True)


# ── dgVoodoo (Direct3D·Voodoo 비디오 모드) ───────────────
def dgvoodoo_dir() -> Path:
    return samchun_dir() / "dgvoodoo" / DGVOODOO_VERSION


def dgvoodoo_ready(folder=None) -> bool:
    d = Path(folder) if folder else dgvoodoo_dir()
    try:
        return all(hashlib.sha256((d / n).read_bytes()).hexdigest() == h for n, (_, h) in DGVOODOO_FILES.items())
    except OSError:
        return False


def ensure_dgvoodoo(progress=None, cancel=None, url=None) -> Path:
    """dgVoodoo DLL 이 없으면 공식 압축 파일을 받아 꺼낸다. 압축 파일·DLL 모두 SHA-256 이 맞아야 쓴다."""
    import zipfile
    d = dgvoodoo_dir()
    if dgvoodoo_ready(d):
        return d
    from arena_core.net import DownloadError, download
    d.mkdir(parents=True, exist_ok=True)
    archive = d / "dgVoodoo.zip"
    if progress:
        progress(0, 0, f"Direct3D·Voodoo 구성 요소(dgVoodoo {DGVOODOO_VERSION}) 받는 중…")
    try:
        download(url or DGVOODOO_URL, archive, progress, cancel, expected_size=DGVOODOO_SIZE,
                 sha256=DGVOODOO_ZIP_SHA256, expect_zip=True)
    except DownloadError as exc:
        raise SamchunError(f"Direct3D·Voodoo 구성 요소(dgVoodoo)를 받지 못했습니다: {exc}\n"
                           "인터넷 연결을 확인하거나 비디오 모드를 '자동 감지'·'Software' 로 바꿔 주세요.") from None
    try:
        with zipfile.ZipFile(archive) as z:
            for name, (member, digest) in DGVOODOO_FILES.items():
                data = z.read(member)
                if hashlib.sha256(data).hexdigest() != digest:
                    raise SamchunError(f"dgVoodoo 파일 검증 실패: {name}")
                tmp = d / (name + ".tmp")
                tmp.write_bytes(data)
                os.replace(tmp, d / name)
    except (KeyError, zipfile.BadZipFile) as exc:
        raise SamchunError(f"dgVoodoo 압축 파일이 올바르지 않습니다: {exc}") from None
    finally:
        archive.unlink(missing_ok=True)
    return d


def hardware_video_source() -> Path:
    """리플레이 엔진(hardware_video.prepare)이 dgVoodoo DLL 을 찾는 곳."""
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "hardware-video"
    return ASSETS / "dgvoodoo"


def provide_dgvoodoo(target=None) -> bool:
    """받아 둔 dgVoodoo DLL 을 리플레이 엔진이 찾는 곳에 놓는다 (엔진 프로세스가 시작할 때)."""
    if not dgvoodoo_ready():
        return False
    target = Path(target) if target else hardware_video_source()
    target.mkdir(parents=True, exist_ok=True)
    for name in DGVOODOO_FILES:
        shutil.copyfile(dgvoodoo_dir() / name, target / name)
    return True


# ── 리플레이 엔진 [ReplayEngine · ReplayWindow.ResolveOriginal] ─
def resolve_original(configured) -> Path:
    selected = Path(configured).resolve()
    d = selected.parent
    for c in (selected, d / "3kd2.exe", d / "launcher-backup" / "3kd2.exe",
              d / "launcher-backup" / "replay-original-1.20g.exe"):
        if c.is_file() and file_hash(c) == GAME_HASH:
            return c
    actual = file_hash(selected) if selected.is_file() else "파일 없음"
    raise SamchunError(f"게임 경로: {selected}\nSHA-256: {actual}\n\n이 기록과 호환되는 원본 1.20g를 게임 폴더 및 "
                       "launcher-backup에서 찾지 못했습니다. 경로 오류와 버전 차이는 별개입니다. 원본 3kd2.exe를 선택해 주세요. "
                       "지원하지 않는 버전에 패치를 적용하지 않습니다.")


def new_work() -> Path:
    return samchun_dir() / "replay" / "sessions" / uuid.uuid4().hex


def is_new_format(file) -> bool:
    with open(file, "rb") as f:
        return f.read(2) == b"PK"


def self_command() -> list[str]:
    """통합런처 자신을 실행하는 명령 (exe 면 exe, 개발 중이면 python arena.py)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "arena.py")]


def _engine(args: list, cwd=None, wait=None, extra_env=None):
    env = {k: v for k, v in os.environ.items() if k.upper() != "RENDER3D"}   # 게임이 option.ini 를 따르게
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env.update(extra_env or {})
    cmd = [*self_command(), "--samchun-replay", *[str(a) for a in args]]
    flags = 0x08000000 if os.name == "nt" else 0                         # CREATE_NO_WINDOW
    p = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None, env=env, creationflags=flags)
    if wait is None:
        return p
    try:
        p.wait(wait)
    except subprocess.TimeoutExpired:
        p.kill()
        raise SamchunError("리플레이 작업 시간이 초과됐습니다.") from None
    return p


def _work_error(work: Path) -> str:
    log = work / "error.log"
    return log.read_text(encoding="utf-8", errors="replace") if log.is_file() else str(log)


def validate_replay(file):
    work = new_work()
    p = _engine(["validate", "--file", file, "--work", work], wait=30)
    if p.returncode:
        raise SamchunError("손상되거나 호환되지 않는 리플레이입니다.\n" + _work_error(work))


def bundle_replay(game, file):
    """옛 형식 리플레이에 지도를 넣는다 (다른 PC 에서도 재생되게). 이미 지도 포함이면 그대로."""
    if not is_new_format(file):
        return
    work = new_work()
    p = _engine(["bundle", "--game", Path(game).resolve(), "--file", file, "--work", work, "--no-dialog"], wait=120)
    if p.returncode:
        raise SamchunError("이전 리플레이에 지도를 포함하지 못했습니다. 같은 지도 파일이 있는 PC에서 한 번 재생하거나 "
                           "영구 저장해 주세요.\n" + _work_error(work))


def start(game, file=None, server_ip=None, env=None):
    """[ReplayEngine.StartPrepared] file=None 이면 게임 실행(경기 자동 기록), 있으면 그 리플레이 재생. (Popen, 작업 폴더)"""
    selected = Path(game).resolve()
    d = selected.parent
    original = resolve_original(selected)
    baseline = d / "3kd2-replay-base.exe"
    build_game_patch(original, baseline)
    if file is not None:
        bundle_replay(game, file)
    work = new_work()
    args = (["record"] if file is None else ["play", "--file", file]) + \
        ["--game", original, "--baseline", baseline, "--work", work]
    if file is None and server_ip:
        args += ["--network-helper", self_command()[0], "--server-ip", server_ip]
    return _engine(args, cwd=d, extra_env=env), work


def run_replay_engine(argv: list[str]) -> int:
    """통합런처 exe `--samchun-replay <인수>` = 원래 samchun-replay-engine.exe. 원본 코드를 그대로 실행한다."""
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    try:
        provide_dgvoodoo()                    # Direct3D·Voodoo 모드용 (받아 둔 경우에만)
    except OSError:
        pass
    sys.argv = ["samchun-replay-engine", *argv]
    import replay_engine  # noqa: E402 — samchun_core/tools (원본 그대로)
    return int(replay_engine.main() or 0)


def run_network_helper(file, ip) -> int:
    """`--patch-replay-network <파일> <IP>` [Launcher.Main] — 리플레이 엔진이 기록용 실행 파일에 서버 주소를 넣을 때 부른다."""
    try:
        compat_patch(file, ip)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(exc)
        return 1


# ── 에디터 [EditorLaunch · EditorUpgrade] ────────────────
EDITOR_SOURCE_HASH = "FAA9BF7F9EE7BE3CB79FC92515233A279DD1DEA14F469C9EC5F8E5CF0E46F342"
EDITOR_RESULT_HASH = "58D8D5399AB47BFB4D42B30C16642ED6E415CBC359025C75FD164E6131A5417D"
EDITOR_CODE_HASH = "DEBACAD1D9EACDA7FF3F8784929868716A4D8DA4750B7D24F44CAFF38652E09F"
EDITOR_ARRAY = (
    0x22785, 0x2278b, 0x22796, 0x227a1, 0x227a8, 0x227af, 0x227b9, 0x227f6, 0x22801, 0x22807,
    0x2280f, 0x22818, 0x2281f, 0x22825, 0x22832, 0x22838, 0x22840, 0x22849, 0x22850, 0x22856,
    0x22862, 0x22869, 0x22870, 0x2288a, 0x22891, 0x228a7, 0x228af, 0x228b8, 0x228df, 0x228e7,
    0x228f0, 0x228fc, 0x22904, 0x2290d, 0x22913, 0x2291c, 0x22924, 0x2292a, 0x2293e, 0x22944,
    0x2294b, 0x22951, 0x2295a, 0x22960, 0x2297e, 0x22985, 0x22995, 0x2299e, 0x229aa, 0x229b1,
    0x229ba, 0x229c6, 0x229cd, 0x229d9, 0x229e7, 0x229ee, 0x229fa, 0x22a08, 0x22a0e, 0x22a1c,
    0x22a28, 0x22a31, 0x22a37, 0x22a3d, 0x22a45, 0x22a50, 0x22a58, 0x22a5f, 0x22a6e, 0x22a76,
    0x22a7d, 0x22a8b, 0x22a92, 0x22a98, 0x22a9f, 0x22aaa, 0x22ab1, 0x22add, 0x22ae8, 0x22af0,
    0x22af7, 0x22b06, 0x22b0e, 0x22b15, 0x22b4e, 0x22b56, 0x22b5e, 0x22b66, 0x22b7b, 0x22b83,
    0x22b8a, 0x22b9d, 0x22ba5, 0x22bac)


def editor_upgrade(source: bytes) -> bytes:
    if sha(source) != EDITOR_SOURCE_HASH:
        raise SamchunError("에디터 변환 원본 검증 실패")
    with gzip.open(ASSETS / "editor-upgrade.bin", "rb") as z:
        if z.read(5) != b"EDUP1":
            raise SamchunError("에디터 변환 형식 오류")
        size = struct.unpack("<i", z.read(4))[0]
        if size != 5414912 or len(source) < size:
            raise SamchunError("에디터 변환 크기 오류")
        delta = bytearray(z.read(size))
        if len(delta) != size or z.read(1):
            raise SamchunError("에디터 변환 데이터 손상")
    for i in range(size):
        delta[i] ^= source[i]
    if sha(bytes(delta)) != EDITOR_RESULT_HASH:
        raise SamchunError("에디터 변환 결과 검증 실패")
    return bytes(delta)


def editor_compatible(data: bytes) -> bool:
    if sha(data) == EDITOR_SOURCE_HASH:
        return True
    try:
        if len(data) < 0x2C4000 or u16(data, 0) != 0x5A4D:
            return False
        pe = i32(data, 0x3C)
        if pe < 0 or pe > len(data) - 256 or struct.unpack_from("<I", data, pe)[0] != 0x4550 or u16(data, pe + 4) != 0x14C:
            return False
        optional = pe + 24
        if u16(data, optional) != 0x10B or struct.unpack_from("<I", data, optional + 28)[0] != 0x400000:
            return False
        sections = optional + u16(data, pe + 20)
        if u16(data, pe + 6) < 4:
            return False
        rvas, raws = (0x1000, 0x277000, 0x29E000, 0x596000), (0x1000, 0x277000, 0x29E000, 0x2C4000)
        for i in range(4):
            if i32(data, sections + i * 40 + 12) != rvas[i] or i32(data, sections + i * 40 + 20) != raws[i]:
                return False
        return sha(data[0x1000:0x1000 + 0x2C3000]) == EDITOR_CODE_HASH
    except (struct.error, IndexError):
        return False


def _edit(data: bytearray, offset: int, expected: bytes, replacement: bytes):
    if bytes(data[offset:offset + len(expected)]) != expected:
        raise SamchunError("에디터 패치 위치 검증에 실패했습니다.")
    data[offset:offset + len(replacement)] = replacement


def screen_size() -> tuple[int, int]:
    """모든 모니터 중 가장 큰 가로·세로 + 64 (최소 800×600) [EditorLaunch.Build Screen.AllScreens]."""
    w, h = 800, 600
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        sizes = []
        proc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                  wintypes.LPARAM)

        def cb(_m, _d, r, _l):
            sizes.append((r.contents.right - r.contents.left, r.contents.bottom - r.contents.top))
            return 1
        ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(cb), 0)
        for sw, sh in sizes:
            w, h = max(w, sw + 64), max(h, sh + 64)
    return w, h


def system_ddraw() -> str:
    if os.name != "nt":
        return r"C:\Windows\SysWOW64\ddraw.dll"
    for d in (os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "SysWOW64"),
              os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")):
        p = os.path.join(d, "ddraw.dll")
        if os.path.isfile(p):
            return p
    raise SamchunError("Windows DirectDraw 파일을 찾을 수 없습니다.")


def build_editor(original, screens=None, ddraw=None, encoding=None) -> Path:
    """에디터 실행 파일: 알려진 원본이면 개선판으로 바꾸고(EditorUpgrade) 최대화·큰 화면·큰 지도 패치를 넣어
    3kd2Edit-modern.exe 로 만든다. 모르는 버전이면 원본 그대로 (실행은 막지 않음)."""
    original = Path(original)
    data = original.read_bytes()
    if sha(data) == EDITOR_SOURCE_HASH:
        data = editor_upgrade(data)
    if not editor_compatible(data):
        return original
    data = bytearray(data)
    width, height = screens or screen_size()
    if width > 8192 or height > 8192:
        return original
    ddraw = ddraw or system_ddraw()
    enc = encoding or ("mbcs" if os.name == "nt" else "cp949")
    name = (ddraw + "\0").encode(enc)
    if name.decode(enc) != ddraw + "\0":
        raise SamchunError("Windows DirectDraw 경로를 변환할 수 없습니다.")
    if len(name) > 256:
        raise SamchunError("Windows DirectDraw 경로가 너무 깁니다.")
    _edit(data, 0x276D00, bytes(len(name)), name)
    _edit(data, 0x2C400C, struct.pack("<i", 0x597CCC), struct.pack("<i", 0x276D00))
    _edit(data, 0x1BD9F, bytes([0x81, 0x7D, 0x0C, 0x20, 0x03]), bytes([0xE9, 0x4F, 0, 0, 0]))
    _edit(data, 0x1C80F, bytes([0x75, 0x20]), bytes([0xEB, 0x20]))
    _edit(data, 0x3F9D8, bytes([0x74, 0x0F]), bytes([0x90, 0x90]))
    for o in (0xA44DD, 0xA450B, 0xA4539):
        _edit(data, o, struct.pack("<i", 800), struct.pack("<i", width))
    for o in (0xA44E3, 0xA4511, 0xA453F):
        _edit(data, o, struct.pack("<i", 600), struct.pack("<i", height))
    _edit(data, 0x2277A, struct.pack("<i", 0x104C), struct.pack("<i", 0x4004C))
    for o in EDITOR_ARRAY:
        disp = i32(data, o)
        if disp > -0x1000 or disp < -0x104C:
            raise SamchunError("에디터 지도 배열 검증 실패")
        _edit(data, o, struct.pack("<i", disp), struct.pack("<i", disp - 0x3F000))
    layout = bytearray([0x9C, 0x60, 0x8B, 0x91, 0x34, 0x01, 0, 0, 0x85, 0xD2, 0x74, 0x17, 0x8B, 0x45, 0x0C, 0x2D, 0x40,
                        0x01, 0, 0, 0x3D, 0x3A, 0x02, 0, 0, 0x7D, 0x05, 0xB8, 0x3A, 0x02, 0, 0, 0x89, 0x42, 0x04, 0x61,
                        0x9D, 0xE9, 0, 0, 0, 0])
    struct.pack_into("<i", layout, 38, 0x64DFEE - (0x676C40 + len(layout)))
    _edit(data, 0x276C40, bytes(len(layout)), bytes(layout))
    call = bytes([0xE8]) + struct.pack("<i", 0x676C40 - 0x41BE07)
    _edit(data, 0x1BE02, bytes([0xE8, 0xE7, 0x21, 0x23, 0]), call)
    output = original.with_name("3kd2Edit-modern.exe")
    if _process_running("3kd2Edit-modern"):
        raise SamchunError("호환 에디터가 실행 중입니다. 기존 에디터를 종료한 뒤 다시 실행하세요.")
    output.write_bytes(bytes(data))
    return output


def _process_running(stem: str) -> bool:
    try:
        import psutil
    except ImportError:
        return False
    for p in psutil.process_iter(["name"]):
        if os.path.splitext(p.info["name"] or "")[0].lower() == stem.lower():
            return True
    return False


def start_editor(game) -> Path:
    """[EditorLaunch.Prepare] 필요한 파일 확인 → 에디터 패치 → 16비트 색상 호환(이 프로세스에만) + 최대화로 실행."""
    game = Path(game).resolve()
    if not game.is_file():
        raise SamchunError(f"게임 파일을 찾을 수 없습니다.\n{game}")
    d = game.parent
    for name in ("3kd2Edit.exe", "3kd2edit.DBX", "RES.PAK", "PALETTE.PAK"):
        if not (d / name).is_file():
            raise SamchunError(f"에디터 실행에 필요한 {name} 파일이 없습니다. 원본 게임 폴더에 해당 파일을 넣어 주세요.")
    editor = build_editor(d / "3kd2Edit.exe")
    env = dict(os.environ)
    layers = [x for x in env.get("__COMPAT_LAYER", "").split()
              if x.upper() not in ("8BITCOLOR", "16BITCOLOR", "32BITCOLOR")]
    env["__COMPAT_LAYER"] = " ".join(layers + ["16BITCOLOR"])
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    kw = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 3                                               # SW_MAXIMIZE
        kw["startupinfo"] = si
    subprocess.Popen([str(editor)], cwd=str(d), env=env, **kw)
    return editor
