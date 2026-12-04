"""임팩트 오브 파워 모듈 — 모든 기능을 통합런처가 직접 실행한다 (CLAUDE.md 규칙).

임팩트 오브 파워 런처(japanoxx-afk/iop)는 Python(Tk)이라 원본 코드를 그대로 통합런처 안에서 돌린다 (iop_engine).
- 게임 실행: 원본 [게임 시작] — cnc-ddraw 설치, iop.exe 기준 해시 확인(다르면 GitHub 에서 복구), 화염병 수정,
  생산 단축키, 고지대 시야, 화면 안정성 패치, (서버를 지정했으면) hosts·서버 주소·A·B 파일 비교 → 실행 + 경과 시간 표시.
- 맵 에디터: 원본 웹 맵 에디터 (통합런처가 127.0.0.1 서버를 띄우고 브라우저로 연다).
- 밸런스 편집·프리서버 ON/OFF·멀티 맵 뷰어·맵 에디터(창)·생산 단축키: 톱니 메뉴 [IOP 도구] = 원본 런처의 탭 그대로.
- 리플레이 (원본 v0.041~): 게임이 경기를 직접 녹화한다 (Replays\\LastReplay.ioprep, Replays\\Auto\\*.ioprep).
  목록·재생(원본 `play_replay` = 재생 조절 창 포함)·보관. 이름 바꾸기·가져오기·내보내기는 [IOP 도구] 의 리플레이 탭.

임팩트 오브 파워 런처 exe 는 받지도, 실행하지도 않는다.
"""
import json
import re
import time
from pathlib import Path

from arena_core.paths import modules_dir

from .base import GameModule, NotReady

RAW_LAUNCHER = "https://raw.githubusercontent.com/japanoxx-afk/iop/{ref}/iop_launcher.py"
SKIP_VERSIONS = {"0.042"}          # 집결지 채집이 경기 시작 직후 게임을 죽임 (tools/sync_iop.py 와 같음)
RES_43 = ("1024x768", "1280x960", "1600x1200")
RES_169 = ("1280x720", "1600x900", "1920x1080", "2560x1440")


class GameHandle:
    def __init__(self, window, replay=False, on_end=None):
        self.window = window
        self.replay = replay
        self.started = time.monotonic()
        self.on_end = on_end

    def poll(self):
        state = self._poll()
        if state is not None and self.on_end is not None:
            end, self.on_end = self.on_end, None
            try:
                end()
            except Exception:  # noqa: BLE001
                pass
        return state

    def _poll(self):
        try:
            if not self.replay:
                return self.window.game_state()
            state = self.window.replay_state()
            # 재생 준비(파일 확인·패치)는 원본 코드가 뒤에서 한다: 처음 잠깐은 프로세스가 아직 없다
            if state is not None and getattr(self.window, "_replay_process", None) is None \
                    and time.monotonic() - self.started < 20 and not getattr(self, "failed", False):
                return None
            return state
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
    _uploader = None

    @property
    def base_dir(self) -> Path:
        return modules_dir(self.id)

    def attach(self, app):
        self._app = app
        self.uploader().start()                         # 사람끼리 한 경기 리플레이(.ioprep)를 전적 사이트에 올린다
        if self.is_installed:
            try:
                self._mouse_fix_setting()
            except Exception:  # noqa: BLE001
                pass
        if self.is_installed:
            self.restore_ground()                       # 지난번에 되돌리지 못한 것 (런처를 그냥 끈 경우 · v1.0.19 의 .arena-ground)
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
            ip = self.server_ip()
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
        return [{"type": "check", "label": "경기 자동 녹화 (리플레이 저장)",
                 "value": self.recording, "set": lambda v: self.set_recording(v, asked=True)},
                {"type": "check", "label": "개인 서버 사용 (IOP 도구에서 정한 주소)",
                 "value": bool(self.state.get("private_server")), "set": lambda v: self._set("private_server", bool(v))},
                {"type": "action", "label": "IOP 도구 (밸런스·서버·리플레이·맵 뷰어·단축키)", "run": self.open_tools},
                {"type": "action", "label": "세이브 폴더 열기", "run": self.open_saves}]

    def _set(self, key, value):
        self.state[key] = value
        self.save()

    # ── 경기 자동 녹화 (원본 설정 replay_record — IOP 도구 리플레이 탭의 체크박스와 같은 값) ──
    def _saved_cfg(self) -> dict:
        """원본 설정 파일 (창을 아직 만들지 않았어도 읽는다)."""
        if self._window is not None:
            return self._window.cfg
        try:
            from . import iop_engine
            iop_engine.core()
            import iop_config
            return iop_config.read(iop_config.config_path()) or {}
        except Exception:  # noqa: BLE001
            return {}

    @property
    def recording(self) -> bool:
        return bool(self._saved_cfg().get("replay_record", True))

    def set_recording(self, on, asked=False):
        """녹화를 켜고 끈다. 원본 창의 설정·체크박스·설정 파일을 함께 바꾼다. asked = 사용자가 직접 고름."""
        w = self.window()
        w.cfg["replay_record"] = bool(on)
        var = getattr(w, "replay_record", None)
        if var is not None:
            var.set(bool(on))
        from . import iop_engine
        iop_engine.core()
        import iop_config
        iop_config.save(str(iop_config.config_path()), w.cfg)
        if asked:                                        # 꺼 두기로 했으면 다시 묻지 않는다 (켜면 물을 일이 없다)
            self._set("recording_off_ok", not on)

    def _ask_recording(self):
        """녹화가 꺼져 있는데 사용자가 그렇게 정한 기록이 없으면 한 번 묻는다. (2026-12 초 '게임이 바로 튕김' 을
        확인하느라 IOP 도구에서 꺼 둔 채 잊으면, 통합런처 화면에는 표시가 없어 리플레이가 왜 안 남는지 알 수 없었다.)"""
        if self.recording or self.state.get("recording_off_ok"):
            return
        from tkinter import messagebox
        on = messagebox.askyesno(
            "임팩트 오브 파워 리플레이", "경기 자동 녹화가 꺼져 있습니다. 이대로면 이번 경기의 리플레이가 저장되지 않습니다.\n\n"
            "자동 녹화를 켤까요?\n(톱니 메뉴 '경기 자동 녹화'에서 언제든 바꿀 수 있습니다.)", parent=self._app)
        self.set_recording(on, asked=True)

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
        dates = self.engine_info().get("version_dates") or {}        # tools/sync_iop.py 가 원본 커밋 날짜로 적는다
        out = []
        for m in re.finditer(r"^- \*\*v([\d.]+)[^:*]*:\*\*\s*(.+)$", text, re.M):
            body = re.sub(r"\[[^\]]*\]\([^)]*\)", "", m.group(2)).replace("**", "").strip()
            day = dates.get(m.group(1))
            out.append(f"v{m.group(1)}" + (f" — {day}" if day else "") + f"\n{body}\n")
        return head + "밸런스 편집·프리서버·맵 뷰어·단축키는 톱니(⚙) 메뉴 → IOP 도구에서 엽니다.\n\n" + "\n".join(out)

    def check_module_update(self, progress=None) -> str:
        """원본 런처의 새 버전: 엔진이 따라가는 브랜치(UPSTREAM.json ref)와 main 중 높은 쪽 (tools/sync_iop.check 와 같은 규칙)."""
        from arena_core.net import make_opener, no_cache
        from arena_core.updater import version_key
        from . import iop_engine
        info = iop_engine.upstream()
        mine = self.module_version()
        refs = list(dict.fromkeys([info.get("ref") or "main", "main"]))
        opener = make_opener()
        found = {}
        for ref in refs:
            try:
                text = opener.open(no_cache(RAW_LAUNCHER.format(ref=ref)), timeout=8).read().decode("utf-8-sig")
            except Exception:  # noqa: BLE001 — 지워진 브랜치 등
                continue
            m = re.search(r'^VERSION = "([^"]+)"', text, re.M)
            if m and m.group(1) not in SKIP_VERSIONS:
                found[ref] = m.group(1)
        if not found:
            raise RuntimeError("임팩트 오브 파워 런처 버전 정보를 읽지 못했습니다.")
        ref = max(found, key=lambda r: version_key(found[r]))
        latest = found[ref]
        self.state["upstream_version"] = latest
        self.save()
        if version_key(latest) > version_key(mine):
            return (f"임팩트 오브 파워 런처 v{latest} ({ref}) 가 나왔습니다 (통합런처의 엔진: v{mine}).\n"
                    "통합런처 새 버전에 반영되면 '통합런처 업데이트'로 받을 수 있습니다.")
        return f"임팩트 오브 파워 엔진이 최신입니다 (v{mine}, {info.get('ref') or 'main'})."

    # ── 프리베리안 지상 유닛 — 원본 런처(v0.041.1 iop_ground)가 직접 한다 ─────
    @property
    def ground_enabled(self) -> bool:
        """arena.json games.iop.preverian_ground 가 있으면 그 값, 없으면 원본 설정(IOP 도구 [프리서버] 체크박스, 기본 켬)."""
        if "preverian_ground" in self.catalog:
            return bool(self.catalog["preverian_ground"])
        return bool(self._iop_cfg().get("preverian_ground", True))

    def _ground(self):
        from . import iop_engine
        iop_engine.core()
        import iop_ground
        return iop_ground

    def restore_ground(self) -> int:
        """원본 준비 과정(exe 검사·패치)은 원래 파일 기준 — 원본도 준비 첫 단계·게임 종료 때 되돌리지만,
        통합런처가 그 전에 exe 를 만지는 단계(undo_newer_hooks)가 있어 먼저 되돌린다."""
        if not self.game_dir:
            return 0
        try:
            return self._ground().restore(self.game_dir)
        except Exception:  # noqa: BLE001
            return 0

    def _sync_ground_setting(self, w):
        if "preverian_ground" in self.catalog:              # arena.json 이 정하면 원본 설정을 그 값으로 (저장은 안 함)
            w.cfg["preverian_ground"] = bool(self.catalog["preverian_ground"])
            var = getattr(w, "preverian_ground", None)
            if var is not None:
                var.set(w.cfg["preverian_ground"])

    # ── 실행 ─────────────────────────────────────────────
    def launch(self, action, resolution, ip=None):
        if not self.game_dir:
            raise NotReady("먼저 임팩트 오브 파워 설치 경로를 지정하세요.")
        w = self.window()
        if w.game_state() is None or (hasattr(w, "busy") and w.busy()):
            raise NotReady("임팩트 오브 파워가 이미 실행 중이거나 준비 중입니다.")
        res = resolution if resolution in RES_43 + RES_169 else self.default_resolution
        self._ask_recording()
        self._mouse_fix_setting()
        self.restore_ground()                          # 원본 준비 과정(exe 검사·패치)은 원래 파일 기준
        self._net_status = self.prepare_network()
        self._check_server(w)
        self._sync_ground_setting(w)
        w._game_process = None                         # 지난 실행의 종료 상태를 지운다
        w.play("full" if self.state.get("mode") == "full" else "window",
               "4:3" if res in RES_43 else "16:9", res)
        return GameHandle(w, on_end=self._after_game), True

    def _after_game(self):
        self.restore_ground()
        self._poke_upload()

    def _mouse_fix_setting(self):
        """마우스 잠금 고침(iop_mousefix): 지난번에 되돌리지 못한 실행 파일을 원래대로 하고(원본 검사는 원래 파일 기준),
        arena.json games.iop.mouse_fix 가 false 면 이번 실행에 넣지 않는다 (배포 없이 끄기)."""
        from . import iop_engine, iop_mousefix
        iop_engine.MOUSE_FIX = self.catalog.get("mouse_fix", True) is not False
        iop_engine.POWERSHELL_DIAGNOSTICS = self.catalog.get("powershell_diagnostics") is True
        return iop_mousefix.restore_all(self.game_dir)

    def _check_server(self, w):
        """공용 서버(NAS)로 접속하는 설정이면 로비 포트를 먼저 확인한다. 원본 런처는 서버에 못 붙으면 말없이
        '로컬 실행'으로 넘어가 게임이 옛 주소로 접속을 시도한다 → 사용자는 이유를 알 수 없다."""
        import socket
        from . import iop_engine
        from . import iop_holepunch as hp
        ip = self.server_ip()                            # games.iop.server_host(도메인)를 푼 주소
        if not hp.internet(ip):
            return
        iop_engine.NAS_SERVERS.add(ip)
        if self.state.get("private_server"):
            return                                       # 톱니 '개인 서버 사용': IOP 도구에서 정한 주소(Radmin 등) 그대로
        if w.mapping_ip.get().strip() != ip:             # 예전 런처에서 쓰던 주소(A PC 의 Radmin IP 등)가 남아 있으면
            self._net_status.append(f"접속 주소 {w.mapping_ip.get().strip() or '(없음)'} → {ip}")
            w.mapping_ip.set(ip)                         # 공용 서버로 바꾼다 (원본 설정 파일에도 저장됨)
        try:
            with socket.create_connection((ip, 6305), timeout=4):
                pass
            self._net_status.append("서버 연결 확인")
            return
        except OSError as exc:
            self._net_status.append(f"서버 {ip}:6305 연결 실패: {exc}")
        from tkinter import messagebox
        if not messagebox.askyesno(
                "임팩트 오브 파워 서버", f"대전 서버({ip})에 연결할 수 없습니다.\n"
                "서버가 꺼져 있거나 점검 중일 수 있습니다. 인터넷 대전(Big Brain)은 접속되지 않습니다.\n\n"
                "혼자 하기(컴퓨터 대전)로 실행할까요?", parent=self._app):
            raise NotReady("서버에 연결할 수 없어 실행하지 않았습니다. 잠시 뒤 다시 시도하세요.")

    @staticmethod
    def _inmm(game) -> str:
        """배경음악 DLL(_inmm.dll) 설정 — 없거나 덜 적혀 있으면 게임이 뜰 때마다 오류 창이 뜬다 (iop_inmm)."""
        from . import iop_inmm
        try:
            return iop_inmm.ensure(game)
        except Exception as exc:  # noqa: BLE001 — 실패해도 게임은 실행한다
            return f"_inmm 설정 실패: {exc}"

    def prepare_network(self) -> list:
        """게임 시작 전: CD 키 파일(없을 때만)과 홀펀칭 프록시(공용 서버가 정해졌을 때만). 실패해도 게임은 실행한다."""
        from . import iop_holepunch as hp
        game = self.game_dir
        from . import iop_engine
        healed = iop_engine.undo_newer_hooks(game)
        out = [*([f"v0.042 전용 hook {healed}곳 되돌림"] if healed else []), hp.ensure_key(game),
               self._inmm(game),
               hp.prepare(game, "" if self.state.get("private_server") else self.server_ip(),
                          int(self.catalog.get("p2p_port", hp.UDP_PORT)),
                          int(self.catalog.get("relay_port", hp.RELAY_PORT)))]
        try:
            from arena_core import reporter
            reporter.log.info("임팩트 오브 파워: %s", " / ".join(out))
        except Exception:  # noqa: BLE001
            pass
        return out

    # ── 리플레이 (원본 v0.041~ : 게임이 직접 녹화, iop_replay) ─────────────
    def _replays(self):
        from . import iop_engine
        iop_engine.core()
        try:
            import iop_replay
        except ImportError:
            raise NotReady("이 엔진 버전은 리플레이를 지원하지 않습니다.") from None
        return iop_replay

    def replay_dirs(self) -> list[Path]:
        return [self.game_dir / "Replays"] if self.game_dir else []

    # ── 리플레이 자동 업로드 (원본 런처에는 없던 기능 — 태조왕건처럼 전적 사이트 rtsarena /api/iop/replays) ──
    def upload_dirs(self) -> list[Path]:
        """Replays\\LastReplay.ioprep (자동 저장을 꺼도 남는다) 와 Replays\\Auto. 같은 경기는 내용이 같아 한 번만 올라간다."""
        root = self.game_dir
        return [root / "Replays", root / "Replays" / "Auto"] if root else []

    @staticmethod
    def worth_uploading(path) -> bool:
        """브레인넷·네트워크 경기(mode 2)이고 사람이 둘 이상. 싱글·나 + 컴퓨터는 서버가 받지 않으므로 보내지 않는다.
        원본 iop_replay.read_meta 와 같은 머리 정보만 읽는다 (엔진을 불러오지 않는다 — 업로드 스레드)."""
        import struct
        with open(path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or not head.startswith(b"IOPREP1\0"):
                return False
            size = struct.unpack_from("<I", head, 8)[0]
            if size > 1 << 20:
                return False
            meta = json.loads(f.read(size).decode("utf-8"))
        people = {str(p.get("name", "")).lower() for p in meta.get("players", []) if p.get("type") == 4}
        return meta.get("mode") == 2 and len(people) >= 2

    def uploader(self):
        if self._uploader is None:
            from arena_core import replay_upload, reporter
            site = (self._catalog() or {}).get("site_url") or "https://akansas.synology.me"
            self._uploader = replay_upload.ReplayUploader(
                self.server_key, self.upload_dirs, ".ioprep", site, reporter.upload_token, self.base_dir,
                accept=self.worth_uploading)
        return self._uploader

    def _poke_upload(self):
        if self._uploader is not None:
            self._uploader.poke()

    def list_replays(self) -> list[dict]:
        if not self.game_dir:
            raise NotReady("먼저 임팩트 오브 파워 설치 경로를 지정하세요.")
        R = self._replays()
        try:                                             # 게임만 먼저 끈 경우 등: 남은 녹화를 리플레이 파일로
            R.finalize_pending(self.game_dir, self.module_version(),
                               int(self._iop_cfg().get("replay_auto_keep", 50)),
                               bool(self._iop_cfg().get("replay_auto_save", True)))
        except Exception:  # noqa: BLE001 — 게임 실행 중이면 다음에
            pass
        rows = []
        for path, meta, error in R.list_replays(self.game_dir):
            st = path.stat()
            row = {"path": path, "mtime": st.st_mtime, "map": path.stem, "players": "", "ok": meta is not None,
                   "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))}
            if meta:
                row["map"] = str(meta.get("map_name") or path.stem)
                when = str(meta.get("recorded_at") or "")
                if re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", when):
                    row["date"] = when[:16].replace("T", " ")
                kind = "마지막 경기" if path.name == R.LAST_REPLAY else \
                    "자동 저장" if path.parent.name == R.AUTO_DIR else "보관"
                extra = [meta.get("mode_name") or "", R.format_duration(float(meta.get("duration_seconds") or 0)), kind]
                if not meta.get("complete", True):
                    extra.append("중단")
                row["players"] = f"{R.describe_players(meta.get('players') or [])}   [{' · '.join(x for x in extra if x)}]"
            else:
                row["players"] = f"[읽을 수 없음: {error}]"
            rows.append(row)
        return rows

    def _iop_cfg(self) -> dict:
        w = self._window
        return dict(getattr(w, "cfg", {}) or {}) if w is not None else {}

    def play_replay(self, path):
        """원본 [재생]: 파일 확인 → 재생용 실행 파일 준비 → 게임 + 재생 조절 창. 경고·오류 창은 원본 그대로."""
        if not self.game_dir:
            raise NotReady("먼저 임팩트 오브 파워 설치 경로를 지정하세요.")
        self._replays()
        w = self.window()
        if w.busy():
            raise NotReady("임팩트 오브 파워가 이미 실행 중이거나 준비 중입니다.")
        from . import iop_engine
        self._mouse_fix_setting()
        self.restore_ground()
        iop_engine.undo_newer_hooks(self.game_dir)
        self._sync_ground_setting(w)
        w._replay_process = None
        w.mode_var.set("full" if self.state.get("mode") == "full" else "window")
        w.play_replay(Path(path))
        return GameHandle(w, replay=True, on_end=self.restore_ground)

    def keep_replay(self, path) -> Path:
        """[ReplayWindow '영구 저장'] 자동 저장·마지막 경기를 Replays 폴더에 이름 붙여 복사 (자동 정리에서 빠진다)."""
        import shutil
        R = self._replays()
        path = Path(path)
        try:
            meta = R.read_meta(path)
        except (OSError, ValueError) as exc:
            raise NotReady(f"리플레이를 읽지 못했습니다: {exc}") from None
        if path.parent.name != R.AUTO_DIR and path.name != R.LAST_REPLAY:
            return path                                  # 이미 보관된 파일
        target = R._unique(R.replay_dir(self.game_dir) / (R._safe(R.default_name(meta), 120) + R.EXTENSION))
        shutil.copy2(path, target)
        return target

    def _exit_records(self) -> list:
        """원본 진단 기록(게임 실행·종료 코드·자동 저장한 분석 ZIP)에서 최근 것 — 게임이 튕긴 원인 추적용."""
        out = []
        root = self.base_dir / "diagnostics"
        try:
            runs = sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime)[-2:]
        except OSError:
            return out
        keep = ("launch_requested", "offline_launch", "launch_ready", "game_exited", "automatic_crash_report",
                "launch_error", "replay_section_checked", "replay_saved", "replay_finalize_error", "diagnostic_error")
        for run in runs:
            try:
                lines = (run / "launcher.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                lines = []
            picked = [ln for ln in lines if any(f'"event": "{k}"' in ln for k in keep)][-12:]
            if picked:
                out.append(f"[진단 {run.name}]\n" + "\n".join(ln[:600] for ln in picked))
            for f in sorted(run.glob("exit-*.json"))[-3:]:
                out.append(f"[{f.name}] " + f.read_text(encoding="utf-8", errors="replace").replace("\n", " ")[:400])
            dumps = [f"{f.name} ({f.stat().st_size:,}B)" for f in run.glob("*.dmp")]
            if dumps:
                out.append("덤프: " + ", ".join(dumps))
        return out

    def replay_summary(self, path) -> tuple[dict, str]:
        """.ioprep 요약: 경기 키 = 지도·참가자·시작 틱·명령 수 대신 모든 PC 에서 같은 값(지도 해시·참가자·길이)."""
        import hashlib
        R = self._replays()
        p = Path(path)
        meta = R.read_meta(p)
        names = sorted(str(x.get("name", "")) for x in meta.get("players") or [] if isinstance(x, dict) and x.get("name"))
        ticks = int(meta.get("end_tick") or 0) - int(meta.get("start_tick") or 0)
        key = hashlib.sha1(f"iop|{meta.get('map_sha256') or meta.get('map_name')}|{','.join(names)}|{ticks // 200}"
                           .encode()).hexdigest()[:16] if len(names) >= 2 and meta.get("mode") == 2 else ""
        safe = {k: v for k, v in meta.items() if k not in ("environment", "players") and "sha" not in k}
        text = [f"파일: {p.name} ({p.stat().st_size:,} 바이트)", "참가자: " + R.describe_players(meta.get("players") or []),
                f"정보: {json.dumps(safe, ensure_ascii=False)[:1500]}",
                f"환경: {json.dumps(meta.get('environment') or {}, ensure_ascii=False)[:1500]}"]
        return {"key": key, "label": f"임팩트 오브 파워 {meta.get('map_name', '')} · {', '.join(names)}"}, "\n".join(text)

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
        if self._uploader is not None:
            self._uploader.stop()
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
                out.append(self._ground().status(game) + ("" if self.ground_enabled else " (꺼짐)"))
                out.append("경기 자동 녹화: " + ("켜짐" if self.recording else "꺼짐 (리플레이가 저장되지 않음)"))
                out.append(self.uploader().describe())
                from . import iop_mousefix
                out.append(iop_mousefix.status(game) + ("" if self.catalog.get("mouse_fix", True) is not False else " (꺼짐)"))
                from . import iop_inmm
                out.append(iop_inmm.status(game))
                host = self.catalog.get("server_host")
                out.append(f"서버: {self.server_ip() or '(정해지지 않음)'}{f' ({host})' if host else ''}; 홀펀칭 DLL: {hp.state(game)}; "
                           f"CD 키 파일: {'있음' if hp.has_key(game) else '없음'}; 지난 실행: {getattr(self, '_net_status', '')}")
                tail = hp.log_tail(game)
                if tail:
                    out.append("iopp2p.log: " + tail.replace("\n", " | "))
            out.extend(self._exit_records())
        except Exception as exc:  # noqa: BLE001
            out.append(f"진단 수집 오류: {exc!r}")
        logs = self.base_dir / "diagnostics"
        recent = sorted((p for p in logs.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[-2:] \
            if logs.is_dir() else []
        for d in recent:
            for f in sorted(d.glob("*.log"))[:3] + sorted(d.glob("*.jsonl"))[:2]:
                out.append(f"[{d.name}/{f.name}]\n" + f.read_text(encoding="utf-8", errors="replace")[-4000:])
        return "\n".join(out)
