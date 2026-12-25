"""삼국통일 경기 중계 불러오기 DLL(wsock32.dll)을 zig 로 빌드한다 (pip install ziglang).

    python arena_games/samguk_p2p/build.py        →  arena_games/samguk_p2p/wsock32.dll

loader.c 가 천년의신화의 중계 코드(../mmyth_p2p/mmp2p.c)를 그대로 넣어 컴파일한다 — mmp2p.c 를 고치면 이것도 다시 빌드된다.
thunks.inc = wsock32.def 의 함수마다 'jmp [진짜 함수]' (만들어지는 파일, 저장소에 넣지 않음).
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CC = [sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", "-O2", "-s"]


def exports():
    """[(이름, 순서 번호)] — SamKook.exe 가 WSOCK32.dll 에서 가져오는 14개 (순서 번호로 가져온다)."""
    text = open(os.path.join(HERE, "wsock32.def"), encoding="utf-8").read()
    return [(n, int(o)) for n, o in re.findall(r"^\s*(\w+)\s*=\s*t_\w+\s*@(\d+)", text, re.M)]


def thunks():
    items = exports()
    out = [f"#define COUNT {len(items)}", "void *g_real[COUNT];",
           "static const unsigned short ORDINALS[COUNT] = {" + ", ".join(str(o) for _, o in items) + "};"]
    for i, (name, _) in enumerate(items):
        out.append(f'__attribute__((naked)) void t_{name}(void) {{ __asm__("jmp *_g_real+{4 * i}"); }}')
    with open(os.path.join(HERE, "thunks.inc"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main():
    thunks()
    cmd = CC + ["-shared", "-o", "wsock32.dll", "loader.c", "wsock32.def", "-lws2_32", "-luser32"]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, cwd=HERE)
    test = os.path.join(HERE, "test")
    if os.path.isfile(os.path.join(test, "host.c")):
        subprocess.run(CC + ["-o", os.path.join("test", "host.exe"), os.path.join("test", "host.c")], check=True, cwd=HERE)
    for folder in (HERE, test):
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                if name.endswith((".lib", ".pdb", ".a")):
                    os.remove(os.path.join(folder, name))


if __name__ == "__main__":
    main()
