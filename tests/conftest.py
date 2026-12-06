"""시험은 받을 파일을 file:// 주소로 흉내 낸다 — 실제 런처는 https 만 받는다 (arena_core.net.require_https)."""
import os

os.environ["ARENA_TEST_FILE_URLS"] = "1"
