"""설치 진행 창 (arena_ui.ProgressWindow): 단계 전환, 막대·퍼센트·크기·속도·남은 시간, 취소, 숨기기."""
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import tkinter as tk
    _root = tk.Tk()
    _root.withdraw()
except Exception:  # noqa: BLE001 — 화면이 없는 환경
    _root = None

STEPS = [("받기", ("받는", "링크", "준비")), ("압축 풀기", ("압축",)), ("마무리", ("확인", "찾는", "설정"))]


@unittest.skipIf(_root is None, "화면 없음")
class ProgressWindowTest(unittest.TestCase):
    def setUp(self):
        from arena_ui import C, ProgressWindow
        self.C = C
        self.cancelled = []
        self.w = ProgressWindow(_root, "임팩트 오브 파워 설치", STEPS, on_cancel=lambda: self.cancelled.append(1),
                                subtitle=r"설치 위치: C:\rtsarena\IOP")

    def tearDown(self):
        self.w.close()

    def colors(self):
        return [lab.cget("fg") for lab in self.w.step_labels]

    def test_steps_bar_and_numbers(self):
        w, C = self.w, self.C
        w.update_progress(0, 0, "NAS 공유 링크 확인 중…")
        self.assertEqual(w.step, 0)
        self.assertEqual(self.colors(), [C["blue_hi"], C["dim"], C["dim"]])
        self.assertIsNotNone(w._spin)                                  # 크기를 모를 때는 움직이는 막대
        total = 749_627_580
        clock = [100.0]
        with mock.patch("time.monotonic", lambda: clock[0]):
            w.update_progress(0, total)
            clock[0] += 2
            w.update_progress(20 * 2**20, total)                       # 2초에 20 MB → 10 MB/s
        self.assertIsNone(w._spin)
        self.assertEqual(w.pct.cget("text"), "3%")
        detail = w.detail.cget("text")
        self.assertIn("20.0 MB / 714.9 MB", detail)
        self.assertIn("10.0 MB/s", detail)
        self.assertIn("남은 시간 1분 09초", detail)
        x1 = w.canvas.coords(w.bar)[2]
        self.assertAlmostEqual(x1, int(w.BAR_W * 20 * 2**20 / total), delta=1)
        w.update_progress(0, 0, r"압축 해제 중… (C:\rtsarena\IOP)")
        self.assertEqual(w.step, 1)
        self.assertEqual(self.colors(), [C["green"], C["blue_hi"], C["dim"]])
        self.assertIsNotNone(w._spin)                                  # 새 단계는 다시 크기 모름부터
        self.assertEqual(w.detail.cget("text"), "")
        w.update_progress(0, 0, "게임 파일 확인 중…")
        self.assertEqual(self.colors(), [C["green"], C["green"], C["blue_hi"]])
        self.assertIn("확인", w.message.cget("text"))

    def test_cancel_once_and_hide(self):
        self.w.cancel()
        self.w.cancel()
        self.assertEqual(self.cancelled, [1])
        self.assertFalse(self.w.cancel_btn.enabled)
        # 실제 런처처럼 부모 창이 보이는 상태에서 (Windows 는 숨긴 부모의 transient 창을 다시 보여 주지 않는다)
        _root.deiconify()
        try:
            self.w.withdraw()                                          # 창을 닫아도 작업은 계속 (숨기기)
            _root.update()
            self.assertEqual(self.w.state(), "withdrawn")
            self.w.show()
            _root.update()
            self.assertNotEqual(self.w.state(), "withdrawn")
        finally:
            _root.withdraw()


if __name__ == "__main__":
    unittest.main()
