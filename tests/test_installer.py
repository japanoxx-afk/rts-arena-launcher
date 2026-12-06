"""설치형 배포: 폴더형 빌드, 설치 프로그램 스크립트, 자체 업데이트(설치 프로그램을 받아 조용히 실행), 예전 단일 exe 정리."""
import hashlib
import os
import re
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock
os.environ.setdefault("ARENA_TEST_FILE_URLS", "1")   # 시험은 file:// 로 받기를 흉내 (unittest 로 돌 때도 — conftest 는 pytest 만)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_core import updater  # noqa: E402
from tools import release_meta  # noqa: E402


class BuildFilesTest(unittest.TestCase):
    def test_spec_builds_a_folder(self):
        spec = (ROOT / "RTSArena.spec").read_text(encoding="utf-8")
        self.assertIn("exclude_binaries=True", spec)
        self.assertIn("COLLECT(exe, a.binaries, a.datas", spec)
        self.assertNotIn("EXE(pyz, a.scripts, a.binaries, a.datas", spec)      # 단일 파일 exe 가 아니다

    def test_installer_script(self):
        raw = (ROOT / "installer" / "RTSArena.iss").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM (한글 문구)")
        iss = raw.decode("utf-8-sig")
        self.assertIn("PrivilegesRequired=lowest", iss)                         # 관리자 권한 없이 설치
        self.assertIn(r"DefaultDirName={localappdata}\Programs\RTS-Arena", iss)
        self.assertIn(r'Source: "..\dist\RTS-Arena\*"', iss)
        self.assertIn("OutputBaseFilename=RTS-Arena-Setup", iss)
        self.assertIn(f"CheckForMutexes('{updater.MUTEX_NAME}')", iss)          # 런처와 같은 이름
        self.assertIn('--installed-from ""{srcexe}""', iss)
        self.assertRegex(iss, r"AppId=\{\{[0-9A-F-]{36}\}")
        self.assertIn(r'Name: "{app}\_internal"', iss)                          # 업데이트 때 옛 프로그램 파일 정리
        # 설치 폴더와 설정 폴더(%LOCALAPPDATA%\RTS-Arena)는 다른 곳
        self.assertNotIn(r"DefaultDirName={localappdata}\RTS-Arena", iss)

    def test_workflow_builds_tests_and_publishes_the_installer(self):
        wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        for text in ("installer\\RTSArena.iss", "'/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOLAUNCH'",
                     "gh release create $env:TAG dist/RTS-Arena-Setup.zip dist/RTS-Arena-Setup.exe dist/RTS-Arena.exe",
                     "Compress-Archive -Path dist/RTS-Arena-Setup.exe -DestinationPath dist/RTS-Arena-Setup.zip",
                     "Get-Item dist/RTS-Arena-Setup.exe", f"OpenExisting('{updater.MUTEX_NAME}')"):
            self.assertIn(text, wf)

    def test_catalog_points_at_the_installer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "arena.json"
            path.write_text('{"games": {}}', encoding="utf-8")
            with mock.patch.object(release_meta, "CATALOG", path):
                release_meta.catalog("9.9.9", 123, "AB" * 32)
            text = path.read_text(encoding="utf-8")
        self.assertIn("/releases/download/v9.9.9/RTS-Arena-Setup.exe", text)
        self.assertIn('"arena_size": 123', text)
        self.assertIn("ab" * 32, text)

    def test_catalog_can_point_at_the_nas_copy(self):
        """옛 런처가 GitHub 인증서를 확인하지 못하는 PC 용: arena_mirror 가 있으면 NAS 사본 (rtsarena /download/arena)."""
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "arena.json"
            path.write_text('{"arena_version": "9.9.8", "games": {}}', encoding="utf-8")
            with mock.patch.object(release_meta, "CATALOG", path):
                url = release_meta.set_mirror("https://akansas.synology.me/download/arena/")
                self.assertEqual(url, "https://akansas.synology.me/download/arena/v9.9.8/RTS-Arena-Setup.exe")
                release_meta.catalog("9.9.9", 123, "AB" * 32)              # 다음 배포도 사본 주소
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(data["arena_url"], "https://akansas.synology.me/download/arena/v9.9.9/RTS-Arena-Setup.exe")
                self.assertIn("/releases/download/v9.9.9/", data["arena_url_github"])
                release_meta.set_mirror("off")
                self.assertIn("github.com", json.loads(path.read_text(encoding="utf-8"))["arena_url"])


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.app = self.tmp / "Programs" / "RTS-Arena"
        (self.app / "_internal").mkdir(parents=True)
        self.exe = self.app / "RTS-Arena.exe"
        self.exe.write_bytes(b"MZ")
        self.data = self.tmp / "data"
        self.payload = b"MZ" + os.urandom(64)
        self.catalog = {"arena_version": "9.9.9", "arena_url": "https://github.com/japanoxx-afk/rts-arena-launcher/releases/download/v9.9.9/RTS-Arena-Setup.exe",
                        "arena_size": len(self.payload), "arena_sha256": hashlib.sha256(self.payload).hexdigest()}
        self.patches = [mock.patch.object(sys, "frozen", True, create=True),
                        mock.patch.object(sys, "executable", str(self.exe)),
                        mock.patch.object(updater, "update_dir", lambda: self.data / "update")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def fake_download(self, url, dest, progress=None, expected_size=0, sha256=""):
        self.assertEqual((url, expected_size, sha256),
                         (self.catalog["arena_url"], len(self.payload), self.catalog["arena_sha256"]))
        Path(dest).write_bytes(self.payload)
        return Path(dest)

    def test_update_runs_the_downloaded_installer_silently(self):
        with mock.patch.object(updater, "download", side_effect=self.fake_download), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            setup = updater.apply_arena_update(self.catalog)
        self.assertEqual(setup, self.data / "update" / "RTS-Arena-Setup-9.9.9.exe")
        self.assertEqual(setup.read_bytes(), self.payload)
        args = popen.call_args[0][0]
        self.assertEqual(args, [str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={self.app}"])
        self.assertEqual(self.exe.read_bytes(), b"MZ")                        # 런처가 자기 exe 를 바꿔치기하지 않는다
        self.assertFalse(list(self.app.glob("*.old")) + list(self.app.glob("*.new.exe")))

    def test_not_an_executable_is_refused(self):
        self.payload = b"<html>"
        self.catalog.update(arena_size=6, arena_sha256=hashlib.sha256(self.payload).hexdigest())
        with mock.patch.object(updater, "download", side_effect=self.fake_download), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            with self.assertRaises(RuntimeError):
                updater.apply_arena_update(self.catalog)
        popen.assert_not_called()
        self.assertFalse(list((self.data / "update").glob("*.exe")))

    def test_cleanup_removes_downloaded_installers(self):
        folder = self.data / "update"
        folder.mkdir(parents=True)
        (folder / "RTS-Arena-Setup-1.0.26.exe").write_bytes(b"MZ")
        (self.app / "RTS-Arena.exe.old").write_bytes(b"MZ")
        updater.cleanup_old_binaries()
        self.assertEqual(list(folder.iterdir()), [])
        self.assertFalse((self.app / "RTS-Arena.exe.old").exists())
        self.assertTrue(updater.is_installed())

    def test_old_single_exe_is_retired_after_migration(self):
        """예전 런처가 자기 자리에 놓고 실행한 설치 프로그램(RTS-Arena.exe + RTS-Arena.exe.old)은 지운다."""
        desk = self.tmp / "Desktop"
        desk.mkdir()
        (desk / "RTS-Arena.exe").write_bytes(b"MZ setup")
        (desk / "RTS-Arena.exe.old").write_bytes(b"MZ old launcher")
        gone = updater.retire_single_exe(desk / "RTS-Arena.exe", tries=1, wait=0)
        self.assertEqual(len(gone), 2)
        self.assertEqual(list(desk.iterdir()), [])

    def test_other_installers_are_left_alone(self):
        down = self.tmp / "Downloads"
        down.mkdir()
        for name in ("RTS-Arena-Setup.exe", "RTS-Arena.exe"):                  # 직접 받은 설치 프로그램 (옆에 .old 없음)
            (down / name).write_bytes(b"MZ")
            self.assertEqual(updater.retire_single_exe(down / name, tries=1, wait=0), [])
        (self.app / "RTS-Arena.exe.old").write_bytes(b"x")                     # 설치 폴더의 런처 자신은 지우지 않는다
        self.assertEqual(updater.retire_single_exe(self.exe, tries=1, wait=0), [])
        self.assertEqual(len(list(down.iterdir())), 2)
        self.assertTrue(self.exe.exists())


class MutexTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows")
    def test_mutex_is_visible(self):
        import ctypes
        updater.hold_running_mutex()
        handle = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, updater.MUTEX_NAME)   # SYNCHRONIZE
        self.assertTrue(handle)
        ctypes.windll.kernel32.CloseHandle(handle)

    def test_harmless_elsewhere(self):
        updater.hold_running_mutex()


if __name__ == "__main__":
    unittest.main()


class UpdateSourceTest(unittest.TestCase):
    """카탈로그가 바꿔치기돼도 엉뚱한 실행 파일을 받지 않는다 (2026-12-06 보안 점검)."""

    def test_update_source_rules(self):
        good = {"arena_version": "1.2.3", "arena_url": "https://github.com/japanoxx-afk/rts-arena-launcher/releases/x.exe",
                "arena_sha256": "a" * 64}
        self.assertEqual(updater.check_update_source(good), "")
        self.assertEqual(updater.check_update_source({**good, "arena_url": "https://akansas.synology.me/download/arena/v1/x.exe"}), "")
        for bad in ({"arena_url": "http://github.com/x.exe"}, {"arena_url": "https://evil.example/x.exe"},
                    {"arena_url": "https://github.com.evil.example/x.exe"}, {"arena_sha256": ""},
                    {"arena_sha256": "zz"}, {"arena_version": "1.0/../../x"}):
            self.assertTrue(updater.check_update_source({**good, **bad}), bad)
        self.assertIsNone(updater.arena_update_available({**good, "arena_version": "99.0", "arena_sha256": ""}))

    def test_download_refuses_plain_http_and_downgrade_redirects(self):
        from arena_core import net
        with self.assertRaises(net.DownloadError):
            net.download("http://akansas.synology.me/x.zip", Path(tempfile.mkdtemp()) / "x.zip")
        handler = net._HttpsOnlyRedirect()
        req = urllib.request.Request("https://github.com/a")
        with self.assertRaises(urllib.error.HTTPError):
            handler.redirect_request(req, None, 302, "Found", {}, "http://github.com/b")
        self.assertIsNotNone(handler.redirect_request(req, None, 302, "Found", {}, "https://objects.githubusercontent.com/b"))
