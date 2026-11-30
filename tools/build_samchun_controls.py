"""삼국지천명2 관전 도구(samchun-replay-controls.exe)를 원본 C# 소스로 컴파일한다 (Windows 빌드 때).

리플레이 엔진(samchun_core/tools/replay_engine.py)이 재생·실시간 관전 때 이 exe 를 sys._MEIPASS 에서 찾아 띄운다.
원본 build-replay-engine.ps1 과 같은 csc 인수·소스·리소스. 결과: arena_games/samchun_bin/samchun-replay-controls.exe
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "arena_games" / "samchun_core"
OUT = ROOT / "arena_games" / "samchun_bin" / "samchun-replay-controls.exe"
SOURCES = ("ReplayControls.cs", "LiveObserver.cs", "ObserverPlayerData.cs", "ObserverHud.cs")


def csc() -> Path:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for fw in ("Framework64", "Framework"):
        p = windir / "Microsoft.NET" / fw / "v4.0.30319" / "csc.exe"
        if p.is_file():
            return p
    raise SystemExit("csc.exe (.NET Framework 4) 를 찾지 못했습니다.")


def build() -> Path:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(csc()), "/nologo", "/target:winexe", "/platform:x86", f"/out:{OUT}",
           "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
           "/reference:System.Web.Extensions.dll",
           f"/resource:{CORE / 'assets' / 'unit-names.tsv'},unit-names.tsv",
           *[str(CORE / "src" / s) for s in SOURCES]]
    r = subprocess.run(cmd, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.returncode or not OUT.is_file():
        raise SystemExit(f"관전 도구 컴파일 실패 ({r.returncode})\n{r.stderr}")
    return OUT


if __name__ == "__main__":
    print(build())
