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
        out = json.dumps({"ok": ok, "id": "20261129-110102-a1b2c3", "share": "/r/20261129-110102-a1b2c3/" + "k" * 24} if ok else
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

    REAL = (Path("/mnt/user-data/uploads/85b6510e-20261129_154810_2N2_For_the_Dawn.rkr"),
            Path("/mnt/user-data/uploads/9fe883ba-20261129_154806_2N2_For_the_Dawn.rkr"))

    def fake_rkr(self, local, seed=71841215, cut=False):
        import gzip
        path = Path(self.tmp.name) / f"m{local}.rkr"
        head = {"format": 3, "date": "2026-11-29T15:48:10", "map": "Data\\Maps\\[2] For the Dawn.rkm",
                "players": [{"index": 0, "name": "aa", "race": 0}, {"index": 1, "name": "big", "race": 2}],
                "local": local, "seed": seed, "rules": {"turn_frames": 2}}
        lines = [json.dumps(head), json.dumps({"t": 0, "f": 0, "start": {"seed": seed}})]
        lines += [json.dumps({"t": f / 30, "f": f, "chk": [[f, 1, 2, 3, 4]]}) for f in range(0, 900, 30)]
        with gzip.open(path, "wt", encoding="utf-8") as g:
            g.write("\n".join(lines) + ("\n{\"t\": 3" if cut else "\n"))
        return path

    def test_replay_attached_with_match_key(self):
        import base64
        m = self.module()
        a, b = self.fake_rkr(0, cut=True), self.fake_rkr(1)
        ra = reporter.build(m, "desync", "튕김", None, a)
        rb = reporter.build(m, "desync", "무승부", None, b)
        self.assertEqual(ra["kind"], "desync")
        self.assertTrue(ra["match"]["key"])
        self.assertEqual(ra["match"]["key"], rb["match"]["key"])            # 두 PC 의 같은 경기 = 같은 키
        other = reporter.build(m, "desync", "", None, self.fake_rkr(2, seed=5))
        self.assertNotEqual(other["match"]["key"], ra["match"]["key"])
        att = ra["attachments"][0]
        self.assertEqual(base64.b64decode(att["data"]), a.read_bytes())
        summary = ra["sections"][0]
        self.assertEqual(summary["name"], "첨부한 경기 요약")
        self.assertIn("마지막 줄이 잘림", summary["text"])
        self.assertIn("정상 종료", rb["sections"][0]["text"])
        self.assertIn("turn_frames", summary["text"])
        self.assertIn("기록한 사람: aa", summary["text"])
        preview = reporter.preview_text(ra)
        self.assertIn("[첨부] m0.rkr", preview)
        self.assertNotIn(att["data"][:40], preview)                          # 미리보기에 base64 는 안 보임
        self.assertLess(len(json.dumps(ra)), 4 * 1024 * 1024)

    def test_no_replay_and_too_big(self):
        m = self.module()
        r = reporter.build(m, "other", "", None, None)
        self.assertEqual((r["attachments"], r["match"]), ([], None))
        big = self.fake_rkr(0)
        big.write_bytes(os.urandom(reporter.MAX_ATTACH_BYTES + 1))           # 깨진·큰 파일도 리포트는 감
        r = reporter.build(m, "desync", "", None, big)
        self.assertEqual(r["attachments"], [])
        self.assertIn("첨부하지 않음", r["sections"][0]["text"])
        self.assertIn("요약 실패", r["sections"][0]["text"])

    @unittest.skipUnless(REAL[0].is_file() and REAL[1].is_file(), "실제 리플레이 없음")
    def test_real_replays_pair(self):
        m = self.module()
        ka = reporter.build(m, "desync", "", None, self.REAL[0])
        kb = reporter.build(m, "desync", "", None, self.REAL[1])
        self.assertEqual(ka["match"]["key"], kb["match"]["key"])
        self.assertEqual(len(ka["attachments"]), 1)

    def test_send_ok_and_errors(self):
        r = reporter.build(self.module())
        sent = reporter.send(r, self.url + "/api/reports", token="tok")
        self.assertEqual(sent, "20261129-110102-a1b2c3")
        self.assertEqual(sent.share, self.url + "/r/20261129-110102-a1b2c3/" + "k" * 24)   # 분석 링크 = 리포트 서버 + 경로
        self.assertEqual(GOT["token"], "tok")
        with self.assertRaisesRegex(RuntimeError, "토큰"):
            reporter.send(r, self.url + "/api/reports", token="bad")
        with self.assertRaisesRegex(RuntimeError, "NAS 업데이트"):
            reporter.send(r, self.url + "/missing", token="tok")
        import tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as home, mock.patch.object(Path, "home", return_value=Path(home)):
            with self.assertRaisesRegex(RuntimeError, "연결할 수 없습니다(.|\n)*파일로 저장"):
                reporter.send(r, "http://127.0.0.1:9/api/reports", token="tok", timeout=2)
            saved = list((Path(home) / "Downloads").glob("RTS-Arena-error-report-*.json"))   # 못 보낸 리포트는 파일로
            self.assertEqual(len(saved), 1)
            self.assertEqual(json.loads(saved[0].read_text(encoding="utf-8"))["kind"], r["kind"])


if __name__ == "__main__":
    unittest.main()
