"""게임 모듈 인터페이스.

새 RTS 게임을 추가할 때는 GameModule을 상속한 파일 하나를 만들고
arena_games/__init__.py 의 MODULES 목록에 넣으면 상단 게임 바에 나타난다.
"""
import os
import subprocess
from pathlib import Path

NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class NotReady(Exception):
    """기능이 아직 배포되지 않았을 때 (사용자에게 안내만 한다)."""


class GameModule:
    id = "base"
    name = "게임"
    subtitle = ""
    icon = "icon_default.png"
    logo = "logo_default.png"
    hero = None                       # 왼쪽 패널 대표 그림 (assets/<hero>_100.png 등). 없으면 logo
    available = True                  # False면 상단 바에 '준비 중'으로만 표시
    required_files: list = []         # 설치 폴더 판별용
    fallback_folder = "Game"          # 설치 폴더 이름: Downloads\rtsarena\<이 이름> (설치본을 여기에 풀고 경로를 지정)
    known_install_dirs: list = []     # '이미 설치됨' 선택 시 미리 채워 줄 경로
    play_actions = [("play", "게임 시작")]
    # 프리서버 접속자 표시 키 = 전적 사이트 /api/online 의 servers 키 (rtsarena <KEY>_ONLINE_URL). 없으면 표시 안 함
    server_key = None
    # 인터넷 대전 서버를 다른 분이 운영하는 게임 (조선의반격 ESL → hqnet.cqcq.kr): 우리 서버 주소·접속자 수가 없다
    external_server = False
    # 방장 PC 로 직접 접속(P2P)하는 게임 포트 [("UDP", 6112)]. 게임 시작 때 방화벽 허용 + 공유기 UPnP 전달 (arena_core.portmap)
    p2p_ports: list = []
    portmap_result = None             # 마지막 포트 열기 결과 (진단 리포트용)
    default_server_ip = ""            # 배틀넷 서버 IP 기본값 (arena.json games.<id>.server_host / server_ip 가 우선)
    resolutions = []                  # [(key, label)]
    default_resolution = None

    def __init__(self, settings, catalog_provider):
        self.settings = settings
        self._catalog = catalog_provider

    # ── 상태 ─────────────────────────────────────────────
    @property
    def state(self) -> dict:
        return self.settings.game(self.id)

    @property
    def catalog(self) -> dict:
        return (self._catalog().get("games") or {}).get(self.id, {})

    def save(self):
        self.settings.save()

    # ── 배틀넷 서버 주소 ─────────────────────────────────
    # arena.json games.<id>.server_host (도메인, 예: akansas.synology.me) 를 풀어서 쓴다 — hosts 파일은 고치지 않는다.
    # 도메인이 없거나 풀리지 않으면 server_ip (없으면 default_server_ip).
    def server_target(self) -> tuple:
        """(서버 IP, 게임에 넘길 주소 이름 — 도메인이 풀렸으면 도메인, 아니면 IP)."""
        from arena_core import net
        fallback = str(self.catalog.get("server_ip") or self.default_server_ip or "").strip()
        return net.server_target(self.catalog.get("server_host"), fallback)

    def server_ip(self) -> str:
        return self.server_target()[0]

    def online_key(self):
        """프리서버 접속자 키. arena.json 의 games.<id>.server_key 가 있으면 그것 (배포 없이 바꾸기)."""
        return self.catalog.get("server_key", self.server_key)

    def stats_url(self) -> str:
        """이 게임의 전적 사이트 주소 (rtsarena /<게임 키>/). arena.json games.<id>.stats_url 이 있으면 그것.
        게임 키 = server_key (접속자·리플레이 업로드와 같은 키). 키가 없는 게임은 빈 값 → 버튼을 숨긴다."""
        custom = str(self.catalog.get("stats_url") or "").strip()
        if custom:
            return custom
        key = self.online_key()
        site = str((self._catalog() or {}).get("site_url") or "https://akansas.synology.me").rstrip("/")
        return f"{site}/{key}/" if key else ""

    # ── 설치 경로 ─────────────────────────────────────────
    def validate(self, path) -> Path | None:
        """폴더 또는 그 안의 실행 파일 경로를 받아 유효한 게임 폴더를 돌려준다."""
        if not path:
            return None
        p = Path(str(path).strip().strip('"')).expanduser()
        if p.is_file():
            p = p.parent
        if p.is_dir() and all((p / f).is_file() for f in self.required_files):
            return p.resolve()
        return None

    @property
    def game_dir(self) -> Path | None:
        return self.validate(self.state.get("game_dir"))

    @property
    def is_installed(self) -> bool:
        return self.game_dir is not None

    def set_game_dir(self, path) -> Path:
        valid = self.validate(path)
        if not valid:
            raise ValueError("선택한 폴더에 " + ", ".join(self.required_files) + " 파일이 없습니다.")
        self.state["game_dir"] = str(valid)
        self.save()
        return valid

    def guess_existing_dir(self) -> str:
        from arena_core.paths import default_install_root
        for d in [self.state.get("game_dir"), default_install_root() / self.fallback_folder, *self.known_install_dirs]:
            if d and self.validate(d):
                return str(self.validate(d))
        return ""

    # ── 런처 모듈 / 업데이트 내역 ─────────────────────────
    def module_version(self) -> str:
        return self.state.get("module_version", "")

    def check_module_update(self, progress=None) -> str:
        return "업데이트 대상이 없습니다."

    def notes(self) -> str:
        return ""

    # ── 실행 ─────────────────────────────────────────────
    def launch(self, action: str, resolution: str | None, ip: str | None = None):
        """(프로세스, 바로 게임을 띄웠는지)"""
        raise NotReady("아직 지원하지 않습니다.")

    def list_replays(self) -> list:
        """[{path, date, map, players, ok}] 최신순. 리플레이가 없는 게임은 NotReady."""
        raise NotReady("이 게임은 리플레이를 지원하지 않습니다.")

    def replay_dirs(self) -> list:
        return []

    def play_replay(self, path):
        raise NotReady("리플레이 재생은 준비 중입니다.")

    def open_map_editor(self, progress=None):
        """맵 에디터를 통합런처가 직접 연다. (주소, 안내 문구)"""
        raise NotReady("맵 에디터는 준비 중입니다.")

    def report_sections(self) -> list:
        """에러리포트에 넣을 진단 정보 [{"name", "text"}]. 비밀번호·토큰은 넣지 않는다."""
        return [{"name": f"{self.name} 설치 정보", "text": f"설치 경로: {self.state.get('game_dir', '(없음)')}"}]

    def replay_summary(self, path) -> tuple[dict, str]:
        """에러리포트에 첨부할 경기 리플레이의 (경기 정보, 요약 글).
        경기 정보 = {"key": 같은 경기를 한 사람들의 리포트를 묶는 값(모든 PC 에서 같아야 함), "label": 보기용}.
        새 게임은 리플레이 머리(맵·참가자·시드 등)로 key 를 만들고, 동기화 분석에 필요한 값을 요약 글에 넣는다."""
        p = Path(path)
        st = p.stat()
        return {"key": "", "label": p.name}, f"파일: {p.name} ({st.st_size:,} 바이트)"

    def options(self) -> list:
        """톱니 메뉴에 넣을 게임별 설정. [{"type": "check"|"choice"|"action", "label", "value", "choices", "set"|"run"}]"""
        return []

    def radio_groups(self) -> list:
        """해상도 위에 라디오 버튼으로 보일 설정. [{"label", "value", "choices": [(값, 이름)], "set",
        "task": 값 → 받기 작업(progress, cancelled) | None, "task_label"}]"""
        return []

    def attach(self, app):
        """통합런처 창이 만들어진 뒤 한 번 호출된다 (백그라운드 기능 시작 등)."""

    def stop_services(self):
        """통합런처가 닫힐 때: 이 모듈이 띄운 백그라운드 서비스 정리."""

    @staticmethod
    def _popen(args, cwd):
        return subprocess.Popen([str(a) for a in args], cwd=str(cwd),
                                env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


class ComingSoon(GameModule):
    available = False

    def notes(self):
        return f"{self.name} 모듈은 준비 중입니다.\n\n기존 {self.name} 런처를 통합런처 모듈로 옮기는 작업이 끝나면 이곳에서 바로 설치·실행할 수 있습니다."
