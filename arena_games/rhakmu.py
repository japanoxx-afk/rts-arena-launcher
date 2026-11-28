"""라크무 모듈.

규칙: 기능은 통합런처가 직접 실행한다 (CLAUDE.md). 맵 에디터·리플레이 목록·설치는 직접 하고,
게임 실행·리플레이 재생은 아직 라크무 런처를 쓰는 상태로 이전 중이다.

통합런처는 '껍데기'만 담당하고, 실제 게임 준비(패치·hosts·로컬 서버·해상도 적용)는
기존 라크무 런처(RhakMuLauncher_vX.exe)를 숨김 모드(--arena-launch)로 호출해 처리한다.
그래서 라크무 런처가 GitHub에 새 버전을 올리면 통합런처도 그 exe를 받아 그대로 쓴다.

라크무 런처에 필요한 숨김 모드 인터페이스 (bridge/arena_bridge.py):
  --arena-info <out.json>                       버전·업데이트 내역·지원 기능
  --arena-launch single|multi --game-dir D --resolution R
        (멀티는 라크무 런처에 저장된 서버 IP — 기본값 공식 프리서버 — 를 그대로 사용)
  --arena-play-replay <file.rkr> --game-dir D   리플레이를 게임 화면으로 재생 (창 없이)
  --arena-editor --game-dir D                   맵 에디터(브라우저) + 작은 상태 창

리플레이 목록은 통합런처가 직접 보여 준다 (.rkr = gzip JSON 줄, 첫 줄이 머리).
연동 전 라크무 런처에서도 재생은 된다: 모든 라크무 런처는 `RhakMuLauncher.exe <file.rkr>` 로
리플레이를 게임 화면으로 재생한다 (이 경우 라크무 런처 창이 함께 뜬다).

연동 여부는 라크무 version.json 의 "arena_api" 값(1 이상)으로 판단한다. 이 값이 없는
구버전 라크무 런처는 절대 숨김 인자로 실행하지 않는다 (일반 런처 창이 떠 버리므로).
"""
import gzip
import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

from arena_core.net import download, fetch_json
from arena_core.paths import modules_dir
from arena_core.updater import version_key

from .base import NO_WINDOW, GameModule, NotReady

EXE_PREFIX = "RhakMuLauncher_v"


class RhakMu(GameModule):
    id = "rhakmu"
    name = "라크무"
    subtitle = "RHAKMU"
    icon = "icon_rhakmu.png"
    logo = "logo_rhakmu.png"
    hero = "hero_rhakmu"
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
    _editor = None                    # 맵 에디터 웹 서버 (통합런처 프로세스 안)

    # ── 라크무 런처 exe 관리 ─────────────────────────────
    @property
    def module_exe(self) -> Path | None:
        p = self.state.get("module_exe")
        return Path(p) if p and Path(p).is_file() else None

    def arena_supported(self) -> bool:
        return bool(self.module_exe) and int(self.state.get("arena_api") or 0) >= 1

    def check_module_update(self, progress=None) -> str:
        """라크무 런처 최신 버전 확인 → 필요하면 받아서 교체 → 업데이트 내역 갱신."""
        info = fetch_json(self.catalog["version_url"])
        latest = str(info.get("launcher_version", ""))
        url = info.get("launcher_url", "")
        if not latest or not url:
            raise RuntimeError("라크무 런처 버전 정보가 올바르지 않습니다.")
        current = self.module_version()
        updated = False
        if not self.module_exe or version_key(latest) > version_key(current):
            folder = modules_dir(self.id)
            target = folder / f"{EXE_PREFIX}{latest}.exe"
            if progress:
                progress(0, 0, f"라크무 런처 v{latest} 받는 중…")
            download(url, target, progress,
                     expected_size=int(info.get("launcher_size") or 0),
                     sha256=info.get("launcher_sha256", ""))
            if target.read_bytes()[:2] != b"MZ":
                target.unlink(missing_ok=True)
                raise RuntimeError("받은 라크무 런처가 실행 파일이 아닙니다.")
            self.state.update(module_exe=str(target), module_version=latest)
            self.state.pop("arena_info", None)
            for old in folder.glob(f"{EXE_PREFIX}*.exe"):
                if old != target:
                    try:
                        old.unlink()
                    except OSError:
                        pass                    # 실행 중이면 다음 기회에 정리
            updated = True
        if version_key(latest) >= version_key(self.module_version()):
            self.state["arena_api"] = int(info.get("arena_api") or 0)
        self.save()
        if self.arena_supported() and (updated or not self.state.get("arena_info")):
            self._refresh_arena_info()
        if updated:
            return f"라크무 런처를 v{latest}로 업데이트했습니다."
        return f"라크무 런처가 최신 버전입니다 (v{latest})."

    def _refresh_arena_info(self):
        exe = self.module_exe
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "info.json"
            subprocess.run([str(exe), "--arena-info", str(out)], cwd=str(exe.parent),
                           timeout=90, creationflags=NO_WINDOW)
            data = json.loads(out.read_text(encoding="utf-8"))
        self.state["arena_info"] = data
        self.save()

    @property
    def features(self) -> dict:
        return (self.state.get("arena_info") or {}).get("features", {})

    def notes(self) -> str:
        info = self.state.get("arena_info") or {}
        if info.get("notes"):
            return info["notes"]
        if self.module_exe and not self.arena_supported():
            return (f"받아 둔 라크무 런처 v{self.module_version()}는 아직 통합런처 연동(arena_api)을 지원하지 않습니다.\n\n"
                    "연동 기능이 들어간 라크무 런처가 배포되면 자동으로 업데이트되며,\n"
                    "그때부터 이곳에 업데이트 내역이 표시되고 게임을 바로 실행할 수 있습니다.")
        return "라크무 런처 정보를 불러오는 중입니다…\n\n인터넷 연결을 확인한 뒤 '런처 업데이트 확인'을 눌러 주세요."

    # ── 실행 ─────────────────────────────────────────────
    def _require_bridge(self):
        if not self.module_exe:
            raise NotReady("라크무 런처를 아직 받지 못했습니다.\n'런처 업데이트 확인'을 눌러 주세요.")
        if not self.arena_supported():
            raise NotReady("통합런처 연동이 들어간 라크무 런처가 아직 배포되지 않았습니다.\n"
                           f"현재 라크무 런처: v{self.module_version()}")
        return self.module_exe

    def launch(self, action, resolution, ip=None):
        """(프로세스, 바로 게임을 띄웠는지).

        연동 전 라크무 런처는 게임을 직접 띄울 수 없다: 실행 직전 패치·게임판 맞춤·서버 주소를
        라크무 런처가 해야 하므로, 설치 경로를 미리 넣어 둔 라크무 런처 창을 연다."""
        if not self.module_exe:
            raise NotReady("라크무 런처를 아직 받지 못했습니다.\n'라크무 런처 업데이트'를 눌러 주세요.")
        exe = self.module_exe
        if self.arena_supported():
            return self._popen([exe, "--arena-launch", action, "--game-dir", self.game_dir,
                                "--resolution", resolution or self.default_resolution], exe.parent), True
        self._write_rhakmu_game_dir()
        return self._popen([exe], exe.parent), False

    def _write_rhakmu_game_dir(self):
        """라크무 런처 설정(%LOCALAPPDATA%\\RhakMu\\launcher_config.json)의 game_dir 만 바꾼다."""
        root = os.environ.get("LOCALAPPDATA")
        if not root or not self.game_dir:
            return
        path = Path(root) / "RhakMu" / "launcher_config.json"
        try:
            cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
            if not isinstance(cfg, dict):
                return
        except (OSError, ValueError):
            return                                   # 읽을 수 없는 설정은 건드리지 않는다
        if cfg.get("game_dir") == str(self.game_dir):
            return
        cfg["game_dir"] = str(self.game_dir)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".arena.tmp")
            tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass

    # ── 리플레이 ─────────────────────────────────────────
    RACES = ("위국군", "아스트리아", "바르바로이")

    def replay_dirs(self) -> list[Path]:
        """리플레이가 저장되는 폴더들: 통합런처가 받은 라크무 런처 + 따로 쓰던 라크무 런처."""
        dirs = [modules_dir(self.id) / "replays"]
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
            import time
            row["date"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
        return row

    def play_replay(self, path):
        if not self.module_exe:
            raise NotReady("라크무 런처를 아직 받지 못했습니다.\n'라크무 런처 업데이트'를 눌러 주세요.")
        exe = self.module_exe
        if self.arena_supported():
            return self._popen([exe, "--arena-play-replay", str(path), "--game-dir", self.game_dir], exe.parent)
        return self._popen([exe, str(path)], exe.parent)     # 연동 전 라크무 런처: 런처 창과 함께 재생

    # ── 맵 에디터 (통합런처가 직접 실행) ─────────────────────
    EDITOR_REPO, EDITOR_REF = "japanoxx-afk/new-rakum", "main"
    EDITOR_PREFIXES = ("map_editor_web/editor/RhakMuMapEditor.html",
                       "map_editor_web/editor/tiles/", "map_editor_web/mod/")
    EDITOR_FALLBACK = ("map_editor_web/editor/RhakMuMapEditor.html",
                       *(f"map_editor_web/editor/tiles/{t}{k}.js"
                         for t in ("DUNGEON", "EAST", "SAVAGE", "WEST") for k in ("", "_OBJ")),
                       "map_editor_web/mod/flip_ramp_tiles.tar.xz")

    @property
    def editor_root(self) -> Path:
        return modules_dir(self.id) / "map_editor"

    def open_map_editor(self, progress=None):
        """에디터 데이터 준비 → 상하대칭 타일 모드 설치·갱신 → 로컬 웹 서버 → 브라우저.

        라크무 런처를 띄우지 않는다. 서버는 통합런처 프로세스 안에서 돈다 (127.0.0.1:47231)."""
        from arena_core import github_assets
        from . import rhakmu_map_editor as editor

        game = self.game_dir
        if not game:
            raise NotReady("먼저 라크무 설치 경로를 지정하세요.")
        if progress:
            progress(0, 0, "맵 에디터 업데이트 확인 중…")
        github_assets.sync(self.EDITOR_REPO, self.EDITOR_REF, self.EDITOR_PREFIXES, self.editor_root,
                           progress, fallback_files=self.EDITOR_FALLBACK)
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

def _registered_replay_launcher():
    """.rkr 더블클릭에 연결된 라크무 런처 exe (라크무 런처가 켤 때마다 HKCU 에 등록)."""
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
