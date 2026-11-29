"""라크무 엔진 — 라크무 런처 코드를 통합런처 안에서 직접 돌린다.

라크무 런처 프로세스는 띄우지 않는다. arena_games/rhakmu_core/ 에 옮겨 온 라크무 런처 소스
(launcher.py 와 패치 모듈들)를 불러와, 게임 실행에 쓰는 App 메서드를 그대로 이 엔진에 붙여 실행한다.
그래서 싱글·멀티·리플레이 재생의 준비 과정(공식 패치 맞춤, 게임 파일 패치와 검증, 내부 해상도,
hosts, 홀펀칭, 리플레이 기록·전적 업로드, 마우스 가두기, 방 알림)이 라크무 런처와 똑같다.

- 엔진은 통합런처 창의 보이지 않는 위젯(tk.Frame)이라 after()·메시지 창·알림 창이 그대로 동작한다.
- 설정은 라크무 런처와 같은 파일(%LOCALAPPDATA%\\RhakMu\\launcher_config.json)을 쓴다.
- 리플레이·로그는 base_dir(%LOCALAPPDATA%\\RTS-Arena\\modules\\rhakmu) 아래에 저장된다.
- rhakmu_core 는 tools/sync_rhakmu.py 가 new-rakum 에서 복사한다. 이 파일은 그 위의 연결부다.
"""
import json
import sys
import threading
import tkinter as tk
from pathlib import Path

CORE = Path(__file__).resolve().parent / "rhakmu_core"

# 라크무 런처 App 에서 가져다 쓰는 메서드 (싱글·멀티·리플레이 재생·방 알림 경로 전체).
# tests/test_rhakmu_engine.py 가 이 목록이 실제 호출 경로를 모두 덮는지 검사한다.
APP_METHODS = (
    "_on_single_play", "_start_single_game",
    "_on_multi_play", "_save_server_ip", "_ask_server_ip_and_launch", "_set_host_and_launch",
    "_launch_prepared_game", "_pin_game_address", "_setup_holepunch", "_sync_rules_from_server",
    "_prepare_game_launch", "_highres_ready", "_sync_package_mode", "_write_game_rules",
    "_rally_setting", "_rally_spawn_setting", "_select24_setting",
    "_turn_frames_setting", "_turn_frames_setting_own", "_server_ip", "_refresh_hosts_view",
    "_play_replay_ingame", "_launch_replay", "_play_replay", "_selected_replay",
    "_start_room_watch", "_poll_room_events", "_show_room_toast",
)

# 통합런처 해상도 선택 → (내부 해상도 1280×720 사용, cnc-ddraw 출력 크기)
RESOLUTIONS = {
    "1024x768": (False, 0, 0),
    "1280x720": (True, 0, 0),
    "1920x1080": (True, 1920, 1080),
    "2560x1440": (True, 2560, 1440),
}

_LAUNCHER = None
SITE_URL = "https://akansas.synology.me"      # 전적 사이트 공개 주소 (arena.json 의 site_url 이 우선)


def core():
    """옮겨 온 라크무 런처 모듈 (launcher.py). 처음 한 번만 불러온다."""
    global _LAUNCHER
    if _LAUNCHER is None:
        if str(CORE) not in sys.path:
            sys.path.insert(0, str(CORE))
        import launcher  # noqa: E402  (rhakmu_core/launcher.py)
        missing = [m for m in APP_METHODS if m not in launcher.App.__dict__]
        if missing:
            raise RuntimeError("라크무 엔진과 통합런처 연결이 맞지 않습니다: " + ", ".join(missing))
        for name in APP_METHODS:
            setattr(RhakMuEngine, name, launcher.App.__dict__[name])
        _LAUNCHER = launcher
    return _LAUNCHER


def upstream() -> dict:
    try:
        return json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class Reported(Exception):
    """라크무 코드가 이미 오류 창을 띄운 실패 (통합런처는 다시 띄우지 않는다)."""


class Var:
    """tk 변수 대신 쓰는 값 상자 (라크무 코드가 get()/set() 만 쓴다). set 하면 on_set 을 부른다."""

    def __init__(self, value="", on_set=None):
        self._v, self._on_set = value, on_set

    def get(self):
        return self._v

    def set(self, value):
        self._v = value
        if self._on_set and value:
            self._on_set(str(value))


class RhakMuEngine(tk.Frame):
    """보이지 않는 위젯. 라크무 런처 App 의 게임 실행 메서드가 여기에 붙는다 (core() 참고)."""

    def __init__(self, master, base_dir, game_dir, status=None, site_url=None):
        L = core()
        super().__init__(master)                       # pack 하지 않는다 (화면에 안 보임)
        self.L = L
        self.base_dir = str(base_dir)
        Path(self.base_dir).mkdir(parents=True, exist_ok=True)
        self._status = status or (lambda text: None)

        # ── 라크무 런처 App.__init__ 중 화면과 무관한 부분 ──
        self.server = L.ServerManager(self.base_dir)   # 통합런처는 로컬 서버를 켜지 않는다 (싱글=오프라인)
        self.cfg = L.load_config(self.base_dir)
        changed = L.apply_default_server(self.cfg)
        if game_dir and self.cfg.get("game_dir") != str(game_dir):
            self.cfg["game_dir"] = str(game_dir)
            changed = True
        if changed:
            self._save()
        self.radmin_session = None
        self.domains = list(self.cfg.get("domains", L.DEFAULT_DOMAINS))
        gd = self.cfg.get("game_dir", L.DEFAULT_GAME_DIR)
        self.winmode = L.WindowModeManager(gd)
        self.latency = L.LatencyPatch(gd)
        self._rally_override = self._select24_override = None
        self._rally_spawn_override = self._turn_frames_override = None
        self._write_game_rules()

        # 라크무 런처 화면에 있던 입력칸·표시줄 대신
        self.gamedir_var = Var(gd)
        self.info_var = Var("", self._status)
        self.saved_ip_var = Var(self.cfg.get("last_server_ip", ""))
        self.radmin_only = Var(bool(self.cfg.get("radmin_only", False)))
        self.lat_status_var = Var("")
        self.room_status_var = Var("")

        # 라크무 런처가 켜져 있는 동안 하던 일: 리플레이 자동 기록, 전적 업로드, 마우스 가두기, 방 알림
        self.arena = L.arena_upload.ArenaUploader(self.base_dir, L.replay_recorder.replay_dir(self.base_dir),
                                                  self.site_url(site_url), L.ARENA_TOKEN)
        self.recorder = L.replay_recorder.Recorder(self.base_dir,
                                                   lambda: self.cfg.get("game_dir", L.DEFAULT_GAME_DIR))
        if self.cfg.get("replay_record", True):
            self.recorder.start()
        if self.cfg.get("arena_upload", True):
            self.arena.start()
        try:
            confine = self.winmode.read_settings().get("confine", True)
        except (OSError, UnicodeError, ValueError):
            confine = True
        self.cursor_guard = L.cursor_guard.CursorGuard(enabled=confine)
        self.cursor_guard.start()
        self._start_room_watch()

    def site_url(self, catalog_url=None) -> str:
        """전적 사이트(리플레이 업로드) 주소. 통합런처는 공개 HTTPS 주소를 쓴다 (토큰이 암호화되어 간다).
        라크무 런처 기본값(http://<IP>:30013)은 쓰지 않고, 사용자가 설정에 따로 적은 주소만 존중한다.
        게임 서버 IP(로비 접속·방 알림·홀펀칭)는 게임 프로토콜이라 그대로 IP 를 쓴다."""
        custom = (self.cfg.get("arena_url") or "").strip()
        if custom and custom.rstrip("/") != self.L.ARENA_URL.rstrip("/"):
            return custom.rstrip("/")
        return (catalog_url or SITE_URL).rstrip("/")

    # ── 라크무 코드가 쓰는 창 관련 값: 통합런처 창 기준 ──
    def winfo_id(self):
        return self.winfo_toplevel().winfo_id()

    def _save(self):
        try:
            self.L.save_config(self.base_dir, self.cfg)
        except OSError:
            pass

    # ── 통합런처가 부르는 기능 ──────────────────────────
    def set_game_dir(self, game_dir):
        game_dir = str(game_dir)
        self.gamedir_var.set(game_dir)
        if self.cfg.get("game_dir") != game_dir:
            self.cfg["game_dir"] = game_dir
            self._save()
        self.winmode = self.L.WindowModeManager(game_dir)
        self.latency = self.L.LatencyPatch(game_dir)

    def game_running(self) -> bool:
        try:
            return bool(self.L.replay_memory.find_game_pid())
        except Exception:
            return False

    def apply_resolution(self, key):
        """내부 해상도(1280×720 패치 사용 여부)와 cnc-ddraw 출력 크기. 실패해도 게임은 실행한다."""
        if key not in RESOLUTIONS:
            return
        highres, width, height = RESOLUTIONS[key]
        if self.cfg.get("viewport_1280", True) != highres:
            self.cfg["viewport_1280"] = highres
            self._save()
        try:
            manager = self.L.WindowModeManager(self.cfg.get("game_dir"))
            if not manager.available:
                return                                  # ddraw 가 없으면 _highres_ready 가 설치한다
            s = manager.read_settings()
            if (s["width"], s["height"]) != (width, height):
                manager.apply_settings(s["windowed"], width, height, shader=s.get("shader", "Bicubic"),
                                       maintas=s.get("maintas", True), renderer=s.get("renderer", "auto"),
                                       confine=s.get("confine", True))
        except Exception:
            pass

    def _run_reporting(self, fn, *args):
        """라크무 코드는 실패하면 스스로 오류 창을 띄우고 돌아온다 → 그 경우를 알아내 Reported 로 알린다."""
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

    def play(self, action, resolution):
        self.apply_resolution(resolution)
        if action == "multi":
            if not self.saved_ip_var.get().strip():
                self.saved_ip_var.set(self.cfg.get("last_server_ip") or self.L.DEFAULT_SERVER_IP)
            self._run_reporting(self._on_multi_play)
        else:
            self._run_reporting(self._on_single_play)

    def play_replay_file(self, path):
        self._run_reporting(self._play_replay_ingame, Path(path))

    def replay_dir(self) -> Path:
        return self.L.replay_recorder.replay_dir(self.base_dir)

    def ensure_tile_mod_async(self, resource_root):
        """라크무 런처처럼 상하대칭 언덕 입구 타일 모드를 기본 설치·갱신 (백그라운드)."""
        if not self.cfg.get("tile_mod_auto", True):
            return
        game = self.cfg.get("game_dir")

        def work():
            try:
                self.L.map_editor_web.ensure_mod(game, resource_root)
            except Exception:
                pass
        threading.Thread(target=work, name="tile-mod-auto", daemon=True).start()

    def shutdown(self):
        for name in ("cursor_guard", "recorder", "arena"):
            try:
                getattr(self, name).stop()
            except Exception:
                pass
        try:
            self.destroy()
        except Exception:
            pass
