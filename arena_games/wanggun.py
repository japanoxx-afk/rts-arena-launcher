"""태조왕건 모듈 — 모든 기능을 통합런처가 직접 실행한다 (CLAUDE.md 규칙).

- 게임 실행·경기 자동 기록·리플레이 목록·재생: wanggun_engine (태조왕건 런처 소스를 통합런처 안에서 실행)
- 맵 에디터: 설치 폴더의 MapEditor.exe. 태조왕건 런처처럼 호환 설정(ddraw)·2시·10시 지형을 검증·적용한 뒤 연다.
- 멀티플레이: 게임이 접속하는 옛 주소를 프록시(WG_Net.dll)가 서버 주소(games.wanggeon.server_host)로 바꾼다
  (hosts 파일은 고치지 않는다 — wanggun_holepunch). 게임 안 메뉴에서 싱글·멀티 선택.
- 업데이트: 태조왕건 런처가 새 버전을 내면 sync-wanggun.yml 이 알려 주고(소스가 GitHub 에 있으면 자동으로)
  소스를 다시 옮겨 와 통합런처 새 버전을 만든다. 사용자 PC 는 통합런처 업데이트로 받는다.

태조왕건 런처 exe 는 받지도, 실행하지도 않는다.
"""
import json
import ntpath
import os
import time
from datetime import datetime
from pathlib import Path

from arena_core.net import fetch_json
from arena_core.paths import modules_dir
from arena_core.updater import version_key

from .base import GameModule, NotReady

VERSION_URL = "https://raw.githubusercontent.com/japanoxx-afk/wanggun/main/version.json"
SERVER_IP = "112.159.73.235"          # 태조왕건 서버 (NAS). arena.json games.wanggeon.server_host(도메인)를 풀지 못할 때


class SessionHandle:
    """실행한 게임(기록·재생)을 지켜보는 손잡이. poll() 은 Popen 처럼 실행 중이면 None."""

    def __init__(self, engine, on_end=None):
        self.engine = engine
        self.on_end = on_end

    def poll(self):
        try:
            code = None if self.engine.running() else 0
        except Exception:
            code = 0
        if code is not None and self.on_end:
            on_end, self.on_end = self.on_end, None
            on_end()                                     # 경기가 끝남 → 리플레이 업로드 바로 확인
        return code


class TaejoWanggeon(GameModule):
    id = "wanggeon"
    default_server_ip = SERVER_IP
    name = "태조왕건"
    subtitle = "WANGGEON"
    icon = "icon_wanggeon.png"
    logo = "logo_wanggeon.png"
    hero = "hero_wanggeon"
    p2p_ports = [("UDP", 6112)]        # 참가자가 방장 PC 로 들어오는 게임 포트 (dummyserver: UDP 6112 = IPX/P2P)
    server_key = "wanggun"                 # 프리서버 접속자 (rtsarena WANGGUN_ONLINE_URL)
    required_files = ["WangGun.exe"]
    fallback_folder = "WangGun"
    known_install_dirs = [r"C:\Program Files\태조왕건"]
    play_actions = [("play", "게임 시작")]
    # 태조왕건 런처의 '게임 내부 해상도' (game_launch.MODES 와 같아야 함 — 계약 검사)
    resolutions = [
        ("1280x720", "1280×720 (와이드)"),
        ("1024x576", "1024×576 (와이드)"),
        ("1024x768", "1024×768"),
        ("1280x1024", "1280×1024"),
        ("1920x1080", "1920×1080"),
        ("원본", "800×600 (원본)"),
    ]
    default_resolution = "1280x720"

    _app = None
    _engine = None
    _uploader = None

    # ── 엔진 ─────────────────────────────────────────────
    @property
    def base_dir(self) -> Path:
        return modules_dir(self.id)

    def attach(self, app):
        """통합런처 창이 만들어진 뒤 호출. 태조왕건 런처처럼 시작할 때 맵에디터·지형을 검증·적용하고,
        경기 리플레이(.wgr) 자동 업로드를 시작한다 (태조왕건 런처에는 없던 기능 — 라크무처럼 전적 사이트에 올림)."""
        self._app = app
        self.uploader().start()
        if self.is_installed:
            try:
                self.engine().prepare_map_editor_async()
            except Exception:
                pass                                   # 실행 버튼을 누를 때 오류를 보여 준다

    def engine(self):
        if self._engine is None:
            if self._app is None:
                raise RuntimeError("통합런처 창이 아직 준비되지 않았습니다.")
            from . import wanggun_engine
            status = getattr(self._app, "status", None)
            self._engine = wanggun_engine.WangGunEngine(self._app, self.base_dir, self.game_dir,
                                                        status.set if status else None,
                                                        server_ip=self.server_ip(),
                                                        p2p_port=int(self.catalog.get("p2p_port", 9000)))
        elif self.game_dir and str(self.game_dir) != self._engine.cfg.get("game_dir"):
            self._engine.set_game_dir(self.game_dir)
        return self._engine

    def set_game_dir(self, path):
        valid = super().set_game_dir(path)
        if self._engine is not None:
            self._engine.set_game_dir(valid)
            self._engine.prepare_map_editor_async()
        return valid

    def guess_existing_dir(self) -> str:
        """저장된 경로 → 원래 설치 위치 → 레지스트리(TRIGGER\\Wang GamePath) → 받은 폴더(다운로드) 순."""
        found = super().guess_existing_dir()
        if found:
            return found
        for d in (*_registered_game_dirs(), *_download_dirs()):
            if self.validate(d):
                return str(self.validate(d))
        return ""

    # ── 버전 / 업데이트 내역 ─────────────────────────────
    def engine_info(self) -> dict:
        from . import wanggun_engine
        return wanggun_engine.upstream()

    def module_version(self) -> str:
        return str(self.engine_info().get("launcher_version", ""))

    def notes(self) -> str:
        try:
            from . import wanggun_engine
            text = wanggun_engine.mod("patch_notes").FEATURE_NOTES
            return f"v{self.module_version()} — 태조왕건 런처 기능 (통합런처 내장)\n\n{text}"
        except Exception as exc:  # noqa: BLE001
            return f"업데이트 내역을 불러오지 못했습니다: {exc}"

    def check_module_update(self, progress=None) -> str:
        """태조왕건 런처(wanggun)의 최신 버전과 통합런처에 들어 있는 태조왕건 엔진 버전을 비교한다."""
        info = fetch_json(VERSION_URL)
        latest = str(info.get("launcher_version", ""))
        mine = self.module_version()
        if not latest:
            raise RuntimeError("태조왕건 런처 버전 정보를 읽지 못했습니다.")
        self.state["upstream_version"] = latest
        self.save()
        if version_key(latest) > version_key(mine):
            return (f"태조왕건 런처 v{latest} 가 나왔습니다 (통합런처의 태조왕건 엔진: v{mine}).\n"
                    "통합런처 새 버전에 반영되면 '통합런처 업데이트'로 받을 수 있습니다.")
        return f"태조왕건 엔진이 최신입니다 (v{mine})."

    # ── 실행 ─────────────────────────────────────────────
    def launch(self, action, resolution, ip=None):
        """(손잡이, True). 태조왕건 런처의 '게임 실행' 과정을 통합런처 안에서 그대로 수행한다."""
        if not self.game_dir:
            raise NotReady("먼저 태조왕건 설치 경로를 지정하세요.")
        engine = self.engine()
        if engine.running():
            raise NotReady("태조왕건이 이미 실행 중입니다. 게임을 끈 뒤 다시 실행하세요.")
        self._close_leftover_games()
        engine.server_ip, engine.server_name = self.server_target()   # games.wanggeon.server_host(도메인)를 푼 IP, 도메인
        self._ensure_registry()
        engine.play(resolution or self.default_resolution)
        return SessionHandle(engine, self._poke_upload), True

    # 태조왕건 실행 파일 이름: 원본·DGGL 판 실행 파일, 수정 게임(.wanggun-launcher\\…\\replay-<해상도>)
    GAME_PROCESSES = ("WangGun.exe", "_WangGun.exe", "WangGun-Replay-Trial.exe")

    def leftover_games(self, lister=None) -> list:
        """지금 PC 에 떠 있는 태조왕건 프로세스 [(pid, 이름)] — 통합런처가 모르는 것 (다시 켠 통합런처·다른 런처·끝나다 멈춘 게임)."""
        from arena_core import procs
        return procs.running(self.GAME_PROCESSES, lister)

    def _close_leftover_games(self, lister=None, ask=None, terminate=None):
        """배경음악이 겹쳐 들림 (2026-12-15 사용자 리포트): 게임 한 개 안에서는 음악 스레드(0x424300)가 새 곡을 틀기 전에 늘 앞 곡을 멈춘다
        (4242B0 → 4241E0) — 겹치는 것은 태조왕건이 두 개 떠 있을 때다. 통합런처는 자기가 띄운 게임만 알았다 (`engine.running`):
        통합런처를 껐다 켠 뒤, 창은 사라졌는데 끝나지 않은 게임, 다른 런처로 켠 게임이 있으면 그 위에 또 띄웠다.
        시작·재생 전에 남은 게임을 찾아 물어보고 끝낸다. 끝내지 않으면 새로 띄우지 않는다."""
        from arena_core import procs
        found = self.leftover_games(lister)
        if not found:
            return
        if ask is None:
            if self._app is None:
                raise NotReady("태조왕건이 이미 켜져 있습니다. 그 게임을 끈 뒤 다시 실행하세요.")
            from arena_ui import confirm
            ask = lambda: confirm(  # noqa: E731
                self._app, "태조왕건이 이미 켜져 있습니다",
                f"이 PC 에 태조왕건이 {len(found)}개 켜져 있습니다 (창이 보이지 않아도 남아 있을 수 있습니다).\n"
                "그 위에 또 켜면 배경음악이 겹쳐 들립니다.\n\n켜져 있는 게임을 끝내고 새로 시작할까요?",
                "끝내고 시작", "취소")
        if not ask():
            raise NotReady("켜져 있는 태조왕건을 끈 뒤 다시 실행하세요.")
        failed = [name for pid, name in found if not (terminate or procs.terminate)(pid)]
        if failed and self.leftover_games(lister):
            raise NotReady("켜져 있는 태조왕건을 끝내지 못했습니다. 작업 관리자에서 " + ", ".join(sorted(set(failed))) + " 을 끝낸 뒤 다시 실행하세요.")
        from arena_core import reporter
        reporter.log.info("태조왕건: 남아 있던 게임 %d개를 끝내고 시작 (%s)", len(found), ", ".join(n for _, n in found))

    # ── 리플레이 ─────────────────────────────────────────
    def replay_dirs(self) -> list[Path]:
        return [self.base_dir / "Replays"]

    def list_replays(self) -> list[dict]:
        if not self.game_dir:
            raise NotReady("먼저 태조왕건 설치 경로를 지정하세요.")
        from . import wanggun_engine
        details = wanggun_engine.mod("replay_details")
        rows = []
        for path, item in self.engine().replays().items():
            row = {"path": Path(path), "mtime": 0.0, "date": "", "map": Path(path).stem, "players": "", "ok": True}
            try:
                stamp = datetime.fromisoformat(item["finished_at"]).astimezone()
                row["mtime"] = stamp.timestamp()
                row["date"] = stamp.strftime("%Y-%m-%d %H:%M")
            except (KeyError, ValueError):
                pass
            row["map"] = ntpath.splitext(ntpath.basename(item.get("map", "")))[0] or row["map"]
            seconds = int(item.get("duration_seconds", 0) or 0)
            extra = f"{seconds // 60:02}:{seconds % 60:02} · {item.get('resolution', '')}"
            if item.get("storage") and item["storage"] != "자동":
                extra += f" · {item['storage']}"
            try:
                players = details.read_participants(path)
                row["players"] = ",  ".join(f"{p['name']} ({p['faction']})" for p in players)
            except Exception:  # noqa: BLE001
                pass
            row["players"] = f"{row['players']}   [{extra}]" if row["players"] else f"[{extra}]"
            rows.append(row)
        rows.sort(key=lambda r: r["mtime"], reverse=True)
        return rows

    def replay_summary(self, path) -> tuple[dict, str]:
        """.wgr 요약: 경기 키 = 맵·참가자·끝난 시각(10분 단위; 두 PC 가 같은 경기면 같음), 길이·해상도·참가자."""
        import hashlib
        from . import wanggun_engine
        p = Path(path)
        item = {}
        try:
            item = self.engine().replays().get(str(p)) or next(
                (v for k, v in self.engine().replays().items() if Path(k) == p), {})
        except Exception:  # noqa: BLE001
            pass
        names = []
        try:
            names = [f"{x['name']} ({x['faction']})" for x in wanggun_engine.mod("replay_details").read_participants(p)]
        except Exception:  # noqa: BLE001
            pass
        mapname = ntpath.splitext(ntpath.basename(item.get("map", "")))[0] or p.stem
        stamp = ""
        try:
            t = datetime.fromisoformat(item["finished_at"]).astimezone()
            stamp = t.strftime("%Y-%m-%d %H:") + f"{t.minute // 10}0"
        except (KeyError, ValueError):
            pass
        key = hashlib.sha1(f"wanggeon|{mapname}|{stamp}|{','.join(sorted(names))}".encode()).hexdigest()[:16] \
            if stamp and names else ""
        safe = {k: v for k, v in item.items() if isinstance(v, (str, int, float, bool)) and k != "path"}
        text = [f"파일: {p.name} ({p.stat().st_size:,} 바이트)", f"경기: {mapname} · 끝난 시각 {item.get('finished_at', '?')}",
                "참가자: " + (", ".join(names) or "(읽지 못함)"), f"기록 정보: {json.dumps(safe, ensure_ascii=False)[:2000]}"]
        return {"key": key, "label": f"태조왕건 {mapname} · {', '.join(names)}"}, "\n".join(text)

    def play_replay(self, path):
        if not self.game_dir:
            raise NotReady("먼저 태조왕건 설치 경로를 지정하세요.")
        engine = self.engine()
        if engine.running():
            raise NotReady("태조왕건이 실행 중입니다. 게임을 끈 뒤 다시 재생하세요.")
        self._close_leftover_games()
        self._ensure_registry()
        engine.play_replay(path)
        return SessionHandle(engine)

    # ── 맵 에디터 ─────────────────────────────────────────
    def open_map_editor(self, progress=None):
        """태조왕건 런처의 '수정 맵에디터 실행'과 같다: 호환 설정·지형 적용 → 설치 폴더의 MapEditor.exe."""
        from . import wanggun_engine
        game = self.game_dir
        if not game:
            raise NotReady("먼저 태조왕건 설치 경로를 지정하세요.")
        if not (game / "MapEditor.exe").is_file():
            raise NotReady(f"설치 폴더에 MapEditor.exe 가 없습니다.\n{game}")
        if progress:
            progress(0, 0, "맵 에디터 호환 설정·지형 확인 중…")
        wanggun_engine.ensure_patches(self.base_dir)
        status = wanggun_engine.mod("map_editor_runtime").prepare_editor(game, self.base_dir)
        if "적용 완료" not in status:
            raise NotReady(status)
        wanggun_engine.mod("process_launch").external_popen([str(game / "MapEditor.exe")], cwd=str(game))
        return None, ""

    # ── 에러리포트 ───────────────────────────────────────
    def report_sections(self) -> list:
        """태조왕건 진단: 엔진 버전, 원본 게임 파일 해시(지원 여부), 설정(비밀값 제외), 최근 기록·재생 작업 상태,
        수정 게임 폴더의 ddraw.ini·오류 파일, 맵에디터 준비 결과, hosts."""
        return [{"name": f"태조왕건 진단 리포트 (엔진 v{self.module_version()})", "text": self._diagnostics()}]

    def _diagnostics(self) -> str:
        import hashlib
        import zipfile
        from . import wanggun_engine
        out = [f"엔진: 태조왕건 런처 v{self.module_version()} ({self.engine_info().get('source', '')})",
               f"설치 경로: {self.state.get('game_dir', '(없음)')}", f"작업 폴더: {self.base_dir}",
               self.uploader().describe()]
        try:
            now = self.leftover_games()
            out.append("켜져 있는 태조왕건 프로세스: " + (", ".join(f"{n}({pid})" for pid, n in now) or "없음"))
        except Exception as e:  # noqa: BLE001
            out.append(f"켜져 있는 태조왕건 프로세스: 확인 못 함 ({e})")
        game = self.game_dir
        try:
            with zipfile.ZipFile(wanggun_engine.patches_path(self.base_dir)) as z:
                manifest = json.loads(z.read("manifest.json"))
            out.append(f"수정 데이터: {manifest.get('id')} (모드 {', '.join(manifest.get('modes', {}))})")
            for name, expected in manifest.get("source", {}).items():
                p = game / name if game else None
                if not p or not p.is_file():
                    out.append(f"  {name}: 없음")
                    continue
                actual = hashlib.sha256(p.read_bytes()).hexdigest()
                out.append(f"  {name}: {'지원 버전' if actual == expected else '지원하지 않는 버전 ' + actual[:16]}")
            if game:
                root = game / ".wanggun-launcher" / manifest.get("id", "")
                for folder in sorted(root.glob("replay-*")) if root.is_dir() else []:
                    out.append(f"수정 게임 폴더: {folder.name}")
                    ini = folder / "ddraw.ini"
                    if ini.is_file():
                        values = wanggun_engine.mod("display_config").read_global(
                            ini.read_text(encoding="utf-8", errors="replace"))
                        out.append("  [ddraw] " + "; ".join(f"{k}={v}" for k, v in values.items())[:1500])
                    from . import wanggun_holepunch as hp
                    out.append(f"  홀펀칭 DLL: {hp.state(folder)}; " + (folder / hp.INI).read_text(encoding="ascii", errors="replace")
                               .replace("\n", " ") if (folder / hp.INI).is_file() else f"  홀펀칭 DLL: {hp.state(folder)}")
                    tail = hp.log_tail(folder)
                    if tail:
                        out.append("  wgp2p.log: " + tail.replace("\n", " | "))
                    for err in sorted(folder.glob("*.err"))[-3:] + sorted(folder.glob("*.ERR"))[-3:]:
                        out.append(f"  {err.name}: " + err.read_text(encoding="cp949", errors="replace")[-1500:])
        except Exception as exc:  # noqa: BLE001
            out.append(f"수정 데이터 확인 실패: {exc}")
        cfg_path = self.base_dir / "launcher_config.json"
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            cfg = {k: v for k, v in cfg.items() if not any(s in k.lower() for s in ("token", "pass", "secret"))}
            out.append("설정: " + json.dumps(cfg, ensure_ascii=False))
        except (OSError, ValueError):
            out.append("설정: (없음)")
        log = self.base_dir / "mapeditor-compat.log"
        if log.is_file():
            out.append("맵에디터 준비: " + log.read_text(encoding="utf-8", errors="replace")[:500])
        if self._engine is not None and self._engine.p2p_status:
            out.append("홀펀칭 (마지막 실행): " + self._engine.p2p_status)
        if self.portmap_result:
            out.append("P2P 포트 (게임 시작 때): " + " / ".join(self.portmap_result.get("lines", [])))
        from . import wanggun_engine
        sessions = wanggun_engine.session_root() / "WGReplay" / "sessions"
        try:
            recent = sorted((p for p in sessions.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[-5:]
        except OSError:
            recent = []
        for s in recent:
            when = time.strftime("%m-%d %H:%M", time.localtime(s.stat().st_mtime))
            try:
                status = (s / "status.json").read_text(encoding="utf-8")[:800]
            except OSError:
                status = "(status.json 없음)"
            out.append(f"작업 {s.name[:8]} ({when}): {status}")
            for f in list(s.glob("*.failed"))[-2:]:
                out.append(f"  {f.name}: " + f.read_text(encoding="ascii", errors="replace")[:800])
        try:
            L = wanggun_engine.core()
            hosts = Path(L.HOSTS_PATH).read_text(encoding="utf-8", errors="replace").splitlines()
            out.append("hosts: " + " | ".join(l.strip() for l in hosts
                                              if any(d in l for d in L.DEFAULT_DOMAINS) and not l.strip().startswith("#")))
        except Exception:  # noqa: BLE001
            pass
        try:
            from . import wanggun_reg
            out.append(wanggun_reg.report())
        except Exception as e:  # noqa: BLE001
            out.append(f"레지스트리: 읽지 못함 ({e})")
        try:
            from . import wanggun_wsk
            out.append(wanggun_wsk.report(self.game_dir))
        except Exception as e:  # noqa: BLE001
            out.append(f"wsk.dat: 읽지 못함 ({e})")
        return "\n".join(out)

    def _ensure_registry(self):
        """게임이 시작할 때 읽는 설치 정보(HKLM\\Software\\TRIGGER\\Wang GamePath)가 없으면 '다시 인스톨 하세요' 로 끝난다 → 채운다.
        CD 키(wsk.dat 수정 시각 + TitleNO)도 맞춘다 (wanggun_wsk)."""
        from arena_core import reporter
        from . import wanggun_reg
        try:
            done = wanggun_reg.ensure(self.game_dir)
        except OSError as e:
            reporter.log.warning("태조왕건 설치 정보(레지스트리)를 쓰지 못함: %s", e)
            done = ""
        if done:
            reporter.log.info(done)
        from . import wanggun_wsk
        try:
            fixed = wanggun_wsk.repair(self.game_dir)
        except OSError as e:
            reporter.log.warning("태조왕건 wsk.dat 시각을 되돌리지 못함 (CD-KEY 오류가 날 수 있음): %s", e)
            return
        if fixed:
            reporter.log.info("태조왕건 wsk.dat 수정 시각을 원래대로 (CD-KEY): %s", ", ".join(fixed))

    # ── 리플레이 자동 업로드 ─────────────────────────────
    def uploader(self):
        if self._uploader is None:
            from arena_core import replay_upload, reporter
            site = (self._catalog() or {}).get("site_url") or "https://akansas.synology.me"
            self._uploader = replay_upload.ReplayUploader(
                self.server_key, self.replay_dirs, ".wgr", site, reporter.upload_token, self.base_dir)
        return self._uploader

    def _poke_upload(self):
        if self._uploader is not None:
            self._uploader.poke()

    def stop_services(self):
        if self._uploader is not None:
            self._uploader.stop()
        if self._engine is not None:
            self._engine.shutdown()
            self._engine = None


def _registered_game_dirs():
    """원래 설치본이 레지스트리에 남긴 게임 폴더 (태조왕건 런처의 map_sync 와 같은 키)."""
    if os.name != "nt":
        return []
    import winreg
    out = []
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\TRIGGER\Wang", 0, winreg.KEY_READ | view) as k:
                out.append(winreg.QueryValueEx(k, "GamePath")[0])
        except OSError:
            continue
    return out


def _download_dirs():
    """NAS 설치본을 받아 푼 기본 위치 (다운로드 폴더 아래, 한두 단계)."""
    base = Path.home() / "Downloads"
    out = []
    for pattern in ("*", "*/*", "DGGL/Games/*"):
        try:
            out += [p for p in base.glob(pattern) if p.is_dir() and (p / "WangGun.exe").is_file()]
        except OSError:
            pass
    return out
