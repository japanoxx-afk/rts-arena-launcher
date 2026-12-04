"""임팩트 오브 파워: 마우스 버튼 처리의 잠금 누수(게임이 멈춤) 고치기 — iop.exe 4곳, 6바이트.

원인 (iop.exe v0.019, 이미지 기준 0x400000):
  게임은 마우스를 DirectInput 으로 읽는 **별도 스레드**를 돌린다 (0x4B6220 → 장치 이벤트마다 0x4B6720).
  버튼 이벤트를 처리할 때 EnterCriticalSection(0x781348) 으로 커서 잠금을 잡고, 끝에서(0x4B69E4) LeaveCriticalSection 을 부른다.
  그런데 '이미 눌린 상태인데 또 눌림' · '이미 뗀 상태인데 또 뗌' 이면 잠금을 풀지 않고 다음 이벤트로 넘어간다
  (0x4B692B · 0x4B694F 왼쪽 버튼, 0x4B6988 · 0x4B69AA 오른쪽 버튼 → 0x4B69F9).
  한 번이라도 그렇게 되면 마우스 스레드가 잠금을 영영 쥐고 있고, 화면을 그리는 쪽(커서 그리기 0x4B6C80)이
  그 잠금을 기다리다 멈춘다 → 화면·커서가 그대로 굳는다 (게임 안 메뉴를 연 직후 등).
  버튼 이벤트가 겹치는 경우: 창 모드(cnc-ddraw)는 마우스가 창에 잡혀 있지 않은 동안 이벤트를 지우므로 '누름' 없이 '뗌'만 오고,
  메뉴를 여는 동안처럼 게임이 잠깐 바쁠 때 DirectInput 버퍼(16개)가 넘쳐 '뗌'·'누름' 하나가 빠진다.

고침: 그 4곳의 건너뛰기를 잠금을 푸는 자리(0x4B69E4)로 보낸다. 그 자리는 잠금을 풀고, 이번 이벤트의 바뀐 것 표시([esi+0x40],
  이 경로에서는 0)에 따라 처리기를 부른 뒤 0x4B69F9 로 이어진다 → 겹친 이벤트는 예전처럼 무시되고 잠금만 풀린다.

원본 런처는 iop.exe 를 원래 파일 기준으로 검사하므로 (iop_assets.normalized_iop) 게임을 띄우기 바로 전에 넣고
끝나면 되돌린다 (iop_engine._mouse_fix 가 원본 iop_diagnostics.launch 를 감싼다). 4곳이 모두 원본(또는 모두 고친 값)일 때만 손댄다.
"""
import os
from pathlib import Path

FEATURE_VERSION = "1"
# 파일 위치: (원본, 고친 값)
SITES = {
    0xB692B: (bytes.fromhex("0f84c8000000"), bytes.fromhex("0f84b3000000")),   # 왼쪽: 눌린 상태에서 또 눌림
    0xB694F: (bytes.fromhex("0f84a4000000"), bytes.fromhex("0f848f000000")),   # 왼쪽: 뗀 상태에서 또 뗌
    0xB6988: (bytes.fromhex("746f"), bytes.fromhex("745a")),                   # 오른쪽: 눌린 상태에서 또 눌림
    0xB69AA: (bytes.fromhex("744d"), bytes.fromhex("7438")),                   # 오른쪽: 뗀 상태에서 또 뗌
}
# 건너뛰기가 가는 자리 0x4B69E4: push 0x781348 / call [LeaveCriticalSection] / mov ecx,esi / call 0x4B7060 / mov [esi+40],ebx
LEAVE_OFFSET = 0xB69E4
LEAVE_CODE = bytes.fromhex("6848137800ff15b8804c008bcee86a060000895e40")
EXES = ("iop.exe", "iop_replay.exe")


def state(data: bytes) -> str:
    """'original' | 'fixed' | 'unknown' (다른 판·일부만 바뀐 파일 → 손대지 않는다)."""
    if len(data) < LEAVE_OFFSET + len(LEAVE_CODE) or data[LEAVE_OFFSET:LEAVE_OFFSET + len(LEAVE_CODE)] != LEAVE_CODE:
        return "unknown"
    found = {("original" if data[o:o + len(a)] == a else "fixed" if data[o:o + len(b)] == b else "unknown")
             for o, (a, b) in SITES.items()}
    return found.pop() if len(found) == 1 else "unknown"


def patched(data: bytes, fix: bool = True) -> bytes:
    out = bytearray(data)
    for o, (a, b) in SITES.items():
        new = b if fix else a
        out[o:o + len(new)] = new
    return bytes(out)


def _switch(path, fix: bool) -> int:
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError:
        return 0
    if state(data) != ("original" if fix else "fixed"):
        return 0
    try:
        with path.open("r+b") as f:                 # 게임이 떠 있으면 Windows 가 막는다 → 그대로 둔다
            for o, (a, b) in SITES.items():
                f.seek(o)
                f.write(b if fix else a)
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        return 0
    return len(SITES)


def apply(exe) -> int:
    """고친 곳 수 (이미 고쳤거나 모르는 파일이면 0)."""
    return _switch(exe, True)


def restore(exe) -> int:
    return _switch(exe, False)


def restore_all(game_dir) -> int:
    """게임 폴더의 iop.exe · 재생용 사본에 남은 것을 되돌린다 (런처가 게임보다 먼저 꺼진 경우)."""
    return sum(restore(Path(game_dir) / name) for name in EXES) if game_dir else 0


def status(game_dir) -> str:
    try:
        now = state((Path(game_dir) / "iop.exe").read_bytes())
    except OSError:
        now = "파일 없음"
    text = {"original": "원본 (실행할 때 넣음)", "fixed": "들어 있음", "unknown": "알 수 없는 실행 파일 — 넣지 않음"}.get(now, now)
    return f"마우스 잠금 고침 v{FEATURE_VERSION}: {text}"
