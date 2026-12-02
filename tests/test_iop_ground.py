"""프리베리안 지상 유닛 (arena_games/iop_ground): 번호 바꾸기·Guair 레코드 빼기·정렬 색인·되돌리기·실행 직전 적용."""
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_games import iop_ground as G  # noqa: E402

OLD, NEW = G.OLD, G.NEW


def res(records, sort=False):
    """[(key, body)] → .res 바이트 (레코드는 key 로 시작)."""
    items = sorted(records) if sort else list(records)
    head = 4 + 8 * len(items)
    out, body, pos = bytearray(struct.pack("<I", len(items))), bytearray(), head
    for key, extra in items:
        out += struct.pack("<II", key, pos)
        rec = struct.pack("<I", key) + extra
        body += rec
        pos += len(rec)
    return bytes(out + body)


def read(data):
    n = struct.unpack_from("<I", data, 0)[0]
    idx = [struct.unpack_from("<II", data, 4 + 8 * i) for i in range(n)]
    for key, off in idx:
        assert struct.unpack_from("<I", data, off)[0] == key, (hex(key), off)
    return [k for k, _ in idx]


class GroundTest(unittest.TestCase):
    def setUp(self):
        self.game = Path(tempfile.mkdtemp())
        (self.game / "data").mkdir()
        (self.game / "script").mkdir()
        self.files = {
            "data/Gubattle.res": res([(0x05000001, b"\x01" * 20), (OLD, b"pre" + struct.pack("<I", OLD)),
                                      (0x13400013, b"\x02" * 9)]),
            "data/Guair.res": res([(0x13000001, struct.pack("<I", 0x12000001)), (OLD, struct.pack("<I", 0x12000011)),
                                   (0x13400014, struct.pack("<I", 0x12000014))]),
            "data/Actor.res": res([(0x05000001, b"a"), (0x0A400011, b"b"), (OLD, b"c"), (0x13400012, b"d")], sort=True),
            "data/Gweapon.res": res([(0x07000001, b"w" * 30)]),               # 프리베리안 없음 → 그대로
            "script/At11a.SCR": b"\x69\x00\x00\x00" + struct.pack("<I", OLD) + b"\x00\xf2\x0d\x00",
            "script/At11a.dll": b"MZ" + b"\0" * 100 + struct.pack("<I", OLD) + struct.pack("<I", 0x05400015),
            "iop.exe": b"MZ" + (b"\x3d" + struct.pack("<I", OLD) + b"\x74\x10") * 3 + b"\0" * 64,
        }
        for rel, data in self.files.items():
            (self.game / rel).write_bytes(data)

    def tearDown(self):
        shutil.rmtree(self.game, ignore_errors=True)

    def test_apply_and_restore(self):
        self.assertEqual(G.apply(self.game), 6)
        get = lambda rel: (self.game / rel).read_bytes()  # noqa: E731
        for rel in self.files:
            self.assertNotIn(G.OLD_B, get(rel), rel)
        self.assertEqual(get("data/Gweapon.res"), self.files["data/Gweapon.res"])
        self.assertEqual(get("iop.exe").count(G.NEW_B), 3)
        self.assertEqual(read(get("data/Gubattle.res")), [0x05000001, NEW, 0x13400013])          # 순서·길이 그대로
        self.assertEqual(len(get("data/Gubattle.res")), len(self.files["data/Gubattle.res"]))
        self.assertIn(b"pre" + G.NEW_B, get("data/Gubattle.res"))                                 # 레코드 안 참조도
        self.assertEqual(read(get("data/Guair.res")), [0x13000001, 0x13400014])                  # 공중 전용 값은 뺌
        self.assertEqual(read(get("data/Actor.res")), sorted([0x05000001, 0x0A400011, NEW, 0x13400012]))
        self.assertIn("적용 중 6", G.status(self.game))
        self.assertEqual(G.apply(self.game), 0)                                                   # 두 번 해도 같음
        self.assertEqual(G.restore(self.game), 6)
        for rel, data in self.files.items():
            self.assertEqual(get(rel), data, rel)
        self.assertEqual(G.restore(self.game), 0)
        self.assertIn("원래 파일", G.status(self.game))

    def test_restore_leaves_files_changed_by_others(self):
        G.apply(self.game)
        (self.game / "iop.exe").write_bytes(b"MZ new exe from the original launcher")
        self.assertEqual(G.restore(self.game), 5)
        self.assertEqual((self.game / "iop.exe").read_bytes(), b"MZ new exe from the original launcher")
        self.assertIn("원래 파일", G.status(self.game))

    def test_playback_exe(self):
        (self.game / "iop_replay.exe").write_bytes(self.files["iop.exe"])
        G.apply(self.game, self.game / "iop_replay.exe")
        self.assertNotIn(G.OLD_B, (self.game / "iop_replay.exe").read_bytes())
        self.assertIn(G.OLD_B, (self.game / "iop.exe").read_bytes())                              # 띄우는 exe 만
        G.restore(self.game)
        self.assertEqual((self.game / "iop_replay.exe").read_bytes(), self.files["iop.exe"])

    def test_real_ids_are_free(self):
        """0x05400011 (아트로스 보병 0x11) 은 원래 쓰이지 않는 번호여야 한다 — 원본 데이터가 있으면 확인."""
        data = Path(r"C:\\Users\\seo\\Downloads\\DGGL\\Games\\IOP_Win\\data")
        if not data.is_dir():
            self.skipTest("원본 게임 데이터 없음")
        for f in data.glob("*.res"):
            self.assertNotIn(G.NEW_B, f.read_bytes(), f.name)


class LaunchHookTest(unittest.TestCase):
    """원본 준비가 끝나고 게임을 띄우기 직전(iop_diagnostics.launch)에 적용, 게임이 끝나면 되돌림."""

    def test_hook_order(self):
        try:
            from arena_games import iop_engine
            iop_engine.core()
        except ImportError as exc:                        # tkinter 없는 환경
            self.skipTest(str(exc))
        import iop_diagnostics
        calls = []
        saved, iop_engine.BEFORE_LAUNCH[:] = list(iop_engine.BEFORE_LAUNCH), []
        original = iop_diagnostics.launch
        try:
            def fake(exe, game_dir, on_report=None):
                calls.append(("launch", exe))
                return "proc"
            fake._arena = False
            iop_diagnostics.launch = fake
            iop_engine._install_launch_hook()
            iop_engine._install_launch_hook()                                 # 두 번 감싸지 않음
            iop_engine.BEFORE_LAUNCH.append(lambda exe, game_dir: calls.append(("before", exe)))
            iop_engine.BEFORE_LAUNCH.append(lambda exe, game_dir: 1 / 0)        # 실패해도 게임은 뜬다
            self.assertEqual(iop_diagnostics.launch("iop.exe", "C:/g", on_report=None), "proc")
            self.assertEqual(calls, [("before", "iop.exe"), ("launch", "iop.exe")])
        finally:
            iop_diagnostics.launch = original
            iop_engine.BEFORE_LAUNCH[:] = saved

    def test_module_applies_only_when_enabled(self):
        try:
            from arena_core.settings import Settings
            from arena_games.iop import GameHandle, ImpactOfPower
        except ImportError as exc:
            self.skipTest(str(exc))
        game = Path(tempfile.mkdtemp())
        try:
            (game / "iop.exe").write_bytes(b"MZ" + G.OLD_B)
            for catalog, expect in (({"games": {"iop": {"preverian_ground": False}}}, G.OLD_B),
                                    ({"games": {}}, G.NEW_B)):
                m = ImpactOfPower(Settings(), lambda c=catalog: c)
                m.state["game_dir"] = str(game)
                m._ground_hook(game / "iop.exe", str(game))
                self.assertIn(expect, (game / "iop.exe").read_bytes())
            # 게임이 끝나면 되돌린다
            class W:
                state = None
                def game_state(self): return self.state
            w = W()
            handle = GameHandle(w, on_end=m.restore_ground)
            self.assertIsNone(handle.poll())
            self.assertIn(G.NEW_B, (game / "iop.exe").read_bytes())
            w.state = 0
            self.assertEqual(handle.poll(), 0)
            self.assertEqual((game / "iop.exe").read_bytes(), b"MZ" + G.OLD_B)
        finally:
            shutil.rmtree(game, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
