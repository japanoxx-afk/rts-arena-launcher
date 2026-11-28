"""라크무 런처(new-rakum) 소스를 통합런처로 옮겨 온다 — 사람이 돌려도 되고, CI 가 자동으로 돌린다.

    python tools/sync_rhakmu.py <new-rakum 체크아웃 경로>

- launcher.py 가 (직접·간접) import 하는 저장소 안 .py 를 모두 찾아 arena_games/rhakmu_core/ 로 복사한다.
  import 목록은 launcher.py 를 읽어 매번 다시 계산하므로, 라크무 쪽에 모듈이 늘어도 따라온다.
- 게임 실행에 필요한 데이터 파일(DATA)과 rkp2p 소스도 복사한다. (TG_Net.dll 은 빌드 때 만든다)
- 맵 에디터 데이터(map_editor_web/editor, mod)는 복사하지 않는다: 통합런처가 실행 때 받아 캐시한다.
- rhakmu_core/UPSTREAM.json 에 저장소 커밋·라크무 런처 버전을 적는다.

복사본은 고치지 않는다. 통합런처 쪽 연결은 arena_games/rhakmu_engine.py 가 맡는다.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "arena_games" / "rhakmu_core"

# 라크무 런처 .spec 의 datas 중 게임 실행에 쓰이는 것 (원본 경로, 복사할 상대 경로)
DATA = [
    ("viewport_release.json", "viewport_release.json"),
    ("minimap_release.json", "minimap_release.json"),
    ("map_preview_colors.json", "map_preview_colors.json"),
    ("map_preview_tiles", "map_preview_tiles"),
    ("cnc_ddraw", "cnc_ddraw"),
    ("game_backup/Rhakmu.exe", "game_1000d/Rhakmu.exe"),
    ("rkp2p", "rkp2p"),                       # 소스만 (빌드 산출물 제외) → CI 가 TG_Net.dll 을 만든다
]
SKIP_SUFFIX = (".dll", ".exe", ".lib", ".pdb", ".a", ".pyc")


def module_closure(src: Path, entry="launcher") -> list[str]:
    local = {p.stem for p in src.glob("*.py")}
    seen, todo = set(), [entry]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        tree = ast.parse((src / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module.split(".")[0]]
            else:
                continue
            todo.extend(n for n in names if n in local and n not in seen)
    return sorted(seen)


def _copy_tree(src: Path, dst: Path, skip_built: bool):
    for p in src.rglob("*"):
        if p.is_dir() or "__pycache__" in p.parts:
            continue
        if skip_built and p.suffix.lower() in SKIP_SUFFIX:
            continue
        out = dst / p.relative_to(src)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, out)


def sync(src: Path) -> dict:
    src = Path(src).resolve()
    if not (src / "launcher.py").is_file():
        raise SystemExit(f"new-rakum 체크아웃이 아닙니다: {src}")
    modules = module_closure(src)
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)
    for m in modules:
        shutil.copy2(src / f"{m}.py", DEST / f"{m}.py")
    for rel_src, rel_dst in DATA:
        s, d = src / rel_src, DEST / rel_dst
        if s.is_dir():
            _copy_tree(s, d, skip_built=(rel_src == "rkp2p"))
        else:
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)
    version = re.search(r'^APP_VERSION = "([^"]+)"', (src / "launcher.py").read_text(encoding="utf-8"), re.M).group(1)
    try:
        commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    info = {
        "repo": "japanoxx-afk/new-rakum",
        "commit": commit,
        "launcher_version": version,
        "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "modules": modules,
        "data": [d for _, d in DATA],
    }
    (DEST / "UPSTREAM.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "README.md").write_text(
        "# rhakmu_core — 라크무 런처(new-rakum) 소스 복사본\n\n"
        f"- 원본: {info['repo']} @ {commit[:12]} (라크무 런처 v{version})\n"
        "- `tools/sync_rhakmu.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).\n"
        "- 통합런처 연결부: `arena_games/rhakmu_engine.py`\n", encoding="utf-8")
    return info


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    result = sync(Path(sys.argv[1]))
    print(f"synced new-rakum {result['commit'][:12]} (launcher v{result['launcher_version']}): "
          f"{len(result['modules'])} modules")
