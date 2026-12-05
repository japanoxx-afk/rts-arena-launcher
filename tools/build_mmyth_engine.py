"""천년의신화 게임 엔진(MythReplay.dll)을 원본 C++ 소스로 컴파일한다 (Windows 빌드 때, MSVC x86).

    python tools/build_mmyth_engine.py

소스 = arena_games/mmyth_core/native/ (1000year 복사본). 컴파일 인수는 원본 native/build-replay.cmd 의 `cl …` 줄을
그대로 읽어 쓴다 (원본이 인수를 바꾸면 따라간다). 결과: arena_games/mmyth_bin/MythReplay.dll
원본 런처는 이 DLL 을 exe 리소스로 넣었다 (scripts/build.ps1 `Myth.ReplayEngine`).
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "arena_games" / "mmyth_core"
OUT = ROOT / "arena_games" / "mmyth_bin" / "MythReplay.dll"


def cl_line() -> str:
    """원본 build-replay.cmd 의 컴파일 줄 (기본 빌드: %extra% 없음, %output% = MythReplay)."""
    text = (CORE / "native" / "build-replay.cmd").read_text(encoding="utf-8-sig")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().lower().startswith("cl ")]
    if len(lines) != 1:
        raise SystemExit("build-replay.cmd 에서 cl 줄을 찾지 못했습니다 (원본 빌드 방식이 바뀜).")
    return lines[0].replace("%extra%", "").replace("%output%", "MythReplay")


def vcvars() -> Path:
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / \
        "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    r = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires",
                        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                       capture_output=True, text=True)
    root = r.stdout.strip().splitlines()[0] if r.stdout.strip() else ""
    bat = Path(root) / "VC" / "Auxiliary" / "Build" / "vcvars32.bat"
    if not root or not bat.is_file():
        raise SystemExit("MSVC(x86) 를 찾지 못했습니다 (Visual Studio C++ 빌드 도구 필요).")
    return bat


def build() -> Path:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    line = cl_line()
    if "dist\\native\\" not in line:
        raise SystemExit("build-replay.cmd 의 출력 경로가 바뀌었습니다: " + line)
    with tempfile.TemporaryDirectory() as tmp:
        # 원본은 저장소 최상위에서 native\… 를 컴파일해 dist\native\ 에 둔다 → 같은 줄을 mmyth_core 에서, 출력만 임시 폴더로
        line = line.replace("dist\\native\\", tmp.rstrip("\\") + "\\")
        script = Path(tmp) / "build.cmd"
        script.write_text(f'@echo off\r\ncall "{vcvars()}" >nul\r\nif errorlevel 1 exit /b 1\r\n'
                          f'cd /d "{CORE}"\r\n{line}\r\nexit /b %errorlevel%\r\n', encoding="mbcs")
        r = subprocess.run(["cmd", "/c", str(script)], capture_output=True, text=True, errors="replace")
        sys.stdout.write(r.stdout[-6000:])
        built = Path(tmp) / "MythReplay.dll"
        if r.returncode or not built.is_file():
            raise SystemExit(f"엔진 컴파일 실패 ({r.returncode})\n{r.stderr[-3000:]}")
        OUT.write_bytes(built.read_bytes())
    return OUT


if __name__ == "__main__":
    print(build())
