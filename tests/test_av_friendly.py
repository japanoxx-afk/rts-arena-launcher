"""백신이 의심하는 동작을 하지 않는다: 숨긴 PowerShell·tasklist, 게임을 켤 때마다 netsh, UPX, 속성 없는 exe."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_core import portmap, procs  # noqa: E402


class ProcsTest(unittest.TestCase):
    LIST = [(4, "System"), (100, "RHAKMU.EXE"), (200, "notepad.exe"), (300, "Launcher.exe")]

    def test_running_by_name(self):
        got = procs.running(("Rhakmu.exe", "Launcher.exe"), lister=lambda: self.LIST)
        self.assertEqual(got, [(100, "RHAKMU.EXE"), (300, "Launcher.exe")])
        self.assertEqual(procs.running(("iop.exe",), lister=lambda: self.LIST), [])

    def test_running_in_folder(self):
        here = os.path.abspath("game")
        paths = {100: os.path.join(here, "Rhakmu.exe"), 300: os.path.join(os.path.abspath("other"), "Launcher.exe")}
        got = procs.running_in(("Rhakmu.exe", "Launcher.exe"), here, lister=lambda: self.LIST, path_of=paths.get)
        self.assertEqual(got, [(100, "RHAKMU.EXE")])
        # 경로를 못 읽은 프로세스는 '켜져 있음' 으로 본다 (원본 확인과 같은 기준)
        got = procs.running_in(("Launcher.exe",), here, lister=lambda: self.LIST, path_of=lambda pid: "")
        self.assertEqual(got, [(300, "Launcher.exe")])

    @unittest.skipUnless(os.name == "nt", "Windows API")
    def test_real_snapshot_sees_this_process(self):
        me = os.path.basename(sys.executable)
        self.assertIn(os.getpid(), [pid for pid, _ in procs.running((me,))])
        self.assertTrue(procs._path(os.getpid()).lower().endswith(me.lower()))


class RhakmuChecksTest(unittest.TestCase):
    def test_no_program_is_started_to_check_the_game(self):
        try:
            from arena_games import rhakmu_engine
            rhakmu_engine.core()
        except Exception as exc:  # noqa: BLE001 — tkinter 없는 환경
            self.skipTest(str(exc))
        import minimap_patch
        import viewport_patch
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("프로그램을 띄우면 안 된다")), \
                mock.patch.object(procs, "_snapshot", return_value=[(1, "explorer.exe")]), \
                mock.patch.object(procs, "WINDOWS", True):
            minimap_patch.ensure_closed(Path(tempfile.gettempdir()) / "Rhakmu.exe")
            viewport_patch.ensure_closed()
        with mock.patch.object(procs, "_snapshot", return_value=[(7, "Rhakmu.exe")]), \
                mock.patch.object(procs, "_path", return_value=""), mock.patch.object(procs, "WINDOWS", True):
            with self.assertRaises(RuntimeError):
                viewport_patch.ensure_closed()
            with self.assertRaises(RuntimeError):
                minimap_patch.ensure_closed(Path(tempfile.gettempdir()) / "Rhakmu.exe")


class IopPowershellTest(unittest.TestCase):
    def setUp(self):
        try:
            from arena_games import iop_engine
            iop_engine.window_class()
        except Exception as exc:  # noqa: BLE001
            self.skipTest(str(exc))
        self.engine = iop_engine

    def test_diagnostics_do_not_start_powershell(self):
        import iop_diagnostics
        import iop_http
        self.assertFalse(self.engine.POWERSHELL_DIAGNOSTICS)
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("PowerShell 을 띄우면 안 된다")):
            out = iop_diagnostics.powershell("Get-Process")
            self.assertEqual((out["exit_code"], out["output"]), (0, ""))
            with self.assertRaises(OSError):
                iop_http.powershell_fetch("https://raw.githubusercontent.com/japanoxx-afk/iop/main/x")
            class WinOS:                                                # os.name 만 Windows 로 (경로 처리는 그대로)
                name = "nt"

                def __getattr__(self, key):
                    return getattr(os, key)
            with tempfile.TemporaryDirectory() as game, mock.patch.object(iop_diagnostics, "os", WinOS()):
                iop_diagnostics.snapshot(game, pid=1234)                # 게임을 띄울 때 하는 진단 전체

    def test_can_be_switched_on(self):
        import iop_diagnostics
        self.engine.POWERSHELL_DIAGNOSTICS = True
        try:
            done = mock.Mock(returncode=0, stdout=b"ok", stderr=b"")
            with mock.patch.object(subprocess, "run", return_value=done) as run:
                self.assertEqual(iop_diagnostics.powershell("x")["output"], "ok")
                self.assertEqual(run.call_args[0][0][0], "powershell.exe")
        finally:
            self.engine.POWERSHELL_DIAGNOSTICS = False


class FirewallTest(unittest.TestCase):
    def test_netsh_runs_once_per_rule(self):
        tmp = Path(tempfile.mkdtemp())
        calls = []

        def run(cmd, **kw):
            calls.append(cmd[3])
            return mock.Mock(returncode=1 if cmd[3] == "show" else 0)
        with mock.patch.object(portmap, "_known_rules_path", return_value=tmp / "rules.json"), \
                mock.patch.object(os, "name", "nt"), mock.patch.object(subprocess, "run", side_effect=run):
            self.assertIn("추가", portmap.firewall_allow("UDP", 6112, "RTS-Arena"))
            self.assertEqual(calls, ["show", "add"])
            self.assertIn("있음", portmap.firewall_allow("UDP", 6112, "RTS-Arena"))
            self.assertEqual(calls, ["show", "add"])                     # 다음부터는 netsh 를 띄우지 않는다
            portmap.firewall_allow("TCP", 4801, "RTS-Arena")
            self.assertEqual(calls, ["show", "add", "show", "add"])
        self.assertEqual(json.loads((tmp / "rules.json").read_text(encoding="utf-8")),
                         ["RTS-Arena TCP 4801", "RTS-Arena UDP 6112"])

    def test_failed_rule_is_tried_again(self):
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(portmap, "_known_rules_path", return_value=tmp / "rules.json"), \
                mock.patch.object(os, "name", "nt"), \
                mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1)) as run:
            self.assertIn("실패", portmap.firewall_allow("UDP", 6112, "RTS-Arena"))
            portmap.firewall_allow("UDP", 6112, "RTS-Arena")
            self.assertEqual(run.call_count, 4)


class BuildTest(unittest.TestCase):
    def test_exe_has_properties_and_is_not_packed(self):
        spec = (ROOT / "RTSArena.spec").read_text(encoding="utf-8")
        self.assertIn("upx=False", spec)
        self.assertNotIn("upx=True", spec)
        self.assertIn("version=version_info", spec)
        for field in ("CompanyName", "FileDescription", "ProductName", "OriginalFilename", "FileVersion"):
            self.assertIn(field, spec)

    def test_launcher_code_starts_no_hidden_shells(self):
        """통합런처 자체 코드(옮겨 온 원본 제외)는 PowerShell·cmd·tasklist·taskkill·reg 를 띄우지 않는다. netsh 는 portmap 한 곳."""
        bad = re.compile(r"""["'](powershell(\.exe)?|cmd(\.exe)?|tasklist|taskkill(\.exe)?|reg(\.exe)?|wmic|schtasks)["']""", re.I)
        files = [ROOT / "arena.py", ROOT / "arena_ui.py", *sorted((ROOT / "arena_core").glob("*.py")),
                 *sorted((ROOT / "arena_games").glob("*.py"))]
        hits = [f"{f.name}:{i}" for f in files for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
                if bad.search(line) and not line.lstrip().startswith("#")]
        self.assertEqual(hits, [])
        netsh = [f.name for f in files if '"netsh"' in f.read_text(encoding="utf-8")]
        self.assertEqual(netsh, ["portmap.py"])


if __name__ == "__main__":
    unittest.main()
