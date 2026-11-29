"""게임 모듈 목록 — 상단 게임 바의 순서와 같다."""
from .base import ComingSoon, GameModule, NotReady
from .rhakmu import RhakMu
from .wanggun import TaejoWanggeon


class Cheonmyeong2(ComingSoon):
    id = "cheonmyeong2"
    name = "삼국지 천명2"
    subtitle = "CHEONMYEONG II"
    icon = "icon_cheonmyeong2.png"
    logo = "logo_cheonmyeong2.png"
    server_key = "samchun"            # 모듈은 준비 중이어도 프리서버 접속자는 보여 준다


MODULES = [RhakMu, TaejoWanggeon, Cheonmyeong2]

__all__ = ["MODULES", "GameModule", "NotReady"]
