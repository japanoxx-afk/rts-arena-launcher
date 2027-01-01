"""천년의신화 모듈 — 모든 기능을 통합런처가 직접 실행한다 (CLAUDE.md 규칙).

천년의신화 런처(japanoxx-afk/1000year)는 C# 화면 + 게임 안에서 도는 엔진(C++ MythReplay.dll)이다.
- C# 기능(실행 파일 준비·cnc-ddraw·리플레이 파일·보관함·단축키·맵 에디터)은 mmyth_engine.py 에 Python 으로 옮겼다.
- 엔진은 원본 소스(mmyth_core/native)를 빌드 때 컴파일해 넣는다. 게임에 넣는 방법만 다르다 (mmyth_engine.py 머리말).
- 인터넷 대전: 게임 안 `인터넷 대전`(HQnet) → 새로 등록하기/접속. 서버 = arena.json games.mmyth.server_host
  (로비 6114, 경기 중계 6116 — deploy/mmyth-live). 공유기 뒤에서도 방 만들기·참가가 된다.

천년의신화 런처 exe 는 받지도, 실행하지도 않는다.
"""
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from .base import GameModule, NotReady

SERVER_IP = "112.159.73.235"       # games.mmyth.server_host(도메인)를 풀지 못할 때
RELEASES_API = "https://api.github.com/repos/japanoxx-afk/1000year/releases?per_page=20"
VOLUMES = (0, 10, 25, 50, 75, 100)


class Millennium(GameModule):
    id = "mmyth"
    default_server_ip = SERVER_IP
    name = "천년의신화"
    subtitle = "MILLENNIUM MYTH"
    icon = "icon_mmyth.png"
    logo = "logo_mmyth.png"
    hero = "hero_mmyth"                    # 게임 메인 화면 그림 (사용자 제공, 2026-12-05)
    server_key = "mmyth"                   # 프리서버 접속자 키 (rtsarena MMYTH_ONLINE_URL)
    required_files = ["MMyth.exe"]
    fallback_folder = "MMyth"
    play_actions = [("play", "게임 시작")]
    default_resolution = "3"               # [Settings.Mode] 1280 × 720

    _app = None
    _replay_cache: dict = {}
    _controls = None
    _uploader = None

    @property
    def resolutions(self):
        from . import mmyth_engine as E
        return [(str(mode), label) for mode, label in E.MODES]

    @property
    def known_install_dirs(self):          # [Launcher] 원본 런처가 처음에 채워 주던 폴더
        profile = os.environ.get("USERPROFILE")
        return [str(Path(profile) / "Downloads" / "DGGL" / "Games" / "MMyth107_Win_231023")] if profile else []

    def validate(self, path):
        """MMyth.exe 와 tile 폴더가 있는 게임 폴더 [Core.Prepare 의 확인]."""
        valid = super().validate(path)
        return valid if valid and (valid / "tile").is_dir() else None

    def attach(self, app):
        self._app = app
        threading.Thread(target=self._recover, daemon=True).start()
        self.uploader().start()                         # 사람끼리 한 경기 리플레이(.mythreplay)를 전적 사이트에 올린다

    # ── 리플레이 자동 업로드 (2026-12-06 사용자 지시 — 원본 런처에는 없던 기능, 임팩트 오브 파워·태조왕건과 같은 방식) ──
    def upload_dirs(self) -> list:
        """보관함 (통합런처·원본 런처가 경기 끝에 넣는 곳) + 게임 폴더 Replays. 같은 파일은 내용(SHA-256)으로 한 번만."""
        from . import mmyth_engine as E
        return [E.library()] + ([self.game_dir / "Replays"] if self.game_dir else [])

    @staticmethod
    def worth_uploading(path) -> bool:
        """명령을 낸 사람이 둘 이상인 경기. 혼자·컴퓨터와 한 경기는 서버가 받지 않으므로 보내지 않는다.
        파일 머리의 정보(JSON)만 읽는다 — 시작 세이브·명령 기록은 서버가 검사한다."""
        import struct
        with open(path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or head[:8] != b"MYTHPK01":
                return False
            size = struct.unpack_from("<i", head, 8)[0]
            if size < 2 or size > 65536:
                return False
            info = json.loads(f.read(size).decode("utf-8"))
        names = info.get("PlayerNames") or []
        people = {str(names[i]).strip().lower() for i in (info.get("Players") or [])
                  if isinstance(i, int) and 0 <= i < len(names) and str(names[i]).strip() not in ("", "컴퓨터")}
        return len(people) >= 2

    def uploader(self):
        if self._uploader is None:
            from arena_core import replay_upload, reporter
            from arena_core.paths import modules_dir
            site = (self._catalog() or {}).get("site_url") or "https://akansas.synology.me"
            self._uploader = replay_upload.ReplayUploader(
                self.server_key, self.upload_dirs, ".mythreplay", site, reporter.upload_token, modules_dir(self.id),
                accept=self.worth_uploading)
        return self._uploader

    def _poke_upload(self):
        if self._uploader is not None:
            self._uploader.poke()

    def stop_services(self):
        if self._uploader is not None:
            self._uploader.stop()

    def _recover(self):
        from . import mmyth_engine as E
        try:
            E.recover()
        except Exception:  # noqa: BLE001 — 복구는 다음 기회에 다시
            pass

    # ── 설정 (톱니 메뉴) [Launcher 화면의 확인란·음량·단추] ──
    def options(self) -> list:
        s = self.state
        return [
            {"type": "check", "label": "전체 화면", "value": s.get("fullscreen", False),
             "set": lambda v: self._set("fullscreen", v)},
            {"type": "check", "label": "화면 꽉 채우기 (검은 여백 없이 늘리기)", "value": s.get("stretch", False),
             "set": lambda v: self._set("stretch", v)},
            {"type": "choice", "label": "HUD 배치 (800×600 이상 해상도)", "value": self.hud(),
             "choices": [("centered", "개선된 HUD — 오른쪽 가운데, 빨간 막대는 아래 가운데 (기본)"),
                         ("classic", "원본 HUD — 오른쪽 아래")],
             "set": lambda v: self._set("hud", v)},
            {"type": "check", "label": "영웅 초상화 표시 (클릭하면 영웅 위치로 이동)", "value": s.get("hero_bar", True),
             "set": lambda v: self._set("hero_bar", v)},
            {"type": "check", "label": "전투 중 마우스를 게임 창 안에 가두기 (Alt+Tab으로 해제)",
             "value": s.get("clip_cursor", True), "set": lambda v: self._set("clip_cursor", v)},
            {"type": "check", "label": "경기 리플레이 기록", "value": s.get("record", True),
             "set": lambda v: self._set("record", v)},
            {"type": "check", "label": "인터넷 대전을 커뮤니티 서버로 연결",
             "value": s.get("community", True), "set": lambda v: self._set("community", v)},
            {"type": "choice", "label": "경기 연결 방식 (방장·참가자 모두 같게)", "value": self.link(),
             "choices": [("relay", "서버 중계 — 공유기 설정 필요 없음 (기본)"), ("direct", "직접 연결 — 공유기 포트를 열어야 함")],
             "set": lambda v: self._set("link", v)},
            {"type": "choice", "label": "전장 배경음악 음량", "value": self._volume(),
             "choices": [(v, "음소거" if v == 0 else f"{v}%") for v in VOLUMES], "set": self._set_volume},
            {"type": "action", "label": "단축키 설정", "run": self.edit_hotkeys},
            {"type": "action", "label": "원래 그래픽 복원", "run": self.restore_graphics},
        ]

    def hud(self) -> str:
        """HUD 배치: centered(기본, 개선) / classic(원본 오른쪽 아래). 리플레이는 기록한 배치 그대로 재생한다."""
        return "classic" if self.state.get("hud") == "classic" else "centered"

    def _set(self, key, value):
        self.state[key] = value
        self.save()

    def _volume(self) -> int:
        try:
            return max(0, min(100, int(self.state.get("music_volume", 100))))
        except (TypeError, ValueError):
            return 100

    def _set_volume(self, value):
        """실행 중인 게임·리플레이에도 바로 적용된다 (엔진이 음량 파일을 읽는다)."""
        from . import mmyth_engine as E
        self._set("music_volume", int(value))
        try:
            E.save_music_volume(int(value))
        except OSError:
            pass

    def restore_graphics(self):
        from . import mmyth_engine as E
        if not self.game_dir:
            raise NotReady("먼저 천년의신화 설치 경로를 지정하세요.")
        try:
            E.restore_graphics(self.game_dir)
            if not E.game_running(self.game_dir):
                E.remove_loader(self.game_dir)
        except (E.MythError, OSError) as exc:
            raise NotReady(str(exc)) from None
        return "원래 그래픽 파일로 복원했습니다. 게임을 시작하면 호환 설정이 다시 적용됩니다."

    def edit_hotkeys(self):
        if self._app is None:
            raise NotReady("단축키 설정 창을 열 수 없습니다.")
        result = HotkeyDialog(self._app, self.state.get("keys", "")).run()
        if result is None:
            return None
        self._set("keys", result)
        return "단축키를 저장했습니다. 다음 게임 실행부터 적용됩니다." if result else "기본 단축키를 사용합니다."

    def engine_settings(self) -> dict:
        s = self.state
        return {"keys": s.get("keys", ""), "hero_bar": bool(s.get("hero_bar", True)),
                "clip_cursor": bool(s.get("clip_cursor", True)), "music_volume": self._volume()}

    def online(self, ip=None):
        """인터넷 대전 서버 [Core.OnlineHost·OnlineIp]: (푼 IP, 도메인). 설정을 껐으면 None → 게임 원래 주소 그대로."""
        if not self.state.get("community", True):
            return None
        address, name = self.server_target()
        address = ip or address
        if not address:
            return None
        cat = self.catalog
        out = {"host": name or address, "ip": address, "port": int(cat.get("lobby_port") or 6114)}
        if self.link() == "relay":
            out.update(relay_host=address, relay_port=int(cat.get("relay_port") or 6116))
        return out

    # ── 경기 연결 방식 ───────────────────────────────────
    # direct = DirectPlay 원래 방식: 서로의 PC 로 바로 접속한다 → 공유기에서 게임 포트(TCP·UDP 2560)를 열어야 한다
    #          (통합런처가 UPnP 로 자동으로 연다 — arena_core/portmap, 태조왕건과 같은 방식). 실제 게임에서 확인된 방식.
    # relay  = 서버 중계 (mmp2p, 기본 — 2026-12-06 사용자 지시 '공유기 설정 없이'): 포트를 열지 않아도 된다. 참가 뒤 참여자가 안 보이던
    #          원인(게임의 SendEx 글이 WSASendTo 로 나가 중계를 못 탐)을 고쳤다 — CI 의 실제 DirectPlay 로 확인, 실제 게임은 확인 전.
    # 방장과 참가자가 같은 방식이어야 한다.
    DIRECT_PORTS = [("TCP", 2560), ("UDP", 2560), ("TCP", 47624), ("UDP", 47624)]
    @property
    def portmap_failed_note(self) -> str:
        result = getattr(self, "portmap_result", None) or {}
        outer, inner = result.get("outer"), result.get("external_ip")
        if outer:                                         # 공유기 두 겹: 안쪽만 열어서는 안 된다 (2026-12-06 실제 사례)
            return (f"공유기가 두 겹입니다: 바깥 공유기({outer}) 설정에서도 TCP·UDP 2560 을 {inner} 로 열어야(포트포워딩·DMZ) "
                    "방 만들기·참가가 됩니다 — 어려우면 ⚙ 경기 연결 방식을 '서버 중계'로")
        return ("공유기 포트 자동 열기 실패: 공유기에서 TCP·UDP 2560 포트를 이 PC 로 열어야(포트포워딩) "
                "방 만들기·참가가 됩니다 (공유기가 없으면 무시)")

    def link(self) -> str:
        value = self.state.get("link") or self.catalog.get("link") or "relay"
        return value if value in ("direct", "relay") else "relay"

    @property
    def p2p_ports(self) -> list:
        return list(self.DIRECT_PORTS) if self.state.get("community", True) and self.link() == "direct" else []

    # ── 버전 / 업데이트 내역 ─────────────────────────────
    def engine_info(self) -> dict:
        from . import mmyth_engine as E
        return E.upstream()

    def module_version(self) -> str:
        return str(self.engine_info().get("launcher_version", ""))

    def notes(self) -> str:
        from . import mmyth_engine as E
        head = (f"v{self.module_version()} — 천년의신화 런처 기능 (통합런처 내장)\n"
                "단축키: . 쉬는 일꾼 / ` 군사 유닛 / Tab 영웅 전체 선택 — 톱니 메뉴 [단축키 설정]에서 바꿀 수 있습니다.\n")
        try:
            text = (E.CORE / "PATCHNOTES.md").read_text(encoding="utf-8-sig")
        except OSError as exc:
            return head + f"\n업데이트 내역을 불러오지 못했습니다: {exc}"
        out = []
        for line in text.splitlines():
            line = re.sub(r"\*\*|`", "", line)
            out.append(re.sub(r"^# (\S+) · ", r"\nv\1 — ", line) if line.startswith("# ") else line)
        return head + "\n".join(out)

    def check_module_update(self, progress=None) -> str:
        """천년의신화 런처(1000year) GitHub Release 최신 버전과 통합런처에 들어 있는 엔진 버전을 비교한다."""
        from arena_core.net import fetch_json
        from arena_core.updater import version_key
        releases = fetch_json(RELEASES_API) or []
        tags = [re.sub(r"^v", "", str(r.get("tag_name", ""))) for r in releases
                if isinstance(r, dict) and not r.get("draft")]
        tags = [t for t in tags if re.fullmatch(r"\d+(\.\d+)*", t)]
        if not tags:
            raise RuntimeError("천년의신화 런처 버전 정보를 읽지 못했습니다.")
        latest, mine = max(tags, key=version_key), self.module_version()
        self.state["upstream_version"] = latest
        self.save()
        if version_key(latest) > version_key(mine):
            return (f"천년의신화 런처 v{latest} 가 나왔습니다 (통합런처의 천년의신화 엔진: v{mine}).\n"
                    "통합런처 새 버전에 반영되면 '통합런처 업데이트'로 받을 수 있습니다.")
        return f"천년의신화 엔진이 최신입니다 (v{mine})."

    # ── 실행 [Launcher.Launch] ───────────────────────────
    def _mode(self, resolution) -> int:
        from . import mmyth_engine as E
        try:
            mode = int(resolution if resolution is not None else self.state.get("resolution", self.default_resolution))
        except (TypeError, ValueError):
            mode = E.DEFAULT_MODE
        return mode if mode in dict(E.MODES) else E.DEFAULT_MODE

    def _note(self, text):
        """뒤에서 도는 감시 스레드의 알림 → 화면 아래 상태 줄."""
        app = self._app
        if app is not None:
            app.events.put(("call", lambda: app.status.set(f"{self.name}: {text}")))

    def _music_registry(self):
        """MMyth.exe 도 배경음악을 _INMM.dll 로 튼다 (임팩트 오브 파워·삼국통일과 같은 DLL) — 레지스트리 설정이 없거나 덜 적혀 있으면
        게임이 뜰 때 'Registry information is invalid. Quit the program and execute _inmmcnf.exe' 창이 뜨고, 그 창이 떠 있는 동안
        엔진도 붙지 못한다 (2027-01-02 리포트 20270102-012329-b2e606). 원래는 DGGL 이 게임 폴더 DOOGIE\\_inmm.reg 를 넣어 줬다.
        모자라거나 잘못된 값만 채운다 (iop_inmm: HKCU 만, 올바른 기존 값은 그대로). 원본 1000year 런처에는 없던 것."""
        from . import iop_inmm
        from . import mmyth_engine as E
        try:
            E.log("[RTS-Arena] 배경음악 설정: " + iop_inmm.ensure(self.game_dir))
        except Exception as exc:  # noqa: BLE001 — 음악 설정 실패가 게임 실행을 막지 않게
            E.log(f"[RTS-Arena] 배경음악 설정 확인 실패: {exc}")

    def launch(self, action, resolution, ip=None):
        from . import mmyth_engine as E
        if not self.game_dir:
            raise NotReady("먼저 천년의신화 설치 경로를 지정하세요.")
        s = self.state
        try:
            if E.game_running(self.game_dir):
                raise NotReady("선택한 폴더의 게임이 이미 실행 중입니다.")
            mode = self._mode(resolution)
            exe = E.prepare(self.game_dir, mode, bool(s.get("fullscreen", False)), None,
                            bool(s.get("stretch", False)), bool(s.get("single_cpu", False)),
                            self.hud() == "classic")
            online = self.online(ip)
            self._directplay_warning()
            self._music_registry()
            if s.get("record", True):
                game = E.record(exe, mode, self.engine_settings(), online, self._note)
            else:
                game = E.play_game(exe, self.engine_settings(), online, self._note)
        except (E.MythError, OSError) as exc:
            raise NotReady(str(exc)) from None
        self._last_session = game.session
        game.after_exit.append(self._poke_upload)          # 경기가 보관함에 들어간 뒤 바로 올린다 (안 되면 30초마다 다시 봄)
        return game, True

    def _directplay_warning(self):
        """멀티 경기 연결은 Windows 기능 DirectPlay 가 켜져 있어야 한다 (꺼져 있으면 방 만들기·참가가 되지 않는다).
        게임은 그대로 띄우고(혼자 하기는 됨) 한 번 알린 뒤 Windows 기능 창을 열어 준다 — 켜는 것은 사용자가 한다."""
        from . import mmyth_engine as E
        if E.directplay_installed():
            return
        E.log("DirectPlay 꺼짐 (dpwsockx.dll 없음)")
        app = self._app
        if app is None:
            return
        from arena_ui import confirm
        if confirm(app, "DirectPlay 가 꺼져 있습니다",
                   "이 PC 는 Windows 기능 'DirectPlay' 가 꺼져 있어 인터넷 대전에서 방 만들기·참가가 되지 않습니다.\n\n"
                   "Windows 기능 창에서 [레거시 구성 요소] → [DirectPlay] 를 켜고 확인을 누른 뒤 게임을 다시 실행하세요.\n"
                   "지금 Windows 기능 창을 열까요? (게임은 그대로 실행됩니다)", yes="Windows 기능 열기", no="나중에"):
            try:
                os.startfile("OptionalFeatures.exe")          # 사용자가 보는 Windows 설정 창
            except OSError as exc:
                E.log(f"Windows 기능 창을 열지 못함: {exc}")

    # ── 리플레이 ─────────────────────────────────────────
    def replay_dirs(self) -> list:
        from . import mmyth_engine as E
        return [E.library()] + ([self.game_dir / "Replays"] if self.game_dir else [])

    def list_replays(self) -> list:
        from . import mmyth_engine as E
        if not self.game_dir:
            raise NotReady("먼저 천년의신화 설치 경로를 지정하세요.")
        self._recover()
        return [self._replay_row(p) for p in E.library_files(self.game_dir)]

    def _replay_row(self, path: Path) -> dict:
        """[ReplayLibrary.Describe] 플레이 시간·맵·참가자·진영 (리플레이 맨 앞의 게임 세이브에서 읽는다)."""
        from . import mmyth_engine as E
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key in self._replay_cache:
            return self._replay_cache[key]
        row = {"path": path, "mtime": st.st_mtime, "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
               "map": path.stem, "players": "", "ok": True}
        try:
            info, details = E.read(path, verify_commands=False)
            row["date"] = E.parse_time(info["RecordedAt"]).strftime("%Y-%m-%d %H:%M")
            length = E.duration(E.play_seconds(info))
            if details:
                row["map"] = f"{details['Map'] or '(이름 없음)'} ({details['Width']}×{details['Height']})"
                who = ",  ".join(f"{E.player_label(p)} ({p['Nation'] or '진영 미확인'})" for p in details["Players"])
                row["players"] = f"{who}   · {length}"
            else:
                row["players"] = f"명령을 내린 플레이어 {len(info.get('Players') or [])}명   · {length}"
        except E.MythError as exc:
            row["ok"], row["players"] = False, str(exc)
        if len(self._replay_cache) > 500:
            self._replay_cache.clear()
        self._replay_cache[key] = row
        return row

    def play_replay(self, path):
        from . import mmyth_engine as E
        if not self.game_dir:
            raise NotReady("먼저 천년의신화 설치 경로를 지정하세요.")
        s = self.state
        self._music_registry()
        try:
            game, info = E.play(path, self.game_dir, bool(s.get("fullscreen", False)), bool(s.get("stretch", False)),
                                self.engine_settings(), bool(s.get("single_cpu", False)), self._note,
                                view_mode=self._mode(None), classic_hud=self.hud() == "classic")
        except (E.MythError, OSError) as exc:
            raise NotReady(str(exc)) from None
        self._last_session = game.session
        if self._app is not None:
            self._controls = ReplayControls(self._app, game, info)
        return game

    # ── 맵 에디터 [Launcher.OpenEditor] ──────────────────
    def open_map_editor(self, progress=None):
        from . import mmyth_engine as E
        if not self.game_dir:
            raise NotReady("먼저 천년의신화 설치 경로를 지정하세요.")
        if progress:
            progress(0, 0, "맵 에디터 준비 중…")
        try:
            exe = E.prepare_editor(self.game_dir)
            subprocess.Popen([str(exe)], cwd=str(exe.parent))
        except (E.MythError, OSError) as exc:
            raise NotReady(str(exc)) from None
        return None, None

    # ── 에러리포트 ───────────────────────────────────────
    _last_session = None

    def report_sections(self) -> list:
        from . import mmyth_engine as E
        return [{"name": "Windows DirectPlay 확인 (천년의신화 인터넷 대전에 필요)", "text": E.directplay_report()},
                {"name": f"천년의신화 진단 리포트 (엔진 v{self.module_version()})", "text": self._diagnostics()},
                {"name": "천년의신화 경기 중계 기록 (mmp2p.log)", "text": self._relay_logs()},
                {"name": "천년의신화 리플레이 기록 상태 (최근 게임들)", "text": E.recordings_report()}]

    RELAY_LOGS, RELAY_LOG_CHARS = 5, 60_000

    def _relay_logs(self) -> str:
        """최근 게임들의 경기 중계 기록 (세션 폴더 mmp2p.log) — 방에 못 들어갈 때 원인이 여기 있다.
        같은 줄이 수백 번 되풀이되므로(방 찾기) 이어진 같은 줄은 '(n번 되풀이)' 로 접고, 시작 부분(연결·실패 까닭)은 꼭 남긴다."""
        from . import mmyth_engine as E
        root = E.user_home() / "R"
        logs = []
        if root.is_dir():
            for session in root.iterdir():
                f = session / "mmp2p.log"
                try:
                    if f.is_file():
                        logs.append((f.stat().st_mtime, session, f))
                except OSError:
                    pass
        if not logs:
            return "mmp2p.log 없음 — 이 PC 에서 통합런처로 띄운 천년의신화가 아직 경기 연결(DirectPlay)을 만들지 않았습니다."
        out = []
        for mtime, session, f in sorted(logs, reverse=True)[:self.RELAY_LOGS]:
            raw = f.read_text(encoding="utf-8", errors="replace")
            text = relay_summary(raw) + "\n" + fold_repeats(raw)
            budget = self.RELAY_LOG_CHARS // self.RELAY_LOGS
            if len(text) > budget:
                text = text[:budget // 2] + "\n… (가운데 생략) …\n" + text[-budget // 2:]
            stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime))
            out.append(f"[세션 {session.name} — 마지막 기록 {stamp}]\n{text}")
        return "\n\n".join(out)

    def _diagnostics(self) -> str:
        from . import mmyth_engine as E
        info, s = self.engine_info(), self.state
        online = None
        try:
            online = self.online()
        except Exception as exc:  # noqa: BLE001
            online = repr(exc)
        out = [f"엔진: 천년의신화 런처 v{self.module_version()} ({info.get('source', '')})",
               f"설치 경로: {s.get('game_dir', '(없음)')}", f"인터넷 대전 서버: {online or '끔 (게임 원래 주소)'}",
               "설정: " + json.dumps({k: s.get(k) for k in ("resolution", "fullscreen", "stretch", "hud", "hero_bar",
                                                           "clip_cursor", "record", "community", "music_volume",
                                                           "keys")}, ensure_ascii=False),
               f"Windows DirectPlay: {'켜짐' if E.directplay_installed() else '꺼짐 (dpwsockx.dll 없음) — 멀티 경기 연결 불가'}",
               f"경기 연결 방식: {'직접 연결 (공유기 포트 TCP·UDP 2560 열기)' if self.link() == 'direct' else '서버 중계'}",
               "게임 포트 열기 (게임 시작 때): " + (" / ".join(self.portmap_result.get("lines", []))
                                            if self.portmap_result else "(아직 없음)"),
               self.uploader().describe(),
               f"엔진 DLL: {'있음' if E.engine_source().is_file() else '없음'} · "
               f"불러오기 DLL: {'있음' if E.loader_path().is_file() else '없음'}"]
        d = self.game_dir
        if d:
            exe = d / "MMyth.exe"
            try:
                h = E.file_hash(exe)
                out.append("MMyth.exe: " + ("지원 버전(V1.070KR)" if h.startswith(E.GAME_HASH)
                                            else "지원하지 않는 버전 " + h[:16]))
            except OSError as exc:
                out.append(f"MMyth.exe: {exc}")
            for name in ("ddraw.dll", "ddraw.ini", E.LOADER_NAME, E.LOADER_ORIGINAL, "Replays"):
                out.append(f"{name}: {'있음' if (d / name).exists() else '없음'}")
            try:
                from . import iop_inmm
                out.append("배경음악 " + iop_inmm.status(d))
            except Exception as exc:  # noqa: BLE001
                out.append(f"배경음악 설정: 확인 실패 ({exc})")
            ini = d / "ddraw.ini"
            if ini.is_file():
                out.append("ddraw.ini: " + "; ".join(ini.read_text(encoding="latin-1", errors="replace").split())[:600])
        sessions = E.user_home() / "R"
        recent = sorted((p for p in sessions.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[-3:] \
            if sessions.is_dir() else []
        for session in recent:
            for name in ("engine.txt", "status.txt"):                       # mmp2p.log 는 따로 ('경기 중계 기록')
                f = session / name
                if f.is_file():
                    out.append(f"[세션 {session.name} {name}]\n" + f.read_text(encoding="utf-8", errors="replace")[-3000:])
        logfile = E.user_home() / "launcher.log"
        if logfile.is_file():
            out.append("[launcher.log]\n" + logfile.read_text(encoding="utf-8", errors="replace")[-3000:])
        return "\n".join(out)

    def replay_summary(self, path) -> tuple:
        """.mythreplay 요약: 경기 키 = 맵·참가자(진영)·프레임 수 — 같은 경기를 기록한 두 PC 에서 같은 값."""
        from . import mmyth_engine as E
        p = Path(path)
        info, details = E.read(p)
        players = [f"P{x['Slot'] + 1} {E.player_label(x)} {x['Nation']}" for x in (details or {}).get("Players", [])]
        humans = sum(1 for x in (details or {}).get("Players", []) if x["Human"])
        game_map = (details or {}).get("Map", "")
        key = hashlib.sha1(f"mmyth|{game_map}|{'/'.join(players)}|{info['LastTick']}".encode()).hexdigest()[:16] \
            if details and humans >= 2 else ""
        text = [f"파일: {p.name} ({p.stat().st_size:,} 바이트)", f"맵: {game_map}", "참가자: " + ", ".join(players),
                f"플레이 시간: {E.duration(E.play_seconds(info))} (프레임 {info['Frames']}, 틱 {info['FirstTick']}~"
                f"{info['LastTick']}, {info['TickMilliseconds']}ms)",
                f"화면 모드: {info['Mode']} · 실행 파일 {info['PatchSHA256'][:16]} · 엔진 {info['EngineSHA256'][:16]}",
                f"기록 시각: {info['RecordedAt']}"]
        return {"key": key, "label": f"천년의신화 {game_map} · {', '.join(players)}"}, "\n".join(text)


def fold_repeats(text: str, window: int = 4) -> str:
    """mmp2p.log 접기: '시각 [스레드] 내용' 에서 내용이 바로 앞 몇 줄(window) 안에 이미 나온 줄은 빼고 개수만 적는다.
    방 찾기는 'ENUM →' / 'ENUM …: 없음' 두 줄이 번갈아 수백 번 나오므로 한 줄씩 같은지만 보면 접히지 않는다."""
    out, recent, skipped, last = [], [], 0, ""
    for line in text.splitlines():
        body = re.sub(r"^\S+ \[\d+\] ", "", line)
        if body in recent:
            skipped += 1
            last = line.split(" ", 1)[0]
            continue
        if skipped:
            out.append(f"   (… 위 줄들이 {skipped}줄 더 되풀이, 마지막 {last})")
            skipped = 0
        out.append(line)
        recent = (recent + [body])[-window:]
    if skipped:
        out.append(f"   (… 위 줄들이 {skipped}줄 더 되풀이, 마지막 {last})")
    return "\n".join(out)


def relay_summary(text: str) -> str:
    """mmp2p.log 한 판의 요약 한 줄 — 방 입장 문제를 볼 때 먼저 읽는다."""
    started = "mmp2p 시작" in text
    hooked = re.search(r"Winsock 함수 (\d+)개", text)
    connected = re.findall(r"연결 — 가상 IP (\S+) \(서버가 본 주소 ([^)]+)\)", text)
    failed = re.findall(r"붙지 못함 — ([^(\n]+)", text)
    udp = len(re.findall(r"UDP 포트 \d+ 등록", text))
    enum_out = len(re.findall(r"ENUM → ", text))
    enum_miss = re.findall(r"ENUM (\S+): 중계를 쓰는 게임 없음", text)
    enum_in = len(re.findall(r"ENUM ← ", text))
    streams = len(re.findall(r"(?:OUT|IN \d+): \d", text))
    asked = len(re.findall(r"IN \d+ 받음", text))
    outgoing = len(re.findall(r"connect \S+ → 서버 연결", text))
    missing = re.search(r"못 잡은 함수: ([^(\n]+)", text)
    udp_peers = sorted(set(re.findall(r"UDP [→←] (\S+) \(중계", text)))
    parts = ["시작함" if started else "시작 안 함",
             f"DirectPlay 연결 {hooked.group(1)}개" if hooked else "DirectPlay 연결 없음 (dpwsockx 못 찾음?)",
             f"중계 서버 연결 {len(connected)}번 (가상 IP {connected[-1][0]}, 서버가 본 주소 {connected[-1][1]})"
             if connected else "중계 서버 연결 안 됨",
             f"실패 {len(failed)}번 ({failed[-1].strip()})" if failed else "",
             f"게임 UDP 등록 {udp}번", f"방 찾기 보냄 {enum_out}번" if enum_out else "",
             f"상대가 중계에 없음 {len(enum_miss)}번 ({', '.join(sorted(set(enum_miss)))})" if enum_miss else "",
             f"방 찾기 받음 {enum_in}번 (내가 방장)" if enum_in else "",
             f"상대에게 연결 {outgoing}번" if outgoing else "",
             f"상대가 연결해 옴 {asked}번 (이어진 것 {streams}개)" if asked else (f"경기 연결 {streams}개" if streams else ""),
             f"중계 UDP: {', '.join(udp_peers)}" if udp_peers else "",
             f"못 잡은 함수: {missing.group(1).strip()}" if missing else ""]
    return "요약: " + " · ".join(p for p in parts if p)


class ReplayControls:
    """[Replays.cs ReplayControls] 리플레이 재생 조절 창: 재생·일시정지·한 프레임·배속·게임 닫기.
    세션 폴더의 control.txt 에 명령을 쓰고 status.txt 를 읽는다 (엔진과 약속된 파일)."""
    SPEEDS = (("speed1.5", "1.5배속 (1)"), ("speed2", "2배속 (2)"), ("speed4", "4배속 (4)"))

    def __init__(self, app, game, info):
        import tkinter as tk
        from arena_ui import C, FlatButton, font
        self.app, self.game, self.info, self.done = app, game, info, False
        self.win = win = tk.Toplevel(app, bg=C["panel"])
        win.title("리플레이 재생")
        win.resizable(False, False)
        self.state = tk.StringVar(value="저장된 경기를 불러오고 있습니다.")
        tk.Label(win, textvariable=self.state, bg=C["panel"], fg=C["text"], font=font(10), anchor="w", justify="left",
                 width=52, height=3).pack(fill="x", padx=16, pady=(12, 4))
        row = tk.Frame(win, bg=C["panel"])
        row.pack(fill="x", padx=16, pady=4)
        for value, label in (("play", "재생"), ("pause", "일시정지"), ("step", "한 프레임")):
            FlatButton(row, text=label, command=lambda v=value: self.send(v), variant="primary" if value == "play"
                       else "card", padx=22, pady=9).pack(side="left", padx=(0, 8))
        row = tk.Frame(win, bg=C["panel"])
        row.pack(fill="x", padx=16, pady=(4, 14))
        self.speed_buttons = {}
        for value, label in self.SPEEDS:
            b = FlatButton(row, text=label, command=lambda v=value: self.send(v), padx=12, pady=7)
            b.pack(side="left", padx=(0, 6))
            self.speed_buttons[value] = b
        FlatButton(row, text="게임 닫기", command=self.close_game, padx=14, pady=7).pack(side="right")
        self._mark("speed1.5")
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.after(500, self.tick)

    def _mark(self, speed):
        from arena_ui import C
        for value, b in self.speed_buttons.items():
            b.config(fg=C["gold"] if value == speed else C["text"])

    def send(self, value):
        from . import mmyth_engine as E
        try:
            self.game.control(value)
        except OSError as exc:
            self.state.set(str(exc))
            return
        if value.startswith("speed"):
            self._mark(value)
        if value != "pause" and self.game.poll() is None:
            E.focus_window(self.game.pid)

    def close_game(self):
        from . import mmyth_engine as E
        if self.game.poll() is None:
            E.close_window(self.game.pid)

    def close(self):
        self.done = True
        self.win.destroy()

    def tick(self):
        from . import mmyth_engine as E
        if self.done:
            return
        try:
            control = (self.game.session / "control.txt").read_text()       # 게임 안에서 1·2·4 로 바꾼 배속
            speed = "speed1.5" if control in ("speed1.5", "speed1") else control
            if speed in self.speed_buttons:
                self._mark(speed)
        except OSError:
            pass
        if self.game.poll() is not None:
            self.state.set("게임이 종료되었습니다.")
            return
        text, info = self.game.status(), self.info
        if text == "READY":
            self.state.set("저장된 경기를 불러오고 있습니다.")
        elif text == "COMPLETE":
            from arena_ui import alert
            self.state.set("리플레이 재생이 완료되었습니다.")
            self.done = True
            alert(self.win, "리플레이 종료", "리플레이 재생이 완료되었습니다. 확인을 누르면 게임을 종료합니다.", "ok")
            self.close_game()
            self.win.destroy()
            return
        elif text.startswith("ERROR"):
            self.state.set("기록과 게임 상태가 일치하지 않아 재생을 중단했습니다.")
            E.log(text)
        elif text.startswith("PLAYING"):
            parts = text.split(" ")
            try:
                now = (int(parts[2]) - info["FirstTick"]) * info["TickMilliseconds"] // 1000 if len(parts) == 3 else None
            except ValueError:
                now = None
            self.state.set("재생 중" if now is None else f"재생 중 · {now} / {E.play_seconds(info)}초")
        self.win.after(500, self.tick)


class HotkeyDialog:
    """[Hotkeys.cs HotkeyDialog] 기능마다 '원래 키' 를 어떤 키로 누를지 고른다. 내 PC 의 키 입력만 바뀐다."""
    HELP = ("새 키를 누르면 원래 키의 기능이 실행됩니다. 바꾼 원래 키는 다른 기능에 쓰지 않으면 꺼집니다.\n"
            "내 컴퓨터의 키 입력만 바꾸므로 멀티플레이 상대와 동기화에 영향이 없습니다. "
            "방향키·Ctrl·Shift·Alt·Enter·Esc는 바꿀 수 없습니다.")

    def __init__(self, app, bindings):
        import tkinter as tk
        from tkinter import ttk
        from arena_ui import C, Dialog, font
        from . import mmyth_engine as E
        self.E, self.tk = E, tk
        self.dialog = d = Dialog(app, "단축키 설정", width=600)
        d.heading("단축키 설정", self.HELP)
        current = {}
        try:
            current = dict(E.parse_hotkeys(bindings))
        except E.MythError:
            pass
        self.functions = E.hotkey_functions()
        self.pressed = [current.get(key, key) for _, key in self.functions]
        frame = tk.Frame(d.body, bg=C["panel"])
        frame.pack(fill="both", expand=True, pady=(12, 0))
        self.tree = ttk.Treeview(frame, columns=("function", "original", "pressed"), show="headings", height=14, style="Arena.Treeview",
                                 selectmode="browse")
        for column, title, width in (("function", "기능", 290), ("original", "원래 키", 110), ("pressed", "새 키", 130)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=app.px(width) if hasattr(app, "px") else width, anchor="w")
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview, style="Arena.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        for i in range(len(self.functions)):
            self.tree.insert("", "end", iid=str(i), values=self._values(i))
        pick = tk.Frame(d.body, bg=C["panel"])
        pick.pack(fill="x", pady=(10, 0))
        tk.Label(pick, text="고른 기능의 새 키", bg=C["panel"], fg=C["muted"], font=font(10)).pack(side="left")
        self.choice = ttk.Combobox(pick, state="readonly", values=[E.key_name(k) for k in E.KEYS], width=16)
        self.choice.pack(side="left", padx=(10, 0))
        self.choice.bind("<<ComboboxSelected>>", self._chosen)
        self.message = tk.Label(d.body, text="", bg=C["panel"], fg=C["gold"], font=font(10), anchor="w", justify="left",
                                wraplength=540)
        self.message.pack(fill="x", pady=(8, 0))
        self.tree.bind("<<TreeviewSelect>>", self._selected)
        self.tree.selection_set("0")
        d.add_button("취소", d.cancel)
        d.add_button("저장", self._save, "primary")
        d.add_button("기본값", self._reset)

    def _values(self, i):
        name, key = self.functions[i]
        return (name, self.E.key_name(key), self.E.key_name(self.pressed[i]))

    def _selected(self, _event=None):
        sel = self.tree.selection()
        if sel:
            self.choice.set(self.E.key_name(self.pressed[int(sel[0])]))

    def _chosen(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        i = int(sel[0])
        self.pressed[i] = self.E.KEYS[self.choice.current()]
        self.tree.item(sel[0], values=self._values(i))

    def _reset(self):
        self.pressed = [key for _, key in self.functions]
        for i in range(len(self.functions)):
            self.tree.item(str(i), values=self._values(i))
        self._selected()

    def _save(self):
        E = self.E
        bindings = [(key, self.pressed[i]) for i, (_, key) in enumerate(self.functions)]
        used = [pressed for _, pressed in bindings]
        twice = next((k for k in used if used.count(k) > 1), None)
        if twice is not None:
            self.message.config(text=E.key_name(twice) + " 키가 두 기능에 지정되었습니다. 다른 기능의 키도 함께 바꿔 주세요.")
            return
        text = E.format_hotkeys(bindings)
        try:
            E.parse_hotkeys(text)
        except E.MythError as exc:
            self.message.config(text=str(exc))
            return
        self.dialog.done(text)

    def run(self):
        """저장하면 설정 글("" = 기본값), 취소하면 None."""
        return self.dialog.run()
