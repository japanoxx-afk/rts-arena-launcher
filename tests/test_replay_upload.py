"""리플레이 자동 업로드 (태조왕건 .wgr → rtsarena POST /api/wanggun/replays)."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena_core import replay_upload as ru  # noqa: E402

GOT = []
MODE = {"code": 200, "status": "created"}


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        GOT.append({"path": self.path, "token": self.headers.get("X-Arena-Token"),
                    "name": urllib.parse.unquote(self.headers.get("X-Filename", "")), "body": body})
        out = json.dumps({"ok": MODE["code"] == 200, "status": MODE["status"], "message": "m", "match": "abc"}).encode()
        self.send_response(MODE["code"])
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class UploadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        GOT.clear()
        MODE.update(code=200, status="created")
        self.tmp = Path(tempfile.mkdtemp())
        self.rep = self.tmp / "Replays"
        self.rep.mkdir()
        self.old = time.time() - 60

    def file(self, name, data=b"PK", age=60):
        p = self.rep / name
        p.write_bytes(data)
        os.utime(p, (time.time() - age, time.time() - age))
        return p

    def make(self, url=None, token="tok"):
        return ru.ReplayUploader("wanggun", lambda: [self.rep], ".wgr", url or self.url, lambda: token, self.tmp)

    def test_uploads_new_files_once(self):
        self.file("a.wgr", b"one")
        self.file("b.wgr", b"two")
        self.file("note.txt")
        self.file("old.wgr", age=10 * 86400)                                   # 처음 켤 때 3일보다 오래된 것은 안 올림
        self.file("writing.wgr", age=1)                                       # 막 쓰는 중
        u = self.make()
        done = u.run_once()
        self.assertEqual([n for n, _ in done], ["a.wgr", "b.wgr"])
        self.assertEqual(GOT[0]["path"], "/api/wanggun/replays")
        self.assertEqual((GOT[0]["token"], GOT[0]["name"], GOT[0]["body"]), ("tok", "a.wgr", b"one"))
        self.assertEqual(self.make().run_once(), [])                           # 기록이 남아 다시 안 올림
        self.assertIn("올린 파일 2개", u.describe())

    def test_rejected_is_final_server_error_retries(self):
        self.file("solo.wgr")
        MODE.update(code=422, status="rejected")
        u = self.make()
        u.run_once()
        self.assertEqual(u.run_once(), [])                                      # 혼자 한 경기: 다시 안 보냄
        self.file("x.wgr", b"x")
        MODE.update(code=500, status="error")
        u.run_once()
        MODE.update(code=200, status="merged")
        self.assertEqual([n for n, _ in u.run_once()], ["x.wgr"])               # 서버 오류는 다시 시도

    def test_token_error_stops(self):
        self.file("a.wgr")
        self.file("b.wgr", b"b")
        MODE.update(code=401, status="rejected")
        u = self.make(token="")
        self.assertEqual(len(u.run_once()), 1)
        self.assertTrue(u.blocked)
        self.assertEqual(u.run_once(), [])
        self.assertIn("토큰 없음", u.describe())

    def test_offline_retries(self):
        self.file("a.wgr")
        u = self.make(url="http://127.0.0.1:1")
        self.assertEqual(u.run_once(), [])
        self.assertIn("연결 실패", u.last)
        self.assertFalse(u.state["files"])


if __name__ == "__main__":
    unittest.main()


class IopUploadTest(UploadTest):
    test_uploads_new_files_once = test_rejected_is_final_server_error_retries = None
    test_token_error_stops = test_offline_retries = None

    """임팩트 오브 파워 .ioprep: 사람끼리 한 경기만 올린다 (LastReplay 와 Auto 의 같은 파일은 한 번)."""

    @staticmethod
    def ioprep(mode, kinds, salt=b""):
        import struct
        meta = json.dumps({"format": 1, "mode": mode, "players": [
            {"name": f"p{i}", "type": k} for i, k in enumerate(kinds)]}).encode()
        return b"IOPREP1\0" + struct.pack("<I", len(meta)) + meta + struct.pack("<I", 0) * 2 + salt

    def test_only_human_matches_are_uploaded(self):
        from arena_games.iop import ImpactOfPower
        auto = self.rep / "Auto"
        auto.mkdir()
        multi = self.ioprep(2, [4, 4, 6])
        self.file("LastReplay.ioprep", multi)
        self.file("Auto/2026-12-04 a vs b.ioprep", multi)                     # 같은 경기 (내용이 같다)
        self.file("single.ioprep", self.ioprep(1, [4, 1]))
        self.file("alone_online.ioprep", self.ioprep(2, [4, 1, 6]))
        self.file("broken.ioprep", b"junk")
        accept = ImpactOfPower.worth_uploading
        self.assertTrue(accept(self.rep / "LastReplay.ioprep"))
        self.assertFalse(accept(self.rep / "single.ioprep"))
        self.assertFalse(accept(self.rep / "alone_online.ioprep"))
        self.assertFalse(accept(self.rep / "broken.ioprep"))
        u = ru.ReplayUploader("iop", lambda: [self.rep, auto], ".ioprep", self.url, lambda: "tok", self.tmp, accept=accept)
        done = u.run_once()
        self.assertEqual(len(GOT), 1)                                         # 서버에는 한 번만
        self.assertEqual(GOT[0]["path"], "/api/iop/replays")
        self.assertEqual(sorted(r["status"] for _, r in done), ["created", "duplicate"])
        self.assertEqual(u.run_once(), [])
        self.assertEqual(len(GOT), 1)

    def test_module_wires_the_uploader_and_site_link(self):
        from arena_core.settings import Settings
        from arena_games.iop import ImpactOfPower
        from arena_games import MODULES
        cat = {"site_url": self.url, "games": {}}
        m = ImpactOfPower(Settings(), lambda: cat)
        up = m.uploader()
        self.assertEqual((up.endpoint, up.ext), (self.url + "/api/iop/replays", ".ioprep"))
        self.assertIs(up.accept, ImpactOfPower.worth_uploading)
        self.assertEqual(m.stats_url(), self.url + "/iop/")
        # 모든 게임: 전적 사이트 주소 = 사이트 / 게임 키 /
        urls = {x.id: x.stats_url() for x in (M(Settings(), lambda: cat) for M in MODULES) if x.available}
        self.assertEqual(urls, {"rhakmu": self.url + "/rakmu/", "wanggeon": self.url + "/wanggun/",
                                "cheonmyeong2": self.url + "/samchun/", "iop": self.url + "/iop/",
                                "mmyth": self.url + "/mmyth/", "esl": self.url + "/esl/",
                                "samguk": self.url + "/samguk/"})   # 삼국통일: 전적은 올린 리플레이로 만든다 (1.0.68)
        from arena_games.samguk import Samguk
        from arena_games import samguk_replay
        sg = Samguk(Settings(), lambda: cat).uploader()
        self.assertEqual((sg.endpoint, sg.ext), (self.url + "/api/samguk/replays", ".sgreplay"))
        self.assertIs(sg.accept, samguk_replay.worth_uploading)
        cat["games"] = {"iop": {"stats_url": "https://example.org/x"}}
        self.assertEqual(m.stats_url(), "https://example.org/x")
