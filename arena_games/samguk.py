"""삼국통일 대륙을 꿈꾸며 모듈 — 삼국통일 FreeNet 런처(japanoxx-afk/samguk)의 기능을 통합런처가 직접 실행한다.

게임 실행 파일 패치는 원본 C# 을 빌드 때 그대로 컴파일한 도우미가 하고(samguk_engine.patch), 화면·실행·맵 내려받기·로비 서버는
Python 으로 옮겼다 (samguk_engine.py·samguk_server.py). 원본 런처가 새 판을 내면 sync-samguk.yml 이 옮겨 온다 (CLAUDE.md '삼국통일').
"""
import json
import os
import re
from pathlib import Path

from .base import GameModule, NotReady


class Samguk(GameModule):
    id = "samguk"
    name = "삼국통일"
    subtitle = "대륙을 꿈꾸며 · FreeNet"
    icon = "icon_samguk.png"               # SamKook.exe 의 아이콘 (사용자가 준 실행 파일, 2026-12-25)
    logo = "logo_samguk.png"
    hero = "hero_samguk"                   # 사용자가 준 대표 그림 (2026-12-25)
    required_files = ["SamKook.exe"]
    fallback_folder = "SamKook"
    server_key = "samguk"                  # rtsarena SAMGUK_ONLINE_URL (:7105 /healthz) — 접속자 수
    default_server_ip = "akansas.synology.me"
    play_actions = [("play", "게임 시작")]
    # 해상도 자리에 원본 런처의 화면 모드 [displayMode]
    resolutions = [("0", "원본 전체화면"), ("1", "창모드 (최대 1280×720)"), ("2", "테두리 없는 전체화면")]
    default_resolution = "1"                # 창모드 (samguk_engine.DEFAULT_DISPLAY — 원본 전체화면이 안 뜨는 PC 가 있다)

    _app = None
    _last = None
    _server = None

    @property
    def known_install_dirs(self):          # 원본 런처의 기본 경로 [DefaultGame]: 두기 런처(DGGL)가 푼 폴더
        profile = os.environ.get("USERPROFILE")
        return [str(Path(profile) / "Downloads" / "DGGL" / "Games" / "SamKook_Win")] if profile else []

    def attach(self, app):
        self._app = app
        self.uploader().start()                         # 인터넷 대전 리플레이(.sgreplay)를 전적 사이트에 올린다 (전적은 리플레이로 만든다)

    # ── 대전 연결 방식 ──────────────────────────────────
    # 대전은 DirectPlay(TCP/IP)로 서로의 PC 에 붙는다 (로비 서버는 방장 주소만 알려 준다): 방 찾기 47624, 연결 TCP 2300~·UDP 2350~.
    # relay  = 서버 중계 (기본, 2026-12-25 사용자 지시 '다른 게임처럼'): 불러오기 DLL(samguk_p2p)이 DirectPlay 의 모든 연결을
    #          서버(7106)로 돌린다 → 공유기 설정이 필요 없다. 방장과 참가자가 모두 통합런처(중계)여야 중계로 이어진다 —
    #          중계가 없는 상대(전용 런처)에게는 원래대로 직접 간다.
    # direct = 원래 방식: 서로 직접. 통합런처가 방화벽·공유기(UPnP)를 열어 본다 (게임이 포트를 정하지 않아 앞의 둘씩).
    # 직접 입력한 IP(친구 PC·Radmin VPN)일 때는 늘 직접 (그 서버에는 중계가 없다).
    DIRECT_PORTS = [("TCP", 47624), ("UDP", 47624), ("TCP", 2300), ("TCP", 2301), ("UDP", 2350), ("UDP", 2351)]
    portmap_failed_note = ("공유기 포트 자동 열기 실패: 방 만들기·참가가 안 되면 ⚙ 대전 연결 방식을 '서버 중계'로 바꾸거나 "
                           "공유기에서 TCP 47624·2300~2400, UDP 2300~2400 을 이 PC 로 여세요")

    def link(self) -> str:
        if self.server_mode() != "public":
            return "direct"
        value = self.state.get("link") or self.catalog.get("link") or "relay"
        return value if value in ("direct", "relay") else "relay"

    def relay(self):
        """(중계 서버 IP, 포트) 또는 None."""
        from . import samguk_engine as E
        if self.link() != "relay":
            return None
        return self.game_address(), int(self.catalog.get("relay_port") or E.RELAY_PORT)

    @property
    def p2p_ports(self) -> list:
        return list(self.DIRECT_PORTS) if self.server_mode() == "public" and self.link() == "direct" else []

    # ── 전적·리플레이 업로드 (2026-01-01 사용자 지시 '삼국통일 전적 기록 + 리플레이 자동 업로드') ──
    # 게임은 경기 결과를 서버에 보내지 않는다 → 전적은 리플레이로 만든다: 통합런처가 인터넷 대전 리플레이(.sgreplay)를
    # rtsarena POST /api/samguk/replays 로 올리고, 사이트가 기록 끝의 자리 상태로 승패를 가린다 (samguk_replay.results 와 같은 규칙).
    _uploader = None

    def uploader(self):
        if self._uploader is None:
            from arena_core import replay_upload, reporter
            from arena_core.paths import modules_dir
            from . import samguk_replay as R
            site = (self._catalog() or {}).get("site_url") or "https://akansas.synology.me"
            self._uploader = replay_upload.ReplayUploader(
                self.server_key, self.replay_dirs, R.EXT, site, reporter.upload_token, modules_dir(self.id),
                accept=R.worth_uploading)
        return self._uploader

    def _poke_upload(self):
        if self._uploader is not None:
            self._uploader.poke()

    # ── 설정 [LauncherForm 의 확인란] ────────────────────
    def prefs(self) -> dict:
        from . import samguk_engine as E
        s = E.settings({**self.state, "display": self.state.get("resolution", self.default_resolution)})
        return s

    def _set(self, key, value):
        self.state[key] = value
        self.save()

    def _check(self, key, label):
        return {"type": "check", "label": label, "value": self.prefs()[key], "set": lambda v: self._set(key, bool(v))}

    def options(self) -> list:
        running = self._server is not None and self._server.running
        return [
            {"type": "choice", "label": "접속 서버 (같은 서버에 있는 사람끼리 만납니다)", "value": self.server_mode(),
             "choices": [("public", "공용 서버 (rtsarena) — 기본"),
                         ("custom", f"직접 입력한 IP ({self.state.get('custom_ip') or '아직 없음'}) — 친구 PC·Radmin VPN")],
             "set": self._set_server_mode},
            {"type": "choice", "label": "대전 연결 방식 (공용 서버일 때)", "value": self.state.get("link") or "relay",
             "choices": [("relay", "서버 중계 — 공유기 설정 없이 (기본)"), ("direct", "직접 연결 — 공유기 포트가 열려 있어야 함")],
             "set": lambda v: self._set("link", v)},
            {"type": "action", "label": "접속 서버 IP 입력", "run": self._ask_ip},
            {"type": "action", "label": "서버 연결 확인", "run": self._test_connection},
            {"type": "action", "label": "이 PC 에서 서버 닫기" if running else "이 PC 에서 서버 열기 (친구가 내 IP 로 접속)",
             "run": self._toggle_server},
            {"type": "check", "label": "경기 자동 기록 (리플레이)", "value": self.recording(),
             "set": lambda v: self._set("replay_record", bool(v))},
            {"type": "choice", "label": "리플레이 재생 속도", "value": self.replay_speed(),
             "choices": [(100, "1배속 (기록한 속도)"), (200, "2배속"), (400, "4배속"), (800, "8배속")],
             "set": lambda v: self._set("replay_speed", int(v))},
            self._check("wide", "창모드·테두리 없는 전체화면을 16:9 로 늘려 표시 (시야 확장 아님)"),
            self._check("reduce_spin", "송신 스레드 CPU 점유 완화"),
            self._check("right_rally", "우클릭으로 집결 장소 지정"),
            self._check("timer", "오른쪽 위 게임 타이머"),
            self._check("low_latency", "멀티 저지연 ★"),
            self._check("rice_rally", "쌀 집결 자동 채집 ★"),
            self._check("select36", "유닛 선택 36명 (실험) ★"),
            self._check("observer", "관전자 슬롯 (시험) ★"),
            {"type": "action", "label": "★ 표시 설정 안내", "run": lambda: self.SYNC_NOTE},
            {"type": "action", "label": "맵 다운로드 (배포 맵을 Mission 폴더에)", "run": self._download_maps},
            {"type": "action", "label": "동기화 기록 폴더 열기 (sync-logs)", "run": self._open_sync_folder},
        ]

    SYNC_NOTE = ("★ 표시가 있는 네 설정(멀티 저지연·쌀 집결 자동 채집·유닛 선택 36명·관전자 슬롯)은 같은 방에서 대전하는 "
                 "모든 PC 가 같아야 합니다. 다르면 방 목록에는 보여도 대전에 함께 들어갈 수 없습니다.\n\n"
                 "삼국통일 전용 런처를 쓰는 사람과도 같은 판(통합런처 [업데이트 내역]의 판 번호)·같은 설정이면 함께 할 수 있습니다.\n"
                 "36명 선택과 관전자 슬롯은 시험 기능입니다 (실제 여러 PC 대전 확인 전).")

    # ── 접속 서버 ────────────────────────────────────────
    def server_mode(self) -> str:
        return "custom" if self.state.get("server_mode") == "custom" and self.state.get("custom_ip") else "public"

    def _set_server_mode(self, value):
        if value == "custom" and not self.state.get("custom_ip"):
            self._ask_ip()
            if not self.state.get("custom_ip"):
                value = "public"
        self._set("server_mode", value)

    def _ask_ip(self):
        from arena_core import net
        from arena_ui import ask_text
        if self._app is None:
            raise NotReady("통합런처 창에서만 입력할 수 있습니다.")
        value = ask_text(self._app, "접속 서버 IP",
                         "서버를 연 PC 의 IPv4 주소를 입력하세요 (같은 PC 면 127.0.0.1, Radmin VPN 이면 26.x.x.x).",
                         initial=str(self.state.get("custom_ip") or ""),
                         validate=lambda v: None if net.is_ipv4(v) else "IPv4 주소를 입력하세요 (예: 26.157.67.215)")
        if not value:
            return None
        self.state["custom_ip"] = value
        self.state["server_mode"] = "custom"
        self.save()
        return f"접속 서버를 {value} 로 정했습니다. 공용 서버로 돌아가려면 ⚙ [접속 서버]에서 고르세요."

    def game_address(self) -> str:
        """게임에 넣을 로비 서버 IPv4 [NetworkSetup.GameAddress]. 못 정하면 127.0.0.1 (혼자 하기에는 서버가 필요 없다)."""
        from arena_core import net
        if self.server_mode() == "custom":
            return str(self.state["custom_ip"])
        ip = self.server_ip()
        return ip if net.is_ipv4(ip) else "127.0.0.1"

    def _test_connection(self):
        from . import samguk_engine as E
        address = self.game_address()
        try:
            return E.test_connection(address, self.lobby_port())
        except E.SamgukError as exc:
            raise NotReady(f"{exc}\n\n공용 서버면 잠시 뒤 다시 해 보시고, 직접 입력한 IP 면 그 PC 에서 서버가 열려 있는지·"
                           f"방화벽이 TCP {self.lobby_port()} 을 막지 않는지 확인하세요.") from None

    def lobby_port(self) -> int:
        from . import samguk_engine as E
        return E.LOBBY_PORT

    def _toggle_server(self):
        """[ToggleServer] 이 PC 가 로비 서버가 된다 (원본 방식: 친구는 내 LAN·VPN IP 를 '접속 서버 IP' 에 넣는다)."""
        from . import samguk_engine as E
        from . import samguk_server as S
        if self._server is not None and self._server.running:
            self._server.stop()
            E.log("이 PC 의 로비 서버 중지")
            return "이 PC 의 서버를 닫았습니다."
        self._server = S.LocalServer(E.home(), self.lobby_port())
        try:
            self._server.start()
        except OSError as exc:
            self._server = None
            raise NotReady(f"서버를 열지 못했습니다 (TCP {self.lobby_port()} 을 다른 프로그램이 쓰고 있을 수 있습니다): {exc}") from None
        E.log("이 PC 의 로비 서버 시작")
        mine = self._my_addresses()
        self.state["custom_ip"] = "127.0.0.1"
        self.state["server_mode"] = "custom"
        self.save()
        return (f"이 PC 에서 서버를 열었습니다 (TCP {self.lobby_port()}). 내 접속 서버는 127.0.0.1 로 바꿨습니다.\n\n"
                "친구는 ⚙ [접속 서버 IP 입력]에 아래 주소 가운데 자기와 이어진 것(같은 공유기 = 192.168…, Radmin VPN = 26.…)을 넣습니다.\n"
                + ("\n".join(mine) if mine else "(이 PC 의 주소를 찾지 못했습니다)")
                + "\n\n통합런처를 끄면 서버도 꺼집니다.")

    @staticmethod
    def _my_addresses() -> list:
        import socket
        try:
            found = {info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
        except OSError:
            return []
        return sorted(a for a in found if not a.startswith("127."))

    def stop_services(self):
        if self._server is not None:
            self._server.stop()
        if self._uploader is not None:
            self._uploader.stop()

    # ── 맵·기록 ──────────────────────────────────────────
    def _download_maps(self):
        from . import samguk_engine as E
        if not self.game_dir:
            raise NotReady("먼저 삼국통일 설치 경로를 지정하세요.")
        try:
            text = E.install_maps(self.game_dir)
        except E.SamgukError as exc:
            raise NotReady(str(exc)) from None
        E.log(text)
        return text

    def _maps_in_background(self):
        """[Shown → DownloadMaps(false)] 게임을 시작할 때 새 배포 맵을 조용히 받는다 (실패해도 게임에는 영향 없음)."""
        import threading
        from . import samguk_engine as E
        game = self.game_dir

        def work():
            try:
                E.log(E.install_maps(game))
            except Exception as exc:  # noqa: BLE001
                E.log(f"맵 다운로드 보류: {exc}")
        threading.Thread(target=work, name="samguk-maps", daemon=True).start()

    def _open_sync_folder(self):
        from . import samguk_engine as E
        try:
            os.startfile(str(E.sync_folder()))              # noqa: S606 — 사용자가 보는 폴더 창
        except (OSError, AttributeError) as exc:
            raise NotReady(f"폴더를 열지 못했습니다: {E.sync_folder()} ({exc})") from None
        return None

    # ── 리플레이 (통합런처가 더한 기능 — 원본 게임·전용 런처에는 없다) ─────────────────────
    # 게임 안의 불러오기 DLL(samguk_p2p/replay.c)이 경기 시작 상태와 실행된 모든 명령을 적고, 재생 때 같은 프레임에 다시 넣는다.
    # 게임 진행에는 손대지 않아 기록하는 사람·안 하는 사람·전용 런처 사용자가 함께 대전해도 된다.
    # ⚠ 시험 기능: 이 게임은 같은 명령으로도 PC 마다 결과가 달라지는 일이 있어(동기화 보호 기록) 재생이 중간부터 실제 경기와
    #   달라질 수 있다 — 달라지면 DLL 이 replay.log 에 프레임을 적고, 게임이 끝난 뒤 상태 줄에 알린다.
    replay_hint = "더블클릭하면 게임 화면으로 재생합니다 (기록한 사람의 화면) · 속도는 ⚙ 리플레이 재생 속도 · 끝나면 게임이 닫힙니다"

    def recording(self) -> bool:
        return bool(self.state.get("replay_record", True))

    def replay_speed(self) -> int:
        try:
            value = int(self.state.get("replay_speed") or 100)
        except (TypeError, ValueError):
            value = 100
        return value if value in (100, 200, 400, 800) else 100

    def replay_dirs(self) -> list:
        from . import samguk_engine as E
        return [E.replay_dir()]

    def _collect_replays(self, busy=False) -> list:
        from . import samguk_engine as E
        from . import samguk_replay as R
        try:
            return R.collect(E.replay_dir(), busy)
        except OSError:
            return []

    def list_replays(self) -> list:
        from . import samguk_engine as E
        from . import samguk_replay as R
        last = self._last
        self._collect_replays(busy=(last is not None and last.poll() is None) or E.game_running())
        cache = self.__dict__.setdefault("_replay_cache", {})
        rows = []
        try:
            files = sorted((p for p in E.replay_dir().iterdir() if p.name.endswith(R.EXT)), reverse=True)
        except OSError:
            files = []
        for p in files:
            try:
                st = p.stat()
            except OSError:
                continue
            key = (str(p), st.st_size, st.st_mtime_ns)
            row = cache.get(key)
            if row is None:
                info = R.describe(p)
                row = {"path": p, "mtime": R.when(info), "date": R.date_text(info), "ok": info["valid"],
                       "map": (info["map"] or "(맵 이름 없음)") + ("" if info.get("network") or not info["valid"] else " · 혼자하기"),
                       "players": (f"{R.players_text(info)}   · {R.duration_text(info)}" if info["valid"]
                                   else f"(손상됨) {info.get('error', '')}")}
                cache[key] = row
            rows.append(row)
        rows.sort(key=lambda r: r["mtime"], reverse=True)
        return rows

    def play_replay(self, path):
        from . import samguk_engine as E
        from . import samguk_replay as R
        game = self.game_dir
        if not game:
            raise NotReady("먼저 삼국통일 설치 경로를 지정하세요.")
        if E.game_running():
            raise NotReady("삼국통일이 실행 중입니다. 게임을 끈 뒤 다시 재생하세요.")
        info = R.describe(path)
        if not info["valid"]:
            raise NotReady(f"이 리플레이는 재생할 수 없습니다: {info.get('error', '')}")
        # 기록할 때의 패치 옵션으로 띄운다 (36명 선택·관전자·쌀 집결 등은 게임 진행 코드가 달라진다). 화면 설정은 지금 것.
        flags = set(filter(None, info["info"].split(",")))
        s = E.settings({**self.prefs(), **{key: flag in flags for key, flag in E.PATCH_FLAGS}})
        self._install_info(game)
        self._music_registry(game)
        try:
            raw = R.unpack(path, E.replay_dir())
            handle = E.start(game, s, "127.0.0.1", self._note, play=raw, speed=self.replay_speed(), after=self._after_game)
        except (E.SamgukError, R.ReplayError, OSError) as exc:
            raise NotReady(str(exc)) from None
        self._last = handle
        return handle

    def _after_game(self, handle):
        """게임이 끝난 뒤 (감시 스레드): 기록한 경기를 리플레이로 정리하고, 재생이었으면 결과를 알린다."""
        from . import samguk_engine as E
        from . import samguk_replay as R
        lines = R.log_lines(E.replay_dir(), handle.pid)
        if handle.replay:
            try:
                Path(handle.replay).unlink()
            except OSError:
                pass
            lost = next((line for line in lines if "OUT OF SYNC at frame" in line), "")
            if lost:
                frame = re.search(r"frame (\d+)", lost)
                self._note("리플레이 재생이 중간부터 실제 경기와 달라졌습니다"
                           + (f" (프레임 {frame.group(1)}부터)" if frame else "") + " — [문제 보내기]로 알려 주시면 원인을 찾는 데 씁니다.")
            elif not any(line.startswith("play: start") for line in lines):
                self._note("리플레이 재생을 시작하지 못했습니다 — [문제 보내기]로 알려 주세요.")
            return
        made = self._collect_replays()
        if made:
            E.log("리플레이 저장: " + ", ".join(p.name for p in made))
            self._poke_upload()
            self._note(f"경기 리플레이 {len(made)}개를 저장했습니다 (▶ 리플레이)")

    def replay_summary(self, path) -> tuple:
        from . import samguk_replay as R
        info = R.describe(path)
        if not info["valid"]:
            return {"key": "", "label": Path(path).name}, f"리플레이 {Path(path).name}: 읽지 못함 ({info.get('error', '')})"
        names = ",".join(sorted(p["name"] for p in info["players"]))
        label = f"{info['map']} · {R.players_text(info)} · {R.duration_text(info)}"
        # 같은 경기면 모든 PC 에서 같다: 맵·참가자·시작 난수 (난수 씨앗은 방장이 정해 모두 같은 값으로 시작한다)
        key = {"key": f"samguk|{info['map']}|{names}|{info['seed']:08X}", "label": label}
        return key, (f"리플레이 {Path(path).name}: {label}\n프레임 {info['frames']}, 명령 {info['commands']}, 난수 확인 {info['checks']}, "
                     f"시작 난수 {info['seed']:08X}/{info['rng_count']}, 기록한 자리 {info['local']}, 패치 옵션 {info['info'] or '(없음)'}, "
                     f"끝 표시 {'있음' if info['ended'] else '없음'}, 중간에 빠진 자리 {info['drops'] or '없음'}")

    # ── 버전·업데이트 내역 ──────────────────────────────
    def engine_info(self) -> dict:
        from . import samguk_engine as E
        return E.upstream()

    def module_version(self) -> str:
        return str(self.engine_info().get("launcher_version", ""))

    def notes(self) -> str:
        """원본 README 의 '## v1.14.4: 제목' 묶음 — 최근 8개 판."""
        from . import samguk_engine as E
        head = (f"v{self.module_version()} — 삼국통일 FreeNet 런처 기능 (통합런처 내장)\n"
                "조작: F2 전투 유닛 전체 선택 · 같은 건물 더블클릭 뒤 생산 · Shift+우클릭 예약 이동 · 우클릭 집결\n"
                "리플레이 (통합런처 기능, 시험 중): 경기가 자동으로 기록됩니다 → ▶ 리플레이. 혼자하기·인터넷 대전 모두.\n")
        try:
            text = (E.CORE / "README.md").read_text(encoding="utf-8-sig")
        except OSError:
            return head
        out = []
        for part in re.split(r"(?m)^##\s+", text)[1:9]:
            title, _, body = part.partition("\n")
            out.append(title.strip() + "\n" + re.sub(r"\*\*|`", "", body).strip())
        return head + "\n" + "\n\n".join(out)

    def check_module_update(self, progress=None) -> str:
        """삼국통일 런처(samguk) 의 최신 판(update.json)과 통합런처에 들어 있는 판을 비교한다."""
        from arena_core.net import fetch_json
        from arena_core.updater import version_key
        info = fetch_json("https://raw.githubusercontent.com/japanoxx-afk/samguk/main/SamKookLauncher/update.json") or {}
        latest, mine = str(info.get("version", "")).lstrip("vV"), self.module_version()
        if not re.fullmatch(r"\d+(\.\d+)*", latest):
            raise RuntimeError("삼국통일 런처 버전 정보를 읽지 못했습니다.")
        if version_key(latest) > version_key(mine):
            return (f"삼국통일 런처 v{latest} 가 나왔습니다 (통합런처에 들어 있는 판: v{mine}).\n"
                    "통합런처 새 버전에 반영되면 '통합런처 업데이트'로 받을 수 있습니다. "
                    "그 전에는 새 판을 쓰는 사람과 대전 연결이 되지 않을 수 있습니다.")
        return f"삼국통일 런처 기능이 최신입니다 (v{mine})."

    # ── 실행 [StartGame] ─────────────────────────────────
    def _note(self, text):
        app = self._app
        if app is not None and hasattr(app, "events"):
            app.events.put(("call", lambda: app.status.set(f"{self.name}: {text}")))

    def launch(self, action, resolution, ip=None):
        from . import samguk_engine as E
        game = self.game_dir
        if not game:
            raise NotReady("먼저 삼국통일 설치 경로를 지정하세요.")
        if E.game_running():
            raise NotReady("삼국통일이 이미 실행 중입니다. 게임을 끈 뒤 다시 시작하세요.")
        s = self.prefs()
        if resolution is not None:
            s = E.settings({**s, "display": resolution})
        address = ip or self.game_address()
        self._install_info(game)
        self._directplay_warning()
        self._music_registry(game)
        self._collect_replays()                             # 지난번에 게임이 꺼져 정리하지 못한 기록
        try:
            handle = E.start(game, s, address, self._note, relay=None if ip else self.relay(), record=self.recording(),
                             after=self._after_game)
        except (E.SamgukError, OSError) as exc:
            raise NotReady(str(exc)) from None
        self._last = handle
        self._maps_in_background()
        return handle, True

    @staticmethod
    def _install_info(game):
        """게임은 시작할 때 레지스트리의 설치 정보를 읽는다 (없으면 '게임을 먼저 설치 하셔야 합니다' 로 끝남) — samguk_reg.
        설치 폴더가 다른 사본을 가리키면 통합런처의 게임 폴더로 맞춘다 (맵·저장·리플레이 시작 상태가 엇갈리지 않게)."""
        from . import samguk_engine as E
        from . import samguk_reg
        try:
            done = samguk_reg.ensure(game)
            if done:
                E.log(done)
        except OSError as exc:
            E.log(f"설치 정보(레지스트리)를 쓰지 못함: {exc}")
        lacking = samguk_reg.missing(game)
        if lacking:
            raise NotReady("삼국통일 설치 정보(레지스트리)가 없어 게임이 실행되지 않습니다 (없는 값: " + ", ".join(lacking) + ").\n\n"
                           "게임 폴더에 DOOGIE\\_SamKook.reg 가 있어야 통합런처가 채울 수 있습니다. "
                           "통합런처의 [설치]로 게임을 다시 받거나, 두기 런처(DGGL)로 한 번 실행한 뒤 다시 시도해 주세요.")

    @staticmethod
    def _music_registry(game):
        """SamKook.exe 도 배경음악을 _inmm.dll 로 튼다 (임팩트 오브 파워와 같은 DLL) — 설정이 없으면 게임이 뜰 때 오류 창이 뜬다.
        모자란 값만 채운다 (iop_inmm: 기준 = 게임 폴더 DOOGIE\\_inmm.reg, HKCU 만). 원본 런처에는 없던 것."""
        from . import iop_inmm
        from . import samguk_engine as E
        try:
            E.log("배경음악 설정: " + iop_inmm.ensure(game))
        except Exception as exc:  # noqa: BLE001 — 음악 설정 실패가 게임 실행을 막지 않게
            E.log(f"배경음악 설정 확인 실패: {exc}")

    def _directplay_warning(self):
        """대전 연결(방 만들기·참가)은 Windows 기능 DirectPlay 가 있어야 한다 — 게임은 그대로 띄우고 한 번 알린다."""
        from . import mmyth_engine as M
        if M.directplay_installed() or self._app is None or self.state.get("directplay_told"):
            return
        self._set("directplay_told", True)
        from arena_ui import confirm
        if confirm(self._app, "DirectPlay 가 꺼져 있습니다",
                   "이 PC 는 Windows 기능 'DirectPlay' 가 꺼져 있어 인터넷 플레이에서 방 만들기·참가가 되지 않습니다.\n\n"
                   "Windows 기능 창에서 [레거시 구성 요소] → [DirectPlay] 를 켜고 확인을 누른 뒤 게임을 다시 실행하세요.\n"
                   "지금 Windows 기능 창을 열까요? (게임은 그대로 실행됩니다)", "Windows 기능 열기", "나중에"):
            try:
                os.startfile("OptionalFeatures.exe")          # noqa: S606 — 사용자가 보는 Windows 설정 창
            except OSError:
                pass

    # ── 에러리포트 ───────────────────────────────────────
    def report_sections(self) -> list:
        from . import mmyth_engine as M
        from . import samguk_engine as E
        info = self.engine_info()
        game = self.game_dir
        s = self.prefs()
        lines = [f"삼국통일 런처 소스: v{info.get('launcher_version', '?')} ({info.get('source', '?')})",
                 f"설치 경로: {self.state.get('game_dir', '(없음)')}",
                 "설정: " + json.dumps(s, ensure_ascii=False),
                 f"접속 서버: {self.server_mode()} → {self.game_address()}:{self.lobby_port()}",
                 f"대전 연결 방식: {self.link()}" + (f" (중계 {self.relay()[0]}:{self.relay()[1]}, 불러오기 결과 "
                                               f"{E.relay_result() or '(아직 없음)'})" if self.relay() else ""),
                 "이 PC 의 서버: " + ("열려 있음" if self._server is not None and self._server.running else "닫혀 있음"),
                 f"패치 도우미: {'있음' if E.patcher().is_file() else '없음'} ({E.patcher()})"]
        if game:
            exe = game / E.GAME_EXE
            try:
                digest = E.sha256_file(exe)
                lines.append(f"  {E.GAME_EXE}: {exe.stat().st_size:,} 바이트, SHA-256 {digest[:16]}… "
                             + ("(지원하는 판)" if digest == E.GAME_SHA256 else "(지원하지 않는 판 — 패치가 적용되지 않습니다)"))
            except OSError as exc:
                lines.append(f"  {E.GAME_EXE}: 읽지 못함 ({exc})")
            try:
                from . import samguk_reg
                lines.append("  " + samguk_reg.report(game))
            except Exception as exc:  # noqa: BLE001
                lines.append(f"  설치 정보(레지스트리): 확인 실패 ({exc})")
            for name in ("ddraw.dll", "dpwsockx.dll", "wsock32.dll"):
                p = game / name
                lines.append(f"  게임 폴더 {name}: " + (f"{p.stat().st_size:,} 바이트" if p.is_file() else "없음"))
            try:
                from . import iop_inmm
                lines.append("  " + iop_inmm.status(game))
            except Exception as exc:  # noqa: BLE001
                lines.append(f"  배경음악 설정: 확인 실패 ({exc})")
            mission = game / "Mission"
            try:
                lines.append(f"  Mission 폴더 맵: {len(list(mission.glob('*.skm')))}개")
            except OSError:
                pass
        last = self._last
        if last is not None:
            code = last.exit_code
            lines.append(f"마지막 실행: pid {last.pid}, " + ("실행 중" if last.poll() is None else
                         f"종료 코드 0x{(code or 0) & 0xFFFFFFFF:08X}") + f", 동기화 프로필 {last.profile}")
        if self.portmap_result:
            lines.append("게임 포트 열기: " + " / ".join(self.portmap_result.get("lines", [])))
        out = [{"name": "삼국통일 설치·설정", "text": "\n".join(lines)},
               {"name": "Windows DirectPlay 확인", "text": M.directplay_report()}]
        reports = E.recent_reports()
        out.append({"name": "삼국통일 동기화 보호 기록 (sync-logs, 최근 3개)",
                    "text": "\n\n".join(f"{p.name}\n{text}" for p, text in reports) or "(없음 — 보호가 작동한 적 없음)"})
        from . import samguk_replay as R
        try:
            count = sum(1 for p in E.replay_dir().iterdir() if p.name.endswith(R.EXT))
        except OSError:
            count = 0
        out.append({"name": "삼국통일 리플레이 기록 (replay.log, 끝부분)",
                    "text": f"경기 자동 기록: {'켬' if self.recording() else '끔'}, 저장된 리플레이 {count}개, 재생 속도 {self.replay_speed()}%\n"
                            + (R.recent_log(E.replay_dir()) or "(기록 없음)")})
        relay_text = E.relay_log()
        if relay_text:
            out.append({"name": "삼국통일 경기 중계 기록 (mmp2p.log, 끝부분)", "text": relay_text})
        try:
            text = (E.home() / "freenet.log").read_text(encoding="utf-8", errors="replace")
            out.append({"name": "삼국통일 freenet.log (끝부분)", "text": text[-12000:]})
        except OSError:
            pass
        return out
