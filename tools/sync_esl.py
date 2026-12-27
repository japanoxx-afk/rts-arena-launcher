"""조선의반격 ESL 런처(japanoxx-afk/esl) 소스를 통합런처로 옮겨 온다 — 사람이 돌려도 되고, CI 가 자동으로 돌린다.

    python tools/sync_esl.py <esl 저장소 폴더>
    python tools/sync_esl.py --mark-ported        (esl_engine.py·esl.py 이식을 맞춘 뒤)

ESL 런처는 두 부분이다 (천년의신화와 같은 방식 — tools/sync_mmyth.py).
- 런처 화면·게임 준비 (C#, src/*.cs): arena_games/esl_engine.py·esl.py 에 **손으로 이식**했다. 원본은 esl_core/src/ 에
  복사하고 이식한 파일의 SHA-256 을 UPSTREAM.json "ported" 에 적는다. 바뀌면 tests/test_esl_engine.py 가 알려 준다
  → 이식을 맞추고 --mark-ported.
- 게임 안 DLL (C, native/*.c): esl_menu.dll (메뉴 '리플레이' 버튼·리플레이 기록·재생·와이드 화면·창모드·인터넷 대전 주소·중계).
  원본 그대로 복사하고 빌드 때 컴파일한다 (tools/build_esl_engine.py, 원본 native/build.cmd 와 같은 소스·라이브러리).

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
DEST = ROOT / "arena_games" / "esl_core"
REPO = "japanoxx-afk/esl"
# esl_engine.py / esl.py 에 손으로 옮긴 C#. 바뀌면 이식을 다시 맞춰야 한다.
PORTED = ("AppInfo.cs", "GameSession.cs", "Settings.cs", "ReplayFile.cs", "ReplayListForm.cs", "WideScreen.cs",
          "WindowMode.cs", "ArenaUpload.cs", "Program.cs", "LauncherForm.cs", "GameInstance.cs", "LaunchTrace.cs", "GameConfig.cs")
NATIVE_SKIP = ()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def launcher_version(src: Path) -> str:
    m = re.search(r'Version="(\d+(?:\.\d+)+)"', (src / "src" / "AppInfo.cs").read_text(encoding="utf-8-sig"))
    return m.group(1) if m else ""


def sync(src: Path) -> dict:
    src = Path(src).resolve()
    if not (src / "src" / "AppInfo.cs").is_file() or not (src / "native" / "esl_menu.c").is_file():
        raise SystemExit(f"ESL 런처 저장소가 아닙니다: {src}")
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

    for f in sorted(p.name for p in (src / "src").glob("*.cs")):
        copy(f"src/{f}")
    for f in sorted(p.name for p in (src / "native").iterdir() if p.is_file() and p.name not in NATIVE_SKIP):
        copy(f"native/{f}")
    copy("PATCHNOTES.md")
    copy("README.md")
    if (src / "docs" / "REPLAY.md").is_file():
        copy("docs/REPLAY.md")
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
    (DEST / "CORE.md").write_text(
        "# esl_core — 조선의반격 ESL 런처 소스 복사본\n\n"
        f"- 원본: {info['source']} (ESL 런처 v{version})\n"
        "- `tools/sync_esl.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).\n"
        "- src/: C# 원본. `arena_games/esl_engine.py`·`esl.py` 에 이식\n"
        "- native/: 게임 안 DLL esl_menu.dll 소스. 빌드 때 `tools/build_esl_engine.py` 로 컴파일\n",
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
    ap.add_argument("--mark-ported", action="store_true", help="esl_engine.py 이식을 맞춘 뒤 호출")
    a = ap.parse_args()
    if a.mark_ported:
        i = mark_ported()
        print(f"이식 완료 표시: ESL 런처 v{i['launcher_version']}")
    else:
        if not a.source:
            ap.error("esl 저장소 폴더를 주세요")
        i = sync(Path(a.source))
        stale = stale_ports(i)
        print(f"ESL 런처 v{i['launcher_version']} ({i['source']}) → {DEST}")
        print(f"파일 {len(i['files'])}개")
        if stale:
            print("※ 원본 C# 이 바뀌어 esl_engine.py 이식을 맞춰야 합니다: " + ", ".join(stale))
