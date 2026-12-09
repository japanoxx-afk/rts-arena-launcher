"""태조왕건 설치 정보(레지스트리) — '게임 설치가 잘못 되었습니다. 다시 인스톨 하세요.' 창을 없앤다.

WangGun.exe 는 시작할 때 (0x451A60) HKLM\\Software\\TRIGGER\\Wang 을 열어 GamePath 를 읽고 그 폴더로 작업 폴더를 옮긴다.
키나 GamePath 가 없으면 0x451BD5 → 위 메시지 창을 띄우고 끝난다 (2026-12-07 사용자 리포트 20261207-235834-b811c5:
D:\\WangGun 에 압축만 풀어 둔 PC). 그 밖의 값(GameSpeed·BGM 등)은 KAURI.dll 이 읽고, GameVer·TitleNO 는 버전 표시에 쓴다.

원래는 설치 프로그램이나 DGGL(두기의 고전게임 런처)이 게임 폴더의 DOOGIE\\_WangGun.reg 를 넣어 주었다 ("GamePath"="%path%").
통합런처로 압축만 풀면 아무도 넣지 않는다. 그래서 게임·리플레이 시작 전에:
  - GamePath = 통합런처가 쓰는 게임 폴더 (없거나 다르면 — 다른 폴더를 가리키면 게임이 그 폴더의 자료를 읽는다).
  - 나머지 값은 없을 때만: 게임 폴더 DOOGIE\\_WangGun.reg 의 값, 그 파일이 없으면 아래 DEFAULTS (설정값만 — TitleNO·CN 같은
    제품 번호는 저장소에 넣지 않는다).
32비트 게임이 읽는 곳(WOW6432Node)에 쓴다. HKLM 이라 관리자 권한이 필요하다 (통합런처는 늘 관리자 권한).
레지스트리는 winreg 로 직접 쓴다 (reg.exe 를 띄우지 않는다 — 백신 규칙).
"""
from __future__ import annotations

import ntpath
import os
import re
from pathlib import Path

KEY = r"Software\TRIGGER\Wang"
REG_FILE = ("DOOGIE", "_WangGun.reg")

# DGGL WangGun_Win_221105\DOOGIE\_WangGun.reg 의 설정값 (제품 번호 TitleNO·CN 은 뺌)
DEFAULTS = {"GameVer": 1000, "LastUser": "", "GameMovie": 0, "BANNER1": "DEFAULT1.GIF", "BANNER2": "DEFAULT2.GIF",
            "URL1": "king.trigger.co.kr", "URL2": "http://cooperation.trigger.co.kr", "GameSpeed": 7, "MosScroll": 0,
            "KeyScroll": 0, "BGM": 7, "EffectSound": 7, "MosInfo": 1, "FONT": 0}


def parse_reg(text: str) -> dict:
    """.reg 글에서 HKLM\\SOFTWARE\\TRIGGER\\WANG 의 값만 {이름: 값}."""
    out, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        m = re.fullmatch(r"\[(.+)\]", line)
        if m:
            inside = m.group(1).lower() == ("hkey_local_machine\\" + KEY).lower()
            continue
        if not inside:
            continue
        m = re.fullmatch(r'"((?:[^"\\]|\\.)*)"=(.*)', line)
        if not m:
            continue
        name, raw = m.group(1), m.group(2).strip()
        if raw.lower().startswith("dword:"):
            try:
                out[name] = int(raw[6:], 16)
            except ValueError:
                pass
        elif len(raw) >= 2 and raw[0] == raw[-1] == '"':
            out[name] = raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return out


# 그 게임 폴더와 짝인 값: 다른 값이 있으면 바꾼다 (나머지는 없을 때만 채움).
# TitleNO·CN 은 CD 키의 뒷부분이고 앞부분은 같은 폴더의 wsk.dat 이다 (wanggun_wsk) — 다른 설치(예: C:\\Program Files
# 의 정품 1.016)가 남긴 TitleNO 와 섞이면 'Not available CD-KEY' (2026-12-09 리포트 20261209-021612-d48eb4).
# GameVer 도 그 설치의 것이라 함께 맞춘다. 게임 폴더의 .reg 에 있는 값만 이렇게 한다.
FOLDER_BOUND = ("TitleNO", "CN", "GameVer")


def folder_values(game_dir) -> dict:
    """게임 폴더 DOOGIE\\_WangGun.reg 의 값 (없으면 {})."""
    try:
        raw = Path(game_dir, *REG_FILE).read_bytes()
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("cp949", "replace")
        return parse_reg(text)
    except (OSError, UnicodeError):
        return {}


def wanted(game_dir) -> dict:
    """채울 값: DEFAULTS 위에 게임 폴더 DOOGIE\\_WangGun.reg ('%path%' 는 게임 폴더로), GamePath = 게임 폴더."""
    want = dict(DEFAULTS)
    want.update(folder_values(game_dir))
    want["GamePath"] = str(game_dir)
    return want


class Registry:
    """HKLM 32비트 보기 읽기·쓰기 (시험에서는 가짜로 바꾼다)."""

    def read(self) -> dict | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as h:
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

    def write(self, name, value):
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, KEY, 0, winreg.KEY_WRITE | winreg.KEY_WOW64_32KEY) as h:
            if isinstance(value, int):
                winreg.SetValueEx(h, name, 0, winreg.REG_DWORD, value)
            else:
                winreg.SetValueEx(h, name, 0, winreg.REG_SZ, str(value))


def _same_dir(a, b) -> bool:
    norm = lambda p: ntpath.normcase(ntpath.normpath(str(p))).rstrip("\\")   # noqa: E731
    return bool(a) and norm(a) == norm(b)


def ensure(game_dir, registry=None) -> str:
    """없거나 다른 값만 채운다. 한 일을 글로 돌려준다 ('' = 고칠 것 없음). 쓰지 못하면 OSError."""
    if registry is None:
        if os.name != "nt":
            return ""
        registry = Registry()
    if not game_dir or not Path(game_dir, "WangGun.exe").is_file():
        return ""
    have = registry.read() or {}
    bound = {k for k in folder_values(game_dir) if k in FOLDER_BOUND}
    done = []
    for name, value in wanted(game_dir).items():
        old = have.get(name)
        if name == "GamePath":
            if isinstance(old, str) and _same_dir(old, value):
                continue
        elif name in bound:
            if old == value:
                continue
        elif name in have:
            continue
        registry.write(name, value)
        secret = name in ("TitleNO", "CN")
        done.append((f"{name} (게임 폴더 값으로)" if secret else f"{name}={value!r}")
                    + (f" (예전 {old!r})" if name in ("GamePath", "GameVer") and old is not None and old != value else ""))
    return ("태조왕건 설치 정보(레지스트리)를 채움: " + ", ".join(done)) if done else ""


def report(registry=None) -> str:
    """진단 리포트 한 줄: 지금 레지스트리 값 (제품 번호는 가림)."""
    if registry is None:
        if os.name != "nt":
            return "레지스트리: (Windows 아님)"
        registry = Registry()
    have = registry.read()
    if have is None:
        return f"레지스트리 HKLM\\{KEY}: 없음 → 게임이 '다시 인스톨 하세요' 를 띄운다"
    shown = {k: ("…" if k in ("TitleNO", "CN") else v) for k, v in have.items()}
    return f"레지스트리 HKLM\\{KEY}: {shown}"
