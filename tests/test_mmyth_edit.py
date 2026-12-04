"""천년의신화 입력 칸 (arena_games/mmyth_edit): 인터넷 대전 화면의 Edit 창을 화면 배율에 맞추는 실행 파일 수정.

기계어(edit.c → mmyth_edit_blob)는 Unicorn 으로 실제 실행해 본다 — Windows API 는 흉내 낸 것."""
import os
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena_games import mmyth_edit as edit  # noqa: E402
from arena_games.mmyth_edit_blob import BLOB, SOURCE_SHA256  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REAL = [Path(p) for p in (os.environ.get("MMYTH_GAME_EXE", ""), "/mnt/user-data/uploads/MMyth107_Win_231023/MMyth.exe") if p]
REAL = next((p for p in REAL if p.is_file()), None)

try:
    import unicorn
    from unicorn import x86_const as x86
except ImportError:                              # pragma: no cover
    unicorn = None


def fake_exe(sections=4) -> bytes:
    """머리 + 섹션 표 + 고칠 자리만 있는 실행 파일."""
    data = bytearray(0xE6000)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0xF0)
    pe = 0xF0
    data[pe:pe + 4] = b"PE\0\0"
    struct.pack_into("<HH", data, pe + 4, 0x14C, sections)
    struct.pack_into("<H", data, pe + 20, 0xE0)
    optional = pe + 24
    struct.pack_into("<II", data, optional + 32, 0x1000, 0x1000)
    struct.pack_into("<II", data, optional + 56, 0xDD0000, 0x1000)
    table = optional + 0xE0
    layout = [(b".text", 0xCE265, 0x1000, 0xCF000, 0x1000), (b".rdata", 0x751E, 0xD0000, 0x8000, 0xD0000),
              (b".data", 0xCF6000, 0xD8000, 0xC000, 0xD8000), (b".rsrc", 0x1BA0, 0xDCE000, 0x2000, 0xE4000)]
    for i, (name, vsize, rva, rsize, raw) in enumerate(layout[:sections]):
        struct.pack_into("<8sIIIIIIHHI", data, table + i * 40, name, vsize, rva, rsize, raw, 0, 0, 0, 0, 0x60000020)
    data[edit.MOVE_SITE:edit.MOVE_SITE + 6] = edit.MOVE_BEFORE
    offset, context = edit.MOVE_CONTEXT
    data[offset:offset + len(context)] = context
    data[edit.STYLE_SITE:edit.STYLE_SITE + 5] = edit.STYLE_BEFORE
    return bytes(data)


class PatchTest(unittest.TestCase):
    def check(self, original):
        self.assertTrue(edit.supported(original))
        out = edit.patched(original)
        self.assertTrue(edit.applied(out))
        self.assertFalse(edit.supported(out))
        self.assertEqual(edit.patched(out), out)                      # 두 번 해도 같다
        self.assertEqual(out[edit.STYLE_SITE:edit.STYLE_SITE + 5], edit.STYLE_AFTER)
        name, vsize, rva, rsize, raw, *_rest, flags = edit._sections(out)[-1]
        self.assertEqual((name, flags), (edit.SECTION, edit.RWX_CODE))
        self.assertEqual(out[raw:raw + len(BLOB)], BLOB)
        self.assertEqual(len(out), raw + rsize)
        self.assertEqual(rva % 0x1000, 0)
        before = edit._sections(original)
        self.assertGreaterEqual(rva, max(s[2] + max(s[1], s[3]) for s in before))   # 다른 섹션과 겹치지 않는다
        self.assertEqual(out[edit.MOVE_SITE], 0xE8)
        rel, = struct.unpack_from("<i", out, edit.MOVE_SITE + 1)
        self.assertEqual(edit.MOVE_SITE + 5 + rel, rva)               # .text 는 파일 위치 = RVA
        self.assertEqual(out[edit.MOVE_SITE + 5], 0x90)
        changed = [i for i in range(len(original)) if original[i] != out[i]]
        _pe, _count, optional, table = edit._header(original)
        allowed = (set(range(edit.MOVE_SITE, edit.MOVE_SITE + 6)) | {edit.STYLE_SITE + 4} | {0xF0 + 6, 0xF0 + 7}
                   | set(range(optional + 56, optional + 60)) | set(range(table, table + 40 * 8)))
        self.assertLessEqual(set(changed), allowed)
        return out

    def test_fake(self):
        self.check(fake_exe())

    def test_unknown_exe_is_refused(self):
        broken = bytearray(fake_exe())
        broken[edit.MOVE_SITE] = 0x90
        self.assertFalse(edit.supported(bytes(broken)))
        with self.assertRaises(edit.PatchError):
            edit.patched(bytes(broken))
        with self.assertRaises(edit.PatchError):
            edit.patched(b"not an exe")

    @unittest.skipUnless(REAL, "천년의신화 실행 파일 없음 (MMYTH_GAME_EXE)")
    def test_real_executables(self):
        for path in sorted(REAL.parent.glob("MMyth*.exe")):
            data = path.read_bytes()
            if edit.applied(data):
                continue
            with self.subTest(path.name):
                self.check(data)

    def test_blob_matches_source(self):
        import hashlib
        source = (ROOT / "arena_games" / "mmyth_edit_src" / "edit.c").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(source).hexdigest(), SOURCE_SHA256,
                         "edit.c 를 고쳤으면 python tools/make_mmyth_edit.py")


# ---- 기계어 실행 ----
BASE = 0x12D0000                                 # 아무 주소나 (위치와 상관없는 코드)
STUBS = 0x7000_0000
STACK = 0x6000_0000
HEAP = 0x5000_0000
IAT = {"GetModuleHandleA": 0x4D00FC, "GetProcAddress": 0x4D0124, "LoadLibraryA": 0x4D0128, "SendMessageA": 0x4D01C0,
       "MoveWindow": 0x4D0220, "GetSystemMetrics": 0x4D0244, "DeleteObject": 0x4D003C}
BY_NAME = ["GetWindowInfo", "SetWindowPos", "GetPropA", "SetPropA", "GetObjectA", "CreateFontIndirectA",
           "GetModuleFileNameA", "GetPrivateProfileStringA"]
ARGS = {"GetModuleHandleA": 1, "GetProcAddress": 2, "LoadLibraryA": 1, "SendMessageA": 4, "MoveWindow": 6,
        "GetSystemMetrics": 1, "DeleteObject": 1, "GetWindowInfo": 2, "GetClientRect": 2, "SetWindowPos": 7, "GetPropA": 2, "SetPropA": 3,
        "GetObjectA": 3, "CreateFontIndirectA": 1, "GetModuleFileNameA": 3, "GetPrivateProfileStringA": 6,
        "mmp2p_start": 0}
MAIN, EDIT, FONT = 0x1111, 0x2222, 0x3333


class Machine:
    """게임 한 프로세스: 게임 해상도 game, 실제 창 크기 client, ddraw.ini 설정 ini."""

    def __init__(self, game=(640, 480), client=(1280, 720), ini=None, missing=(), relay_dll=True):
        self.game, self.client, self.ini, self.missing = game, client, ini or {}, set(missing)
        self.relay_dll, self.relay_started = relay_dll, 0
        self.calls, self.props, self.fonts, self.deleted = [], {}, {}, []
        self.next_font = 0x9000
        mu = self.mu = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
        mu.mem_map(BASE, 0x2000)
        mu.mem_write(BASE, BLOB)
        mu.mem_map(0x4D0000, 0x1000)
        mu.mem_map(0x7A2000, 0x1000)
        mu.mem_map(STUBS, 0x1000)
        mu.mem_map(STACK, 0x10000)
        mu.mem_map(HEAP, 0x1000)
        self.names = list(ARGS)
        for i, name in enumerate(self.names):
            mu.mem_write(STUBS + i * 16, b"\xC2" + struct.pack("<H", ARGS[name] * 4))      # ret n
            if name in IAT:
                mu.mem_write(IAT[name], struct.pack("<I", STUBS + i * 16))
        mu.mem_write(0x7A2CE0, struct.pack("<I", MAIN))
        mu.mem_write(HEAP + 0x24, struct.pack("<I", FONT))                                  # 입력 칸 객체 +0x24 = 글꼴
        mu.hook_add(unicorn.UC_HOOK_CODE, self.stub, begin=STUBS, end=STUBS + 0xFFF)

    def text(self, address):
        out = b""
        while True:
            c = bytes(self.mu.mem_read(address + len(out), 1))
            if c == b"\0":
                return out.decode()
            out += c

    def stub(self, mu, address, _size, _user):
        name = self.names[(address - STUBS) // 16]
        esp = mu.reg_read(x86.UC_X86_REG_ESP)
        a = struct.unpack(f"<{ARGS[name]}i", bytes(mu.mem_read(esp + 4, ARGS[name] * 4)))
        result = getattr(self, name)(*a)
        mu.reg_write(x86.UC_X86_REG_EAX, (result or 0) & 0xFFFFFFFF)

    # --- Windows 흉내 ---
    def GetModuleHandleA(self, name):
        return {"user32.dll": 0x10, "gdi32.dll": 0x20, "kernel32.dll": 0x30}[self.text(name)]

    def LoadLibraryA(self, name):                                      # 경기 중계 DLL (게임 폴더에 있을 때만)
        assert self.text(name) == "mmp2p.dll"
        return 0x40 if self.relay_dll else 0

    def mmp2p_start(self):
        self.relay_started += 1
        return 1

    def GetProcAddress(self, _module, name):
        name = self.text(name)
        return 0 if name in self.missing else STUBS + self.names.index(name) * 16

    def GetSystemMetrics(self, index):                                 # cnc-ddraw 가 바꿔 준 값 = 게임 해상도
        return self.game[index]

    def GetClientRect(self, hwnd, rect):                               # cnc-ddraw (hook=3) 가 바꿔 준 가짜 = 게임 해상도
        self.mu.mem_write(rect, struct.pack("<4i", 0, 0, *self.game))
        return 1

    def GetWindowInfo(self, hwnd, info):                               # 실제 창 (화면 좌표, 창이 (300, 200) 에 있다)
        assert hwnd == MAIN
        size, = struct.unpack("<I", bytes(self.mu.mem_read(info, 4)))
        assert size == 60
        left, top = 300, 200
        self.mu.mem_write(info + 4, struct.pack("<8i", left - 8, top - 31, left + self.client[0] + 8, top + self.client[1] + 8,
                                                left, top, left + self.client[0], top + self.client[1]))
        return 1

    def GetModuleFileNameA(self, _module, buffer, _size):
        path = b"C:\\Games\\MMyth\\MMyth.Online.exe"
        self.mu.mem_write(buffer, path + b"\0")
        return len(path)

    def GetPrivateProfileStringA(self, section, key, default, buffer, size, path):
        assert self.text(section) == "ddraw" and self.text(path) == "C:\\Games\\MMyth\\ddraw.ini", self.text(path)
        value = self.ini.get(self.text(key), self.text(default)).encode()[:size - 1]
        self.mu.mem_write(buffer, value + b"\0")
        return len(value)

    def GetPropA(self, hwnd, name):
        return self.props.get((hwnd, self.text(name)), 0)

    def SetPropA(self, hwnd, name, value):
        self.props[(hwnd, self.text(name))] = value
        return 1

    def GetObjectA(self, font, size, buffer):
        assert font == FONT and size == 60
        self.mu.mem_write(buffer, struct.pack("<5i8s32s", -12, 6, 0, 0, 400, bytes(8), "굴림체".encode("cp949")))
        return 60

    def CreateFontIndirectA(self, logfont):
        height, width = struct.unpack("<2i", bytes(self.mu.mem_read(logfont, 8)))
        face = bytes(self.mu.mem_read(logfont + 28, 32)).split(b"\0")[0].decode("cp949")
        self.next_font += 1
        self.fonts[self.next_font] = (height, width, face)
        return self.next_font

    def DeleteObject(self, handle):
        self.deleted.append(handle)
        return 1

    def SendMessageA(self, hwnd, message, wparam, lparam):
        self.calls.append(("SendMessageA", hwnd, message, wparam, lparam))
        return 0

    def MoveWindow(self, *a):
        self.calls.append(("MoveWindow", *a))
        return 1

    def SetWindowPos(self, *a):
        self.calls.append(("SetWindowPos", *a))
        return 1

    def frame(self, x=430, y=120, w=176, h=24):
        """게임이 한 프레임에 하는 일: push 0,h,w,y,x,hwnd ; call (esi = 객체)."""
        mu = self.mu
        self.calls.clear()
        esp = STACK + 0x8000
        marker = 0x0BADF00D
        stack = struct.pack("<I6iI", 0x004A4EC6, EDIT, x, y, w, h, 0, marker)
        mu.mem_write(esp, stack)
        mu.mem_map(0x4A4000, 0x1000) if not getattr(self, "ret", None) else None
        self.ret = True
        mu.mem_write(0x4A4EC6, b"\xF4")
        mu.reg_write(x86.UC_X86_REG_ESP, esp)
        mu.reg_write(x86.UC_X86_REG_ESI, HEAP)
        for reg in (x86.UC_X86_REG_EBX, x86.UC_X86_REG_EDI, x86.UC_X86_REG_EBP):
            mu.reg_write(reg, 0x77770000 + reg)
        mu.emu_start(BASE, 0x4A4EC6, count=200000)
        assert mu.reg_read(x86.UC_X86_REG_EIP) == 0x4A4EC6
        assert mu.reg_read(x86.UC_X86_REG_ESP) == esp + 28, "stdcall: 인자 6개 + 돌아갈 주소"
        assert mu.reg_read(x86.UC_X86_REG_ESI) == HEAP
        for reg in (x86.UC_X86_REG_EBX, x86.UC_X86_REG_EDI, x86.UC_X86_REG_EBP):
            assert mu.reg_read(reg) == 0x77770000 + reg, "레지스터 보존"
        return list(self.calls)


@unittest.skipUnless(unicorn, "unicorn 없음")
class CodeTest(unittest.TestCase):
    def test_stretched(self):
        """640x480 → 1280x720 창 가득 (maintas=false): 가로 2배, 세로 1.5배."""
        m = Machine(ini={"maintas": "false"})
        calls = m.frame()
        self.assertEqual(calls[-1], ("SetWindowPos", EDIT, 0, 860, 180, 352, 36, 0x14))
        font = m.props[(EDIT, "ArenaEditFont")]
        self.assertEqual(m.fonts[font], (-18, 12, "굴림체"))
        self.assertIn(("SendMessageA", EDIT, 0x30, font, 1), calls)
        again = m.frame()                                               # 다음 프레임: 글꼴은 다시 만들지 않는다
        self.assertEqual(again, [("SetWindowPos", EDIT, 0, 860, 180, 352, 36, 0x14)])
        self.assertEqual(len(m.fonts), 1)

    def test_letterbox(self):
        """비율 유지(maintas=true): 960x720 을 가운데에 → 왼쪽 160 만큼 밀린다."""
        m = Machine(ini={"maintas": "true"})
        self.assertEqual(m.frame()[-1], ("SetWindowPos", EDIT, 0, 160 + 645, 180, 264, 36, 0x14))
        tall = Machine(client=(1024, 1024), ini={"maintas": "true"})    # 위아래 띠
        self.assertEqual(tall.frame(0, 0, 640, 480)[-1], ("SetWindowPos", EDIT, 0, 0, 128, 1024, 768, 0x14))

    def test_integer_scaling(self):
        m = Machine(client=(1920, 1080), ini={"boxing": "true"})        # 2배 = 1280x960 을 가운데에
        self.assertEqual(m.frame(0, 0, 640, 480)[-1], ("SetWindowPos", EDIT, 0, 320, 60, 1280, 960, 0x14))

    def test_no_scaling_is_untouched(self):
        """창 = 게임 해상도 (또는 cnc-ddraw 없이 전체 화면): 원래 MoveWindow 그대로."""
        m = Machine(client=(640, 480))
        self.assertEqual(m.frame(), [("MoveWindow", EDIT, 430, 120, 176, 24, 0)])
        self.assertEqual(m.fonts, {})

    def test_resize_makes_a_new_font_and_frees_the_old(self):
        m = Machine(ini={"maintas": "false"})
        m.frame()
        first = m.props[(EDIT, "ArenaEditFont")]
        m.client = (1920, 1080)
        m.frame()
        second = m.props[(EDIT, "ArenaEditFont")]
        self.assertNotEqual(first, second)
        self.assertEqual(m.deleted, [first])
        self.assertEqual(m.fonts[second][0], -27)
        m.client = (640, 480)                                           # 배율 1 로 돌아오면 원래 글꼴
        calls = m.frame()
        self.assertIn(("SendMessageA", EDIT, 0x30, FONT, 1), calls)
        self.assertEqual(m.deleted, [first, second])
        self.assertEqual(calls[-1][0], "MoveWindow")

    def test_relay_dll_is_started_once(self):
        m = Machine(ini={"maintas": "false"})
        m.frame()
        m.frame()
        self.assertEqual(m.relay_started, 1)
        without = Machine(relay_dll=False)                              # DLL 이 없어도 입력 칸은 그대로 맞춘다
        self.assertEqual(without.frame()[-1][0], "SetWindowPos")
        self.assertEqual(without.relay_started, 0)

    def test_missing_api_falls_back(self):
        m = Machine(missing={"SetWindowPos"})
        self.assertEqual(m.frame(), [("MoveWindow", EDIT, 430, 120, 176, 24, 0)])
        self.assertEqual(m.frame(), [("MoveWindow", EDIT, 430, 120, 176, 24, 0)])


if __name__ == "__main__":
    unittest.main()
