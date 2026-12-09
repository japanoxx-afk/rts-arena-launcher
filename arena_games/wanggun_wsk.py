"""태조왕건 'Not available CD-KEY' — 게임 폴더 wsk.dat 의 수정 시각을 되돌린다.

KAURI.dll 의 CD 키 검사(0x10060582, 실패하면 0x1005C059 MessageBox 'Error / Not available CD-KEY' 뒤 종료)는
키 앞 6글자를 게임 폴더의 wsk.dat 에서 꺼낸다 (0x10060344): 32비트 정수 6개에서 각각 iCARUS_GetFileAge("wsk.dat")
를 뺀 값이 글자다. GetFileAge 는 그 파일의 **마지막 수정 시각**(지역 시간, DOS 날짜·시간 32비트)이다.
즉 파일 내용이 같아도 수정 시각이 바뀌면 키가 깨진다. 이어지는 부분은 레지스트리 TitleNO (wanggun_reg).

통합런처 1.0.49 까지의 설치(ZIP 풀기)는 파일 시각을 풀 때 시각으로 남겨 이렇게 됐다
(2026-12-09 리포트 20261209-021612-d48eb4). 설치는 이제 ZIP 의 시각을 그대로 남기고(installer.extract),
이미 풀린 게임은 게임·리플레이 시작 전에 이 모듈이 되돌린다 — 아는 wsk.dat(내용 SHA-256)만, 원래 시각으로.
"""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

# 내용 SHA-256 → 원래 수정 시각 (지역 시간). DGGL WangGun_Win_221105 의 wsk.dat: 2014-01-04 17:25:00
# (정수 6개 - 이 DOS 시각 = 숫자 6글자; 그 PC 의 파일 시각과도 같음).
KNOWN = {"53a3a8d4f5baee1d004c916c83e2205747d21c98a70b74759e09fa962ddec2dc": (2014, 1, 4, 17, 25, 0)}


def dos_age(t: float) -> int:
    """GetFileAge 와 같은 값: 지역 시간의 DOS 날짜 << 16 | DOS 시간 (초는 2초 단위)."""
    lt = time.localtime(t)
    return ((lt.tm_year - 1980) << 25 | lt.tm_mon << 21 | lt.tm_mday << 16
            | lt.tm_hour << 11 | lt.tm_min << 5 | lt.tm_sec // 2)


def _local(stamp) -> float:
    return time.mktime(tuple(stamp) + (0, 0, -1))


def folders(game_dir) -> list[Path]:
    """게임 폴더 + 태조왕건 코드가 만드는 수정 게임 폴더들 (게임은 그쪽에서 뜬다)."""
    game = Path(game_dir)
    out = [game]
    root = game / ".wanggun-launcher"
    if root.is_dir():
        out += sorted(p for p in root.glob("*/replay-*") if p.is_dir())
    return out


def check(path: Path):
    """(아는 파일인가, 시각이 맞는가, 원래 시각)."""
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return False, False, None
    stamp = KNOWN.get(digest)
    if stamp is None:
        return False, False, None
    want = _local(stamp)
    return True, dos_age(path.stat().st_mtime) == dos_age(want), want


def repair(game_dir) -> list[str]:
    """시각이 바뀐 wsk.dat 를 원래 시각으로. 고친 파일 경로 목록 (쓰지 못하면 OSError)."""
    fixed = []
    if not game_dir:
        return fixed
    for folder in folders(game_dir):
        path = folder / "wsk.dat"
        if not path.is_file():
            continue
        known, ok, want = check(path)
        if known and not ok:
            mode = path.stat().st_mode
            if not mode & 0o200:                 # 읽기 전용이면 시각을 못 바꾸는 경우가 있다
                os.chmod(path, mode | 0o200)
            os.utime(path, (want, want))
            if not mode & 0o200:
                os.chmod(path, mode)
            fixed.append(str(path))
    return fixed


def report(game_dir) -> str:
    """진단 리포트 한 줄."""
    if not game_dir:
        return "wsk.dat: 게임 폴더 없음"
    parts = []
    for folder in folders(game_dir):
        path = folder / "wsk.dat"
        name = "게임 폴더" if folder == Path(game_dir) else folder.name
        if not path.is_file():
            parts.append(f"{name} 없음")
            continue
        known, ok, _want = check(path)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(path.stat().st_mtime))
        parts.append(f"{name} {stamp} " + ("(정상)" if ok else "(시각 바뀜 → CD-KEY 오류)" if known else "(모르는 파일)"))
    return "wsk.dat (CD 키 앞부분, 수정 시각이 키의 일부): " + " / ".join(parts)
