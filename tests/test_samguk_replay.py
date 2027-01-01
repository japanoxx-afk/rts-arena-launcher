"""삼국통일 리플레이 (통합런처가 더한 기능): 파일 형식, 게임 안 기록·재생 코드(samguk_p2p/replay.c), 모듈의 목록·재생.

게임 안 코드는 가짜 게임(samguk_p2p/test/replay_host.c — 진짜와 같은 주소 배치·같은 자리의 call)에 붙여 실제로 돌린다:
Windows 에서는 진짜 Win32 로, 그 밖에서는 32비트 Linux 실행 파일로 (ziglang 필요).
SAMGUK_GAME_EXE=<원본 SamKook.exe> 를 주면 replay.c 가 받는 call 자리들이 진짜 게임(원본·패치한 사본)에 그대로 있는지 확인한다."""
import gzip
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arena_games import samguk_engine as E  # noqa: E402
from arena_games import samguk_replay as R  # noqa: E402

GAME_EXE = os.environ.get("SAMGUK_GAME_EXE", "")
FOLDER = ROOT / "arena_games" / "samguk_p2p"
SOURCE = (FOLDER / "replay.c").read_text(encoding="utf-8")


def raw_replay(frames=900, ended=True, names=("홍길동", "김철수"), info="spin,latency", network=1, save=b"S" * 500,
               map_file=b"P32M map", final=None, allies=None, units=None, observer=bytes(16), computers=()) -> bytes:
    """replay.c 가 쓰는 꼴의 기록."""
    name_block = b"".join(n.encode("cp949").ljust(24, b"\0") for n in names).ljust(192, b"\0")
    states = bytes([2 if i in computers else 3 for i in range(len(names))] + [0xFF] * (8 - len(names)))
    head = R.HEAD.pack(R.MAGIC, R.HEAD_SIZE, len(save), network, 0x1234, 7, 1, 0x12, 40, 134_000_000_000_000_000, observer,
                       states, bytes([0, 1, 2, 0, 0, 0, 0, 0]), name_block, info.encode().ljust(160, b"\0"),
                       b"C:\\Games\\SamKook\\MISSION\\Hwangsan.SKM".ljust(306, b"\0"), 0, len(map_file))
    body = b""
    for frame in range(6, frames + 1, 6):
        if frame % 60 == 0:
            packet = struct.pack("<II", 0x0D00, frame) + bytes([14]) + bytes(5)
            body += struct.pack("<BIBB", R.EXEC, frame, 0, len(packet)) + packet
        body += struct.pack("<BIII", R.CHECK, frame, frame * 3, frame)
    if ended:
        last = bytes(final) if final is not None else states
        body += struct.pack("<BII", R.END, frames, frames * 40) + last
        if allies is not None:
            body += (struct.pack("<BIB", R.RESULT, frames, 0) + last + struct.pack("<8H", *allies)
                     + struct.pack("<8H", *(units or [9] * 8)) + struct.pack("<I", 0x46))
    return head.ljust(R.HEAD_SIZE, b"\0") + save + map_file + body


class FormatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_head_matches_the_c_struct(self):
        """REPLAY_HEAD 의 칸 순서·크기 (replay.c) = samguk_replay.HEAD."""
        body = re.search(r"typedef struct \{(.*?)\} REPLAY_HEAD;", SOURCE, re.S).group(1)
        self.assertEqual(" ".join(body.split()),
                         "char magic[8]; DWORD head_size, save_size, network, rng_seed, rng_count, local_slot, game_flags, delay_ms; "
                         "FILETIME started; BYTE observer[16]; BYTE slot_state[8], slot_faction[8]; char names[8][24]; "
                         "char info[160]; BYTE map[G_MAP_SIZE]; BYTE mission; DWORD map_file_size; "
                         "/* 맵 파일(.SKM) 그대로 — 시작 상태 바로 뒤에 붙는다 (0 = 없음: 임무·읽지 못함) */")
        self.assertIn("#define G_MAP_SIZE 0x132", SOURCE)
        self.assertEqual(R.HEAD.size, 8 + 32 + 8 + 16 + 16 + 192 + 160 + 0x132 + 1 + 4)
        self.assertIn(f'#define RP_MAGIC "{R.MAGIC.decode()}"', SOURCE)
        self.assertIn(f"#define RP_HEAD {R.HEAD_SIZE}", SOURCE)
        for name, value in (("EXEC", R.EXEC), ("CHECK", R.CHECK), ("DROP", R.DROP), ("END", R.END)):
            self.assertIn(f"#define RP_{name} {value}", SOURCE)
        self.assertIn(R.RAW, SOURCE)                                                # 게임이 쓰는 파일 이름 끝

    def test_describe(self):
        p = self.tmp / "a.sgreplay"
        p.write_bytes(gzip.compress(raw_replay()))
        info = R.describe(p)
        self.assertTrue(info["valid"])
        self.assertEqual((info["map"], info["frames"], info["commands"], info["checks"], info["ended"]), ("Hwangsan", 900, 15, 150, True))
        self.assertEqual(info["seconds"], 36.0)
        self.assertEqual(R.players_text(info), "홍길동 (신라), 김철수 (고구려)★")
        self.assertEqual(R.duration_text(info), "0분 36초")
        self.assertEqual((info["info"], info["network"], info["local"], info["seed"]), ("spin,latency", True, 1, 0x1234))
        self.assertEqual(R.date_text(info)[:4], "2025")

    def results(self, **kw):
        info = R.parse(raw_replay(**kw))
        return [p["result"] for p in info["players"]]

    def test_results_from_the_end_of_the_record(self):
        """승패: 끝났을 때 남은 사람들이 모두 한편이고 나간 사람이 있을 때만 (게임은 결과를 어디에도 보내지 않는다)."""
        FE, FD, X = 0xFE, 0xFD, 0xFF
        two, four = ("가", "나"), ("가", "나", "다", "라")
        alone = [1, 2, 4, 8, 0, 0, 0, 0]
        self.assertEqual(self.results(names=two, final=[3, FE] + [X] * 6, allies=[3, 0xFFF] + [0] * 6), ["win", "lose"])
        self.assertEqual(self.results(names=two, final=[FD, 3] + [X] * 6, allies=[0xFFF, 3] + [0] * 6), ["lose", "win"])
        self.assertEqual(self.results(names=two, final=[3, 3] + [X] * 6, allies=alone), ["", ""])            # 둘 다 남음 (먼저 나간 쪽의 기록)
        self.assertEqual(self.results(names=two, final=[FE, FE] + [X] * 6, allies=alone), ["", ""])
        self.assertEqual(self.results(names=two, final=[3, 3] + [X] * 6, allies=alone, units=[9, 0] + [0] * 6), ["win", "lose"])  # 전멸
        self.assertEqual(self.results(names=two, final=[3, FE] + [X] * 6, allies=[3, 0xFFF] + [0] * 6, ended=False), ["", ""])
        # 2:2 — 남은 둘이 한편이면 승, 서로 적이면 아직 모름
        team = [0b0011 | 0b1100, 0b0011 | 0b1100, 0xFFF, 0xFFF, 0, 0, 0, 0]
        self.assertEqual(self.results(names=four, final=[3, 3, FE, FE] + [X] * 4, allies=team), ["win", "win", "lose", "lose"])
        self.assertEqual(self.results(names=four, final=[3, FE, 3, FE] + [X] * 4, allies=[0b1011, 0xFFF, 0b1110, 0xFFF, 0, 0, 0, 0]),
                         ["", "", "", ""])
        # 결과 줄이 없는 옛 기록(1.0.67 까지): 혼자 남았을 때만
        self.assertEqual(self.results(names=two, final=[3, FE] + [X] * 6), ["win", "lose"])
        self.assertEqual(self.results(names=four, final=[3, 3, FE, FE] + [X] * 4), ["", "", "", ""])
        # 관전자는 참가자가 아니다
        watch = bytes([0, 0, 1, 0, 0, 0, 0, 0, 1]) + bytes(7)
        info = R.parse(raw_replay(names=("가", "나", "구경"), final=[3, FE, 3] + [X] * 5, allies=[7, 0xFFF, 7] + [0] * 5, observer=watch))
        self.assertEqual([(p["result"], p["observer"]) for p in info["players"]], [("win", False), ("lose", False), ("", True)])

    def test_what_is_uploaded(self):
        """전적 사이트에 올리는 것: 끝까지 기록된 인터넷 대전, 사람 둘 이상, 컴퓨터 없음."""
        def ok(**kw):
            p = self.tmp / "u.sgreplay"
            p.write_bytes(gzip.compress(raw_replay(**kw)))
            return R.worth_uploading(p)
        self.assertTrue(ok())
        self.assertFalse(ok(network=0))
        self.assertFalse(ok(ended=False))
        self.assertFalse(ok(names=("혼자",)))
        self.assertFalse(ok(names=("가", "나", "컴"), computers=(2,)))
        self.assertFalse(ok(frames=120))
        (self.tmp / "bad.sgreplay").write_bytes(b"x")
        self.assertFalse(R.worth_uploading(self.tmp / "bad.sgreplay"))

    def test_unfinished_record_is_readable(self):
        """게임이 꺼져 끝 표시가 없는 기록·끝이 잘린 기록도 읽은 데까지 쓴다."""
        data = raw_replay(ended=False)
        for cut in (0, 3, 9):
            info = R.parse(data[:len(data) - cut] if cut else data)
            self.assertFalse(info["ended"])
            self.assertGreaterEqual(info["frames"], 894)
            self.assertIn("끝까지 기록되지 않음", R.duration_text(info))

    def test_bad_files(self):
        for data in (b"", b"x" * 2000, raw_replay()[:900], R.MAGIC + bytes(2000)):
            with self.assertRaises(R.ReplayError):
                R.parse(data)
        p = self.tmp / "bad.sgreplay"
        p.write_bytes(b"\x1f\x8b broken")
        self.assertFalse(R.describe(p)["valid"])

    def test_names_in_both_korean_encodings(self):
        """게임 자체의 글(진영 이름·'컴퓨터')은 조합형, 로비에서 온 이름은 완성형."""
        self.assertEqual(R.text(bytes.fromhex("89a18a819d61")), "고구려")            # SamKook.exe 0x4657E4
        self.assertEqual(R.text(bytes.fromhex("c4f1cf41c8e1")), "컴퓨터")            # 0x465864
        self.assertEqual(R.text("홍길동".encode("cp949") + b"\0junk"), "홍길동")
        self.assertEqual(R.text(b"Player1\0"), "Player1")
        self.assertEqual(R.text(b""), "")

    def test_collect_packs_and_drops_short_ones(self):
        (self.tmp / "replay-20261225-100000.sgreplay.raw").write_bytes(raw_replay())
        (self.tmp / "replay-20261225-110000.sgreplay.raw").write_bytes(raw_replay(frames=120))     # 방에서 바로 나옴
        (self.tmp / "replay-20261225-120000.sgreplay.raw").write_bytes(b"garbage")
        (self.tmp / "replay-20261225-130000.sgreplay.raw").write_bytes(raw_replay(frames=600))
        made = R.collect(self.tmp, busy=True)                                        # 게임이 켜져 있다 → 가장 새 것은 그대로
        self.assertEqual([p.name for p in made], ["replay-20261225-100000.sgreplay"])
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()),
                         ["replay-20261225-100000.sgreplay", "replay-20261225-130000.sgreplay.raw"])
        self.assertLess(made[0].stat().st_size, len(raw_replay()))                    # 줄어든다
        self.assertEqual(R.read_bytes(made[0]), raw_replay())
        self.assertEqual(len(R.collect(self.tmp)), 1)
        self.assertEqual(len(R.scan(self.tmp)), 2)
        out = R.unpack(made[0], self.tmp)
        self.assertEqual(out.read_bytes(), raw_replay())                              # 게임 안 코드는 풀린 파일을 읽는다

    def test_log_lines_of_one_game(self):
        (self.tmp / "replay.log").write_text("2026-12-25 10:00:00 [11] replay: ready (play)\r\n"
                                             "2026-12-25 10:00:01 [22] record: start\r\n"
                                             "2026-12-25 10:00:02 [11] play: OUT OF SYNC at frame 1234 (x)\r\n", encoding="ascii")
        self.assertEqual(R.log_lines(self.tmp, 11), ["replay: ready (play)", "play: OUT OF SYNC at frame 1234 (x)"])
        self.assertEqual(R.log_lines(self.tmp, 33), [])


class SourceTest(unittest.TestCase):
    """replay.c 가 지키는 것들."""

    def test_only_inside_the_game_process(self):
        for word in ("OpenProcess", "WriteProcessMemory", "CreateRemoteThread", "ShellExecute", "CreateProcess", "RegSetValue"):
            self.assertNotIn(word, SOURCE, word)

    def test_loader_calls_it(self):
        loader = (FOLDER / "loader.c").read_text(encoding="utf-8")
        self.assertIn('#include "replay.c"', loader)
        self.assertIn("samguk_replay_install();", loader)
        self.assertIn("samguk_replay_close();", loader)
        for name in ("SAMGUK_REPLAY_DIR", "SAMGUK_REPLAY_PLAY", "SAMGUK_REPLAY_SPEED", "SAMGUK_REPLAY_INFO"):
            self.assertIn(f'L"{name}"', SOURCE)

    def sites(self) -> dict:
        """replay.c 의 call 자리 → 원래 대상 (S_x ↔ F_x)."""
        value = {name: int(v, 16) for name, v in re.findall(r"#define ([SF]_\w+) A\(0x([0-9A-F]+)\)", SOURCE)}
        pairs = {"S_MENU": "F_MENU", "S_MATCH": "F_MATCH", "S_EXEC": "F_EXEC", "S_CONSUME": "F_CONSUME", "S_BUILD": "F_BUILD",
                 "S_PANEL": "F_PANEL", "S_LOAD_INGAME": "F_LOAD"}
        out = {value[s]: value[f] for s, f in pairs.items()}
        for site in re.search(r"S_DROPS\[3\] = \{(.*?)\}", SOURCE).group(1).split(","):
            out[int(site, 16)] = value["F_DROP"]
        return out, value

    def test_sites_are_listed(self):
        sites, value = self.sites()
        self.assertEqual(len(sites), 10)
        self.assertEqual(value["S_SETUP"], 0x443115)

    @unittest.skipUnless(GAME_EXE, "SAMGUK_GAME_EXE 없음")
    def test_sites_exist_in_the_real_game(self):
        """원본과 패치한 사본(모든 옵션 켬·끔) 모두에서: 받는 자리는 'call 원래 대상' 이고, 전투 준비 호출 둘은 call 이다."""
        import pefile
        self.assertEqual(hashlib.sha256(Path(GAME_EXE).read_bytes()).hexdigest(), E.GAME_SHA256)
        images = {"original": Path(GAME_EXE).read_bytes()}
        from tests.test_samguk_engine import CAN_RUN_PATCHER
        if CAN_RUN_PATCHER:
            import tools.build_samguk_patcher as B
            tmp = Path(tempfile.mkdtemp())
            tool = tmp / "samguk-patch.exe"
            B.build(tool)
            with mock.patch.object(E, "patcher", return_value=tool):
                for name, s in (("default", dict(E.DEFAULTS)), ("all", {k: True for k in E.DEFAULTS}),
                                ("none", {k: False for k in E.DEFAULTS})):
                    dest = tmp / f"{name}.exe"
                    E.patch(Path(GAME_EXE), dest, "1.2.3.4", tmp / "sync.bin", E.settings({**s, "display": 0}))
                    images[name] = dest.read_bytes()
        sites, value = self.sites()
        rng = bytes.fromhex("a1e824610040a3e8246100")                                # game_matches 의 확인 바이트 (난수 함수 머리)
        for name, data in images.items():
            pe = pefile.PE(data=data, fast_load=True)
            image = pe.get_memory_mapped_image()

            def target(site):
                at = site - 0x400000
                self.assertEqual(image[at], 0xE8, f"{name} {site:X}")
                return site + 5 + struct.unpack_from("<i", image, at + 1)[0]
            for site, wanted in sites.items():
                self.assertEqual(target(site), wanted, f"{name} {site:X}")
            for site in (value["S_SETUP"], value["S_SETUP_AGAIN"]):                   # 동기화 보호가 먼저 받는 호출 (대상은 실행 파일 안)
                self.assertTrue(0x401000 <= target(site) < 0x670000, name)
            self.assertEqual(image[value["F_RNG"] - 0x400000:][:len(rng)], rng, name)
            self.assertLessEqual(pe.OPTIONAL_HEADER.SizeOfImage, 0x270000)            # in_image 의 끝


class HostTest(unittest.TestCase):
    """기록 → 재생을 가짜 게임에서 실제로 돌린다."""

    @classmethod
    def setUpClass(cls):
        try:
            import ziglang  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("ziglang 없음")
        sys.path.insert(0, str(FOLDER))
        import importlib.util
        spec = importlib.util.spec_from_file_location("samguk_p2p_build", FOLDER / "build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        cls.work = Path(tempfile.mkdtemp())
        if os.name == "nt":
            cls.host = Path(build.replay_host(str(cls.work / "replay_host.exe"), windows=True))
        else:
            cls.host = Path(build.replay_host(str(cls.work / "replay_host"), windows=False))
            probe = subprocess.run([str(cls.host)], capture_output=True)
            if probe.returncode != 2:
                raise unittest.SkipTest("32비트 실행 파일을 돌릴 수 없는 환경")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.game = self.tmp / "game"
        (self.game / "Save").mkdir(parents=True)
        (self.game / "MISSION").mkdir()
        (self.game / "MISSION" / "TestMap.SKM").write_bytes(b"P32M the map as it was when the match was played")
        self.rep = self.tmp / "rep"
        self.rep.mkdir()

    def run_host(self, mode, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith(("SAMGUK_", "HOST_"))}
        r = subprocess.run([str(self.host), mode, str(self.game)], env={**base, **env}, capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.decode("ascii", "replace").replace("\r", "").splitlines()

    def record(self):
        out = self.run_host("record", SAMGUK_REPLAY_DIR=str(self.rep), SAMGUK_REPLAY_INFO="spin,latency")
        raws = list(self.rep.glob("*" + R.RAW))
        self.assertEqual(len(raws), 1)
        return out, raws[0]

    @staticmethod
    def events(lines):
        return [line for line in lines if line[:2] in ("X ", "D ", "L ", "W ")]

    def log(self):
        return (self.rep / "replay.log").read_text(encoding="ascii", errors="replace")

    def test_record_then_play_gives_the_same_game(self):
        recorded, raw = self.record()
        self.assertEqual(len([x for x in recorded if x.startswith("X ")]), 8)
        self.assertEqual(list((self.game / "Save").iterdir()), [])                    # 시작 상태 파일은 남기지 않는다
        info = R.describe(raw)
        self.assertTrue(info["valid"] and info["ended"] and info["network"])
        self.assertEqual((info["frames"], info["commands"], info["checks"], info["drops"], info["local"], info["info"], info["map"]),
                         (60, 9, 10, [2], 1, "spin,latency", "TestMap"))              # 명령 8 + 나가기(0x8100) 1
        self.assertEqual([p["name"] for p in info["players"]], ["player1", "player2", "player3"])
        # 끝났을 때의 자리 상태·동맹·유닛 수 (전적용): 3번이 나갔고 남은 1·2번은 한편 → 1·2 승, 3 패
        self.assertEqual(info["end"], {"source": 0, "states": [3, 3, 0xFE, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF],
                                       "allies": [7, 7, 0xFFF, 4, 4, 4, 4, 4], "units": [5, 6, 7, 0, 0, 0, 0, 0], "state": info["end"]["state"]})
        self.assertEqual([p["result"] for p in info["players"]], ["win", "win", "lose"])
        self.assertIn("player3 (백제 패)", R.players_text(info))
        self.assertEqual((info["save_size"], info["map_size"]), (2 + 0x132 + 64, 48))   # 맵 파일이 기록에 들어간다

        # 다른 PC 처럼: 게임 폴더가 다른 곳이고, 같은 이름의 맵은 내용이 다르다 (게임은 불러올 때 맵 파일을 다시 읽는다)
        other = self.tmp / "another pc" / "SamKook"
        (other / "MISSION").mkdir(parents=True)
        (other / "MISSION" / "TestMap.SKM").write_bytes(b"P32M a newer version of the map")
        shutil.rmtree(self.game)
        self.game = other

        played = self.run_host("play", SAMGUK_REPLAY_DIR=str(self.rep), SAMGUK_REPLAY_PLAY=str(raw))
        self.assertEqual(self.events(played), self.events(recorded))                  # 같은 프레임·같은 순서·같은 끝 상태
        self.assertIn("M 43 1 ~arena", played)                                       # 메뉴 대신 '불러오기' 값
        end = next(line for line in played if line.startswith("E "))
        self.assertIn("state=C0", end)                                               # 끝나면 게임을 닫는다
        self.assertIn("builds=0 consumes=0", end)                                    # 게임의 명령 만들기·실행은 돌지 않는다
        self.assertIn("panel=0", end)                                                # 혼자하기 시작 안내 창을 건너뛴다
        self.assertIn("ring=60/60", end)                                             # 보는 사람이 누른 명령은 버린다
        self.assertIn("delay=40", end)                                               # 기록한 속도
        self.assertNotIn("MENU shown", played)
        self.assertEqual(list((self.game / "Save").iterdir()), [])
        self.assertEqual([p.name for p in (self.game / "MISSION").iterdir()], ["TestMap.SKM"])   # 잠깐 둔 맵은 지운다
        self.assertEqual((self.game / "MISSION" / "TestMap.SKM").read_bytes(), b"P32M a newer version of the map")
        self.assertIn("in sync", self.log())
        self.assertNotIn("OUT OF SYNC", self.log())

    def test_speed(self):
        _, raw = self.record()
        played = self.run_host("play", SAMGUK_REPLAY_DIR=str(self.rep), SAMGUK_REPLAY_PLAY=str(raw), SAMGUK_REPLAY_SPEED="400")
        self.assertIn("delay=10", next(line for line in played if line.startswith("E ")))

    def test_a_different_run_is_noticed(self):
        """재생이 기록과 달라지면(난수 확인값) 그 프레임을 적는다 — 재생은 계속한다."""
        recorded, raw = self.record()
        played = self.run_host("play", SAMGUK_REPLAY_DIR=str(self.rep), SAMGUK_REPLAY_PLAY=str(raw), HOST_DRIFT="1")
        self.assertNotEqual(self.events(played), self.events(recorded))
        self.assertEqual(len(self.events(played)), len(self.events(recorded)))
        self.assertIn("play: OUT OF SYNC at frame 30", self.log())
        self.assertEqual(self.log().count("OUT OF SYNC at frame"), 1)

    def test_cut_file_plays_to_where_it_stops(self):
        _, raw = self.record()
        data = raw.read_bytes()
        cut = self.rep / "cut.raw"
        cut.write_bytes(data[:len(data) - 60 - R.RESULT_SIZE])
        played = self.run_host("play", SAMGUK_REPLAY_DIR=str(self.rep), SAMGUK_REPLAY_PLAY=str(cut))
        self.assertIn("state=C0", next(line for line in played if line.startswith("E ")))
        self.assertIn("record stops here", self.log())

    def without_map(self, raw) -> Path:
        """맵 파일이 들어 있지 않은 기록 (읽지 못했을 때)."""
        data = bytearray(raw.read_bytes())
        info = R.parse(bytes(data))
        start = R.HEAD_SIZE + info["save_size"]
        del data[start:start + info["map_size"]]
        struct.pack_into("<I", data, R.HEAD.size - 4, 0)
        out = self.rep / "nomap.raw"
        out.write_bytes(bytes(data))
        return out

    def test_record_without_the_map_uses_the_one_in_the_game_folder(self):
        recorded, raw = self.record()
        bare = self.without_map(raw)
        moved = self.tmp / "moved"
        shutil.move(str(self.game), str(moved))                                      # 게임 폴더를 옮겼다
        self.game = moved
        played = self.run_host("play", SAMGUK_REPLAY_DIR=str(self.rep), SAMGUK_REPLAY_PLAY=str(bare))
        self.assertEqual(self.events(played), self.events(recorded))
        # 맵이 없으면 시작하지 않고 게임을 닫는다
        (self.game / "MISSION" / "TestMap.SKM").unlink()
        played = self.run_host("play", SAMGUK_REPLAY_DIR=str(self.rep), SAMGUK_REPLAY_PLAY=str(bare))
        self.assertIn("M C0 0 -", played)
        self.assertIn("play: the map is not in this game folder", self.log())

    def test_bad_file_closes_the_game(self):
        bad = self.rep / "bad.raw"
        bad.write_bytes(b"not a replay" * 200)
        played = self.run_host("play", SAMGUK_REPLAY_DIR=str(self.rep), SAMGUK_REPLAY_PLAY=str(bad))
        self.assertIn("M C0 0 -", played)                                            # 메뉴를 띄우지 않고 닫는다
        self.assertNotIn("MENU shown", played)
        self.assertIn("not a replay file", self.log())

    def test_without_the_variable_nothing_is_touched(self):
        """통합런처가 띄운 게임이 아니면 아무것도 받지 않는다 (시험 프로그램은 받는 자리가 없으면 4 로 끝난다)."""
        base = {k: v for k, v in os.environ.items() if not k.startswith("SAMGUK_")}
        r = subprocess.run([str(self.host), "record", str(self.game)], env=base, capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 4)
        self.assertEqual(list(self.rep.iterdir()), [])


class ModuleTest(unittest.TestCase):
    def setUp(self):
        from arena_core.settings import Settings
        from arena_games.samguk import Samguk
        self.tmp = Path(tempfile.mkdtemp())
        self.game = self.tmp / "game"
        self.game.mkdir()
        (self.game / E.GAME_EXE).write_bytes(b"MZ game")
        patch = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "la")})
        patch.start()
        self.addCleanup(patch.stop)
        self.m = Samguk(Settings(), lambda: {"games": {"samguk": {"server_host": "", "server_ip": "112.159.73.235"}}})
        self.m.state["game_dir"] = str(self.game)
        patch = mock.patch.object(Samguk, "_install_info")                           # 이 PC 의 레지스트리는 건드리지 않는다
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(E, "QUICK_EXIT_SECONDS", 0)                        # 시험의 가짜 게임은 바로 끝난다
        patch.start()
        self.addCleanup(patch.stop)
        self.notes = []
        self.m._note = self.notes.append

    def start(self, launch, pid=4242):
        started = {}

        class Proc:
            returncode = 0

            def poll(self):
                return 0
        Proc.pid = pid

        def popen(args, cwd=None, env=None):
            started.update(args=args, cwd=cwd, env=env)
            return Proc()

        def fake_patch(source, dest, address, sync_log, s):
            started.update(address=address, flags=E.patch_flags(s))
            Path(dest).write_bytes(b"MZ patched")
            return "sync-safety-test"
        loader = self.tmp / "wsock32.dll"
        loader.write_bytes(b"MZ " + E.LOADER_MARK + b" 2")
        with mock.patch.object(E, "check_game", return_value=self.game / E.GAME_EXE), mock.patch.object(E, "patch", fake_patch), \
                mock.patch.object(E.subprocess, "Popen", popen), mock.patch.object(E, "game_running", return_value=[]), \
                mock.patch.object(E, "read_report", return_value=None), mock.patch.object(self.m, "_directplay_warning"), \
                mock.patch.object(self.m, "_maps_in_background"), mock.patch.object(self.m, "_music_registry"), \
                mock.patch.object(E, "work_area", return_value=(1920, 1040)), mock.patch.object(E, "relay_loader", return_value=loader):
            handle = launch(started)
            for t in __import__("threading").enumerate():
                if t.name == "samguk-watch":
                    t.join(10)
        return handle, started

    def test_game_is_recorded_and_collected(self):
        def launch(started):
            handle, _ = self.m.launch("play", "0")
            # 게임이 기록을 남긴 것처럼 (감시 스레드가 끝나기 전에)
            return handle
        (E.replay_dir() / "replay-20261225-100000.sgreplay.raw").write_bytes(raw_replay())      # 지난번에 정리하지 못한 것
        handle, started = self.start(launch)
        env = started["env"]
        self.assertEqual(Path(env["SAMGUK_REPLAY_DIR"].rstrip("\\/")), E.replay_dir())
        self.assertTrue(env["SAMGUK_REPLAY_DIR"].endswith(os.sep))
        self.assertEqual(env["SAMGUK_REPLAY_INFO"], "spin,latency,rally,timer,rice")
        self.assertNotIn("SAMGUK_REPLAY_PLAY", env)
        self.assertTrue((Path(started["args"][0]).parent / "wsock32.dll").is_file())
        rows = self.m.list_replays()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["map"], rows[0]["ok"]), ("Hwangsan", True))
        self.assertIn("홍길동 (신라), 김철수 (고구려)★", rows[0]["players"])
        self.assertIn("0분 36초", rows[0]["players"])
        key, text = self.m.replay_summary(rows[0]["path"])
        self.assertEqual(key["key"], "samguk|Hwangsan|김철수,홍길동|00001234")
        self.assertIn("난수 확인 150", text)
        self.assertEqual(self.m.replay_dirs(), [E.replay_dir()])

    def test_new_recording_is_announced(self):
        def launch(started):
            handle, _ = self.m.launch("play", "0")
            return handle
        real = self.m._after_game

        def after(handle):
            (E.replay_dir() / "replay-20261225-120000.sgreplay.raw").write_bytes(raw_replay())    # 게임이 쓴 기록
            real(handle)
        with mock.patch.object(self.m, "_after_game", after):
            self.start(launch)
        self.assertEqual(self.notes, ["경기 리플레이 1개를 저장했습니다 (▶ 리플레이)"])
        self.assertEqual(len(self.m.list_replays()), 1)

    def test_leftover_temp_save_is_removed(self):
        for folder, temp, mine in (("Save", "~arena.sav", "Quick.sav"), ("Mission", "~arena.SKM", "My map.skm")):
            (self.game / folder).mkdir()
            (self.game / folder / temp).write_bytes(b"x")
            (self.game / folder / mine).write_bytes(b"mine")
        self.assertIn('#define SAVE_NAME "~arena"', SOURCE)
        self.assertIn('SAVE_NAME ".SKM"', SOURCE)
        self.start(lambda started: self.m.launch("play", "0")[0])
        self.assertEqual([p.name for p in (self.game / "Save").iterdir()], ["Quick.sav"])
        self.assertEqual([p.name for p in (self.game / "Mission").iterdir()], ["My map.skm"])

    def test_recording_can_be_turned_off(self):
        self.m.state["replay_record"] = False
        _, started = self.start(lambda started: self.m.launch("play", "0")[0])
        self.assertNotIn("SAMGUK_REPLAY_DIR", started["env"])

    def test_play_uses_the_recorded_options(self):
        """재생은 기록할 때의 패치 옵션으로 띄운다 (지금 설정과 달라도), 서버·중계 없이."""
        path = E.replay_dir() / "replay-20261225-100000.sgreplay"
        path.write_bytes(gzip.compress(raw_replay(info="select36,observer")))
        self.m.state["replay_speed"] = 400
        (E.replay_dir() / "replay.log").write_text("2026-12-25 10:00:00 [777] play: start (x)\r\n"
                                                   "2026-12-25 10:00:09 [777] play: OUT OF SYNC at frame 4321 (x)\r\n", encoding="ascii")
        handle, started = self.start(lambda started: self.m.play_replay(path), pid=777)
        env = started["env"]
        self.assertEqual(started["flags"], "select36,observer")
        self.assertEqual(started["address"], "127.0.0.1")
        self.assertEqual(env["SAMGUK_REPLAY_SPEED"], "400")
        self.assertNotIn("SAMGUK_RELAY_SERVER", env)
        self.assertEqual(handle.replay, Path(env["SAMGUK_REPLAY_PLAY"]))
        self.assertFalse(Path(env["SAMGUK_REPLAY_PLAY"]).exists())                    # 풀어 놓은 파일은 게임이 끝나면 지운다
        self.assertEqual(len(self.notes), 1)
        self.assertIn("프레임 4321부터", self.notes[0])
        self.assertTrue(path.is_file())

    def test_play_refuses_bad_files_and_running_game(self):
        from arena_games.base import NotReady
        bad = E.replay_dir() / "bad.sgreplay"
        bad.write_bytes(b"nope")
        with mock.patch.object(E, "game_running", return_value=[]), self.assertRaises(NotReady):
            self.m.play_replay(bad)
        good = E.replay_dir() / "good.sgreplay"
        good.write_bytes(gzip.compress(raw_replay()))
        with mock.patch.object(E, "game_running", return_value=[1]), self.assertRaises(NotReady):
            self.m.play_replay(good)
        self.assertEqual(sorted(r["ok"] for r in self.m.list_replays()), [False, True])

    def test_report_has_the_replay_log(self):
        (E.replay_dir() / "replay.log").write_text("2026-12-25 10:00:00 [1] record: start\r\n", encoding="ascii")
        with mock.patch("arena_games.mmyth_engine.directplay_report", return_value="-"):
            section = next(s for s in self.m.report_sections() if s["name"].startswith("삼국통일 리플레이 기록"))
        self.assertIn("경기 자동 기록: 켬", section["text"])
        self.assertIn("record: start", section["text"])

    def test_loader_missing_only_matters_for_the_relay(self):
        runtime = self.tmp / "rt"
        runtime.mkdir()
        (runtime / "wsock32.dll").write_bytes(b"old")
        with mock.patch.object(E, "relay_loader", return_value=self.tmp / "none.dll"):
            self.assertFalse(E.install_loader(runtime, False))                        # 리플레이 없이 실행
            self.assertFalse((runtime / "wsock32.dll").exists())
            with self.assertRaises(E.SamgukError):
                E.install_loader(runtime, True)


if __name__ == "__main__":
    unittest.main()
