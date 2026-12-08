"""태조왕건 엔진 — 태조왕건 런처 코드를 통합런처 안에서 직접 돌린다.

태조왕건 런처 프로세스는 띄우지 않는다. arena_games/wanggun_core/ 에 옮겨 온 태조왕건 런처 소스를
불러와, 게임 실행·리플레이에 쓰는 App 메서드를 이 엔진(보이지 않는 tk.Frame)에 붙여 그대로 실행한다.
그래서 게임 실행 준비(원본 해시 확인 → 게임 폴더 안 .wanggun-launcher 에 수정본 준비, 내부 해상도,
화면 설정, 맵 동기화, 지형 패치), 경기 자동 기록, 리플레이 검증·재생이 태조왕건 런처와 똑같다.

- 리플레이 기록·재생 감시는 태조왕건 런처처럼 별도 작업 프로세스가 맡는다. 태조왕건 런처는 자기 exe 를
  --replay-worker 로 다시 띄우는데, 통합런처 exe 에서는 sys.executable 이 통합런처라
  통합런처가 같은 인자로 떠서 run_worker() 를 실행한다 (arena.py main 참고).
- 설정·리플레이는 base_dir(%LOCALAPPDATA%\\RTS-Arena\\modules\\wanggeon) 아래 launcher_config.json, Replays\\.
- 게임 수정 데이터 runtime-patches.zip 은 통합런처 exe 안(sys._MEIPASS)에 들어 있다.

모듈 이름 충돌: 태조왕건 런처와 라크무 런처에 같은 이름의 모듈(launcher, launcher_update, map_preview)이 있다.
라크무 쪽은 최상위 모듈로 들어 있으므로, 태조왕건 소스 폴더는 sys.path 맨 뒤에 붙이고(충돌하지 않는
이름만 그 폴더에서 찾음) launcher.py 는 'wanggun_launcher' 라는 이름으로, 그때만 launcher_update 를
태조왕건 것으로 바꿔 끼워 불러온다. tests/test_wanggun_engine.py 가 다른 충돌이 없는지 검사한다.
"""
import importlib
import importlib.util
import json
import logging
import os
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

log = logging.getLogger("arena")
CORE = Path(__file__).resolve().parent / "wanggun_core"
SHADOWED = ("launcher", "launcher_update", "map_preview")     # 라크무 런처에도 있는 모듈 이름

# 태조왕건 런처 App 에서 그대로 붙여 쓰는 메서드 (게임 실행·경기 기록, 리플레이 목록·재생, 맵에디터 준비).
APP_METHODS = ("_on_launch_game", "_refresh_replays", "_play_replay", "_prepare_map_editor")
# 원본을 부르되 앞뒤에 통합런처 일을 더하는 메서드 (엔진 클래스에 같은 이름으로 있다)
WRAPPED = ("_watch_replay_session",)

_LAUNCHER = None


def _add_path():
    p = str(CORE)
    if p not in sys.path:
        sys.path.append(p)


def mod(name: str):
    """옮겨 온 태조왕건 모듈 (replay_runtime, map_editor_runtime …). 충돌 이름은 core() 로만."""
    if name.split(".")[0] in SHADOWED:
        raise ValueError(f"{name}: 라크무 런처와 이름이 같은 모듈은 core() 로 불러옵니다.")
    _add_path()
    module = importlib.import_module(name)
    if name == "replay_runtime":
        _ascii_sessions(module)
    return module


def session_root() -> Path:
    """리플레이 세션 폴더를 둘 곳 (영문 경로만).

    태조왕건 코드는 세션을 %LOCALAPPDATA%\WGReplay\sessions 에 두는데, 게임·WGReplay.dll 이 ANSI 파일 이름을 써서 경로에 영문이 아닌
    글자가 있으면 '리플레이 임시 폴더에 영문 경로가 필요합니다' 로 멈춘다 (Windows 사용자 이름이 한글인 PC — 2026-12-08 사용자 리포트).
    → LOCALAPPDATA 가 영문이면 그대로, 아니면 %ProgramData%\RTS-Arena, 그것도 아니면 시스템 드라이브의 RTS-Arena 폴더.
    (8.3 짧은 이름은 태조왕건 코드의 Path.resolve() 가 다시 긴 한글 이름으로 바꿔 쓸 수 없다.)"""
    def ok(p):
        return bool(p) and str(p).isascii()
    local = os.environ.get("LOCALAPPDATA", "")
    if ok(local):
        return Path(local)
    data = os.environ.get("ProgramData") or os.environ.get("PROGRAMDATA") or ""
    if ok(data):
        return Path(data) / "RTS-Arena"
    drive = os.environ.get("SystemDrive", "C:")
    return Path((drive if ok(drive) else "C:") + "\\") / "RTS-Arena"


class _Env:
    """replay_runtime 안에서만 LOCALAPPDATA 를 영문 경로로 보이게 하는 os 대신 (나머지는 진짜 os)."""

    def __init__(self, root):
        self.environ = dict(os.environ, LOCALAPPDATA=str(root))

    def __getattr__(self, name):
        return getattr(os, name)


def _ascii_sessions(runtime):
    """replay_runtime.start_session 이 세션 폴더를 session_root() 아래에 만들게 한다 (원본 코드는 그대로 — 감싸기만)."""
    if getattr(runtime.start_session, "_arena_ascii", False):
        return
    original = runtime.start_session

    def start_session(base, config, mode, archive=None):
        root = session_root()
        if str(root) == os.environ.get("LOCALAPPDATA"):
            return original(base, config, mode, archive)
        saved = runtime.os
        runtime.os = _Env(root)            # 게임·작업 프로세스는 진짜 환경 변수를 그대로 받는다 (independent_popen 은 env 를 넘기지 않음)
        try:
            return original(base, config, mode, archive)
        finally:
            runtime.os = saved
    start_session._arena_ascii = True
    runtime.start_session = start_session


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def core():
    """옮겨 온 태조왕건 런처 launcher.py ('wanggun_launcher'). 처음 한 번만 불러온다."""
    global _LAUNCHER
    if _LAUNCHER is None:
        _add_path()
        update = _load("wanggun_launcher_update", CORE / "launcher_update.py")
        saved = sys.modules.get("launcher_update")
        sys.modules["launcher_update"] = update        # launcher.py 의 'from launcher_update import …'
        try:
            launcher = _load("wanggun_launcher", CORE / "launcher.py")
        finally:
            if saved is None:
                sys.modules.pop("launcher_update", None)
            else:
                sys.modules["launcher_update"] = saved
        missing = [m for m in (*APP_METHODS, *WRAPPED) if m not in launcher.App.__dict__]
        if missing:
            raise RuntimeError("태조왕건 엔진과 통합런처 연결이 맞지 않습니다: " + ", ".join(missing))
        for name in APP_METHODS:
            setattr(WangGunEngine, name, launcher.App.__dict__[name])
        _LAUNCHER = launcher
    return _LAUNCHER


def upstream() -> dict:
    try:
        return json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def patches_path(base_dir) -> Path:
    """태조왕건 코드가 찾는 위치 그대로: exe 안(sys._MEIPASS) 또는 base_dir 의 runtime-patches.zip."""
    return Path(getattr(sys, "_MEIPASS", base_dir)) / "runtime-patches.zip"


def ensure_patches(base_dir):
    """소스로 실행할 때(개발·테스트): 빌드 데이터(wanggun_core/runtime-patches.zip)를 base_dir 에 둔다."""
    if getattr(sys, "frozen", False):
        return
    src, dst = CORE / "runtime-patches.zip", Path(base_dir) / "runtime-patches.zip"
    if src.is_file() and (not dst.is_file() or dst.stat().st_size != src.stat().st_size):
        import shutil
        Path(base_dir).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def run_worker(request_path):
    """'--replay-worker <request.json>': 태조왕건 런처의 기록·재생 감시 프로세스 (통합런처 exe 가 맡는다)."""
    mod("replay_runtime").run_worker(request_path)


def pid_alive(pid) -> bool:
    if not pid:
        return False
    if os.name != "nt":
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


class Reported(Exception):
    """태조왕건 코드가 이미 오류 창을 띄운 실패 (통합런처는 다시 띄우지 않는다)."""


class Var:
    """tk 변수 대신 쓰는 값 상자 (태조왕건 코드는 get()/set() 만 쓴다). set 하면 on_set 을 부른다."""

    def __init__(self, value="", on_set=None):
        self._v, self._on_set = value, on_set

    def get(self):
        return self._v

    def set(self, value):
        self._v = value
        if self._on_set and value:
            self._on_set(str(value))


class _Tree:
    """리플레이 목록 화면(Treeview) 대신: 태조왕건 코드가 넣는 행을 받고, 고른 행을 돌려준다."""

    def __init__(self):
        self.chosen = []

    def delete(self, *items):
        pass

    def get_children(self, *a):
        return ()

    def insert(self, *a, **k):
        return k.get("iid", "")

    def selection(self):
        return list(self.chosen)

    def selection_set(self, *items):
        self.chosen = [str(i) for i in items]

    def see(self, *a):
        pass


class _Quiet:
    """진행 막대처럼 화면에만 있는 위젯 자리 (아무것도 하지 않음)."""

    def __getattr__(self, name):
        return lambda *a, **k: None


class WangGunEngine(tk.Frame):
    """보이지 않는 위젯. 태조왕건 런처 App 의 실행 메서드가 여기에 붙는다 (core() 참고)."""

    def __init__(self, master, base_dir, game_dir, status=None, server_ip=None, p2p_port=9000):
        L = core()
        super().__init__(master)                       # pack 하지 않는다 (화면에 안 보임)
        self.L = L
        self.base_dir = str(base_dir)
        Path(self.base_dir).mkdir(parents=True, exist_ok=True)
        ensure_patches(self.base_dir)
        self._status = status or (lambda text: None)
        self.server_ip = server_ip                     # 서버 IP (홀펀칭 중개 주소)
        self.server_name = server_ip                   # 게임이 접속할 주소: 도메인(akansas.synology.me) 또는 IP
        self.p2p_port = p2p_port
        self.p2p_status = ""                           # 마지막 홀펀칭 설치 결과 (진단용)

        # ── 태조왕건 런처 App.__init__ / _build_settings_tab / _build_replay_tab 중 화면과 무관한 부분 ──
        self.cfg = L.load_config(self.base_dir)
        if game_dir:
            self.cfg["game_dir"] = str(game_dir)
        self.domains = list(self.cfg.get("domains", L.DEFAULT_DOMAINS))
        gd = self.cfg.get("game_dir", L.DEFAULT_GAME_DIR)
        self.winmode = L.WindowModeManager(gd)
        settings = self.winmode.read_settings()
        display = mod("display_config").migrate_display(self.cfg)
        count = self.cfg.get("replay_keep_matches", 20)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 1000:
            count = 20
        self.cfg["replay_keep_matches"] = count
        self.replay_store = mod("replay_store").ReplayStore(Path(self.base_dir) / "Replays", count)
        self._save()

        # 태조왕건 런처 화면에 있던 입력칸·표시줄 대신
        self.gamedir_var = Var(gd)
        self.game_mode_var = Var(self.cfg.get("game_mode", "1280x720"))
        self.windowed_var = Var(display.get("windowed", settings["windowed"]))
        self.maintas_var = Var(display.get("maintas", True))
        self.integer_var = Var(display.get("integer_scaling", False))
        self.renderer_var = Var(display.get("renderer", settings["renderer"]))
        self.replay_status_var = Var("", self._status)
        self.replay_detail_var = Var("")
        self.replay_speed_var = Var(1)
        self.replay_tree = _Tree()
        self.replay_loading = _Quiet()
        self.replay_checked = set()
        self.replay_rows = {}
        self._replay_preparing = False
        self.editor_compat_status = ""
        self.session = None                            # 기록·재생 중인 작업 폴더 (status.json)
        self._session_started = 0.0
        self._session_pid = None

    def _save(self):
        try:
            self.L.save_config(self.base_dir, self.cfg)
        except OSError:
            pass

    # ── 원본 메서드 + 통합런처 일 ─────────────────────────
    def _watch_replay_session(self, session):
        """작업 폴더를 기억해 둔다 (게임 실행 중 표시·에러리포트) → 태조왕건 런처의 감시 그대로."""
        self.session = Path(session)
        self._session_started = time.monotonic()
        self._session_pid = None
        self.L.App.__dict__["_watch_replay_session"](self, session)

    # ── 통합런처가 부르는 기능 ──────────────────────────
    def set_game_dir(self, game_dir):
        game_dir = str(game_dir)
        self.gamedir_var.set(game_dir)
        self.winmode.game_dir = game_dir
        if self.cfg.get("game_dir") != game_dir:
            self.cfg["game_dir"] = game_dir
            self._save()

    def prepare_map_editor_async(self):
        """태조왕건 런처처럼 시작할 때 맵에디터 호환 설정·지형을 검증·적용 (백그라운드, 결과는 mapeditor-compat.log)."""
        threading.Thread(target=lambda: self._prepare_map_editor(self.cfg.get("game_dir", "")),
                         name="wanggun-editor-prepare", daemon=True).start()

    def apply_hosts(self):
        """게임 서버 주소를 hosts 에 (태조왕건 런처 '클라' 탭의 IP 적용과 같음).
        보통은 쓰지 않는다 — 프록시(setup_holepunch)가 접속 주소를 바꾼다. 프록시를 넣지 못했을 때만 대신 쓴다."""
        if not self.server_ip:
            return
        try:
            self.L.HostsManager.apply_ip(self.server_ip, self.domains)
            error = None
        except OSError as exc:                         # 권한 없음 또는 보안 프로그램이 쓰기를 막음
            error = exc
        time.sleep(0.5)                                # 보안 프로그램이 바로 되돌리는 경우까지 확인
        missing = self.hosts_missing()
        if missing:
            log.warning("hosts 적용 실패 (%s): %s", error, ", ".join(missing))
            raise Reported(
                "hosts 파일에 태조왕건 서버 주소를 적지 못했습니다.\n"
                "보안 프로그램(V3·알약·윈도우 보안 등)이 hosts 변경을 막았을 수 있습니다.\n\n"
                f"- 보안 프로그램에서 RTS-Arena.exe 를 예외(허용)로 등록한 뒤 다시 실행하세요.\n"
                f"- 또는 {self.L.HOSTS_PATH} 에 아래 줄을 직접 넣으세요:\n"
                + "\n".join(f"  {self.server_ip} {d}" for d in missing)
                + (f"\n\n(오류: {error})" if error else ""))
        log.info("hosts 적용 확인: %s → %s", ", ".join(self.domains), self.server_ip)

    def hosts_missing(self) -> list:
        """hosts 에 '서버 IP 도메인' 이 실제로 들어 있지 않은 도메인 목록 (주석 줄 제외)."""
        try:
            with open(self.L.HOSTS_PATH, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return list(self.domains)
        mapped = {}
        for line in lines:
            parts = line.split("#", 1)[0].split()
            for name in parts[1:]:
                mapped.setdefault(name.lower(), parts[0])
        return [d for d in self.domains if mapped.get(d.lower()) != self.server_ip]

    def setup_holepunch(self, mode, enabled) -> bool:
        """수정 게임 폴더의 WG_Net.dll 을 프록시로 (wanggun_holepunch): 홀펀칭 + 배틀넷 접속 주소 바꾸기.
        게임은 옛 주소(self.domains)로 접속하려 한다 → 프록시가 self.server_name 으로 바꾼다 (hosts 파일을 고치지 않는다).
        돌려주는 값: 접속 주소 바꾸기가 준비됐는가 (False 면 play 가 예전 방식 hosts 로 대신한다)."""
        from . import wanggun_holepunch as hp
        m = "800x600" if mode == "원본" else mode
        try:
            exe, _ = mod("replay_runtime").replay_executable(self.base_dir, dict(self.cfg), m)
        except Exception as exc:  # noqa: BLE001 — 준비 실패는 게임 실행이 다시 알려 준다
            self.p2p_status = f"홀펀칭 준비 못 함: {exc}"
            return False
        on = bool(enabled and self.server_ip and hp.internet(self.server_ip))
        lobby = (self.server_name or self.server_ip or "") if enabled else ""
        try:
            self.p2p_status = hp.install(exe.parent, on, self.server_ip or "", self.p2p_port,
                                         lobby_to=lobby, lobby_from=self.domains)
        except (OSError, ValueError) as exc:
            self.p2p_status = f"홀펀칭 설치 실패: {exc}"
        log.info("wanggun p2p (%s): %s", exe.parent.name, self.p2p_status)
        return bool(lobby) and hp.lobby_ready(exe.parent, lobby)

    def _run_reporting(self, fn, *args):
        """태조왕건 코드는 실패하면 스스로 오류 창을 띄우고 돌아온다 → 그 경우를 알아내 Reported 로 알린다."""
        mb = self.L.messagebox
        original = mb.showerror
        errors = []

        def showerror(*a, **k):
            errors.append(a[1] if len(a) > 1 else k.get("message", ""))
            return original(*a, **k)
        mb.showerror = showerror
        try:
            fn(*args)
        finally:
            mb.showerror = original
        if errors:
            raise Reported(errors[-1])

    def play(self, mode):
        """'▶ 게임 실행' — 수정 게임 준비 → 실행 → 경기 자동 기록."""
        modes = mod("game_launch").MODES
        self.game_mode_var.set(mode if mode in modes else "1280x720")
        if not self.setup_holepunch(self.game_mode_var.get(), True):
            log.warning("wanggun: 접속 주소 프록시를 넣지 못해 hosts 로 대신합니다 (%s)", self.p2p_status)
            self.apply_hosts()                                     # 예전 방식 (알 수 없는 WG_Net.dll 등 드문 경우만)
        self.session = None
        self._run_reporting(self._on_launch_game)
        if self.session is None:
            raise Reported("게임을 시작하지 못했습니다.")

    def replays(self) -> dict:
        """태조왕건 런처 리플레이 탭의 목록 (자동·가져옴·영구), 경로 → 정보."""
        self._refresh_replays()
        return dict(self.replay_rows)

    def play_replay(self, path):
        """'선택 경기 관전' — 검증·압축 해제·게임 준비는 태조왕건 코드가 백그라운드로 한다."""
        self._refresh_replays()
        key = str(path)
        if key not in self.replay_rows:
            raise Reported("목록에 없는 리플레이입니다. 새로고침한 뒤 다시 고르세요.")
        self.replay_tree.selection_set(key)
        self.setup_holepunch(self.game_mode_var.get(), False)      # 재생은 네트워크를 쓰지 않는다
        self.session = None
        self._session_started = time.monotonic()
        self._run_reporting(self._play_replay)

    def running(self) -> bool:
        """기록·재생 작업이 아직 진행 중인지 (준비 중 포함)."""
        if self._replay_preparing:
            return True
        if self.session is None:
            return False
        try:
            status = json.loads((self.session / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return time.monotonic() - self._session_started < 120        # 작업 프로세스가 뜨는 중
        if status.get("pid"):
            self._session_pid = status["pid"]
        if status.get("state") != "running":
            return False
        return self._session_pid is None or pid_alive(self._session_pid)

    def shutdown(self):
        try:
            self.destroy()
        except Exception:
            pass
