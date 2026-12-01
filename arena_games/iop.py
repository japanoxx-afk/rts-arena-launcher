"""임팩트 오브 파워 모듈 — 모든 기능을 통합런처가 직접 실행한다 (CLAUDE.md 규칙).

임팩트 오브 파워 런처(japanoxx-afk/iop)는 Python(Tk)이라 원본 코드를 그대로 통합런처 안에서 돌린다 (iop_engine).
- 게임 실행: 원본 [게임 시작] — cnc-ddraw 설치, iop.exe 기준 해시 확인(다르면 GitHub 에서 복구), 화염병 수정,
  생산 단축키, 고지대 시야, 화면 안정성 패치, (서버를 지정했으면) hosts·서버 주소·A·B 파일 비교 → 실행 + 경과 시간 표시.
- 맵 에디터: 원본 웹 맵 에디터 (통합런처가 127.0.0.1 서버를 띄우고 브라우저로 연다).
- 밸런스 편집·프리서버 ON/OFF·멀티 맵 뷰어·맵 에디터(창)·생산 단축키: 톱니 메뉴 [IOP 도구] = 원본 런처의 탭 그대로.
- 리플레이: 게임이 지원하지 않는다 (원본 런처도 없음).

임팩트 오브 파워 런처 exe 는 받지도, 실행하지도 않는다.
"""
import json
import re
from pathlib import Path

from arena_core.paths import modules_dir

from .base import GameModule, NotReady

MANIFEST_URL = "https://raw.githubusercontent.com/japanoxx-afk/iop/main/update-manifest.json"
RES_43 = ("1024x768", "1280x960", "1600x1200")
RES_169 = ("1280x720", "1600x900", "1920x1080", "2560x1440")


class GameHandle:
    def __init__(self, window):
        self.window = window

    def poll(self):
        try:
            return self.window.game_state()
        except Exception:  # noqa: BLE001
            return 0


class ImpactOfPower(GameModule):
    id = "iop"
    name = "임팩트 오브 파워"
    subtitle = "IMPACT OF POWER"
    icon = "icon_iop.png"
    logo = "hero_iop_100.png"
    hero = "hero_iop"
    server_key = "iop"
    required_files = ["iop.exe"]
    fallback_folder = "IOP"
    p2p_ports = [("TCP", 4801), ("UDP", 4802)]     # 방(방장 TCP 4801)·게임(UDP 4802): 방화벽 허용 + UPnP (arena_core/portmap)
    play_actions = [("play", "게임 실행")]
    # 원본 런처의 '화면 비율·해상도' (4:3 / 16:9 는 해상도에서 정해진다)
    resolutions = [*[(r, f"{r.replace('x', '×')} (4:3)") for r in RES_43],
                   *[(r, f"{r.replace('x', '×')} (16:9)") for r in RES_169]]
    default_resolution = "1024x768"

    _app = None
    _window = None

    @property
    def base_dir(self) -> Path:
        return modules_dir(self.id)

    def attach(self, app):
        self._app = app
        if self.is_installed:
            try:
                self.window()
            except Exception:  # noqa: BLE001 — 실행 버튼을 누를 때 오류를 보여 준다
                pass

    def window(self):
        """원본 런처 창 (숨김). 처음 부를 때 만든다."""
        if self._window is None:
            if self._app is None:
                raise RuntimeError("통합런처 창이 아직 준비되지 않았습니다.")
            from . import iop_engine
            self._window = iop_engine.create(self._app, self.base_dir, self.game_dir)
            ip = str(self.catalog.get("server_ip") or "")
            if ip and not self._window.mapping_ip.get().strip():      # arena.json 에 공용 서버가 정해져 있으면 기본값
                self._window.mapping_ip.set(ip)
        else:
            self._window.set_game_dir(self.game_dir)
        return self._window

    def set_game_dir(self, path):
        valid = super().set_game_dir(path)
        if self._window is not None:
            self._window.set_game_dir(valid)
        return valid

    # ── 설정 ─────────────────────────────────────────────
    def radio_groups(self) -> list:
        return [{"label": "화면 모드", "value": 1 if self.state.get("mode") == "full" else 0,
                 "choices": [(0, "창 모드"), (1, "전체 화면")],
                 "set": lambda v: self._set("mode", "full" if v else "window")}]

    def options(self) -> list:
        return [{"type": "action", "label": "IOP 도구 (밸런스·서버·맵 뷰어·단축키)", "run": self.open_tools},
                {"type": "action", "label": "세이브 폴더 열기", "run": self.open_saves}]

    def _set(self, key, value):
        self.state[key] = value
        self.save()

    def open_tools(self):
        if not self.game_dir:
            raise NotReady("먼저 임팩트 오브 파워 설치 경로를 지정하세요.")
        self.window().show()

    def open_saves(self):
        import os
        d = self.game_dir / "savegame" if self.game_dir else None
        if not d or not d.is_dir():
            raise NotReady("세이브 폴더가 없습니다.")
        os.startfile(str(d))  # noqa: S606

    # ── 버전 / 업데이트 내역 ─────────────────────────────
    def engine_info(self) -> dict:
        from . import iop_engine
        return iop_engine.upstream()

    def module_version(self) -> str:
        return str(self.engine_info().get("launcher_version", ""))

    def notes(self) -> str:
        from . import iop_engine
        head = f"v{self.module_version()} — 임팩트 오브 파워 런처 기능 (통합런처 내장)\n"
        try:
            text = (iop_engine.CORE / "README.md").read_text(encoding="utf-8-sig")
        except OSError as exc:
            return head + f"\n업데이트 내역을 불러오지 못했습니다: {exc}"
        out = []
        for m in re.finditer(r"^- \*\*v([\d.]+)[^:*]*:\*\*\s*(.+)$", text, re.M):
            body = re.sub(r"\[[^\]]*\]\([^)]*\)", "", m.group(2)).replace("**", "").strip()
            out.append(f"v{m.group(1)}\n{body}\n")
        return head + "밸런스 편집·프리서버·맵 뷰어·단축키는 톱니(⚙) 메뉴 → IOP 도구에서 엽니다.\n\n" + "\n".join(out)

    def check_module_update(self, progress=None) -> str:
        from arena_core.net import fetch_json
        from arena_core.updater import version_key
        latest = str((fetch_json(MANIFEST_URL) or {}).get("version", ""))
        mine = self.module_version()
        if not latest:
            raise RuntimeError("임팩트 오브 파워 런처 버전 정보를 읽지 못했습니다.")
        self.state["upstream_version"] = latest
        self.save()
        if version_key(latest) > version_key(mine):
            return (f"임팩트 오브 파워 런처 v{latest} 가 나왔습니다 (통합런처의 엔진: v{mine}).\n"
                    "통합런처 새 버전에 반영되면 '통합런처 업데이트'로 받을 수 있습니다.")
        return f"임팩트 오브 파워 엔진이 최신입니다 (v{mine})."

    # ── 실행 ─────────────────────────────────────────────
    def launch(self, action, resolution, ip=None):
        if not self.game_dir:
            raise NotReady("먼저 임팩트 오브 파워 설치 경로를 지정하세요.")
        w = self.window()
        if w.game_state() is None:
            raise NotReady("임팩트 오브 파워가 이미 실행 중이거나 준비 중입니다.")
        res = resolution if resolution in RES_43 + RES_169 else self.default_resolution
        self._net_status = self.prepare_network()
        w._game_process = None                         # 지난 실행의 종료 상태를 지운다
        w.play("full" if self.state.get("mode") == "full" else "window",
               "4:3" if res in RES_43 else "16:9", res)
        return GameHandle(w), True

    def prepare_network(self) -> list:
        """게임 시작 전: CD 키 파일(없을 때만)과 홀펀칭 프록시(공용 서버가 정해졌을 때만). 실패해도 게임은 실행한다."""
        from . import iop_holepunch as hp
        game = self.game_dir
        out = [hp.ensure_key(game),
               hp.prepare(game, self.catalog.get("server_ip") or "", int(self.catalog.get("p2p_port", hp.UDP_PORT)),
                          int(self.catalog.get("relay_port", hp.RELAY_PORT)))]
        try:
            from arena_core import reporter
            reporter.log.info("임팩트 오브 파워: %s", " / ".join(out))
        except Exception:  # noqa: BLE001
            pass
        return out

    def list_replays(self) -> list:
        raise NotReady("임팩트 오브 파워는 리플레이를 지원하지 않습니다 (게임에 리플레이 기능이 없습니다).")

    def open_map_editor(self, progress=None):
        """원본 [웹 맵 에디터 열기]: 통합런처가 127.0.0.1 서버를 띄우고 브라우저로 연다."""
        if not self.game_dir:
            raise NotReady("먼저 임팩트 오브 파워 설치 경로를 지정하세요.")
        app, box = self._app, {}

        def run():
            w = self.window()
            w.open_web_map_editor()
            box["url"] = getattr(getattr(w, "_web_editor", None), "url", "")
        if app is None:
            raise NotReady("통합런처 창이 아직 준비되지 않았습니다.")
        import threading
        if threading.current_thread() is threading.main_thread():
            run()
        else:                                           # Tk 는 화면 스레드에서만
            done = threading.Event()
            app.after(0, lambda: (run(), done.set()))
            done.wait(20)
        return None, (f"웹 맵 에디터를 브라우저로 열었습니다: {box.get('url')}" if box.get("url") else "")

    def stop_services(self):
        if self._window is not None:
            self._window.shutdown()

    # ── 에러리포트 ───────────────────────────────────────
    def report_sections(self) -> list:
        return [{"name": f"임팩트 오브 파워 진단 리포트 (엔진 v{self.module_version()})", "text": self._diagnostics()}]

    def _diagnostics(self) -> str:
        from . import iop_engine
        out = [f"엔진: 임팩트 오브 파워 런처 v{self.module_version()} ({self.engine_info().get('source', '')})",
               f"설치 경로: {self.state.get('game_dir', '(없음)')}",
               "설정: " + json.dumps({k: self.state.get(k) for k in ("resolution", "mode")}, ensure_ascii=False)]
        try:
            iop_engine.core()
            import iop_assets
            import iop_config
            import iop_network
            cfg = iop_config.load(iop_config.config_path(), self.base_dir)
            safe = {k: v for k, v in cfg.items() if k in ("mode", "display_aspect", "display_resolution", "host_ip",
                                                           "connect_to", "mapping_ip", "production_hotkeys")}
            out.append("런처 설정: " + json.dumps(safe, ensure_ascii=False)[:1500])
            try:
                out.append(f"hosts iop.server → {iop_network.hosts_mapping()}")
            except OSError as exc:
                out.append(f"hosts 읽기 실패: {exc}")
            game = self.game_dir
            if game:
                out.append(f"iop.exe 기준 버전: {'예' if iop_assets.iop_is_canonical(game / 'iop.exe') else '아니오'}")
                for name in ("ddraw.dll", "ddraw.ini", "_inmm.dll", "data/Gweapon.res"):
                    out.append(f"{name}: {'있음' if (game / name).is_file() else '없음'}")
                from . import iop_holepunch as hp
                out.append(f"서버: {self.catalog.get('server_ip') or '(정해지지 않음)'}; 홀펀칭 DLL: {hp.state(game)}; "
                           f"CD 키 파일: {'있음' if hp.has_key(game) else '없음'}; 지난 실행: {getattr(self, '_net_status', '')}")
                tail = hp.log_tail(game)
                if tail:
                    out.append("iopp2p.log: " + tail.replace("\n", " | "))
        except Exception as exc:  # noqa: BLE001
            out.append(f"진단 수집 오류: {exc!r}")
        logs = self.base_dir / "diagnostics"
        recent = sorted((p for p in logs.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[-2:] \
            if logs.is_dir() else []
        for d in recent:
            for f in sorted(d.glob("*.log"))[:3] + sorted(d.glob("*.jsonl"))[:2]:
                out.append(f"[{d.name}/{f.name}]\n" + f.read_text(encoding="utf-8", errors="replace")[-4000:])
        return "\n".join(out)
