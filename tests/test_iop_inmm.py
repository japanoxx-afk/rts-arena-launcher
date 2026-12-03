"""임팩트 오브 파워 _inmm.dll 설정 (arena_games/iop_inmm): 게임이 뜰 때 오류 창이 나오지 않게 레지스트리를 채운다."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_games import iop_inmm as M  # noqa: E402

REG = r'''Windows Registry Editor Version 5.00

[HKEY_CURRENT_USER\SOFTWARE\irori]

[HKEY_CURRENT_USER\SOFTWARE\irori\_inmm.dll]
"Version"=dword:00000238
"_inmmserv"="DOOGIE\\_inmmserv.exe"
"WA_Path"=""
"ErrDispLevel"=dword:00000002
"LogName"="_inmm.log"
"SE_Priority"=dword:00000001
"Enabled"=dword:00000001

[HKEY_CURRENT_USER\SOFTWARE\irori\_inmm.dll\Player]
"FileMask0"="*.wav"
"Player0"=dword:00000006
"default"=dword:00000002

[HKEY_CURRENT_USER\SOFTWARE\Other]
"Version"=dword:00000001
'''


class FakeRegistry:
    def __init__(self, keys=None):
        self.keys = {k: dict(v) for k, v in (keys or {}).items()}
        self.writes = []

    def read(self, key):
        return dict(self.keys[key]) if key in self.keys else None

    def write(self, key, name, value):
        self.keys.setdefault(key, {})[name] = value
        self.writes.append((key, name, value))


def game_ok(reg: FakeRegistry, game) -> str | None:
    """_inmm.dll 2.38 이 시작할 때 하는 검사 (0x10009190, 0x10009ae0) — 뜨는 오류 창 글, 없으면 None."""
    have = reg.read(M.KEY)
    if have is None:
        return "No registry information."
    version = have.get("Version")
    if not isinstance(version, int) or version < 0x235:
        return "Registry information is old."
    if version > 0x238:
        return "This _inmm.dll is old version."
    if not isinstance(have.get("Enabled"), int) or not isinstance(have.get("SE_Priority"), int):
        return "Registry information is invalid."
    if have["Enabled"] == 0:
        return None                                          # 조용히 끔
    if not 0 <= have["SE_Priority"] <= 3:
        return "The value of SE_Priority is invalid."
    server = have.get("_inmmserv")
    if not M._server_ok(game, server):
        return "Cannot execute _inmmserv.exe."
    return None


class InmmTest(unittest.TestCase):
    def setUp(self):
        self.game = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.game, True)
        (self.game / "_inmm.dll").write_bytes(b"MZ")
        (self.game / "DOOGIE").mkdir()
        (self.game / "DOOGIE" / "_inmmserv.exe").write_bytes(b"MZ")
        (self.game / "DOOGIE" / "_inmm.reg").write_bytes(b"\xff\xfe" + REG.encode("utf-16-le"))

    def test_parse_reg(self):
        got = M.parse_reg(REG)
        self.assertEqual(set(got), {M.KEY, M.PLAYER})
        self.assertEqual(got[M.KEY]["Version"], 0x238)
        self.assertEqual(got[M.KEY]["_inmmserv"], r"DOOGIE\_inmmserv.exe")
        self.assertEqual(got[M.KEY]["WA_Path"], "")
        self.assertEqual(got[M.PLAYER], {"FileMask0": "*.wav", "Player0": 6, "default": 2})
        self.assertEqual(M.wanted(self.game)[M.KEY]["DCDP_EmulatePositionFunc"], 1)      # .reg 에 없는 값은 기본값

    def test_new_pc_gets_everything(self):
        reg = FakeRegistry()
        self.assertEqual(game_ok(reg, self.game), "No registry information.")
        text = M.ensure(self.game, reg)
        self.assertIn("새로 만듦", text)
        self.assertIsNone(game_ok(reg, self.game))
        self.assertEqual(reg.keys[M.KEY]["Enabled"], 1)
        self.assertEqual(reg.keys[M.KEY]["_inmmserv"], M.SERVER)
        self.assertEqual(reg.keys[M.PLAYER]["Player0"], 6)
        self.assertEqual(set(reg.keys[M.KEY]), set(M.DEFAULTS[M.KEY]))
        reg.writes.clear()
        self.assertEqual(M.ensure(self.game, reg), "_inmm 설정 정상")                    # 두 번째는 아무것도 안 씀
        self.assertEqual(reg.writes, [])

    def test_partial_registry_is_the_reported_error(self):
        """사용자 PC: 키는 있는데 Enabled·SE_Priority 가 없음 → 'Registry information is invalid.'"""
        reg = FakeRegistry({M.KEY: {"Version": 0x238, "LogName": "my.log", "ErrDispLevel": 0}})
        self.assertEqual(game_ok(reg, self.game), "Registry information is invalid.")
        self.assertIn("고침", M.ensure(self.game, reg))
        self.assertIsNone(game_ok(reg, self.game))
        self.assertEqual(reg.keys[M.KEY]["LogName"], "my.log")                           # 이미 있던 값은 그대로
        self.assertEqual(reg.keys[M.KEY]["ErrDispLevel"], 0)

    def test_bad_values(self):
        for bad, message in (({"Version": 0x100}, "Registry information is old."),
                             ({"Version": 0x300}, "This _inmm.dll is old version."),
                             ({"SE_Priority": 9}, "The value of SE_Priority is invalid."),
                             ({"_inmmserv": r"C:\nowhere\_inmmserv.exe"}, "Cannot execute _inmmserv.exe."),
                             ({"Enabled": "yes"}, "Registry information is invalid.")):
            reg = FakeRegistry({M.KEY: {**M.DEFAULTS[M.KEY], **bad}, M.PLAYER: dict(M.DEFAULTS[M.PLAYER])})
            self.assertEqual(game_ok(reg, self.game), message, bad)
            M.ensure(self.game, reg)
            self.assertIsNone(game_ok(reg, self.game), bad)
            self.assertEqual([w[1] for w in reg.writes], list(bad))                      # 잘못된 값만 고침

    def test_valid_settings_of_another_game_are_kept(self):
        other = self.game / "elsewhere.exe"
        other.write_bytes(b"MZ")
        keys = {M.KEY: {**M.DEFAULTS[M.KEY], "_inmmserv": str(other), "Enabled": 0, "SE_Priority": 3, "Version": 0x235},
                M.PLAYER: dict(M.DEFAULTS[M.PLAYER])}
        reg = FakeRegistry(keys)
        self.assertEqual(M.ensure(self.game, reg), "_inmm 설정 정상")
        self.assertEqual(reg.writes, [])

    def test_without_player_program_music_is_switched_off_quietly(self):
        (self.game / "DOOGIE" / "_inmmserv.exe").unlink()
        reg = FakeRegistry()
        M.ensure(self.game, reg)
        self.assertEqual(reg.keys[M.KEY]["Enabled"], 0)
        self.assertIsNone(game_ok(reg, self.game))

    def test_not_applicable(self):
        (self.game / "_inmm.dll").unlink()
        reg = FakeRegistry()
        self.assertEqual(M.ensure(self.game, reg), "")
        self.assertEqual(reg.writes, [])
        self.assertIn("없음", M.status(self.game, reg))

    def test_status_line(self):
        reg = FakeRegistry()
        (self.game / "_inmm.dll").write_bytes(b"MZ")
        self.assertIn("설정 없음", M.status(self.game, reg))
        M.ensure(self.game, reg)
        line = M.status(self.game, reg)
        self.assertIn("Version=0x238", line)
        self.assertIn("있음", line)

    def test_module_runs_it_before_the_game(self):
        source = (ROOT / "arena_games" / "iop.py").read_text(encoding="utf-8")
        prepare = source[source.index("    def prepare_network(self)"):]
        self.assertIn("self._inmm(game)", prepare[:1200])


if __name__ == "__main__":
    unittest.main()
