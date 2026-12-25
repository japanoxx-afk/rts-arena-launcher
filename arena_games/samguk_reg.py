"""삼국통일 설치 정보(레지스트리) — '게임을 먼저 설치 하셔야 합니다.' 창을 없애고, 통합런처의 게임 폴더를 쓰게 한다.

SamKook.exe 는 시작할 때 (0x4104E0) HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\U2D_SAM 을 열어
CDDir · InstallDirectory(글) · KEY · SN(숫자)을 읽는다. 키나 값 하나라도 없거나 KEY·SN 확인(0x410C30)이 틀리면 위 창을 띄우고 끝난다.
InstallDirectory 가 게임의 자료 폴더다 (0x476930 — 맵·저장·그림을 모두 여기서 읽고, 작업 폴더도 여기로 옮긴다).

원래는 설치 프로그램이나 DGGL(두기의 고전게임 런처)이 게임 폴더의 DOOGIE\\_SamKook.reg 를 넣어 주었다 ("InstallDirectory"="%path%").
통합런처로 압축만 풀면 아무도 넣지 않고, 다른 폴더(DGGL 사본)를 가리키고 있으면 게임이 그 폴더의 맵·저장을 쓴다
(통합런처가 받은 맵이 안 보이고, 리플레이의 시작 상태 파일도 엇갈린다). 그래서 게임·리플레이 시작 전에:
  - InstallDirectory = 통합런처의 게임 폴더 (없거나 다르면).
  - CDDir·KEY·SN = 게임 폴더 DOOGIE\\_SamKook.reg 의 값 (없거나 다르면 — 그 설치본과 짝인 값). 그 파일이 없으면 있는 값을 그대로 둔다.
    제품 번호(KEY·SN)는 저장소·기록·리포트에 넣지 않는다.
  - DisplayName 은 넣지 않는다 (Windows '설치된 앱' 목록에 지울 수 없는 항목이 생기지 않게).
32비트 게임이 읽는 곳(WOW6432Node)에 winreg 로 직접 쓴다 (reg.exe 를 띄우지 않는다 — 백신 규칙). HKLM 이라 관리자 권한이 필요하다.
"""
from __future__ import annotations

import ntpath
import os
import re
from pathlib import Path

KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\U2D_SAM"
REG_FILE = ("DOOGIE", "_SamKook.reg")
NEEDED = ("CDDir", "InstallDirectory", "KEY", "SN")           # 게임이 읽는 값 (하나라도 없으면 실행되지 않는다)
SECRET = ("KEY", "SN")


def parse_reg(text: str) -> dict:
    """.reg 글에서 U2D_SAM 키의 값만 {이름: 값}."""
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


def folder_values(game_dir) -> dict:
    try:
        raw = Path(game_dir, *REG_FILE).read_bytes()
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("cp949", "replace")
        return parse_reg(text)
    except (OSError, UnicodeError):
        return {}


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


def default_registry():
    """이 PC 의 레지스트리 (Windows 가 아니면 None)."""
    return Registry() if os.name == "nt" else None


def _same_dir(a, b) -> bool:
    norm = lambda p: ntpath.normcase(ntpath.normpath(str(p))).rstrip("\\")   # noqa: E731
    return isinstance(a, str) and bool(a) and norm(a) == norm(b)


def ensure(game_dir, registry=None) -> str:
    """없거나 다른 값만 채운다. 한 일을 글로 돌려준다 ('' = 고칠 것 없음). 쓰지 못하면 OSError."""
    if registry is None:
        registry = default_registry()
        if registry is None:
            return ""
    if not game_dir or not Path(game_dir, "SamKook.exe").is_file():
        return ""
    have = registry.read() or {}
    want = {k: v for k, v in folder_values(game_dir).items() if k in ("CDDir", "KEY", "SN")}
    want["InstallDirectory"] = str(game_dir)
    done = []
    for name, value in want.items():
        old = have.get(name)
        if name == "InstallDirectory":
            if _same_dir(old, value):
                continue
        elif old == value:
            continue
        registry.write(name, value)
        done.append(f"{name} (게임 폴더 값으로)" if name in SECRET else
                    f"{name}={value!r}" + (f" (예전 {old!r})" if old is not None else ""))
    return ("삼국통일 설치 정보(레지스트리)를 채움: " + ", ".join(done)) if done else ""


def missing(game_dir, registry=None) -> list:
    """게임이 읽는 값 가운데 없는 것 (ensure 뒤에도 남으면 게임이 '먼저 설치' 창을 띄운다)."""
    if registry is None:
        registry = default_registry()
        if registry is None:
            return []
    have = registry.read() or {}
    return [name for name in NEEDED if name not in have]


def report(game_dir, registry=None) -> str:
    """진단 리포트 한 줄 (제품 번호는 '있음'으로만)."""
    if registry is None:
        registry = default_registry()
        if registry is None:
            return "설치 정보(레지스트리): Windows 가 아님"
    have = registry.read()
    if have is None:
        return "설치 정보(레지스트리): 키 없음 — 게임이 '먼저 설치' 창을 띄웁니다"
    parts = []
    for name in NEEDED:
        if name not in have:
            parts.append(f"{name} 없음")
        elif name in SECRET:
            parts.append(f"{name} 있음")
        else:
            parts.append(f"{name}={have[name]!r}")
    same = _same_dir(have.get("InstallDirectory"), game_dir) if game_dir else False
    reg_file = "있음" if game_dir and Path(game_dir, *REG_FILE).is_file() else "없음"
    return ("설치 정보(레지스트리): " + ", ".join(parts) + (" (통합런처의 게임 폴더)" if same else " (다른 폴더!)")
            + f" / 게임 폴더 DOOGIE\\_SamKook.reg {reg_file}")
