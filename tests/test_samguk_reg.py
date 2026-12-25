"""삼국통일 설치 정보(레지스트리) — '게임을 먼저 설치 하셔야 합니다.' (SamKook.exe 0x4104E0)."""
import tempfile
import unittest
from pathlib import Path

from arena_games import samguk_reg as R

REG = ('Windows Registry Editor Version 5.00\r\n\r\n'
       '[HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\U2D_SAM]\r\n'
       '"DisplayName"="Up2Date - x"\r\n"InstallDirectory"="%path%"\r\n"CDDir"="."\r\n"SN"=dword:0000002a\r\n"KEY"=dword:00000007\r\n')


class FakeRegistry:
    def __init__(self, values=None):
        self.values = values

    def read(self):
        return None if self.values is None else dict(self.values)

    def write(self, name, value):
        self.values = self.values or {}
        self.values[name] = value


class SamgukRegTest(unittest.TestCase):
    def game(self, reg=True):
        d = Path(tempfile.mkdtemp())
        (d / "SamKook.exe").write_bytes(b"MZ")
        if reg:
            (d / "DOOGIE").mkdir()
            (d / "DOOGIE" / "_SamKook.reg").write_bytes(REG.encode("cp949"))
        return d

    def test_names_are_the_games(self):
        """게임이 여는 키·읽는 값 이름 (SamKook.exe 0x46313C·0x463108·0x4630F4·0x4630F0·0x4630EC)."""
        self.assertEqual(R.KEY, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\U2D_SAM")
        self.assertEqual(sorted(R.NEEDED), ["CDDir", "InstallDirectory", "KEY", "SN"])

    def test_fills_missing_key_from_dggl_reg(self):
        game = self.game()
        reg = FakeRegistry()
        text = R.ensure(game, reg)
        self.assertEqual(reg.values, {"InstallDirectory": str(game), "CDDir": ".", "SN": 42, "KEY": 7})   # DisplayName 은 넣지 않는다
        self.assertNotIn("42", text)                                       # 제품 번호는 글에 넣지 않는다
        self.assertIn("KEY (게임 폴더 값으로)", text)
        self.assertEqual(R.ensure(game, reg), "")                          # 두 번째는 할 일 없음
        self.assertEqual(R.missing(game, reg), [])

    def test_other_folder_is_redirected(self):
        """DGGL 사본을 가리키고 있으면 통합런처의 게임 폴더로 (맵·저장·리플레이 시작 상태가 엇갈리지 않게)."""
        game = self.game()
        reg = FakeRegistry({"InstallDirectory": r"C:\Old\SamKook_Win", "CDDir": ".", "SN": 42, "KEY": 7})
        text = R.ensure(game, reg)
        self.assertEqual(reg.values["InstallDirectory"], str(game))
        self.assertIn("예전", text)
        reg = FakeRegistry({"InstallDirectory": str(game).upper() + "\\", "CDDir": ".", "SN": 42, "KEY": 7})
        self.assertEqual(R.ensure(game, reg), "")                          # 같은 폴더 (대소문자·끝 \)

    def test_without_the_reg_file_existing_values_stay(self):
        game = self.game(reg=False)
        reg = FakeRegistry({"InstallDirectory": r"C:\Old", "CDDir": "D:", "SN": 1, "KEY": 2})
        R.ensure(game, reg)
        self.assertEqual(reg.values, {"InstallDirectory": str(game), "CDDir": "D:", "SN": 1, "KEY": 2})
        empty = FakeRegistry()
        R.ensure(game, empty)
        self.assertEqual(R.missing(game, empty), ["CDDir", "KEY", "SN"])    # 채울 값이 없다 → 모듈이 알린다

    def test_report_hides_the_numbers(self):
        game = self.game()
        reg = FakeRegistry()
        self.assertIn("키 없음", R.report(game, reg))
        R.ensure(game, reg)
        text = R.report(game, reg)
        self.assertIn("KEY 있음", text)
        self.assertIn("통합런처의 게임 폴더", text)
        self.assertNotIn("42", text)

    def test_module_stops_before_the_game_shows_its_error(self):
        """채울 값이 없으면 게임을 띄우지 않고 까닭을 알린다 (게임은 '먼저 설치' 창만 띄우고 끝난다)."""
        from unittest import mock
        from arena_games.base import NotReady
        from arena_games.samguk import Samguk
        game = self.game(reg=False)
        empty = FakeRegistry()
        with mock.patch.object(R, "default_registry", lambda: empty):
            with self.assertRaises(NotReady) as ctx:
                Samguk._install_info(game)
            self.assertIn("CDDir, KEY, SN", str(ctx.exception))
            full = self.game()
            Samguk._install_info(full)                                      # 게임 폴더에 reg 가 있으면 채우고 지나간다
        self.assertEqual(empty.values["InstallDirectory"], str(full))

    def test_not_a_game_folder(self):
        reg = FakeRegistry()
        self.assertEqual(R.ensure(tempfile.mkdtemp(), reg), "")
        self.assertIsNone(reg.values)


if __name__ == "__main__":
    unittest.main()
