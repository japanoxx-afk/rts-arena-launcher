"""Resolve and verify the selected native viewport build before launch."""
import hashlib
import json
from pathlib import Path

MODES=("1024x576", "1280x720", "1024x768", "1280x1024", "1920x1080", "원본")

def resolve_game(base, config, mode):
    if mode == '원본':
        mode = '800x600'
    if mode not in (*MODES, '800x600'):
        raise ValueError('지원하지 않는 게임 해상도입니다.')
    from replay_runtime import replay_executable
    return replay_executable(base, config, mode)[0]
