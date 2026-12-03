"""라크무 모듈 — 모든 기능을 통합런처가 직접 실행한다 (CLAUDE.md 규칙).

- 게임 실행(싱글·멀티)·리플레이 재생: rhakmu_engine (라크무 런처 소스를 통합런처 안에서 실행)
- 리플레이 목록: .rkr 머리(gzip JSON 첫 줄)를 직접 읽음
- 맵 에디터: rhakmu_core/map_editor_web.py 를 통합런처 안에서 실행, 데이터는 new-rakum 에서 동기화
- 업데이트: 라크무 런처(new-rakum)가 새 버전을 내면 GitHub Actions 가 소스를 다시 옮겨 와
  통합런처 새 버전을 자동 배포한다 (.github/workflows/sync-rhakmu.yml). 사용자 PC 는 통합런처 업데이트로 받는다.

라크무 런처 exe 는 받지도, 실행하지도 않는다.
"""
import gzip
import json
import os
import shlex
import time
from pathlib import Path

from arena_core.net import fetch_json
from arena_core.paths import modules_dir
from arena_core.updater import version_key

from .base import GameModule, NotReady

VERSION_URL = "https://raw.githubusercontent.com/japanoxx-afk/new-rakum/main/version.json"


class GameHandle:
    """실행한 게임을 지켜보는 손잡이. poll() 은 Popen 처럼 실행 중이면 None."""

    def __init__(self, engine, start_grace=60.0):
        self.engine = engine
        self.started = time.monotonic()
        self.grace = start_grace
        self.seen = False

    def poll(self):
        running = self.engine.game_running()
        if running:
            self.seen = True
            return None
        if not self.seen and time.monotonic() - self.started < self.grace:
            return None                                # 아직 뜨는 중 (공식 패치 맞춤·패치 적용 시간)
        return 0


class RhakMu(GameModule):
    default_server_ip = "112.159.73.235"      # 라크무 공용 서버 (games.rhakmu.server_host 를 풀지 못할 때)
    id = "rhakmu"
    name = "라크무"
    subtitle = "RHAKMU"
    icon = "icon_rhakmu.png"
    logo = "logo_rhakmu.png"
    hero = "hero_rhakmu"
    server_key = "rakmu"                 # 프리서버 접속자 (rtsarena RAKMU_ONLINE_URL)
    required_files = ["Launcher.exe", "Rhakmu.exe"]
    fallback_folder = "RhakMu"
    known_install_dirs = [r"C:\Program Files (x86)\TriggerSoft\RhakMu"]
    play_actions = [("multi", "멀티플레이"), ("single", "싱글플레이")]
    resolutions = [
        ("1024x768", "1024×768 (원본)"),
        ("1280x720", "1280×720 (와이드)"),
        ("1920x1080", "1920×1080 (와이드 확대)"),
        ("2560x1440", "2560×1440 (와이드 확대)"),
    ]
    default_resolution = "1280x720"

    _app = None          # 통합런처 창 (엔진이 붙는 Tk 루트)
    _engine = None       # rhakmu_engine.RhakMuEngine
    _editor = None       # 맵 에디터 웹 서버

    # ── 엔진 ─────────────────────────────────────────────
    def attach(self, app):
        """통합런처 창이 만들어진 뒤 호출. 설치되어 있으면 엔진(기록·업로드·방 알림)을 바로 켠다."""
        self._app = app
        self._cleanup_old_launcher_exe()
        if self.is_installed:
            try:
                self.engine()
            except Exception:
                pass                                   # 실행 버튼을 누를 때 오류를 보여 준다

    @property
    def base_dir(self) -> Path:
        return modules_dir(self.id)

    def engine(self):
        if self._engine is None:
            if self._app is None:
                raise RuntimeError("통합런처 창이 아직 준비되지 않았습니다.")
            from . import rhakmu_engine
            status = getattr(self._app, "status", None)
            self._engine = rhakmu_engine.RhakMuEngine(self._app, self.base_dir, self.game_dir,
                                                      status.set if status else None,
                                                      site_url=(self._catalog() or {}).get("site_url"),
                                                      server=self.server_target())
            self._tile_mod_on_start()
        elif self.game_dir and str(self.game_dir) != self._engine.cfg.get("game_dir"):
            self._engine.set_game_dir(self.game_dir)
        return self._engine

    def _tile_mod_on_start(self):
        """라크무 런처처럼 시작할 때 상하대칭 언덕 입구 타일 모드를 설치·갱신한다 (백그라운드).
        이 입구를 쓴 맵은 함께 하는 모든 PC 에 모드가 있어야 하므로 맵 에디터를 안 열어도 한다."""
        import threading
        from arena_core import github_assets
        engine = self._engine

        def work():
            try:
                github_assets.sync(self.EDITOR_REPO, self.EDITOR_REF, ("map_editor_web/mod/",), self.editor_root,
                                   fallback_files=("map_editor_web/mod/flip_ramp_tiles.tar.xz",))
            except Exception:
                if not self._mod_ready():
                    return
            engine.ensure_tile_mod_async(self.editor_root)
        threading.Thread(target=work, name="tile-mod-sync", daemon=True).start()

    def set_game_dir(self, path):
        valid = super().set_game_dir(path)
        if self._engine is not None:
            self._engine.set_game_dir(valid)
        return valid

    def _cleanup_old_launcher_exe(self):
        """이전 통합런처(v1.0.2 이하)가 받아 두던 라크무 런처 exe 정리 — 이제 쓰지 않는다."""
        for old in self.base_dir.glob("RhakMuLauncher_v*.exe"):
            try:
                old.unlink()
            except OSError:
                pass
        for key in ("module_exe", "module_version", "arena_api", "arena_info"):
            self.state.pop(key, None)

    # ── 버전 / 업데이트 내역 ─────────────────────────────
    def engine_info(self) -> dict:
        from . import rhakmu_engine
        return rhakmu_engine.upstream()

    def module_version(self) -> str:
        return str(self.engine_info().get("launcher_version", ""))

    def notes(self) -> str:
        try:
            from . import rhakmu_engine
            return rhakmu_engine.core().NOTES
        except Exception as exc:  # noqa: BLE001
            return f"업데이트 내역을 불러오지 못했습니다: {exc}"

    def check_module_update(self, progress=None) -> str:
        """라크무 런처(new-rakum)의 최신 버전과 통합런처에 들어 있는 라크무 엔진 버전을 비교한다."""
        info = fetch_json(VERSION_URL)
        latest = str(info.get("launcher_version", ""))
        mine = self.module_version()
        if not latest:
            raise RuntimeError("라크무 런처 버전 정보를 읽지 못했습니다.")
        self.state["upstream_version"] = latest
        self.save()
        if version_key(latest) > version_key(mine):
            return (f"라크무 런처 v{latest} 가 나왔습니다 (통합런처의 라크무 엔진: v{mine}).\n"
                    "자동으로 통합런처 새 버전이 만들어지며, '통합런처 업데이트'로 받으면 반영됩니다.")
        return f"라크무 엔진이 최신입니다 (v{mine})."

    # ── 에러리포트 ───────────────────────────────────────
    def report_sections(self) -> list:
        """라크무 런처의 '진단 리포트'와 같은 내용: PC 사양, 게임 파일 상태(해시), 설정(비밀번호·토큰 가림),
        최근 실행 오류(launcher-errors.log), ddraw.ini, RhakMU.ERR, Launcher.LOG, rkp2p.log."""
        from . import rhakmu_engine
        L = rhakmu_engine.core()
        cfg = self._engine.cfg if self._engine is not None else L.load_config(str(self.base_dir))
        game = str(self.game_dir or cfg.get("game_dir", L.DEFAULT_GAME_DIR))
        text = L.diag_report.build_report(str(self.base_dir), game, L.APP_VERSION, cfg)
        ip, name = self.server_target()
        text += (f"\n\n[통합런처 배틀넷 주소] 서버 {name} ({ip}) · hosts 파일은 고치지 않음 (프록시 TG_Net.dll 이 접속 주소를 바꿈)\n"
                 f"마지막 설정: {(self._engine.lobby_status if self._engine is not None else '') or '(아직 멀티 실행 안 함)'}")
        return [{"name": f"라크무 진단 리포트 (엔진 v{L.APP_VERSION})", "text": text}]

    # ── 실행 ─────────────────────────────────────────────
    def launch(self, action, resolution, ip=None):
        """(손잡이, True). 라크무 런처의 실행 과정을 통합런처 안에서 그대로 수행한다."""
        if not self.game_dir:
            raise NotReady("먼저 라크무 설치 경로를 지정하세요.")
        engine = self.engine()
        if engine.game_running():
            raise NotReady("라크무가 이미 실행 중입니다. 게임을 끈 뒤 다시 실행하세요.")
        engine.server_ip, engine.server_name = self.server_target()   # games.rhakmu.server_host(도메인)를 푼 IP, 도메인
        engine.play(action, resolution or self.default_resolution)
        return GameHandle(engine), True

    # ── 리플레이 ─────────────────────────────────────────
    RACES = ("위국군", "아스트리아", "바르바로이")

    def replay_dirs(self) -> list[Path]:
        """리플레이 폴더: 통합런처(라크무 엔진)가 기록한 곳 + 따로 쓰던 라크무 런처 폴더."""
        dirs = [self.base_dir / "replays"]
        exe = _registered_replay_launcher()
        if exe:
            dirs.append(Path(exe).parent / "replays")
        out = []
        for d in dirs:
            try:
                key = d.resolve()
            except OSError:
                continue
            if key not in [o.resolve() for o in out]:
                out.append(d)
        return out

    def list_replays(self) -> list[dict]:
        rows = []
        for d in self.replay_dirs():
            if not d.is_dir():
                continue
            for path in d.glob("*.rkr"):
                rows.append(self._replay_row(path))
        rows.sort(key=lambda r: r["mtime"], reverse=True)
        return rows

    def _replay_row(self, path: Path) -> dict:
        st = path.stat()
        row = {"path": path, "mtime": st.st_mtime, "date": "", "map": path.stem, "players": "", "ok": True}
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                h = json.loads(f.readline())
            row["date"] = str(h.get("date", "")).replace("T", " ")[:16]
            row["map"] = Path(str(h.get("map", "")).replace("\\", "/")).stem or path.stem
            row["players"] = ",  ".join(
                f"{p.get('name', '?')} ({self.RACES[p['race']] if p.get('race') in (0, 1, 2) else '?'})"
                for p in h.get("players", []) if isinstance(p, dict))
        except (OSError, ValueError, EOFError):
            row["ok"] = False
        if not row["date"]:
            row["date"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
        return row

    def replay_summary(self, path) -> tuple[dict, str]:
        """.rkr 요약: 경기 키 = 맵·시드·참가자 (같은 경기면 두 PC 가 같음), 규칙·턴 설정, 기록 길이,
        동기화 검사값(chk) 마지막 몇 개, 기록이 정상으로 끝났는지(마지막 줄 잘림 = 튕김)."""
        import hashlib
        p = Path(path)
        head, checks, last_f, last_t, lines, cut, start = {}, [], 0, 0.0, 0, False, {}
        with gzip.open(p, "rt", encoding="utf-8") as f:
            head = json.loads(f.readline())
            try:
                for line in f:
                    lines += 1
                    try:
                        d = json.loads(line)
                    except ValueError:
                        cut = True
                        break
                    if isinstance(d.get("f"), int):
                        last_f, last_t = d["f"], d.get("t", last_t)
                    checks.extend(c for c in d.get("chk") or [] if isinstance(c, list))
                    if isinstance(d.get("start"), dict):
                        start = d["start"]
            except (EOFError, OSError, gzip.BadGzipFile):
                cut = True
        players = [p_ for p_ in head.get("players", []) if isinstance(p_, dict)]
        names = [str(x.get("name", "?")) for x in players]
        mapname = Path(str(head.get("map", "")).replace("\\", "/")).stem
        key = hashlib.sha1(f"rhakmu|{mapname}|{head.get('seed')}|{','.join(sorted(names))}".encode()).hexdigest()[:16]
        local = head.get("local")
        me = next((x.get("name") for x in players if x.get("index") == local), local)
        text = [f"파일: {p.name} ({p.stat().st_size:,} 바이트)",
                f"경기: {mapname} · {str(head.get('date', '')).replace('T', ' ')} · 기록한 사람: {me} (번호 {local})",
                "참가자: " + ", ".join(f"{x.get('index')}={x.get('name')}"
                                      f"({self.RACES[x['race']] if x.get('race') in (0, 1, 2) else '?'})" for x in players),
                f"시드 {head.get('seed')} · 옵션 {head.get('options')} · frame0 {head.get('frame0')} · 명령 기록 {head.get('commands')}",
                f"규칙: {json.dumps(head.get('rules', {}), ensure_ascii=False)}",
                f"시작 상태: {json.dumps(start, ensure_ascii=False)}",
                f"기록 길이: 프레임 {last_f} · {int(last_t) // 60:02}:{int(last_t) % 60:02} · {lines} 줄 · "
                + ("마지막 줄이 잘림 (게임이 갑자기 꺼짐)" if cut else "정상 종료"),
                f"동기화 검사값 {len(checks)}개 [프레임, rand, LCG, 유닛 해시, 유닛 수] — 마지막 5개:"]
        text += [f"  {c}" for c in checks[-5:]]
        label = f"라크무 {mapname} · {', '.join(names)} · {str(head.get('date', ''))[:16].replace('T', ' ')}"
        return {"key": key, "label": label}, "\n".join(text)

    def play_replay(self, path):
        if not self.game_dir:
            raise NotReady("먼저 라크무 설치 경로를 지정하세요.")
        engine = self.engine()
        engine.play_replay_file(path)
        return GameHandle(engine)

    # ── 맵 에디터 ─────────────────────────────────────────
    EDITOR_REPO, EDITOR_REF = "japanoxx-afk/new-rakum", "main"
    EDITOR_PREFIXES = ("map_editor_web/editor/RhakMuMapEditor.html",
                       "map_editor_web/editor/tiles/", "map_editor_web/mod/")
    EDITOR_FALLBACK = ("map_editor_web/editor/RhakMuMapEditor.html",
                       *(f"map_editor_web/editor/tiles/{t}{k}.js"
                         for t in ("DUNGEON", "EAST", "SAVAGE", "WEST") for k in ("", "_OBJ")),
                       "map_editor_web/mod/flip_ramp_tiles.tar.xz")

    @property
    def editor_root(self) -> Path:
        return self.base_dir / "map_editor"

    def _mod_ready(self) -> bool:
        return (self.editor_root / "map_editor_web" / "mod" / "flip_ramp_tiles.tar.xz").is_file()

    def open_map_editor(self, progress=None):
        """에디터 데이터 준비 → 타일 모드 설치·갱신 → 로컬 웹 서버(통합런처 안) → 브라우저."""
        from arena_core import github_assets
        from . import rhakmu_engine
        editor = rhakmu_engine.core().map_editor_web

        game = self.game_dir
        if not game:
            raise NotReady("먼저 라크무 설치 경로를 지정하세요.")
        if progress:
            progress(0, 0, "맵 에디터 업데이트 확인 중…")
        github_assets.sync(self.EDITOR_REPO, self.EDITOR_REF, self.EDITOR_PREFIXES, self.editor_root,
                           progress, fallback_files=self.EDITOR_FALLBACK)
        html = self.editor_root / self.EDITOR_FALLBACK[0]
        if not html.is_file():
            raise NotReady("맵 에디터 파일을 받지 못했습니다 (GitHub 연결 실패).\n"
                           "인터넷 연결과 보안 프로그램(github.com 차단 여부)을 확인한 뒤 다시 눌러 주세요.")
        mod_note = ""
        try:
            r = editor.ensure_mod(game, self.editor_root)
            mod_note = {"installed": "상하대칭 언덕 입구 타일 모드를 설치했습니다.",
                        "updated": "상하대칭 언덕 입구 타일 모드를 최신으로 갱신했습니다."}.get(r, "")
        except PermissionError:
            mod_note = "타일 모드를 설치할 권한이 없습니다 (관리자 권한으로 통합런처를 실행하세요)."
        except (OSError, RuntimeError) as exc:
            mod_note = f"타일 모드 설치 실패: {exc}"
        if self._editor is None:
            self._editor = editor.EditorServer(self.editor_root)
        try:
            url = self._editor.open(game)
        except OSError as exc:
            if getattr(exc, "errno", None) in (98, 10048):
                raise NotReady(f"맵 에디터 포트 {editor.PORT} 를 다른 프로그램이 쓰고 있습니다.\n"
                               "라크무 런처의 맵 에디터가 켜져 있으면 그 런처를 닫고 다시 누르세요.")
            raise
        return url, mod_note

    def stop_services(self):
        if self._editor is not None:
            self._editor.stop()
        if self._engine is not None:
            self._engine.shutdown()
            self._engine = None


def _registered_replay_launcher():
    """.rkr 더블클릭에 연결된 라크무 런처 exe (따로 쓰던 라크무 런처의 리플레이 폴더를 찾기 위해)."""
    if os.name != "nt":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Classes\RhakMu.Replay\shell\open\command") as k:
            cmd = winreg.QueryValueEx(k, "")[0]
        exe = shlex.split(cmd, posix=False)[0].strip('"')
        return exe if os.path.isfile(exe) else None
    except (OSError, ValueError, IndexError):
        return None
