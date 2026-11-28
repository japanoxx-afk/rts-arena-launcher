"""github_assets: 바뀐 파일만 받기, git blob SHA 검증, API 실패 시 캐시 사용."""
import sys
import tempfile
import unittest
from pathlib import Path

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

    def test_known_git_blob_sha(self):
        self.assertEqual(ga.git_blob_sha(b"hello\n"), "ce013625030ba8dba906f756967f9e9ca394464a")


if __name__ == "__main__":
    unittest.main()
