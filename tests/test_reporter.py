"""에러리포트: 서버(rtsarena POST /api/reports)가 요구하는 형식과 오류 안내."""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena_core import reporter  # noqa: E402
from arena_core.settings import Settings  # noqa: E402

GOT = {}


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        GOT["token"] = self.headers.get("X-Arena-Token")
        GOT["report"] = json.loads(body)
        if self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            return
        ok = GOT["token"] == "tok"
        out = json.dumps({"ok": ok, "id": "20261129-110102-a1b2c3"} if ok else
                         {"ok": False, "message": "업로드 토큰이 맞지 않습니다"}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class ReporterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["LOCALAPPDATA"] = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def module(self):
        from arena_games.rhakmu import RhakMu
        m = RhakMu(Settings(), lambda: {"games": {}})
        m.report_sections = lambda: [{"name": "진단", "text": "PC 정보"}]   # 진단 수집은 엔진 테스트에서 검사
        return m

    def test_build_has_server_required_fields(self):
        r = reporter.build(self.module(), "error", "  멈췄어요 \n",
                           {"title": "실행 중단", "message": "msg", "traceback": "tb"})
        for key in ("app", "app_version", "created"):                       # rtsarena reports.REQUIRED
            self.assertTrue(r[key], key)
        self.assertEqual((r["game"], r["kind"], r["description"]), ("rhakmu", "error", "멈췄어요"))
        self.assertEqual(r["sections"][0]["name"], "진단")
        self.assertIn("통합런처 로그", r["sections"][-1]["name"])
        self.assertIn("실행 중단", reporter.preview_text(r))
        json.dumps(r, ensure_ascii=False)                                   # 직렬화 가능

    def test_send_ok_and_errors(self):
        r = reporter.build(self.module())
        self.assertEqual(reporter.send(r, self.url + "/api/reports", token="tok"), "20261129-110102-a1b2c3")
        self.assertEqual(GOT["token"], "tok")
        with self.assertRaisesRegex(RuntimeError, "토큰"):
            reporter.send(r, self.url + "/api/reports", token="bad")
        with self.assertRaisesRegex(RuntimeError, "NAS 업데이트"):
            reporter.send(r, self.url + "/missing", token="tok")
        with self.assertRaisesRegex(RuntimeError, "연결할 수 없습니다"):
            reporter.send(r, "http://127.0.0.1:9/api/reports", token="tok", timeout=2)


if __name__ == "__main__":
    unittest.main()
