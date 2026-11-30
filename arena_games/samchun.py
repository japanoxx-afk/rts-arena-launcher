"""삼국지천명2 모듈 — 모든 기능을 통합런처가 직접 실행한다 (CLAUDE.md 규칙).

삼국지천명2 런처(japanoxx-afk/samchun)는 C# 화면 + Python 리플레이 엔진이다.
- C# 기능(게임 패치·화면 설정·서버 주소·에디터)은 samchun_engine.py 에 Python 으로 옮겼다.
- 리플레이 엔진(경기 자동 기록·재생·지도 동봉)은 원본 Python 코드(samchun_core/tools)를 통합런처 exe 가 실행한다.
- 인터넷: 게임 실행 후 게임 안에서 INTERNET → 회원가입/로그인 → 대기실. 서버 = arena.json games.cheonmyeong2.server_ip.
- 전적: 인터넷 대전 리플레이(.screplay)를 전적 사이트(rtsarena /api/samchun/replays)에 자동으로 올린다.

삼국지천명2 런처 exe 는 받지도, 실행하지도 않는다.
"""
import json
import re
import time
import zipfile
from pathlib import Path

from arena_core.paths import modules_dir

from .base import GameModule, NotReady

SERVER_IP = "112.159.73.235"
RELEASES_API = "https://api.github.com/repos/japanoxx-afk/samchun/releases?per_page=20"


class ProcessHandle:
    """리플레이 엔진 작업 프로세스 (게임이 끝날 때까지 산다). poll() 은 Popen 과 같고, 끝나면 업로드를 바로 확인."""

    def __init__(self, proc, on_end=None):
        self.proc, self.on_end = proc, on_end

    def poll(self):
        code = self.proc.poll()
        if code is not None and self.on_end:
            on_end, self.on_end = self.on_end, None
            on_end()
        return code


class Cheonmyeong2(GameModule):
    id = "cheonmyeong2"
    name = "삼국지 천명2"
    subtitle = "CHEONMYEONG II"
    icon = "icon_cheonmyeong2.png"
    logo = "logo_cheonmyeong2.png"
    hero = "hero_cheonmyeong2"
    server_key = "samchun"                 # 프리서버 접속자 + 리플레이 업로드 키 (rtsarena)
    required_files = ["3kd2.exe"]
    fallback_folder = "Samchun2"
    play_actions = [("play", "게임 실행")]

    _app = None
    _uploader = None
    _last_work = None

    @property
    def resolutions(self):
        from . import samchun_engine as E
        return E.RESOLUTIONS

    default_resolution = "1920x1080"

    @property
    def base_dir(self) -> Path:
        return modules_dir(self.id)

    @property
    def game_exe(self) -> Path | None:
        return self.game_dir / "3kd2.exe" if self.game_dir else None

    def attach(self, app):
        self._app = app
        self.uploader().start()

    # ── 설정 (톱니 메뉴) ─────────────────────────────────
    def options(self) -> list:
        """[Launcher 화면의 확인란·비디오 모드]. 값은 통합런처 설정에 저장."""
        from . import samchun_engine as E
        s = self.state
        return [
            {"type": "check", "label": "창모드", "value": s.get("windowed", True),
             "set": lambda v: self._set("windowed", v)},
            {"type": "check", "label": "16:9 화면 가득 채우기 (가로 늘림)", "value": s.get("stretch", True),
             "set": lambda v: self._set("stretch", v)},
            {"type": "check", "label": "Voodoo 전체화면 깜빡임 줄이기 (시험)", "value": s.get("voodoo_seq", False),
             "set": lambda v: self._set("voodoo_seq", v)},
            {"type": "action", "label": "기존 그래픽 DLL / 설정 복원", "run": self.restore_graphics},
        ]

    def _engine_env(self) -> dict:
        """리플레이 엔진(원본 hardware_video.py)에 넘기는 설정. Voodoo 전체화면에서 채팅·메뉴를 열 때 심하게
        깜빡이는 문제용 시험 설정: dgVoodoo 표시 방식을 flip_seq → seq 로 (원본 1.3.63 부터 지원)."""
        return {"SAMCHUN_VOODOO_PRESENTATION": "seq"} if self.state.get("voodoo_seq") else {}

    def radio_groups(self) -> list:
        """해상도 위 라디오 버튼: 게임 비디오 모드. Direct3D·Voodoo 는 처음 고를 때 dgVoodoo 를 받는다."""
        from . import samchun_engine as E

        def task(value):
            if value in E.VIDEO_HARDWARE and not E.dgvoodoo_ready():
                return lambda progress, cancelled: self._fetch_dgvoodoo(progress, cancelled)
            return None
        return [{"label": "게임 비디오 모드", "value": self.state.get("video", 0),
                 "choices": [(i, E.VIDEO_NAMES[i]) for i in E.VIDEO_OFFERED],
                 "set": lambda v: self._set("video", v), "task": task,
                 "task_label": "Direct3D·Voodoo 구성 요소 받는 중…"}]

    def _fetch_dgvoodoo(self, progress=None, cancelled=None):
        from . import samchun_engine as E
        try:
            E.ensure_dgvoodoo(progress, cancelled)
        except E.SamchunError as exc:
            raise NotReady(str(exc)) from None

    def _set(self, key, value):
        self.state[key] = value
        self.save()

    def restore_graphics(self):
        from . import samchun_engine as E
        if not self.game_exe:
            raise NotReady("먼저 삼국지 천명2 설치 경로를 지정하세요.")
        try:
            E.restore_graphics(self.game_exe)
        except E.SamchunError as exc:
            raise NotReady(str(exc)) from None
        self.state["windowed"] = False
        self.save()
        return "기존 그래픽 설정 복원 완료. 원본 게임을 직접 실행하면 원복 상태로 실행됩니다."

    def _resolution_index(self, key) -> int:
        keys = [k for k, _ in self.resolutions]
        return keys.index(key) if key in keys else keys.index(self.default_resolution)

    def install_window(self, resolution=None):
        from . import samchun_engine as E
        video = self.state.get("video", 0)
        if video in E.VIDEO_HARDWARE:
            E.ensure_dgvoodoo()                       # 이미 받았으면 바로 통과
        E.install_window(self.game_exe, self._resolution_index(resolution or self.state.get("resolution")),
                         bool(self.state.get("stretch", True)), bool(self.state.get("windowed", True)),
                         video if video in E.VIDEO_OFFERED else 0)

    # ── 버전 / 업데이트 내역 ─────────────────────────────
    def engine_info(self) -> dict:
        from . import samchun_engine as E
        try:
            return json.loads((E.CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def module_version(self) -> str:
        return str(self.engine_info().get("launcher_version", ""))

    def notes(self) -> str:
        from . import samchun_engine as E
        try:
            text = (E.CORE / "PATCH_NOTES.txt").read_text(encoding="utf-8-sig")
        except OSError as exc:
            return f"업데이트 내역을 불러오지 못했습니다: {exc}"
        lines = text.splitlines()[2:]                     # 제목 줄 빼기
        head = (f"v{self.module_version()} — 삼국지 천명2 런처 기능 (통합런처 내장)\n"
                "Direct3D·Voodoo 비디오 모드는 처음 고를 때 dgVoodoo(공식 배포 파일)를 받아 사용합니다.\n")
        return head + "\n" + "\n".join(re.sub(r"^(v\d+\.\d+\.\d+) \|", r"\1 —", ln) for ln in lines)

    def check_module_update(self, progress=None) -> str:
        """삼국지천명2 런처(samchun) GitHub Release 최신 버전과 통합런처에 들어 있는 엔진 버전을 비교한다."""
        from arena_core.net import fetch_json
        from arena_core.updater import version_key
        releases = fetch_json(RELEASES_API) or []
        tags = [re.sub(r"^v", "", str(r.get("tag_name", ""))).split("-")[0] for r in releases
                if isinstance(r, dict) and not r.get("draft")]
        tags = [t for t in tags if re.fullmatch(r"\d+(\.\d+)*", t)]
        if not tags:
            raise RuntimeError("삼국지 천명2 런처 버전 정보를 읽지 못했습니다.")
        latest, mine = max(tags, key=version_key), self.module_version()
        self.state["upstream_version"] = latest
        self.save()
        if version_key(latest) > version_key(mine):
            return (f"삼국지 천명2 런처 v{latest} 가 나왔습니다 (통합런처의 삼국지 천명2 엔진: v{mine}).\n"
                    "통합런처 새 버전에 반영되면 '통합런처 업데이트'로 받을 수 있습니다.")
        return f"삼국지 천명2 엔진이 최신입니다 (v{mine})."

    # ── 실행 ─────────────────────────────────────────────
    def server_ip(self) -> str:
        return str(self.catalog.get("server_ip") or SERVER_IP)

    def launch(self, action, resolution, ip=None):
        """[Launcher.LaunchCompat] 서버 주소 확인 → 화면 설정 → 리플레이 엔진 'record'(게임 패치·경기 자동 기록)."""
        from . import samchun_engine as E
        if not self.game_exe:
            raise NotReady("먼저 삼국지 천명2 설치 경로를 지정하세요.")
        try:
            server = E.parse_ipv4(ip or self.server_ip())
            if E.running(self.game_exe):
                raise NotReady("게임을 종료한 뒤 실행하세요.")
            self.install_window(resolution)
            proc, self._last_work = E.start(self.game_exe, None, server, env=self._engine_env())
        except E.SamchunError as exc:
            raise NotReady(str(exc)) from None
        return ProcessHandle(proc, self._poke_upload), True

    # ── 리플레이 ─────────────────────────────────────────
    def replay_dirs(self) -> list[Path]:
        return [self.game_dir / "Replays"] if self.game_dir else []

    def list_replays(self) -> list[dict]:
        if not self.game_dir:
            raise NotReady("먼저 삼국지 천명2 설치 경로를 지정하세요.")
        rows = []
        for d in self.replay_dirs():
            if d.is_dir():
                rows += [self._replay_row(p) for p in d.glob("*.screplay")]
        rows.sort(key=lambda r: r["mtime"], reverse=True)
        return rows

    @staticmethod
    def _kind(name: str, keep: bool) -> str:
        """[ReplayWindow.RefreshList] 자동 저장(최신 5개만 유지) / 영구 저장 / 시험 기록 / 중단."""
        kind = "영구 저장" if keep or "_permanent" in name else "자동 저장"
        if "_test" in name or "_diagnostic" in name:
            kind = "시험 기록"
        if "_stopped" in name:
            kind += " · 중단"
        return kind

    def _replay_row(self, path: Path) -> dict:
        st = path.stat()
        row = {"path": path, "mtime": st.st_mtime, "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
               "map": path.stem, "players": "", "ok": True}
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})", path.name)
        if m:
            row["date"] = f"{m[1]}-{m[2]}-{m[3]} {m[4]}:{m[5]}"
        try:
            meta = _metadata(path)
            maps = meta.get("maps") or []
            if maps and isinstance(maps[0], dict):
                row["map"] = Path(str(maps[0].get("path", "")).replace("\\", "/")).stem or row["map"]
            names = [str(p.get("id", "")) for p in meta.get("participants") or [] if isinstance(p, dict) and p.get("id")]
            row["players"] = ",  ".join(names)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            pass
        kind = self._kind(path.name, (path.parent / (path.name + ".keep")).exists())
        row["players"] = f"{row['players']}   [{kind}]" if row["players"] else f"[{kind}]"
        return row

    def play_replay(self, path):
        from . import samchun_engine as E
        if not self.game_exe:
            raise NotReady("먼저 삼국지 천명2 설치 경로를 지정하세요.")
        path = Path(path)
        if not E.is_new_format(path):
            raise NotReady("옛 시험 형식(1.3.29 이전) 리플레이는 통합런처에서 재생하지 않습니다.")
        try:
            if E.running(self.game_exe):
                raise NotReady("게임을 종료한 뒤 재생하세요.")
            self.install_window()
            proc, self._last_work = E.start(self.game_exe, path, env=self._engine_env())
        except E.SamchunError as exc:
            raise NotReady(str(exc)) from None
        return ProcessHandle(proc)

    def keep_replay(self, path) -> Path:
        """[ReplayWindow '영구 저장'] 지도를 넣고 _permanent 이름 + .keep 표시 → 자동 정리(최신 5개)에서 빠진다."""
        from . import samchun_engine as E
        import uuid
        path = Path(path)
        try:
            E.bundle_replay(self.game_exe, path)
        except E.SamchunError as exc:
            raise NotReady(str(exc)) from None
        name = path.stem
        if "_permanent" not in name:
            name = name.replace("_auto", "") + "_permanent"
            target = path.with_name(name + ".screplay")
            if target.exists():
                target = path.with_name(f"{name}_{uuid.uuid4().hex[:8]}.screplay")
            path.with_name(path.name + ".keep").write_text("permanent")
            path.rename(target)
            path.with_name(path.name + ".keep").rename(target.with_name(target.name + ".keep"))
            path = target
        path.with_name(path.name + ".keep").write_text("permanent")
        return path

    # ── 맵 에디터 ─────────────────────────────────────────
    def open_map_editor(self, progress=None):
        """[EditorLaunch] 설치 폴더의 3kd2Edit.exe 를 최대화·큰 화면·16비트 색상 호환으로 연다."""
        from . import samchun_engine as E
        if not self.game_exe:
            raise NotReady("먼저 삼국지 천명2 설치 경로를 지정하세요.")
        if progress:
            progress(0, 0, "에디터 호환 패치 준비 중…")
        try:
            editor = E.start_editor(self.game_exe)
        except E.SamchunError as exc:
            raise NotReady(str(exc)) from None
        note = ("에디터 실행 · 최대화 / 16비트 색상 호환" if editor.name.lower() == "3kd2edit-modern.exe"
                else "에디터 실행 · 기본 호환 모드 (이 버전은 최대화 패치 미적용)")
        return None, note

    # ── 리플레이 자동 업로드 ─────────────────────────────
    def uploader(self):
        if self._uploader is None:
            from arena_core import replay_upload, reporter
            site = (self._catalog() or {}).get("site_url") or "https://akansas.synology.me"
            self._uploader = replay_upload.ReplayUploader(
                self.server_key, self.replay_dirs, ".screplay", site, reporter.upload_token, self.base_dir)
        return self._uploader

    def _poke_upload(self):
        if self._uploader is not None:
            self._uploader.poke()

    def stop_services(self):
        if self._uploader is not None:
            self._uploader.stop()

    # ── 에러리포트 ───────────────────────────────────────
    def report_sections(self) -> list:
        return [{"name": f"삼국지 천명2 진단 리포트 (엔진 v{self.module_version()})", "text": self._diagnostics()}]

    def _diagnostics(self) -> str:
        from . import samchun_engine as E
        info = self.engine_info()
        out = [f"엔진: 삼국지 천명2 런처 v{self.module_version()} ({info.get('source', '')})",
               f"설치 경로: {self.state.get('game_dir', '(없음)')}", f"서버: {self.server_ip()}",
               "설정: " + json.dumps({k: self.state.get(k) for k in ("resolution", "windowed", "stretch", "video",
                                                                     "voodoo_seq")},
                                   ensure_ascii=False),
               self.uploader().describe(),
               f"dgVoodoo {E.DGVOODOO_VERSION}: {'받음' if E.dgvoodoo_ready() else '없음'}"]
        exe = self.game_exe
        if exe and exe.is_file():
            h = E.file_hash(exe)
            out.append(f"3kd2.exe: {'지원 버전(1.20g)' if h == E.GAME_HASH else '지원하지 않는 버전 ' + h[:16]}")
            d = exe.parent
            for name in ("ddraw.ini", "option.ini"):
                f = d / name
                if f.is_file():
                    text = f.read_text(encoding="latin-1", errors="replace")
                    if name == "ddraw.ini":
                        keep = ("windowed", "fullscreen", "width", "height", "maintas", "renderer", "adjmouse")
                        text = "; ".join(ln.strip() for ln in text.splitlines()[:400]
                                         if ln.strip().startswith("[") or ln.split("=")[0].strip() in keep)
                    out.append(f"{name}: {text[:1500]}")
            for name in ("ddraw.dll", "3kd2-replay-base.exe", "launcher-backup"):
                out.append(f"{name}: {'있음' if (d / name).exists() else '없음'}")
        logs = E.samchun_dir() / "ErrorLogs"
        for f in sorted(logs.rglob("*.log"), key=lambda p: p.stat().st_mtime)[-3:] if logs.is_dir() else []:
            out.append(f"[{f.name}]\n" + f.read_text(encoding="utf-8", errors="replace")[-3000:])
        sessions = E.samchun_dir() / "replay" / "sessions"
        recent = sorted(sessions.iterdir(), key=lambda p: p.stat().st_mtime)[-3:] if sessions.is_dir() else []
        for s in recent:
            for name in ("game-exit.json", "crash-native.json", "error.log", "video-mode.json", "loading.json",
                         "record-summary.json"):
                f = s / name
                if f.is_file():
                    out.append(f"[세션 {s.name[:8]} {name}]\n" + f.read_text(encoding="utf-8", errors="replace")[-3000:])
        return "\n".join(out)

    def replay_summary(self, path) -> tuple[dict, str]:
        """.screplay 요약: 경기 키 = 참가자·지도·끝난 시각(10분 단위) — 같은 경기면 두 PC 가 같은 값."""
        import hashlib
        p = Path(path)
        meta = _metadata(p)
        names = sorted(str(x.get("id", "")) for x in meta.get("participants") or [] if isinstance(x, dict))
        maps = [str(m.get("path", "")) for m in meta.get("maps") or [] if isinstance(m, dict)]
        m = re.search(r"(\d{4}-\d{2}-\d{2})_(\d{2})-(\d)", p.name)
        stamp = f"{m[1]} {m[2]}:{m[3]}0" if m else ""
        key = hashlib.sha1(f"samchun|{','.join(maps)}|{stamp}|{','.join(names)}".encode()).hexdigest()[:16] \
            if stamp and len(names) >= 2 else ""
        safe = {k: v for k, v in meta.items() if isinstance(v, (str, int, float, bool)) and "sha" not in k}
        text = [f"파일: {p.name} ({p.stat().st_size:,} 바이트)", "참가자: " + ", ".join(names),
                "지도: " + ", ".join(maps), f"정보: {json.dumps(safe, ensure_ascii=False)[:2000]}"]
        return {"key": key, "label": f"삼국지 천명2 {', '.join(maps)} · {', '.join(names)}"}, "\n".join(text)


def _metadata(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("metadata.json")
        if info.file_size > 16384:
            raise ValueError("metadata too large")
        return json.loads(z.read(info).decode("utf-8"))
