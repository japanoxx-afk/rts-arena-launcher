"""태조왕건 런처(wanggun) 소스를 통합런처로 옮겨 온다 — 사람이 돌려도 되고, CI 가 자동으로 돌린다.

    python tools/sync_wanggun.py <wanggun 소스 폴더> [--exe <같은 버전 WangGunLauncher-v*.exe>]

- launcher.py 가 (직접·간접, 함수 안의 import 포함) 쓰는 저장소 안 .py 를 모두 찾아
  arena_games/wanggun_core/ 로 그대로 복사한다 (tools/ 아래 모듈은 tools/ 에).
- 게임 수정 데이터 runtime-patches.zip 은 저장소에 넣지 않는다 (59 MB). 소스 폴더의 파일이나
  --exe 로 준 태조왕건 런처 exe 안의 파일에서 SHA-256·크기만 UPSTREAM.json 에 적고,
  빌드 때 tools/fetch_wanggun_data.py 가 태조왕건 런처 Release 에서 꺼내 같은 값인지 확인한다.
- wanggun_core/UPSTREAM.json 에 원본(커밋 또는 PC 폴더)·태조왕건 런처 버전·Release 주소를 적는다.

복사본은 고치지 않는다. 통합런처 쪽 연결은 arena_games/wanggun_engine.py 가 맡는다.
"""
import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "arena_games" / "wanggun_core"
REPO = "japanoxx-afk/wanggun"
PATCHES = "runtime-patches.zip"
KEEP = (PATCHES,)                     # 빌드 때 받아 두는 파일 (동기화가 지우지 않는다)


def _local(src: Path, dotted: str):
    path = src.joinpath(*dotted.split(".")).with_suffix(".py")
    return path if path.is_file() else None


def module_closure(src: Path, entry="launcher") -> list[str]:
    """entry 에서 시작해 저장소 안 모듈 이름(점 표기)을 모두 모은다."""
    seen, todo = set(), [entry]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        tree = ast.parse(_local(src, name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                cands = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                cands = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            else:
                continue
            todo.extend(c for c in cands if _local(src, c) and c not in seen)
    return sorted(seen)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sync(src: Path, exe: Path | None = None) -> dict:
    src = Path(src).resolve()
    launcher = src / "launcher.py"
    if not launcher.is_file():
        raise SystemExit(f"태조왕건 런처 소스 폴더가 아닙니다: {src}")
    version = re.search(r'^APP_VERSION = "([^"]+)"', launcher.read_text(encoding="utf-8"), re.M).group(1)
    try:
        published = json.loads((src / "version.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        published = {}
    release_url = published.get("launcher_url", "") if published.get("launcher_version") == version else ""

    if (src / PATCHES).is_file():
        patches = (src / PATCHES).read_bytes()
    elif exe:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import pyi_archive
        patches = pyi_archive.extract(exe, PATCHES)
    else:
        raise SystemExit(f"{PATCHES} 가 소스 폴더에 없습니다. --exe 로 같은 버전 태조왕건 런처 exe 를 주세요.")

    modules = module_closure(src)
    kept = {k: (DEST / k).read_bytes() for k in KEEP if (DEST / k).is_file()}
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)
    files = {}
    for m in modules:
        rel = Path(*m.split(".")).with_suffix(".py")
        out = DEST / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, out)
        files[rel.as_posix()] = sha256(out.read_bytes())
    for k, data in kept.items():
        if k == PATCHES and sha256(data) == sha256(patches):
            (DEST / k).write_bytes(data)

    try:
        commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(src), "status", "--porcelain", "--", *files],
                                    capture_output=True, text=True).stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        commit, dirty = "", True
    info = {
        "repo": REPO,
        "source": f"{REPO}@{commit}" if commit and not dirty else "태조왕건 런처 개발 폴더 (GitHub 에 올리지 않은 소스)",
        "commit": commit if commit and not dirty else "",
        "launcher_version": version,
        "release_url": release_url,
        "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "modules": modules,
        "files": files,
        "runtime_patches": {"member": PATCHES, "size": len(patches), "sha256": sha256(patches)},
    }
    (DEST / "UPSTREAM.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "README.md").write_text(
        "# wanggun_core — 태조왕건 런처 소스 복사본\n\n"
        f"- 원본: {info['source']} (태조왕건 런처 v{version})\n"
        "- `tools/sync_wanggun.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).\n"
        f"- `{PATCHES}` (게임 수정 데이터)는 저장소에 없다. 빌드 때 `tools/fetch_wanggun_data.py` 가\n"
        "  태조왕건 런처 Release exe 에서 꺼내 UPSTREAM.json 의 SHA-256 과 맞춰 본다.\n"
        "- 통합런처 연결부: `arena_games/wanggun_engine.py`\n", encoding="utf-8")
    return info


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("src", type=Path)
    ap.add_argument("--exe", type=Path)
    a = ap.parse_args()
    r = sync(a.src, a.exe)
    print(f"synced wanggun v{r['launcher_version']} ({r['source']}): {len(r['modules'])} modules, "
          f"{PATCHES} sha256 {r['runtime_patches']['sha256'][:12]}")
