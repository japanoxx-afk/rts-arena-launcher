"""임팩트 오브 파워 배경음악 DLL(_inmm.dll) 설정 — 게임이 뜰 때마다 나오던 오류 창을 없앤다.

iop.exe 는 WINMM.dll 대신 _inmm.dll(irori, 2.38 — CD 음악을 BGM\\Track*.wav 로 대신 재생)을 불러온다.
이 DLL 은 시작할 때 레지스트리 HKCU\\Software\\irori\\_inmm.dll 을 읽고 (_inmm.dll 0x10009190):
    키가 없음                         → "No registry information. Quit the program and execute _inmmcnf.exe."
    Version 이 0x235~0x238 이 아님    → "Registry information is old." / "This _inmm.dll is old version."
    Enabled·SE_Priority 값이 없음     → "Registry information is invalid. Quit the program and execute _inmmcnf.exe."
    SE_Priority 가 0~3 이 아님        → "The value of SE_Priority is invalid."
    Enabled = 0                       → 조용히 끔 (음악 없음)
그리고 _inmmserv(재생 프로그램 경로)를 실행한다 — 실행하지 못하면 "Cannot execute _inmmserv.exe."
오류 창을 닫으면 게임은 뜨지만 음악이 나오지 않는다.

원래는 DGGL(두기의 고전게임 런처)이 게임 폴더의 DOOGIE\\_inmm.reg 를 넣어 주었다. 통합런처로 설치하면 아무도 넣지
않고, 다른 프로그램이 일부만 적어 둔 PC 에서는 'invalid' 창이 뜬다. 그래서 게임 시작 전에 모자라거나 잘못된 값만 채운다:
  - 기준 값 = 게임 폴더 DOOGIE\\_inmm.reg (있으면), 없으면 아래 DEFAULTS (같은 내용).
  - 이미 있는 올바른 값은 건드리지 않는다 (같은 DLL 을 쓰는 다른 게임과 함께 쓰는 설정이라서).
  - _inmmserv 가 가리키는 파일이 없으면 게임 폴더의 DOOGIE\\_inmmserv.exe 로. 그것도 없고 Enabled 가 없으면 Enabled=0.
HKCU 만 쓴다 (관리자 권한·시스템 파일과 무관).
"""
from __future__ import annotations

import ntpath
import os
import re
from pathlib import Path

KEY = r"Software\irori\_inmm.dll"
PLAYER = KEY + r"\Player"
SERVER = r"DOOGIE\_inmmserv.exe"
VERSION_MIN, VERSION_MAX = 0x235, 0x238

# DGGL 의 IOP_Win\DOOGIE\_inmm.reg 와 같은 값
DEFAULTS = {
    KEY: {"Version": 0x238, "_inmmserv": SERVER, "WA_Path": "", "WA_Hide": 0, "WA_SkipWaveOutCheck": 0,
          "SMX_Path": "", "SMX_Hide": 0, "DCDP_Path": "", "DCDP_Hide": 0, "DCDP_SkipWaveOutCheck": 0,
          "DCDP_EmulatePositionFunc": 1, "Lilith_Path": "", "Lilith_Hide": 0, "ErrDispLevel": 2, "ErrLogLevel": 3,
          "LogName": "_inmm.log", "NoticeLogged": 0, "SE_Priority": 1, "Enabled": 1},
    PLAYER: {"FileMask0": "*.wav", "Player0": 6, "FileMask1": "*.mp3", "Player1": 6, "FileMask2": "*.mid|*.rmi",
             "Player2": 1, "FileMask3": "", "Player3": 0, "FileMask4": "", "Player4": 0, "FileMask5": "", "Player5": 0,
             "default": 2, "cdplayer": 1, "cddrive": 0},
}


def parse_reg(text: str) -> dict:
    """.reg 글에서 HKCU\\Software\\irori\\_inmm.dll (과 그 아래 키)의 값만 {키: {이름: 값}}."""
    out, current = {}, None
    for line in text.splitlines():
        line = line.strip()
        m = re.fullmatch(r"\[HKEY_CURRENT_USER\\(.+)\]", line, re.I)
        if m:
            path = m.group(1)
            current = None
            if path.lower() == KEY.lower():
                current = KEY
            elif path.lower().startswith(KEY.lower() + "\\"):
                current = KEY + path[len(KEY):]
            if current:
                out.setdefault(current, {})
            continue
        if current is None:
            continue
        m = re.fullmatch(r'"((?:[^"\\]|\\.)*)"=(.*)', line)
        if not m:
            continue
        name, raw = m.group(1).replace('\\"', '"').replace("\\\\", "\\"), m.group(2).strip()
        if raw.lower().startswith("dword:"):
            try:
                out[current][name] = int(raw[6:], 16)
            except ValueError:
                pass
        elif len(raw) >= 2 and raw[0] == raw[-1] == '"':
            out[current][name] = raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return out


def wanted(game_dir) -> dict:
    """기준 값: DEFAULTS 위에 게임 폴더 DOOGIE\\_inmm.reg 를 덮은 것."""
    want = {k: dict(v) for k, v in DEFAULTS.items()}
    path = Path(game_dir or "", "DOOGIE", "_inmm.reg")
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("cp949", "replace")
        for key, values in parse_reg(text).items():
            want.setdefault(key, {}).update(values)
    except (OSError, UnicodeError):
        pass
    return want


class Registry:
    """HKCU 읽기·쓰기 (시험에서는 가짜로 바꾼다)."""

    def read(self, key) -> dict | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as h:
                out, i = {}, 0
                while True:
                    try:
                        name, value, _kind = winreg.EnumValue(h, i)
                    except OSError:
                        return out
                    out[name] = value
                    i += 1
        except OSError:
            return None

    def write(self, key, name, value):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as h:
            if isinstance(value, int):
                winreg.SetValueEx(h, name, 0, winreg.REG_DWORD, value)
            else:
                winreg.SetValueEx(h, name, 0, winreg.REG_SZ, str(value))


def _server_ok(game_dir, value) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    if ntpath.isabs(value):
        return Path(value).is_file()
    return Path(game_dir or "", *[part for part in re.split(r"[\\/]", value) if part]).is_file()   # 게임 폴더 기준


def _int(value, low, high) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def uses_inmm(game_dir) -> bool:
    return Path(game_dir or "", "_inmm.dll").is_file()


def ensure(game_dir, registry=None) -> str:
    """모자라거나 잘못된 값만 채운다. 한 일을 글로 돌려준다 ('' = 해당 없음)."""
    if registry is None:
        if os.name != "nt":
            return ""
        registry = Registry()
    if not uses_inmm(game_dir):
        return ""
    want = wanted(game_dir)
    have = registry.read(KEY)
    created = have is None
    have = have or {}
    fixed = []

    def put(key, name, value):
        registry.write(key, name, value)
        fixed.append(name)

    if not _int(have.get("Version"), VERSION_MIN, VERSION_MAX):
        put(KEY, "Version", VERSION_MAX)
    if not _int(have.get("SE_Priority"), 0, 3):
        value = want[KEY].get("SE_Priority", 1)
        put(KEY, "SE_Priority", value if _int(value, 0, 3) else 1)
    server = have.get("_inmmserv")
    if not _server_ok(game_dir, server):
        if _server_ok(game_dir, SERVER):
            put(KEY, "_inmmserv", SERVER)
            server = SERVER
        elif "_inmmserv" not in have:
            put(KEY, "_inmmserv", want[KEY].get("_inmmserv", SERVER))
    if not isinstance(have.get("Enabled"), int):
        put(KEY, "Enabled", 1 if _server_ok(game_dir, server) else 0)      # 재생 프로그램이 없으면 조용히 끔
    for name, value in want[KEY].items():
        if name not in have and name not in fixed:
            put(KEY, name, value)
    player = registry.read(PLAYER) or {}
    for name, value in want.get(PLAYER, {}).items():
        if name not in player:
            put(PLAYER, name, value)
    if not fixed:
        return "_inmm 설정 정상"
    return ("_inmm 설정을 새로 만듦" if created else "_inmm 설정 고침") + f" ({len(fixed)}개: {', '.join(fixed[:6])}" \
        + ("…" if len(fixed) > 6 else "") + ")"


def status(game_dir, registry=None) -> str:
    """진단 리포트용 한 줄."""
    if registry is None:
        if os.name != "nt":
            return "_inmm: (Windows 아님)"
        registry = Registry()
    if not uses_inmm(game_dir):
        return "_inmm: 게임 폴더에 _inmm.dll 없음"
    have = registry.read(KEY)
    if have is None:
        return "_inmm: 레지스트리 설정 없음"
    version = have.get("Version")
    server = have.get("_inmmserv")
    shown = hex(version) if isinstance(version, int) else repr(version)
    return (f"_inmm: Version={shown} Enabled={have.get('Enabled')!r} "
            f"SE_Priority={have.get('SE_Priority')!r} _inmmserv={server!r} "
            f"({'있음' if _server_ok(game_dir, server) else '파일 없음'})")
