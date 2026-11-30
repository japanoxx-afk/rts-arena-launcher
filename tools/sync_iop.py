"""임팩트 오브 파워 런처(iop) 소스를 통합런처로 옮겨 온다 — 사람이 돌려도 되고, CI 가 자동으로 돌린다.

    python tools/sync_iop.py <iop 저장소 폴더>

- iop_launcher.py 가 (직접·간접, 함수 안 import 포함) 쓰는 저장소 안 .py 를 모두 arena_games/iop_core/ 로 **그대로** 복사한다
  (iop_server 패키지 포함). 웹 맵 에디터 HTML, cnc-ddraw(game-assets: manifest·ddraw.dll·ddraw.ini·라이선스)도 복사한다.
  게임 실행 파일(game-assets/…/iop.exe)은 넣지 않는다 — 원본 런처처럼 필요할 때 GitHub 에서 받아 SHA-256 을 확인한다.
- iop_core/UPSTREAM.json 에 원본 커밋·런처 버전·파일 해시를 적는다.

복사본은 고치지 않는다. 통합런처 쪽 연결은 arena_games/iop_engine.py 가 맡는다.
"""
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
DEST = ROOT / "arena_games" / "iop_core"
REPO = "japanoxx-afk/iop"
ENTRY = "iop_launcher"
DATA = ("map_editor_web/IOPMapEditor.html", "game-assets/manifest.json", "game-assets/CNC-DDRAW-LICENSE.txt",
        "README.md")


def _local(src: Path, dotted: str):
    base = src.joinpath(*dotted.split("."))
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    if (base / "__init__.py").is_file():
        return base / "__init__.py"
    return None


def module_closure(src: Path, entry=ENTRY) -> list[str]:
    seen, todo = set(), [entry]
    while todo:
        name = todo.pop()
        if name in seen or not _local(src, name):
            continue
        seen.add(name)
        tree = ast.parse(_local(src, name).read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                cands = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                cands = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 1:      # 패키지 안 상대 import (from .x import y)
                pkg = name if _local(src, name).name == "__init__.py" else name.rpartition(".")[0]
                base = f"{pkg}.{node.module}" if node.module else pkg
                cands = [base] + [f"{base}.{a.name}" for a in node.names]
            else:
                continue
            for c in cands:
                parts = c.split(".")
                todo.extend(".".join(parts[:i]) for i in range(1, len(parts) + 1))
    return sorted(seen)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sync(src: Path) -> dict:
    src = Path(src).resolve()
    launcher = src / "iop_launcher.py"
    if not launcher.is_file():
        raise SystemExit(f"임팩트 오브 파워 런처 저장소가 아닙니다: {src}")
    version = re.search(r'^VERSION = "([^"]+)"', launcher.read_text(encoding="utf-8-sig"), re.M).group(1)
    modules = module_closure(src)
    if DEST.exists():
        shutil.rmtree(DEST)
    files = {}

    def copy(rel: str):
        out = DEST / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, out)
        files[rel] = sha256(out.read_bytes())

    for m in modules:
        copy(_local(src, m).relative_to(src).as_posix())
    for rel in DATA:
        copy(rel)
    manifest = json.loads((src / "game-assets" / "manifest.json").read_text(encoding="utf-8-sig"))
    for name in ("ddraw.dll", "ddraw.ini"):                      # 원본 런처 exe 에 들어가는 그래픽 파일
        copy("game-assets/" + manifest["files"][name]["url"].split("/game-assets/", 1)[1])
    try:
        commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = ""
    info = {"repo": REPO, "source": f"{REPO}@{commit}" if commit else str(src), "commit": commit,
            "launcher_version": version, "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "modules": modules, "files": files}
    (DEST / "UPSTREAM.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "README_CORE.md").write_text(
        "# iop_core — 임팩트 오브 파워 런처 소스 복사본\n\n"
        f"- 원본: {info['source']} (런처 v{version})\n"
        "- `tools/sync_iop.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).\n", encoding="utf-8")
    return info


if __name__ == "__main__":
    i = sync(Path(sys.argv[1]))
    print(f"임팩트 오브 파워 런처 v{i['launcher_version']} ({i['source']}) → {DEST}")
    print(f"모듈 {len(i['modules'])}개, 파일 {len(i['files'])}개")
