"""빌드 준비: 태조왕건 게임 수정 데이터(runtime-patches.zip)를 arena_games/wanggun_core/ 에 둔다.

    python tools/fetch_wanggun_data.py [--exe <WangGunLauncher-v*.exe>]

- 이미 있고 SHA-256 이 UPSTREAM.json 과 같으면 아무것도 하지 않는다.
- 아니면 UPSTREAM.json 의 release_url(태조왕건 런처 GitHub Release exe)을 받아(또는 --exe 파일에서)
  안에 든 runtime-patches.zip 만 꺼낸다. exe 는 실행하지 않는다.
- 크기·SHA-256 이 UPSTREAM.json 과 다르면 실패한다 (소스와 데이터 버전이 어긋난 빌드를 막는다).
사용자 PC 는 이 일을 하지 않는다: 데이터는 통합런처 exe 안에 들어간다.
"""
import argparse
import hashlib
import json
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "arena_games" / "wanggun_core"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pyi_archive  # noqa: E402


def main(exe=None) -> Path:
    info = json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
    want = info["runtime_patches"]
    out = CORE / want["member"]
    if out.is_file() and hashlib.sha256(out.read_bytes()).hexdigest() == want["sha256"]:
        print(f"{out.name} ok (sha256 {want['sha256'][:12]})")
        return out
    with tempfile.TemporaryDirectory() as tmp:
        if exe is None:
            url = info.get("release_url")
            if not url:
                raise SystemExit("UPSTREAM.json 에 태조왕건 런처 Release 주소가 없습니다. --exe 로 파일을 주세요.")
            exe = Path(tmp) / "WangGunLauncher.exe"
            print(f"download {url}")
            req = urllib.request.Request(url, headers={"User-Agent": "RTS-Arena-build"})
            with urllib.request.urlopen(req, timeout=120) as r, exe.open("wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
        data = pyi_archive.extract(exe, want["member"])
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != want["size"] or digest != want["sha256"]:
        raise SystemExit(f"{want['member']} 가 UPSTREAM.json 과 다릅니다 (받은 sha256 {digest}). "
                         "tools/sync_wanggun.py 로 소스와 데이터를 같은 버전으로 다시 옮겨 오세요.")
    out.write_bytes(data)
    print(f"{out.name} {len(data)} bytes, sha256 {digest[:12]}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", type=Path)
    main(ap.parse_args().exe)
