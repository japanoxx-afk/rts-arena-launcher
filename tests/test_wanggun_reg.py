"""태조왕건 설치 정보(레지스트리) — '게임 설치가 잘못 되었습니다. 다시 인스톨 하세요.' (2026-12-07 리포트 20261207-235834-b811c5)."""
import tempfile
import unittest
from pathlib import Path

from arena_games import wanggun_reg as R

REG = ('Windows Registry Editor Version 5.00\r\n\r\n[HKEY_LOCAL_MACHINE\\SOFTWARE\\TRIGGER\\WANG]\r\n"GamePath"="%path%"\r\n'
       '"GameVer"=dword:000003e8\r\n"TitleNO"="T-x"\r\n"GameSpeed"=dword:00000005\r\n')


class FakeRegistry:
    def __init__(self, values=None):
        self.values = values

    def read(self):
        return None if self.values is None else dict(self.values)

    def write(self, name, value):
        self.values = self.values or {}
        self.values[name] = value


class WangGunRegTest(unittest.TestCase):
    def game(self, reg=True):
        d = Path(tempfile.mkdtemp())
        (d / "WangGun.exe").write_bytes(b"MZ")
        if reg:
            (d / "DOOGIE").mkdir()
            (d / "DOOGIE" / "_WangGun.reg").write_bytes(REG.encode("utf-16"))
        return d

    def test_fills_missing_key_from_dggl_reg(self):
        game = self.game()
        reg = FakeRegistry()
        self.assertIn("GamePath", R.ensure(game, reg))
        self.assertEqual(reg.values["GamePath"], str(game))
        self.assertEqual((reg.values["GameVer"], reg.values["GameSpeed"], reg.values["TitleNO"]), (1000, 5, "T-x"))
        self.assertEqual(reg.values["BGM"], 7)                               # reg 에 없는 값은 DEFAULTS
        self.assertEqual(R.ensure(game, reg), "")                            # 두 번째는 할 일 없음

    def test_keeps_user_settings_and_fixes_wrong_path(self):
        game = self.game(reg=False)
        reg = FakeRegistry({"GamePath": "C:\\Program Files\\태조왕건", "GameSpeed": 3, "BGM": 0})
        done = R.ensure(game, reg)
        self.assertIn("예전 'C:\\\\Program Files\\\\태조왕건'", done)
        self.assertEqual((reg.values["GamePath"], reg.values["GameSpeed"], reg.values["BGM"]), (str(game), 3, 0))
        self.assertNotIn("TitleNO", reg.values)                              # 제품 번호는 저장소에 없음
        reg.values["GamePath"] = str(game).upper() + "\\"
        self.assertEqual(R.ensure(game, reg), "")                            # 대소문자·끝 \\ 만 다르면 같은 폴더

    def test_key_values_follow_the_game_folder(self):
        """다른 설치(정품 1.016)가 남긴 TitleNO·GameVer 는 이 폴더의 값으로 — wsk.dat 와 짝 (2026-12-09 CD-KEY 리포트)."""
        game = self.game()
        reg = FakeRegistry({"GamePath": str(game), "TitleNO": "OTHER", "CN": "9", "GameVer": 1016, "GameSpeed": 3})
        done = R.ensure(game, reg)
        self.assertEqual((reg.values["TitleNO"], reg.values["GameVer"], reg.values["GameSpeed"]), ("T-x", 1000, 3))
        self.assertEqual(reg.values["CN"], "9")                              # .reg 에 없는 값은 그대로
        self.assertNotIn("T-x", done)                                        # 기록에 제품 번호를 남기지 않음
        self.assertNotIn("OTHER", done)
        self.assertIn("TitleNO (게임 폴더 값으로)", done)
        self.assertEqual(R.ensure(game, reg), "")

    def test_not_a_game_folder(self):
        reg = FakeRegistry()
        self.assertEqual(R.ensure(Path(tempfile.mkdtemp()), reg), "")
        self.assertEqual(R.ensure(None, reg), "")
        self.assertIsNone(reg.values)

    def test_report_hides_product_number(self):
        self.assertIn("없음", R.report(FakeRegistry()))
        text = R.report(FakeRegistry({"GamePath": "D:\\WangGun", "TitleNO": "T-x", "CN": "1"}))
        self.assertIn("D:\\\\WangGun", text)
        self.assertNotIn("T-x", text)


if __name__ == "__main__":
    unittest.main()
