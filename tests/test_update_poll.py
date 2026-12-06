"""켜 둔 통합런처도 새 버전을 알아챈다 (2026-12-06: 트레이에 둔 1.0.40 이 1.0.41 을 못 받음)."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import arena  # noqa: E402

GOOD = {"arena_version": "99.0.0", "arena_url": "https://github.com/japanoxx-afk/rts-arena-launcher/releases/x.exe",
        "arena_sha256": "a" * 64}


def app(running=False, tray=False):
    a = SimpleNamespace(catalog={}, running={"x": 1} if running else {}, _update_offered=None, _update_ballooned=None,
                        tray=SimpleNamespace(visible=tray, balloon=mock.Mock()),
                        _mark_arena_update=mock.Mock(), _offer_arena_update=mock.Mock())
    a._update_found = lambda cat=None: arena.ArenaApp._update_found(a, cat)
    return a


class UpdatePollTest(unittest.TestCase):
    def test_offers_once_per_version(self):
        a = app()
        a._update_found(GOOD)
        a._update_found(GOOD)
        a._offer_arena_update.assert_called_once_with("99.0.0")

    def test_waits_while_playing_and_balloons_in_tray(self):
        a = app(running=True)
        a._update_found(GOOD)
        a._offer_arena_update.assert_not_called()
        a._mark_arena_update.assert_called_with("99.0.0")
        b = app(tray=True)
        b._update_found(GOOD)
        b._update_found(GOOD)
        b.tray.balloon.assert_called_once()
        b._offer_arena_update.assert_not_called()
        b.tray.visible = False                          # 창을 다시 열면 묻는다
        b._update_found()
        b._offer_arena_update.assert_called_once_with("99.0.0")

    def test_bad_catalog_is_not_offered(self):
        a = app()
        a._update_found({**GOOD, "arena_sha256": ""})
        a._offer_arena_update.assert_not_called()
        a._mark_arena_update.assert_not_called()
