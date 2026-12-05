"""배포 보조 (GitHub Actions 용).

    python tools/release_meta.py bump                      ARENA_VERSION 의 끝자리 +1, 새 버전 출력
    python tools/release_meta.py version                   현재 ARENA_VERSION 출력
    python tools/release_meta.py catalog <ver> <size> <sha> arena.json 을 새 Release 로 맞춤
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "arena_core" / "__init__.py"
CATALOG = ROOT / "arena.json"
REPO = "japanoxx-afk/rts-arena-launcher"


def version() -> str:
    return re.search(r'ARENA_VERSION = "([^"]+)"', INIT.read_text(encoding="utf-8")).group(1)


def bump() -> str:
    parts = version().split(".")
    parts[-1] = str(int(parts[-1]) + 1)
    new = ".".join(parts)
    INIT.write_text(re.sub(r'ARENA_VERSION = "[^"]+"', f'ARENA_VERSION = "{new}"',
                           INIT.read_text(encoding="utf-8")), encoding="utf-8")
    return new


def catalog(ver: str, size: int, sha: str):
    """arena_url = 설치 프로그램 (v1.0.26~). 예전 단일 exe 런처도 이 주소의 파일을 받아 자기 exe 자리에 놓고 실행한다
    → 설치 화면이 뜨고 설치형으로 넘어간다."""
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    data.update(arena_version=ver, arena_size=int(size), arena_sha256=sha.lower())
    _set_url(data)
    CATALOG.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _set_url(data: dict):
    """arena_url = GitHub Release, 또는 arena_mirror(NAS 사본, rtsarena 0.7.1 /download/arena) 가 있으면 그 주소.
    옛 런처(1.0.31 까지)는 일부 PC 에서 GitHub 인증서를 확인하지 못해 업데이트가 멈춘다 → NAS 사본으로 받게 한다.
    파일은 같고 런처가 arena_sha256 으로 확인한다. arena_url_github 에 원래 주소를 남긴다."""
    ver = data["arena_version"]
    github = f"https://github.com/{REPO}/releases/download/v{ver}/RTS-Arena-Setup.exe"
    mirror = (data.get("arena_mirror") or "").rstrip("/")
    data["arena_url_github"] = github
    data["arena_url"] = f"{mirror}/v{ver}/RTS-Arena-Setup.exe" if mirror else github


def set_mirror(base: str):
    """python tools/release_meta.py mirror <주소|off> — 지금 arena.json 의 arena_url 을 바로 바꾼다 (배포 없이)."""
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    if base in ("off", ""):
        data.pop("arena_mirror", None)
    else:
        data["arena_mirror"] = base.rstrip("/")
    _set_url(data)
    CATALOG.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data["arena_url"]


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "bump":
        print(bump())
    elif cmd == "mirror":
        print(set_mirror(sys.argv[2] if len(sys.argv) > 2 else "off"))
    elif cmd == "version":
        print(version())
    elif cmd == "catalog" and len(sys.argv) == 5:
        catalog(*sys.argv[2:])
    else:
        raise SystemExit(__doc__)
