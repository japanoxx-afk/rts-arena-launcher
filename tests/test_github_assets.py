"""github_assets: 바뀐 파일만 받기, git blob SHA 검증, API 실패 시 캐시 사용."""
import sys
import tempfile
import unittest
from pathlib import Path
import os
os.environ.setdefault("ARENA_TEST_FILE_URLS", "1")   # 시험은 file:// 로 받기를 흉내 (unittest 로 돌 때도 — conftest 는 pytest 만)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena_core import github_assets as ga  # noqa: E402


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.src = root / "repo"
        (self.src / "ed" / "tiles").mkdir(parents=True)
        (self.src / "ed" / "page.html").write_bytes(b"<html>editor</html>")
        (self.src / "ed" / "tiles" / "A.js").write_bytes(b"var a=1;")
        self.dest = root / "cache"
        self._raw = ga.RAW
        ga.RAW = (self.src.as_uri() + "/{path}")

    def tearDown(self):
        ga.RAW = self._raw
        self.tmp.cleanup()

    def listing(self):
        return {p: (ga.git_blob_sha((self.src / p).read_bytes()), (self.src / p).stat().st_size)
                for p in ("ed/page.html", "ed/tiles/A.js")}

    def test_sync_verify_and_cache(self):
        self.assertEqual(ga.sync("o/r", "main", ("ed/",), self.dest, listing=self.listing()), "updated")
        self.assertEqual((self.dest / "ed/tiles/A.js").read_bytes(), b"var a=1;")
        self.assertEqual(ga.sync("o/r", "main", ("ed/",), self.dest, listing=self.listing()), "ok")
        bad = self.listing()
        bad["ed/page.html"] = ("0" * 40, bad["ed/page.html"][1])
        with self.assertRaises(RuntimeError):
            ga.sync("o/r", "main", ("ed/",), self.dest, listing=bad)

    def test_api_down_uses_cache(self):
        ga.sync("o/r", "main", ("ed/",), self.dest, listing=self.listing())
        original = ga.remote_listing
        ga.remote_listing = lambda *a: (_ for _ in ()).throw(OSError("rate limited"))
        try:
            self.assertEqual(ga.sync("o/r", "main", ("ed/",), self.dest), "cached")
        finally:
            ga.remote_listing = original

    def test_partial_cache_api_down_downloads_missing(self):
        """다른 사용자 PC 에서 난 문제: 시작할 때 타일 모드(ed/tiles/)만 받아 둔 캐시가 있는데
        맵 에디터를 열 때 GitHub API 가 막히면 '캐시 있음'으로 끝나 에디터 HTML 이 없었다."""
        only_tiles = {k: v for k, v in self.listing().items() if k.startswith("ed/tiles/")}
        ga.sync("o/r", "main", ("ed/tiles/",), self.dest, listing=only_tiles)
        original = ga.remote_listing
        ga.remote_listing = lambda *a: (_ for _ in ()).throw(OSError("HTTP 403 rate limit"))
        try:
            res = ga.sync("o/r", "main", ("ed/page.html", "ed/tiles/"), self.dest,
                          fallback_files=("ed/page.html", "ed/tiles/A.js"))
        finally:
            ga.remote_listing = original
        self.assertEqual(res, "fallback")
        self.assertEqual((self.dest / "ed/page.html").read_bytes(), b"<html>editor</html>")
        self.assertTrue((self.dest / "ed/tiles/A.js").is_file())             # 있던 파일은 지우지 않음

    def test_known_git_blob_sha(self):
        self.assertEqual(ga.git_blob_sha(b"hello\n"), "ce013625030ba8dba906f756967f9e9ca394464a")


if __name__ == "__main__":
    unittest.main()


class PathSafetyTest(unittest.TestCase):
    def test_paths_outside_destination_are_refused(self):
        import tempfile
        from arena_core import github_assets
        root = Path(tempfile.mkdtemp())
        self.assertEqual(github_assets._inside(root, "a/b.txt"), (root / "a/b.txt").resolve())
        for bad in ("../x.txt", "a/../../x.txt", ""):
            with self.assertRaises(RuntimeError):
                github_assets._inside(root, bad)
