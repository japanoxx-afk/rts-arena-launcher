"""조선의반격(ESL) 모듈 — 임진록2+ 조선의 반격 ESL 런처(japanoxx-afk/esl)의 기능을 통합런처가 직접 실행한다.

원본 C# 은 arena_games/esl_engine.py 로 옮겼고(이식 계약 = tests/test_esl_engine.py), 게임 안 DLL(esl_menu.dll —
메뉴 '리플레이' 단추·리플레이 기록·재생·와이드·창모드·인터넷 대전 NAS 서버·중계)은 원본 C 소스를 빌드 때 컴파일한다.
ESL 런처가 새 판을 내면 sync-esl.yml 이 한 시간 안에 옮겨 온다 (CLAUDE.md '조선의반격').
"""
import json
import os
import re
import threading
import time
from pathlib import Path

from .base import GameModule, NotReady


class JoseonEsl(GameModule):
    id = "esl"
    name = "조선의반격"
    subtitle = "SEVEN YEARS WAR 2+ · ESL"
    icon = "icon_esl.png"                  # [ESL]Syw2plus.exe 의 256색 32×32 를 키움
    logo = "logo_esl.png"
    hero = "hero_esl"                      # 사용자가 준 표지 그림 (2026-12-11)
    required_files = ["[ESL]Syw2plus.exe"]
    fallback_folder = "[ESL]Syw2plus"      # 원본 GameDownload.Target 과 같은 폴더 (Downloads\rtsarena\[ESL]Syw2plus)
    server_key = "esl"                     # rtsarena /esl/ · /api/esl/replays · ESL_ONLINE_URL(:6119)
    default_server_ip = "akansas.synology.me"
    play_actions = [("play", "게임 시작")]
    resolutions = [("800", "800×600 (4:3)"), ("stretch", "800×600 (16:9로 늘리기)"), ("wide", "1024×600 (와이드)")]
    default_resolution = "800"
    plays_in_running_game = True           # 게임이 켜져 있으면 재생 요청을 게임에 보낸다 [GameSession.RequestPlay]

    _app = None
    _uploader = None
    _last = None
    _cache: dict = {}

    @property
    def known_install_dirs(self):          # [GameLocator.Find] 다운로드\[ESL]Syw2plus
        profile = os.environ.get("USERPROFILE")
        return [str(Path(profile) / "Downloads" / "[ESL]Syw2plus")] if profile else []

    def attach(self, app):
        self._app = app
        self.uploader().start()            # [ArenaUpload] 인터넷 대전 리플레이를 전적 사이트에 올린다

    # ── 설정 (톱니 메뉴) [LauncherForm] ─────────────────
    def prefs(self) -> dict:
        from . import esl_engine as E
        s = dict(E.DEFAULTS)
        s.update({k: v for k, v in self.state.items() if k in E.DEFAULTS})
        res = self.state.get("resolution", self.default_resolution)
        s["wide"], s["stretch"] = res == "wide", res == "stretch"
        return s

    def _set(self, key, value):
        self.state[key] = value
        self.save()

    def options(self) -> list:
        from . import esl_engine as E
        s = self.prefs()
        return [
            {"type": "choice", "label": "대전 서버 (같은 서버를 고른 사람끼리 만납니다)", "value": s["match_server"],
             "choices": [("chungmugong", "충무공넷 (기존 프리배틀넷) — 기본"), ("rtsarena", "rtsarena — 포트를 열지 않아도 되는 중계")],
             "set": lambda v: self._set("match_server", v)},
            {"type": "check", "label": "인트로 영상 건너뛰기", "value": s["skip_intro"],
             "set": lambda v: self._set("skip_intro", v)},
            {"type": "check", "label": "전투 자동 녹화 (리플레이)", "value": s["record"],
             "set": lambda v: self._set("record", v)},
            {"type": "check", "label": "장수 프로필 표시 (왼쪽 위 초상화, 체력·마나)", "value": s["hero_profile"],
             "set": lambda v: self._set("hero_profile", v)},
            {"type": "check", "label": "배경음악 (게임 설정의 배경음악을 켜고 시작)", "value": s["music"],
             "set": lambda v: self._set("music", v)},
            {"type": "choice", "label": "리플레이 시작 배속", "value": s["replay_speed"],
             "choices": [(v, f"{v // 100}배") for v in E.SPEEDS], "set": lambda v: self._set("replay_speed", v)},
            {"type": "check", "label": "창모드", "value": s["windowed"], "set": lambda v: self._set("windowed", v)},
            {"type": "choice", "label": "창 크기 (창모드)", "value": s["window_scale"],
             "choices": [(v, f"{v / 100:g}배") for v in E.SCALES], "set": lambda v: self._set("window_scale", v)},
            {"type": "check", "label": "창모드에서 마우스를 창 안에 가두기", "value": s["lock_mouse"],
             "set": lambda v: self._set("lock_mouse", v)},
        ]

    # ── 버전·업데이트 내역 ──────────────────────────────
    def engine_info(self) -> dict:
        try:
            return json.loads((Path(__file__).parent / "esl_core" / "UPSTREAM.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def module_version(self) -> str:
        return self.engine_info().get("launcher_version", "")

    def notes(self) -> str:
        """[PatchNotes] 원본 PATCHNOTES.md ('## 0.5.15 (2026-12-13)' 제목) — 최근 8개 판."""
        try:
            text = (Path(__file__).parent / "esl_core" / "PATCHNOTES.md").read_text(encoding="utf-8")
        except OSError:
            return "조선의반격 ESL"
        parts = re.split(r"(?m)^##\s+", text)[1:9]
        out = []
        for p in parts:
            head, _, body = p.partition("\n")
            out.append("v" + head.strip() + "\n" + body.strip())
        return "조선의반격 ESL 런처 업데이트 내역\n\n" + "\n\n".join(out)

    # ── 실행 [LauncherContext.StartGame] ─────────────────
    def launch(self, action, resolution, ip=None):
        return self._start(None), True

    def _start(self, play_replay):
        from . import esl_engine as E
        from arena_core import ARENA_VERSION
        game = self.game_dir
        if not game:
            raise NotReady("먼저 조선의반격 설치 경로를 지정하세요.")
        self._close_other_games()
        self._directplay_warning()
        try:
            E.set_music(game, self.prefs().get("music", True))
            handle = E.start(game, self.prefs(), play_replay, version=f"arena-{ARENA_VERSION}")
        except (E.EslError, OSError) as exc:
            raise NotReady(str(exc)) from None
        self._last = handle
        E.listen_open_replays(handle.pid, handle.alive, self._replay_button)
        threading.Thread(target=self._after_exit, args=(handle,), daemon=True).start()
        return handle

    def _close_other_games(self, ask=None, terminate=None):
        """[Program.CloseOtherGame] 이미 켜진 게임·[HQ] 판·맵 에디터가 있으면 새 게임은 안내 없이 바로 끝난다 → 시작 전에 알려 주고 끝낸다."""
        from arena_core import procs
        from . import esl_engine as E
        if not E.held_after(3):                                # 방금 끈 게임이 정리되는 동안은 기다린다
            return
        found = E.other_games()
        if not found:
            return                                             # 표시만 남음 — 그래도 켜 보고, 끝나면 까닭을 알린다
        names = E.game_labels(found)
        if ask is None:
            if self._app is None:
                raise NotReady(f"{names} 프로그램이 켜져 있습니다. 끈 뒤 다시 시작하세요.")
            from arena_ui import confirm
            ask = lambda: confirm(  # noqa: E731
                self._app, "게임과 함께 켤 수 없는 프로그램",
                f"{names} 프로그램이 켜져 있습니다 (창이 보이지 않아도 남아 있을 수 있습니다).\n"
                "이대로 시작하면 게임이 바로 종료됩니다.\n\n그 프로그램을 강제로 끝내고 게임을 시작할까요?\n"
                "저장하지 않은 내용은 사라집니다.", "끝내고 시작", "취소")
        if not ask():
            raise NotReady(f"{names} 프로그램을 끈 뒤 다시 시작하세요.")
        for pid, _, _ in found:
            (terminate or procs.terminate)(pid)
        E.log(f"켜져 있던 프로그램을 끝냄: {names}")
        if E.held_after(3):
            raise NotReady(f"프로그램을 끝내지 못했습니다. 작업 관리자에서 {names} 를 끝낸 뒤 다시 시작하세요.")

    def _after_exit(self, handle):
        while handle.alive():
            time.sleep(0.5)
        trace = handle.trace
        if trace is not None:
            trace.exited(handle.poll(), handle.engine_result())
        if trace is not None and trace.problem:
            self._start_failed(trace)
        else:
            self._crash_notice(handle.pid)
        if self._uploader is not None:
            self._uploader.poke()

    def _start_failed(self, trace):
        """게임이 메인 메뉴에 오기 전에 끝남 → 까닭을 알리고 에러리포트를 권한다 [Program.OfferReport]."""
        from . import esl_engine as E
        E.log("게임이 시작 중에 종료됨\n" + trace.text())
        app = self._app
        if app is not None and hasattr(app, "offer_report"):
            # after: 화면 처리(_pump)를 붙잡지 않고 창을 띄운다
            app.events.put(("call", lambda: app.after(10, lambda: app.offer_report(
                "조선의반격이 시작하지 못했습니다.", trace.reason(), module=self))))

    def _crash_notice(self, pid):
        """게임이 오류로 꺼졌으면 상태 줄·기록에 알린다 [Program.OnGameExited — CrashNotice]. 정상 종료면 아무것도 안 한다."""
        from . import esl_engine as E
        text = E.crash_summary(E.crash_lines(pid))
        if not text and E.sync_lost(E.sync_lines(pid)):
            text = "이번 대전에서 상대와 게임 상태가 어긋났습니다 (동기 끊김)."
        if not text:
            return
        text += " [문제 보내기]로 보내 주시면 원인을 찾는 데 쓰입니다."
        E.log(text)
        app = self._app
        if app is not None and hasattr(app, "events"):
            app.events.put(("call", lambda: app.status.set(text)))

    def _replay_button(self):
        """게임 메인 메뉴의 '리플레이' 단추 → 통합런처 리플레이 창을 게임 위에 [LauncherContext.ShowReplays]."""
        app = self._app
        if app is not None and hasattr(app, "open_replays"):
            app.events.put(("call", lambda: app.open_replays(self, topmost=True)))

    def _directplay_warning(self):
        """인터넷 대전(방 만들기·참가)은 Windows 기능 DirectPlay 가 있어야 한다 — 게임은 그대로 띄우고 한 번 알린다."""
        from . import mmyth_engine as M
        if M.directplay_installed() or self._app is None or self.state.get("directplay_told"):
            return
        self._set("directplay_told", True)
        from arena_ui import confirm
        if confirm(self._app, "DirectPlay 가 꺼져 있습니다",
                   "이 PC 는 Windows 기능 'DirectPlay' 가 꺼져 있어 인터넷 대전에서 방 만들기·참가가 되지 않습니다.\n\n"
                   "Windows 기능 창에서 [레거시 구성 요소] → [DirectPlay] 를 켜고 확인을 누른 뒤 게임을 다시 실행하세요.\n"
                   "지금 Windows 기능 창을 열까요? (게임은 그대로 실행됩니다)", "Windows 기능 열기", "나중에"):
            try:
                os.startfile("OptionalFeatures.exe")          # noqa: S606 — 사용자가 보는 Windows 설정 창
            except OSError:
                pass

    # ── 리플레이 [ReplayListForm·ReplayEngine] ───────────
    def replay_dirs(self) -> list:
        from . import esl_engine as E
        return E.folders(self.game_dir)

    def list_replays(self) -> list:
        from . import esl_engine as E
        rows = []
        for info in E.scan(self.game_dir):
            key = (str(info["path"]), info["size"], info["modified"])
            row = self._cache.get(key)
            if row is None:
                row = {"path": info["path"], "mtime": E.when(info),
                       "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(E.when(info))),
                       "map": E.map_text(info), "ok": info["valid"],
                       "players": (f"{E.players_text(info)}   · {E.duration_text(info)}" if info["valid"]
                                   else f"(손상됨) {info['error']}")}
                self._cache[key] = row
            rows.append(row)
        return rows

    def play_replay(self, path):
        """[ReplayEngine.Play]→[LauncherContext.PlayReplay]: 확인 뒤, 게임이 켜져 있으면 재생 요청, 아니면 게임을 켜서 재생."""
        from . import esl_engine as E
        if not self.game_dir:
            raise NotReady("먼저 조선의반격 설치 경로를 지정하세요.")
        try:
            E.check_playable(E.describe(path), self.game_dir)
        except (E.EslError, OSError) as exc:
            raise NotReady(str(exc)) from None
        last = self._last
        if last is not None and last.alive():
            if not E.request_play(last.pid, path):
                raise NotReady("실행 중인 게임에 리플레이 기능이 설치되지 않았습니다.\n게임을 종료한 뒤 다시 재생해 주세요.")
            if self._app is not None:
                self._app.status.set("게임 메인 메뉴에서 재생이 시작됩니다. 전투 중이면 메인 메뉴로 나가면 시작됩니다.")
            return None
        return self._start(path)

    def replay_summary(self, path) -> tuple:
        from . import esl_engine as E
        info = E.describe(path)
        meta = info.get("meta") or {}
        label = f"{E.map_text(info)} · {E.players_text(info)} · {E.duration_text(info)}"
        key = {"key": f"esl|{meta.get('Map', '')}|{meta.get('Recorded', '')[:15]}|{E.players_text(info)}", "label": label}
        return key, f"리플레이 {Path(path).name}: {label} (기록 {meta.get('Recorded', '-')}, 틱 {meta.get('Ticks', '-')})"

    # ── 전적 사이트 업로드 [ArenaUpload] ─────────────────
    @staticmethod
    def worth_uploading(path) -> bool:
        from . import esl_engine as E
        return E.inspect(path) is None

    def uploader(self):
        if self._uploader is None:
            from arena_core import replay_upload, reporter
            from arena_core.paths import modules_dir
            from . import esl_engine as E
            site = (self._catalog() or {}).get("site_url") or "https://akansas.synology.me"
            self._uploader = replay_upload.ReplayUploader(
                self.server_key, lambda: [E.replay_folder()], E.REPLAY_EXT, site, reporter.upload_token,
                modules_dir(self.id), accept=self.worth_uploading)
        return self._uploader

    def _crash_report(self, game) -> str:
        """게임이 오류로 꺼진 기록: 게임 안 DLL 의 crash 줄(로그 끝부분에서 밀려나도 보이게 따로), 남은 덤프·세이브 파일,
        ESL 코어의 ESL_error.log 끝부분."""
        from . import esl_engine as E
        lines = E.crash_lines()[-30:]
        text = ["게임 안 DLL 기록 (menu-hook.log 의 crash 줄):"] + (["  " + x for x in lines] or ["  (없음)"])
        files = E.crash_files(game)
        text.append("남은 파일:")
        for f, size, mtime in files:
            text.append(f"  {f} · {size:,} 바이트 · {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))}")
        if not files:
            text.append("  (없음)")
        for f, _, _ in files:
            if f.suffix.lower() == ".log":
                try:
                    text.append(f"{f.name} (끝부분):\n" + f.read_text(encoding="cp949", errors="replace")[-4000:])
                except OSError:
                    pass
        return "\n".join(text)

    def stop_services(self):
        if self._uploader is not None:
            self._uploader.stop()

    # ── 에러리포트 ───────────────────────────────────────
    def report_sections(self) -> list:
        from . import esl_engine as E
        from . import mmyth_engine as M
        game = self.game_dir
        info = self.engine_info()
        lines = [f"ESL 런처 소스: v{info.get('launcher_version', '?')} ({info.get('source', '?')})",
                 f"설치 경로: {self.state.get('game_dir', '(없음)')}",
                 "설정: " + json.dumps(self.prefs(), ensure_ascii=False)]
        if game:
            for name in (E.GAME_EXE, "[ESL]Syw2plus.dll", "wsock32.dll", "wsock32_org.dll", "dpwsockx.dll", "ddraw.dll"):
                p = game / name
                if p.is_file():
                    try:
                        digest = E.sha256_file(p)[:16]
                    except OSError:
                        digest = "?"
                    extra = " (통합런처 불러오기)" if name == "wsock32.dll" and E.is_loader(p.read_bytes()) else ""
                    lines.append(f"  {name}: {p.stat().st_size:,} 바이트, SHA-256 {digest}…{extra}")
                else:
                    lines.append(f"  {name}: 없음")
        if self._last is not None:
            lines.append(f"마지막 실행: pid {self._last.pid}, 게임 안 DLL: {self._last.engine_result() or '(아직 결과 없음)'}")
        lines.append(self.uploader().describe() if hasattr(self.uploader(), "describe") else "")
        out = [{"name": "조선의반격 설치·설정", "text": "\n".join(x for x in lines if x)},
               {"name": "Windows DirectPlay 확인", "text": M.directplay_report()}]
        trace = self._last.trace if self._last is not None else None
        held = "있음" if E.game_held() else "없음"
        now = "\n".join(f"  {name} pid {pid} {path}" for pid, name, path in E.other_games()) or "  (없음)"
        out.append({"name": "조선의반격 마지막 실행", "text": "\n".join([
            trace.text() if trace is not None else "이번에 통합런처를 켠 뒤 실행하지 않음",
            f"지금 켜져 있다는 표시: {held}", "지금 켜져 있는 같은 계열 프로그램:", now,
            "호환성 설정(AppCompatFlags):", E.compat_settings()])})
        out.append({"name": "조선의반격 오류 종료 기록", "text": self._crash_report(game)})
        out.append({"name": "조선의반격 대전 동기 확인", "text": E.sync_report(game, self.prefs())})
        for name, limit in (("launcher.log", 12000), ("menu-hook.log", 20000)):
            p = E.data_dir() / name
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
                out.append({"name": f"ESL {name} (끝부분)", "text": text[-limit:]})
            except OSError:
                pass
        mm = game / "mmp2p.log" if game else None
        if mm and mm.is_file():
            out.append({"name": "ESL 경기 중계 기록 (mmp2p.log, 끝부분)",
                        "text": mm.read_text(encoding="utf-8", errors="replace")[-12000:]})
        return out
