"""조선의반격(ESL) 코드 변경 기록 DLL 을 zig 로 빌드한다 (pip install ziglang).

    python arena_games/esl_probe/build.py   →  arena_games/esl_probe/esl_probe.dll
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    cmd = [sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", "-O2", "-s", "-shared",
           "-o", "esl_probe.dll", "probe.c"]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, cwd=HERE)
    for f in os.listdir(HERE):
        if f.endswith((".lib", ".pdb", ".a")):
            os.remove(os.path.join(HERE, f))


if __name__ == "__main__":
    main()
