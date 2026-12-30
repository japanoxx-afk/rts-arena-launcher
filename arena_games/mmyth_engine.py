"""천년의신화 런처(C#) 기능을 통합런처(Python)로 옮긴 것.

원본: arena_games/mmyth_core/src/*.cs (japanoxx-afk/1000year — tools/sync_mmyth.py 가 복사, UPSTREAM.json "ported" =
이식 기준 해시). C# 은 통합런처 프로세스에서 돌릴 수 없어 같은 동작을 Python 으로 옮겼다 (실행 파일 패치는 레시피의
SHA-256 으로 바이트 단위 확인). 함수 옆 [파일.cs 메서드] = 원본 위치.

- 게임 준비 [Core.Prepare]: 원본 MMyth.exe(V1.070KR) + 레시피(compat/*.json) → MMyth.<모드>.exe, cnc-ddraw(ddraw.dll·ddraw.ini).
- 게임 엔진 MythReplay.dll (mmyth_core/native, 빌드 때 MSVC 로 컴파일): 리플레이 기록·재생, 단축키, 영웅 초상화,
  마우스 가두기, 전장 음악 음량, 인터넷 대전(HQnet 주소·입력 칸·DirectPlay 중계).
- **엔진을 넣는 방법만 원본과 다르다.** 원본 [ReplayProcess.Inject] 은 OpenProcess·WriteProcessMemory·CreateRemoteThread 로
  남의 프로세스에 DLL 을 넣는다 (x86 런처 필요, 백신이 가장 먼저 의심하는 동작). 통합런처는 게임 폴더의 wsock32.dll
  (arena_games/mmyth_loader — 게임이 원래 불러오는 DLL, Winsock 은 그대로 넘김)이 게임 프로세스 안에서 같은 때에
  LoadLibraryW(엔진) 을 부른다. 엔진·실행 파일은 원본과 같으므로 리플레이·멀티 호환은 그대로다.
- 리플레이 [ReplayArchive / Replays]: .mythreplay 읽기·만들기·검사, 세션(%LOCALAPPDATA%\\1000year\\R\\<id>) → 보관함
  (%LOCALAPPDATA%\\1000year\\Replays — 원본 런처와 같은 곳이라 서로의 기록이 보인다).
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from arena_core import procs

CORE = Path(__file__).resolve().parent / "mmyth_core"
COMPAT = CORE / "compat"
GAME_HASH = "1b70b78e"                 # 원본 V1.070KR MMyth.exe SHA-256 앞자리 (전체 값은 레시피 SourceSHA256)
ONLINE_HOST, ONLINE_FALLBACK_IP, ONLINE_PORT, RELAY_PORT = "akansas.synology.me", "112.159.73.235", 6114, 6116  # [Core]
# [Launcher mode.Items / ModeOrder] 화면 번호 순서 = 원본 런처의 목록 순서
MODES = [(0, "640 × 480 · 원본 해상도"), (4, "800 × 600 · 내부 해상도"), (1, "1024 × 768 · 화면 확대 (기존 시야)"),
         (2, "1024 × 768 · 내부 해상도 (넓은 전장)"), (3, "1280 × 720 · 16:9 내부 해상도")]
DEFAULT_MODE = 3                       # [Settings.Mode]
# [scripts/build.ps1 /resource] 레시피 리소스 이름 → 파일
RECIPES = {
    "Myth.PortableRecipe": "portable.json", "Myth.HDRecipe": "hd.json", "Myth.WideRecipe": "wide.json",
    "Myth.SvgaRecipe": "svga.json", "Myth.MapEditorRecipe": "mapeditor.json",
    "Myth.LegacyPortable071": "replay-portable-0.7.1.json", "Myth.LegacyHD071": "replay-hd-0.7.1.json",
    "Myth.LegacyWide071": "replay-wide-0.7.1.json", "Myth.LegacySvga071": "replay-svga-0.7.1.json",
    "Myth.LegacyWide060": "replay-wide-0.6.0.json", "Myth.LegacyPortable0611": "replay-portable-0.6.11.json",
    "Myth.LegacyHD0612": "replay-hd-0.6.12.json", "Myth.LegacyWide0612": "replay-wide-0.6.12.json",
    "Myth.LegacyHD075": "replay-hd-0.7.5.json", "Myth.LegacyWide075": "replay-wide-0.7.5.json",
    "Myth.LegacySvga075": "replay-svga-0.7.5.json",
    "Myth.LegacyHD075H": "replay-hd-0.7.5-hud.json", "Myth.LegacyWide075H": "replay-wide-0.7.5-hud.json",
    "Myth.LegacySvga075H": "replay-svga-0.7.5-hud.json",
}
# [Core.Prepare] 예전 버전으로 기록한 리플레이의 실행 파일 (모드 조건, PatchSHA256) → 레시피
LEGACY = [
    (lambda m: m == 3, "2add14efd120cdfacfc6318e4107d4ad496a352f787311b9c0b9b15082438606", "Myth.LegacyWide060"),
    (lambda m: m < 2, "76d5ea1ea26702d8fd1edba1c9bbcaf7433e5e736118e1faf23d3480f787d8c2", "Myth.LegacyPortable0611"),
    (lambda m: m == 2, "f0ff328ae4ef632b2e7a70667d3db12890b4ad93c4ff9129437c21708d7d86e2", "Myth.LegacyHD0612"),
    (lambda m: m == 3, "f94aecb3d084c44d779b98be054be365148c55321044d36c5321730e0d09093f", "Myth.LegacyWide0612"),
    (lambda m: m < 2, "9b7d189c0276cddc245c09457ef10a2937ebab52ed6d1bdac0dc7f14049e9333", "Myth.LegacyPortable071"),
    (lambda m: m == 2, "cf95f4f6cc2fb3ad8eb076595ec794d8f10bc68afc7820ed4da6719313d1df82", "Myth.LegacyHD071"),
    (lambda m: m == 3, "665354faa4c1cc372a50e93b4fd15dfbf39d91bcbfa775a4f953c14212111127", "Myth.LegacyWide071"),
    (lambda m: m == 4, "029f0238c4603b7ed7f62105ea572a9117b4e7334fb4793270220fdbf416d833", "Myth.LegacySvga071"),
    (lambda m: m == 2, "3e020d685ef9fe22e724ccd238ac051a665867392a6513cf57bd31390a44e822", "Myth.LegacyHD075"),
    (lambda m: m == 3, "2f898794d57e04414dc86cf74cc8535fbdb0f4208b13b25a25dede11216d9be5", "Myth.LegacyWide075"),
    (lambda m: m == 4, "e2b3fe3944b22bdef4dcf158ae018f39fa61929a309c1e4769510de5ba232c9e", "Myth.LegacySvga075"),
    (lambda m: m == 2, "977202bd585e2c63a0e12fa604020c839483b806907754bd5e3b1c072d5313ea", "Myth.LegacyHD075H"),
    (lambda m: m == 3, "4381615af2246ff1f621b66df864bd9499177a0e91e31abae9ceea68af15fc3c", "Myth.LegacyWide075H"),
    (lambda m: m == 4, "4002aa90471a0590138a5770eb77bf3d47c62aacec515fca629019e9580725a9", "Myth.LegacySvga075H"),
]
LOADER_NAME, LOADER_ORIGINAL, LOADER_MARK = "wsock32.dll", "wsock32_org.dll", b"RTS-Arena mmyth loader"


class MythError(Exception):
    """사용자에게 그대로 보여 줄 오류 (원본 런처의 IOException·InvalidDataException 메시지)."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(path) -> str:                                                    # [Core.Hash]
    return sha(Path(path).read_bytes())


def upstream() -> dict:
    try:
        return json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def launcher_version() -> str:
    return str(upstream().get("launcher_version", ""))


def user_home() -> Path:                                                       # [Core.UserHome]
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "1000year"


def log(text: str):                                                            # [Core.Log]
    try:
        user_home().mkdir(parents=True, exist_ok=True)
        with open(user_home() / "launcher.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S") + " [RTS-Arena] " + text + "\n")
    except OSError:
        pass


def bundled(*parts) -> Path:
    """빌드 때 만든 파일 (엔진·불러오기 DLL): exe 안에서는 _MEIPASS, 개발 중에는 arena_games/."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)).joinpath(*parts)


# ── 단축키 [Hotkeys] ─────────────────────────────────────────────────────────
def _keys() -> list:
    keys = list(range(0x41, 0x5b)) + list(range(0x30, 0x3a)) + list(range(0x70, 0x7c)) + list(range(0x60, 0x6a))
    return keys + [0x09, 0x20, 0x08, 0x2d, 0x2e, 0x24, 0x23, 0x21, 0x22, 0xba, 0xbb, 0xbc, 0xbd, 0xbe, 0xbf, 0xc0,
                   0xdb, 0xdc, 0xdd, 0xde]


KEYS = _keys()
_KEY_NAMES = {0x09: "Tab", 0x20: "Space", 0x08: "Backspace", 0x2d: "Insert", 0x2e: "Delete", 0x24: "Home",
              0x23: "End", 0x21: "Page Up", 0x22: "Page Down", 0xba: ";", 0xbb: "=", 0xbc: ",", 0xbd: "-", 0xbe: ".",
              0xbf: "/", 0xc0: "`", 0xdb: "[", 0xdc: "\\", 0xdd: "]", 0xde: "'"}


def key_name(key: int) -> str:
    if 0x41 <= key <= 0x5a or 0x30 <= key <= 0x39:
        return chr(key)
    if 0x70 <= key <= 0x7b:
        return f"F{key - 0x6f}"
    if 0x60 <= key <= 0x69:
        return f"숫자패드 {key - 0x60}"
    return _KEY_NAMES.get(key, f"0x{key:02X}")


def hotkey_functions() -> list:                                                # [HotkeyDialog.Functions]
    out = [(f"부대 {i % 10} (Ctrl+지정 / 선택)", 0x30 + i % 10) for i in range(1, 11)]
    out += [(f"명령 버튼 {i}", 0x6f + i) for i in range(1, 9)]
    out += [("쉬는 일꾼 전체 선택", 0xbe), ("군사 유닛 전체 선택", 0xc0), ("영웅 전체 선택", 0x09)]
    return out + [(f"명령·생산 버튼 단축키 {chr(k)}", k) for k in range(0x41, 0x5b)]


def parse_hotkeys(text) -> list:
    """"원래키=새키,…" (16진) → [(원래, 새)]. 형식이 틀리면 MythError."""
    result = []
    if not text or not str(text).strip():
        return result
    for item in str(text).split(","):
        pair = item.split("=")
        try:
            if len(pair) != 2:
                raise ValueError
            original, pressed = int(pair[0].strip(), 16), int(pair[1].strip(), 16)
        except ValueError:
            raise MythError("단축키 설정 형식이 올바르지 않습니다.") from None
        if original not in KEYS or pressed not in KEYS:
            raise MythError("지원하지 않는 단축키입니다: " + item)
        if original == pressed:
            continue
        if any(r[0] == original for r in result):
            raise MythError(key_name(original) + " 기능이 두 번 지정되었습니다.")
        if any(r[1] == pressed for r in result):
            raise MythError(key_name(pressed) + " 키가 두 기능에 지정되었습니다.")
        result.append((original, pressed))
    return result


def format_hotkeys(bindings) -> str:
    return ",".join(f"{a:02X}={b:02X}" for a, b in bindings if a != b)


def engine_keymap(text) -> str:
    """엔진 형식: 누르는키:게임키, 게임키 00 = 그 키를 끔."""
    bindings = parse_hotkeys(text)
    keymap = {pressed: original for original, pressed in bindings}
    for original, _ in bindings:
        keymap.setdefault(original, 0)
    return ",".join(f"{k:02X}:{keymap[k]:02X}" for k in sorted(keymap))


# ── 전장 음악 음량 [Core.SaveMusicVolume] ────────────────────────────────────
def music_volume_file() -> Path:
    return user_home() / "music-volume.txt"


def save_music_volume(volume: int):
    """엔진이 이 파일을 계속 읽는다 → 실행 중인 게임·리플레이에도 바로 적용."""
    user_home().mkdir(parents=True, exist_ok=True)
    target = music_volume_file()
    temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(str(max(0, min(100, int(volume)))), encoding="ascii")
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


# ── 실행 파일 준비 [Core.Patch / Prepare / PrepareEditor / RestoreGraphics] ──
def recipe(name: str) -> dict:
    try:
        return json.loads((COMPAT / RECIPES[name]).read_text(encoding="utf-8-sig"))
    except (OSError, KeyError, ValueError):
        raise MythError("구성 파일 누락: " + name) from None


def patch(source: bytes, r: dict) -> bytes:
    if sha(source) != r["SourceSHA256"]:
        raise MythError("지원하지 않는 게임 실행 파일입니다. V1.070KR 원본 MMyth.exe가 필요합니다.")
    result = bytearray(source)
    for e in r.get("Edits") or []:
        before, after, at = bytes.fromhex(e["Before"]), bytes.fromhex(e["After"]), int(e["Offset"])
        if len(before) != len(after) or at < 0 or at > len(result) - len(before) or result[at:at + len(before)] != before:
            raise MythError("패치 원본 바이트 검증 실패: " + str(e.get("Note")))
        result[at:at + len(after)] = after
    if r.get("AppendHex"):
        result += bytes.fromhex(r["AppendHex"])
    if sha(bytes(result)) != r["OutputSHA256"]:
        raise MythError("패치 결과 검증 실패")
    return bytes(result)


# 통합런처 설정 'HUD 배치' = 원래 배치(오른쪽 아래): 1000year 8a31d12 직전 실행본 = 0.7.5 레시피 (게임 규칙은 같아 멀티·리플레이 호환).
CLASSIC_HUD = {2: "Myth.LegacyHD075", 3: "Myth.LegacyWide075", 4: "Myth.LegacySvga075"}


def recipe_name(mode: int, replay_patch_hash=None, classic_hud=False) -> str:
    name = {4: "Myth.SvgaRecipe", 3: "Myth.WideRecipe", 2: "Myth.HDRecipe"}.get(mode, "Myth.PortableRecipe")
    if classic_hud and replay_patch_hash is None:
        name = CLASSIC_HUD.get(mode, name)
    for fits, digest, legacy in LEGACY:
        if replay_patch_hash == digest and fits(mode):
            name = legacy
    return name


# 같은 게임 규칙(시뮬레이션)의 실행본 묶음 — 화면 크기·HUD 만 다르다. 0.6.12 부터 원본·내부 해상도 모두 같은 집결지·채집·생성 규칙이고
# 다른 해상도로 기록한 리플레이도 끝까지 같은 상태로 재생된다 (1000year analysis/SYNC.md — 실제 게임 6,880프레임 확인,
# 재생 때 미니맵 기준점은 각 실행본이 다시 잡음). 그래서 리플레이는 보는 사람이 고른 해상도로 재생한다 (2026-12-06 사용자 지시).
# 키 = 모드(0·1 은 같은 원본 실행본, 화면 배율만 다름). 0.6.11 이전 원본·0.6.0 넓은 화면은 규칙이 달라 기록 그대로만.
RULE_SETS = [
    {"current": {1: "Myth.PortableRecipe", 2: "Myth.HDRecipe", 3: "Myth.WideRecipe", 4: "Myth.SvgaRecipe"},
     "classic": dict(CLASSIC_HUD),
     "members": ("Myth.PortableRecipe", "Myth.HDRecipe", "Myth.WideRecipe", "Myth.SvgaRecipe",
                 "Myth.LegacyHD075", "Myth.LegacyWide075", "Myth.LegacySvga075",
                 "Myth.LegacyHD075H", "Myth.LegacyWide075H", "Myth.LegacySvga075H")},
    {"current": {1: "Myth.LegacyPortable071", 2: "Myth.LegacyHD071", 3: "Myth.LegacyWide071", 4: "Myth.LegacySvga071"},
     "members": ("Myth.LegacyPortable071", "Myth.LegacyHD071", "Myth.LegacyWide071", "Myth.LegacySvga071")},
    {"current": {2: "Myth.LegacyHD0612", 3: "Myth.LegacyWide0612"},
     "members": ("Myth.LegacyHD0612", "Myth.LegacyWide0612")},
]


def replay_view(recorded_mode: int, patch_hash: str, view_mode=None, classic_hud=False) -> tuple:
    """리플레이를 어느 화면 모드·레시피로 재생할지 → (모드, 레시피 이름).
    기록 실행본과 같은 규칙 묶음에 보는 사람의 모드가 있으면 그 모드로, 아니면 기록 그대로."""
    recorded = (recorded_mode, recipe_name(recorded_mode, patch_hash))
    if view_mode is None or view_mode == recorded_mode:
        return recorded
    for rules in RULE_SETS:
        if not any(recipe(n)["OutputSHA256"] == patch_hash for n in rules["members"]):
            continue
        name = rules["current"].get(1 if view_mode in (0, 1) else view_mode)
        if classic_hud and "classic" in rules:
            name = rules["classic"].get(view_mode, name)
        return (view_mode, name) if name else recorded
    return recorded


def target_name(mode: int) -> str:
    return {4: "MMyth.SVGA.exe", 3: "MMyth.Wide.exe", 2: "MMyth.HD.exe"}.get(mode, "MMyth.Portable.exe")


def game_folder(directory) -> tuple:
    directory = Path(directory).resolve()
    source = directory / "MMyth.exe"
    if not source.is_file() or not (directory / "tile").is_dir():
        raise MythError("MMyth.exe와 tile 폴더가 있는 게임 폴더를 선택하세요.")
    return directory, source


def _replace(target: Path, data: bytes):
    partial = target.with_name(target.name + ".partial")
    partial.write_bytes(data)
    os.replace(partial, target)


def ddraw_ini(mode: int, fullscreen: bool, stretch: bool, single_cpu: bool) -> str:
    width = {4: 800, 3: 1280, 0: 640}.get(mode, 1024)
    height = {4: 600, 3: 720, 0: 480}.get(mode, 768)
    low = lambda b: str(bool(b)).lower()  # noqa: E731
    return ("[ddraw]\r\nwidth=%d\r\nheight=%d\r\nwindowed=true\r\nfullscreen=%s\r\nmaintas=%s\r\nboxing=false\r\n"
            "adjmouse=true\r\nrenderer=auto\r\nmaxfps=60\r\nvsync=false\r\nsinglecpu=%s\r\n"
            % (width, height, low(fullscreen), low(not stretch), low(single_cpu)))


def _backup_graphics(file: Path):
    original, absent = Path(str(file) + ".1000year-original"), Path(str(file) + ".1000year-absent")
    if original.exists() or absent.exists():
        return
    if file.exists():
        original.write_bytes(file.read_bytes())
    else:
        absent.write_text("")


def prepare(directory, mode: int, fullscreen: bool, replay_patch_hash=None, stretch=False, single_cpu=False,
            classic_hud=False, recipe_override=None) -> Path:
    """원본 MMyth.exe 로 그 화면 모드의 실행 파일을 만들고 cnc-ddraw 를 놓는다. 돌려주는 값 = 실행 파일."""
    if mode < 0 or mode > 4:
        raise MythError("지원하지 않는 해상도 설정입니다.")
    directory, source = game_folder(directory)
    name = recipe_override or recipe_name(mode, replay_patch_hash, classic_hud)
    patched = patch(source.read_bytes(), recipe(name))
    target = directory / target_name(mode)
    try:
        _replace(target, patched)
        dll, ini = directory / "ddraw.dll", directory / "ddraw.ini"
        _backup_graphics(dll)
        _backup_graphics(ini)
        dll.write_bytes((CORE / "third-party" / "ddraw.dll").read_bytes())
        ini.write_bytes(ddraw_ini(mode, fullscreen, stretch, single_cpu).encode("ascii"))
        Path(str(dll) + ".1000year-managed").write_text(file_hash(dll))
        Path(str(ini) + ".1000year-managed").write_text(file_hash(ini))
    except OSError as exc:
        raise MythError(f"게임 폴더에 파일을 쓸 수 없습니다: {exc}") from None
    log(f"Prepared mode={mode} stretch={stretch} exe={target} SHA256={sha(patched)}")
    return target


def prepare_editor(directory) -> Path:
    """맵 에디터 = 사용자의 원본 MMyth.exe + 해시 고정 레시피 (실행 파일을 배포하지 않는다)."""
    directory, source = game_folder(directory)
    r = recipe("Myth.MapEditorRecipe")
    target = directory / "MapEditor.exe"
    if target.is_file() and file_hash(target) == r["OutputSHA256"]:
        return target
    try:
        _replace(target, patch(source.read_bytes(), r))
    except OSError as exc:
        raise MythError(f"게임 폴더에 파일을 쓸 수 없습니다: {exc}") from None
    log("Prepared map editor SHA256=" + r["OutputSHA256"])
    return target


def restore_graphics(directory):
    directory = Path(directory)
    if game_running(directory):
        raise MythError("게임을 종료한 뒤 복원하세요.")
    for name in ("ddraw.dll", "ddraw.ini"):
        file = directory / name
        backup, absent, managed = (Path(str(file) + s) for s in
                                   (".1000year-original", ".1000year-absent", ".1000year-managed"))
        if backup.exists():
            file.write_bytes(backup.read_bytes())
        elif absent.exists() and file.exists() and managed.exists() and file_hash(file) == managed.read_text():
            file.unlink()
    log(f"Original graphics restored: {directory}")


def game_running(directory, lister=None, path_of=None) -> bool:
    """그 폴더의 MMyth*.exe 가 떠 있는가 (런처 MMyth_launcher_*.exe 는 뺀다). 프로세스 목록은 Windows API 로 직접."""
    if lister is None:
        if not procs.WINDOWS:
            return False
        lister = procs._snapshot
    path_of = path_of or procs._path
    want = os.path.normcase(os.path.abspath(str(directory)))
    for pid, name in lister():
        low = name.lower()
        if not low.startswith("mmyth") or low.startswith("mmyth_launcher"):
            continue
        path = path_of(pid)
        if path and os.path.normcase(os.path.dirname(os.path.abspath(path))) == want:
            return True
    return False


# ── 엔진 불러오기 (원본 ReplayProcess.Inject 대신) ───────────────────────────
def loader_path() -> Path:
    return bundled("mmyth_loader", LOADER_NAME)


def engine_source() -> Path:
    return bundled("mmyth_bin", "MythReplay.dll")


def is_loader(data: bytes) -> bool:
    return LOADER_MARK in data


def install_loader(directory) -> Path:
    """게임 폴더에 wsock32.dll(엔진 불러오기)을 놓는다. 이미 다른 wsock32.dll(IPXWrapper 등)이 있으면
    wsock32_org.dll 로 옮겨 두고 그쪽으로 넘긴다. 환경 변수 MYTH_ENGINE 없이 뜬 게임에서는 아무 일도 하지 않는다."""
    directory = Path(directory)
    ours = loader_path()
    if not ours.is_file():
        raise MythError("천년의신화 엔진 구성 파일이 없습니다 (mmyth_loader). 통합런처를 다시 설치해 주세요.")
    data, target, kept = ours.read_bytes(), directory / LOADER_NAME, directory / LOADER_ORIGINAL
    try:
        if target.is_file():
            current = target.read_bytes()
            if current == data:
                return target
            if not is_loader(current) and not kept.exists():
                os.replace(target, kept)
        _replace(target, data)
    except OSError as exc:
        raise MythError(f"게임 폴더에 파일을 쓸 수 없습니다: {exc}") from None
    return target


def remove_loader(directory):
    """wsock32.dll 을 원래대로 (원래 있던 것은 되돌리고, 없었으면 지운다)."""
    directory = Path(directory)
    target, kept = directory / LOADER_NAME, directory / LOADER_ORIGINAL
    if target.is_file() and is_loader(target.read_bytes()):
        target.unlink()
        if kept.exists():
            os.replace(kept, target)


DPLAY_SP, DPLAY_SP_ASIDE = "dpwsockx.dll", "dpwsockx.dll.arena-off"


def set_aside_dpwsockx(directory) -> bool:
    """게임 폴더의 dpwsockx.dll (IPXWrapper 같은 DirectPlay 서비스 제공자 대체본)을 경기 동안 치운다.
    DirectPlay 는 'dpwsockx.dll' 을 게임 폴더에서 먼저 찾는다. 대체본은 Winsock 을 다른 길로 불러 경기 중계(mmp2p)가
    9개 중 일부만 잡는다 → 방장 UDP 를 등록하지 못해 아무도 방에 못 들어온다 (2026-12-05 상대 리포트: 'Winsock 함수 5개',
    'UDP 등록 0번', DGGL 판 게임 폴더). 인터넷 대전은 TCP/IP 라 Windows 것으로 충분하다. 게임이 끝나면 되돌린다."""
    directory = Path(directory)
    current, aside = directory / DPLAY_SP, directory / DPLAY_SP_ASIDE
    if not current.is_file():
        return False
    try:
        if aside.exists():
            aside.unlink()
        os.replace(current, aside)
        log(f"게임 폴더의 {DPLAY_SP} 를 경기 동안 치움 → {aside.name}")
        return True
    except OSError as exc:
        log(f"{DPLAY_SP} 를 치우지 못함: {exc}")
        return False


def restore_dpwsockx(directory) -> bool:
    directory = Path(directory)
    current, aside = directory / DPLAY_SP, directory / DPLAY_SP_ASIDE
    if not aside.is_file() or current.exists():
        return False
    try:
        os.replace(aside, current)
        return True
    except OSError as exc:
        log(f"{DPLAY_SP} 를 되돌리지 못함: {exc}")
        return False


def engine_path() -> Path:                                                     # [Replays.Engine]
    """엔진 DLL 을 %LOCALAPPDATA%\\1000year\\Engine\\<해시>\\ 에 둔다 (게임이 쥐고 있어도 통합런처 업데이트를 막지 않게)."""
    source = engine_source()
    if not source.is_file():
        raise MythError("천년의신화 엔진(MythReplay.dll)이 없습니다. 통합런처를 다시 설치해 주세요.")
    data = source.read_bytes()
    folder = user_home() / "Engine" / sha(data)[:12]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "MythReplay.dll"
    if not path.is_file() or file_hash(path) != sha(data):
        path.write_bytes(data)
    return path


def new_session() -> Path:                                                     # [Replays.Session]
    path = user_home() / "R" / uuid.uuid4().hex[:12]
    path.mkdir(parents=True, exist_ok=True)
    return path


def game_env(session, mode: str, engine, settings: dict, online: dict | None) -> dict:
    """[ReplayProcess.Start] 게임에 넘기는 환경 변수. mode = record / play / hud.
    settings = {keys, hero_bar, clip_cursor, music_volume}, online = {host, ip, port, relay_port} 또는 None(끔·재생)."""
    env = dict(os.environ)
    env["MYTH_ENGINE"] = str(engine)                       # mmyth_loader 가 읽는다 (원본에는 없음)
    env["MYTH_REPLAY_DIR"] = str(session)
    env["MYTH_REPLAY_MODE"] = mode
    env["MYTH_MUSIC_VOLUME_FILE"] = str(music_volume_file())
    for name in ("MYTH_HQNET_HOST", "MYTH_HQNET_IP", "MYTH_HQNET_PORT", "MYTH_RELAY_SERVER", "MYTH_RELAY_PORT"):
        env.pop(name, None)
    if mode != "play" and online:
        env.update({"MYTH_HQNET_HOST": str(online["host"]), "MYTH_HQNET_IP": str(online["ip"]),
                    "MYTH_HQNET_PORT": str(online["port"])})
        if online.get("relay_port"):                       # 없으면 직접 연결 (공유기 포트 열기) — 엔진이 중계를 켜지 않는다
            # 중계 서버는 통합런처가 이미 푼 IP 로 넘긴다 — 게임 안에서 도메인을 다시 풀다 실패하면 중계 없이 남는다
            env.update({"MYTH_RELAY_SERVER": str(online.get("relay_host") or online["host"]),
                        "MYTH_RELAY_PORT": str(online["relay_port"])})
    keys = ""
    try:
        keys = engine_keymap(settings.get("keys", ""))
    except MythError as exc:
        log("단축키 설정 무시: " + str(exc))
    env["MYTH_KEYMAP"] = keys
    env["MYTH_HERO_BAR"] = "1" if settings.get("hero_bar", True) else "0"
    env["MYTH_CLIP_CURSOR"] = "1" if settings.get("clip_cursor", True) else "0"
    return env


class Game:
    """띄운 게임 하나. poll() 은 Popen 과 같다. 엔진이 붙었는지·리플레이 저장을 뒤에서 지켜본다 [Replays.Watch]."""
    ENGINE_WAIT = 45.0

    def __init__(self, proc, session: Path, mode: str, note=None):
        self.proc, self.session, self.mode, self.note = proc, Path(session), mode, note or (lambda text: None)
        self.engine = ""                 # "" 기다리는 중 / "OK" / "FAIL …"
        self.published = None
        self.relay = ""                  # 경기 중계 상태 (mmp2p.log 에서 읽은 마지막 알림)
        self.after_exit = []             # 게임이 끝난 뒤 할 일 (치운 dpwsockx.dll 되돌리기)
        threading.Thread(target=self._wait_exit, daemon=True).start()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()
        if mode != "play":
            threading.Thread(target=self._watch_relay, daemon=True).start()

    def poll(self):
        return self.proc.poll()

    def _wait_exit(self):
        try:
            self.proc.wait()
        except Exception:  # noqa: BLE001
            return
        time.sleep(1.0)
        for fn in list(self.after_exit):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                log(f"게임 종료 뒤 정리 실패: {exc}")

    @property
    def pid(self) -> int:
        return self.proc.pid

    def status(self) -> str:
        return _read_text(self.session / "status.txt")

    def control(self, value: str):
        (self.session / "control.txt").write_text(value)

    def _watch_relay(self):
        """경기 중계 기록(세션 폴더 mmp2p.log — 엔진 안의 mmp2p 가 쓴다)을 따라 읽어 중요한 일만 알린다.
        방에 못 들어가는 까닭이 대개 여기 있다 (한쪽 게임이 중계에 안 붙음, Windows DirectPlay 꺼짐)."""
        log_file, offset = self.session / "mmp2p.log", 0
        while True:
            alive = self.proc.poll() is None
            try:
                with open(log_file, "rb") as f:
                    f.seek(offset)
                    data = f.read()
            except OSError:
                data = b""
            cut = data.rfind(b"\n") + 1
            offset += cut
            for line in data[:cut].decode("utf-8", errors="replace").splitlines():
                message = relay_notice(line)
                if message and message != self.relay:
                    self.relay = message
                    self.note(message)
            if not alive:
                return
            time.sleep(1.0)

    def _watch(self):
        deadline = time.time() + self.ENGINE_WAIT
        while not self.engine and self.proc.poll() is None and time.time() < deadline:
            self.engine = _read_text(self.session / "engine.txt")
            time.sleep(0.2)
        self.engine = self.engine or _read_text(self.session / "engine.txt")
        if self.engine != "OK":
            if self.proc.poll() is None:             # 원본: 엔진이 거부하면 게임을 닫고 실행 실패
                reason = ("게임 엔진이 실행 파일 또는 세션을 거부했습니다." if self.engine.startswith("FAIL")
                          else "게임 초기화 시간을 초과했습니다.")
                log(f"엔진 연결 실패: {self.engine or 'timeout'} ({self.session})")
                close_window(self.proc.pid)
                self.note("실행 실패: " + reason)
            return
        if self.mode != "record":
            return
        self.note("리플레이 기록 준비 완료")
        self._watch_recordings()

    def _watch_recordings(self):
        """끝난 경기마다 보관함에 넣는다. 게임을 한 번 켜서 여러 판을 하면 엔진이 둘째 판부터 <세션>-2, -3 … 폴더에
        기록한다 (엔진 nextRecording — 2026-12-29 전에는 첫 판만 기록됐다). 게임이 끝나면 저장되지 않은 기록의 까닭을 알린다."""
        saved = set()
        while True:
            alive = self.proc.poll() is None
            if not alive:
                time.sleep(1.0)                      # 게임이 끝나며 마지막 기록을 마무리할 틈
            sessions = [self.session] + follow_sessions(self.session)
            for s in sessions:
                if s in saved or _read_text(s / "status.txt") != "COMPLETE":
                    continue
                saved.add(s)
                try:
                    self.published = publish(s)
                    self.note("리플레이 자동 저장 완료: " + self.published.name)
                except Exception as exc:  # noqa: BLE001 — 세션은 남아 다음에 복구
                    log(f"리플레이 저장 확인 필요: {s.name} · {exc}")
                    self.note(f"리플레이를 저장하지 못했습니다 ({exc}) — 문제 보내기로 알려 주세요.")
            if not alive:
                break
            time.sleep(0.5)
        for s in sessions:
            if s in saved:
                continue
            status = _read_text(s / "status.txt")
            log(f"리플레이 저장 안 됨: {s.name} · 상태 {status or '(없음)'}")
            problem = recording_problem(status)
            if problem:
                self.note(problem)


def follow_sessions(session) -> list:
    """같은 게임 실행에서 둘째 경기부터의 기록 폴더 (<세션>-2, <세션>-3 …)."""
    session, out, n = Path(session), [], 2
    while (session.parent / f"{session.name}-{n}").is_dir():
        out.append(session.parent / f"{session.name}-{n}")
        n += 1
    return out


def recording_problem(status: str) -> str:
    """끝난 게임의 기록 상태 → 사용자에게 알릴 말 ("" = 알릴 것 없음: 경기를 하지 않고 끈 경우)."""
    status = (status or "").strip()
    if status.startswith("ERROR"):
        return f"이 경기의 리플레이는 저장되지 않았습니다 (기록 오류: {status[6:].strip()[:80]}) — 문제 보내기로 알려 주세요."
    if status.startswith("RECORDING"):
        return ("게임이 경기 도중에 꺼져(강제 종료·오류) 이 경기의 리플레이는 저장되지 않았습니다. "
                "되풀이되면 문제 보내기로 알려 주세요.")
    return ""


def recordings_report(limit=20) -> str:
    """최근 기록 세션들의 상태 — '리플레이가 저장되지 않았다' 는 리포트를 여기서 가른다."""
    root = user_home() / "R"
    rows = []
    if root.is_dir():
        for session in root.iterdir():
            try:
                if session.is_dir() and (session / "status.txt").is_file():
                    rows.append(((session / "status.txt").stat().st_mtime, session))
            except OSError:
                pass
    lines = ["상태 뜻: READY = 경기를 시작하지 않고 끔 · RECORDING n 틱 = 경기 도중 게임이 꺼짐(저장 안 됨) · COMPLETE = 기록 끝 · "
             "ERROR = 엔진이 기록을 멈춤 · PLAYING = 리플레이 재생.",
             "폴더 이름 끝의 -2, -3 은 게임을 끄지 않고 이어서 한 둘째·셋째 경기 (엔진이 이 기능을 넣기 전 판이면 첫 경기만 기록됨).", ""]
    if not rows:
        return "\n".join(lines + ["기록 세션 없음 — 이 PC 에서 통합런처로 천년의신화를 켠 적이 없습니다."])

    def size(path):
        try:
            return f"{path.stat().st_size:,}B"
        except OSError:
            return "없음"

    library_names = set()
    try:
        library_names = {f.name for f in library().iterdir()}
    except OSError:
        pass
    for mtime, session in sorted(rows, reverse=True)[:limit]:
        status = _read_text(session / "status.txt")[:90]
        published = _read_text(session / PUBLISHED)
        if published:
            where = f"보관함에 넣음: {published}" + ("" if published in library_names or published.startswith("(") else " (지금은 보관함에 없음 — 지웠거나 옮김)")
        else:
            where = "보관함에 넣지 않음"
        lines.append(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))}  {session.name}  상태 [{status}]  "
                     f"명령 기록 {size(session / 'commands.partial')} · 시작 저장 {size(session / 'initial.dat')} · "
                     f"identity {'있음' if (session / 'identity.json').is_file() else '없음(기록 끔 또는 재생)'} · "
                     f"엔진 {_read_text(session / 'engine.txt')[:40] or '?'} · {where}")
    notes = []
    try:
        for line in (user_home() / "launcher.log").read_text(encoding="utf-8", errors="replace").splitlines():
            if "리플레이" in line and ("확인 필요" in line or "저장 안 됨" in line or "실패" in line):
                notes.append(line[:300])
    except OSError:
        pass
    if notes:
        lines += ["", "런처 기록의 리플레이 저장 문제 (최근 25줄):"] + notes[-25:]
    return "\n".join(lines)


RELAY_NOTICES = (
    ("불러올 수 없음", "경기 연결 준비 실패: Windows 기능 'DirectPlay' 가 꺼져 있습니다. 제어판 → Windows 기능 켜기/끄기 → "
                  "레거시 구성 요소 → DirectPlay 를 켠 뒤 게임을 다시 실행하세요."),
    ("Winsock 함수 0개", "경기 중계를 준비하지 못했습니다 (DirectPlay 구성 요소를 찾지 못함). 문제 보내기로 알려 주세요."),
    ("일부만 연결", "경기 중계를 일부만 준비했습니다 (게임 폴더의 DirectPlay 대체 파일 때문일 수 있음) — 방에 못 들어오면 문제 보내기로 알려 주세요."),
    ("붙지 못함", "경기 중계 서버에 연결하지 못했습니다. 공유기를 쓰면 방 만들기·참가가 되지 않을 수 있습니다."),
    ("중계를 쓰는 게임 없음", "방장의 게임이 경기 중계에 연결되어 있지 않아 직접 접속을 시도합니다. 입장이 안 되면 방장 쪽 "
                       "통합런처 화면의 안내를 확인해 달라고 하세요."),
    ("연결 — 가상 IP", "경기 중계 서버에 연결했습니다 (공유기 뒤에서도 방 만들기·참가 가능)."),
)


def relay_notice(line: str):
    """mmp2p.log 한 줄 → 사용자에게 알릴 글 (알릴 것이 아니면 None)."""
    for mark, message in RELAY_NOTICES:
        if mark in line:
            return message
    return None


def directplay_installed(windows=None, root=None) -> bool:
    """Windows 기능 DirectPlay(레거시 구성 요소)가 켜져 있는가 — 경기 연결(TCP/IP)에 쓰는 dpwsockx.dll 이 있는지로 본다.
    게임은 32비트라 64비트 Windows 에서는 SysWOW64 를 본다. Windows 가 아니면 True."""
    if not (os.name == "nt" if windows is None else windows):
        return True
    root = Path(root or os.environ.get("WINDIR") or r"C:\Windows")
    folders = [root / "SysWOW64"] if (root / "SysWOW64").is_dir() else [root / "System32"]
    return any((folder / "dpwsockx.dll").is_file() for folder in folders)


CLSID_DIRECTPLAY = "{D1EB6D20-8923-11d0-9D97-00A0C90A43CB}"
DIRECTPLAY_DLLS = ("dpwsockx.dll", "dplayx.dll", "dpnet.dll", "dpmodemx.dll")


def _reg_value(path: str, name: str, wow32=False):
    """HKLM 레지스트리 값 하나 (winreg — reg.exe 를 띄우지 않는다). 없으면 None."""
    try:
        import winreg
        flags = winreg.KEY_READ | (winreg.KEY_WOW64_32KEY if wow32 else 0)
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, flags) as k:
            return winreg.QueryValueEx(k, name)[0]
    except (ImportError, OSError):
        return None


def directplay_report(windows=None, root=None, reg=None) -> str:
    """에러리포트용 DirectPlay 점검 — 방에 못 들어가는 가장 흔한 원인이라 근거를 모두 적는다.
    ① 판정(dpwsockx.dll) ② 32비트 시스템 폴더의 DirectPlay DLL ③ Windows 기능 상태(레지스트리 Selection)
    ④ 게임이 만드는 COM 객체(CLSID_DirectPlay) 등록 — 엔진은 이 객체가 만들어져야 경기 중계를 시작한다."""
    if not (os.name == "nt" if windows is None else windows):
        return "Windows 가 아님 — 확인 안 함"
    reg = reg or _reg_value
    root = Path(root or os.environ.get("WINDIR") or r"C:\Windows")
    folder = root / "SysWOW64" if (root / "SysWOW64").is_dir() else root / "System32"
    ok = directplay_installed(windows=True, root=root)
    lines = [f"판정: {'켜짐' if ok else '꺼짐 — 인터넷 대전 방 만들기·참가 불가 (경기 중계가 시작되지 않음)'}"]
    files = []
    for name in DIRECTPLAY_DLLS:
        f = folder / name
        try:
            files.append(f"{name} {f.stat().st_size:,}B" if f.is_file() else f"{name} 없음")
        except OSError:
            files.append(f"{name} 확인 불가")
    lines.append(f"{folder.name}: " + " · ".join(files))
    sel = reg(r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\Notifications\OptionalFeatures\DirectPlay",
              "Selection")
    lines.append("Windows 기능 'DirectPlay' 선택값: " + ("기록 없음 (한 번도 켠 적 없음)" if sel is None else
                                                    f"{sel} ({'켬' if sel == 1 else '끔' if sel == 0 else '?'})"))
    server = reg(rf"SOFTWARE\Classes\CLSID\{CLSID_DIRECTPLAY}\InprocServer32", "", wow32=True)
    lines.append(f"CLSID_DirectPlay 등록(32비트): {server or '없음'}")
    if not ok:
        lines.append("고치는 법: 제어판 → Windows 기능 켜기/끄기 → 레거시 구성 요소 → DirectPlay 켜기 → 게임 다시 실행")
    return "\n".join(lines)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii", errors="replace")
    except OSError:
        return ""


def start(executable, mode: str, settings: dict, online=None, session=None, note=None) -> Game:
    """[ReplayProcess.Start] 게임을 띄운다. 엔진은 게임 폴더의 wsock32.dll 이 게임 안에서 불러온다."""
    executable = Path(executable).resolve()
    session = Path(session) if session else new_session()
    session.mkdir(parents=True, exist_ok=True)
    install_loader(executable.parent)
    relay = bool(online) and mode != "play"      # 인터넷 대전(중계든 직접이든): 게임 폴더의 대체 dpwsockx.dll 을 치운다
    if relay and not game_running(executable.parent):
        set_aside_dpwsockx(executable.parent)
    elif not relay and not game_running(executable.parent):
        restore_dpwsockx(executable.parent)
    engine = engine_path()
    save_music_volume(settings.get("music_volume", 100))
    stale = session / "engine.txt"
    if stale.exists():
        stale.unlink()
    try:
        proc = subprocess.Popen([str(executable)], cwd=str(executable.parent),
                                env=game_env(session, mode, engine, settings, online))
    except OSError as exc:
        restore_dpwsockx(executable.parent)
        raise MythError(f"게임을 실행하지 못했습니다: {exc}") from None
    game = Game(proc, session, mode, note)
    if relay:
        game.after_exit.append(lambda: game_running(executable.parent) or restore_dpwsockx(executable.parent))
    return game


def record(executable, mode_number: int, settings: dict, online=None, note=None) -> Game:      # [Replays.Record]
    executable = Path(executable)
    session, engine = new_session(), engine_path()
    info = {"Format": 1, "Rules": 1, "Mode": int(mode_number), "Frames": 0, "FirstTick": 0, "LastTick": 0,
            "TickMilliseconds": 60, "GameSHA256": file_hash(executable.parent / "MMyth.exe"),
            "PatchSHA256": file_hash(executable), "EngineSHA256": file_hash(engine), "InitialSHA256": None,
            "CommandsSHA256": None, "RecordedAt": utc_now(), "Players": None, "PlayerNames": None}
    (session / "identity.json").write_text(json.dumps(info), encoding="utf-8")
    return start(executable, "record", settings, online, session, note)


def play_game(executable, settings: dict, online=None, note=None) -> Game:                      # [Replays.PlayGame]
    return start(executable, "hud", settings, online, None, note)


def play(file, directory, fullscreen: bool, stretch: bool, settings: dict, single_cpu=False, note=None,
         view_mode=None, classic_hud=False) -> tuple:
    """[Replays.Play] 리플레이를 재생한다 → (Game, 정보). 기록과 같은 규칙의 실행 파일을 만들어 확인한 뒤 띄운다.
    view_mode = 보는 사람이 고른 화면 모드 — 같은 규칙 묶음에 그 모드가 있으면 그 해상도로 재생한다 (원본 런처는 기록 해상도만)."""
    if game_running(directory):
        raise MythError("게임을 종료한 뒤 리플레이를 재생하세요.")
    session = new_session()
    info, _ = read(file, session)
    mode, name = replay_view(info["Mode"], info["PatchSHA256"], view_mode, classic_hud)
    want = info["PatchSHA256"] if name == recipe_name(info["Mode"], info["PatchSHA256"]) and mode == info["Mode"] \
        else recipe(name)["OutputSHA256"]
    exe = prepare(directory, mode, fullscreen, info["PatchSHA256"], stretch, single_cpu, recipe_override=name)
    if file_hash(Path(directory) / "MMyth.exe") != info["GameSHA256"] or file_hash(exe) != want \
            or info.get("Rules") != 1:
        raise MythError("현재 게임·패치·리플레이 규칙이 기록과 다릅니다.")
    if mode != info["Mode"]:
        log(f"Replay recorded mode={info['Mode']} played as mode={mode} ({name})")
    return start(exe, "play", settings, None, session, note), info


# ── 리플레이 파일 [ReplayArchive] ────────────────────────────────────────────
LIMIT = 128 * 1024 * 1024
MAGIC = b"MYTHPK01"
STATE_SIZE, AFTER_STATE, UNIT_SIZE, PLAYER_SIZE = 0xc034c, 0x13c + 0x168, 0x904, 0x33d4
PLAYERS_AT = 0xb137bc - 0xa6e9a8
INFO_FIELDS = ("Format", "Rules", "Mode", "Frames", "FirstTick", "LastTick", "TickMilliseconds", "GameSHA256",
               "PatchSHA256", "EngineSHA256", "InitialSHA256", "CommandsSHA256", "RecordedAt", "Players", "PlayerNames")


def utc_now() -> str:
    """C# DateTime.UtcNow.ToString("o")"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "0Z"


def parse_time(text) -> datetime:
    """RecordedAt → 시각 (지역 시간대). 못 읽으면 ValueError."""
    t = str(text).strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    m = re.fullmatch(r"(.*?)\.(\d+)(.*)", t)
    if m:                                                # 소수 7자리 → 6자리
        t = f"{m[1]}.{m[2][:6].ljust(6, '0')}{m[3]}"
    parsed = datetime.fromisoformat(t)
    return parsed.astimezone() if parsed.tzinfo else parsed


def _digest(text) -> bool:
    return isinstance(text, str) and len(text) == 64 and all(c in "0123456789abcdef" for c in text)


def _text(data: bytes, offset: int, limit: int) -> str:
    end = offset
    while end - offset < limit and end < len(data) and data[end] != 0:
        end += 1
    return data[offset:end].decode("cp949", errors="replace").strip()


def decode_names(table) -> list | None:
    """names.bin = 게임의 이름표 그대로: 15바이트(CP949) 칸 여덟 개."""
    if table is None or len(table) != 120:
        return None
    return [_text(table, i * 15, 14) for i in range(8)]


def encode_names(names) -> bytes | None:
    if names is None or len(names) != 8:
        return None
    table = bytearray(120)
    for i, name in enumerate(names):
        b = (name or "").encode("cp949", errors="replace")
        if len(b) > 14:
            return None
        table[i * 15:i * 15 + len(b)] = b
    return bytes(table)


def _nation(code: int, worker: int) -> str:
    """진영 코드 1 고구려 · 2 백제 · 3 신라 · 4 고려 (V1.06 패치의 나라 — 고구려와 같은 일꾼·영웅으로 시작해 시작 유닛으로는 구분되지 않는다).
    '랜덤' 은 경기가 시작할 때 이미 실제 진영으로 바뀌어 있다. 코드가 0 이면 시작 유닛의 진영 (그 자리에 유닛이 있는지만 보는 데 쓴다)."""
    if code in (1, 2, 3, 4):
        return ("고구려", "백제", "신라", "고려")[code - 1]
    if worker in (23, 7):
        return "고구려"
    if worker in (20, 31):
        return "백제"
    if worker in (4, 21):
        return "신라"
    return ""


def describe(initial: bytes, names) -> dict | None:
    """리플레이 맨 앞의 게임 세이브에서 맵·참가자·진영을 읽는다 (V1.070KR 세이브 구조). 모르는 모양이면 None 또는 일부만."""
    try:
        if initial is None or len(initial) < 0x46 + 0xb0 + STATE_SIZE + AFTER_STATE:
            return None
        width, height = struct.unpack_from("<hh", initial, 0x46 + 0x8c)
        details = {"Map": _text(initial, 0x46 + 8, 0x40), "Width": width, "Height": height, "Players": []}
        if width < 1 or height < 1 or width > 160 or height > 160:
            return None
        for units in range(1200):
            state = len(initial) - STATE_SIZE - AFTER_STATE - units * UNIT_SIZE
            if state < 0x46 + 0xb0:
                break
            players = state + PLAYERS_AT
            if not all(initial[players + i * PLAYER_SIZE] <= 6 and initial[players + i * PLAYER_SIZE + 1] == i
                       and initial[players + i * PLAYER_SIZE + 2] <= 1
                       and initial[players + i * PLAYER_SIZE + 3] == 1 << i for i in range(8)):
                continue
            worker, first = [0] * 8, state + STATE_SIZE + AFTER_STATE
            for u in range(units):
                kind, owner = initial[first + u * UNIT_SIZE + 0x75], initial[first + u * UNIT_SIZE + 0x76]
                if owner < 8 and worker[owner] == 0 and _nation(0, kind):
                    worker[owner] = kind
            for i in range(8):
                at = players + i * PLAYER_SIZE
                code = initial[at]
                if code == 0 or code >= 5:
                    continue
                details["Players"].append({"Slot": i, "Human": initial[at + 2] == 0, "Nation": _nation(code, worker[i]),
                                           "Name": (names[i] or "") if names and len(names) == 8 else ""})
            return details
        return details
    except (IndexError, struct.error):
        return None


def inspect_commands(data: bytes) -> dict:
    if len(data) < 12 or len(data) > LIMIT or data[:8] != b"MYTHRP01":
        raise MythError("명령 기록 형식이 올바르지 않습니다.")
    info = {"Frames": 0, "FirstTick": 0, "LastTick": 0}
    players, previous, first, ended, pos, size = set(), 0, True, False, 8, len(data)
    try:
        while pos < size:
            (tag,) = struct.unpack_from("<I", data, pos)
            pos += 4
            if tag == 0xFFFFFFFF:
                ended = True
                break
            if tag != 1:
                raise MythError("명령 기록 태그 오류")
            tick, _, units, _, after, _, after_units, _, result, count = struct.unpack_from("<10I", data, pos)
            pos += 40
            if units > 1199 or after_units > 1199 or tick > 0x7FFFFFFF or after > 0x7FFFFFFF or after < tick \
                    or after - tick > 1 or (not first and tick != previous) or result > 1 or count > 400:
                raise MythError("프레임 순서 또는 명령 개수 오류")
            if first:
                info["FirstTick"] = tick
            first, previous = False, after
            info["LastTick"] = after
            info["Frames"] += 1
            used = [0] * 8
            for _ in range(count):
                if pos + 108 > size:
                    raise MythError("플레이어 명령 오류")
                (player,) = struct.unpack_from("<I", data, pos)
                p = pos + 4
                pos += 108
                if player >= 8:
                    raise MythError("플레이어 명령 오류")
                used[player] += 1
                if used[player] > 50:
                    raise MythError("플레이어 명령 오류")
                command, owner, selected = struct.unpack_from("<H", data, p)[0], struct.unpack_from("<H", data, p + 12)[0], \
                    struct.unpack_from("<H", data, p + 20)[0]
                # 게임 명령 표는 B8FF88 에서 끝난다: (B8FF88-B8DD80)/24 = 363
                if command < 1 or command > 363 or selected > 20 or owner != player:
                    raise MythError("게임 명령 범위 오류")
                for j in range(selected):
                    unit = struct.unpack_from("<H", data, p + 22 + 4 * j)[0]
                    if unit < 1 or unit > 1199:
                        raise MythError("유닛 식별자 오류")
                players.add(player)
    except struct.error:
        raise MythError("정상 종료되지 않은 리플레이입니다.") from None
    if not ended or pos != size or first:
        raise MythError("정상 종료되지 않은 리플레이입니다.")
    info["Players"] = sorted(players)
    return info


def _chunk(f, limit: int, remaining: int) -> bytes:
    head = f.read(4)
    if len(head) != 4:
        raise MythError("리플레이 데이터 크기가 올바르지 않습니다.")
    (n,) = struct.unpack("<i", head)
    if n < 1 or n > limit or n > remaining - 4:
        raise MythError("리플레이 데이터 크기가 올바르지 않습니다.")
    data = f.read(n)
    if len(data) != n:
        raise MythError("리플레이 데이터 크기가 올바르지 않습니다.")
    return data


def _valid_info(info) -> bool:
    ints = ("Format", "Rules", "Mode", "TickMilliseconds")
    return (isinstance(info, dict) and all(isinstance(info.get(k), int) for k in ints)
            and info["Format"] == 1 and info["Rules"] == 1 and 0 <= info["Mode"] <= 4
            and 10 <= info["TickMilliseconds"] <= 1000
            and all(_digest(info.get(k)) for k in ("GameSHA256", "PatchSHA256", "EngineSHA256", "InitialSHA256",
                                                   "CommandsSHA256")))


def read(file, staging=None, verify_commands=True) -> tuple:
    """.mythreplay 를 읽어 검사한다 → (정보, 맵·참가자). staging 폴더를 주면 재생용 파일(initial.dat·commands.bin·
    timing.txt·names.bin)을 풀어 놓는다. verify_commands=False = 목록용 (명령 기록의 해시·통계 검사를 건너뜀)."""
    file = Path(file)
    try:
        size = file.stat().st_size
        with open(file, "rb") as f:
            if size > LIMIT + 33 * 1024 * 1024 or f.read(8) != MAGIC:
                raise MythError("지원하지 않는 리플레이 파일입니다.")
            try:
                info = json.loads(_chunk(f, 65536, size - 8).decode("utf-8"))
            except ValueError:
                info = None
            if not _valid_info(info):
                raise MythError("리플레이 호환 정보 오류")
            for key in INFO_FIELDS:
                info.setdefault(key, None)
            try:
                parse_time(info["RecordedAt"])
            except (ValueError, TypeError):
                raise MythError("리플레이 날짜 오류") from None
            initial = _chunk(f, 32 * 1024 * 1024, size - f.tell())
            if sha(initial) != info["InitialSHA256"]:
                raise MythError("리플레이 파일이 손상되었습니다.")
            commands = None
            if verify_commands or staging is not None:
                commands = _chunk(f, LIMIT, size - f.tell())
                if f.tell() != size or sha(commands) != info["CommandsSHA256"]:
                    raise MythError("리플레이 파일이 손상되었습니다.")
    except OSError as exc:
        raise MythError(f"리플레이 파일을 읽을 수 없습니다: {exc}") from None
    if commands is not None:
        stats = inspect_commands(commands)
        if info["Frames"] != stats["Frames"] or info["FirstTick"] != stats["FirstTick"] \
                or info["LastTick"] != stats["LastTick"] or info["Players"] is None \
                or list(info["Players"]) != stats["Players"]:
            raise MythError("리플레이 통계가 기록과 일치하지 않습니다.")
    table = None
    if info["PlayerNames"] is not None:
        table = encode_names(info["PlayerNames"])
        if table is None:
            raise MythError("리플레이 플레이어 이름 오류")
    if staging is not None:
        staging = Path(staging)
        staging.mkdir(parents=True, exist_ok=True)
        (staging / "initial.dat").write_bytes(initial)
        (staging / "commands.bin").write_bytes(commands)
        (staging / "timing.txt").write_text(str(info["TickMilliseconds"]))
        if table is not None:
            (staging / "names.bin").write_bytes(table)
    return info, describe(initial, info["PlayerNames"])


def create(target, session, identity: dict) -> Path:
    """세션 폴더(initial.dat·commands.partial·timing.txt·names.bin) → .mythreplay"""
    target, session = Path(target), Path(session)
    initial, commands = (session / "initial.dat").read_bytes(), (session / "commands.partial").read_bytes()
    if len(initial) < 1 or len(initial) > 32 * 1024 * 1024:
        raise MythError("시작 세이브 크기 오류")
    identity = {key: identity.get(key) for key in INFO_FIELDS}
    identity.update(inspect_commands(commands))
    try:
        identity["TickMilliseconds"] = int((session / "timing.txt").read_text().strip())
    except (OSError, ValueError):
        identity["TickMilliseconds"] = identity.get("TickMilliseconds") or 60
    names = session / "names.bin"
    if names.is_file():
        identity["PlayerNames"] = decode_names(names.read_bytes())
    identity["InitialSHA256"], identity["CommandsSHA256"] = sha(initial), sha(commands)
    metadata = json.dumps(identity, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    partial = target.with_name(f"{target.name}.{uuid.uuid4().hex}.partial")
    try:
        with open(partial, "xb") as f:
            f.write(MAGIC)
            for part in (metadata, initial, commands):
                f.write(struct.pack("<i", len(part)))
                f.write(part)
            f.flush()
            os.fsync(f.fileno())
        read(partial)
        os.rename(partial, target)
    finally:
        if partial.exists():
            partial.unlink()
    return target


# ── 보관함 [Replays] ─────────────────────────────────────────────────────────
def library() -> Path:
    return user_home() / "Replays"


def library_files(game=None) -> list:
    """보관함 + 게임 폴더 Replays 의 .mythreplay (같은 내용은 한 번만), 이름 내림차순."""
    files, seen = [], set()
    folders = [library()] + ([Path(game).resolve() / "Replays"] if game else [])
    for folder in dict.fromkeys(os.path.normcase(str(f)) for f in folders):
        folder = Path(folder)
        if not folder.is_dir():
            continue
        try:
            for file in folder.iterdir():
                if file.suffix.lower() != ".mythreplay" or not file.is_file():
                    continue
                st = file.stat()
                key = (file.name.lower(), st.st_size)          # 원본은 파일 해시 — 목록을 빨리 그리려고 이름·크기로
                if key not in seen:
                    seen.add(key)
                    files.append(file)
        except OSError as exc:
            log(f"리플레이 목록 확인 필요: {folder} · {exc}")
    return sorted(files, key=lambda p: p.name.lower(), reverse=True)


def _session_allowed(session) -> Path:
    session = Path(session).resolve()
    allowed = (user_home() / "R").resolve()
    if allowed not in session.parents:
        raise MythError("리플레이 세션 경로 오류")
    return session


def publish(session) -> Path:
    """끝난 기록 세션을 보관함의 .mythreplay 로 만든다 (이미 있으면 같은 기록인지 확인)."""
    session = _session_allowed(session)
    lock = session / "publish.lock"
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if time.time() - lock.stat().st_mtime < 120:
            raise MythError("리플레이를 저장하는 중입니다.") from None
        handle = os.open(lock, os.O_CREAT | os.O_WRONLY)       # 저장하다 죽은 흔적
    try:
        if _read_text(session / "status.txt") != "COMPLETE":
            raise MythError(f"정상 종료되지 않은 기록을 보존했습니다: {session}")
        info = json.loads((session / "identity.json").read_text(encoding="utf-8-sig"))
        info["RecordedAt"] = battle_start(session, info["RecordedAt"])
        library().mkdir(parents=True, exist_ok=True)
        stamp = parse_time(info["RecordedAt"]).strftime("%Y%m%d-%H%M%S")
        target = library() / f"{stamp}-{session.name}.mythreplay"
        if target.exists():
            existing, _ = read(target)
            if existing["CommandsSHA256"] != file_hash(session / "commands.partial"):
                raise MythError("기존 리플레이와 기록이 다릅니다.")
            _mark_published(session, target)
            return target
        create(target, session, info)
        _mark_published(session, target)
        log(f"리플레이 저장 완료: {target}")
        return target
    finally:
        os.close(handle)
        try:
            lock.unlink()
        except OSError:
            pass


def battle_start(session: Path, recorded_at: str) -> str:
    """경기가 실제로 시작한 시각. identity.json 의 RecordedAt 은 게임을 켠 때라, 로비에 머문 만큼 이르다 —
    전적 사이트는 '기록 시각 + 경기 길이' 를 경기 끝으로 보고 게임 서버 경기를 찾으므로 어긋나면 리플레이가 그 경기에 붙지 않는다.
    엔진은 전투의 첫 틱에 시작 저장(initial.dat)을 쓴다 → 그 파일 시각이 더 늦으면(12시간 안) 그것을 쓴다."""
    try:
        started = datetime.fromtimestamp((session / "initial.dat").stat().st_mtime, timezone.utc)
        if 5 < (started - parse_time(recorded_at)).total_seconds() < 12 * 3600:      # 그보다 멀면 옮겨 온 폴더 — 믿지 않는다
            return started.strftime("%Y-%m-%dT%H:%M:%S.%f") + "0Z"
    except (OSError, ValueError, TypeError):
        pass
    return recorded_at


# 보관함에 한 번 넣은 세션 표시. 원본 Replays.Recover 는 끝난 세션마다 보관함에 파일이 없으면 다시 만든다 →
# 사용자가 리플레이를 지워도 런처를 켜거나 목록을 열 때마다 되살아났다 (2026-12-11 사용자 리포트).
# 이제 한 번 넣은 세션은 다시 만들지 않는다. 표시가 생기기 전의 세션(MARKERS_FROM 이 없던 때)은
# 하루가 지났으면 이미 넣은 것으로 본다 — 그 사이 못 넣은 것은 게임이 끝난 직후에 recover 가 이미 넣었다.
PUBLISHED = "published.txt"
MARKERS_FROM = "markers.txt"
OLD_SESSION_SECONDS = 24 * 3600


def _mark_published(session: Path, target: Path) -> None:
    try:
        (session / PUBLISHED).write_text(target.name, encoding="utf-8")
    except OSError as exc:
        log(f"리플레이 저장 표시 실패: {exc}")


def recover() -> list:
    """게임이 끝났는데 보관함에 못 들어간 기록(런처가 먼저 꺼진 경우 등)을 마저 저장한다.
    한 번 보관함에 넣은 기록은 사용자가 지웠어도 다시 만들지 않는다."""
    root, done = user_home() / "R", []
    if not root.is_dir():
        return done
    first = not (root / MARKERS_FROM).is_file()
    for session in root.iterdir():
        try:
            if not (session.is_dir() and (session / "identity.json").is_file() and (session / "commands.partial").is_file()
                    and _read_text(session / "status.txt") == "COMPLETE"):
                continue
            if (session / PUBLISHED).is_file():
                continue
            if first and time.time() - (session / "status.txt").stat().st_mtime > OLD_SESSION_SECONDS:
                _mark_published(session, Path("(표시 전에 저장됨)"))
                continue
            done.append(publish(session))
        except Exception as exc:  # noqa: BLE001
            if "저장하는 중" not in str(exc):            # 게임 감시 스레드가 지금 넣고 있는 세션 — 알릴 일이 아니다
                log(f"리플레이 복구 확인 필요: {session.name} · {exc}")
    if first:
        try:
            (root / MARKERS_FROM).write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        except OSError:
            pass
    return done


def duration(seconds: int) -> str:                                             # [ReplayLibrary.Duration]
    seconds = int(seconds)
    if seconds >= 3600:
        return f"{seconds // 3600}시간 {seconds // 60 % 60}분 {seconds % 60}초"
    return f"{seconds // 60}분 {seconds % 60}초" if seconds >= 60 else f"{seconds}초"


def play_seconds(info: dict) -> int:
    return (int(info["LastTick"]) - int(info["FirstTick"])) * int(info["TickMilliseconds"]) // 1000


def player_label(p: dict) -> str:                                              # [ReplayLibrary.Describe]
    return "컴퓨터" if not p["Human"] else p["Name"] or "사람"


# ── 게임 창 (재생 조절 창이 쓴다) ────────────────────────────────────────────
def _main_window(pid: int) -> int:
    if os.name != "nt":
        return 0
    user32, found = ctypes.windll.user32, []
    proto = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def each(hwnd, _):
        owner = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(ctypes.c_void_p(hwnd)) \
                and not user32.GetWindow(ctypes.c_void_p(hwnd), 4):
            found.append(hwnd)
            return 0
        return 1
    user32.EnumWindows(proto(each), 0)
    return found[0] if found else 0


def focus_window(pid: int):
    hwnd = _main_window(pid)
    if hwnd:
        ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(hwnd))


def close_window(pid: int):
    """게임 창에 닫기를 보낸다 (원본 Process.CloseMainWindow)."""
    hwnd = _main_window(pid)
    if hwnd:
        ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)
