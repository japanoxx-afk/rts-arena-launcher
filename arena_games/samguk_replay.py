"""삼국통일 리플레이 파일 (통합런처가 더한 기능 — 원본 게임·전용 런처에는 없다).

기록·재생은 게임 안에서 불러오기 DLL 이 한다 (arena_games/samguk_p2p/replay.c — 파일 형식도 거기). 여기는 파일 쪽:
  - 게임이 쓴 `replay-<시각>.sgreplay.raw` 를 gzip 으로 줄여 `.sgreplay` 로 (`collect`) — 시작 상태가 1 MB 를 넘는다.
  - 목록에 보일 정보 (`describe`): 날짜·맵·참가자·진영·길이, 기록한 사람의 자리, 패치 옵션(재생 때 같은 옵션으로 띄운다).
  - 재생할 때는 다시 풀어 DLL 에 넘긴다 (`unpack`).
파일: 머리 1024바이트(REPLAY_HEAD) + 시작 상태(게임의 저장 파일 그대로) + 맵 파일(.SKM 그대로, 있으면) + 기록 줄들
  (1 명령: 프레임·자리·길이·바이트 / 2 난수 확인 / 3 플레이어 빼기 / 4 끝: 프레임·걸린 시간·자리 상태).
"""
from __future__ import annotations

import gzip
import os
import struct
import time
from pathlib import Path

MAGIC = b"SGREPLY1"
HEAD_SIZE = 1024
HEAD = struct.Struct("<8s8IQ16s8s8s192s160s306sBI")      # replay.c REPLAY_HEAD
EXT = ".sgreplay"
RAW = ".sgreplay.raw"
FACTIONS = {0: "신라", 1: "고구려", 2: "백제"}             # SamKook.exe 0x4657EC·E4·DC (조합형 글)
MIN_FRAMES = 300                                           # 이보다 짧은 기록은 남기지 않는다 (방에서 바로 나온 경우)
EXEC, CHECK, DROP, END = 1, 2, 3, 4


class ReplayError(Exception):
    pass


def text(raw: bytes) -> str:
    """게임 글자 → 문자열. 게임 자체의 글은 조합형(johab), 로비에서 온 이름은 완성형(cp949)이다."""
    raw = raw.split(b"\0")[0]
    if not raw:
        return ""
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError:
        pass
    found = []
    for enc in ("cp949", "johab"):
        try:
            found.append(raw.decode(enc).strip())
        except UnicodeDecodeError:
            pass
    for s in found:                                        # 흔한 글자(KS X 1001)로만 된 쪽이 맞는 해석이다
        try:
            if len(s.encode("euc_kr")) <= 2 * len(s):      # (Python 은 KS X 1001 밖의 한글을 8바이트로 쓴다)
                return " ".join(s.split())
        except UnicodeEncodeError:
            pass
    return found[0] if found else raw.decode("cp949", "replace").strip()


def read_bytes(path) -> bytes:
    p = Path(path)
    data = p.read_bytes()
    if data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError) as exc:
            raise ReplayError(f"리플레이 파일이 손상되었습니다: {exc}") from None
    return data


def parse(data: bytes) -> dict:
    """머리와 기록 줄을 읽는다. 끝 표시가 없으면(게임이 꺼진 경기) 읽은 데까지."""
    if len(data) < HEAD_SIZE or data[:8] != MAGIC:
        raise ReplayError("삼국통일 리플레이 파일이 아닙니다.")
    (_, head_size, save_size, network, seed, count, local, flags, delay, started, observer, states, factions, names, info,
     map_block, mission, map_size) = HEAD.unpack_from(data)
    if head_size != HEAD_SIZE or save_size == 0 or HEAD_SIZE + save_size + map_size > len(data):
        raise ReplayError("리플레이 파일이 손상되었습니다 (시작 상태가 없습니다).")
    at = HEAD_SIZE + save_size + map_size
    frames = commands = checks = 0
    ended, ms, final = False, 0, bytes(8)
    drops = []
    size = len(data)
    while at + 5 <= size:
        kind = data[at]
        frame = struct.unpack_from("<I", data, at + 1)[0]
        if kind == EXEC:
            if at + 7 > size or at + 7 + data[at + 6] > size:
                break
            at += 7 + data[at + 6]
            commands += 1
        elif kind == CHECK:
            if at + 13 > size:
                break
            at += 13
            checks += 1
        elif kind == DROP:
            if at + 6 > size:
                break
            drops.append(data[at + 5])
            at += 6
        elif kind == END:
            if at + 17 > size:
                break
            ms = struct.unpack_from("<I", data, at + 5)[0]
            final = data[at + 9:at + 17]
            frames = max(frames, frame)
            ended = True
            break
        else:
            break
        frames = max(frames, frame)
    local = local if local < 8 else 0
    players = []
    for i in range(8):
        if states[i] in (2, 3):                            # 2 컴퓨터, 3 사람
            name = text(names[i * 24:(i + 1) * 24]) or ("컴퓨터" if states[i] == 2 else f"플레이어 {i + 1}")
            players.append({"slot": i, "name": name, "faction": FACTIONS.get(factions[i], "?"), "computer": states[i] == 2,
                            "local": i == local, "left": ended and final[i] not in (2, 3)})
    map_path = text(map_block).replace("/", "\\")
    seconds = ms / 1000 if ms else frames * (delay or 40) / 1000
    return {"valid": True, "network": bool(network), "local": local, "flags": flags, "delay": delay, "seed": seed, "rng_count": count,
            "started": started / 10_000_000 - 11644473600 if started else 0, "players": players,
            "map": Path(map_path.split("\\")[-1]).stem if map_path else ("" if not mission else f"임무 {mission}"),
            "info": info.split(b"\0")[0].decode("ascii", "replace"), "frames": frames, "commands": commands, "checks": checks,
            "ended": ended, "seconds": seconds, "drops": drops, "save_size": save_size, "map_size": map_size,
            "observer": bool(observer[8]) and bool(observer[local])}


def describe(path) -> dict:
    p = Path(path)
    st = p.stat()
    base = {"path": p, "size": st.st_size, "modified": st.st_mtime}
    try:
        return {**parse(read_bytes(p)), **base}
    except (ReplayError, OSError, struct.error) as exc:
        return {**base, "valid": False, "error": str(exc), "players": [], "map": "", "started": 0, "seconds": 0, "frames": 0,
                "network": False, "info": ""}


def when(info: dict) -> float:
    return info.get("started") or info["modified"]


def players_text(info: dict) -> str:
    return ", ".join(f"{p['name']} ({p['faction']})" + ("★" if p["local"] else "") for p in info["players"]) or "-"


def duration_text(info: dict) -> str:
    s = int(info.get("seconds") or 0)
    return f"{s // 60}분 {s % 60:02d}초" + ("" if info.get("ended", True) else " (끝까지 기록되지 않음)")


def scan(folder: Path) -> list:
    """최신순 [describe]."""
    try:
        files = [p for p in Path(folder).iterdir() if p.name.endswith(EXT)]
    except OSError:
        return []
    rows = []
    for p in files:
        try:
            rows.append(describe(p))
        except OSError:
            pass
    rows.sort(key=when, reverse=True)
    return rows


def collect(folder: Path, busy=False) -> list:
    """게임이 쓴 .raw 를 줄여 .sgreplay 로. busy = 게임이 켜져 있다(가장 새 .raw 는 쓰는 중일 수 있어 건드리지 않는다).
    돌려주는 값 = 새로 생긴 리플레이 [Path]. 너무 짧은 기록은 지운다."""
    try:
        raws = sorted(p for p in Path(folder).iterdir() if p.name.endswith(RAW))
    except OSError:
        return []
    if busy and raws:
        raws = raws[:-1]
    made = []
    for raw in raws:
        try:
            data = raw.read_bytes()
            try:
                info = parse(data)
            except ReplayError:
                info = None
            if info and info["frames"] >= MIN_FRAMES:
                out = raw.with_name(raw.name[:-len(RAW)] + EXT)
                tmp = out.with_name(out.name + ".tmp")
                with gzip.open(tmp, "wb", compresslevel=6) as f:
                    f.write(data)
                os.replace(tmp, out)
                made.append(out)
            raw.unlink()
        except OSError:
            continue                                       # 아직 쓰는 중 → 다음에
    return made


def unpack(path, folder: Path) -> Path:
    """재생용: 풀어 놓은 파일 (게임 안 DLL 이 읽는다)."""
    data = read_bytes(path)
    parse(data)
    out = Path(folder) / "playing.raw.tmp"
    out.write_bytes(data)
    return out


def log_lines(folder: Path, pid: int, limit=400_000) -> list:
    """게임 안 DLL 의 기록(replay.log)에서 그 프로세스의 줄."""
    try:
        with open(Path(folder) / "replay.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - limit))
            raw = f.read().decode("ascii", "replace")
    except OSError:
        return []
    mark = f"[{pid}] "
    return [line.split(mark, 1)[1].strip() for line in raw.splitlines() if mark in line]


def recent_log(folder: Path, limit=6000) -> str:
    try:
        return (Path(folder) / "replay.log").read_bytes()[-limit:].decode("ascii", "replace")
    except OSError:
        return ""


def trim_log(folder: Path, limit=1_000_000):
    log_file = Path(folder) / "replay.log"
    try:
        if log_file.stat().st_size > limit:
            os.replace(log_file, Path(folder) / "replay.prev.log")
    except OSError:
        pass


def date_text(info: dict) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(when(info)))
