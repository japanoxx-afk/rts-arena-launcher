"""조선의반격 ESL 런처(japanoxx-afk/esl) 의 C# 을 옮긴 것 — 통합런처가 직접 실행한다.

원본 = arena_games/esl_core/src/*.cs (tools/sync_esl.py 가 복사, 직접 고치지 않음). 함수마다 [원본 클래스.메서드] 를 적었다.
원본 C# 이 바뀌면 tests/test_esl_engine.py(이식 계약)가 실패한다 → 여기를 맞추고 python tools/sync_esl.py --mark-ported.

게임 안 DLL(esl_menu.dll — 메뉴 '리플레이' 버튼·리플레이 기록·재생·와이드 화면·창모드 Alt+Enter·인터넷 대전 주소·중계)은
원본 C 소스를 빌드 때 컴파일해 그대로 쓴다 (tools/build_esl_engine.py → arena_games/esl_bin/esl_menu.dll).

원본과 다른 것 (백신 규칙 — 남의 프로세스에 손대지 않는다):
- 원본 GameSession 은 게임을 멈춘 상태로 띄워 WriteProcessMemory 로 인트로·화면 모드를 고치고, 메인 메뉴에서
  CreateRemoteThread(LoadLibraryW) 로 DLL 을 넣는다. 통합런처는 게임 폴더 wsock32.dll 자리의 불러오기 DLL
  (arena_games/esl_loader, 원래 것은 wsock32_org.dll 로 넘김)이 게임 프로세스 안에서 같은 주소·같은 확인으로 한다.
- 자료 위치는 원본과 같다: %LOCALAPPDATA%\\ESL (Replays, launcher.log, menu-hook.log, play-request-<pid>.txt).
  원본 런처와 통합런처가 같은 리플레이를 본다. 설정은 통합런처 settings (원본 settings.json 은 읽지 않는다).
- 옮기지 않은 것: 자체 업데이트(통합런처가 대신), 게임 다운로드(통합런처 설치 — 같은 NAS 링크·같은 폴더),
  .eslreplay 파일 연결(레지스트리 — 원본 런처와 겹침), 트레이(통합런처 것), 다른 곳에서 켠 게임 강제 종료.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

# ── [AppInfo] ────────────────────────────────────────────────────────────────
GAME_EXE = "[ESL]Syw2plus.exe"
REPLAY_EXT = ".eslreplay"
LOADER_NAME, LOADER_ORIGINAL, LOADER_MARK = "wsock32.dll", "wsock32_org.dll", b"RTS-Arena esl loader"
OTHER_LOADER_MARKS = (b"RTS-Arena mmyth loader",)       # 1.0.51 의 코드 변경 기록용 — 바꿔 끼운다

# [LauncherForm] 고를 수 있는 값
SPEEDS = (100, 200, 400, 800)          # 리플레이 시작 배속(%)
SCALES = (100, 150, 200, 250, 300)     # 창 크기(%)

# [Settings] 기본값
DEFAULTS = {"record": True, "skip_intro": True, "replay_speed": 100, "wide": False, "stretch": False, "windowed": False,
            "window_scale": 150, "lock_mouse": True, "hero_profile": True, "music": True,
            "match_server": "chungmugong"}
MATCH_SERVERS = ("chungmugong", "rtsarena")      # [Settings.Chungmugong·RtsArena] 인터넷 대전(HQNET) 서버


class EslError(Exception):
    pass


def data_dir() -> Path:
    """[AppInfo.DataDirectory] %LOCALAPPDATA%\\ESL"""
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "ESL"


def replay_folder() -> Path:
    """[ReplayLibrary.UserFolder]"""
    return data_dir() / "Replays"


def log(text: str):
    """[Log.Write] 원본 런처와 같은 launcher.log"""
    try:
        data_dir().mkdir(parents=True, exist_ok=True)
        with open(data_dir() / "launcher.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " [RTS-Arena] " + text + "\n")
    except OSError:
        pass


def bundled(*parts) -> Path:
    """빌드 때 만든 파일 (esl_menu.dll·불러오기 DLL): exe 안에서는 _MEIPASS, 개발 중에는 arena_games/."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)).joinpath(*parts)


def is_game_folder(folder) -> bool:
    """[GameLocator.IsGameFolder]"""
    return bool(folder) and (Path(folder) / GAME_EXE).is_file()


def sha256_file(path) -> str:
    """[ReplayFile.Sha256]"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ── 리플레이 파일 [ReplayFile] ────────────────────────────────────────────────
MAGIC = b"ESLRPL01"
MAX_META = 64 * 1024
TAG_INITIAL_STATE, TAG_COMMANDS, TAG_INFO, TAG_END = 1, 2, 4, 0xFFFFFFFF
MAX_SECTION = 256 * 1024 * 1024


def read_meta(f) -> dict:
    """[ReplayFile.ReadMeta] "ESLRPL01" | uint32 메타 길이 | 메타 JSON(UTF-8)"""
    magic = f.read(8)
    if magic != MAGIC:
        raise EslError("리플레이 파일이 아닙니다.")
    raw = f.read(4)
    if len(raw) != 4:
        raise EslError("리플레이 정보 크기가 올바르지 않습니다.")
    size = struct.unpack("<i", raw)[0]
    if size <= 0 or size > MAX_META:
        raise EslError("리플레이 정보 크기가 올바르지 않습니다.")
    data = f.read(size)
    if len(data) != size:
        raise EslError("리플레이 파일이 잘렸습니다.")
    try:
        meta = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise EslError("리플레이 정보를 읽을 수 없습니다.") from None
    if not isinstance(meta, dict):
        raise EslError("리플레이 정보를 읽을 수 없습니다.")
    if meta.get("FormatVersion", 1) != 1:
        raise EslError(f"지원하지 않는 리플레이 형식입니다: {meta.get('FormatVersion')}")
    meta.setdefault("Players", [])
    return meta


def read_sections(path) -> dict:
    """[ReplayFile.ReadSections] 섹션들(uint32 태그, uint32 길이, 데이터) … 태그 0xFFFFFFFF"""
    with open(path, "rb") as f:
        read_meta(f)
        total = os.fstat(f.fileno()).st_size
        out = {}
        while True:
            if total - f.tell() < 4:
                raise EslError("리플레이 끝 표시가 없습니다(비정상 종료된 기록).")
            tag = struct.unpack("<I", f.read(4))[0]
            if tag == TAG_END:
                if f.tell() != total:
                    raise EslError("리플레이 끝에 불필요한 데이터가 있습니다.")
                return out
            if total - f.tell() < 4:
                raise EslError("리플레이 섹션 크기가 올바르지 않습니다.")
            size = struct.unpack("<I", f.read(4))[0]
            if size > MAX_SECTION or size > total - f.tell():
                raise EslError("리플레이 섹션 크기가 올바르지 않습니다.")
            if tag in out:
                raise EslError("리플레이 섹션이 중복되었습니다.")
            out[tag] = f.read(size)


def write_replay(path, meta: dict, sections: dict):
    """[ReplayFile.Write] (시험·도구용)"""
    data = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_META:
        raise EslError("리플레이 정보가 너무 큽니다.")
    tmp = str(path) + ".partial"
    with open(tmp, "wb") as f:
        f.write(MAGIC + struct.pack("<i", len(data)) + data)
        for tag in sorted(sections):
            f.write(struct.pack("<II", tag, len(sections[tag])) + sections[tag])
        f.write(struct.pack("<I", TAG_END))
    os.replace(tmp, path)


# ── 리플레이 목록 [ReplayLibrary] ────────────────────────────────────────────
NATIONS = ("", "조선", "일본", "명")
_SAVE_MAP = re.compile(rb"\x01\x00([^\x00-\x1f]{1,59}?\.[mM][aA][pP])\x00")
_map_names: dict = {}


def fill_from_start_state(meta: dict, sections: dict):
    """[ReplayLibrary.FillFromStartState] 0.3.0 기록: 시작 세이브에서 맵 크기(0xD2/0xD4)와 플레이어 표(0x3ABC 간격 8행)."""
    players = meta.setdefault("Players", [])
    s = sections.get(TAG_INITIAL_STATE)
    if not s or len(s) < 0x100:
        return
    w, h = struct.unpack_from("<HH", s, 0xD2)
    if not meta.get("Map") and 32 <= w <= 1024 and 32 <= h <= 1024:
        meta["Map"] = f"혼자하기 {w}x{h}"
    stride = 0x3ABC
    for i in range(0, len(s) - stride * 7 - 6):
        ok = True
        for p in range(8):
            o = i + p * stride
            if not (s[o + 1] == p and s[o + 3] == (1 << p) & 0xFF and s[o + 4] == (~(1 << p)) & 0xFF and s[o + 5] == p):
                ok = False
                break
        if not ok:
            continue
        for p in range(8):
            o = i + p * stride
            n = s[o]
            if n < 1 or n > 3:
                continue
            human = s[o + 2] == 0
            players.append({"Slot": p, "Human": human, "Nation": NATIONS[n], "Name": "플레이어" if human else "컴퓨터"})
        return


def _generic_map(name) -> bool:
    return not name or name.startswith("네트워크 ") or name.startswith("혼자하기 ")


def save_map_name(path, st) -> str:
    """[ReplayLibrary.SaveMapName] 시작 세이브의 전투 설정에서 지도 파일 이름 (word 1 뒤 CP949 '이름.map')."""
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _map_names:
        return _map_names[key]
    name = ""
    try:
        s = read_sections(path).get(TAG_INITIAL_STATE)
        m = _SAVE_MAP.search(s) if s else None
        if m:
            name = m.group(1).decode("cp949", errors="replace")[:-4].strip()
        if any(c in name for c in "\\/�"):
            name = ""
    except (OSError, EslError) as exc:
        log(f"리플레이 맵 이름 읽기 실패: {Path(path).name} {exc}")
    _map_names[key] = name
    return name


def describe(path) -> dict:
    """[ReplayLibrary.Describe] → {path, size, modified, meta, error, valid}"""
    path = Path(path)
    st = path.stat()
    info = {"path": path, "size": st.st_size, "modified": st.st_mtime, "meta": None, "error": None}
    try:
        with open(path, "rb") as f:
            info["meta"] = read_meta(f)
    except (OSError, EslError) as exc:
        info["error"] = str(exc)
    meta = info["meta"]
    if meta is not None and not meta.get("Players"):
        try:
            fill_from_start_state(meta, read_sections(path))
        except (OSError, EslError) as exc:
            info["error"] = str(exc)
    if meta is not None and _generic_map(meta.get("Map")):
        name = save_map_name(path, st)
        if name:
            meta["Map"] = name
    info["valid"] = meta is not None and info["error"] is None
    return info


def map_text(info) -> str:
    m = info.get("meta") or {}
    return m.get("Map") or "-"


def players_text(info) -> str:
    """[ReplayInfo.PlayersText]"""
    players = (info.get("meta") or {}).get("Players") or []
    if not players:
        return "-"
    out = []
    for p in players:
        name = p.get("Name") or ("플레이어" if p.get("Human") else "컴퓨터")
        out.append(name + (f"({p['Nation']})" if p.get("Nation") else ""))
    return " vs ".join(out)


def duration_text(info) -> str:
    """[ReplayInfo.DurationText]"""
    sec = int((info.get("meta") or {}).get("DurationSeconds") or 0)
    return "-" if sec <= 0 else f"{sec // 60:02d}:{sec % 60:02d}"


def when(info) -> float:
    """[ReplayInfo.When] 기록 시각(Recorded) — 없으면 파일 시각"""
    rec = (info.get("meta") or {}).get("Recorded")
    if rec:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                return time.mktime(time.strptime(rec[:19], fmt))
            except ValueError:
                pass
    return info["modified"]


def folders(game_dir) -> list:
    """[ReplayLibrary.Folders]"""
    return [replay_folder()] + ([Path(game_dir) / "Replays"] if game_dir else [])


def scan(game_dir) -> list:
    """[ReplayLibrary.Scan] 최신 순"""
    seen, out = set(), []
    for folder in folders(game_dir):
        if not folder.is_dir():
            continue
        for f in folder.glob("*" + REPLAY_EXT):
            key = os.path.normcase(str(f.resolve()))
            if key in seen:
                continue
            seen.add(key)
            try:
                out.append(describe(f))
            except OSError:
                pass
    return sorted(out, key=when, reverse=True)


def check_playable(info, game_dir):
    """[ReplayEngine.Play] 의 확인: 파일 구조, 같은 게임 실행 파일(SHA-256), 시작 상태."""
    if not info["valid"]:
        raise EslError("재생할 수 없는 파일입니다.\n" + (info["error"] or ""))
    try:
        sections = read_sections(info["path"])
    except (OSError, EslError) as exc:
        raise EslError(f"리플레이 파일 검증 실패\n{exc}") from None
    want = (info["meta"] or {}).get("GameExeSha256")
    if game_dir and want:
        current = sha256_file(Path(game_dir) / GAME_EXE)
        if current.lower() != str(want).lower():
            raise EslError("이 리플레이는 다른 버전의 게임 실행 파일로 기록되었습니다.\n같은 ESL 버전에서만 재생할 수 있습니다.")
    if TAG_INITIAL_STATE not in sections:
        raise EslError("시작 상태가 없는 리플레이라 재생할 수 없습니다.")


# ── 전적 사이트 업로드 [ArenaUpload.Inspect] ─────────────────────────────────
MAX_UPLOAD = 32 * 1024 * 1024


def inspect(path) -> str | None:
    """None = 올림. 아니면 올리지 않는 이유(size·format·single·computer). 인터넷 대전(TagInfo 'net=1')이고 사람이 둘 이상."""
    try:
        size = Path(path).stat().st_size
    except OSError:
        return "size"
    if size <= 0 or size > MAX_UPLOAD:
        return "size"
    try:
        with open(path, "rb") as f:
            meta = read_meta(f)
        sections = read_sections(path)
    except (OSError, EslError):
        return "format"
    info = sections.get(TAG_INFO, b"").decode("ascii", errors="replace")
    if not any(line.strip() == "net=1" for line in info.split("\n")):
        return "single"
    names = {str(p.get("Name")).strip().lower() for p in meta.get("Players") or []
             if isinstance(p, dict) and p.get("Human") and str(p.get("Name") or "").strip()}
    return None if len(names) >= 2 else "computer"


# ── DxWnd 설정 [WideScreen.PrepareDxWnd]·[WindowMode] ─────────────────────────
ADAPTIVE_RATIO = 0x800
WINDOW_KEYS = ("coord", "posx", "posy", "sizx", "sizy", "flag", "flagg", "flagi")
WIDE_W, WIDE_H = 1024, 600


def _ansi() -> str:
    return "mbcs" if os.name == "nt" else "cp949"       # 원본 Encoding.Default


def _read_ini(path) -> str:
    with open(path, encoding=_ansi(), newline="") as f:      # 줄 끝(\r\n)을 그대로
        return f.read()


def _write_ini(path, text: str):
    with open(path, "w", encoding=_ansi(), newline="") as f:
        f.write(text)


def _target_id(text: str):
    for m in re.finditer(r"(?im)^path(\d+)=(.*)$", text):
        p = m.group(2).strip()
        if p.lower().endswith("\\" + GAME_EXE.lower()) or p.lower() == GAME_EXE.lower():
            return m.group(1)
    return None


def _find(text, key, id_):
    return re.search(r"(?im)^" + key + id_ + r"=(-?\d+)", text)


def prepare_dxwnd(game_dir, on=True):
    """[WideScreen.PrepareDxWnd] 게임 대상에 ADAPTIVERATIO(flagp 0x800) — 창 비율이 게임 화면 크기를 따른다.
    끄면(on=False, 16:9 늘리기) dxwnd.ini 의 sizx:sizy 를 따른다."""
    ini = Path(game_dir) / "dxwnd" / "dxwnd.ini"
    try:
        if not ini.is_file():
            return
        text = _read_ini(ini)
        changed = False
        for m in list(re.finditer(r"(?im)^path(\d+)=(.*)$", text)):
            p = m.group(2).strip()
            if not (p.lower().endswith("\\" + GAME_EXE.lower()) or p.lower() == GAME_EXE.lower()):
                continue
            f = re.search(r"(?im)^flagp" + m.group(1) + r"=(-?\d+)", text)
            if not f:
                continue
            v = int(f.group(1))
            nv = v | ADAPTIVE_RATIO if on else v & ~ADAPTIVE_RATIO
            if nv == v:
                continue
            text = text[:f.start(1)] + str(nv) + text[f.end(1):]
            changed = True
        if not changed:
            return
        backup = Path(str(ini) + ".esl-backup")
        if not backup.exists():
            shutil.copyfile(ini, backup)
        _write_ini(ini, text)
        log(f"DxWnd 창 비율을 {'게임 화면' if on else '16:9'}에 맞추도록 설정했습니다 (원본: dxwnd.ini.esl-backup).")
    except (OSError, ValueError) as exc:
        log(f"DxWnd 설정 실패: {exc}")


def work_area() -> tuple:
    """주 모니터 작업 영역 (작업 표시줄 제외) — 원본 Screen.PrimaryScreen.WorkingArea"""
    if os.name == "nt":
        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
        r = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):    # SPI_GETWORKAREA
            return r.r - r.l, r.b - r.t
    return 1920, 1040


def stretched(s: dict) -> bool:
    """[WindowMode.Stretched] 800×600 화면을 16:9 로 늘려 표시 (와이드가 먼저)."""
    return bool(s.get("stretch")) and not s.get("wide")


def client_size(s: dict, area=None) -> tuple:
    """[WindowMode.ClientSize] 고른 배율, 모니터보다 크면 작업 영역에 맞춰 줄임. 늘리기는 16 과 9 의 배수로 정확히 16:9."""
    aw, ah = area or work_area()
    scale = max(50, min(400, int(s.get("window_scale", 150))))
    if stretched(s):
        n = min(round(600 * scale / 900), (aw - 20) // 16, (ah - 44) // 9)
        return n * 16, n * 9
    w, h = (WIDE_W if s.get("wide") else 800), 600
    k = min(scale / 100.0, min((aw - 20) / w, (ah - 44) / h))
    return int(w * k), int(h * k)


def apply_window_mode(game_dir, s: dict, area=None):
    """[WindowMode.Apply] dxwnd.ini 의 게임 대상 창 위치·크기·테두리. 원래 값은 dxwnd.ini.esl-window 에 두고 끄면 되돌린다.
    16:9 늘리기: 게임은 800×600 그대로, DxWnd 가 sizx:sizy(16:9) 비율로 늘린다."""
    ini = Path(game_dir) / "dxwnd" / "dxwnd.ini"
    saved = Path(str(ini) + ".esl-window")
    windowed, stretch = bool(s.get("windowed")), stretched(s)
    custom = windowed or stretch
    if custom or s.get("wide") or saved.exists():
        prepare_dxwnd(game_dir, not stretch)
    try:
        if not ini.is_file():
            if custom:
                log("창모드: dxwnd.ini가 없어 적용하지 못했습니다.")
            return
        if not custom and not saved.exists():
            return
        text = _read_ini(ini)
        before, id_ = text, _target_id(text)
        if id_ is None:
            log("창모드: dxwnd.ini에서 게임 설정을 찾지 못했습니다.")
            return
        original = {}
        if saved.exists():
            for line in saved.read_text(encoding="utf-8", errors="replace").splitlines():
                k, _, v = line.partition("=")
                if k in WINDOW_KEYS and re.fullmatch(r"-?\d+", v.strip() or "x"):
                    original[k] = int(v)
        if len(original) != len(WINDOW_KEYS):
            if not custom:
                log("창모드: 저장해 둔 원래 설정을 읽지 못해 그대로 둡니다.")
                return
            original = {}
            for k in WINDOW_KEYS:
                m = _find(text, k, id_)
                if not m:
                    log(f"창모드: dxwnd.ini에 {k} 값이 없어 적용하지 않습니다.")
                    return
                original[k] = int(m.group(1))
            saved.write_text("\r\n".join(f"{k}={original[k]}" for k in WINDOW_KEYS) + "\r\n", encoding="utf-8")
        v = dict(original)
        if windowed:
            w, h = client_size(s, area)
            v.update(coord=1, sizx=w, sizy=h)
            v["flagg"] &= ~0x8
            v["flagi"] &= ~0x8000
            v["flag"] = v["flag"] | 0x4 if s.get("lock_mouse", True) else v["flag"] & ~0x4
            log(f"창모드 {w}x{h}")
        if stretch:
            v["flagg"] |= 0x10                             # 비율 유지
            if not windowed:
                v.update(coord=3, sizx=1600, sizy=900)     # 전체 화면에서는 비율만 쓰인다
            log("800x600 화면을 16:9로 늘림")
        for k in WINDOW_KEYS:
            m = _find(text, k, id_)
            if m:
                text = text[:m.start(1)] + str(v[k]) + text[m.end(1):]
        if text != before:
            _write_ini(ini, text)
        if not custom:
            saved.unlink()
            log("전체 화면 설정으로 되돌렸습니다.")
    except (OSError, ValueError) as exc:
        log(f"창모드 설정 실패: {exc}")


# ── 게임 안 DLL 불러오기 (원본 GameSession.Inject 대신) ───────────────────────
def loader_path() -> Path:
    return bundled("esl_loader", LOADER_NAME)


def engine_source() -> Path:
    return bundled("esl_bin", "esl_menu.dll")


def is_loader(data: bytes) -> bool:
    return LOADER_MARK in data or any(m in data for m in OTHER_LOADER_MARKS)


def install_loader(directory) -> Path:
    """게임 폴더에 wsock32.dll(불러오기)을 놓는다. 원래 것(ESL 배포물의 IPXWrapper)은 wsock32_org.dll 로 두고 넘긴다.
    ESL_ENGINE 없이 뜬 게임(원본 ESL 런처·직접 실행)에서는 아무 일도 하지 않는다."""
    directory = Path(directory)
    ours = loader_path()
    if not ours.is_file():
        raise EslError("조선의반격 구성 파일이 없습니다 (esl_loader). 통합런처를 다시 설치해 주세요.")
    data, target, kept = ours.read_bytes(), directory / LOADER_NAME, directory / LOADER_ORIGINAL
    try:
        if target.is_file():
            current = target.read_bytes()
            if current == data:
                return target
            if not is_loader(current) and not kept.exists():
                os.replace(target, kept)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except OSError as exc:
        raise EslError(f"게임 폴더에 파일을 쓸 수 없습니다: {exc}") from None
    return target


def engine_copy() -> Path:
    """esl_menu.dll 을 %LOCALAPPDATA%\\ESL\\bin\\esl_menu-<해시12>.dll 로 (원본 ExtractHookDll 과 같은 곳 — 게임이 쥐고 있어도 업데이트를 막지 않음)."""
    src = engine_source()
    if not src.is_file():
        raise EslError("조선의반격 게임 안 DLL(esl_menu.dll)이 없습니다. 통합런처를 다시 설치해 주세요.")
    data = src.read_bytes()
    out = data_dir() / "bin" / f"esl_menu-{hashlib.sha256(data).hexdigest()[:12]}.dll"
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, out)
    return out


# [GameConfig] 게임 설정 파일 config.hq = 게임 메모리 0x669590 의 설정 블록 그대로(468바이트). +8 = 배경음악 켬
# (전투 시작이 1일 때만 음악을 튼다), +12 = 지금 틀고 있음. 배포된 게임 폴더는 0 이라 배경음악이 나오지 않았다.
CONFIG_FILE, CONFIG_SIZE, CONFIG_MUSIC, CONFIG_PLAYING = "config.hq", 468, 8, 12


def set_music(game_dir, on: bool) -> bool:
    """[GameConfig.SetMusic] 게임을 띄우기 전에 배경음악 설정을 옵션값으로. 파일이 없으면(게임이 기본값 = 켬 으로 만든다)·
    크기가 다르면(모르는 판) 건드리지 않는다. 바꿨으면 True."""
    path = Path(game_dir) / CONFIG_FILE
    try:
        data = bytearray(path.read_bytes())
        if len(data) != CONFIG_SIZE:
            return False
        want = (1 if on else 0).to_bytes(4, "little")
        if data[CONFIG_MUSIC:CONFIG_MUSIC + 4] == want and data[CONFIG_PLAYING:CONFIG_PLAYING + 4] == want:
            return False
        data[CONFIG_MUSIC:CONFIG_MUSIC + 4] = want
        data[CONFIG_PLAYING:CONFIG_PLAYING + 4] = want
        path.write_bytes(bytes(data))
        log(f"배경음악 설정: {'켬' if on else '끔'} (config.hq)")
        return True
    except OSError as exc:
        log(f"배경음악 설정 실패: {exc}")
        return False


def environment(game_dir, s: dict, play_replay=None, session=None, engine=None, version="") -> dict:
    """[GameSession.Start]·[LauncherContext.StartGame] 가 게임에 물려주는 환경 변수 (주입된 DLL 이 읽음) + 불러오기용."""
    exe = Path(game_dir) / GAME_EXE
    try:
        sha = sha256_file(exe)
    except OSError as exc:
        log(f"게임 해시 계산 실패: {exc}")
        sha = ""
    w, h = client_size(s)
    env = {
        "ESL_REPLAY_RECORD": "1" if s.get("record", True) else "0",
        "ESL_REPLAY_DIR": str(replay_folder()),
        "ESL_LAUNCHER_VERSION": version,
        "ESL_GAME_SHA256": sha,
        "ESL_WINDOW_SIZE": f"{w}x{h}",
        "ESL_WINDOW_LOCK": "1" if s.get("lock_mouse", True) else "0",
        "ESL_REPLAY_SPEED": str(int(s.get("replay_speed", 100))),
        "ESL_HERO_PROFILE": "1" if s.get("hero_profile", True) else "0",
        "ESL_NET_SERVER": "rtsarena" if s.get("match_server") == "rtsarena" else "chungmugong",     # [Program] esl_net.c 가 읽음
        # 불러오기(esl_loader)가 읽는다 — 원본 런처에는 없음
        "ESL_ENGINE": str(engine or ""),
        "ESL_SKIP_INTRO": "1" if s.get("skip_intro", True) else "0",
        "ESL_WIDE": "1" if s.get("wide") else "0",
    }
    if play_replay:
        env["ESL_REPLAY_PLAY"] = str(play_replay)
    if session:
        env["ESL_SESSION"] = str(session)
    return env


# ── 게임 ↔ 런처 신호 (이름 있는 이벤트) ───────────────────────────────────────
EVENT_MODIFY_STATE, SYNCHRONIZE = 0x0002, 0x00100000


def _open_event(name: str, access: int):
    if os.name != "nt":
        return None
    k = ctypes.windll.kernel32
    k.OpenEventW.restype = ctypes.c_void_p
    h = k.OpenEventW(access, False, name)
    return h or None


def request_play(pid: int, replay) -> bool:
    """[GameSession.RequestPlay] 실행 중인 게임에 재생 요청 — 게임이 메인 메뉴에 있을 때 시작된다."""
    h = _open_event(f"Local\\ESL.Launcher.PlayReplay.{pid}", EVENT_MODIFY_STATE)
    if not h:
        return False
    k = ctypes.windll.kernel32
    try:
        data_dir().mkdir(parents=True, exist_ok=True)
        (data_dir() / f"play-request-{pid}.txt").write_bytes(
            b"\xff\xfe" + str(Path(replay).resolve()).encode("utf-16-le"))     # 원본 Encoding.Unicode (BOM 포함)
        k.SetEvent(ctypes.c_void_p(h))
    finally:
        k.CloseHandle(ctypes.c_void_p(h))
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(int(pid))
    except Exception:  # noqa: BLE001
        pass
    log(f"리플레이 재생 요청: {replay}")
    return True


def listen_open_replays(pid: int, alive, on_open):
    """[GameSession.Listen] 게임 메뉴의 '리플레이' 단추 → 이벤트 Local\\ESL.Launcher.OpenReplays.<pid> → on_open().
    이벤트는 esl_menu.dll 이 만든다 (게임이 메인 메뉴에 온 뒤) — 나올 때까지 기다린다."""
    if os.name != "nt":
        return
    k = ctypes.windll.kernel32
    name = f"Local\\ESL.Launcher.OpenReplays.{pid}"

    def run():
        h = None
        deadline = time.time() + 180
        while alive() and not h and time.time() < deadline:
            h = _open_event(name, SYNCHRONIZE)
            if not h:
                time.sleep(0.5)
        if not h:
            if alive():
                log("리플레이 버튼 신호를 찾지 못했습니다(메뉴 확장 미설치).")
            return
        try:
            while alive():
                if k.WaitForSingleObject(ctypes.c_void_p(h), 500) == 0:
                    on_open()
        finally:
            k.CloseHandle(ctypes.c_void_p(h))

    threading.Thread(target=run, daemon=True, name="esl-replay-button").start()


# ── 게임 실행 [GameSession.Start] ─────────────────────────────────────────────
class Game:
    """실행 중인 게임 하나 — 통합런처 app.running 에 들어가는 손잡이 (poll()·pid)."""

    def __init__(self, proc, session: Path):
        self.proc, self.session = proc, session
        self.pid = proc.pid
        self.trace = None                  # start() 가 넣는 LaunchTrace

    def poll(self):
        return self.proc.poll()

    def alive(self) -> bool:
        return self.proc.poll() is None

    def engine_result(self) -> str:
        try:
            return (self.session / "engine.txt").read_text(encoding="ascii", errors="replace").strip()
        except OSError:
            return ""


def sessions_root() -> Path:
    return data_dir() / "arena"


def start(game_dir, s: dict, play_replay=None, version="") -> Game:
    """[GameSession.Start] DxWnd 설정 → 불러오기·DLL 준비 → 환경 변수와 함께 게임 실행."""
    game_dir = Path(game_dir)
    exe = game_dir / GAME_EXE
    if not exe.is_file():
        raise EslError(f"{GAME_EXE} 를 찾지 못했습니다: {game_dir}")
    replay_folder().mkdir(parents=True, exist_ok=True)
    apply_window_mode(game_dir, s)
    engine = engine_copy()
    install_loader(game_dir)
    session = sessions_root() / time.strftime("%Y%m%d-%H%M%S")
    session.mkdir(parents=True, exist_ok=True)
    for old in sorted(p for p in sessions_root().iterdir() if p.is_dir())[:-10]:
        shutil.rmtree(old, ignore_errors=True)
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    env.pop("ESL_REPLAY_PLAY", None)
    trace = LaunchTrace(game_dir)
    trace.compat_layer = env.pop("__COMPAT_LAYER", "")     # 런처 파일에 걸린 호환성 설정이 게임에 이어지지 않게
    env.update(environment(game_dir, s, play_replay, session, engine, version))
    try:
        proc = subprocess.Popen([str(exe)], cwd=str(game_dir), env=env)
    except OSError as exc:
        raise EslError(f"게임을 실행하지 못했습니다: {exc}") from None
    log(f"게임 실행 pid={proc.pid} (통합런처)")
    game = Game(proc, session)
    trace.pid, game.trace = proc.pid, trace
    return game


# ── 게임이 바로 끝날 때 [GameInstance·LaunchTrace] ────────────────────────────
# 게임은 시작할 때(0x4637E0) "조선의반격" 이라는 공유 메모리를 만들고, 이미 있으면 안내 없이 종료 코드 0 으로 끝난다.
# [HQ]Syw2plus.exe 와 맵 에디터(Map edit3.exe)도 같은 이름을 쓴다. A 함수에 넘기는 바이트 그대로 (CP949).
MAPPING_NAME = bytes((0xC1, 0xB6, 0xBC, 0xB1, 0xC0, 0xC7, 0xB9, 0xDD, 0xB0, 0xDD))
SELF_EXIT_SECONDS = 10
EXIT_MEANINGS = {
    0: "오류 없이 스스로 종료", 1: "다른 프로그램이 끝냈을 수 있음",
    0xEE: "ESL 모드 초기화 실패", 0xEF: "ESL 모드 초기화 중 오류", 0xE501: "ESL 모드 실행 확인 실패",
    0xC0000005: "잘못된 메모리 접근", 0xC000007B: "맞지 않는 DLL", 0xC0000135: "필요한 DLL이 없음",
    0xC0000138: "DLL 버전이 맞지 않음", 0xC0000139: "DLL 버전이 맞지 않음", 0xC0000142: "DLL 초기화 실패",
    0xC0000022: "접근이 거부됨", 0xC0000409: "프로그램 내부 오류", 0xC0000428: "서명 확인에 막힘",
}


def game_held() -> bool:
    """지금 게임을 켜면 스스로 끝나는 상태인가 (같은 이름의 공유 메모리가 있는가)."""
    if os.name != "nt":
        return False
    k = ctypes.WinDLL("kernel32")
    k.OpenFileMappingA.restype = ctypes.c_void_p
    k.OpenFileMappingA.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_char_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenFileMappingA(6, 0, MAPPING_NAME)             # FILE_MAP_READ | FILE_MAP_WRITE
    if h:
        k.CloseHandle(h)
    return bool(h)


def held_after(seconds: float) -> bool:
    """방금 끝난 게임이 정리되는 동안 기다린다. 그래도 남아 있으면 True."""
    end = time.monotonic() + seconds
    while game_held():
        if time.monotonic() >= end:
            return True
        time.sleep(0.1)
    return False


def other_games(except_pid=0, lister=None, path_of=None) -> list:
    """켜져 있는 같은 계열 프로그램 [(pid, 이름, 경로)] — ESL·HQ 판 게임, 맵 에디터."""
    from arena_core import procs
    if lister is None:
        if not procs.WINDOWS:
            return []
        lister = procs._snapshot
    path_of = path_of or procs._path
    return [(pid, name, path_of(pid)) for pid, name in lister()
            if pid != except_pid and ("syw2plus" in name.lower() or name.lower().startswith("map edit"))]


def game_labels(games) -> str:
    return ", ".join(dict.fromkeys(name + (" (맵 에디터)" if "map edit" in name.lower() else "") for _, name, _ in games))


def core_error(game_dir, pid) -> str:
    """ESL 코어([ESL]Syw2plus.dll)가 시작에 실패하면 게임 폴더 ESL_error.log 에 남기는 "pid=N owner=8 error=…" 의 까닭. 없으면 ""."""
    try:
        text = (Path(game_dir) / "ESL_error.log").read_bytes()[-16384:].decode("cp949", "replace")
    except OSError:
        return ""
    found = ""
    for line in text.splitlines():
        if line.startswith(f"pid={pid} "):
            found = line.partition("error=")[2].strip() or line.strip()
    return found


class LaunchTrace:
    """게임을 한 번 실행하는 동안 본 것 — 게임이 메인 메뉴 전에 끝났을 때 까닭을 알려 주고 에러리포트에 담는다."""

    def __init__(self, game_dir):
        self.game_dir, self.pid, self.compat_layer = Path(game_dir), 0, ""
        self.started, self.clock = time.strftime("%Y-%m-%d %H:%M:%S"), time.monotonic()
        self.held_before, self.others_before = game_held(), other_games()
        self.held_after, self.others_after = False, []
        self.seconds = self.code = None
        self.core_error = self.engine = ""

    def exited(self, code, engine=""):
        """게임이 끝난 직후. engine = 게임 안 DLL 결과(Game.engine_result) — 비어 있으면 메인 메뉴에 오지 못했다."""
        self.seconds, self.engine = time.monotonic() - self.clock, engine
        self.code = None if code is None else code & 0xFFFFFFFF
        self.core_error = core_error(self.game_dir, self.pid)
        self.held_after, self.others_after = game_held(), other_games(self.pid)

    @property
    def early(self) -> bool:
        return self.seconds is not None and not self.engine

    @property
    def self_exit(self) -> bool:
        return self.early and self.code == 0 and not self.core_error and self.seconds < SELF_EXIT_SECONDS

    @property
    def problem(self) -> bool:
        """메인 메뉴 전에 끝났고, 사용자가 직접 닫은 것(시간이 지난 뒤 종료 코드 0)도 아니다."""
        return self.early and (self.self_exit or self.code != 0 or bool(self.core_error))

    def reason(self) -> str:
        if self.core_error:
            return "게임의 ESL 모드가 시작을 멈췄습니다.\n" + self.core_error
        if self.code is None:
            return "게임이 바로 종료되었습니다. (종료 코드를 읽지 못함)"
        if self.self_exit and (self.held_before or self.held_after):
            others = self.others_after or self.others_before
            if others:
                return "같은 계열 프로그램이 이미 켜져 있어 게임이 스스로 종료되었습니다: " + game_labels(others)
            return "게임이 이미 켜져 있다는 표시가 윈도우에 남아 있어 게임이 스스로 종료되었습니다. PC를 다시 시작하면 지워집니다."
        code = str(self.code) if self.code < 0x10000 else f"0x{self.code:08X}"
        meaning = EXIT_MEANINGS.get(self.code)
        return f"게임이 바로 종료되었습니다. (종료 코드 {code}{' · ' + meaning if meaning else ''})"

    def text(self) -> str:
        def games(rows):
            return " / ".join(f"{name} pid {pid} {path}" for pid, name, path in rows) or "없음"

        def yes(held):
            return "있음" if held else "없음"
        out = [f"실행 시각: {self.started} · pid {self.pid}",
               f"이미 켜져 있다는 표시(공유 메모리 '조선의반격'), 실행 전: {yes(self.held_before)}",
               f"같은 계열 프로그램, 실행 전: {games(self.others_before)}",
               f"런처에 걸린 호환성 설정(__COMPAT_LAYER, 게임에는 넘기지 않음): {self.compat_layer or '없음'}"]
        if self.seconds is None:
            return "\n".join(out + ["아직 끝나지 않음"])
        code = "-" if self.code is None else f"{self.code} (0x{self.code:08X}) {EXIT_MEANINGS.get(self.code, '')}".rstrip()
        return "\n".join(out + [
            f"종료: {self.seconds:.1f}초 뒤 · 종료 코드 {code}",
            f"게임 안 DLL: {self.engine or '결과 없음 (메인 메뉴에 오기 전에 끝남)'}",
            f"ESL 모드 오류(ESL_error.log): {self.core_error or '없음'}",
            f"종료 뒤 표시: {yes(self.held_after)} · 같은 계열 프로그램: {games(self.others_after)}",
            "판단: " + (self.reason() if self.problem else "이상 없음")])


def compat_settings() -> str:
    """게임·런처 실행 파일에 걸린 호환성 모드·관리자 권한 설정 (AppCompatFlags\\Layers, 읽기만)."""
    if os.name != "nt":
        return "-"
    import winreg
    out = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            key = winreg.OpenKey(hive, r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers", 0,
                                 winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
        except OSError:
            continue
        with key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, value, _ = winreg.EnumValue(key, i)
                if any(x in os.path.basename(name).lower() for x in ("syw2plus", "rts-arena")):
                    out.append(f"{name} = {value}")
    return "\n".join(out) or "없음"


# ── 오류 종료 기록 [CrashNotice] — 게임 안 DLL(native/esl_crash.c)이 menu-hook.log 에 남기는 "crash:" 줄 ──
CRASH_MARK = " crash: "


def crash_lines(pid=None, log=None, limit=256 * 1024) -> list:
    """그 게임(pid)이 남긴 crash 줄들 (pid=None 이면 모든 게임 — "날짜 시각 pid=N 내용" 그대로). 없으면 [] = 정상 종료."""
    return marked_lines(CRASH_MARK, pid, log, limit)


def marked_lines(tag, pid=None, log=None, limit=256 * 1024) -> list:
    """menu-hook.log 끝부분에서 그 표시(" crash: "·" sync: ")가 있는 줄들."""
    path = Path(log) if log else data_dir() / "menu-hook.log"
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - limit))
            text = f.read().decode("cp949", "replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        if pid is None:
            if tag in line and " pid=" in line:
                out.append(line.strip())
        else:
            mark = f" pid={pid}{tag}"
            at = line.find(mark)
            if at >= 0:
                out.append(line[at + len(mark):].strip())
    return out


# ── 대전 동기 확인 — 게임 안 DLL(native/esl_replay.c syncWatch, ESL 0.5.21)이 게임 자체의 동기 검사 결과를 남긴다 ──
# 게임은 턴마다 난수 상태 4비트를 주고받아 다르면 "컴퓨터 간의 동기가 끊어졌습니다" 를 띄운다. DLL 은 그 검사를 프레임마다
# 물어 menu-hook.log 의 "sync:" 줄과 리플레이 기록 정보(screen=·sync=ok|lost|unknown·syncLostTick=…)에 적는다.
SYNC_MARK = " sync: "
SYNC_LOST = "OUT OF SYNC"


def sync_lines(pid=None, log=None) -> list:
    return marked_lines(SYNC_MARK, pid, log)


def sync_lost(lines) -> str:
    """동기가 어긋났다는 줄이 있으면 그 줄, 없으면 ""."""
    return next((x for x in lines if SYNC_LOST in x), "")


def replay_info(path) -> dict:
    """리플레이 기록 정보(TagInfo, "키=값" 줄들). 못 읽으면 {}."""
    try:
        text = read_sections(path).get(TAG_INFO, b"").decode("ascii", errors="replace")
    except (OSError, EslError):
        return {}
    return dict(line.split("=", 1) for line in text.split("\n") if "=" in line)


def sync_text(info: dict) -> str:
    """리플레이 기록 정보의 동기 결과를 한 줄로. 네트워크 경기가 아니면 ""."""
    if info.get("net") != "1":
        return ""
    screen = info.get("screen") or "화면 크기 기록 없음"
    state = info.get("sync")
    if state == "ok":
        return f"{screen} · 동기 유지 (검사 {info.get('syncChecks', '?')}번, 상대 {info.get('syncPlayers', '?')}명)"
    if state == "lost":
        return (f"{screen} · 동기 어긋남 — {info.get('syncLostTick', '?')}틱부터 (자리 {info.get('syncLostSlot', '?')}, "
                f"검사 {info.get('syncChecks', '?')}번)")
    return f"{screen} · 동기 기록 없음 (ESL 0.5.21 이전 기록이거나 확인하지 못함)"


def sync_report(game_dir, prefs: dict, limit=10) -> str:
    """에러리포트 '대전 동기 확인': 지금 화면 설정, 최근 네트워크 경기마다 화면 크기·동기 결과, 게임 안 DLL 의 sync 줄."""
    text = [f"지금 설정: 화면 {'1024x600 (와이드)' if prefs.get('wide') else '800x600 (16:9 늘리기)' if prefs.get('stretch') else '800x600'}, "
            f"장수 프로필 {'켬' if prefs.get('hero_profile', True) else '끔'}, 배경음악 {'켬' if prefs.get('music', True) else '끔'}, 대전 서버 {prefs.get('match_server', '?')}",
            "게임은 턴마다 난수 상태 4비트를 서로 비교한다 (다르면 '컴퓨터 간의 동기가 끊어졌습니다'). 아래는 그 검사의 기록이다.",
            "최근 네트워크 경기 (리플레이 기록 정보):"]
    rows = []
    for info in scan(game_dir) if game_dir else []:
        if len(rows) >= limit:
            break
        if not info.get("valid"):
            continue
        line = sync_text(replay_info(info["path"]))
        if line:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(when(info)))
            rows.append(f"  {stamp} · {map_text(info)} · {players_text(info)} · {duration_text(info)} · {line}")
    text += rows or ["  (없음)"]
    lines = sync_lines()[-40:]
    text.append("게임 안 DLL 기록 (menu-hook.log 의 sync 줄):")
    text += ["  " + x for x in lines] or ["  (없음)"]
    return "\n".join(text)


def crash_summary(lines) -> str:
    """화면에 보일 한 줄 [CrashNotice.Summary]. 줄이 없으면 ""."""
    if not lines:
        return ""
    first = lines[0]
    where = first.split(" at ", 1)[1] if " at " in first else first
    where = where.split(", thread", 1)[0]
    return f"게임이 오류로 꺼졌습니다 ({where})."


def crash_files(game_dir=None, limit=12) -> list:
    """오류 종료 때 남는 파일들: 게임 안 DLL 이 둔 시작 세이브(ESL\\crash), 그래픽 래퍼·Windows 의 덤프(CrashDumps),
    ESL 코어의 ESL_error.log. [(경로, 크기, 수정 시각)] 새것부터."""
    spots = [(data_dir() / "crash", lambda n: True)]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        spots.append((Path(local) / "CrashDumps", lambda n: "syw2plus" in n))
    if game_dir:
        spots.append((Path(game_dir) / "CrashDumps", lambda n: True))
        spots.append((Path(game_dir), lambda n: n.endswith(".dmp") or n == "esl_error.log"))
    found = []
    for spot, wanted in spots:
        try:
            entries = list(spot.iterdir())
        except OSError:
            continue
        for f in entries:
            try:
                if f.is_file() and wanted(f.name.lower()):
                    st = f.stat()
                    found.append((f, st.st_size, st.st_mtime))
            except OSError:
                continue
    found.sort(key=lambda x: -x[2])
    return found[:limit]
