"""실제 DirectPlay 로 방 열기·들어가기를 돌려 보고 Winsock 기록을 찍는다 (Windows, DirectPlay 기능 필요)."""
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
CC = [sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", "-O2"]


def main():
    OUT.mkdir(exist_ok=True)
    subprocess.run(CC + ["-o", str(OUT / "dptest.exe"), str(HERE / "dptest.c"), "-lole32", "-ldxguid"], check=True)
    subprocess.run(CC + ["-shared", "-o", str(OUT / "probe.dll"), str(HERE / "probe.c"), "-lws2_32"], check=True)
    for old in OUT.glob("*.log"):
        old.unlink()

    def start(role, *args):
        env = dict(os.environ, MMP2P_DLL=str(OUT / "probe.dll"), MMP2P_LOG=str(OUT / f"{role}.log"))
        out = open(OUT / f"{role}.out", "w")
        return subprocess.Popen([str(OUT / "dptest.exe"), *args], env=env, stdout=out, stderr=subprocess.STDOUT, cwd=OUT)

    host = start("host", "host", "-", "30")
    time.sleep(4)
    join = start("join", "join", "127.0.0.1", "20")
    code = None
    try:
        code = join.wait(60)
        host.wait(40)
    except subprocess.TimeoutExpired:
        print("TIMEOUT")
    finally:
        for p in (host, join):
            if p.poll() is None:
                p.kill()
    subprocess.run("netstat -ano | findstr /R \"47624 :23[0-9][0-9]\"", shell=True)
    subprocess.run("tasklist | findstr /I dplaysvr", shell=True)
    for name in ("host.out", "join.out", "host.log", "join.log"):
        path = OUT / name
        print(f"\n===== {name} =====")
        print(path.read_text(errors="replace") if path.exists() else "(없음)")
    print("join exit code:", code)
    sys.exit(0 if code == 0 else 1)


if __name__ == "__main__":
    main()
