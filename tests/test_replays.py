"""라크무 리플레이 목록 테스트 (.rkr = gzip JSON 줄, 첫 줄이 머리)."""
import gzip
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class ReplayListTest(unittest.TestCase):
    def test_list_and_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["LOCALAPPDATA"] = tmp
            from arena_core.settings import Settings
            from arena_games.rhakmu import RhakMu
            m = RhakMu(Settings(), lambda: {"games": {}})
            d = m.replay_dirs()[0]
            d.mkdir(parents=True, exist_ok=True)
            with gzip.open(d / "a.rkr", "wt", encoding="utf-8") as f:
                f.write(json.dumps({"date": "2026-11-28T22:14:03", "map": "DATA\\MAPS\\[2]The Final.rkm",
                                    "players": [{"name": "seo", "race": 0}, {"name": "akansas", "race": 2}]}) + "\n")
            (d / "bad.rkr").write_bytes(b"not gzip")
            os.utime(d / "bad.rkr", (1, 1))
            rows = m.list_replays()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["map"], "[2]The Final")
        self.assertEqual(rows[0]["date"], "2026-11-28 22:14")
        self.assertIn("akansas (바르바로이)", rows[0]["players"])
        self.assertFalse(rows[1]["ok"])


if __name__ == "__main__":
    unittest.main()
