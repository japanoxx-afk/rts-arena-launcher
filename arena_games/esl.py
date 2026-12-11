"""조선의반격(ESL) 모듈 — 임진록2+ 조선의반격 ESL 판 (2026-12-11 사용자 지시).

게임 실행 파일 = `[ESL]Syw2plus.exe` (옆의 `[ESL]Syw2plus.dll` 이 ESL 기능을 게임 안에 넣는다). 통합런처는 이 exe 를
게임 폴더에서 그대로 띄운다 — 실행 파일·DLL 은 고치지 않는다 (ESL 쪽에서 자주 새 판이 나온다).
- 인터넷 대전: 게임 안 HQnet → ESL 이 정한 서버(hqnet.cqcq.kr, 다른 분이 운영). 통합런처는 주소를 바꾸지 않는다.
- 경기 연결은 DirectPlay(TCP/IP) — Windows 기능 DirectPlay 가 꺼져 있으면 알린다 (천년의신화와 같은 안내).
- 설치본: NAS (arena.json games.esl.setup_url), 기본 폴더 Downloads\\rtsarena\\ESL.
- 리플레이: 아직 없다 (천년의신화 엔진 이식 검토 중 — CLAUDE.md '조선의반격').
"""
import os
from pathlib import Path

from .base import GameModule, NotReady

EXE = "[ESL]Syw2plus.exe"
SUPPORT_DLL = "[ESL]Syw2plus.dll"


def game_running(directory, lister=None, path_of=None) -> bool:
    """그 폴더의 Syw2plus 실행 파일이 떠 있는가. 프로세스 목록은 Windows API 로 직접 (arena_core.procs)."""
    from arena_core import procs
    if lister is None:
        if not procs.WINDOWS:
            return False
        lister = procs._snapshot
    path_of = path_of or procs._path
    want = os.path.normcase(os.path.abspath(str(directory)))
    for pid, name in lister():
        if "syw2plus" not in name.lower():
            continue
        path = path_of(pid)
        if path and os.path.normcase(os.path.dirname(os.path.abspath(path))) == want:
            return True
    return False


class JoseonEsl(GameModule):
    id = "esl"
    name = "조선의반격"
    subtitle = "SEVEN YEARS WAR 2+ · ESL"
    icon = "icon_esl.png"                  # [ESL]Syw2plus.exe 의 아이콘 (256색 32×32 를 키움)
    logo = "logo_esl.png"
    hero = "hero_esl"                      # 사용자가 준 표지 그림 (2026-12-11)
    required_files = [EXE]
    fallback_folder = "ESL"
    play_actions = [("play", "게임 시작")]
    external_server = True                 # 인터넷 대전 = ESL 이 정한 hqnet.cqcq.kr (우리 서버·접속자 수 없음)
    STATS_URL = "https://hq.cqcq.kr/ranking/syw2plus_esl"    # 그 서버의 ESL 랭킹 (arena.json games.esl.stats_url 로 바꿀 수 있음)

    _app = None

    def stats_url(self) -> str:
        return str(self.catalog.get("stats_url") or "").strip() or self.STATS_URL

    @property
    def known_install_dirs(self):
        profile = os.environ.get("USERPROFILE")
        return [str(Path(profile) / "Downloads" / "[ESL]Syw2plus")] if profile else []

    def validate(self, path):
        """[ESL]Syw2plus.exe 와 그 DLL 이 있는 게임 폴더."""
        valid = super().validate(path)
        return valid if valid and (valid / SUPPORT_DLL).is_file() else None

    def attach(self, app):
        self._app = app

    def notes(self) -> str:
        return ("조선의반격 (ESL 판)\n\n"
                "게임 시작을 누르면 게임 폴더의 [ESL]Syw2plus.exe 를 그대로 실행합니다.\n"
                "인터넷 대전은 게임 안 HQnet 에서 합니다 (ESL 이 정한 서버).\n\n"
                "리플레이 기능은 준비 중입니다.")

    def launch(self, action, resolution, ip=None):
        game = self.game_dir
        if not game:
            raise NotReady("먼저 조선의반격 설치 경로를 지정하세요.")
        if game_running(game):
            raise NotReady("선택한 폴더의 게임이 이미 실행 중입니다.")
        self._directplay_warning()
        try:
            proc = self._popen([game / EXE], game)
        except OSError as exc:
            raise NotReady(f"게임을 실행하지 못했습니다: {exc}") from None
        return proc, True

    def _directplay_warning(self):
        """인터넷 대전 방 만들기·참가는 Windows 기능 DirectPlay 가 있어야 한다 — 게임은 그대로 띄우고 한 번 알린다."""
        from . import mmyth_engine as E
        if E.directplay_installed() or self._app is None:
            return
        from arena_ui import confirm
        if confirm(self._app, "DirectPlay 가 꺼져 있습니다",
                   "이 PC 는 Windows 기능 'DirectPlay' 가 꺼져 있어 인터넷 대전에서 방 만들기·참가가 되지 않습니다.\n\n"
                   "Windows 기능 창에서 [레거시 구성 요소] → [DirectPlay] 를 켜고 확인을 누른 뒤 게임을 다시 실행하세요.\n"
                   "지금 Windows 기능 창을 열까요? (게임은 그대로 실행됩니다)", yes="Windows 기능 열기", no="나중에"):
            try:
                os.startfile("OptionalFeatures.exe")          # noqa: S606 — 사용자가 보는 Windows 설정 창
            except OSError:
                pass

    def report_sections(self) -> list:
        from . import mmyth_engine as E
        game = self.game_dir
        lines = [f"설치 경로: {self.state.get('game_dir', '(없음)')}"]
        if game:
            for name in (EXE, SUPPORT_DLL, "ddraw.dll", "dpwsockx.dll", "wsock32.dll"):
                p = game / name
                if p.is_file():
                    try:
                        import hashlib
                        digest = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
                    except OSError:
                        digest = "?"
                    lines.append(f"  {name}: {p.stat().st_size:,} 바이트, SHA-256 {digest}…")
                else:
                    lines.append(f"  {name}: 없음")
        return [{"name": "조선의반격 설치 정보", "text": "\n".join(lines)},
                {"name": "Windows DirectPlay 확인", "text": E.directplay_report()}]
