"""설치 파이프라인 테스트: 다운로드(file://) → 압축 해제(한글 CP949 이름) → 게임 폴더 탐색.

    python -m unittest discover tests
"""
import sys
import tempfile
import unittest
import os
import zipfile
from pathlib import Path
os.environ.setdefault("ARENA_TEST_FILE_URLS", "1")   # 시험은 file:// 로 받기를 흉내 (unittest 로 돌 때도 — conftest 는 pytest 만)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena_core.installer import InstallError, extract, find_dir_with, game_target, plan  # noqa: E402
from arena_core.net import download, is_synology_share  # noqa: E402
from arena_core.updater import version_key  # noqa: E402

REQ = ["Launcher.exe", "Rhakmu.exe"]


class _Cp949Info(zipfile.ZipInfo):
    """윈도우 압축 도구처럼 UTF-8 플래그 없이 CP949 바이트로 이름을 저장."""

    def _encodeFilenameFlags(self):
        return self.filename.encode("cp437"), self.flag_bits & ~0x800


def cp949_info(name):
    return _Cp949Info(name.encode("cp949").decode("cp437"))


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_wrapped_korean_zip(self):
        src = self.root / "setup.zip"
        with zipfile.ZipFile(src, "w") as z:
            for n, d in [("라크무/Launcher.exe", b"MZ1"), ("라크무/Rhakmu.exe", b"MZ2"),
                         ("라크무/DATA/맵/테스트.rkm", b"x" * 5000)]:
                z.writestr(cp949_info(n), d)
        got = []
        zip_path = download(src.as_uri(), self.root / "dl" / "rhakmu_setup.zip",
                            lambda d, t, m: got.append(d), expect_zip=True)
        downloads = self.root / "Downloads"
        target, top, _ = plan(zip_path, downloads, "RhakMu")
        self.assertEqual((target, top), (downloads, "라크무"))
        extract(zip_path, target)
        self.assertEqual(find_dir_with(target / top, REQ).resolve(), (downloads / "라크무").resolve())
        self.assertTrue((downloads / "라크무" / "DATA" / "맵" / "테스트.rkm").is_file())

    def test_flat_zip_gets_own_folder(self):
        src = self.root / "flat.zip"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("Launcher.exe", b"1")
            z.writestr("Rhakmu.exe", b"2")
            z.writestr("Data/a.txt", b"3")
        target, top, _ = plan(src, self.root / "Downloads", "RhakMu")
        self.assertEqual((target, top), (self.root / "Downloads" / "RhakMu", None))
        extract(src, target)
        self.assertIsNotNone(find_dir_with(target, REQ))

    def test_game_folder_under_rtsarena(self):
        """설치 = Downloads\\rtsarena\\<게임 폴더>. ZIP 을 감싼 폴더는 벗기고, 흩어진 ZIP 은 그대로."""
        root = self.root / "Downloads" / "rtsarena"
        wrapped = self.root / "w.zip"
        with zipfile.ZipFile(wrapped, "w") as z:
            z.writestr(cp949_info("Samchun2/3kd2.exe"), b"MZ")
            z.writestr(cp949_info("Samchun2/MAP/맵.map"), b"m")
            z.writestr("Samchun2/SAVE/", b"")
        target, top = game_target(wrapped, root, "Samchun2")
        self.assertEqual((target, top), (root / "Samchun2", "Samchun2"))
        extract(wrapped, target, strip=top)
        self.assertTrue((root / "Samchun2" / "3kd2.exe").is_file())
        self.assertTrue((root / "Samchun2" / "MAP" / "맵.map").is_file())
        self.assertTrue((root / "Samchun2" / "SAVE").is_dir())
        self.assertFalse((root / "Samchun2" / "Samchun2").exists())
        self.assertEqual(find_dir_with(target, ["3kd2.exe"]), target)
        other = self.root / "o.zip"                                          # 다른 이름으로 감싼 ZIP 도 게임 폴더로
        with zipfile.ZipFile(other, "w") as z:
            z.writestr("WangGun_Win_221105/WangGun.exe", b"MZ")
        target, top = game_target(other, root, "WangGun")
        extract(other, target, strip=top)
        self.assertTrue((root / "WangGun" / "WangGun.exe").is_file())
        flat = self.root / "f.zip"
        with zipfile.ZipFile(flat, "w") as z:
            z.writestr("Rhakmu.exe", b"MZ")
            z.writestr("DATA/a", b"1")
        target, top = game_target(flat, root, "RhakMu")
        self.assertIsNone(top)
        extract(flat, target, strip=top)
        self.assertTrue((root / "RhakMu" / "DATA" / "a").is_file())

    def test_default_root(self):
        from arena_core.paths import default_install_root
        old = os.environ.get("USERPROFILE")
        os.environ["USERPROFILE"] = str(self.root)
        try:
            self.assertEqual(default_install_root(), self.root / "Downloads" / "rtsarena")
        finally:
            if old is None:
                os.environ.pop("USERPROFILE")
            else:
                os.environ["USERPROFILE"] = old

    def test_zip_slip_blocked(self):
        src = self.root / "evil.zip"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("../evil.txt", b"x")
        with self.assertRaises(InstallError):
            extract(src, self.root / "out")
        self.assertFalse((self.root / "evil.txt").exists())

    def test_non_zip_rejected(self):
        src = self.root / "page.html"
        src.write_text("<html>not found</html>")
        with self.assertRaises(Exception):
            download(src.as_uri(), self.root / "x.zip", expect_zip=True)

    def test_synology_session_filename(self):
        from arena_core.net import _find_filename
        sample = 'SYNO.SDS.Session = {\n   "enable_logo" : false,\n   "filename" : "RhakMu.zip",\n   "footer_msg" : ""\n};'
        self.assertEqual(_find_filename(sample), "RhakMu.zip")
        self.assertIsNone(_find_filename("<html>no name</html>"))

    def test_synology_public_share_page_with_login_box(self):
        """DSM 7 공유 페이지에는 공개 링크여도 NAS 로그인 칸(type=password)이 있다 → 비밀번호 공유로 오인하면 안 된다
        (2026-12-02 임팩트 오브 파워 IOP_Win.zip 설치 실패)."""
        import io
        import urllib.error
        from arena_core.net import DownloadError, resolve_synology
        page = ('<html><div id="login_iframe"><input type="text" id="login_username" name="username" />'
                '<input type="password" class="x-form-text" id="login_passwd" name="passwd" /></div></html>')
        session = 'SYNO.SDS.Session = {\n   "filename" : "IOP_Win.zip",\n   "isLogined" : false\n};'

        class Opener:
            def __init__(self, api):
                self.api = api

            def open(self, url, timeout=None):
                if "/webapi/" in url:
                    if self.api is None:
                        raise urllib.error.URLError("no api")
                    return io.BytesIO(self.api.encode())
                return io.BytesIO(page.encode() if "protect" not in url else
                                  (page + '<div class="sharing-password">').encode())

        url = "https://akansas.synology.me:5001/sharing/WASQj8cDc"
        self.assertEqual(resolve_synology(url, Opener(session)),
                         "https://akansas.synology.me:5001/fsdownload/WASQj8cDc/IOP_Win.zip")
        self.assertEqual(resolve_synology(url, Opener(None)),              # 이름을 못 찾아도 막지 않는다
                         "https://akansas.synology.me:5001/fsdownload/WASQj8cDc/")
        with self.assertRaises(DownloadError):                              # 진짜 비밀번호 공유 표시가 있을 때만
            resolve_synology("https://akansas.synology.me:5001/sharing/protect1", Opener(None))

    def test_helpers(self):
        self.assertTrue(is_synology_share("https://akansas.synology.me:5001/sharing/TQcoAipwf"))
        self.assertFalse(is_synology_share("https://example.com/files/setup.zip"))
        self.assertGreater(version_key("0.9115"), version_key("0.9033"))
        self.assertGreater(version_key("0.10"), version_key("0.9"))


if __name__ == "__main__":
    unittest.main()
