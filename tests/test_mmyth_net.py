"""천년의신화 접속 주소 바꾸기 (arena_games/mmyth_net): hosts 파일 없이 실행 파일 안의 HQnet 주소를 통합런처 서버로."""
import os
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena_games import mmyth_net as net  # noqa: E402

REAL = [Path(p) for p in (os.environ.get("MMYTH_GAME_EXE", ""), "/mnt/user-data/uploads/MMyth107_Win_231023/MMyth.exe") if p]
REAL = next((p for p in REAL if p.is_file()), None)


def fake_exe() -> bytes:
    data = bytearray(0xE2000)
    for offset, size, original in (net.LOBBY_HOST, net.LOBBY_IP, net.CHAT_IP, net.CHAT_HOST):
        data[offset:offset + len(original)] = original
    struct.pack_into("<I", data, net.CHAT_HOST_REF, net.IMAGE_BASE + net.CHAT_HOST[0])
    for ref in net.LOBBY_HOST_REFS:
        struct.pack_into("<I", data, ref, net.IMAGE_BASE + net.LOBBY_HOST[0])
    for o in net.PORT_SITES:
        data[o:o + 6] = b"\x68" + struct.pack("<I", net.ORIGINAL_PORT) + b"\x89"
    return bytes(data)


class PatchTest(unittest.TestCase):
    def test_patch_and_restore(self):
        original = fake_exe()
        out = net.patched(original, "akansas.synology.me", "112.159.73.235")
        self.assertEqual(net.current(out), {"lobby_host": "akansas.synology.me", "lobby_ip": "112.159.73.235",
                                            "chat_ip": "112.159.73.235", "chat_uses_lobby_host": True,
                                            "ports": [6114, 6114]})
        self.assertEqual(net.current(net.patched(original, "a.b", "1.2.3.4", 7000))["ports"], [7000, 7000])
        self.assertEqual(net.current(original)["ports"], [6112, 6112])
        self.assertEqual(out[net.LOBBY_HOST[0] + 19], 0)                        # 20바이트 칸에 19글자 + 끝 표시
        self.assertEqual(net.patched(out, "akansas.synology.me", "112.159.73.235"), out)       # 다시 해도 같다
        self.assertEqual(net.patched(out, "10.0.0.5", "10.0.0.5")[net.LOBBY_HOST[0]:][:9], b"10.0.0.5\0")
        self.assertEqual(net.restored(out), original)
        self.assertEqual(len(out), len(original))

    def test_refuses_unknown_files_and_bad_names(self):
        with self.assertRaises(net.PatchError):
            net.patched(b"MZ" + bytes(100), "a.b", "1.2.3.4")
        other = bytearray(fake_exe())
        other[net.CHAT_HOST[0]] ^= 1                                           # 다른 판
        with self.assertRaises(net.PatchError):
            net.patched(bytes(other), "a.b", "1.2.3.4")
        with self.assertRaises(net.PatchError):
            net.patched(fake_exe(), "a-very-long-host-name.example", "1.2.3.4")       # 20글자 이상
        with self.assertRaises(ValueError):
            net.patched(fake_exe(), "a.b", "not-an-ip")

    @unittest.skipUnless(REAL, "원본 MMyth.exe 없음 (MMYTH_GAME_EXE)")
    def test_real_executable(self):
        data = REAL.read_bytes()
        self.assertTrue(net.supported(data))
        self.assertEqual(data[net.CHAT_HOST_REF - 1], 0x68)                    # push imm32 (gethostbyname 인자)
        out = net.patched(data, "akansas.synology.me", "112.159.73.235")
        self.assertEqual(sum(a != b for a, b in zip(data, out)) <= 20 + 16 + 16 + 4 + 4, True)
        self.assertEqual(net.current(out)["ports"], [net.PORT, net.PORT])
        self.assertEqual(net.restored(out), data)


if __name__ == "__main__":
    unittest.main()
