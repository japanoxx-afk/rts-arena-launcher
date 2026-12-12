"""조선의반격 게임 안 DLL 불러오기(게임 폴더 wsock32.dll)를 zig 로 빌드한다 (pip install ziglang).

    python arena_games/esl_loader/build.py   →  arena_games/esl_loader/wsock32.dll

wsock32.def 는 천년의신화 불러오기(mmyth_loader)와 같다 (게임이 부르는 Winsock 함수 전부를 넘김).
thunks.inc 는 이 스크립트가 만든다 (저장소에 넣지 않음).
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CC = [sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", "-O2", "-s"]


def thunks():
    text = open(os.path.join(HERE, "wsock32.def"), encoding="utf-8").read()
    ns = re.findall(r"^\s*(\w+)\s*=\s*t_\w+\s*@\d+", text, re.M)
    out = [f"#define COUNT {len(ns)}", "void *g_real[COUNT];", "static const char *const NAMES[COUNT] = {"]
    out += [f'    "{n}",' for n in ns] + ["};"]
    for i, n in enumerate(ns):
        out.append(f'__attribute__((naked)) void t_{n}(void) {{ __asm__("jmp *_g_real+{4 * i}"); }}')
    with open(os.path.join(HERE, "thunks.inc"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main():
    thunks()
    cmd = CC + ["-shared", "-o", "wsock32.dll", "loader.c", "wsock32.def", "-luser32"]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, cwd=HERE)
    for f in os.listdir(HERE):
        if f.endswith((".lib", ".pdb", ".a")):
            os.remove(os.path.join(HERE, f))


if __name__ == "__main__":
    main()
