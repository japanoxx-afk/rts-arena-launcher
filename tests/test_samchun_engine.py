"""삼국지천명2: 옮겨 온 소스·이식한 C# 기능 검사.

- 복사본(samchun_core)은 고치지 않는다: UPSTREAM.json 해시와 같아야 한다.
- 이식 계약: 원본 C# 이 바뀌면(UPSTREAM.json ported ≠ files) samchun_engine.py 를 맞춰야 한다 → 실패로 알린다.
- 게임 파일 패치는 원본 C# 과 바이트가 같아야 한다: Windows 에서는 원본 CompatPatch.cs 를 컴파일해 결과를 비교한다.
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
os.environ.setdefault("ARENA_TEST_FILE_URLS", "1")   # 시험은 file:// 로 받기를 흉내 (unittest 로 돌 때도 — conftest 는 pytest 만)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from arena_games import samchun_engine as E  # noqa: E402
import sync_samchun  # noqa: E402

UP = json.loads((E.CORE / "UPSTREAM.json").read_text(encoding="utf-8"))


def fake_game_exe(raw=0x100000) -> bytearray:
    """CompatPatch 가 검사하는 바이트만 맞춘 가짜 기록용 실행 파일 (.rally 섹션 1개)."""
    b = bytearray(raw + 0x10000)
    pe, opt_size = 0x80, 0xE0
    struct.pack_into("<i", b, 60, pe)
    struct.pack_into("<HH", b, pe + 6, 1, 0)
    struct.pack_into("<H", b, pe + 20, opt_size)
    table = pe + 24 + opt_size
    b[table:table + 6] = b".rally"
    struct.pack_into("<iiii", b, table + 8, 0x10000, 0x780000, 0x10000, raw)
    b[0x60AD9] = 0xE8
    struct.pack_into("<i", b, 0x60ADA, 0x4F6460 - 0x460ADE)
    b[0xAD148], b[0xAE3D0], b[0xAE41A], b[0xF7B6A] = 3, 0x74, 0x74, 3
    b[0x898B3] = 0xBF
    struct.pack_into("<i", b, 0x898B4, 1)
    return b


def csc():
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for fw in ("Framework64", "Framework"):
        p = windir / "Microsoft.NET" / fw / "v4.0.30319" / "csc.exe"
        if p.is_file():
            return p
    return None


class CopyTests(unittest.TestCase):
    def test_vendored_copy_unmodified(self):
        for rel, digest in UP["files"].items():
            data = (E.CORE / rel).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest, f"samchun_core/{rel} 가 원본과 다릅니다")

    def test_port_matches_upstream_csharp(self):
        """원본 C#(런처·패치)이 바뀌면 samchun_engine.py 를 맞추고 `python tools/sync_samchun.py --mark-ported`."""
        self.assertEqual(sync_samchun.stale_ports(UP), [], "삼국지천명2 런처 C# 이 바뀌었습니다: 이식을 맞추세요")

    def test_replay_engine_closure_complete(self):
        mods = sync_samchun.module_closure(E.TOOLS)
        self.assertEqual(mods, UP["replay_modules"])
        self.assertIn("replay_engine", mods)

    def test_no_dgvoodoo_bundled(self):
        """dgVoodoo 는 여러 프로그램용 런처에 넣어 배포할 수 없다 (라이선스) — 통합런처는 넣지 않는다."""
        tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "arena_games/samchun_core/assets/dgvoodoo"],
                                 capture_output=True, text=True).stdout.split()
        self.assertEqual(tracked, ["arena_games/samchun_core/assets/dgvoodoo/README.txt"])
        spec = (ROOT / "RTSArena.spec").read_text(encoding="utf-8")
        self.assertNotIn("hardware-video", spec)

    def test_dgvoodoo_pins_match_replay_engine(self):
        """받아 쓰는 dgVoodoo 버전·DLL 해시 = 리플레이 엔진(hardware_video.py)이 검사하는 값."""
        import ast
        tree = ast.parse((E.TOOLS / "hardware_video.py").read_text(encoding="utf-8"))
        vals = {t.id: ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                for t in n.targets if isinstance(t, ast.Name) and t.id in ("VERSION", "HASHES")}
        self.assertEqual(vals["VERSION"], E.DGVOODOO_VERSION)
        self.assertEqual(vals["HASHES"], {n: h for n, (_, h) in E.DGVOODOO_FILES.items()})
        self.assertIn("/2.87.6/", E.DGVOODOO_URL)
        self.assertEqual([E.VIDEO_VALUES[i] for i in E.VIDEO_OFFERED], [0, 1, 3, 2])   # option.ini 값


class CompatPatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_patch_writes_server_and_hooks(self):
        f = self.tmp / "3kd2-record.exe"
        f.write_bytes(bytes(fake_game_exe()))
        E.compat_patch(f, " 112.159.73.235 ")
        b = f.read_bytes()
        raw = 0x100000
        self.assertEqual(b[raw + 0x1500:raw + 0x1500 + 15], b"112.159.73.235\0")
        for p in (0x2BAB6, 0x2BABD, 0x2BAD2):
            self.assertEqual(struct.unpack_from("<I", b, p)[0], 0xB81500)
        self.assertEqual(b[0x60AD9], 0xE9)
        self.assertEqual(struct.unpack_from("<i", b, 0x60ADA)[0], 0xB81400 - 0x460ADE)
        self.assertEqual((b[0xAD148], b[0xF7B6A]), (1, 1))
        self.assertEqual(b[0xAE3D0:0xAE3D2] + b[0xAE41A:0xAE41C], b"\x90" * 4)
        self.assertEqual(b[0x898B3], 0xE9)
        # 첫 호출: E8 rel32 → 0x42B710
        self.assertEqual(b[raw + 0x1400], 0xE8)
        self.assertEqual(struct.unpack_from("<i", b, raw + 0x1401)[0], 0x42B710 - (0xB81400 + 5))
        with self.assertRaises(E.SamchunError):                                  # 두 번 적용 = 대상 불일치
            E.compat_patch(f, "1.2.3.4")

    def test_rejects_bad_ip_and_file(self):
        f = self.tmp / "x.exe"
        f.write_bytes(bytes(fake_game_exe()))
        for ip in ("0.0.0.0", "255.255.255.255", "abc", "1.2.3", "::1"):
            with self.assertRaises(E.SamchunError):
                E.compat_patch(f, ip)
        self.assertEqual(E.run_network_helper(str(self.tmp / "missing.exe"), "1.2.3.4"), 1)

    @unittest.skipUnless(os.name == "nt" and csc(), "Windows csc 필요")
    def test_same_bytes_as_original_csharp(self):
        """원본 CompatPatch.cs 를 컴파일해 같은 입력에 같은 결과를 내는지."""
        harness = self.tmp / "h.cs"
        harness.write_text("static class H { static int Main(string[] a){ CompatPatch.Apply(a[0],a[1]); return 0; } }")
        exe = self.tmp / "h.exe"
        r = subprocess.run([str(csc()), "/nologo", f"/out:{exe}", str(E.CORE / "src" / "CompatPatch.cs"), str(harness)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        a, b = self.tmp / "a.exe", self.tmp / "b.exe"
        a.write_bytes(bytes(fake_game_exe()))
        b.write_bytes(bytes(fake_game_exe()))
        subprocess.run([str(exe), str(a), "112.159.73.235"], check=True)
        E.compat_patch(b, "112.159.73.235")
        self.assertEqual(hashlib.sha256(a.read_bytes()).hexdigest(), hashlib.sha256(b.read_bytes()).hexdigest())


class GamePatchTests(unittest.TestCase):
    def test_refuses_unknown_game(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "3kd2.exe"
            f.write_bytes(b"MZ" + bytes(100))
            with self.assertRaises(E.SamchunError):
                E.build_game_patch(f, Path(t) / "out.exe")
            with self.assertRaises(E.SamchunError):
                E.build_game_patch(f, f)
            with self.assertRaises(E.SamchunError):
                E.resolve_original(f)

    def test_selection_patch(self):
        data = struct.pack("<i", 2) + struct.pack("<ii", 3, 2) + b"\x01\x02" + b"\xAA\xBB" + \
            struct.pack("<ii", 10, 1) + b"\x05" + b"\x06"
        b = bytearray(16)
        b[3:5], b[10] = b"\x01\x02", 5
        E.apply_selection(b, data)
        self.assertEqual((bytes(b[3:5]), b[10]), (b"\xAA\xBB", 6))
        with self.assertRaises(E.SamchunError):
            E.apply_selection(bytearray(16), data)

    def test_hook(self):
        b = bytearray(0x20)
        b[4:10] = bytes([0xFF, 0x90, 0xE8, 1, 0, 0])
        E._hook(b, 4, 0xB80000, bytes([0xFF, 0x90, 0xE8, 1, 0, 0]))
        self.assertEqual(b[4], 0xE8)
        self.assertEqual(struct.unpack_from("<i", b, 5)[0], 0xB80000 - (0x400000 + 4 + 5))
        self.assertEqual(b[9], 0x90)


    def test_same_hooks_as_original_csharp(self):
        """GamePatches.cs 의 Hook(...) 목록과 이식한 build_game_patch 의 _hook(...) 목록이 같아야 한다 (순서 포함)."""
        import inspect
        import re
        cs = (E.CORE / "src" / "GamePatches.cs").read_text(encoding="utf-8-sig")
        original = [(int(a, 16), int(t, 16), bytes(int(x, 0) for x in body.split(",")))
                    for a, t, body in re.findall(r"Hook\(bytes,(0x[0-9a-fA-F]+),(0x[0-9a-fA-F]+),new byte\[\]\{([^}]*)\}\)", cs)]
        py = inspect.getsource(E.build_game_patch)
        ported = [(int(a, 16), int(t, 16), bytes(int(x, 0) for x in body.split(",")))
                  for a, t, body in re.findall(r"_hook\(b, (0x[0-9A-Fa-f]+), (0x[0-9A-Fa-f]+), bytes\(\[([^\]]*)\]\)\)", py)]
        self.assertGreaterEqual(len(original), 13)
        self.assertEqual(ported, original)
        self.assertIn((0x118206, 0xB82D00, bytes([0xE8, 0xE5, 0x15, 0x01, 0])), ported)   # Shift+숫자 부대 추가

    @unittest.skipUnless(os.environ.get("SAMCHUN_GAME_EXE") and
                         __import__("importlib").util.find_spec("pefile"), "원본 3kd2.exe 필요")
    def test_patched_game_is_a_replay_baseline(self):
        """패치한 실행 파일의 해시가 리플레이 엔진 허용 목록(MODERN_BASELINES)에 있어야 게임이 뜬다."""
        sys.path.insert(0, str(E.TOOLS))
        from build_replay_probe import MODERN_BASELINES
        with tempfile.TemporaryDirectory() as t:
            out = E.build_game_patch(os.environ["SAMCHUN_GAME_EXE"], Path(t) / "base.exe")
            self.assertIn(hashlib.sha256(out.read_bytes()).hexdigest(), MODERN_BASELINES)


class DisplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["LOCALAPPDATA"] = str(self.tmp / "local")
        self.game = self.tmp / "game" / "3kd2.exe"
        self.game.parent.mkdir()
        self.game.write_bytes(b"MZ")
        (self.game.parent / "ddraw.dll").write_bytes(b"old ddraw")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_install_and_restore(self):
        E.install_window(self.game, 1, False, True, 3)
        d = self.game.parent
        self.assertEqual((d / "option.ini").read_bytes(), b"2\r\n")                  # Software = 2
        self.assertEqual(E.read_video(self.game), 3)
        self.assertEqual((d / "ddraw.dll").read_bytes(), (E.ASSETS / "cnc-ddraw.dll").read_bytes())
        self.assertEqual((d / "launcher-backup" / "ddraw.dll").read_bytes(), b"old ddraw")
        self.assertTrue((d / "launcher-backup" / "ini-was-absent").exists())
        ini = (d / "ddraw.ini").read_text(encoding="latin-1")
        sec = ini[ini.lower().index("[3kd2-modern.exe]"):]
        for kv in ("width=1600", "height=900", "windowed=true", "maintas=true", "adjmouse=true"):
            self.assertIn(kv, sec)
        E.restore_graphics(self.game)
        self.assertEqual((d / "ddraw.dll").read_bytes(), b"old ddraw")
        self.assertFalse((d / "ddraw.ini").exists())

    def test_ini_writer_updates_in_place(self):
        f = self.tmp / "t.ini"
        f.write_text("[ddraw]\nwidth=1\nother=x\n[b]\nwidth=9\n", encoding="latin-1")
        E.write_ini(f, "ddraw", "width", "2")
        E.write_ini(f, "ddraw", "new", "y")
        E.write_ini(f, "c", "k", "v")
        t = f.read_text(encoding="latin-1")
        self.assertIn("width=2", t)
        self.assertIn("width=9", t)
        self.assertLess(t.index("new=y"), t.index("[b]"))
        self.assertTrue(t.rstrip().endswith("[c]\nk=v"))


class DgVoodooTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["LOCALAPPDATA"] = str(self.tmp / "local")
        self._saved = (E.DGVOODOO_FILES, E.DGVOODOO_ZIP_SHA256, E.DGVOODOO_SIZE)
        files = {"DDraw.dll": b"dd", "D3DImm.dll": b"d3", "Glide2x.dll": b"gl"}
        self.zip = self.tmp / "dg.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            for n, data in files.items():
                z.writestr(E.DGVOODOO_FILES[n][0], data)
            z.writestr("MS/x64/DDraw.dll", b"other")
        E.DGVOODOO_FILES = {n: (E.DGVOODOO_FILES[n][0], hashlib.sha256(d).hexdigest()) for n, d in files.items()}
        E.DGVOODOO_ZIP_SHA256 = hashlib.sha256(self.zip.read_bytes()).hexdigest()
        E.DGVOODOO_SIZE = self.zip.stat().st_size

    def tearDown(self):
        E.DGVOODOO_FILES, E.DGVOODOO_ZIP_SHA256, E.DGVOODOO_SIZE = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_download_verify_extract_and_provide(self):
        self.assertFalse(E.dgvoodoo_ready())
        self.assertFalse(E.provide_dgvoodoo(self.tmp / "hv"))
        d = E.ensure_dgvoodoo(url=self.zip.as_uri())
        self.assertTrue(E.dgvoodoo_ready())
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["D3DImm.dll", "DDraw.dll", "Glide2x.dll"])
        self.assertEqual((d / "DDraw.dll").read_bytes(), b"dd")                  # x86 것만
        self.assertTrue(E.provide_dgvoodoo(self.tmp / "hv"))
        self.assertEqual((self.tmp / "hv" / "Glide2x.dll").read_bytes(), b"gl")
        E.ensure_dgvoodoo(url="file:///nonexistent")                             # 이미 있으면 받지 않음

    def test_wrong_archive_rejected(self):
        E.DGVOODOO_ZIP_SHA256 = "0" * 64
        with self.assertRaises(E.SamchunError):
            E.ensure_dgvoodoo(url=self.zip.as_uri())
        self.assertFalse(E.dgvoodoo_ready())

    def test_tampered_dll_rejected(self):
        E.DGVOODOO_FILES = dict(E.DGVOODOO_FILES, **{"DDraw.dll": (E.DGVOODOO_FILES["DDraw.dll"][0], "1" * 64)})
        with self.assertRaises(E.SamchunError):
            E.ensure_dgvoodoo(url=self.zip.as_uri())
        self.assertFalse(E.dgvoodoo_ready())


class EditorTests(unittest.TestCase):
    def test_unknown_editor_runs_unmodified(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "3kd2Edit.exe"
            f.write_bytes(b"MZ" + bytes(1000))
            self.assertEqual(E.build_editor(f, screens=(1920, 1080), ddraw=r"C:\Windows\SysWOW64\ddraw.dll"), f)
            self.assertFalse(E.editor_compatible(b"MZ" + bytes(10)))


def make_screplay(path: Path, names=("aaaa", "bbbb"), mapname="MAP\\Duel.map"):
    meta = {"format": 3, "kind": "samchun-replay", "multiplayer": True,
            "participants": [{"slot": i, "id": n} for i, n in enumerate(names)], "maps": [{"path": mapname}]}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("metadata.json", json.dumps(meta))
        z.writestr("checkpoint.sav", b"s")
        z.writestr("record.journal", b"j")
    return path


class ModuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["LOCALAPPDATA"] = str(self.tmp / "local")
        from arena_core.settings import Settings
        from arena_games.samchun import Cheonmyeong2
        self.m = Cheonmyeong2(Settings(), lambda: {"games": {}})
        g = self.tmp / "game"
        (g / "Replays").mkdir(parents=True)
        (g / "3kd2.exe").write_bytes(b"MZ")
        self.m.set_game_dir(g)
        self.rep = g / "Replays"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_replay_list_summary_and_keep(self):
        a = make_screplay(self.rep / "2026-11-25_20-25-00_auto.screplay")
        b = make_screplay(self.rep / "2026-11-25_20-25-08_auto.screplay", names=("bbbb", "aaaa"))
        rows = self.m.list_replays()
        self.assertEqual(len(rows), 2)
        r = next(x for x in rows if x["path"].name == a.name)
        self.assertEqual((r["date"], r["map"]), ("2026-11-25 20:25", "Duel"))
        self.assertIn("aaaa,  bbbb", r["players"])
        self.assertIn("[자동 저장]", r["players"])
        ka, ta = self.m.replay_summary(a)
        kb, _ = self.m.replay_summary(b)
        self.assertTrue(ka["key"])
        self.assertEqual(ka["key"], kb["key"])                                   # 두 PC 의 같은 경기
        self.assertIn("aaaa", ta)

    def test_options_and_version(self):
        labels = [o["label"] for o in self.m.options()]
        self.assertIn("창모드", labels)
        self.assertEqual(self.m._engine_env(), {})                                # 기본값은 원본과 같은 표시 방식
        next(o for o in self.m.options() if "Voodoo" in o["label"])["set"](True)
        self.assertEqual(self.m._engine_env(), {"SAMCHUN_VOODOO_PRESENTATION": "seq"})
        import inspect
        self.assertIn("SAMCHUN_VOODOO_PRESENTATION", (E.TOOLS / "hardware_video.py").read_text(encoding="utf-8"))
        self.assertIn("extra_env", inspect.signature(E._engine).parameters)
        (radio,) = self.m.radio_groups()
        self.assertEqual([n for _, n in radio["choices"]], ["자동 감지", "Direct3D", "Voodoo", "Software"])
        self.assertIsNone(radio["task"](0))
        self.assertIsNone(radio["task"](3))
        self.assertTrue(callable(radio["task"](1)))                               # dgVoodoo 가 아직 없음 → 받기
        self.assertEqual(self.m.hero, "hero_cheonmyeong2")
        self.assertEqual(self.m.module_version(), UP["launcher_version"])
        self.assertTrue(self.m.notes().startswith(f"v{UP['launcher_version']}"))
        self.assertEqual(self.m.server_key, "samchun")
        self.assertEqual(self.m.uploader().endpoint, "https://akansas.synology.me/api/samchun/replays")
        self.assertEqual(self.m.uploader().ext, ".screplay")
        with self.assertRaises(Exception):
            self.m.launch("play", "1920x1080")                                    # 원본 1.20g 아님 → 안내


class ReplayEngineTests(unittest.TestCase):
    @unittest.skipUnless(all(__import__("importlib").util.find_spec(m) for m in ("psutil", "pefile")),
                         "psutil·pefile 필요")
    def test_engine_runs_and_rejects_broken_replay(self):
        with tempfile.TemporaryDirectory() as t:
            f, w = Path(t) / "x.screplay", Path(t) / "work"
            f.write_text("broken")
            r = subprocess.run([sys.executable, "-c",
                                "import sys; sys.path.insert(0, sys.argv[1]);"
                                "from arena_games import samchun_engine as E;"
                                "sys.exit(E.run_replay_engine(sys.argv[2:]))",
                                str(ROOT), "validate", "--file", str(f), "--work", str(w)],
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertTrue((w / "error.log").is_file())


if __name__ == "__main__":
    unittest.main()
