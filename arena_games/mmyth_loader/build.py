"""천년의신화 엔진 불러오기 DLL(게임 폴더 wsock32.dll)을 zig 로 빌드한다 (pip install ziglang).

    python arena_games/mmyth_loader/build.py

결과: mmyth_loader/wsock32.dll (통합런처에 들어감), test/{wsock32.dll, host.exe, probe.dll} (시험용).
thunks.inc = wsock32.def 의 함수마다 'jmp [진짜 함수]' (만들어지는 파일, 저장소에 넣지 않음).
"""
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEST = os.path.join(HERE, "test")
CC = [sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", "-O2", "-s"]


def names():
    text = open(os.path.join(HERE, "wsock32.def"), encoding="utf-8").read()
    return re.findall(r"^\s*(\w+)\s*=\s*t_\w+\s*@\d+", text, re.M)


def thunks():
    ns = names()
    out = [f"#define COUNT {len(ns)}", "void *g_real[COUNT];", "static const char *const NAMES[COUNT] = {"]
    out += [f'    "{n}",' for n in ns] + ["};"]
    for i, n in enumerate(ns):
        out.append(f'__attribute__((naked)) void t_{n}(void) {{ __asm__("jmp *_g_real+{4 * i}"); }}')
    with open(os.path.join(HERE, "thunks.inc"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def cc(*args):
    print(" ".join(args))
    subprocess.run(CC + list(args), check=True, cwd=HERE)


def main():
    thunks()
    cc("-shared", "-o", "wsock32.dll", "loader.c", "wsock32.def", "-luser32")
    cc("-o", os.path.join("test", "host.exe"), os.path.join("test", "host.c"), "-lwsock32", "-luser32", "-mwindows")
    cc("-shared", "-o", os.path.join("test", "probe.dll"), os.path.join("test", "probe.c"))
    shutil.copy(os.path.join(HERE, "wsock32.dll"), os.path.join(TEST, "wsock32.dll"))
    for d in (HERE, TEST):
        for f in os.listdir(d):
            if f.endswith((".lib", ".pdb", ".a")):
                os.remove(os.path.join(d, f))


if __name__ == "__main__":
    main()
