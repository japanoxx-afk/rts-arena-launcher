"""천년의신화 엔진: 복사본 무수정, C# 이식 계약(원본이 바뀌면 실패), 실행 파일 준비, 리플레이 파일, 엔진 불러오기."""
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import sync_mmyth  # noqa: E402
from arena_games import MODULES, NotReady, mmyth  # noqa: E402
from arena_games import mmyth_engine as E  # noqa: E402

CORE = ROOT / "arena_games" / "mmyth_core"
SRC = {p.name: p.read_text(encoding="utf-8-sig") for p in (CORE / "src").glob("*.cs")}
GAME_EXE = os.environ.get("MMYTH_GAME_EXE", "")         # 원본 V1.070KR MMyth.exe 가 있으면 레시피를 실제로 적용해 본다


class CopyTest(unittest.TestCase):
    def test_copy_is_unmodified(self):
        info = json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
        self.assertTrue(info["commit"] and info["launcher_version"])
        for rel, digest in info["files"].items():
            self.assertEqual(hashlib.sha256((CORE / rel).read_bytes()).hexdigest(), digest, f"{rel} 가 바뀜 — 복사본은 고치지 않는다")

    def test_port_matches_the_copied_csharp(self):
        """원본 C# 이 바뀌면 여기서 실패한다 → mmyth_engine.py·mmyth.py 를 맞춘 뒤 `python tools/sync_mmyth.py --mark-ported`."""
        self.assertEqual(sync_mmyth.stale_ports(), [])

    def test_relay_source_is_the_same_as_ours(self):
        """엔진에 들어가는 native/mmp2p.c = 이 저장소 arena_games/mmyth_p2p/mmp2p.c (머리말 한 줄만 다름)."""
        theirs = (CORE / "native" / "mmp2p.c").read_text(encoding="utf-8").split("\n", 1)[1]
        self.assertEqual(theirs, (ROOT / "arena_games" / "mmyth_p2p" / "mmp2p.c").read_text(encoding="utf-8"))


class ContractTest(unittest.TestCase):
    """이식한 값이 원본 C#·빌드 스크립트와 같은지 원본 글에서 직접 확인한다."""

    def test_recipes_are_the_resources_of_the_original_build(self):
        build = (CORE / "scripts" / "build.ps1").read_text(encoding="utf-8-sig")
        found = dict((name, file) for file, name in re.findall(r'/resource:"\$root\\compat\\([\w.\-]+\.json),(Myth\.\w+)"', build))
        self.assertEqual(E.RECIPES, found)
        for file in E.RECIPES.values():
            self.assertTrue((E.COMPAT / file).is_file(), file)
        self.assertIn(r'third-party\ddraw.dll,Myth.DDraw', build)

    def test_recipe_choice(self):
        core = SRC["Core.cs"]
        for _, digest, name in E.LEGACY:
            self.assertIn(f'replayPatchHash=="{digest}"', core)
            self.assertIn(f'"{name}"', core)
            self.assertEqual(E.recipe(name)["OutputSHA256"], digest)        # 그 리플레이를 기록한 실행 파일이 그대로 나온다
        self.assertEqual(len(re.findall(r'replayPatchHash=="', core)), len(E.LEGACY))
        self.assertEqual([E.recipe_name(m) for m in range(5)],
                         ["Myth.PortableRecipe", "Myth.PortableRecipe", "Myth.HDRecipe", "Myth.WideRecipe", "Myth.SvgaRecipe"])
        self.assertEqual(E.recipe_name(3, E.LEGACY[0][1]), "Myth.LegacyWide060")
        self.assertEqual(E.recipe_name(2, E.LEGACY[0][1]), "Myth.HDRecipe")       # 다른 모드의 해시는 무시
        self.assertEqual([E.target_name(m) for m in range(5)],
                         ["MMyth.Portable.exe", "MMyth.Portable.exe", "MMyth.HD.exe", "MMyth.Wide.exe", "MMyth.SVGA.exe"])
        for name in {E.target_name(m) for m in range(5)}:
            self.assertIn(f'"{name}"', core)
        sources = {E.recipe(n)["SourceSHA256"] for n in E.RECIPES}
        self.assertEqual(len(sources), 1)
        self.assertTrue(sources.pop().startswith(E.GAME_HASH))

    def test_modes_and_settings(self):
        launcher = SRC["Launcher.cs"]
        order = [int(x) for x in re.search(r"ModeOrder=\{([\d,]+)\}", launcher).group(1).split(",")]
        labels = re.findall(r'"([^"]+)"', re.search(r"mode\.Items\.AddRange\(new object\[\]\{(.+?)\}\);", launcher).group(1))
        self.assertEqual(E.MODES, list(zip(order, labels)))
        core = SRC["Core.cs"]
        self.assertIn(f"public int Mode={E.DEFAULT_MODE};", core)
        self.assertIn(f'OnlineHost="{E.ONLINE_HOST}",OnlineFallbackIp="{E.ONLINE_FALLBACK_IP}"', core)
        self.assertIn(f"OnlinePort={E.ONLINE_PORT},RelayPort={E.RELAY_PORT}", core)
        # 원본 화면의 설정은 모두 톱니 메뉴에 있다
        labels = " ".join(o["label"] for o in module().options())
        for text in ("전체 화면", "화면 꽉 채우기", "영웅 초상화 표시", "마우스를 게임 창 안에 가두기", "경기 리플레이 기록",
                     "전장 배경음악 음량", "단축키 설정", "원래 그래픽 복원"):
            self.assertIn(text, launcher)
            self.assertIn(text, labels)

    def test_ddraw_ini_is_the_original_text(self):
        core = SRC["Core.cs"]
        for mode, size in ((0, (640, 480)), (1, (1024, 768)), (2, (1024, 768)), (3, (1280, 720)), (4, (800, 600))):
            ini = E.ddraw_ini(mode, False, False, False)
            self.assertIn(f"width={size[0]}\r\nheight={size[1]}\r\n", ini)
        keys = re.findall(r"\\r\\n(\w+)=", core[core.index('"[ddraw]'):core.index("System.Text.Encoding.ASCII);", core.index('"[ddraw]'))])
        ini = E.ddraw_ini(3, True, True, True)
        self.assertEqual([ln.split("=")[0] for ln in ini.split("\r\n")[1:-1]], keys)
        self.assertIn("fullscreen=true\r\nmaintas=false\r\n", ini)
        self.assertTrue(ini.endswith("singlecpu=true\r\n"))
        for fixed in ("windowed=true", "boxing=false", "adjmouse=true", "renderer=auto", "maxfps=60", "vsync=false"):
            self.assertIn(fixed, core)
            self.assertIn(fixed, ini)

    def test_engine_gets_every_setting_it_reads(self):
        """엔진(C++)이 읽는 환경 변수 = 통합런처가 넘기는 것. 원본 런처가 넘기는 것도 빠짐없이."""
        native = "".join(p.read_text(encoding="utf-8", errors="replace") for p in (CORE / "native").iterdir()
                         if p.suffix in (".cpp", ".h"))
        reads = set(re.findall(r'GetEnvironmentVariable[AW]\(L?"(MYTH_\w+)"', native))
        sets = set(re.findall(r'EnvironmentVariables\["(MYTH_\w+)"\]', SRC["ReplayProcess.cs"]))
        env = E.game_env("S", "record", "E.dll", {}, {"host": "h", "ip": "1.2.3.4", "port": 6114, "relay_port": 6116})
        ours = {k for k in env if k.startswith("MYTH_")}
        self.assertEqual(sets, reads)
        self.assertEqual(ours, reads | {"MYTH_ENGINE"})
        self.assertEqual((env["MYTH_HQNET_HOST"], env["MYTH_HQNET_IP"], env["MYTH_HQNET_PORT"], env["MYTH_RELAY_SERVER"],
                          env["MYTH_RELAY_PORT"]), ("h", "1.2.3.4", "6114", "h", "6116"))
        self.assertEqual((env["MYTH_HERO_BAR"], env["MYTH_CLIP_CURSOR"], env["MYTH_KEYMAP"]), ("1", "1", ""))
        play = E.game_env("S", "play", "E.dll", {"hero_bar": False, "clip_cursor": False, "keys": "31=51"},
                          {"host": "h", "ip": "1.2.3.4", "port": 1, "relay_port": 2})
        self.assertNotIn("MYTH_HQNET_HOST", play)                  # 재생 때는 인터넷 대전 설정을 넘기지 않는다 (원본 !playback)
        self.assertNotIn("MYTH_RELAY_SERVER", play)
        self.assertEqual((play["MYTH_REPLAY_MODE"], play["MYTH_HERO_BAR"], play["MYTH_CLIP_CURSOR"], play["MYTH_KEYMAP"]),
                         ("play", "0", "0", "31:00,51:31"))
        off = E.game_env("S", "hud", "E.dll", {}, None)
        self.assertNotIn("MYTH_HQNET_HOST", off)
        with mock.patch.dict(os.environ, {"MYTH_HQNET_HOST": "stale"}):
            self.assertNotIn("MYTH_HQNET_HOST", E.game_env("S", "hud", "E.dll", {}, None))

    def test_engine_is_built_like_the_original(self):
        import build_mmyth_engine
        line = build_mmyth_engine.cl_line()
        for part in ("/LD", "/MT", "/DMMP2P_EMBEDDED", r"native\replay.cpp", r"native\mmp2p.c", "ws2_32.lib",
                     r"/Fe:dist\native\MythReplay.dll"):
            self.assertIn(part, line)
        self.assertNotIn("%", line)

    def test_replay_file_constants(self):
        archive = SRC["ReplayArchive.cs"]
        self.assertIn('"MYTHPK01"', archive)
        self.assertIn('"MYTHRP01"', archive)
        self.assertIn("const int StateSize=0xc034c,AfterState=0x13c+0x168,UnitSize=0x904,PlayerSize=0x33d4,"
                      "PlayersAt=0xb137bc-0xa6e9a8;", archive)
        self.assertIn("Limit=128*1024*1024", archive)
        fields = re.search(r"class ReplayInfo \{(.+?)\n \}", archive, re.S).group(1)
        names = set(re.findall(r"\b([A-Z]\w+)(?==|,|;)", fields)) - {"Older"}
        self.assertEqual(names, set(E.INFO_FIELDS))
        for text in ("status.txt", "control.txt", "identity.json", "commands.partial", "initial.dat", "names.bin",
                     "timing.txt", "commands.bin"):
            self.assertIn(text, SRC["Replays.cs"] + archive)

    def test_hotkeys(self):
        hot = SRC["Hotkeys.cs"]
        for name, key in E.hotkey_functions():
            self.assertIn(key, E.KEYS, name)
        self.assertEqual(len(E.hotkey_functions()), 10 + 8 + 3 + 26)
        self.assertIn("쉬는 일꾼 전체 선택", hot)
        self.assertEqual(len(E.KEYS), 26 + 10 + 12 + 10 + 20)
        self.assertEqual([E.key_name(k) for k in (0x41, 0x35, 0x70, 0x7b, 0x60, 0x09, 0xc0, 0xdc)],
                         ["A", "5", "F1", "F12", "숫자패드 0", "Tab", "`", "\\"])
        self.assertEqual(E.parse_hotkeys(""), [])
        self.assertEqual(E.parse_hotkeys("31=51, be=41,42=42"), [(0x31, 0x51), (0xbe, 0x41)])
        self.assertEqual(E.format_hotkeys([(0x31, 0x51), (0x42, 0x42)]), "31=51")
        self.assertEqual(E.engine_keymap("31=51,51=31"), "31:51,51:31")      # 서로 바꾸기
        self.assertEqual(E.engine_keymap("31=51"), "31:00,51:31")            # 원래 키는 꺼진다
        for bad in ("31", "31=ZZ", "31=1B", "31=51,31=52", "31=51,32=51"):
            with self.assertRaises(E.MythError, msg=bad):
                E.parse_hotkeys(bad)


def module(state=None, catalog=None):
    settings = mock.Mock()
    store = state if state is not None else {}
    settings.game.return_value = store
    return mmyth.Millennium(settings, lambda: {"games": {"mmyth": catalog or {}}, "site_url": "https://example.test"})


class Home:
    """%LOCALAPPDATA% 를 임시 폴더로."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "local")})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


def recipe_for(source: bytes, edits=((2, b"\x90\x90"),), append=b"\xAA\xBB") -> dict:
    out = bytearray(source)
    listed = []
    for at, after in edits:
        listed.append({"Offset": at, "Before": bytes(out[at:at + len(after)]).hex(), "After": after.hex(), "Note": f"edit {at}"})
        out[at:at + len(after)] = after
    out += append
    return {"SourceSHA256": E.sha(source), "OutputSHA256": E.sha(bytes(out)), "Edits": listed, "AppendHex": append.hex()}


class PrepareTest(Home, unittest.TestCase):
    def game(self):
        d = self.tmp / "game"
        (d / "tile").mkdir(parents=True)
        (d / "MMyth.exe").write_bytes(b"MZ" + bytes(range(200)))
        return d

    def test_patch_checks_every_byte(self):
        source = b"MZ" + bytes(range(200))
        r = recipe_for(source)
        out = E.patch(source, r)
        self.assertEqual(out[:6], b"MZ\x90\x90\x02\x03")
        self.assertTrue(out.endswith(b"\xAA\xBB"))
        with self.assertRaisesRegex(E.MythError, "V1.070KR"):
            E.patch(source + b"x", r)
        with self.assertRaisesRegex(E.MythError, "edit 2"):
            E.patch(source, {**r, "Edits": [{**r["Edits"][0], "Before": "ffff"}]})
        with self.assertRaisesRegex(E.MythError, "결과"):
            E.patch(source, {**r, "OutputSHA256": "0" * 64})

    def test_prepare_writes_exe_and_graphics_and_restore_undoes(self):
        d = self.game()
        (d / "ddraw.ini").write_text("mine")
        r = recipe_for((d / "MMyth.exe").read_bytes())
        with mock.patch.object(E, "recipe", return_value=r) as rec:
            exe = E.prepare(d, 3, True, None, True)
            rec.assert_called_with("Myth.WideRecipe")
            self.assertEqual(E.prepare(d, 0, False).name, "MMyth.Portable.exe")
        self.assertEqual((exe.name, E.file_hash(exe)), ("MMyth.Wide.exe", r["OutputSHA256"]))
        self.assertEqual((d / "ddraw.dll").read_bytes(), (CORE / "third-party" / "ddraw.dll").read_bytes())
        self.assertIn(b"width=640", (d / "ddraw.ini").read_bytes())
        self.assertEqual((d / "ddraw.ini.1000year-original").read_text(), "mine")       # 처음 것만 보관
        self.assertTrue((d / "ddraw.dll.1000year-absent").exists())
        self.assertEqual((d / "ddraw.dll.1000year-managed").read_text(), E.file_hash(d / "ddraw.dll"))
        self.assertFalse(list(d.glob("*.partial")))
        E.restore_graphics(d)
        self.assertEqual((d / "ddraw.ini").read_text(), "mine")
        self.assertFalse((d / "ddraw.dll").exists())
        with self.assertRaisesRegex(E.MythError, "해상도"):
            E.prepare(d, 5, False)
        with self.assertRaisesRegex(E.MythError, "tile"):
            E.prepare(self.tmp, 3, False)

    def test_editor_is_made_once(self):
        d = self.game()
        r = recipe_for((d / "MMyth.exe").read_bytes(), append=b"")
        with mock.patch.object(E, "recipe", return_value=r):
            exe = E.prepare_editor(d)
            stamp = exe.stat().st_mtime_ns
            self.assertEqual(E.prepare_editor(d).stat().st_mtime_ns, stamp)
        self.assertEqual((exe.name, E.file_hash(exe)), ("MapEditor.exe", r["OutputSHA256"]))

    def test_hud_layout_keeps_the_original_panel_file(self):
        """HUD 세로 가운데·막대 테두리 맨 아래 가운데는 실행 파일 안에서만 (배경 파일 fnt\\pannel.spr 는 그대로)."""
        self.assertNotIn("pannel", SRC["Core.cs"])
        for name in ("HD", "Wide", "Svga"):
            self.assertNotIn(b"pannel".hex(), json.dumps(E.recipe(f"Myth.{name}Recipe")))
            self.assertNotEqual(E.recipe(f"Myth.{name}Recipe")["OutputSHA256"], E.recipe(f"Myth.Legacy{name}075")["OutputSHA256"])

    @unittest.skipUnless(GAME_EXE and Path(GAME_EXE).is_file(), "MMYTH_GAME_EXE = 원본 V1.070KR MMyth.exe")
    def test_real_recipes_on_the_real_game(self):
        source = Path(GAME_EXE).read_bytes()
        for name in E.RECIPES:
            r = E.recipe(name)
            self.assertEqual(E.sha(E.patch(source, r)), r["OutputSHA256"], name)

    def test_engine_drops_the_ping_floor_of_the_command_delay(self):
        """엔진(online.h)이 명령 지연의 100 ms 바닥을 없앤다 — 원본 바이트를 확인하고 4858B2 의 값만 0 으로 (2026-12-06)."""
        text = (E.CORE / "native" / "online.h").read_text(encoding="utf-8")
        self.assertIn('memcmp((void*)0x4858b1,"\\xba\\x64\\x00\\x00\\x00",5)', text)
        self.assertIn("patch(0x4858b2,&none,4)", text)
        self.assertRegex(text, r"void installOnline\(\)\{[^}]*onlineTurnDelay\(\);")

    def test_engine_scoreboard_after_leaving_and_hero_layer(self):
        """나가기로 끝낸 인터넷 대전도 스코어보드(0x1C)를 거치고, 장수 초상화 막대는 장수 등장 알림 아래에 그린다 (2026-12-09)."""
        online = (E.CORE / "native" / "online.h").read_text(encoding="utf-8")
        self.assertIn("memcmp((void*)0x472f20,", online)
        self.assertIn("patch(0x472f33,code,sizeof(code))", online)
        self.assertRegex(online, r"void installOnline\(\)\{[^}]*onlineScoreboard\(\);")
        replay = (E.CORE / "native" / "replay.cpp").read_text(encoding="utf-8")
        self.assertIn("patch(0x46c1a1,call,5)", replay)       # 2026-12-15: 채팅 글(466520)보다도 먼저 = 맨 아래
        hud = replay[replay.index("uint32_t __cdecl observerHud()"):]
        hud = hud[:hud.index("return result;}")]
        self.assertNotIn("drawHeroes()", hud)
        self.assertIn("restoreHeroes()", hud)

    def test_engine_menu_fixes(self):
        """승리·패배 배너를 화면 가운데에, 새로운 이야기 지도는 한 번 누르면 한 장(640)씩 (2026-12-15)."""
        replay = (E.CORE / "native" / "replay.cpp").read_text(encoding="utf-8")
        self.assertIn('#include "menu_fixes.h"', replay)
        self.assertIn(" installMenuFixes();", replay)
        fixes = (E.CORE / "native" / "menu_fixes.h").read_text(encoding="utf-8")
        for site in ("patch(0x4487ec,a,5)", "patch(0x44881f,b,5)", "patch(0x41b6e9,c,5)", "const int kPage=640;"):
            self.assertIn(site, fixes)

    def test_engine_shows_every_players_production_in_replay(self):
        """리플레이에서 다른 플레이어·컴퓨터 건물의 생산·연구 진행도 보인다 (2026-12-29)."""
        replay = (E.CORE / "native" / "replay.cpp").read_text(encoding="utf-8")
        for site in ("patch(0x407d6c,nop6,6)", "patch(0x40836c,nop6,6)", "patch(0x407b01,nop6,6)"):
            self.assertIn(site, replay)
        block = replay[replay.index("// Selected-unit panel."):replay.index("patch(0x407b01,nop6,6)")]
        self.assertIn(" if(playback){", block)                    # 실제 경기에는 적용하지 않는다

    def test_engine_team_colors(self):
        """대기실의 색 점을 눌러 플레이어 색을 고른다 — 방장이 표를 핑(0x108)에 실어 모두에게 (2026-12-24)."""
        replay = (E.CORE / "native" / "replay.cpp").read_text(encoding="utf-8")
        self.assertIn('#include "team_colors.h"', replay)
        self.assertIn(" if(!playback)installTeamColors();", replay)
        self.assertIn(" teamcolor::tick();", replay)
        colors = (E.CORE / "native" / "team_colors.h").read_text(encoding="utf-8")
        for needle in ("{0x43b8ee,(void*)roomBackground}", "{0x472430,(void*)roomEnter}", "{0x472440,(void*)roomStep}",
                       "{0x4b5109,(void*)onMessage}", "{0x48695e,(void*)onMessage}",
                       "kRamp[8]={237,234,219,222,225,228,231,216}", 'kMagic=0x314c434d',
                       "Message m{0x108,mem<uint32_t>(0xb60cf8),4,"):
            self.assertIn(needle, colors)
        # 모르는 종류의 글은 옛 게임에서 오류 창이 뜬다 → 새 종류를 만들지 않고, 요청은 방장에게만 보낸다
        self.assertNotIn("0x486870", colors)
        self.assertIn("else if(hostKnows&&hostId)send(hostId,1,2,row,color);", colors)

    @unittest.skipUnless(GAME_EXE and Path(GAME_EXE).is_file(), "MMYTH_GAME_EXE = 원본 V1.070KR MMyth.exe")
    def test_team_color_tables_on_the_real_game(self):
        """실제 게임: 자리별 색 변환표는 237~239 만 다르고, 엔진이 감싸는 호출 5곳·미니맵 색 8개가 그 자리에 있다."""
        import pefile
        pe = pefile.PE(GAME_EXE, fast_load=True)
        data = lambda a, n: pe.get_data(a - 0x400000, n)  # noqa: E731
        ramps = [237, 234, 219, 222, 225, 228, 231, 216]
        for slot in range(8):
            table = data(0x4D893C + slot * 256, 256)
            self.assertEqual([k for k in range(256) if table[k] != k], [] if slot == 0 else [237, 238, 239])
            self.assertEqual(list(table[237:240]), [ramps[slot] + k for k in range(3)])
        for site, target in ((0x43B8EE, 0x4B0D30), (0x472430, 0x43B280), (0x472440, 0x43B6A0), (0x4B5109, 0x487CD0), (0x48695E, 0x487CD0)):
            code = data(site, 5)
            self.assertEqual((code[0], site + 5 + int.from_bytes(code[1:], "little", signed=True)), (0xE8, target), hex(site))
        self.assertEqual([data(0x4172E7 + 5 * i, 5)[4] for i in range(8)], [0xEF, 0xEB, 0x87, 0xE0, 0xE3, 0xE6, 0xE9, 0xFB])

    @unittest.skipUnless(GAME_EXE and Path(GAME_EXE).is_file(), "MMYTH_GAME_EXE = 원본 V1.070KR MMyth.exe")
    def test_command_delay_on_the_real_game(self):
        """실제 게임 코드(4858B0 → 486580)를 Unicorn 으로 돌려 핑별 지연(턴 수)을 본다: 100 ms 미만 5턴 → 4턴, 그 위는 같음."""
        try:
            import pefile
            from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
            from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_ECX, UC_X86_REG_ESP
        except ImportError:
            self.skipTest("pefile·unicorn 없음")
        pe = pefile.PE(GAME_EXE)
        base, image = pe.OPTIONAL_HEADER.ImageBase, bytes(pe.get_memory_mapped_image())

        def turns(ping, patched):
            mu = Uc(UC_ARCH_X86, UC_MODE_32)
            mu.mem_map(base, 0x1000000)
            mu.mem_write(base, image)
            if patched:
                mu.mem_write(0x4858b2, struct.pack("<I", 0))
            obj, stack = 0x79c518, 0x3000000
            mu.mem_map(stack, 0x10000)
            for i in range(8):
                mu.mem_write(obj + 0x98 + 4 * i, struct.pack("<I", int(i == 0)))       # 자리에 사람이 있는지
                mu.mem_write(obj + 0x4a30 + 4 * i, struct.pack("<I", ping if i == 0 else 0))
            ret, sp = stack + 0x100, stack + 0x8000
            mu.mem_write(ret, b"\xf4")
            mu.mem_write(sp, struct.pack("<I", ret))
            mu.reg_write(UC_X86_REG_ESP, sp)
            mu.reg_write(UC_X86_REG_ECX, obj)
            mu.emu_start(0x4858b0, ret)
            ms = mu.reg_read(UC_X86_REG_EAX)
            mu.mem_write(sp, struct.pack("<II", ret, ms))
            mu.reg_write(UC_X86_REG_ESP, sp)
            mu.emu_start(0x486580, ret)
            return ms, struct.unpack("<I", mu.mem_read(0x7a0f40, 4))[0]

        self.assertEqual(image[0x4858b1 - base:0x4858b6 - base], b"\xba\x64\x00\x00\x00")
        for ping in (10, 40, 99):
            self.assertEqual((turns(ping, False), turns(ping, True)), ((200, 5), (100, 4)), ping)
        for ping, expected in ((100, (200, 5)), (199, (200, 5)), (250, (300, 7))):
            self.assertEqual((turns(ping, False), turns(ping, True)), (expected, expected), ping)

    @unittest.skipUnless(GAME_EXE and Path(GAME_EXE).is_file(), "MMYTH_GAME_EXE = 원본 V1.070KR MMyth.exe")
    def test_hold_position_key_on_the_real_game(self):
        """엔진(button_keys.h)과 같은 자리를 바꿔 실제 단추 표 채우기(420AC0)를 돌리면 사수(22번)만 O → H (2026-12-06)."""
        try:
            import pefile
            from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
            from unicorn.x86_const import UC_X86_REG_ESP
        except ImportError:
            self.skipTest("pefile·unicorn 없음")
        text = (E.CORE / "native" / "button_keys.h").read_text(encoding="utf-8")
        self.assertIn("{22,'O','H'}", text)
        pe = pefile.PE(GAME_EXE)
        base, image = pe.OPTIONAL_HEADER.ImageBase, bytearray(pe.get_memory_mapped_image())

        def table(img):
            mu = Uc(UC_ARCH_X86, UC_MODE_32)
            mu.mem_map(base, 0x1000000)
            mu.mem_write(base, bytes(img))
            mu.mem_map(0x3000000, 0x10000)
            mu.mem_write(0x3000100, b"\xf4")
            mu.mem_write(0x3008000, struct.pack("<I", 0x3000100))
            mu.reg_write(UC_X86_REG_ESP, 0x3008000)
            mu.emu_start(0x420AC0, 0x3000100)
            return bytes(mu.mem_read(0x7A12C0, 160 * 16))

        before = table(image)
        self.assertEqual(before[22 * 16 + 6:22 * 16 + 8], b"Oo")
        at = image.index(b"\xb9" + struct.pack("<I", 0x7A12C0 + 22 * 16), 0x20AC0, 0x21400)
        p = next(p for p in range(at - 4, at - 25, -1) if image[p:p + 4] == b"\x6aO\x6aO".replace(b"O", b"o", 1))
        image[p:p + 4] = b"\x6ah\x6aH"
        after = table(image)
        self.assertEqual([i for i in range(len(before)) if before[i] != after[i]], [22 * 16 + 6, 22 * 16 + 7])
        self.assertEqual(after[22 * 16 + 6:22 * 16 + 8], b"Hh")

    def test_game_running_looks_at_the_folder_and_skips_the_launcher(self):
        d = str(self.tmp / "game")
        listing = [(1, "MMyth.Wide.exe"), (2, "MMyth_launcher_0.7.5.exe"), (3, "notepad.exe"), (4, "mmyth.exe")]
        paths = {1: os.path.join(d, "MMyth.Wide.exe"), 2: os.path.join(d, "MMyth_launcher_0.7.5.exe"),
                 4: os.path.join(str(self.tmp / "other"), "mmyth.exe")}
        self.assertTrue(E.game_running(d, lambda: listing, paths.get))
        self.assertFalse(E.game_running(d, lambda: listing[1:], paths.get))
        self.assertFalse(E.game_running(d, lambda: listing, lambda pid: ""))      # 경로를 못 읽으면 원본처럼 아님

    def test_loader_keeps_an_existing_wsock32(self):
        d = self.game()
        ours = self.tmp / "ours.dll"
        ours.write_bytes(b"MZ..." + E.LOADER_MARK + b" 1")
        with mock.patch.object(E, "loader_path", return_value=ours):
            (d / "wsock32.dll").write_bytes(b"ipxwrapper")
            E.install_loader(d)
            self.assertEqual((d / "wsock32_org.dll").read_bytes(), b"ipxwrapper")
            self.assertTrue(E.is_loader((d / "wsock32.dll").read_bytes()))
            ours.write_bytes(b"MZ..." + E.LOADER_MARK + b" 2")                   # 통합런처 업데이트로 새 DLL
            E.install_loader(d)
            self.assertEqual((d / "wsock32.dll").read_bytes(), ours.read_bytes())
            self.assertEqual((d / "wsock32_org.dll").read_bytes(), b"ipxwrapper")  # 우리 것을 원본 자리로 옮기지 않는다
            E.remove_loader(d)
            self.assertEqual((d / "wsock32.dll").read_bytes(), b"ipxwrapper")
            self.assertFalse((d / "wsock32_org.dll").exists())
            (d / "wsock32.dll").unlink()
            E.install_loader(d)
            E.remove_loader(d)
            self.assertFalse((d / "wsock32.dll").exists())
        with mock.patch.object(E, "loader_path", return_value=self.tmp / "none.dll"):
            with self.assertRaises(E.MythError):
                E.install_loader(d)


def frame(tick, after, commands=()):
    out = struct.pack("<11I", 1, tick, 0, 5, 0, after, 0, 5, 0, 0, len(commands))
    for player, command, units in commands:
        body = bytearray(104)
        struct.pack_into("<H", body, 0, command)
        struct.pack_into("<H", body, 12, player)
        struct.pack_into("<H", body, 20, len(units))
        for j, unit in enumerate(units):
            struct.pack_into("<H", body, 22 + 4 * j, unit)
        out += struct.pack("<I", player) + bytes(body)
    return out


def commands_blob(frames=None):
    frames = frames or [frame(10, 11, [(0, 7, [1, 2])]), frame(11, 11), frame(11, 12, [(1, 363, []), (0, 1, [1199])])]
    return b"MYTHRP01" + b"".join(frames) + struct.pack("<I", 0xFFFFFFFF)


def save_blob(units=((23, 0), (60, 0), (21, 1), (99, 3)), players=((1, 0), (4, 1), (0, 0), (2, 1), (5, 0), (6, 0), (0, 0), (0, 0)),
              name="[N2] 아리수", size=(120, 96)):
    """V1.070KR 세이브 모양: +46 맵 블록, 끝에서부터 유닛 기록·13C+168·상태 블록(C034C)."""
    head = bytearray(0x46 + 0xb0 + 0x200)
    text = name.encode("cp949")
    head[0x46 + 8:0x46 + 8 + len(text)] = text
    struct.pack_into("<hh", head, 0x46 + 0x8c, *size)
    state = bytearray(E.STATE_SIZE)
    for i, (nation, computer) in enumerate(players):
        at = E.PLAYERS_AT + i * E.PLAYER_SIZE
        state[at:at + 4] = bytes([nation, i, computer, 1 << i])
    records = b""
    for kind, owner in units:
        record = bytearray(E.UNIT_SIZE)
        record[0x75], record[0x76] = kind, owner
        records += bytes(record)
    return bytes(head) + bytes(state) + bytes(E.AFTER_STATE) + records


class ArchiveTest(Home, unittest.TestCase):
    def session(self, names=None):
        s = E.new_session()
        (s / "initial.dat").write_bytes(save_blob())
        (s / "commands.partial").write_bytes(commands_blob())
        (s / "timing.txt").write_text("50")
        (s / "status.txt").write_text("COMPLETE")
        if names:
            (s / "names.bin").write_bytes(E.encode_names(names))
        info = {"Format": 1, "Rules": 1, "Mode": 3, "TickMilliseconds": 60, "GameSHA256": "a" * 64, "PatchSHA256": "b" * 64,
                "EngineSHA256": "c" * 64, "RecordedAt": "2026-12-04T15:04:57.7119915Z"}
        (s / "identity.json").write_text(json.dumps(info))
        return s

    def test_inspect_commands(self):
        self.assertEqual(E.inspect_commands(commands_blob()), {"Frames": 3, "FirstTick": 10, "LastTick": 12, "Players": [0, 1]})
        good = commands_blob()
        for bad, why in ((good[:-4], "끝 표시 없음"), (good + b"x", "남는 바이트"), (b"MYTHRP02" + good[8:], "머리"),
                         (commands_blob([frame(10, 12)]), "틱을 건너뜀"), (commands_blob([frame(10, 11), frame(10, 11)]), "틱 순서"),
                         (commands_blob([frame(1, 1, [(8, 1, [])])]), "플레이어 번호"),
                         (commands_blob([frame(1, 1, [(0, 364, [])])]), "명령 번호"),
                         (commands_blob([frame(1, 1, [(0, 1, [0])])]), "유닛 번호"),
                         (commands_blob([frame(1, 1, [(0, 1, [1] * 21)])]), "선택 수"),
                         (commands_blob([frame(1, 1, [(0, 1, [])] * 51)]), "한 프레임 명령 수"),
                         (b"MYTHRP01" + struct.pack("<I", 0xFFFFFFFF), "프레임 없음"),
                         (commands_blob()[:60] + struct.pack("<I", 0xFFFFFFFF), "잘린 프레임")):
            with self.assertRaises(E.MythError, msg=why):
                E.inspect_commands(bad)

    def test_describe_reads_map_players_and_nations(self):
        d = E.describe(save_blob(), ["길동", "", "", "", "", "", "", ""])
        self.assertEqual((d["Map"], d["Width"], d["Height"]), ("[N2] 아리수", 120, 96))
        self.assertEqual([(p["Slot"], p["Human"], p["Nation"], p["Name"]) for p in d["Players"]],
                         [(0, True, "고구려", "길동"), (1, False, "고려", ""), (3, False, "백제", "")])   # 4 = 고려 (랜덤 아님), 5·6 은 뺌
        self.assertEqual([E._nation(c, 23) for c in (1, 2, 3, 4, 0, 5)], ["고구려", "백제", "신라", "고려", "고구려", "고구려"])
        self.assertIn('if(code==4)return "고려";', (E.CORE / "src" / "ReplayArchive.cs").read_text(encoding="utf-8-sig"))
        self.assertEqual([E.player_label(p) for p in d["Players"]], ["길동", "컴퓨터", "컴퓨터"])
        self.assertEqual(E.describe(save_blob(units=()), None)["Players"][1]["Nation"], "고려")          # 시작 유닛이 없어도 코드로
        self.assertIsNone(E.describe(b"short", None))
        self.assertIsNone(E.describe(save_blob(size=(0, 5)), None))
        broken = bytearray(save_blob())
        broken[0x46 + 0xb0 + 0x200 + E.PLAYERS_AT + 1] = 9                       # 모르는 세이브 모양 → 맵만
        self.assertEqual(E.describe(bytes(broken), None)["Players"], [])

    def test_names_table(self):
        names = ["홍길동", "abc", "", "", "", "", "", "가나다라마바사"]
        table = E.encode_names(names)
        self.assertEqual((len(table), E.decode_names(table)), (120, names))
        self.assertIsNone(E.encode_names(["가" * 8] + [""] * 7))                  # 14바이트 넘음
        self.assertIsNone(E.encode_names(["a"]))
        self.assertIsNone(E.decode_names(b"x"))

    def test_publish_read_stage_and_recover(self):
        s = self.session(["길동", "철수", "", "", "", "", "", ""])
        self.assertEqual(E.recover(), [E.library() / f"{E.parse_time('2026-12-04T15:04:57.7119915Z'):%Y%m%d-%H%M%S}-{s.name}.mythreplay"])
        self.assertEqual(E.recover(), [])                                       # 한 번 넣은 기록은 다시 안 만듦
        target = E.publish(s)                                                   # 직접 다시 하면 같은 파일
        info, details = E.read(target)
        self.assertEqual((info["Frames"], info["FirstTick"], info["LastTick"], info["Players"], info["TickMilliseconds"]),
                         (3, 10, 12, [0, 1], 50))
        self.assertEqual(info["PlayerNames"][:2], ["길동", "철수"])
        self.assertEqual(details["Players"][0]["Name"], "길동")
        self.assertEqual(E.play_seconds({**info, "LastTick": 41245, "FirstTick": 0}), 2062)
        raw = target.read_bytes()                                               # 원본 런처가 읽는 모양: 머리 + 길이 붙은 세 덩어리
        (n,) = struct.unpack_from("<i", raw, 8)
        self.assertEqual((raw[:8], set(json.loads(raw[12:12 + n])) == set(E.INFO_FIELDS)), (b"MYTHPK01", True))
        stage = self.tmp / "stage"
        E.read(target, stage)
        self.assertEqual(sorted(p.name for p in stage.iterdir()), ["commands.bin", "initial.dat", "names.bin", "timing.txt"])
        self.assertEqual(((stage / "commands.bin").read_bytes(), (stage / "timing.txt").read_text()), (commands_blob(), "50"))
        self.assertEqual(E.read(target, verify_commands=False)[0]["Frames"], 3)
        self.assertEqual(E.library_files(), [target])
        # 손상
        bad = self.tmp / "bad.mythreplay"
        bad.write_bytes(raw[:-9] + bytes([raw[-9] ^ 1]) + raw[-8:])
        with self.assertRaisesRegex(E.MythError, "손상"):
            E.read(bad)
        bad.write_bytes(raw + b"x")
        with self.assertRaisesRegex(E.MythError, "손상"):
            E.read(bad)
        bad.write_bytes(b"NOTMYTH0" + raw[8:])
        with self.assertRaisesRegex(E.MythError, "지원하지 않는"):
            E.read(bad)
        meta = json.loads(raw[12:12 + n])
        meta["Frames"] = 4
        blob = json.dumps(meta).encode()
        bad.write_bytes(raw[:8] + struct.pack("<i", len(blob)) + blob + raw[12 + n:])
        with self.assertRaisesRegex(E.MythError, "통계"):
            E.read(bad)
        # 같은 이름의 다른 기록은 덮어쓰지 않는다
        (s / "commands.partial").write_bytes(commands_blob([frame(1, 2)]))
        with self.assertRaisesRegex(E.MythError, "다릅니다"):
            E.publish(s)
        with self.assertRaisesRegex(E.MythError, "세션 경로"):
            E.publish(self.tmp)

    def test_deleted_replay_stays_deleted(self):
        """보관함에서 지운 리플레이를 런처가 되살리지 않는다 (2026-12-11 사용자 리포트)."""
        s = self.session()
        target = E.recover()[0]
        target.unlink()
        self.assertEqual((E.recover(), target.exists()), ([], False))
        # 표시가 생기기 전의 세션: 하루 지난 것은 이미 넣은 것으로, 최근 것은 넣는다
        (s / E.PUBLISHED).unlink()
        (E.user_home() / "R" / E.MARKERS_FROM).unlink()
        old = time.time() - 2 * 24 * 3600
        os.utime(s / "status.txt", (old, old))
        self.assertEqual(E.recover(), [])
        self.assertTrue((s / E.PUBLISHED).is_file())
        (s / E.PUBLISHED).unlink()
        (E.user_home() / "R" / E.MARKERS_FROM).unlink()
        os.utime(s / "status.txt")
        self.assertEqual(E.recover(), [target])

    def test_replay_time_is_the_battle_start(self):
        """기록 시각 = 게임을 켠 때가 아니라 전투가 시작한 때 (전적 사이트가 이 시각 + 길이로 서버 경기를 찾는다)."""
        s = self.session()
        launched = time.time() - 40 * 60                       # 40분 전에 켜고
        began = launched + 25 * 60                             # 로비에서 25분 뒤 경기 시작
        info = json.loads((s / "identity.json").read_text())
        info["RecordedAt"] = datetime.fromtimestamp(launched, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "0Z"
        (s / "identity.json").write_text(json.dumps(info))
        os.utime(s / "initial.dat", (began, began))
        head, _ = E.read(E.publish(s))
        self.assertAlmostEqual(E.parse_time(head["RecordedAt"]).timestamp(), began, delta=1)
        self.assertEqual(E.battle_start(s, "2026-12-04T15:04:57.7119915Z"), "2026-12-04T15:04:57.7119915Z")   # 너무 멀면 그대로
        self.assertEqual(E.battle_start(s / "none", info["RecordedAt"]), info["RecordedAt"])

    def test_unfinished_session_is_kept(self):
        s = self.session()
        (s / "status.txt").write_text("PLAYING 0 5")
        self.assertEqual(E.recover(), [])
        with self.assertRaisesRegex(E.MythError, "정상 종료되지 않은"):
            E.publish(s)
        self.assertTrue((s / "commands.partial").exists())

    def test_times_and_durations(self):
        self.assertEqual(E.parse_time("2026-12-04T15:04:57.7119915Z").utctimetuple()[:6], (2026, 12, 4, 15, 4, 57))
        self.assertEqual(E.parse_time(E.utc_now()).year >= 2026, True)
        self.assertRegex(E.utc_now(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{7}Z$")
        self.assertEqual([E.duration(s) for s in (9, 61, 3725)], ["9초", "1분 1초", "1시간 2분 5초"])


class FakeProc:
    pid = 4242

    def __init__(self):
        self.code = None

    def poll(self):
        return self.code


class LaunchTest(Home, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.game = self.tmp / "game"
        (self.game / "tile").mkdir(parents=True)
        (self.game / "MMyth.exe").write_bytes(b"MZ game")
        self.loader, self.engine = self.tmp / "wsock32.dll", self.tmp / "MythReplay.dll"
        self.loader.write_bytes(b"MZ" + E.LOADER_MARK)
        self.engine.write_bytes(b"MZ engine")
        self.patches = [mock.patch.object(E, "loader_path", return_value=self.loader),
                        mock.patch.object(E, "engine_source", return_value=self.engine),
                        mock.patch.object(E, "game_running", return_value=False),
                        mock.patch.object(E, "close_window")]
        for p in self.patches:
            p.start()
        self.proc = FakeProc()
        self.popen = mock.patch.object(subprocess, "Popen", return_value=self.proc).start()

    def tearDown(self):
        mock.patch.stopall()
        super().tearDown()

    def test_module_is_registered(self):
        self.assertIn(mmyth.Millennium, MODULES)
        m = module()
        self.assertEqual((m.id, m.server_key, m.required_files, m.default_resolution), ("mmyth", "mmyth", ["MMyth.exe"], "3"))
        self.assertEqual([k for k, _ in m.resolutions], ["0", "4", "1", "2", "3"])
        self.assertIsNone(m.validate(self.tmp))                                 # tile 폴더가 없으면 게임 폴더가 아니다
        self.assertEqual(m.validate(self.game), self.game.resolve())
        for name in (m.icon, m.logo):
            self.assertTrue((ROOT / "assets" / name).is_file(), name)
        catalog = json.loads((ROOT / "arena.json").read_text(encoding="utf-8"))["games"]["mmyth"]
        self.assertEqual((catalog["server_host"], catalog["lobby_port"], catalog["relay_port"]),
                         (E.ONLINE_HOST, E.ONLINE_PORT, E.RELAY_PORT))
        self.assertTrue(catalog["setup_url"].startswith("https://"))
        from arena_core import updater
        self.assertEqual(updater.DEFAULT_CATALOG["games"]["mmyth"], catalog)

    def launch(self, state, **kw):
        m = module({"game_dir": str(self.game), **state})
        made = self.game / "MMyth.Wide.exe"
        made.write_bytes(b"MZ wide")
        with mock.patch.object(E, "prepare", return_value=made) as prepare, \
                mock.patch.object(m, "server_target", return_value=("203.0.113.9", "akansas.synology.me")):
            game, direct = m.launch("play", kw.get("resolution"))
        return m, game, prepare, direct

    def test_launch_records_and_points_the_game_at_the_server(self):
        m, game, prepare, direct = self.launch({"stretch": True, "keys": "31=51", "link": "relay"}, resolution="2")
        prepare.assert_called_once_with(self.game.resolve(), 2, False, None, True, False, False)
        args, kw = self.popen.call_args
        env = kw["env"]
        self.assertEqual((args[0], kw["cwd"]), ([str((self.game / "MMyth.Wide.exe").resolve())], str(self.game.resolve())))
        self.assertEqual((env["MYTH_REPLAY_MODE"], env["MYTH_HQNET_HOST"], env["MYTH_HQNET_IP"], env["MYTH_HQNET_PORT"],
                          env["MYTH_RELAY_PORT"], env["MYTH_KEYMAP"]),
                         ("record", "akansas.synology.me", "203.0.113.9", "6114", "6116", "31:00,51:31"))
        self.assertEqual(env["MYTH_RELAY_SERVER"], "203.0.113.9")             # 중계는 푼 IP 로 (게임 안 DNS 에 기대지 않는다)
        session = Path(env["MYTH_REPLAY_DIR"])
        self.assertEqual(session.parent, E.user_home() / "R")
        identity = json.loads((session / "identity.json").read_text())
        self.assertEqual((identity["Mode"], identity["GameSHA256"], identity["PatchSHA256"], identity["EngineSHA256"]),
                         (2, E.sha(b"MZ game"), E.sha(b"MZ wide"), E.sha(b"MZ engine")))
        engine = Path(env["MYTH_ENGINE"])                                       # 엔진은 %LOCALAPPDATA%\1000year\Engine\<해시> 로 복사
        self.assertEqual((engine.read_bytes(), engine.parent.name, engine.parents[2]),
                         (b"MZ engine", E.sha(b"MZ engine")[:12], E.user_home()))
        self.assertTrue(E.is_loader((self.game / "wsock32.dll").read_bytes()))
        self.assertEqual(E.music_volume_file().read_text(), "100")
        self.assertTrue(direct)
        self.assertIsNone(game.poll())
        self.proc.code = 0
        game._thread.join(5)

    def test_music_registry_is_filled_before_the_game(self):
        """MMyth.exe 는 _INMM.dll 을 불러온다 — 레지스트리 설정이 모자라면 'Registry information is invalid' 창이 뜬다
        (리포트 20270102-012329-b2e606). 게임·리플레이를 띄우기 전에 채운다."""
        from arena_games import iop_inmm
        with mock.patch.object(iop_inmm, "ensure", return_value="_inmm 설정 고침") as ensure:
            m, game, _, _ = self.launch({})
            self.proc.code = 0
            game._thread.join(5)
        ensure.assert_called_once_with(m.game_dir)
        self.assertIn("배경음악 설정: _inmm 설정 고침", (E.user_home() / "launcher.log").read_text(encoding="utf-8"))
        with mock.patch.object(iop_inmm, "ensure", return_value="ok") as ensure, \
                mock.patch.object(E, "play", side_effect=E.MythError("x")):
            with self.assertRaises(Exception):
                m.play_replay(self.game / "none.mythreplay")
        ensure.assert_called_once_with(m.game_dir)
        with mock.patch.object(iop_inmm, "ensure", side_effect=OSError("denied")):        # 실패해도 게임은 뜬다
            m._music_registry()
        src = (E.CORE.parent / "mmyth.py").read_text(encoding="utf-8")
        self.assertIn("배경음악 \" + iop_inmm.status(d)", src)                           # 진단 리포트에 상태

    def test_options_change_the_launch(self):
        m, game, prepare, _ = self.launch({"record": False, "community": False, "fullscreen": True, "hero_bar": False,
                                           "music_volume": 25, "hud": "classic"})
        prepare.assert_called_once_with(self.game.resolve(), 3, True, None, False, False, True)
        env = self.popen.call_args[1]["env"]
        self.assertEqual((env["MYTH_REPLAY_MODE"], env["MYTH_HERO_BAR"]), ("hud", "0"))
        self.assertNotIn("MYTH_HQNET_HOST", env)                                # 끄면 게임 원래 주소 그대로
        self.assertEqual(E.music_volume_file().read_text(), "25")
        m._set_volume(50)                                                       # 실행 중에도 바로
        self.assertEqual((E.music_volume_file().read_text(), m.state["music_volume"]), ("50", 50))
        self.proc.code = 0
        game._thread.join(5)

    def test_classic_hud_option(self):
        m = module({"game_dir": str(self.game)})
        self.assertEqual(m.hud(), "centered")                                    # 기본 = 개선된 HUD
        self.assertIn("HUD 배치", [o["label"].split(" (")[0] for o in m.options()])
        self.assertEqual(E.recipe_name(3, None, True), "Myth.LegacyWide075")
        self.assertEqual(E.recipe_name(2, None, True), "Myth.LegacyHD075")
        self.assertEqual(E.recipe_name(4, None, True), "Myth.LegacySvga075")
        self.assertEqual(E.recipe_name(0, None, True), "Myth.PortableRecipe")
        self.assertEqual(E.recipe_name(3, None, False), "Myth.WideRecipe")
        self.assertEqual(E.recipe_name(3, E.recipe("Myth.WideRecipe")["OutputSHA256"], True), "Myth.WideRecipe")  # 리플레이는 기록 그대로
        for mode, name in E.CLASSIC_HUD.items():                                 # 게임 규칙 같음: 다른 곳은 HUD 자리뿐
            new, old = E.recipe(E.recipe_name(mode)), E.recipe(name)
            self.assertEqual(new["Features"].keys(), old["Features"].keys())

    def test_custom_ports_and_running_game(self):
        m = module({"game_dir": str(self.game)}, {"lobby_port": 7000, "relay_port": 7001})
        with mock.patch.object(m, "server_target", return_value=("203.0.113.9", "203.0.113.9")):
            # 기본 = 서버 중계 (공유기 설정 없이)
            self.assertEqual(m.link(), "relay")
            self.assertEqual(m.p2p_ports, [])
            # 직접 연결: 중계 주소를 넘기지 않고(엔진이 중계를 켜지 않는다) 게임 포트를 연다
            m.state["link"] = "direct"
            self.assertEqual(m.online(), {"host": "203.0.113.9", "ip": "203.0.113.9", "port": 7000})
            self.assertIn(("TCP", 2560), m.p2p_ports)
            self.assertIn(("UDP", 2560), m.p2p_ports)
            env = E.game_env("S", "record", "E.dll", {}, m.online())
            self.assertNotIn("MYTH_RELAY_SERVER", env)
            self.assertEqual(env["MYTH_HQNET_PORT"], "7000")
            m.state["link"] = "relay"
            self.assertEqual(m.online(), {"host": "203.0.113.9", "ip": "203.0.113.9", "port": 7000, "relay_host": "203.0.113.9",
                                          "relay_port": 7001})
            self.assertEqual(m.p2p_ports, [])
            m.state["community"] = False
            m.state["link"] = "direct"
            self.assertEqual(m.p2p_ports, [])
        with mock.patch.object(E, "game_running", return_value=True):
            with self.assertRaisesRegex(NotReady, "이미 실행 중"):
                m.launch("play", "3")
        with self.assertRaisesRegex(NotReady, "설치 경로"):
            module().launch("play", "3")

    def test_engine_result_and_replay_are_watched(self):
        notes = []
        session = E.new_session()
        (session / "initial.dat").write_bytes(save_blob())
        (session / "identity.json").write_text(json.dumps({
            "Format": 1, "Rules": 1, "Mode": 3, "TickMilliseconds": 60, "GameSHA256": "a" * 64, "PatchSHA256": "b" * 64,
            "EngineSHA256": "c" * 64, "RecordedAt": E.utc_now()}))
        game = E.Game(self.proc, session, "record", notes.append)
        (session / "engine.txt").write_text("OK")
        (session / "commands.partial").write_bytes(commands_blob())
        (session / "status.txt").write_text("COMPLETE")                         # 첫 경기가 끝나면 게임이 떠 있어도 저장
        deadline = time.time() + 10
        while not game.published and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(game.engine, "OK")
        first = game.published
        self.assertTrue(first and first.is_file())
        self.assertEqual(notes, ["리플레이 기록 준비 완료", "리플레이 자동 저장 완료: " + first.name])
        # 게임을 끄지 않고 한 둘째 경기: 엔진이 <세션>-2 폴더에 기록한다 → 그것도 보관함에 (2026-12-29)
        second = session.parent / (session.name + "-2")
        second.mkdir()
        for name in ("initial.dat", "identity.json"):
            (second / name).write_bytes((session / name).read_bytes())
        (second / "commands.partial").write_bytes(commands_blob([frame(30, 31), frame(31, 32)]))
        (second / "status.txt").write_text("COMPLETE")
        while game.published == first and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(game.published != first and game.published.is_file())
        self.assertIn(session.name + "-2", game.published.name)
        # 셋째 경기 도중에 게임이 꺼졌다 → 저장되지 않았다고 알린다
        third = session.parent / (session.name + "-3")
        third.mkdir()
        (third / "status.txt").write_text("RECORDING 300 280")
        self.proc.code = 0
        game._thread.join(10)
        self.assertFalse(game._thread.is_alive())
        self.assertIn("경기 도중에 꺼져", notes[-1])
        self.assertEqual(len(E.library_files()), 2)
        report = E.recordings_report()
        self.assertIn(session.name + "-3  상태 [RECORDING 300 280]", report)
        self.assertIn("보관함에 넣음: " + first.name, report)
        self.assertIn("저장 안 됨: " + session.name + "-3", report)

    def test_recording_problems(self):
        self.assertEqual(E.recording_problem("READY"), "")                      # 경기를 하지 않고 끈 것은 알리지 않는다
        self.assertEqual(E.recording_problem(""), "")
        self.assertIn("initial save changed", E.recording_problem("ERROR: initial save changed simulation state"))
        self.assertIn("경기 도중에 꺼져", E.recording_problem("RECORDING 1200 1100"))

    def test_engine_records_every_battle(self):
        """엔진: 기록이 끝나도 다음 전투에서 새 폴더(<세션>-n)에 다시 기록한다 (전에는 한 번 켜면 첫 판만)."""
        replay = (E.CORE / "native" / "replay.cpp").read_text(encoding="utf-8")
        for needle in ('std::wstring next=root+L"-"+std::to_wstring(recordings+1);',
                       " if(!playback&&recordings&&!nextRecording()){completed=true;return;}",
                       " if(playback||failed)completed=true;else{frames=0;frame=Frame{};commands.clear();}",
                       r'std::wstring path=recordDir()+L"\\commands.partial";', "saveNames();++recordings;",
                       r'size_t key=text.find("\"RecordedAt\"");'):
            self.assertIn(needle, replay)

    def test_relay_log_is_turned_into_notices(self):
        """실제 기록(2026-12-05): 참가자는 중계에 붙었는데 방장 주소에 중계 접속이 없었다."""
        notes = []
        session = E.new_session()
        (session / "engine.txt").write_text("OK")
        game = E.Game(self.proc, session, "hud", notes.append)
        (session / "mmp2p.log").write_text(
            "15:24:25.489 [32264] mmp2p 시작 — 서버 akansas.synology.me:6116\n"
            "15:24:25.489 [32264] dpwsockx.dll: Winsock 함수 9개 연결\n"
            "15:24:40.652 [32264] 서버 akansas.synology.me:6116 연결 — 가상 IP 10.207.0.3 (서버가 본 주소 180.83.130.102)\n"
            "15:24:40.652 [32264] ENUM → 58.29.97.183 (52바이트)\n"
            "15:24:40.661 [33836] ENUM 58.29.97.183: 중계를 쓰는 게임 없음 → 직접\n"
            "15:24:41.161 [33836] ENUM 58.29.97.183: 중계를 쓰는 게임 없음 → 직접\n", encoding="utf-8")
        for _ in range(50):
            if len(notes) >= 2:
                break
            time.sleep(0.1)
        self.proc.code = 0
        self.assertEqual(len(notes), 2)                                         # 같은 알림은 한 번만
        self.assertIn("연결했습니다", notes[0])
        self.assertIn("방장의 게임이 경기 중계에 연결되어 있지 않아", notes[1])
        self.assertIn("DirectPlay", E.relay_notice("12:00:00.000 [1] dpwsockx.dll 를 불러올 수 없음 (오류 126) — Windows 기능"))
        self.assertIsNone(E.relay_notice("15:24:40.652 [32264] ENUM → 58.29.97.183 (52바이트)"))
        native = (CORE / "native" / "mmp2p.c").read_text(encoding="utf-8")       # 알림 글귀가 실제 기록 글귀와 맞는지
        for mark, _ in E.RELAY_NOTICES:
            self.assertIn(mark.replace("Winsock 함수 0개", "Winsock 함수 %d개"), native, mark)

    def test_directplay_check(self):
        root = self.tmp / "win"
        (root / "SysWOW64").mkdir(parents=True)
        self.assertFalse(E.directplay_installed(True, root))
        (root / "SysWOW64" / "dpwsockx.dll").write_bytes(b"MZ")
        self.assertTrue(E.directplay_installed(True, root))
        self.assertTrue(E.directplay_installed(False, root / "none"))

    def test_rejected_engine_closes_the_game(self):
        notes = []
        session = E.new_session()
        (session / "engine.txt").write_text("FAIL 1114")
        game = E.Game(self.proc, session, "hud", notes.append)
        game._thread.join(10)
        E.close_window.assert_called_once_with(self.proc.pid)
        self.assertEqual(len(notes), 1)
        self.assertIn("거부", notes[0])

    def test_replay_list_and_playback(self):
        s = E.new_session()
        (s / "initial.dat").write_bytes(save_blob())
        (s / "commands.partial").write_bytes(commands_blob())
        (s / "status.txt").write_text("COMPLETE")
        exe = self.game / "MMyth.Wide.exe"
        exe.write_bytes(b"MZ wide")
        (s / "identity.json").write_text(json.dumps({
            "Format": 1, "Rules": 1, "Mode": 3, "TickMilliseconds": 50, "GameSHA256": E.sha(b"MZ game"),
            "PatchSHA256": E.sha(b"MZ wide"), "EngineSHA256": "c" * 64, "RecordedAt": "2026-12-04T15:04:57.7119915Z"}))
        m = module({"game_dir": str(self.game)})
        rows = m.list_replays()                                                 # 목록을 열면 못 넣은 기록부터 보관함으로
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["map"], row["ok"]), ("[N2] 아리수 (120×96)", True))
        self.assertIn("사람 (고구려),  컴퓨터 (고려),  컴퓨터 (백제)", row["players"])
        self.assertIs(m.list_replays()[0], row)                                 # 캐시
        with mock.patch.object(E, "prepare", return_value=exe) as prepare:
            game = m.play_replay(row["path"])
        prepare.assert_called_once_with(self.game.resolve(), 3, False, E.sha(b"MZ wide"), False, False,
                                        recipe_override="Myth.WideRecipe")
        env = self.popen.call_args[1]["env"]
        self.assertEqual(env["MYTH_REPLAY_MODE"], "play")
        self.assertNotIn("MYTH_HQNET_HOST", env)
        self.assertEqual((game.session / "commands.bin").read_bytes(), commands_blob())
        game.control("pause")
        self.assertEqual((game.session / "control.txt").read_text(), "pause")
        exe.write_bytes(b"MZ other")                                            # 기록 때와 다른 실행 파일
        with mock.patch.object(E, "prepare", return_value=exe):
            with self.assertRaisesRegex(NotReady, "다릅니다"):
                m.play_replay(row["path"])
        info, text = m.replay_summary(row["path"])
        self.assertEqual(info["key"], "")                                       # 사람이 한 명인 경기는 묶지 않는다
        self.assertIn("[N2] 아리수", text)
        self.proc.code = 0
        game._thread.join(5)

    def test_report_and_notes(self):
        m = module({"game_dir": str(self.game)})
        with mock.patch.object(m, "server_target", return_value=("203.0.113.9", "akansas.synology.me")):
            text = m.report_sections()[1]["text"]
        self.assertIn("지원하지 않는 버전", text)
        self.assertIn("akansas.synology.me", text)
        notes = m.notes()
        self.assertIn(f"v{E.launcher_version()} —", notes)
        self.assertNotIn("**", notes)
        self.assertEqual(m.module_version(), E.launcher_version())

    def test_ipxwrapper_dpwsockx_is_set_aside_for_relay(self):
        """게임 폴더의 dpwsockx.dll (IPXWrapper 등) 은 경기 중계가 Winsock 을 일부만 잡게 만든다 → 경기 동안 치우고 끝나면 되돌린다."""
        game = self.tmp / "g"
        game.mkdir()
        (game / "dpwsockx.dll").write_bytes(b"ipxwrapper")
        self.assertTrue(E.set_aside_dpwsockx(game))
        self.assertFalse((game / "dpwsockx.dll").exists())
        self.assertEqual((game / E.DPLAY_SP_ASIDE).read_bytes(), b"ipxwrapper")
        self.assertFalse(E.set_aside_dpwsockx(game))                          # 이미 치움
        self.assertTrue(E.restore_dpwsockx(game))
        self.assertEqual((game / "dpwsockx.dll").read_bytes(), b"ipxwrapper")
        self.assertFalse(E.restore_dpwsockx(game))
        self.assertTrue(E.relay_notice("12:00:00.000 [1] 일부만 연결 — 못 잡은 함수: bind, sendto").startswith("경기 중계를 일부만"))

    def test_report_checks_directplay_first(self):
        m = module({"game_dir": str(self.game)})
        with mock.patch.object(m, "server_target", return_value=("203.0.113.9", "akansas.synology.me")):
            first = m.report_sections()[0]
        self.assertIn("DirectPlay", first["name"])
        root = self.tmp / "win"
        (root / "SysWOW64").mkdir(parents=True)
        (root / "SysWOW64" / "dplayx.dll").write_bytes(b"x" * 10)
        off = E.directplay_report(windows=True, root=root, reg=lambda *a, **k: None)
        self.assertIn("꺼짐", off)
        self.assertIn("dpwsockx.dll 없음", off)
        self.assertIn("레거시 구성 요소", off)
        (root / "SysWOW64" / "dpwsockx.dll").write_bytes(b"x")
        on = E.directplay_report(windows=True, root=root,
                                 reg=lambda path, name, wow32=False: 1 if name == "Selection" else r"C:\Windows\SysWOW64\dplayx.dll")
        self.assertIn("판정: 켜짐", on)
        self.assertIn("1 (켬)", on)
        self.assertIn("dplayx.dll", on.splitlines()[-1])
        self.assertEqual(E.directplay_report(windows=False), "Windows 가 아님 — 확인 안 함")

    def test_report_has_the_relay_logs(self):
        m = module({"game_dir": str(self.game)})
        with mock.patch.object(m, "server_target", return_value=("203.0.113.9", "akansas.synology.me")):
            sections = m.report_sections()
        self.assertIn("mmp2p.log 없음", sections[2]["text"])
        old, new = E.new_session(), E.new_session()
        lines = ["16:06:34.352 [30908] mmp2p 시작 — 서버 203.0.113.9:6116",
                 "16:06:34.360 [30908] 서버 203.0.113.9:6116 에 붙지 못함 — TCP 연결 안 됨 (203.0.113.9, 오류 10060)"]
        for i in range(40):                                                     # 실제 기록처럼 두 줄이 번갈아 나온다
            lines += [f"16:07:{i:02d}.000 [40492] ENUM → 58.29.97.183 (52바이트)",
                      f"16:07:{i:02d}.010 [16512] ENUM 58.29.97.183: 중계를 쓰는 게임 없음 → 직접"]
        lines += ["16:08:00.000 [30908] 서버 203.0.113.9:6116 연결 — 가상 IP 10.207.0.1 (서버가 본 주소 1.2.3.4)"]
        (new / "mmp2p.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (old / "mmp2p.log").write_text("15:00:00.000 [1] mmp2p 시작\n", encoding="utf-8")
        os.utime(old / "mmp2p.log", (time.time() - 100, time.time() - 100))
        with mock.patch.object(m, "server_target", return_value=("203.0.113.9", "akansas.synology.me")):
            name, text = m.report_sections()[2]["name"], m.report_sections()[2]["text"]
        self.assertIn("mmp2p.log", name)
        self.assertLess(text.index(new.name), text.index(old.name))             # 최근 것부터
        self.assertIn("붙지 못함 — TCP 연결 안 됨", text)                          # 시작 부분(실패 까닭)이 남는다
        self.assertEqual(text.count("중계를 쓰는 게임 없음 → 직접"), 1)
        self.assertIn("위 줄들이 78줄 더 되풀이, 마지막 16:07:39.010", text)
        self.assertIn("요약: 시작함 · DirectPlay 연결 없음", text)
        self.assertIn("중계 서버 연결 1번 (가상 IP 10.207.0.1, 서버가 본 주소 1.2.3.4) · 실패 1번 (TCP 연결 안 됨", text)
        self.assertIn("방 찾기 보냄 40번 · 상대가 중계에 없음 40번 (58.29.97.183)", text)
        self.assertIn("가상 IP 10.207.0.1", text)
        self.assertNotIn("mmp2p.log]", m.report_sections()[1]["text"])            # 진단 리포트에 두 번 넣지 않는다

    def test_map_editor(self):
        m = module({"game_dir": str(self.game)})
        editor = self.game / "MapEditor.exe"
        with mock.patch.object(E, "prepare_editor", return_value=editor):
            self.assertEqual(m.open_map_editor(), (None, None))
        self.assertEqual(self.popen.call_args[0][0], [str(editor)])


def _zig() -> bool:
    try:
        import ziglang  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(os.name == "nt" and _zig(), "Windows + zig: 실제 엔진 불러오기 DLL")
class LoaderTest(unittest.TestCase):
    """시험용 '게임'(WSOCK32 를 불러오고 창을 띄움)에 실제 wsock32.dll 을 놓고 띄운다."""
    HERE = ROOT / "arena_games" / "mmyth_loader"

    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, str(cls.HERE / "build.py")], check=True, capture_output=True)

    def run_host(self, env=None, original=False):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        for name in ("host.exe", "wsock32.dll", "probe.dll"):
            shutil.copy(self.HERE / "test" / name, d / name)
        if original:                                                            # 원래 있던 wsock32.dll (예: IPXWrapper) 자리
            shutil.copy(Path(os.environ["WINDIR"]) / "SysWOW64" / "wsock32.dll", d / "wsock32_org.dll")
        full = {k: v for k, v in os.environ.items() if not k.startswith(("MYTH_", "PROBE_"))}
        full.update(env or {})
        full = {k: v.replace("{dir}", str(d)) for k, v in full.items()}
        code = subprocess.run([str(d / "host.exe")], cwd=str(d), env=full, timeout=60).returncode
        read = lambda n: (d / n).read_text() if (d / n).exists() else None  # noqa: E731
        return code, read("host.txt"), read("probe.txt"), read("engine.txt")

    def test_winsock_passes_through_and_nothing_loads_without_the_variable(self):
        code, host, probe, engine = self.run_host()
        self.assertEqual((code, host.strip(), probe, engine), (0, "startup=0 socket=1 htons=3412", None, None))

    def test_engine_is_loaded_after_the_window_exists(self):
        code, host, probe, engine = self.run_host({"MYTH_ENGINE": "{dir}\\probe.dll", "MYTH_REPLAY_DIR": "{dir}"})
        self.assertEqual((code, host.strip(), engine), (0, "startup=0 socket=1 htons=3412", "OK"))
        self.assertTrue(probe.startswith("window=1 "), probe)

    def test_rejecting_engine_is_reported(self):
        code, _, probe, engine = self.run_host({"MYTH_ENGINE": "{dir}\\probe.dll", "MYTH_REPLAY_DIR": "{dir}",
                                                "PROBE_REJECT": "1"})
        self.assertEqual(code, 0)
        self.assertTrue(engine.startswith("FAIL "), engine)
        code, _, _, engine = self.run_host({"MYTH_ENGINE": "{dir}\\missing.dll", "MYTH_REPLAY_DIR": "{dir}"})
        self.assertTrue(engine.startswith("FAIL "), engine)

    def test_existing_wsock32_is_used(self):
        code, host, probe, engine = self.run_host({"MYTH_ENGINE": "{dir}\\probe.dll", "MYTH_REPLAY_DIR": "{dir}"}, original=True)
        self.assertEqual((code, host.strip(), engine), (0, "startup=0 socket=1 htons=3412", "OK"))

    def test_loader_is_marked_and_exports_what_the_game_imports(self):
        import pefile
        data = (self.HERE / "wsock32.dll").read_bytes()
        self.assertTrue(E.is_loader(data))
        pe = pefile.PE(data=data)
        names = {s.name.decode() for s in pe.DIRECTORY_ENTRY_EXPORT.symbols if s.name}
        # MMyth.exe 가 WSOCK32 에서 불러오는 함수 (이름으로)
        for name in ("closesocket", "WSAStartup", "htons", "inet_addr", "WSACleanup", "recv", "__WSAFDIsSet", "select",
                     "gethostname", "send", "gethostbyname", "inet_ntoa", "socket", "WSAGetLastError", "connect"):
            self.assertIn(name, names)
        self.assertEqual(pe.FILE_HEADER.Machine, 0x14c)


class NoInjectionTest(unittest.TestCase):
    def test_launcher_does_not_touch_another_process(self):
        """원본의 엔진 넣기(남의 프로세스 메모리 쓰기·원격 스레드)는 옮기지 않았다."""
        for name in ("mmyth_engine.py", "mmyth.py"):
            code = (ROOT / "arena_games" / name).read_text(encoding="utf-8")
            code = re.sub(r'""".*?"""', "", code, flags=re.S)
            for api in ("VirtualAllocEx", "WriteProcessMemory", "CreateRemoteThread", "OpenProcess"):
                self.assertNotIn(api, code, f"{name}: {api}")
        loader = (ROOT / "arena_games" / "mmyth_loader" / "loader.c").read_text(encoding="utf-8")
        loader = re.sub(r"/\*.*?\*/", "", loader, flags=re.S)
        for api in ("VirtualAllocEx", "WriteProcessMemory", "CreateRemoteThread", "OpenProcess"):
            self.assertNotIn(api, loader)


if __name__ == "__main__":
    unittest.main()


class ReplayViewTest(unittest.TestCase):
    """리플레이는 보는 사람이 고른 해상도로 — 같은 게임 규칙의 실행본일 때만 (2026-12-06 사용자 지시)."""

    def test_replay_view(self):
        from arena_games import mmyth_engine as E
        h = lambda n: E.recipe(n)["OutputSHA256"]
        portable = h("Myth.PortableRecipe")                       # 640×480·화면 확대로 기록
        self.assertEqual(E.replay_view(1, portable, 3), (3, "Myth.WideRecipe"))
        self.assertEqual(E.replay_view(1, portable, 4, classic_hud=True), (4, "Myth.LegacySvga075"))
        self.assertEqual(E.replay_view(1, portable, 0), (0, "Myth.PortableRecipe"))
        self.assertEqual(E.replay_view(1, portable, None), (1, "Myth.PortableRecipe"))
        # 예전 HUD 로 기록한 넓은 화면 → 지금 고른 해상도 (같은 규칙)
        self.assertEqual(E.replay_view(3, h("Myth.LegacyWide075H"), 1), (1, "Myth.PortableRecipe"))
        # 0.7.1 규칙 묶음은 그 묶음 안에서만
        self.assertEqual(E.replay_view(1, h("Myth.LegacyPortable071"), 2), (2, "Myth.LegacyHD071"))
        # 규칙이 다른 옛 기록·묶음에 없는 모드는 기록 그대로
        self.assertEqual(E.replay_view(1, h("Myth.LegacyPortable0611"), 3), (1, "Myth.LegacyPortable0611"))
        self.assertEqual(E.replay_view(3, h("Myth.LegacyWide0612"), 4), (3, "Myth.LegacyWide0612"))
        self.assertEqual(E.replay_view(3, "0" * 64, 2), (3, "Myth.WideRecipe"))   # 모르는 실행본 → 재생 때 거부

    def test_rule_sets_name_real_recipes(self):
        from arena_games import mmyth_engine as E
        for rules in E.RULE_SETS:
            for name in list(rules["members"]) + list(rules["current"].values()) + list(rules.get("classic", {}).values()):
                self.assertIn(name, E.RECIPES)
                self.assertIn(name, rules["members"])
