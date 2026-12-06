"""공개 GitHub 저장소의 폴더를 로컬 캐시와 맞춘다 (게임 기능에 필요한 데이터 파일용).

- 파일 목록: GitHub tree API (blob SHA 포함) → 바뀐 파일만 raw.githubusercontent.com 에서 받는다.
- 무결성: 받은 내용으로 git blob SHA-1 을 계산해 목록의 SHA 와 비교한다.
- API 가 막히거나(IP 당 시간당 60회 제한, 보안 프로그램 등) 오프라인이면: fallback_files(꼭 있어야 하는 파일 목록)가
  모두 캐시에 있으면 그대로 쓰고, 빠진 것만 raw 로 받는다 (이때는 SHA 검증 없음).
  (같은 캐시 폴더를 다른 범위로도 맞추므로 '목록에 있는 파일이 다 있음'만으로는 부족하다 — 예전 버그.)

코드(.py)는 받지 않는다. 통합런처에 들어 있는 코드가 이 데이터를 쓴다.
"""
import hashlib
import json
import logging
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from .net import USER_AGENT, download

API = "https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"
RAW = "https://raw.githubusercontent.com/{repo}/{ref}/{path}"
log = logging.getLogger("arena")
_locks: dict = {}
_locks_guard = threading.Lock()


def _lock(dest: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(str(Path(dest).resolve()), threading.Lock())


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def remote_listing(repo: str, ref: str, prefixes) -> dict:
    """{경로: (sha, size)} — prefixes 아래 파일만."""
    req = urllib.request.Request(API.format(repo=repo, ref=ref),
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        tree = json.loads(resp.read().decode("utf-8"))
    if tree.get("truncated"):
        raise RuntimeError("저장소 파일 목록이 너무 큽니다.")
    return {t["path"]: (t["sha"], t.get("size", 0)) for t in tree.get("tree", [])
            if t.get("type") == "blob" and any(t["path"].startswith(p) for p in prefixes)}


def sync(repo: str, ref: str, prefixes, dest: Path, progress=None, fallback_files=(), listing=None) -> str:
    """dest 아래를 저장소의 prefixes 폴더와 맞춘다. 결과: 'updated' | 'ok' | 'cached' | 'fallback'.
    같은 dest 를 여러 스레드(시작 때 타일 모드 + 맵 에디터)가 맞출 수 있어 dest 마다 잠근다."""
    with _lock(dest):
        return _sync(repo, ref, prefixes, Path(dest), progress, fallback_files, listing)


def _inside(dest: Path, path: str) -> Path:
    """dest 아래 경로만 (목록·manifest 의 '../' 같은 값으로 밖의 파일을 쓰거나 지우지 않게)."""
    root = dest.resolve()
    target = (root / path).resolve()
    if target == root or root not in target.parents:
        raise RuntimeError(f"안전하지 않은 파일 경로: {path}")
    return target


def _sync(repo, ref, prefixes, dest: Path, progress, fallback_files, listing) -> str:
    dest.mkdir(parents=True, exist_ok=True)
    manifest_path = dest / ".manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}

    if listing is None:
        try:
            listing = remote_listing(repo, ref, prefixes)
        except Exception as exc:  # noqa: BLE001
            log.warning("GitHub 파일 목록 실패 (%s): %r — 캐시/직접 받기로 진행", repo, exc)
            listing = None
    if listing is None:
        mine = [p for p in manifest if any(p.startswith(x) for x in prefixes)]
        missing = [p for p in fallback_files if not (dest / p).is_file()]
        if mine and not missing and all((dest / p).is_file() for p in mine):
            return "cached"
        if not fallback_files:
            raise RuntimeError("GitHub 에서 파일 목록을 받지 못했습니다 (잠시 후 다시 시도하세요).")
        listing = {p: (None, 0) for p in missing}
        mode = "fallback"
    else:
        mode = None

    todo = [(p, sha, size) for p, (sha, size) in listing.items()
            if sha is None or manifest.get(p) != sha or not (dest / p).is_file()]
    total = sum(size for _, _, size in todo) or 0
    done = 0
    for i, (path, sha, size) in enumerate(todo):
        target = _inside(dest, path)
        if progress:
            progress(done, total, f"맵 에디터 파일 받는 중… ({i + 1}/{len(todo)})")
        url = RAW.format(repo=repo, ref=ref, path=urllib.parse.quote(path))
        download(url, target, (lambda d, t, m, base=done: progress(base + d, total, None)) if progress and total else None,
                 expected_size=size or 0, allow_html=True)
        if sha and git_blob_sha(target.read_bytes()) != sha:
            target.unlink(missing_ok=True)
            raise RuntimeError(f"파일 검증 실패: {path}")
        manifest[path] = sha or "unverified"
        done += size
    for stale in [p for p in manifest                          # 저장소에서 지워진 파일 정리 (이번 범위만)
                  if mode is None and p not in listing and any(p.startswith(x) for x in prefixes)]:
        try:
            _inside(dest, stale).unlink(missing_ok=True)
        except RuntimeError:
            pass
        manifest.pop(stale)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return mode or ("updated" if todo else "ok")
