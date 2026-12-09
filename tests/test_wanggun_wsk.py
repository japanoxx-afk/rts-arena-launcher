"""태조왕건 'Not available CD-KEY' — wsk.dat 수정 시각 (2026-12-09 리포트 20261209-021612-d48eb4)."""
import os
import struct
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from arena_core import installer
from arena_games import wanggun_wsk as W

# DGGL 판 wsk.dat 와 같은 내용 (숫자 6개 + DOS 시각 2014-01-04 17:25:00).
WSK = struct.pack("<6i", 1143245652, 1143245649, 1143245648, 1143245649, 1143245650, 1143245653)


class WskTest(unittest.TestCase):
    def game(self):
        d = Path(tempfile.mkdtemp())
        (d / "wsk.dat").write_bytes(WSK)
        run = d / ".wanggun-launcher" / "0.90073" / "replay-1280x720"
        run.mkdir(parents=True)
        (run / "wsk.dat").write_bytes(WSK)
        return d, run

    def test_known_file_decodes_to_digits_at_its_time(self):
        age = W.dos_age(W._local(W.KNOWN[next(iter(W.KNOWN))]))
        self.assertEqual(age, 0x44248B20)
        chars = bytes(v - age for v in struct.unpack("<6i", WSK))
        self.assertTrue(chars.isdigit(), chars)

    def test_repairs_game_and_runtime_folders(self):
        game, run = self.game()
        self.assertIn("시각 바뀜", W.report(game))
        fixed = W.repair(game)
        self.assertEqual(sorted(fixed), sorted([str(game / "wsk.dat"), str(run / "wsk.dat")]))
        for p in (game / "wsk.dat", run / "wsk.dat"):
            self.assertEqual(W.dos_age(p.stat().st_mtime), 0x44248B20)
        self.assertEqual(W.repair(game), [])
        self.assertNotIn("시각 바뀜", W.report(game))

    def test_unknown_file_is_left_alone(self):
        game, _run = self.game()
        (game / "wsk.dat").write_bytes(b"x" * 24)
        before = (game / "wsk.dat").stat().st_mtime
        W.repair(game)
        self.assertEqual((game / "wsk.dat").stat().st_mtime, before)
        self.assertIn("모르는 파일", W.report(game))

    def test_install_keeps_zip_times(self):
        src = Path(tempfile.mkdtemp()) / "g.zip"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr(zipfile.ZipInfo("WangGun/wsk.dat", (2014, 1, 4, 17, 25, 0)), WSK)
        out = installer.extract(src, Path(tempfile.mkdtemp()), strip="WangGun")
        self.assertEqual(W.dos_age((out / "wsk.dat").stat().st_mtime), 0x44248B20)
        self.assertEqual(W.repair(out), [])

    def test_engine_calls_it_before_play(self):
        text = Path("arena_games/wanggun.py").read_text(encoding="utf-8")
        body = text[text.index("def _ensure_registry"):text.index("# ── 리플레이 자동 업로드")]
        self.assertIn("wanggun_wsk.repair(self.game_dir)", body)


if __name__ == "__main__":
    unittest.main()
