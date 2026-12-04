"""천년의신화 경기 중계 DLL(mmp2p.dll)을 zig 로 빌드한다 (pip install ziglang).

    python arena_games/mmyth_p2p/build.py        →  arena_games/mmyth_p2p/mmp2p.dll

시험은 실제 DirectPlay 가 있어야 한다: python arena_games/mmyth_p2p/test/run.py (.github/workflows/mmyth-p2p.yml)
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", "-O2", "-s", "-shared", "-Wall",
                    "-o", "mmp2p.dll", "mmp2p.c", "-lws2_32"], check=True, cwd=HERE)
    for name in os.listdir(HERE):
        if name.endswith((".lib", ".pdb", ".a")):
            os.remove(os.path.join(HERE, name))


if __name__ == "__main__":
    main()
