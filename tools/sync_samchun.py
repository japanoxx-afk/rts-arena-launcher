"""삼국지천명2 런처(samchun) 소스를 통합런처로 옮겨 온다 — 사람이 돌려도 되고, CI 가 자동으로 돌린다.

    python tools/sync_samchun.py <samchun 저장소 폴더>

삼국지천명2 런처는 두 부분이다.
- 리플레이 엔진 (Python, tools/replay_engine.py): 경기 자동 기록·재생·검사·지도 동봉. 원래는 PyInstaller exe 로 따로 만들어
  C# 런처가 띄웠다. → 저장소 안 import 를 모두 따라가 arena_games/samchun_core/tools/ 로 **그대로** 복사하고,
  통합런처 exe 가 `--samchun-replay <인수>` 로 같은 코드를 실행한다.
- 런처 화면·게임 패치 (C#, src/*.cs): Python 으로 옮길 수 없어 arena_games/samchun_engine.py 에 **손으로 이식**했다.
  원본은 samchun_core/src/ 에 함께 복사하고, 이식한 파일의 SHA-256 을 UPSTREAM.json "ported" 에 적는다.
  원본 C# 이 바뀌면 테스트(tests/test_samchun_engine.py)가 알려 준다 → samchun_engine.py 를 맞추고 ported 값을 갱신한다.
  관전 도구(ReplayControls·LiveObserver 등)는 리플레이 엔진이 띄우는 별도 창이라 빌드 때 원본 C# 을 그대로 컴파일한다.
- 게임 패치 데이터(rally.bin 등)·cnc-ddraw·라이선스·패치노트는 assets/ licenses/ 로 복사한다.
  dgVoodoo(Direct3D·Voodoo 모드)는 '여러 프로그램용 런처에 넣는 배포'가 허용되지 않아 넣지 않는다 (assets/dgvoodoo/README.txt).

복사본은 고치지 않는다.
"""
import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "arena_games" / "samchun_core"
REPO = "japanoxx-afk/samchun"
ENTRY = "replay_engine"
ASSETS = ("rally.bin", "selection.bin", "editor-upgrade.bin", "cnc-ddraw.dll", "cnc-ddraw.ini", "unit-names.tsv")
LICENSES = ("replay-THIRD-PARTY.txt", "cnc-ddraw-LICENSE.txt")
# samchun_engine.py 에 손으로 옮긴 C# (런처 화면·게임 패치). 바뀌면 이식을 다시 맞춰야 한다.
PORTED = ("Launcher.cs", "GamePatches.cs", "CompatPatch.cs", "NetworkPatch.cs", "VideoMode.cs", "GraphicsRuntime.cs",
          "EditorLaunch.cs", "EditorUpgrade.cs", "ReplayEngine.cs", "ReplayWindow.cs", "ArenaUpload.cs",
          "LauncherDiagnostics.cs")
# 리플레이 엔진이 띄우는 관전 도구 (빌드 때 원본 그대로 컴파일, build-replay-engine.ps1 과 같은 파일·리소스)
CONTROLS = ("ReplayControls.cs", "LiveObserver.cs", "ObserverPlayerData.cs", "ObserverHud.cs")


def module_closure(tools: Path, entry=ENTRY) -> list[str]:
    seen, todo = set(), [entry]
    while todo:
        name = todo.pop()
        if name in seen or not (tools / f"{name}.py").is_file():
            continue
        seen.add(name)
        tree = ast.parse((tools / f"{name}.py").read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                todo.extend(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                todo.append(node.module.split(".")[0])
    return sorted(seen)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def launcher_version(src: Path) -> str:
    m = re.search(r'AssemblyVersion\("(\d+\.\d+\.\d+)', (src / "src" / "Launcher.cs").read_text(encoding="utf-8-sig"))
    return m.group(1) if m else ""


def sync(src: Path) -> dict:
    src = Path(src).resolve()
    if not (src / "tools" / f"{ENTRY}.py").is_file() or not (src / "src" / "Launcher.cs").is_file():
        raise SystemExit(f"삼국지천명2 런처 저장소가 아닙니다: {src}")
    old_ported = {}
    try:
        old_ported = json.loads((DEST / "UPSTREAM.json").read_text(encoding="utf-8")).get("ported", {})
    except (OSError, ValueError):
        pass
    modules = module_closure(src / "tools")
    if DEST.exists():
        shutil.rmtree(DEST)
    files = {}

    def copy(rel: str):
        out = DEST / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, out)
        files[rel] = sha256(out.read_bytes())

    for m in modules:
        copy(f"tools/{m}.py")
    for cs in sorted({*PORTED, *CONTROLS}):
        copy(f"src/{cs}")
    for a in ASSETS:
        copy(f"assets/{a}")
    copy("assets/dgvoodoo/README.txt")
    for lic in LICENSES:
        copy(f"licenses/{lic}")
    copy("PATCH_NOTES.txt")
    try:
        commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = ""
    version = launcher_version(src)
    current = {cs: files[f"src/{cs}"] for cs in PORTED}
    info = {
        "repo": REPO,
        "source": f"{REPO}@{commit}" if commit else str(src),
        "commit": commit,
        "launcher_version": version,
        "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "replay_modules": modules,
        "files": files,
        # 이식이 맞춰진 C# 의 SHA-256 (samchun_engine.py 를 고친 사람이 갱신: --mark-ported)
        "ported": old_ported or current,
        "ported_version": "",
    }
    (DEST / "UPSTREAM.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "README.md").write_text(
        "# samchun_core — 삼국지천명2 런처 소스 복사본\n\n"
        f"- 원본: {info['source']} (삼국지천명2 런처 v{version})\n"
        "- `tools/sync_samchun.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).\n"
        "- tools/: 리플레이 엔진 (통합런처 exe `--samchun-replay` 로 실행)\n"
        "- src/: C# 원본. 런처·게임 패치는 `arena_games/samchun_engine.py` 에 이식, 관전 도구는 빌드 때 컴파일\n",
        encoding="utf-8")
    return info


def mark_ported():
    """samchun_engine.py 를 원본 C# 에 맞춘 뒤: 지금 복사본의 C# 해시를 '이식 완료'로 적는다."""
    path = DEST / "UPSTREAM.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    info["ported"] = {cs: info["files"][f"src/{cs}"] for cs in PORTED}
    info["ported_version"] = info["launcher_version"]
    path.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return info


def stale_ports(info=None) -> list[str]:
    info = info or json.loads((DEST / "UPSTREAM.json").read_text(encoding="utf-8"))
    return [cs for cs in PORTED if info.get("ported", {}).get(cs) != info["files"].get(f"src/{cs}")]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source", nargs="?")
    ap.add_argument("--mark-ported", action="store_true", help="samchun_engine.py 이식을 맞춘 뒤 호출")
    a = ap.parse_args()
    if a.mark_ported:
        i = mark_ported()
        print(f"이식 완료 표시: 삼국지천명2 런처 v{i['launcher_version']}")
    else:
        i = sync(Path(a.source))
        stale = stale_ports(i)
        print(f"삼국지천명2 런처 v{i['launcher_version']} ({i['source']}) → {DEST}")
        print(f"리플레이 엔진 모듈 {len(i['replay_modules'])}개, 파일 {len(i['files'])}개")
        if stale:
            print("※ 원본 C# 이 바뀌어 samchun_engine.py 이식을 맞춰야 합니다: " + ", ".join(stale))
