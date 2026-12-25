"""삼국통일 FreeNet 런처(japanoxx-afk/samguk) 소스를 통합런처로 옮겨 온다 — 사람이 돌려도 되고, CI 가 자동으로 돌린다.

    python tools/sync_samguk.py <samguk 저장소 폴더>
    python tools/sync_samguk.py --mark-ported        (samguk_engine.py·samguk.py·서버 이식을 맞춘 뒤)

삼국통일 런처는 C# 하나다 (SamKookLauncher/). 두 부분으로 나눠 옮긴다.
- 게임 실행 파일 패치 (*Patch.cs + *.manifest): **원본 그대로 컴파일**한다 (tools/build_samguk_patcher.py →
  samguk-patch.exe). 멀티는 모든 PC 의 패치가 바이트까지 같아야 하고 원본이 자주 바뀌므로 손으로 옮기지 않는다.
- 런처 화면·게임 준비·로비 서버 (SamKookLauncher.cs·GameOptions.cs·MapDownloads.cs·LegacyHash.cs·build.ps1):
  arena_games/samguk_engine.py·samguk.py·samguk_server.py 에 **손으로 이식**했다. 이식한 파일의 SHA-256 을 UPSTREAM.json
  "ported" 에 적는다 (판 번호만 바뀐 것은 같은 것으로 본다). 바뀌면 tests/test_samguk_engine.py 가 알려 준다 → 이식을 맞추고 --mark-ported.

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
DEST = ROOT / "arena_games" / "samguk_core"
REPO = "japanoxx-afk/samguk"
LAUNCHER = "SamKookLauncher"
# 손으로 옮긴 원본. 바뀌면 이식을 다시 맞춰야 한다.
PORTED = ("SamKookLauncher.cs", "GameOptions.cs", "MapDownloads.cs", "LegacyHash.cs", "build.ps1")
# 원본에서 가져오지 않는 C#: 시험 프로그램, 원본 런처만 쓰는 도우미 (통합런처가 대신하거나 옮기지 않음)
SKIP_CS = ("AuthTests.cs", "MapDownloadTests.cs", "MapStartsTests.cs", "RuntimeTests.cs", "UpdateProbe.cs")
VERSION = re.compile(r"\d+\.\d+\.\d+(?:\.\d+)?")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def port_hash(data: bytes) -> str:
    """이식 기준 해시: 판 번호(1.14.4)만 바뀐 파일은 같은 값 — 판마다 이식을 다시 확인하지 않게."""
    return sha256(VERSION.sub("N", data.decode("utf-8-sig", errors="replace")).replace("\r\n", "\n").encode("utf-8"))


def launcher_version(src: Path) -> str:
    text = (src / LAUNCHER / "SamKookLauncher.cs").read_text(encoding="utf-8-sig")
    m = re.search(r'AssemblyVersion\("(\d+\.\d+\.\d+)', text)
    return m.group(1) if m else ""


def sync(src: Path) -> dict:
    src = Path(src).resolve()
    base = src / LAUNCHER
    if not (base / "SamKookLauncher.cs").is_file() or not (base / "QueuePatch.cs").is_file():
        raise SystemExit(f"삼국통일 런처 저장소가 아닙니다: {src}")
    old = {}
    try:
        old = json.loads((DEST / "UPSTREAM.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if DEST.exists():
        shutil.rmtree(DEST)
    files = {}

    def copy(source: Path, rel: str):
        out = DEST / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, out)
        files[rel] = sha256(out.read_bytes())

    for p in sorted(base.glob("*.cs")):
        if p.name not in SKIP_CS:
            copy(p, f"src/{p.name}")
    for p in sorted(base.glob("*.manifest")):
        copy(p, f"src/{p.name}")
    for name in ("build.ps1", "README.md", "update.json"):
        copy(base / name, f"src/{name}" if name == "build.ps1" else name)
    for p in sorted((base / "vendor" / "cnc-ddraw").iterdir()):
        if p.is_file():
            copy(p, f"cnc-ddraw/{p.name}")
    copy(src / "maps" / "catalog.tsv", "maps/catalog.tsv")
    try:
        commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = ""
    version = launcher_version(src)
    ported = {name: port_hash((DEST / "src" / name).read_bytes()) for name in PORTED}
    info = {
        "repo": REPO,
        "source": f"{REPO}@{commit}" if commit else str(src),
        "commit": commit,
        "launcher_version": version,
        "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "files": files,
        "port_hashes": ported,                                   # 지금 복사본의 이식 기준 해시
        "ported": old.get("ported") or ported,                   # 이식이 맞춰진 해시 (--mark-ported 가 갱신)
        "ported_version": old.get("ported_version") or version,
    }
    (DEST / "UPSTREAM.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "CORE.md").write_text(
        "# samguk_core — 삼국통일 FreeNet 런처 소스 복사본\n\n"
        f"- 원본: {info['source']} (런처 v{version})\n"
        "- `tools/sync_samguk.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).\n"
        "- src/*Patch.cs·*.manifest: 게임 실행 파일 패치. 빌드 때 `tools/build_samguk_patcher.py` 가 그대로 컴파일\n"
        "- src/ 의 나머지 C#: `arena_games/samguk_engine.py`·`samguk.py`·`samguk_server.py` 에 이식\n"
        "- cnc-ddraw/: 창모드·테두리 없는 전체화면용 화면 모듈, maps/catalog.tsv: 배포 맵 목록\n",
        encoding="utf-8")
    return info


def mark_ported():
    path = DEST / "UPSTREAM.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    info["ported"] = dict(info["port_hashes"])
    info["ported_version"] = info["launcher_version"]
    path.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return info


def stale_ports(info=None) -> list:
    info = info or json.loads((DEST / "UPSTREAM.json").read_text(encoding="utf-8"))
    return [name for name in PORTED if info.get("ported", {}).get(name) != info.get("port_hashes", {}).get(name)]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source", nargs="?")
    ap.add_argument("--mark-ported", action="store_true", help="이식을 맞춘 뒤 호출")
    a = ap.parse_args()
    if a.mark_ported:
        i = mark_ported()
        print(f"이식 완료 표시: 삼국통일 런처 v{i['launcher_version']}")
    else:
        if not a.source:
            ap.error("samguk 저장소 폴더를 주세요")
        i = sync(Path(a.source))
        stale = stale_ports(i)
        print(f"삼국통일 런처 v{i['launcher_version']} ({i['source']}) → {DEST}")
        print(f"파일 {len(i['files'])}개")
        if stale:
            print("※ 원본이 바뀌어 이식을 맞춰야 합니다: " + ", ".join(stale))
