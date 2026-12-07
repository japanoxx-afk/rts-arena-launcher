"""채팅 (arena_core/chat) · 트레이 아이콘 (arena_core/tray) · 닫을 때 동작.

채팅: 무작위 닉네임, 읽기·쓰기·접속 알림, 새 글 수, 서버가 다시 시작했을 때, 채팅 창.
트레이: Windows 에서 실제 숨은 창을 만들어 클릭·두 번째 실행 신호를 확인한다 (다른 OS 는 꺼짐 확인만)."""
import json
import os
import random
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena_core import chat as C  # noqa: E402
from arena_core import tray as T  # noqa: E402

ME = "a" * 32


class Handler(BaseHTTPRequestHandler):
    """rtsarena /api/chat 과 같은 규약의 작은 서버."""

    def reply(self, after):
        s = self.server
        try:
            after = int(after)
        except (TypeError, ValueError):
            after = None
        rows = s.rows[-50:] if after is None or after > len(s.rows) else [m for m in s.rows if m["n"] > after]
        self.send(200, {"ok": True, "room": s.room, "last": len(s.rows), "messages": rows})

    def send(self, code, obj):
        out = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        self.reply(self.path.partition("after=")[2] or None)

    def do_POST(self):
        s = self.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s.got.append(body)
        if s.fail:
            return self.send(429, {"ok": False, "message": s.fail})
        if body.get("event") == "enter":
            s.add("enter", body["nick"], f"{body['nick']} 님이 {body['game']} 배틀넷에 접속했습니다", body["game"])
        else:
            s.add("chat", body["nick"], body["text"])
        self.reply(body.get("after"))

    def log_message(self, *a):
        pass


class FakeSettings(dict):
    def set(self, k, v):
        self[k] = v


class ChatTest(unittest.TestCase):
    def setUp(self):
        self.srv = srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.rows, srv.got, srv.room, srv.fail = [], [], "r1", ""
        srv.add = lambda kind, nick, text, game="": srv.rows.append(
            {"n": len(srv.rows) + 1, "t": 1700000000, "kind": kind, "nick": nick, "text": text, "game": game})
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.settings = FakeSettings()
        self.chat = C.Chat(lambda: f"http://127.0.0.1:{srv.server_address[1]}/api/chat", ME,
                           lambda: C.nickname(self.settings))

    def tearDown(self):
        self.chat.stop()
        self.srv.shutdown()
        self.srv.server_close()

    def test_online_users_come_with_the_messages(self):
        base = {"ok": True, "room": "r1", "last": 0, "messages": []}
        self.chat._merge(base)                                                  # 옛 전적 사이트: users 없음
        self.assertIsNone(self.chat.users)
        seen = self.chat.version
        self.chat._merge({**base, "users": ["가", "나", 3]})
        self.assertEqual(self.chat.users, ["가", "나"])
        self.assertGreater(self.chat.version, seen)                             # 화면이 다시 그린다
        seen = self.chat.version
        self.chat._merge({**base, "users": ["가", "나"]})
        self.assertEqual(self.chat.version, seen)                               # 같으면 그대로

    def test_nickname_can_be_edited_and_is_kept(self):
        first = C.nickname(self.settings)                                       # 처음엔 무작위
        self.assertEqual(C.set_nickname(self.settings, "  천년의\n 신화  "), "천년의 신화")
        self.assertEqual(self.settings["chat_nick"], "천년의 신화")              # settings.json 에 저장
        self.assertEqual(C.nickname(self.settings), "천년의 신화")               # 다시 켜도(다시 읽어도) 그대로
        self.assertNotEqual(first, "천년의 신화")
        for bad in ("", "   ", "가" * 17):
            self.assertTrue(C.nick_problem(bad))
            with self.assertRaises(ValueError):
                C.set_nickname(self.settings, bad)
        self.assertIsNone(C.nick_problem("가" * 16))
        self.assertEqual(C.nickname(self.settings), "천년의 신화")               # 실패한 값은 저장되지 않는다
        self.assertNotEqual(C.nickname(self.settings, new=True), "천년의 신화")  # 다시 뽑기도 그대로 있다

    def test_random_nickname(self):
        nick = C.nickname(self.settings)
        self.assertEqual(nick, self.settings["chat_nick"])
        self.assertEqual(C.nickname(self.settings), nick)                       # 한 번 정하면 그대로
        self.assertLessEqual(len(nick), 16)
        self.assertRegex(nick, r"^\S+ \S+ \d\d$")
        longest = max(len(a) for a in C.ADJECTIVES) + max(len(a) for a in C.ANIMALS) + 4
        self.assertLessEqual(longest, 16)                                       # 서버가 16자에서 자른다
        self.assertGreater(len({C.random_nick(random.Random(i)) for i in range(50)}), 30)
        again = {C.nickname(self.settings, new=True) for _ in range(20)}
        self.assertGreater(len(again), 1)

    def test_read_write_unread(self):
        c, s = self.chat, self.srv
        s.add("chat", "옛 사람", "예전 글")
        c.fetch()
        self.assertEqual([m["text"] for m in c.snapshot()], ["예전 글"])
        self.assertEqual((c.unread(), c.take_fresh()), (0, []))                 # 처음 읽은 옛 글은 새 글이 아님
        c.send("  안녕하세요\n반갑습니다  ")
        self.assertEqual(s.got[-1], {"text": "안녕하세요 반갑습니다", "id": ME, "nick": C.nickname(self.settings),
                                     "after": 1})
        mine = c.snapshot()[-1]
        self.assertTrue(mine["mine"])
        self.assertEqual((c.unread(), c.take_fresh()), (0, []))                 # 내 글도 새 글이 아님
        s.add("chat", "날쌘 매 12", "어서 오세요")
        s.add("room", "", "라크무 배틀넷에 새 방이 만들어졌습니다 (지금 방 1개)", "rakmu")
        v = c.version
        c.fetch()
        self.assertGreater(c.version, v)
        self.assertEqual(c.unread(), 2)
        self.assertEqual([m["kind"] for m in c.take_fresh()], ["chat", "room"])
        c.mark_read()
        self.assertEqual(c.unread(), 0)
        v = c.version
        c.fetch()
        self.assertEqual(c.version, v)                                          # 새 글이 없으면 화면을 다시 그리지 않음
        c.send("x" * 500)
        self.assertEqual(len(s.got[-1]["text"]), C.MAX_TEXT)

    def test_enter_and_errors(self):
        c, s = self.chat, self.srv
        c.fetch()
        c.enter("iop")
        for _ in range(100):
            if s.got:
                break
            time.sleep(0.02)
        self.assertEqual((s.got[0]["event"], s.got[0]["game"]), ("enter", "iop"))
        s.fail = "너무 빨리 보냈습니다. 잠시 뒤에 다시 보내세요"
        with self.assertRaises(C.ChatError) as e:
            c.send("또")
        self.assertEqual(str(e.exception), s.fail)

    def test_server_restart_and_offline(self):
        c, s = self.chat, self.srv
        s.add("chat", "a", "1")
        s.add("chat", "a", "2")
        c.fetch()
        s.rows.clear()
        s.room = "r2"
        s.add("chat", "b", "다시 시작")
        c.fetch()
        self.assertEqual([m["text"] for m in c.snapshot()], ["다시 시작"])
        dead = C.Chat(lambda: "http://127.0.0.1:9/api/chat", ME, lambda: "n")
        dead.fetch()
        self.assertTrue(dead.error)
        self.assertEqual(dead.snapshot(), [])
        with self.assertRaises(C.ChatError):
            dead.send("hi")


try:
    import tkinter as tk
    _root = tk.Tk()
    _root.withdraw()
except Exception:  # noqa: BLE001 — 화면이 없는 환경
    _root = None


class FakeTray:
    def __init__(self, ok=True):
        self.hwnd, self.visible, self.ok, self.balloons, self.tooltip = (1 if ok else None), False, ok, [], ""

    def show(self):
        self.visible = self.ok
        return self.ok

    def hide(self):
        self.visible = False

    def balloon(self, title, text):
        self.balloons.append((title, text))

    def set_tooltip(self, text):
        self.tooltip = text

    def stop(self):
        pass


@unittest.skipIf(_root is None, "화면 없음")
class WindowTest(unittest.TestCase):
    """채팅 창과 닫기 동작 — ArenaApp 의 메서드를 가벼운 창에 붙여 확인한다."""

    def make_app(self, tray_ok=True):
        import arena

        class App(tk.Toplevel):
            px = staticmethod(lambda v: v)
            on_close, to_tray, show_from_tray = arena.ArenaApp.on_close, arena.ArenaApp.to_tray, arena.ArenaApp.show_from_tray
            open_chat, _chat_notify, _tray_menu = arena.ArenaApp.open_chat, arena.ArenaApp._chat_notify, arena.ArenaApp._tray_menu
            _toggle = arena.ArenaApp._toggle
            destroyed = False

            def destroy(self):
                self.destroyed = True

        app = App(_root)
        app.settings, app.tray, app.chat_window = FakeSettings(), FakeTray(tray_ok), None
        app.settings.get = lambda k, d=None: dict.get(app.settings, k, d)
        import queue
        app.events = queue.Queue()

        class P:
            launcher_online = staticmethod(lambda: 3)
            poke = staticmethod(lambda: None)
        app.presence = P()
        self.addCleanup(lambda: tk.Toplevel.destroy(app))
        return app, arena

    def test_close_asks_once_then_remembers(self):
        app, arena = self.make_app()
        answers = [(None, False), ("tray", True)]
        real, arena.ask_close = arena.ask_close, lambda master: answers.pop(0)
        try:
            app.update()
            app.on_close()                                   # 취소 → 그대로
            self.assertEqual((app.destroyed, app.state()), (False, "normal"))
            app.on_close()                                   # 트레이로 + 다음부터 묻지 않기
            self.assertEqual((app.destroyed, app.state(), app.tray.visible), (False, "withdrawn", True))
            self.assertEqual(app.settings["close_action"], "tray")
            self.assertEqual(len(app.tray.balloons), 1)      # 처음 한 번 안내
            app.show_from_tray()
            self.assertEqual((app.state(), app.tray.visible), ("normal", False))
            app.on_close()                                   # 이제 묻지 않는다 (answers 가 비어 있음)
            self.assertEqual((app.state(), len(app.tray.balloons)), ("withdrawn", 1))
            app.show_from_tray()
            app.settings["close_action"] = "exit"
            app.on_close()
            self.assertTrue(app.destroyed)
        finally:
            arena.ask_close = real

    def test_close_without_tray_just_exits(self):
        app, arena = self.make_app(tray_ok=False)
        app.settings["close_action"] = "tray"
        app.on_close()
        self.assertTrue(app.destroyed)

    def test_chat_window_and_tray_notice(self):
        app, arena = self.make_app()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.rows, srv.got, srv.room, srv.fail = [], [], "r1", ""
        srv.add = lambda kind, nick, text, game="": srv.rows.append(
            {"n": len(srv.rows) + 1, "t": 1700000000, "kind": kind, "nick": nick, "text": text, "game": game})
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        app.chat = C.Chat(lambda: f"http://127.0.0.1:{srv.server_address[1]}/api/chat", ME,
                          lambda: C.nickname(app.settings))
        srv.add("chat", "날쌘 매 12", "안녕하세요")
        srv.add("enter", "날쌘 매 12", "날쌘 매 12 님이 임팩트 오브 파워 배틀넷에 접속했습니다", "iop")
        srv.add("room", "", "임팩트 오브 파워 배틀넷에 새 방이 만들어졌습니다 (지금 방 1개)", "iop")
        app.chat.fetch()
        app.update()
        app.open_chat()
        w = app.chat_window
        w.update()
        shown = w.text.get("1.0", "end")
        for part in ("날쌘 매 12  안녕하세요", "▶ 날쌘 매 12 님이 임팩트 오브 파워 배틀넷에 접속했습니다", "★ 임팩트 오브 파워 배틀넷에 새 방"):
            self.assertIn(part, shown)
        self.assertEqual(w.nick.cget("text"), app.settings["chat_nick"])
        self.assertIn("접속 중 3명", w.count.cget("text"))
        before = app.settings["chat_nick"]
        w.reroll()
        self.assertTrue(app.settings["chat_nick"])
        w.var.set("반갑습니다")
        w.send()
        for _ in range(200):
            if not w._busy:
                break
            time.sleep(0.02)
            while not app.events.empty():
                app.events.get()[1]()
        self.assertEqual(srv.got[-1]["text"], "반갑습니다")
        self.assertEqual(w.var.get(), "")
        app.open_chat()
        self.assertIs(app.chat_window, w)                    # 창은 하나만
        w.close()
        self.assertIsNone(app.chat_window)
        self.assertFalse(app.chat.active)
        del before
        # 트레이에 숨어 있을 때 새 글 → 풍선 알림 + 아이콘 설명에 접속자 수
        app.chat.take_fresh()
        app.settings["tray_tip_shown"] = True
        app.to_tray()
        srv.add("room", "", "라크무 배틀넷에 새 방이 만들어졌습니다 (지금 방 2개)", "rakmu")
        app.chat.fetch()
        app._chat_notify(3)
        self.assertEqual(app.tray.balloons[-1], ("RTS-Arena 채팅", "라크무 배틀넷에 새 방이 만들어졌습니다 (지금 방 2개)"))
        self.assertIn("접속 중 3명", app.tray.tooltip)
        app.settings["tray_notify"] = False
        srv.add("chat", "b", "조용히")
        app.chat.fetch()
        app._chat_notify(3)
        self.assertEqual(len(app.tray.balloons), 1)
        labels = [i[0] for i in app._tray_menu()]
        self.assertEqual(labels[0], "RTS-Arena 열기")
        self.assertEqual(labels[-1], "종료")
        app.show_from_tray()

    def test_escape_order_and_at_completion(self):
        """Esc 는 접속자 목록 → 채팅 창 순서로, '@' 는 접속자 고르기·Tab 채우기, 태그는 @이름만 강조 (2026-12-06)."""
        app, arena = self.make_app()
        app.settings["chat_nick"] = "나"
        app.chat = C.Chat(lambda: "http://127.0.0.1:9/api/chat", ME, lambda: C.nickname(app.settings))
        app.chat.users = ["나", "용감한 곰 12", "용사", "Bob"]
        app.update()
        app.open_chat()
        w = app.chat_window
        w.update()
        w.show_users()
        w.update()
        self.assertIsNotNone(w.users_window)
        w._escape()                                          # 1번째 Esc = 접속자 목록만
        self.assertIsNone(w.users_window)
        self.assertIs(app.chat_window, w)
        # '@용' → 두 사람, Tab = 첫 사람으로 채움
        w.var.set("안녕 @용")
        w.entry.icursor("end")
        w._mention_key(type("E", (), {"keysym": "ae"})())
        self.assertIsNotNone(w._popup)
        self.assertEqual(list(w._popup_list.get(0, "end")), ["용감한 곰 12", "용사"])
        w._mention_move(1)
        self.assertEqual(w._mention_complete(type("E", (), {"keysym": "Tab"})()), "break")
        self.assertEqual(w.var.get(), "안녕 @용사 ")
        self.assertIsNone(w._popup)
        w.var.set("@zz")
        w.entry.icursor("end")
        w._mention_key(type("E", (), {"keysym": "z"})())
        self.assertIsNone(w._popup)                          # 맞는 사람 없음 → 목록 없음
        w.var.set("@b")
        w.entry.icursor("end")
        w._mention_key(type("E", (), {"keysym": "b"})())
        self.assertIsNotNone(w._popup)
        w._escape()                                          # 목록이 열려 있으면 Esc 는 목록만
        self.assertIsNone(w._popup)
        self.assertIs(app.chat_window, w)
        # 강조: '@나' 는 tag_me, '@Bob' 은 tag — 나머지 글은 강조 없음
        app.chat.messages = [{"n": 1, "t": 1700000000, "kind": "chat", "nick": "Bob", "text": "@나 하고 @Bob 한 판",
                              "game": "", "mine": False}]
        w._render()
        tagged = {w.text.get(*r) for r in zip(*[iter(w.text.tag_ranges("tag_me"))] * 2)}
        self.assertEqual(tagged, {"@나"})
        tagged = {w.text.get(*r) for r in zip(*[iter(w.text.tag_ranges("tag"))] * 2)}
        self.assertEqual(tagged, {"@Bob"})
        w._escape()                                          # 남은 것이 없으면 채팅 창을 닫는다
        self.assertIsNone(app.chat_window)


class TrayTest(unittest.TestCase):
    def test_off_outside_windows(self):
        if os.name == "nt":
            self.skipTest("Windows")
        self.assertFalse(T.available())
        self.assertFalse(T.find_and_show())
        t = T.Tray("x.ico", "tip", lambda: None, lambda: [], lambda fn: fn())
        self.assertFalse(t.start())
        self.assertFalse(t.show())                           # 못 띄우면 False → 창을 숨기지 않고 종료한다
        t.hide()
        t.stop()

    def test_one_icon_per_guid(self):
        """넣기 전에 같은 GUID 를 지운다 (유령 아이콘), GUID 로 못 넣으면 uID 로 (2026-12-08)."""
        class Shell:
            def __init__(self, guid_ok=True):
                self.calls, self.guid_ok = [], guid_ok

            def Shell_NotifyIconW(self, action, data):
                d = data._obj
                self.calls.append((action, bool(d.uFlags & T.NIF_GUID), d.guidItem.a))
                return 0 if action == T.NIM_ADD and d.uFlags & T.NIF_GUID and not self.guid_ok else 1
        if not T.available():
            self.skipTest("NOTIFYICONDATAW 는 Windows 에서만 만든다")
        for ok in (True, False):
            t = T.Tray("x.ico", "tip", lambda: None, lambda: [], lambda fn: fn())
            t.hwnd, t._s, t._icon = 1, Shell(ok), None
            self.assertTrue(t.show())
            g = T.ICON_GUID[0]
            want = [(T.NIM_DELETE, True, g), (T.NIM_ADD, True, g)] + ([] if ok else [(T.NIM_ADD, False, 0)])
            self.assertEqual(t._s.calls, want)
            self.assertEqual(t._guid, ok)

    @unittest.skipUnless(os.name == "nt", "Windows 전용")
    def test_real_window_messages(self):
        import ctypes
        calls = []
        t = T.Tray(ROOT / "assets" / "app.ico", "RTS-Arena 시험", lambda: calls.append("open"),
                   lambda: [("열기", lambda: None, None), (None, None, None), ("알림", lambda: None, True)],
                   lambda fn: fn(), on_balloon=lambda: calls.append("balloon"))
        self.assertTrue(t.start())
        try:
            self.assertTrue(t._icon)                         # app.ico 를 읽음
            menu, table = t.build_menu(t.menu_fn())
            self.assertEqual(sorted(table), [1, 3])
            t._u.DestroyMenu(menu)
            send = lambda msg, lp=0: t._u.SendMessageTimeoutW(t.hwnd, msg, 0, lp, 2, 2000, ctypes.byref(ctypes.c_size_t()))  # noqa: E731
            send(T.WM_TRAY, T.WM_LBUTTONUP)
            send(T.WM_TRAY, T.NIN_BALLOONUSERCLICK)
            self.assertEqual(calls, ["open", "balloon"])
            self.assertTrue(T.find_and_show())               # 창이 열려 있어도 그 창을 앞으로 → 새로 켠 쪽은 끝 (아이콘 둘 방지)
            self.assertEqual(calls[-1], "open")
            t.closing = True
            self.assertFalse(T.find_and_show())              # 끝나는 중인 통합런처(자체 업데이트)는 새로 켠 쪽이 그대로 뜬다
            t.closing = False
            shown = t.show()                                 # 작업 표시줄이 없는 환경에서는 False 일 수 있다
            if shown:
                self.assertTrue(t.show())
                t.hide()
                self.assertTrue(t.show())                    # 지우고 다시 넣어도 (같은 GUID) 하나
            t.visible = True
            self.assertTrue(T.find_and_show())               # 숨어 있으면 창을 다시 보여 주고 새로 켠 쪽은 끝
            self.assertEqual(calls[-1], "open")
            if shown:
                self.assertTrue(t.balloon("제목", "내용"))
                t.set_tooltip("RTS-Arena — 접속 중 2명")
        finally:
            t.stop()
        self.assertIsNone(t.hwnd)
        self.assertFalse(t._thread.is_alive())


if __name__ == "__main__":
    unittest.main()


class MentionTest(unittest.TestCase):
    """@닉네임 → 그 사람에게 트레이 알림 (2026-12-06 사용자 지시)."""

    def test_mentions(self):
        from arena_core import chat as c
        self.assertTrue(c.mentions("@용감한 곰 12 한 판 해요", "용감한 곰 12"))
        self.assertTrue(c.mentions("hi @Bob", "bob"))
        self.assertFalse(c.mentions("용감한 곰 12 한 판", "용감한 곰 12"))
        self.assertFalse(c.mentions("@아무개", ""))

    def test_tag_spans_and_candidates(self):
        from arena_core import chat as c
        text = "@용감한 곰 12 하고 @bob, 그리고 @모르는사람 메일@주소"
        spans = c.tag_spans(text, ["용감한 곰 12", "용감한", "Bob"])
        self.assertEqual([text[a:b] for a, b, _ in spans], ["@용감한 곰 12", "@bob", "@모르는사람", "@주소"])
        self.assertEqual(spans[1][2], "Bob")
        self.assertEqual(c.tag_spans("그냥 @ 글", []), [])
        self.assertEqual(c.complete_candidates(["나", "bob", "Bobby", "abob"], "Bo", "나"), ["bob", "Bobby", "abob"])
        self.assertEqual(c.complete_candidates(["나", "가", "다"], "", "나"), ["가", "다"])

    def test_notify_even_when_window_is_open(self):
        from types import SimpleNamespace
        from unittest import mock
        import arena
        tray = SimpleNamespace(visible=False, notify=mock.Mock(), balloon=mock.Mock(), set_tooltip=mock.Mock())
        msgs = [{"kind": "chat", "nick": "철수", "text": "@영희 들어와", "mine": False},
                {"kind": "chat", "nick": "철수", "text": "그냥 글", "mine": False}]
        app = SimpleNamespace(chat=SimpleNamespace(take_fresh=lambda: list(msgs)), tray=tray,
                              settings={"chat_nick": "영희"}, chat_window=None)
        app.settings = SimpleNamespace(get=lambda k, d=None: {"chat_nick": "영희"}.get(k, d), set=lambda *a: None)
        app._chat_window_active = lambda: False
        arena.ArenaApp._chat_notify(app, 3)
        tray.notify.assert_called_once()
        self.assertIn("철수", tray.notify.call_args[0][0])
        self.assertEqual(tray.notify.call_args[0][1], "@영희 들어와")
        tray.balloon.assert_not_called()                     # 창이 열려 있으면 다른 글은 알리지 않는다
