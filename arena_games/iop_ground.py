"""임팩트 오브 파워: 아트로스 일꾼 '프리베리안'을 공중 유닛에서 지상 유닛으로 (2026-12-03 사용자 지시, 멀티·싱글·캠페인 모두).

게임은 유닛 종류를 유닛 번호의 맨 윗바이트로 정한다 (0x05 보병 · 0x0B 기갑 · 0x13 공중, 다음 바이트 = 종족 0x40 아트로스).
프리베리안 = 0x13400011 (아트로스 공중 0x11). 같은 번호를 0x05400011 (아트로스 보병 0x11, 원래 비어 있음) 로 바꾸면
게임의 공중 판정(종류 바이트 == 0x13)에서 빠져 지상 유닛이 된다: 지상 무기에 맞고, 공중 전용 무기로는 못 때리고, 지형에 막힌다.

번호는 여러 곳에 들어 있다 (원본 iop.exe·데이터로 확인):
  - iop.exe        45곳 (일꾼 판정 25 · 표 20) + 리플레이 섹션 1곳
  - data/*.res     Gobject·Gubattle·Gucombat·Gumobile·Gvisual·Actor·Product·Info·Button·Kbutton (색인과 레코드)
                   Guair.res 의 프리베리안 레코드(공중 유닛 전용 값)는 빼고, 정렬돼 있던 색인(Actor.res)은 다시 정렬한다
  - script/*.dll·*.SCR  아트로스 캠페인 배치·AI 표
원본 런처(iop_core)의 준비 과정(exe 해시 검사·서버 주소·단축키·리플레이 패치)은 원래 번호를 기준으로 동작한다.
그래서 **준비가 다 끝난 뒤 게임 프로세스를 띄우기 직전**에 바꾸고(`apply`), 다음 준비 전·게임 종료 후·런처 시작 때
원래대로 되돌린다(`restore`). 바꾸기 전 파일은 게임 폴더 `.arena-ground` 폴더에 두고, 지금 파일이 우리가 쓴 그대로일 때만 되돌린다.
멀티는 모두 이 버전이어야 한다 (규칙이 달라 경기가 어긋남). arena.json games.iop.preverian_ground=false 면 끈다.
"""
import hashlib
import json
import os
import struct
from pathlib import Path

OLD = 0x13400011
NEW = 0x05400011
OLD_B = struct.pack("<I", OLD)
NEW_B = struct.pack("<I", NEW)
STATE_DIR = ".arena-ground"
STATE = "state.json"
VERSION = 1


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, data: bytes):
    tmp = path.with_name(path.name + ".arena-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# ── .res 컨테이너: [u32 n][n × (u32 key, u32 offset)][레코드…] ─────────────
def _parse_res(data: bytes):
    if len(data) < 4:
        return None
    n = struct.unpack_from("<I", data, 0)[0]
    if not 0 < n < 100000 or 4 + n * 8 > len(data):
        return None
    index = [list(struct.unpack_from("<II", data, 4 + i * 8)) for i in range(n)]
    if any(not 4 + n * 8 <= off <= len(data) for _, off in index):
        return None
    return index


def patch_res(name: str, data: bytes) -> bytes:
    """.res 하나: 번호를 바꾸고, Guair 의 프리베리안 레코드는 빼고, 정렬된 색인은 다시 정렬."""
    index = _parse_res(data)
    if index is None:
        return data.replace(OLD_B, NEW_B)
    n = len(index)
    was_sorted = [k for k, _ in index] == sorted(k for k, _ in index)
    offsets = sorted({off for _, off in index}) + [len(data)]
    span = {off: (off, offsets[offsets.index(off) + 1]) for off in offsets[:-1]}
    head_end = 4 + n * 8
    gap = data[head_end:offsets[0]] if offsets[0] > head_end else b""
    drop = name.lower() == "guair.res"
    keep = [(k, off) for k, off in index if not (drop and k == OLD)]
    # 레코드는 원래 파일 순서대로 다시 쌓는다 (뺀 레코드만 빠진다)
    used = sorted({off for _, off in keep})
    new_head = 4 + len(keep) * 8
    moved, body, pos = {}, bytearray(), new_head + len(gap)
    for off in used:
        a, b = span[off]
        moved[off] = pos
        body += data[a:b]
        pos += b - a
    entries = [(NEW if k == OLD else k, moved[off]) for k, off in keep]
    if was_sorted:
        entries.sort(key=lambda e: e[0])
    out = bytearray(struct.pack("<I", len(entries)))
    for k, off in entries:
        out += struct.pack("<II", k, off)
    out += gap + body
    return bytes(out).replace(OLD_B, NEW_B)                 # 레코드 안의 번호(머리·참조)도


def patched(name: str, data: bytes) -> bytes:
    if name.lower().endswith(".res"):
        return patch_res(name, data)
    return data.replace(OLD_B, NEW_B)


def targets(game_dir, exe=None) -> list[Path]:
    game = Path(game_dir)
    out = []
    for folder, pattern in (("data", "*.res"), ("data", "*.RES"), ("script", "*.dll"), ("script", "*.DLL"),
                            ("script", "*.SCR"), ("script", "*.scr")):
        out += [p for p in (game / folder).glob(pattern) if p.is_file()]
    exe = Path(exe) if exe else game / "iop.exe"
    if not exe.is_absolute():
        exe = game / exe
    out.append(exe)
    seen, unique = set(), []
    for p in out:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _state_path(game_dir) -> Path:
    return Path(game_dir) / STATE_DIR / STATE


def _load_state(game_dir) -> dict:
    try:
        state = json.loads(_state_path(game_dir).read_text(encoding="utf-8"))
        return state if isinstance(state, dict) and isinstance(state.get("files"), dict) else {"files": {}}
    except (OSError, ValueError):
        return {"files": {}}


def _save_state(game_dir, state):
    path = _state_path(game_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    state["version"] = VERSION
    _write(path, json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8"))


def restore(game_dir) -> int:
    """바꾼 파일을 원래대로. 지금 파일이 우리가 쓴 그대로일 때만 (그 사이 다른 프로그램이 바꿨으면 손대지 않음). 되돌린 수."""
    game = Path(game_dir)
    state = _load_state(game)
    if not state["files"]:
        return 0
    done = 0
    for rel, info in list(state["files"].items()):
        path = game / rel
        backup = game / STATE_DIR / info["backup"]
        try:
            current = path.read_bytes()
        except OSError:
            state["files"].pop(rel)
            continue
        if _sha(current) == info["patched"]:
            try:
                original = backup.read_bytes()
            except OSError:
                original = None
            if original is not None and _sha(original) == info["original"]:
                try:
                    _write(path, original)
                except OSError:
                    continue                       # 게임 실행 중 등 — 다음에 다시
                done += 1
        state["files"].pop(rel)
        backup.unlink(missing_ok=True)
    _save_state(game, state)
    return done


def apply(game_dir, exe=None) -> int:
    """게임을 띄우기 직전: 프리베리안을 지상 유닛으로. 바꾼 파일 수. (이미 바뀐 파일은 그대로 둔다)"""
    game = Path(game_dir)
    state = _load_state(game)
    done = 0
    for path in targets(game, exe):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if OLD_B not in data:
            continue
        new = patched(path.name, data)
        rel = os.path.relpath(path, game)
        if rel.startswith(".."):
            continue
        backup_name = rel.replace("\\", "_").replace("/", "_") + ".orig"
        backup = game / STATE_DIR / backup_name
        backup.parent.mkdir(parents=True, exist_ok=True)
        _write(backup, data)
        _write(path, new)
        state["files"][rel] = {"backup": backup_name, "original": _sha(data), "patched": _sha(new)}
        _save_state(game, state)
        done += 1
    return done


def status(game_dir) -> str:
    files = _load_state(game_dir)["files"]
    return f"프리베리안 지상 유닛: {'적용 중 ' + str(len(files)) + '개 파일' if files else '원래 파일'}"
