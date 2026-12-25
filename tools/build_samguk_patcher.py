"""삼국통일 게임 패치 도우미(samguk-patch.exe)를 원본 C# 패치 소스로 컴파일한다 (Windows 빌드 때).

넣는 것: 원본 samguk 의 *Patch.cs 전부 + 패치 목록(*.manifest, 리소스) + 통합런처가 쓴 arena_games/samguk_patcher/Main.cs
(원본 런처 StartGame 과 같은 순서로 부르는 연결부). 패치 코드를 손으로 옮기지 않는 까닭: 멀티는 모든 PC 의 실행본이
바이트까지 같아야 하고(동기화 프로필), 원본이 자주 바뀐다.
결과: arena_games/samguk_bin/samguk-patch.exe (.NET Framework 4 — Windows 10·11 기본 포함).
Windows 가 아니면 mono 의 mcs 로 만든다 (시험용).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "arena_games" / "samguk_core" / "src"
MAIN = ROOT / "arena_games" / "samguk_patcher" / "Main.cs"
OUT = ROOT / "arena_games" / "samguk_bin" / "samguk-patch.exe"


def sources() -> list:
    """원본의 패치 소스 전부 (이름이 Patch.cs 로 끝나는 것 — 새 패치 파일이 생겨도 따라간다)."""
    return sorted(CORE.glob("*Patch.cs"))


def manifests() -> list:
    return sorted(CORE.glob("*.manifest"))


def compiler() -> tuple:
    """(컴파일러, 인수 앞 글자)."""
    if os.name == "nt":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        for fw in ("Framework64", "Framework"):
            p = windir / "Microsoft.NET" / fw / "v4.0.30319" / "csc.exe"
            if p.is_file():
                return str(p), "/"
        raise SystemExit("csc.exe (.NET Framework 4) 를 찾지 못했습니다.")
    mcs = shutil.which("mcs")
    if not mcs:
        raise SystemExit("mcs (mono) 가 없습니다.")
    return mcs, "-"


def build(out: Path = OUT) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    tool, dash = compiler()
    cmd = [tool, f"{dash}nologo", f"{dash}target:winexe", f"{dash}optimize+", f"{dash}out:{out}",
           f"{dash}reference:System.dll", f"{dash}reference:System.Core.dll",
           *[f"{dash}resource:{m},{m.name}" for m in manifests()],
           str(MAIN), *[str(s) for s in sources()]]
    r = subprocess.run(cmd, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.returncode or not out.is_file():
        raise SystemExit(f"삼국통일 패치 도우미 컴파일 실패 ({r.returncode})\n{r.stdout}\n{r.stderr}")
    return out


if __name__ == "__main__":
    print(build())
