"""태조왕건 엔진 계약 검사 — 태조왕건 런처 소스를 새로 옮겨 올 때마다(자동 반영 포함) 돈다.

옮겨 온 launcher.py 를 읽어, 통합런처가 쓰는 실행 경로(게임 실행·경기 기록, 리플레이 목록·재생,
맵에디터 준비)가 부르는 App 메서드와 self 속성을 계산하고 wanggun_engine 이 빠짐없이 제공하는지 확인한다.
태조왕건 쪽이 바뀌어 새 메서드·속성·모듈 이름 충돌이 생기면 여기서 실패하므로, 깨진 통합런처는 배포되지 않는다.
"""
import ast
import hashlib
import json
import os
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_games import wanggun_engine  # noqa: E402
from arena_games.wanggun import TaejoWanggeon  # noqa: E402

CORE = wanggun_engine.CORE
LAUNCHER = CORE / "launcher.py"
ENTRY = ("_on_launch_game", "_play_replay", "_refresh_replays", "_prepare_map_editor")
RHAKMU = ROOT / "arena_games" / "rhakmu_core"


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


def _imports(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            out.add(n.module.split(".")[0])
    return out


def _calls(fn):
    names = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            names.add(f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else "?")
    return names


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

    def test_upstream_metadata_and_unmodified_copy(self):
        info = wanggun_engine.upstream()
        self.assertTrue(info.get("launcher_version"), "wanggun_core/UPSTREAM.json 이 없습니다")
        self.assertEqual(info["runtime_patches"]["member"], "runtime-patches.zip")
        for rel, digest in info["files"].items():         # 복사본을 직접 고치지 않았는지
            self.assertEqual(hashlib.sha256((CORE / rel).read_bytes()).hexdigest(), digest, rel)

    def test_all_called_methods_are_attached(self):
        provided = set(wanggun_engine.APP_METHODS) | set(wanggun_engine.WRAPPED)
        missing = sorted(self.closure - provided)
        self.assertEqual(missing, [], f"APP_METHODS 에 추가해야 할 태조왕건 메서드: {missing}")

    def test_all_state_is_provided(self):
        engine_src = ast.parse((ROOT / "arena_games" / "wanggun_engine.py").read_text(encoding="utf-8"))
        engine_cls = next(n for n in engine_src.body if isinstance(n, ast.ClassDef) and n.name == "WangGunEngine")
        provided = set()
        for fn in engine_cls.body:
            if isinstance(fn, ast.FunctionDef):
                provided |= _assigned(fn) | {fn.name}
        for name in self.closure:                      # 실행 중에 태조왕건 메서드가 스스로 만드는 값
            provided |= _assigned(self.methods[name])
        tk_attrs = {a for a in self.data if hasattr(tk.Frame, a)}
        missing = sorted(self.data - provided - tk_attrs)
        self.assertEqual(missing, [], f"WangGunEngine 이 제공해야 할 속성: {missing}")

    def test_map_editor_path_matches_launcher(self):
        """통합런처 맵 에디터 = 태조왕건 런처 '수정 맵에디터 실행' (prepare_editor → MapEditor.exe)."""
        calls = _calls(self.methods["_on_launch_map_editor"])
        self.assertEqual(calls - {"Path", "str", "strip", "get", "ValueError", "showerror"},
                         {"prepare_editor", "external_popen"},
                         "태조왕건 맵에디터 실행 과정이 바뀌었습니다 → TaejoWanggeon.open_map_editor 를 맞추세요")

    def test_resolutions_match_game_modes(self):
        modes = wanggun_engine.mod("game_launch").MODES
        self.assertEqual({k for k, _ in TaejoWanggeon.resolutions}, set(modes))
        self.assertIn(TaejoWanggeon.default_resolution, modes)

    def test_module_names_do_not_collide(self):
        """라크무 런처·표준 라이브러리와 이름이 겹치는 모듈은 SHADOWED 뿐이고, 실행 경로는 그 이름을 쓰지 않는다."""
        ours = {p.stem for p in CORE.glob("*.py")} | {"tools"}
        rhakmu = {p.stem for p in RHAKMU.glob("*.py")}
        self.assertEqual(sorted(ours & rhakmu), sorted(wanggun_engine.SHADOWED))
        self.assertEqual(sorted(ours & set(sys.stdlib_module_names)), [])
        for p in [*CORE.glob("*.py"), *CORE.glob("tools/*.py")]:
            if p.name == "launcher.py":
                continue
            bad = _imports(ast.parse(p.read_text(encoding="utf-8"))) & set(wanggun_engine.SHADOWED)
            self.assertEqual(bad, set(), f"{p.name} 가 라크무와 이름이 같은 모듈을 불러옵니다: {bad}")
        top = ast.parse(LAUNCHER.read_text(encoding="utf-8"))
        top_level = _imports(ast.Module(body=[n for n in top.body if isinstance(n, (ast.Import, ast.ImportFrom))],
                                        type_ignores=[]))
        self.assertEqual(top_level & set(wanggun_engine.SHADOWED), {"launcher_update"})
        for name in self.closure:                       # 통합런처가 쓰는 메서드 안에서도
            self.assertEqual(_imports(self.methods[name]) & set(wanggun_engine.SHADOWED), set(), name)

    def test_core_loads_beside_rhakmu(self):
        from arena_games import rhakmu_engine
        R = rhakmu_engine.core()
        W = wanggun_engine.core()
        self.assertEqual(W.APP_VERSION, wanggun_engine.upstream()["launcher_version"])
        self.assertIs(sys.modules["launcher"], R)                     # 라크무 쪽은 그대로
        self.assertNotEqual(sys.modules["launcher_update"].__file__, str(CORE / "launcher_update.py"))
        self.assertTrue(callable(W.check_manifest))                   # 태조왕건 쪽 launcher_update
        self.assertTrue(wanggun_engine.mod("patch_notes").FEATURE_NOTES)

    def test_engine_starts_headless(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("화면이 없는 환경")
        root.withdraw()
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp) / "game"
            game.mkdir()
            (game / "WangGun.exe").write_bytes(b"MZ not the real game")
            engine = wanggun_engine.WangGunEngine(root, Path(tmp) / "base", game, server_ip=None)
            for name in wanggun_engine.APP_METHODS:
                self.assertTrue(callable(getattr(engine, name)), name)
            self.assertEqual(engine.cfg["game_dir"], str(game))
            self.assertEqual(engine.replays(), {})
            self.assertFalse(engine.running())
            # 지원하지 않는 게임 파일 → 태조왕건 코드가 오류 창을 띄우고 돌아옴 → Reported (원본은 건드리지 않음)
            if os.name == "nt" and wanggun_engine.patches_path(engine.base_dir).is_file():
                with mock.patch("tkinter.messagebox.showerror", lambda *a, **k: None), \
                        self.assertRaises(wanggun_engine.Reported):
                    engine.play("1280x720")
                self.assertEqual((game / "WangGun.exe").read_bytes(), b"MZ not the real game")
            self.assertTrue(json.loads((Path(tmp) / "base" / "launcher_config.json").read_text(encoding="utf-8")))
            engine.shutdown()
        root.destroy()

    def test_hosts_applied_and_verified(self):
        """게임 시작 전 hosts: 서버 주소를 적고 다시 읽어 확인. 보안 프로그램이 막으면 안내(Reported)."""
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("화면이 없는 환경")
        root.withdraw()
        L = wanggun_engine.core()
        with tempfile.TemporaryDirectory() as tmp:
            hosts = Path(tmp) / "hosts"
            hosts.write_text("127.0.0.1 localhost\n1.2.3.4 wanggun.trigger.co.kr\n", encoding="utf-8")
            with mock.patch.object(L, "HOSTS_PATH", str(hosts)), mock.patch.object(wanggun_engine.time, "sleep"):
                engine = wanggun_engine.WangGunEngine(root, Path(tmp) / "base", None, server_ip="112.159.73.235")
                engine.apply_hosts()
                self.assertEqual(engine.hosts_missing(), [])
                text = hosts.read_text(encoding="utf-8")
                self.assertIn("127.0.0.1 localhost", text)
                self.assertNotIn("1.2.3.4", text)
                # 보안 프로그램이 쓰기를 막은 경우 (파일이 그대로)
                hosts.write_text("127.0.0.1 localhost\n", encoding="utf-8")
                with mock.patch.object(L.HostsManager, "apply_ip", side_effect=PermissionError(13, "denied")):
                    with self.assertRaises(wanggun_engine.Reported) as ctx:
                        engine.apply_hosts()
                self.assertIn("112.159.73.235 king.e2soft.com", str(ctx.exception))
                engine.shutdown()
        root.destroy()


if __name__ == "__main__":
    unittest.main()


class AsciiSessionTest(unittest.TestCase):
    """Windows 사용자 이름이 한글이어도 리플레이 세션 폴더는 영문 경로에 (2026-12-08 사용자 리포트)."""

    def test_session_root(self):
        from unittest import mock
        from arena_games import wanggun_engine as E
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": "C:\\Users\\bob\\AppData\\Local", "ProgramData": "C:\\ProgramData"}):
            self.assertEqual(str(E.session_root()), "C:\\Users\\bob\\AppData\\Local")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": "C:\\Users\\홍길동\\AppData\\Local", "ProgramData": "C:\\ProgramData"}):
            self.assertEqual(E.session_root(), Path("C:\\ProgramData") / "RTS-Arena")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": "C:\\Users\\홍길동\\AppData\\Local", "ProgramData": "D:\\데이터",
                                          "SystemDrive": "C:"}):
            self.assertEqual(E.session_root(), Path("C:\\") / "RTS-Arena")

    def test_start_session_uses_ascii_root(self):
        """원본 start_session 은 그대로, 그 안에서만 LOCALAPPDATA 가 영문 경로로 보인다 (진짜 환경 변수는 그대로)."""
        import tempfile
        from unittest import mock
        from arena_games import wanggun_engine as E
        rr = E.mod("replay_runtime")
        self.assertTrue(rr.start_session._arena_ascii)
        E._ascii_sessions(rr)                                    # 두 번 감싸지 않음
        seen = {}
        root = Path(tempfile.mkdtemp())

        def fake(base, config, mode, archive=None):
            seen["local"] = rr.os.environ.get("LOCALAPPDATA")
            seen["name"] = rr.os.name
            return "s"
        korean = "C:\\Users\\홍길동\\AppData\\Local"
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": korean}), mock.patch.object(E, "session_root", lambda: root):
            original = rr.start_session
            try:
                rr.start_session = fake
                E._ascii_sessions(rr)
                self.assertEqual(rr.start_session("b", {}, "800x600"), "s")
                self.assertEqual(seen, {"local": str(root), "name": os.name})
                self.assertIs(rr.os, os)
                self.assertEqual(os.environ["LOCALAPPDATA"], korean)
            finally:
                rr.start_session = original
