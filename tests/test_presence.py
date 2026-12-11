"""실시간 접속자: 하트비트 내용(익명 ID·게임만), 응답 해석, 종료 시 leave, 서버가 없을 때 표시 안 함."""
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena_core import presence  # noqa: E402
from arena_games import MODULES  # noqa: E402

RESPONSE = {"ok": True, "launcher": {"online": 3, "games": {}, "playing": {}},
            "servers": {"rakmu": {"online": 5, "ok": True}, "wanggun": {"online": None, "ok": False}}}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.got.append((body, self.headers.get("X-Arena-Token")))
        out = json.dumps(RESPONSE).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class FakeSettings(dict):
    def set(self, k, v):
        self[k] = v


class PresenceTest(unittest.TestCase):
    def setUp(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.srv.got = []
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/api/presence"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_beat_and_leave(self):
        s = FakeSettings()
        cid = presence.install_id(s)
        self.assertEqual(presence.install_id(s), cid)                  # 한 번 만들면 유지
        p = presence.Presence(lambda: self.url, lambda: "tok", cid, lambda: ("rhakmu", ["rhakmu"]))
        p.beat()
        body, token = self.srv.got[0]
        self.assertEqual(set(body), {"id", "game", "playing", "version"})  # 이름·계정·PC 정보 없음
        self.assertEqual((body["id"], body["game"], body["playing"], token), (cid, "rhakmu", ["rhakmu"], "tok"))
        self.assertEqual(p.launcher_online(), 3)
        self.assertEqual(p.server_online("rakmu"), 5)
        self.assertIs(p.server_online("wanggun"), False)                # 서버 확인 불가
        self.assertIsNone(p.server_online("samchun"))                   # 정보 없음
        self.assertTrue(p.has_servers())                                # → 사이트가 그 게임을 모름 ('● ?')
        p.stop()
        self.assertEqual(self.srv.got[-1][0], {"id": cid, "leave": True})

    def test_nickname_goes_with_the_beat(self):
        """채팅 창의 접속자 목록용: 하트비트에 채팅 닉네임(계정·PC 이름 아님)을 함께 보낸다."""
        p = presence.Presence(lambda: self.url, lambda: "", "a" * 32, lambda: ("mmyth", []), nick_fn=lambda: "용감한 곰 12")
        p.beat()
        body = self.srv.got[0][0]
        self.assertEqual(set(body), {"id", "game", "playing", "version", "nick"})
        self.assertEqual(body["nick"], "용감한 곰 12")

    def test_no_server_shows_nothing(self):
        p = presence.Presence(lambda: "http://127.0.0.1:9/api/presence", lambda: "", "a" * 32, lambda: ("x", []))
        p.beat()
        self.assertIsNone(p.launcher_online())
        self.assertFalse(p.has_servers())                               # 사이트 자체가 없음 → 숨김

    def test_every_game_has_server_key(self):
        """새 게임도 프리서버 접속자를 보여 주도록 server_key 를 정한다 (rtsarena <KEY>_ONLINE_URL)."""
        for cls in MODULES:
            if cls.external_server:                                    # 다른 분이 운영하는 서버 (조선의반격 ESL)
                self.assertIsNone(cls.server_key, cls.__name__)
                continue
            self.assertTrue(cls.server_key, f"{cls.__name__}.server_key 가 없습니다")


if __name__ == "__main__":
    unittest.main()


class SystemTrustTest(unittest.TestCase):
    def test_only_on_windows(self):
        from arena_core import net
        self.assertFalse(net.use_system_trust(windows=False))

    def test_windows_verifier_is_used(self):
        """새 PC 에서 CERTIFICATE_VERIFY_FAILED 가 나지 않게 HTTPS 확인을 Windows(truststore)에 맡긴다 — 검사는 끄지 않는다."""
        try:
            import truststore
        except ImportError:
            self.skipTest("truststore 없음")
        import ssl
        from arena_core import net
        try:
            self.assertTrue(net.use_system_trust(windows=True))
            ctx = ssl.create_default_context()
            self.assertIsInstance(ctx, truststore.SSLContext)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        finally:
            truststore.extract_from_ssl()
