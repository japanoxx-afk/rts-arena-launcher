"""천년의신화 런처(1000year) 소스를 통합런처로 옮겨 온다 — 사람이 돌려도 되고, CI 가 자동으로 돌린다.

    python tools/sync_mmyth.py <1000year 저장소 폴더>
    python tools/sync_mmyth.py --mark-ported        (mmyth_engine.py·mmyth.py 이식을 맞춘 뒤)

천년의신화 런처는 세 부분이다.
- 런처 화면·게임 준비 (C#, src/*.cs): Python 으로 옮길 수 없어 arena_games/mmyth_engine.py·mmyth.py 에 **손으로 이식**했다.
  원본은 mmyth_core/src/ 에 함께 복사하고 SHA-256 을 UPSTREAM.json "ported" 에 적는다. 원본 C# 이 바뀌면
  tests/test_mmyth_engine.py 가 알려 준다 → 이식을 맞추고 --mark-ported.
- 게임 엔진 (C++, native/): 게임 프로세스 안에서 도는 MythReplay.dll (리플레이 기록·재생, 단축키, 영웅 초상화,
  인터넷 대전 주소·입력 칸·중계). 원본 그대로 복사하고 빌드 때 MSVC 로 컴파일한다 (tools/build_mmyth_engine.py,
  원본 native/build-replay.cmd 와 같은 인수).
- 데이터: 실행 파일 패치 레시피(compat/*.json — 원본 MMyth.exe 해시·결과 해시 고정), cnc-ddraw(third-party/), 패치노트.

복사본은 고치지 않는다.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "arena_games" / "mmyth_core"
REPO = "japanoxx-afk/1000year"
# mmyth_engine.py / mmyth.py 에 손으로 옮긴 C#. 바뀌면 이식을 다시 맞춰야 한다.
PORTED = ("Core.cs", "Launcher.cs", "Replays.cs", "ReplayArchive.cs", "ReplayProcess.cs", "Hotkeys.cs")
THIRD_PARTY = ("ddraw.dll", "LICENSE.cnc-ddraw", "SOURCE.txt")
NATIVE_SKIP = ()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def launcher_version(src: Path) -> str:
    m = re.search(r'Version="(\d+(?:\.\d+)+)"', (src / "src" / "Core.cs").read_text(encoding="utf-8-sig"))
    return m.group(1) if m else ""


def sync(src: Path) -> dict:
    src = Path(src).resolve()
    if not (src / "src" / "Core.cs").is_file() or not (src / "native" / "replay.cpp").is_file():
        raise SystemExit(f"천년의신화 런처 저장소가 아닙니다: {src}")
    old = {}
    try:
        old = json.loads((DEST / "UPSTREAM.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if DEST.exists():
        shutil.rmtree(DEST)
    files = {}

    def copy(rel: str):
        out = DEST / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, out)
        files[rel] = sha256(out.read_bytes())

    for cs in PORTED:
        copy(f"src/{cs}")
    for f in sorted(p.name for p in (src / "native").iterdir() if p.is_file() and p.name not in NATIVE_SKIP):
        copy(f"native/{f}")
    for f in sorted(p.name for p in (src / "compat").glob("*.json")):
        copy(f"compat/{f}")
    for f in THIRD_PARTY:
        copy(f"third-party/{f}")
    copy("PATCHNOTES.md")
    copy("scripts/build.ps1")          # 레시피 ↔ 리소스 이름 (이식 계약 검사용)
    try:
        commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = ""
    version = launcher_version(src)
    info = {
        "repo": REPO,
        "source": f"{REPO}@{commit}" if commit else str(src),
        "commit": commit,
        "launcher_version": version,
        "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "files": files,
        # 이식이 맞춰진 C# 의 SHA-256 (이식을 고친 사람이 갱신: --mark-ported)
        "ported": old.get("ported") or {cs: files[f"src/{cs}"] for cs in PORTED},
        "ported_version": old.get("ported_version") or version,
    }
    (DEST / "UPSTREAM.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "README.md").write_text(
        "# mmyth_core — 천년의신화 런처 소스 복사본\n\n"
        f"- 원본: {info['source']} (천년의신화 런처 v{version})\n"
        "- `tools/sync_mmyth.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).\n"
        "- src/: C# 원본. `arena_games/mmyth_engine.py`·`mmyth.py` 에 이식\n"
        "- native/: 게임 엔진 MythReplay.dll 소스. 빌드 때 `tools/build_mmyth_engine.py` 로 컴파일\n"
        "- compat/: 실행 파일 패치 레시피, third-party/: cnc-ddraw\n",
        encoding="utf-8")
    return info


def mark_ported():
    path = DEST / "UPSTREAM.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    info["ported"] = {cs: info["files"][f"src/{cs}"] for cs in PORTED}
    info["ported_version"] = info["launcher_version"]
    path.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return info


def stale_ports(info=None) -> list:
    info = info or json.loads((DEST / "UPSTREAM.json").read_text(encoding="utf-8"))
    return [cs for cs in PORTED if info.get("ported", {}).get(cs) != info["files"].get(f"src/{cs}")]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source", nargs="?")
    ap.add_argument("--mark-ported", action="store_true", help="mmyth_engine.py 이식을 맞춘 뒤 호출")
    a = ap.parse_args()
    if a.mark_ported:
        i = mark_ported()
        print(f"이식 완료 표시: 천년의신화 런처 v{i['launcher_version']}")
    else:
        if not a.source:
            ap.error("1000year 저장소 폴더를 주세요")
        i = sync(Path(a.source))
        stale = stale_ports(i)
        print(f"천년의신화 런처 v{i['launcher_version']} ({i['source']}) → {DEST}")
        print(f"파일 {len(i['files'])}개")
        if stale:
            print("※ 원본 C# 이 바뀌어 mmyth_engine.py 이식을 맞춰야 합니다: " + ", ".join(stale))
