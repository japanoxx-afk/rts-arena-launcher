"""임팩트 오브 파워 마우스 잠금 누수 고침 (arena_games/iop_mousefix): 게임 안 메뉴를 열면 화면·마우스가 굳던 문제."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_games import iop_mousefix as mf  # noqa: E402

REAL = [Path(p) for p in (os.environ.get("IOP_GAME_EXE", ""), "/home/claude/iop-041/game-assets/v0.019/iop.exe") if p]
REAL = next((p for p in REAL if p.is_file()), None)


def fake_exe() -> bytes:
    data = bytearray(os.urandom(mf.LEAVE_OFFSET + 64))
    for o, (a, _) in mf.SITES.items():
        data[o:o + len(a)] = a
    data[mf.LEAVE_OFFSET:mf.LEAVE_OFFSET + len(mf.LEAVE_CODE)] = mf.LEAVE_CODE
    return bytes(data)


class PatchTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.exe = self.dir / "iop.exe"
        self.original = fake_exe()
        self.exe.write_bytes(self.original)

    def test_apply_and_restore(self):
        self.assertEqual(mf.state(self.original), "original")
        self.assertEqual(mf.apply(self.exe), 4)
        fixed = self.exe.read_bytes()
        self.assertEqual(mf.state(fixed), "fixed")
        self.assertEqual(sum(a != b for a, b in zip(fixed, self.original)), 4)      # 4곳에서 한 바이트씩
        self.assertEqual(mf.apply(self.exe), 0)                                     # 두 번 넣지 않는다
        self.assertIn("들어 있음", mf.status(self.dir))
        (self.dir / "iop_replay.exe").write_bytes(fixed)
        self.assertEqual(mf.restore_all(self.dir), 8)
        self.assertEqual(self.exe.read_bytes(), self.original)
        self.assertEqual(mf.restore_all(self.dir), 0)

    def test_unknown_files_are_left_alone(self):
        half = bytearray(self.original)
        o, (_, b) = next(iter(mf.SITES.items()))
        half[o:o + len(b)] = b                                                     # 일부만 바뀐 파일
        other = bytearray(self.original)
        other[mf.LEAVE_OFFSET] ^= 0xFF                                             # 다른 판 (잠금 푸는 자리가 다름)
        for data in (bytes(half), bytes(other), b"MZ"):
            self.exe.write_bytes(data)
            self.assertEqual(mf.state(data), "unknown")
            self.assertEqual((mf.apply(self.exe), mf.restore(self.exe)), (0, 0))
            self.assertEqual(self.exe.read_bytes(), data)
        self.assertEqual(mf.apply(self.dir / "none.exe"), 0)

    def test_jumps_land_on_the_unlock(self):
        """고친 건너뛰기 4곳이 모두 LeaveCriticalSection 자리(0x4B69E4)로 간다."""
        for o, (a, b) in mf.SITES.items():
            self.assertEqual(len(a), len(b))
            if b[0] == 0x0F:
                target = o + 6 + int.from_bytes(b[2:], "little", signed=True)
                old = o + 6 + int.from_bytes(a[2:], "little", signed=True)
            else:
                target, old = o + 2 + b[1], o + 2 + a[1]
            self.assertEqual(target, mf.LEAVE_OFFSET, hex(o))
            self.assertEqual(old, 0xB69F9, hex(o))                                 # 원본: 잠금을 풀지 않고 다음 이벤트로
        self.assertIn(bytes.fromhex("ff15b8804c00"), mf.LEAVE_CODE)                # call [LeaveCriticalSection]

    @unittest.skipUnless(REAL, "원본 iop.exe 없음 (IOP_GAME_EXE)")
    def test_real_executable(self):
        data = REAL.read_bytes()
        self.assertEqual(mf.state(data), "original")
        self.assertEqual(mf.state(mf.patched(data)), "fixed")
        self.assertEqual(mf.patched(mf.patched(data), False), data)


class EngineTest(unittest.TestCase):
    """원본 iop_diagnostics.launch 를 감싼다: 띄우기 직전에 넣고, 끝나면 되돌리고, 원본 검사는 원래 파일로 본다."""

    def setUp(self):
        try:
            from arena_games import iop_engine
            iop_engine.core()
        except Exception as exc:  # noqa: BLE001 — tkinter 없는 환경
            self.skipTest(str(exc))
        self.engine = iop_engine
        import iop_diagnostics
        import iop_stability
        self.diag, self.stab = iop_diagnostics, iop_stability
        self.saved = (iop_diagnostics.launch, iop_stability.normalize, iop_engine.MOUSE_FIX)
        self.dir = Path(tempfile.mkdtemp())
        self.exe = self.dir / "iop.exe"
        self.original = fake_exe()
        self.exe.write_bytes(self.original)

    def tearDown(self):
        if hasattr(self, "saved"):
            self.diag.launch, self.stab.normalize, self.engine.MOUSE_FIX = self.saved

    def wrap(self, seen):
        def launch(exe, game_dir, on_report=None, on_exit=None):
            seen.update(state=mf.state(Path(exe).read_bytes()), on_exit=on_exit)
            return "process"
        self.diag.launch = launch
        self.engine._mouse_fix()

    def test_fixed_while_running_and_restored_after(self):
        seen, ended = {}, []
        self.wrap(seen)
        self.engine.MOUSE_FIX = True
        self.assertEqual(self.diag.launch(self.exe, self.dir, on_exit=lambda: ended.append(1)), "process")
        self.assertEqual(seen["state"], "fixed")                                   # 게임은 고친 파일로 뜬다
        running = self.exe.read_bytes()
        self.assertEqual(self.stab.normalize(running), self.stab.normalize(self.original))   # 원본 검사·A·B 비교는 원래 파일
        seen["on_exit"]()
        self.assertEqual((self.exe.read_bytes(), ended), (self.original, [1]))     # 끝나면 되돌리고 원본 뒷정리도 부른다
        self.engine._mouse_fix()                                                   # 두 번 감싸지 않는다
        self.assertTrue(self.diag.launch._arena)

    def test_switch_off(self):
        seen = {}
        self.wrap(seen)
        self.engine.MOUSE_FIX = False
        self.diag.launch(self.exe, self.dir)
        self.assertEqual(seen["state"], "original")
        seen["on_exit"]()

    def test_module_reads_the_switch_and_heals_leftovers(self):
        from arena_core.settings import Settings
        from arena_games.iop import ImpactOfPower
        self.exe.write_bytes(mf.patched(self.original))                            # 런처가 게임보다 먼저 꺼진 경우
        cat = {"games": {"iop": {"mouse_fix": False}}}
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.dir / "local")}):
            m = ImpactOfPower(Settings(), lambda: cat)
            with mock.patch.object(ImpactOfPower, "game_dir", self.dir):
                self.assertEqual(m._mouse_fix_setting(), 4)
                self.assertEqual(self.exe.read_bytes(), self.original)
                self.assertFalse(self.engine.MOUSE_FIX)
                cat["games"]["iop"] = {}
                m._mouse_fix_setting()
                self.assertTrue(self.engine.MOUSE_FIX)


if __name__ == "__main__":
    unittest.main()
