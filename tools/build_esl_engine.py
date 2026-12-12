"""조선의반격 게임 안 DLL(esl_menu.dll)을 원본 C 소스로 컴파일한다 (zig cc, x86 MinGW 대상 — pip install ziglang).

    python tools/build_esl_engine.py

소스 = arena_games/esl_core/native/ (japanoxx-afk/esl 복사본). 소스 목록·최적화·라이브러리는 원본 native/build.cmd 의
gcc 줄을 그대로 읽어 쓴다 (원본이 바꾸면 따라간다). 원본은 i686 MinGW gcc, 여기서는 같은 대상(x86-windows-gnu)의 zig cc.
결과: arena_games/esl_bin/esl_menu.dll
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NATIVE = ROOT / "arena_games" / "esl_core" / "native"
OUT = ROOT / "arena_games" / "esl_bin" / "esl_menu.dll"


def gcc_line() -> str:
    text = (NATIVE / "build.cmd").read_text(encoding="utf-8-sig")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith('"%CC%"')]
    if len(lines) != 1:
        raise SystemExit("build.cmd 에서 컴파일 줄을 찾지 못했습니다 (원본 빌드 방식이 바뀜).")
    return lines[0]


def arguments(line: str):
    """(소스 파일들, 라이브러리들, 최적화·경고 옵션)."""
    sources = re.findall(r'"%~dp0([\w.]+\.c)"', line)
    libs = re.findall(r"(?<!\S)(-l\w+)", line)
    flags = re.findall(r"(?<!\S)(-O\d|-Wall|-Wextra)(?!\S)", line)
    if not sources or "-shared" not in line or "esl_menu.dll" not in line:
        raise SystemExit("build.cmd 컴파일 줄 형식이 바뀌었습니다: " + line)
    return sources, libs, flags


def build() -> Path:
    sources, libs, flags = arguments(gcc_line())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", *flags, "-s", "-shared",
           "-o", str(OUT), *[str(NATIVE / s) for s in sources], *libs]
    # 원본의 -Wl,--kill-at(stdcall 내보내기 이름의 @n 떼기)은 zig 링커에 없다 — 내보내기(EslMenuVersion·mmp2p_start)를 이름으로 찾는 곳이 없어 필요 없다
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, cwd=NATIVE)
    for f in OUT.parent.glob("*"):
        if f.suffix in (".lib", ".pdb", ".a"):
            f.unlink()
    return OUT


if __name__ == "__main__":
    print(build())
