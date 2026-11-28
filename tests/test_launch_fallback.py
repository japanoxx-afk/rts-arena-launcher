"""연동 전 라크무 런처: 설치 경로만 라크무 런처 설정에 넣고 다른 설정은 보존."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class LaunchFallbackTest(unittest.TestCase):
    def test_game_dir_written_other_keys_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["LOCALAPPDATA"] = tmp
            game = Path(tmp) / "RhakMu"
            game.mkdir()
            for f in ("Launcher.exe", "Rhakmu.exe"):
                (game / f).write_bytes(b"MZ")
            cfg = Path(tmp) / "RhakMu" / "launcher_config.json"
            cfg.write_text(json.dumps({"last_server_ip": "112.159.73.235", "game_dir": "C:/old"}), encoding="utf-8")
            from arena_core.settings import Settings
            from arena_games.rhakmu import RhakMu
            m = RhakMu(Settings(), lambda: {"games": {}})
            m.set_game_dir(game)
            m._write_rhakmu_game_dir()
            data = json.loads(cfg.read_text(encoding="utf-8"))
        self.assertEqual(data["game_dir"], str(game.resolve()))
        self.assertEqual(data["last_server_ip"], "112.159.73.235")


if __name__ == "__main__":
    unittest.main()
