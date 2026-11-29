"""라크무 엔진 계약 검사 — 라크무 런처 소스를 새로 옮겨 올 때마다(자동 업데이트 포함) 돈다.

옮겨 온 launcher.py 를 읽어, 통합런처가 쓰는 실행 경로(싱글·멀티·리플레이 재생·방 알림)가
부르는 App 메서드와 self 속성을 모두 계산하고, rhakmu_engine 이 빠짐없이 제공하는지 확인한다.
라크무 쪽이 바뀌어 새 메서드·속성이 필요해지면 여기서 실패하므로, 깨진 통합런처는 배포되지 않는다.
"""
import ast
import os
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_games import rhakmu_engine  # noqa: E402

LAUNCHER = rhakmu_engine.CORE / "launcher.py"
ENTRY = ("_on_single_play", "_on_multi_play", "_play_replay_ingame", "_start_room_watch")
# hasattr 로 확인하고 쓰거나(cur_ip_var), 경로 인자가 없을 때만 쓰는(replay_tree) 화면 전용 속성
OPTIONAL = {"cur_ip_var", "replay_tree"}


def _app_methods(tree):
    app = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "App")
    return {f.name: f for f in app.body if isinstance(f, ast.FunctionDef)}


def _self_attrs(fn):
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self":
            out.add(n.attr)
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("getattr", "hasattr")
              and len(n.args) > 1 and isinstance(n.args[0], ast.Name) and n.args[0].id == "self"
              and isinstance(n.args[1], ast.Constant)):
            out.add(n.args[1].value)
    return out


def _assigned(fn):
    out = set()
    for n in ast.walk(fn):
        targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, (ast.AugAssign, ast.AnnAssign)) else []
        for t in targets:
            for x in ast.walk(t):
                if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == "self":
                    out.add(x.attr)
    return out


class EngineContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.methods = _app_methods(ast.parse(LAUNCHER.read_text(encoding="utf-8")))
        seen, data, todo = set(), set(), list(ENTRY)
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            for a in _self_attrs(cls.methods[name]):
                if a in cls.methods:
                    todo.append(a)
                else:
                    data.add(a)
        cls.closure, cls.data = seen, data

    def test_upstream_metadata(self):
        info = rhakmu_engine.upstream()
        self.assertTrue(info.get("launcher_version"), "rhakmu_core/UPSTREAM.json 이 없습니다")

    def test_all_called_methods_are_attached(self):
        missing = sorted(self.closure - set(rhakmu_engine.APP_METHODS))
        self.assertEqual(missing, [], f"APP_METHODS 에 추가해야 할 라크무 메서드: {missing}")

    def test_all_state_is_provided(self):
        engine_src = ast.parse((ROOT / "arena_games" / "rhakmu_engine.py").read_text(encoding="utf-8"))
        engine_cls = next(n for n in engine_src.body if isinstance(n, ast.ClassDef) and n.name == "RhakMuEngine")
        provided = set()
        for fn in engine_cls.body:
            if isinstance(fn, ast.FunctionDef):
                provided |= _assigned(fn) | {fn.name}
        for name in self.closure:                      # 실행 중에 라크무 메서드가 스스로 만드는 값
            provided |= _assigned(self.methods[name])
        tk_attrs = {a for a in self.data if hasattr(tk.Frame, a)}
        missing = sorted(self.data - provided - tk_attrs - OPTIONAL)
        self.assertEqual(missing, [], f"RhakMuEngine 이 제공해야 할 속성: {missing}")

    def test_engine_starts_headless(self):
        """엔진이 실제로 만들어지고(설정·기록기·업로더·방 알림 시작) 정리되는지."""
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("화면이 없는 환경")
        root.withdraw()
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = tmp
            try:
                game = Path(tmp) / "game"
                (game / "Data" / "Maps").mkdir(parents=True)
                for f in ("Launcher.exe", "Rhakmu.exe"):
                    (game / f).write_bytes(b"MZ")
                engine = rhakmu_engine.RhakMuEngine(root, Path(tmp) / "base", game)
                for name in rhakmu_engine.APP_METHODS:
                    self.assertTrue(callable(getattr(engine, name)), name)
                self.assertEqual(engine.cfg["game_dir"], str(game))
                self.assertTrue(engine.cfg.get("last_server_ip"))      # 공식 서버 기본값 적용
                self.assertEqual(engine.arena.server_url, "https://akansas.synology.me")   # 업로드는 HTTPS
                engine.cfg["arena_url"] = "http://192.168.0.10:30013"                       # 사용자가 따로 적은 주소는 존중
                self.assertEqual(engine.site_url(), "http://192.168.0.10:30013")
                self.assertTrue(rhakmu_engine.core().NOTES)
                engine.shutdown()
            finally:
                if old is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = old
                root.destroy()


if __name__ == "__main__":
    unittest.main()
