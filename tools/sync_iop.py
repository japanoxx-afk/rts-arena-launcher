"""임팩트 오브 파워 런처(iop) 소스를 통합런처로 옮겨 온다 — 사람이 돌려도 되고, CI 가 자동으로 돌린다.

    python tools/sync_iop.py <iop 저장소 폴더> [--ref <브랜치>]
    python tools/sync_iop.py --check          # 원본의 새 버전 확인 (sync-iop.yml 이 부름) → JSON

- 어느 브랜치를 따라가는지(ref)를 UPSTREAM.json 에 적는다 (기본 = 폴더의 지금 브랜치). 새 버전 확인은 그 브랜치와 main 을
  둘 다 보고 더 높은 버전을 고른다 — 브랜치가 main 에 병합돼 지워져도 main 으로 이어진다. SKIP_VERSIONS 는 건너뛴다.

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


RAW = "https://raw.githubusercontent.com/" + REPO + "/{ref}/iop_launcher.py"
# 쓰지 않는 원본 버전: v0.042 = 집결지 채집 코드가 경기 시작 직후 게임을 죽임 (iop.exe+0x384872, 2026-12-02 덤프 4개)
SKIP_VERSIONS = {"0.042"}
VERSION_RE = re.compile(r'^VERSION = "([^"]+)"', re.M)


def version_key(v: str) -> tuple:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def current() -> dict:
    try:
        return json.loads((DEST / "UPSTREAM.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def watched_refs(info=None) -> list[str]:
    ref = (info if info is not None else current()).get("ref") or "main"
    return list(dict.fromkeys([ref, "main"]))


def remote_versions(refs, fetch=None) -> dict:
    """{ref: 원본 런처 VERSION} — 없는 브랜치(병합 후 삭제 등)는 빠진다."""
    if fetch is None:
        import urllib.request

        def fetch(url):
            return urllib.request.urlopen(url + "?t=%d" % time.time(), timeout=30).read().decode("utf-8-sig")
    out = {}
    for ref in refs:
        try:
            m = VERSION_RE.search(fetch(RAW.format(ref=ref)))
        except Exception:  # noqa: BLE001 — 404 등
            continue
        if m:
            out[ref] = m.group(1)
    return out


def check(info=None, fetch=None) -> dict:
    """{'ref','upstream','mine','go'} — 따라가는 브랜치·main 중 가장 높은 (건너뛸 버전이 아닌) 버전."""
    info = current() if info is None else info
    mine = str(info.get("launcher_version", "0"))
    found = {r: v for r, v in remote_versions(watched_refs(info), fetch).items() if v not in SKIP_VERSIONS}
    if not found:
        return {"ref": "", "upstream": "", "mine": mine, "go": False}
    ref = max(found, key=lambda r: version_key(found[r]))
    return {"ref": ref, "upstream": found[ref], "mine": mine, "go": version_key(found[ref]) > version_key(mine)}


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


def _branch(src: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(src), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                             text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""
    return "" if out == "HEAD" else out


NOTE_RE = re.compile(r"^- \*\*v([\d.]+)[^:*]*:\*\*", re.M)


def version_dates(src: Path, known: dict | None = None) -> dict:
    """{버전: 'YYYY-MM-DD'} — README 에 그 버전 줄이 처음 들어간 커밋 날짜 (업데이트 내역에 표시).
    이미 아는 날짜는 그대로 둔다. 저장소의 첫 커밋(또는 얕은 복제의 맨 끝 커밋)에 한꺼번에 들어 있던 버전들은
    그중 가장 높은 버전만 그 날짜로 본다 — 나머지는 그 전에 나온 것이라 날짜를 알 수 없다."""
    dates = dict(known or {})
    try:
        versions = NOTE_RE.findall((src / "README.md").read_text(encoding="utf-8-sig"))
    except OSError:
        return dates

    def git(*args):
        return subprocess.run(["git", "-C", str(src), *args], capture_output=True, text=True, check=True).stdout.strip()
    first = {}                                   # 커밋 -> [(버전, 날짜)]
    for v in versions:
        if v in dates:
            continue
        try:
            rows = git("log", f"-S**v{v}:**", "--reverse", "--format=%H %ad", "--date=short", "--", "README.md").splitlines()
        except (OSError, subprocess.CalledProcessError):
            return dates
        if rows:
            commit, day = rows[0].split()
            first.setdefault(commit, []).append((v, day))
    for commit, found in first.items():
        try:
            rootlike = len(git("rev-list", "--parents", "-1", commit).split()) == 1
        except (OSError, subprocess.CalledProcessError):
            rootlike = True
        if rootlike:
            found = [max(found, key=lambda f: version_key(f[0]))]
        for v, day in found:
            dates[v] = day
    return dict(sorted(dates.items(), key=lambda kv: version_key(kv[0]), reverse=True))


def sync(src: Path, ref: str = "") -> dict:
    src = Path(src).resolve()
    launcher = src / "iop_launcher.py"
    if not launcher.is_file():
        raise SystemExit(f"임팩트 오브 파워 런처 저장소가 아닙니다: {src}")
    version = re.search(r'^VERSION = "([^"]+)"', launcher.read_text(encoding="utf-8-sig"), re.M).group(1)
    modules = module_closure(src)
    before = current()
    ref = ref or _branch(src) or before.get("ref") or "main"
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
    info = {"repo": REPO, "source": f"{REPO}@{commit}" if commit else str(src), "commit": commit, "ref": ref,
            "launcher_version": version, "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "version_dates": version_dates(src, before.get("version_dates")),
            "modules": modules, "files": files}
    (DEST / "UPSTREAM.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "README_CORE.md").write_text(
        "# iop_core — 임팩트 오브 파워 런처 소스 복사본\n\n"
        f"- 원본: {info['source']} (브랜치 {ref}, 런처 v{version})\n"
        "- `tools/sync_iop.py` 가 만든다. **직접 고치지 않는다** (다음 동기화 때 덮어써짐).\n", encoding="utf-8")
    return info


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(json.dumps(check()))
        raise SystemExit(0)
    args = sys.argv[1:]
    ref = ""
    if "--ref" in args:
        k = args.index("--ref")
        ref = args[k + 1]
        del args[k:k + 2]
    i = sync(Path(args[0]), ref)
    print(f"임팩트 오브 파워 런처 v{i['launcher_version']} ({i['source']}) → {DEST}")
    print(f"모듈 {len(i['modules'])}개, 파일 {len(i['files'])}개")
