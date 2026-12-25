"""실제 DirectPlay 로 mmp2p(경기 중계)를 시험한다 (Windows, DirectPlay 기능 필요 — CI: .github/workflows/mmyth-p2p.yml).

방장 하나 + 참가자 둘이 진짜 서버 코드(deploy/mmyth-live)의 중계를 거쳐 방을 찾고·들어가고·보장(TCP)·비보장(UDP) 글을
주고받는다. 서로를 가상 IP(10.207.x.y)로만 알기 때문에, 글이 오갔다면 중계를 거친 것이다.

    python arena_games/mmyth_p2p/test/run.py          기본 (방장 1 + 참가자 2)
    python arena_games/mmyth_p2p/test/run.py late     서버가 늦게 뜬다: 방장은 서버 없이 방을 연 뒤 다시 붙어야 한다
                                                      (방장의 첫 연결이 실패하면 그 판 내내 중계에 없던 문제 — 2026-12-05)
    python arena_games/mmyth_p2p/test/run.py samguk   삼국통일 서버(deploy/samguk-live)의 중계로 같은 시험 — 같은 규약을 옮겨 쓴 서버
"""
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
OUT = HERE / "out"
CC = [sys.executable, "-m", "ziglang", "cc", "-target", "x86-windows-gnu", "-O2"]
RELAY_PORT = 16116


def main(late=False, samguk=False):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    subprocess.run(CC + ["-o", str(OUT / "dptest.exe"), str(HERE / "dptest.c"), "-lole32", "-ldxguid"], check=True)
    subprocess.run(CC + ["-shared", "-s", "-o", str(OUT / "mmp2p.dll"), str(HERE.parent / "mmp2p.c"), "-lws2_32"], check=True)
    address = socket.gethostbyname(socket.gethostname())             # 127.0.0.1 이 아닌 이 PC 의 주소 (서버가 볼 주소)
    print("address:", address, "late server" if late else "")

    def run_server():
        if samguk:
            return subprocess.Popen([sys.executable, str(ROOT / "deploy" / "samguk-live" / "app" / "samguk_nas_server.py"),
                                     "--host", "0.0.0.0", "--port", "17104", "--http-port", "17105",
                                     "--relay-port", str(RELAY_PORT), "--data", str(OUT / "server")])
        return subprocess.Popen([sys.executable, str(ROOT / "deploy" / "mmyth-live" / "app" / "mmyth_nas_server.py"),
                                 "--host", "0.0.0.0", "--port", "16114", "--http-port", "16113", "--relay-port", str(RELAY_PORT),
                                 "--data", str(OUT / "server")])
    server = None if late else run_server()
    time.sleep(2)
    players = {}

    def start(role, *args):
        folder = OUT / role
        folder.mkdir()
        shutil.copy(OUT / "mmp2p.dll", folder / "mmp2p.dll")
        (folder / "mmp2p.ini").write_text(f"[mmp2p]\nserver={address}\nport={RELAY_PORT}\nlog=1\n")
        out = open(folder / "out.txt", "w")
        env = dict(os.environ, MMP2P_DLL=str(folder / "mmp2p.dll"))
        players[role] = subprocess.Popen([str(OUT / "dptest.exe"), *args], env=env, stdout=out, stderr=subprocess.STDOUT,
                                         cwd=folder)

    codes = {}
    try:
        start("host", "host", "-", "40")
        time.sleep(5)
        if late:                                 # 방장은 서버 없이 방을 열었다 → 서버가 뜨면 스스로 다시 붙어 UDP 포트를 등록해야 한다
            server = run_server()
            time.sleep(10)
        start("join1", "join", address, "25")
        time.sleep(8)
        if not late:
            start("join2", "join", address, "12")
        for role in ("join1", "host") if late else ("join2", "join1", "host"):
            try:
                codes[role] = players[role].wait(70)
            except subprocess.TimeoutExpired:
                codes[role] = "timeout"
    finally:
        for p in players.values():
            if p.poll() is None:
                p.kill()
        if server is not None:
            server.terminate()
    roles = ("host", "join1") if late else ("host", "join1", "join2")
    text = {}
    for role in roles:
        for name in ("out.txt", "mmp2p.log"):
            path = OUT / role / name
            text[role, name] = path.read_text(encoding="utf-8", errors="replace") if path.exists() else "(없음)"
            print(f"\n===== {role}/{name} =====\n{text[role, name]}")
    log = OUT / "server" / "server.log"
    print("\n===== server.log =====\n" + (log.read_text(encoding="utf-8", errors="replace") if log.exists() else "(없음)"))
    print("exit codes:", codes)
    problems = [f"{role} 종료 코드 {codes.get(role)}" for role in roles[1:] if codes.get(role) != 0]
    if "가상 IP 10.207." not in text["host", "mmp2p.log"]:
        problems.append("방장이 중계 서버에 붙지 않았다")
    if late:
        host_log = text["host", "mmp2p.log"]
        if "붙지 못함" not in host_log or host_log.find("붙지 못함") > host_log.find("가상 IP 10.207."):
            problems.append("방장이 처음에 서버 없이 시작하지 않았다 (시험 조건이 틀림)")
        if "서버에 붙으면 등록" not in host_log or "UDP 포트" not in host_log[host_log.find("가상 IP 10.207."):]:
            problems.append("방장이 다시 붙은 뒤 UDP 포트를 등록하지 않았다")
        print("RESULT:", "OK" if not problems else problems)
        sys.exit(1 if problems else 0)
    # 참가자끼리: join2 가 모두에게 보낸 글이 join1 에도 와야 한다 (방장을 거치지 않는 참가자 ↔ 참가자 연결)
    if text["join1", "out.txt"].count("g:hello") < 1:
        problems.append("참가자끼리 보장(TCP) 글이 오지 않았다")
    if text["join1", "out.txt"].count("u:hello") < 1:
        problems.append("참가자끼리 비보장(UDP) 글이 오지 않았다")
    print("RESULT:", "OK" if not problems else problems)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main(late="late" in sys.argv[1:], samguk="samguk" in sys.argv[1:])
