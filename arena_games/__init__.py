"""게임 모듈 목록 — 상단 게임 바의 순서와 같다."""
from .base import ComingSoon, GameModule, NotReady
from .esl import JoseonEsl
from .iop import ImpactOfPower
from .mmyth import Millennium
from .rhakmu import RhakMu
from .samchun import Cheonmyeong2
from .samguk import Samguk
from .wanggun import TaejoWanggeon

MODULES = [RhakMu, TaejoWanggeon, Cheonmyeong2, ImpactOfPower, Millennium, JoseonEsl, Samguk]

__all__ = ["MODULES", "GameModule", "NotReady", "ComingSoon"]
