"""삼국통일 대륙을 꿈꾸며 — 삼국통일 FreeNet 런처(japanoxx-afk/samguk)의 게임 준비·실행을 통합런처가 직접 한다.

원본은 C# 런처 하나다 ([..] 표시 = 원본 이름, arena_games/samguk_core/src).
- 게임 실행 파일 패치(*Patch.cs)는 옮겨 쓰지 않는다: 빌드 때 원본 소스를 그대로 컴파일한 도우미 samguk-patch.exe
  (tools/build_samguk_patcher.py, 연결부 arena_games/samguk_patcher/Main.cs)가 원본 런처와 같은 순서로 적용한다.
  원본 SamKook.exe 는 고치지 않는다 — 패치한 사본을 통합런처 자료 폴더에 만들어 게임 폴더를 작업 폴더로 실행한다 [StartGame].
- 여기 옮긴 것: 설정 기본값·화면 준비(GameOptions), 실행·동기화 기록 감시(StartGame), 맵 내려받기(MapDownloads).
  이식이 원본과 맞는지는 tests/test_samguk_engine.py 가 원본 글에서 확인한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from arena_core import procs
from arena_core.paths import modules_dir

CORE = Path(__file__).resolve().parent / "samguk_core"
GAME_EXE = "SamKook.exe"
# [QueuePatch.Apply] 패치가 받는 게임 실행 파일 (다른 판이면 패치 도우미가 거부한다)
GAME_SHA256 = "39a11e76f5328a66a4fe8dcb1318ece6362843d8192caa8c7e15f0fc08abdc62"
PATCHED_EXE = "SamKook.FreeNet.exe"                       # [StartGame] runtime\<original|display>\SamKook.FreeNet.exe
LOBBY_PORT = 7104                                         # 게임 실행 파일에 들어 있는 포트 — 주소만 바꾼다
RELAY_PORT = 7106                                         # 경기 중계 (deploy/samguk-live 의 Relay, TCP+UDP)
LOADER_NAME = "wsock32.dll"                               # 경기 중계·리플레이 불러오기 — 패치한 실행 파일 옆에만 둔다 (arena_games/samguk_p2p)
LOADER_MARK = b"RTS-Arena samguk relay loader"
DDRAW_SHA256 = "85e0f7d530dfda134793a57cb3e76b0287dcc96892ee57162dd68f47283b03a9"   # [GameOptions.DdrawHash]
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# [LauncherForm] 화면 모드 (displayMode) 와 확인란 기본값 (LoadSetting 의 둘째 값)
DISPLAY_MODES = [(0, "원본 전체화면"), (1, "창모드 (최대 1280×720)"), (2, "테두리 없는 전체화면")]
# 화면 모드 기본값만 원본(0 = 원본 전체화면)과 다르다: 요즘 Windows 에서는 게임이 원본 전체화면을 준비하지 못하고 창 없이
# 끝나는 PC 가 있다 (2026-12-25 사용자 PC — 창모드는 정상). 사용자가 고르면 원본 전체화면도 그대로 쓸 수 있다.
DEFAULT_DISPLAY = 1
DEFAULTS = {"display": DEFAULT_DISPLAY, "wide": True, "reduce_spin": True, "low_latency": True, "select36": False,
            "right_rally": True, "timer": True, "rice_rally": True, "observer": False}
# 설정 → 패치 도우미 옵션 이름 (samguk_patcher/Main.cs)
PATCH_FLAGS = (("reduce_spin", "spin"), ("low_latency", "latency"), ("select36", "select36"), ("right_rally", "rally"),
               ("timer", "timer"), ("rice_rally", "rice"), ("observer", "observer"))
# 멀티에서 모든 PC 가 같아야 하는 설정 [SyncSafetyPatch.Profile 의 인수]
SYNC_SETTINGS = ("low_latency", "select36", "rice_rally", "observer")

MAP_ROOT = "https://raw.githubusercontent.com/japanoxx-afk/samguk/main/maps/"            # [MapDownloads.Root]
MAP_NAME_BAD = re.compile(r"\A(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.I)


class SamgukError(Exception):
    pass


# ── 자료 위치 ────────────────────────────────────────────────────────────────────────────────────
def home() -> Path:
    """원본 런처는 자기 폴더(BaseDirectory)에 runtime·sync-logs·freenet.log 를 둔다 → 통합런처 자료 폴더."""
    return modules_dir("samguk")


def sync_folder() -> Path:
    p = home() / "sync-logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def log(text: str):                                                             # [WriteLog] freenet.log
    try:
        with open(home() / "freenet.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + text + "\n")
    except OSError:
        pass


def upstream() -> dict:
    try:
        return json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def launcher_version() -> str:
    return str(upstream().get("launcher_version", ""))


def bundled(*parts) -> Path:
    """빌드 때 만든 파일: exe 안에서는 _MEIPASS, 개발 중에는 arena_games/."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)).joinpath(*parts)


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def settings(state: dict) -> dict:
    s = dict(DEFAULTS)
    s.update({k: state[k] for k in DEFAULTS if k in state})
    try:
        s["display"] = int(s["display"])
    except (TypeError, ValueError):
        s["display"] = DEFAULT_DISPLAY
    if s["display"] not in dict(DISPLAY_MODES):
        s["display"] = DEFAULT_DISPLAY
    return s


def game_running(lister=None) -> list:
    """켜져 있는 삼국통일 (원본·패치한 사본). 프로세스 목록은 Windows API 로 직접."""
    if lister is None and not procs.WINDOWS:
        return []
    return procs.running((GAME_EXE, PATCHED_EXE), lister=lister)


# ── 게임 실행 파일 패치 (원본 C# 을 컴파일한 도우미) ───────────────────────────────────────────────
def patcher() -> Path:
    return bundled("samguk_bin", "samguk-patch.exe")


def _run_patcher(args: list, result: Path, timeout=120) -> int:
    tool = patcher()
    if not tool.is_file():
        raise SamgukError("삼국통일 패치 도우미(samguk-patch.exe)가 없습니다. 통합런처를 다시 설치해 주세요.")
    cmd = [str(tool), *[str(a) for a in args], str(result)]
    if os.name != "nt":                                    # 개발·시험: mono
        cmd.insert(0, "mono")
    try:
        result.unlink()
    except OSError:
        pass
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW).returncode
    except FileNotFoundError as exc:
        raise SamgukError(f"패치 도우미를 실행하지 못했습니다: {exc}") from None
    except OSError as exc:
        raise SamgukError(f"패치 도우미를 실행하지 못했습니다 (.NET Framework 4 가 필요합니다): {exc}") from None
    except subprocess.TimeoutExpired:
        raise SamgukError("패치 도우미가 끝나지 않았습니다.") from None


# ── 경기 중계 (원본 런처에 없던 것 — 공유기 뒤에서도 포트를 열지 않고 대전) ──────────────────────────
def relay_loader() -> Path:
    return bundled("samguk_p2p", LOADER_NAME)


def relay_dir() -> Path:
    p = home() / "relay"
    p.mkdir(parents=True, exist_ok=True)
    return p


def replay_dir() -> Path:
    p = home() / "replays"
    p.mkdir(parents=True, exist_ok=True)
    return p


def install_loader(runtime: Path, need_relay: bool) -> bool:
    """불러오기 DLL(경기 중계 + 리플레이)을 패치한 실행 파일 옆에 둔다 (게임이 로비용으로 불러오는 WSOCK32.dll 자리).
    게임 폴더는 건드리지 않는다. DLL 은 환경 변수(SAMGUK_RELAY_*·SAMGUK_REPLAY_*)가 있을 때만 일한다.
    돌려주는 값 = 놓았는가. 모듈이 없으면 중계가 필요할 때만 오류 (리플레이는 없이 실행)."""
    target = runtime / LOADER_NAME
    source = relay_loader()
    if not source.is_file() or LOADER_MARK not in source.read_bytes():
        try:
            target.unlink()
        except OSError:
            pass
        if need_relay:
            raise SamgukError("경기 중계 모듈이 없습니다. 통합런처를 다시 설치하거나 ⚙ 대전 연결 방식을 '직접 연결'로 바꾸세요.")
        return False
    target.write_bytes(source.read_bytes())
    return True


# replay.c SAVE_NAME — 시작 상태를 게임의 저장 함수로 쓰고 읽는 임시 파일, 재생 때 잠깐 두는 맵 파일
REPLAY_TEMP_FILES = (("Save", "~arena.sav"), ("Mission", "~arena.SKM"))


def clean_replay_temp(game_dir):
    """게임이 꺼져 지우지 못한 임시 파일 (게임의 '불러오기'·맵 목록에 보이지 않게)."""
    for parts in REPLAY_TEMP_FILES:
        try:
            Path(game_dir, *parts).unlink()
        except OSError:
            pass


def replay_env(record: bool, play=None, speed=100, info="") -> dict:
    """리플레이 환경 변수 (불러오기 DLL replay.c 가 읽는다). record = 경기를 기록, play = 재생할 파일(풀어 놓은 것)."""
    if not record and not play:
        return {}
    from . import samguk_replay as R
    folder = replay_dir()
    R.trim_log(folder)
    env = {"SAMGUK_REPLAY_DIR": str(folder) + os.sep, "SAMGUK_REPLAY_INFO": info}
    if play:
        env.update(SAMGUK_REPLAY_PLAY=str(play), SAMGUK_REPLAY_SPEED=str(int(speed)))
    return env


def relay_env(relay) -> dict:
    """게임에 넘길 환경 변수 (불러오기 DLL 이 읽는다). relay = (서버 IP, 포트) 또는 None."""
    if not relay:
        return {}
    folder = relay_dir()
    log_file = folder / "mmp2p.log"
    try:
        (folder / "relay.txt").unlink()
    except OSError:
        pass
    try:                                                   # 기록은 이어 쓴다 → 커지면 지난 것 하나만 남긴다
        if log_file.stat().st_size > 1_000_000:
            os.replace(log_file, folder / "mmp2p.prev.log")
    except OSError:
        pass
    return {"SAMGUK_RELAY_SERVER": str(relay[0]), "SAMGUK_RELAY_PORT": str(int(relay[1])),
            "SAMGUK_RELAY_DIR": str(folder) + os.sep}


def relay_result() -> str:
    """불러오기 DLL 이 남긴 결과: OK(중계 준비됨) / NODP(Windows DirectPlay 꺼짐) / FAIL / ''(아직·안 씀)."""
    try:
        return (relay_dir() / "relay.txt").read_text(encoding="ascii", errors="replace").strip()
    except OSError:
        return ""


def relay_log(limit=12000) -> str:
    try:
        raw = (relay_dir() / "mmp2p.log").read_bytes()[-limit:]
    except OSError:
        return ""
    for enc in ("utf-8", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace")


def patch_flags(s: dict) -> str:
    return ",".join(flag for key, flag in PATCH_FLAGS if s.get(key))


def patch(source: Path, dest: Path, address: str, sync_log: Path, s: dict) -> str:
    """[StartGame] 원본 실행 파일 → 패치한 사본. 돌려주는 값 = 동기화 프로필 (같은 프로필끼리만 대전 연결이 된다)."""
    result = dest.with_name(dest.name + ".result.txt")
    code = _run_patcher(["patch", source, dest, address, sync_log, patch_flags(s) or "-"], result)
    try:
        lines = result.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    finally:
        try:
            result.unlink()
        except OSError:
            pass
    if code != 0 or not lines or lines[0] != "OK" or not dest.is_file():
        why = " ".join(lines[1:]).strip() if len(lines) > 1 else f"종료 코드 {code}"
        raise SamgukError(f"게임 패치를 적용하지 못했습니다: {why}")
    return lines[1] if len(lines) > 1 else ""


def read_report(sync_log: Path) -> str | None:
    """[SyncSafetyPatch.ReadReport] 동기화 보호가 남긴 기록(.bin)을 글로. 기록이 없으면 None."""
    if not Path(sync_log).is_file():
        return None
    result = Path(str(sync_log) + ".report.tmp")
    try:
        code = _run_patcher(["report", sync_log], result, timeout=60)
        if code == 0 and result.is_file():
            return result.read_text(encoding="utf-8")
        if code == 3:
            return None
        why = result.read_text(encoding="utf-8").replace("FAIL", "").strip() if result.is_file() else f"종료 코드 {code}"
        raise SamgukError(f"동기화 기록을 읽지 못했습니다: {why}")
    finally:
        try:
            result.unlink()
        except OSError:
            pass


# ── 화면 [GameOptions] ───────────────────────────────────────────────────────────────────────────
def ddraw_config(mode: int, wide: bool, width: int, height: int) -> str:                 # [GameOptions.Config]
    if mode < 1 or mode > 2 or width < 320 or height < 240:
        raise SamgukError("화면 설정 오류")
    return ("[ddraw]\r\nwidth=" + str(width) + "\r\nheight=" + str(height) + "\r\nwindowed=true\r\nfullscreen="
            + ("true" if mode == 2 else "false") + "\r\nmaintas=true\r\naspect_ratio=" + ("16:9" if wide else "4:3")
            + "\r\nboxing=false\r\nrenderer=gdi\r\nshader=\r\nd3d9_filter=1\r\nvsync=false\r\nmaxfps=60\r\nmaxgameticks=-1"
              "\r\nsinglecpu=false\r\nadjmouse=true\r\nborder=true\r\nresizable=false\r\nsavesettings=0\r\nminfps=-2"
              "\r\ntoggle_borderless=true\r\nnonexclusive=true\r\nfixchilds=2\r\n")


def window_size(area: tuple, wide: bool) -> tuple:
    """[StartGame] 창 크기: 작업 영역에 맞춰 높이 720 까지, 비율 16:9 또는 4:3."""
    area_w, area_h = area
    ratio = 16.0 / 9.0 if wide else 4.0 / 3.0
    h = min(720, max(240, area_h - 100))
    w = int(h * ratio)
    if w > area_w - 40:
        w = area_w - 40
        h = int(w / ratio)
    return w, h


def work_area() -> tuple:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):   # SPI_GETWORKAREA
            return rect.right - rect.left, rect.bottom - rect.top
    return 1920, 1040


def prepare_display(runtime: Path, mode: int, wide: bool, width: int, height: int):      # [GameOptions.Prepare]
    """창모드·테두리 없는 전체화면: cnc-ddraw 를 만든 실행 파일 옆에만 둔다 (게임 폴더는 건드리지 않는다)."""
    if mode == 0:
        return
    source = CORE / "cnc-ddraw" / "ddraw.dll"
    if not source.is_file() or sha256_file(source) != DDRAW_SHA256:
        raise SamgukError("화면 모듈 검증 실패. 통합런처를 다시 설치해 주세요.")
    (runtime / "ddraw.dll").write_bytes(source.read_bytes())
    (runtime / "ddraw.ini").write_bytes(ddraw_config(mode, wide, width, height).encode("ascii"))


# ── 실행 [StartGame] ─────────────────────────────────────────────────────────────────────────────
class Game:
    """띄운 게임 하나. poll() 은 Popen 과 같다. 동기화 보호 기록이 생기면 글로 풀어 알린다."""

    RELAY_NOTICES = {"NODP": "Windows 기능 DirectPlay 가 꺼져 있어 경기 중계를 시작하지 못했습니다 (방 만들기·참가가 되지 않습니다).",
                     "FAIL": "경기 중계를 시작하지 못했습니다 — 방 만들기·참가가 안 되면 [문제 보내기]로 알려 주세요."}

    def __init__(self, proc, sync_log: Path, profile: str, note=None, relay=None, after=None, replay=None):
        self.proc, self.sync_log, self.profile = proc, sync_log, profile
        self.relay = relay
        self.started = time.time()
        self.after = after                                 # 게임이 끝난 뒤 한 번 (리플레이 정리 등)
        self.replay = replay                               # 재생 중인 리플레이 파일 (없으면 보통 실행)
        self.relay_state = ""
        self.pid = proc.pid
        self.note = note
        self.report = None
        self.exit_code = None
        self._seen = None
        threading.Thread(target=self._watch, name="samguk-watch", daemon=True).start()

    def poll(self):
        return self.proc.poll()

    def _tell(self, text):
        log(text)
        if self.note:
            try:
                self.note(text)
            except Exception:  # noqa: BLE001 — 알림 실패가 감시를 멈추지 않게
                pass

    def _check(self) -> bool:
        try:
            text = read_report(self.sync_log)
        except (SamgukError, OSError):
            return False                                   # 아직 쓰는 중
        if text is None:
            return False
        self.report = text
        try:
            self.sync_log.with_suffix(".txt").write_text(text, encoding="utf-8")
        except OSError:
            pass
        return True

    def _changed(self) -> bool:
        """기록 파일이 (새로) 쓰였는가 — 같은 내용으로 도우미를 되풀이해 띄우지 않는다."""
        try:
            st = self.sync_log.stat()
        except OSError:
            return False
        stamp = (st.st_size, st.st_mtime_ns)
        if stamp == self._seen:
            return False
        self._seen = stamp
        return True

    def _watch(self):
        told = False
        while self.proc.poll() is None:
            time.sleep(0.5)
            if self.relay and not self.relay_state:
                self.relay_state = relay_result()
                if self.relay_state:
                    log(f"경기 중계: {self.relay_state} (서버 {self.relay[0]}:{self.relay[1]})")
                    if self.relay_state in self.RELAY_NOTICES:
                        self._tell(self.RELAY_NOTICES[self.relay_state])
            if not told and self._changed() and self._check():
                told = True
                self._tell("멀티플레이 상태 불일치를 감지해 대전을 중단했습니다 (자동 복구된 것은 아닙니다). "
                           "양쪽 PC 의 기록을 [문제 보내기]로 보내 주세요.")
        self.exit_code = self.proc.returncode
        log(f"게임 실행 종료 / 종료 코드 0x{(self.exit_code or 0) & 0xFFFFFFFF:08X}")
        if (self.exit_code or 0) & 0xFFFFFFFF in EXIT_NOTES:
            self._tell(EXIT_NOTES[(self.exit_code or 0) & 0xFFFFFFFF])
        elif time.time() - self.started < QUICK_EXIT_SECONDS and not self.replay:
            # 게임은 화면(DirectDraw)을 준비하지 못하면 아무 창 없이 종료 코드 0 으로 끝난다 (SamKook.exe 0x44AF6B)
            self._tell("게임이 뜨자마자 꺼졌습니다. 왼쪽 화면 모드를 '창모드'나 '테두리 없는 전체화면'으로 바꿔 다시 실행해 보세요. "
                       "그래도 꺼지면 [문제 보내기]로 알려 주세요.")
        if not told and self._check():
            self._tell("게임 상태 또는 통신 이상이 감지되어 안전성 보호로 중단했습니다 (자동 복구된 것은 아닙니다). "
                       "양쪽 PC 의 기록을 [문제 보내기]로 보내 주세요.")
        if self.after:
            try:
                self.after(self)
            except Exception as exc:  # noqa: BLE001 — 뒷정리 실패가 감시 스레드를 죽이지 않게
                log(f"게임 뒤 정리 실패: {exc}")


def check_game(game_dir: Path) -> Path:
    exe = Path(game_dir) / GAME_EXE
    if not exe.is_file():
        raise SamgukError("SamKook.exe 를 찾을 수 없습니다.")
    if sha256_file(exe) != GAME_SHA256:
        raise SamgukError("이 SamKook.exe 는 지원하는 판이 아닙니다 (패치가 맞는 실행 파일이 아님). "
                          "통합런처의 [설치]로 받은 게임을 써 주세요.")
    return exe


def prepare(game_dir: Path, s: dict, address: str, area=None, relay=None) -> tuple:
    """패치한 실행 파일과 화면 모듈을 만든다. (실행 파일, 동기화 기록 경로, 동기화 프로필)"""
    source = check_game(game_dir)
    mode = s["display"]
    runtime = home() / "runtime" / ("original" if mode == 0 else "display")
    runtime.mkdir(parents=True, exist_ok=True)
    patched = runtime / PATCHED_EXE
    sync_log = sync_folder() / f"sync-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex}.bin"
    profile = patch(source, patched, address, sync_log, s)
    for stale in ("ddraw.dll", "ddraw.ini"):               # 화면 모드를 바꿔도 예전 것이 남지 않게 (original 폴더에는 없어야 한다)
        if mode == 0:
            try:
                (runtime / stale).unlink()
            except OSError:
                pass
    w, h = window_size(area or work_area(), s["wide"])
    prepare_display(runtime, mode, s["wide"], w, h)
    loader = install_loader(runtime, bool(relay))
    log(f"게임 준비: 서버 {address}:{LOBBY_PORT} / 화면 {dict(DISPLAY_MODES)[mode]}"
        + (f" {w}x{h} {'16:9' if s['wide'] else '4:3'}" if mode else "") + f" / 옵션 {patch_flags(s) or '(없음)'} / {profile}"
        + (f" / 경기 중계 {relay[0]}:{relay[1]}" if relay else " / 직접 연결") + ("" if loader else " / 불러오기 모듈 없음"))
    return patched, sync_log, profile


def spawn_game(patched: Path, game_dir: Path, env: dict):
    """패치한 실행 파일(runtime 폴더)을 게임 폴더를 작업 폴더로 띄운다.

    게임은 게임 폴더의 DLL(_INMM.dll)을 '작업 폴더에서 찾기'로 불러온다. 그런데 설치형 통합런처(PyInstaller)는 시작할 때
    SetDllDirectory(_internal) 를 부르고, 그 설정은 **자식 프로세스에 물려지며 작업 폴더를 DLL 찾는 길에서 뺀다** →
    게임이 DLL 을 못 찾아 창도 없이 0xC0000135 로 끝났다 (v1.0.58, 2026-12-25 사용자 PC 기록). 그래서:
      - 띄우는 동안만 DLL 폴더 설정을 기본값으로 되돌린다 (게임이 통합런처의 64비트 DLL 을 집지 않게도 된다),
      - 게임 폴더를 PATH 맨 앞에 둔다 (설정을 되돌리지 못해도 찾게)."""
    env = dict(env)
    env["PATH"] = str(game_dir) + os.pathsep + env.get("PATH", "")
    kernel32 = saved = None
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            buf = ctypes.create_unicode_buffer(32768)
            kernel32.GetDllDirectoryW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p]
            kernel32.SetDllDirectoryW.argtypes = [ctypes.c_wchar_p]
            saved = buf.value if kernel32.GetDllDirectoryW(len(buf), buf) else ""
            kernel32.SetDllDirectoryW(None)
        except (OSError, AttributeError) as exc:
            kernel32 = None
            log(f"DLL 폴더 설정을 되돌리지 못함: {exc}")
    try:
        return subprocess.Popen([str(patched)], cwd=str(game_dir), env=env)
    finally:
        if kernel32 is not None and saved:
            kernel32.SetDllDirectoryW(saved)


QUICK_EXIT_SECONDS = 8                                     # 이 안에 끝나면 '뜨자마자 꺼짐'

EXIT_NOTES = {
    0xC0000135: "게임이 필요한 DLL 을 찾지 못해 바로 끝났습니다 — 게임 폴더의 _inmm.dll, Windows 기능 'DirectPlay'(레거시 구성 요소)를 확인해 주세요.",
    0xC000007B: "게임이 맞지 않는 DLL 을 불러와 바로 끝났습니다 — [문제 보내기]로 알려 주세요.",
}


def start(game_dir: Path, s: dict, address: str, note=None, area=None, relay=None, record=False, play=None, speed=100,
          after=None) -> Game:
    """게임을 띄운다. record = 경기를 리플레이로 기록, play = 그 리플레이(풀어 놓은 파일)를 재생 (서버·중계 없이)."""
    patched, sync_log, profile = prepare(game_dir, s, address, area, relay)
    clean_replay_temp(game_dir)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SAMGUK_RELAY_", "SAMGUK_REPLAY_"))}
    env.update(PYINSTALLER_RESET_ENVIRONMENT="1", **relay_env(relay),
               **replay_env(record and not play, play, speed, patch_flags(s)))
    proc = spawn_game(patched, game_dir, env)
    log(f"게임 시작 PID={proc.pid}" + (f" (리플레이 재생 {Path(play).name}, {speed}%)" if play else " (리플레이 기록)" if record else ""))
    return Game(proc, sync_log, profile, note, relay, after, play)


def recent_reports(limit=3) -> list:
    """최근 동기화 보호 기록 [(파일, 글)] — 글로 푼 .txt 가 있는 것."""
    try:
        files = sorted(sync_folder().glob("sync-*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    out = []
    for p in files[:limit]:
        try:
            out.append((p, p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            pass
    return out


def test_connection(address: str, port=LOBBY_PORT, timeout=4.0) -> str:
    """[CheckConnection] 로비 서버에 TCP 로 붙어 본다. 안 되면 SamgukError."""
    import socket
    try:
        with socket.create_connection((address, port), timeout=timeout):
            pass
    except OSError as exc:
        raise SamgukError(f"서버 {address}:{port} 에 연결하지 못했습니다 ({exc}).") from None
    return f"서버 {address}:{port} 연결 성공."


# ── 맵 내려받기 [MapDownloads] ───────────────────────────────────────────────────────────────────
def safe_map_name(name: str) -> bool:                                                    # [SafeName]
    if (not name or not name.strip() or len(name) > 160 or name != name.strip()
            or any(c in name for c in '/\\:<>"|?*') or any(ord(c) < 32 for c in name)
            or not name.lower().endswith(".skm")):
        return False
    return not MAP_NAME_BAD.search(name)


def parse_catalog(text: str) -> list:                                                    # [ParseCatalog]
    """줄마다 '원본 파일 이름 \\t Mission 에 둘 이름 \\t SHA-256 \\t 크기'."""
    if text is None or len(text) > 65536:
        raise SamgukError("맵 목록 크기 오류")
    entries, names, total = [], set(), 0
    for raw in text.lstrip("\ufeff").split("\n"):
        line = raw.rstrip("\r")
        if not line or line.startswith("#"):
            continue
        f = line.split("\t")
        if (len(f) != 4 or not safe_map_name(f[0]) or not safe_map_name(f[1]) or not re.fullmatch(r"[0-9a-f]{64}", f[2])
                or not re.fullmatch(r"\d{1,9}", f[3]) or not 9 <= int(f[3]) <= 4 * 1024 * 1024 or f[1].lower() in names):
            raise SamgukError("맵 목록 형식·파일명·중복 검증 실패")
        names.add(f[1].lower())
        total += int(f[3])
        if len(entries) >= 128 or total > 64 * 1024 * 1024:
            raise SamgukError("맵 목록 용량 제한 초과")
        entries.append({"source": f[0], "name": f[1], "hash": f[2], "size": int(f[3])})
    if not entries:
        raise SamgukError("배포 맵 목록이 비어 있습니다.")
    return entries


def validate_map(data: bytes, size: int, digest: str):                                   # [ValidateEntry]
    if data is None or len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise SamgukError("맵 다운로드 크기·SHA256 검증 실패. 기존 파일은 변경하지 않았습니다.")
    if data[:4] != b"P32M":
        raise SamgukError("맵 파일 서명 오류")
    w, h = int.from_bytes(data[5:7], "little"), int.from_bytes(data[7:9], "little")
    if w < 16 or h < 16 or w > 512 or h > 512 or len(data) < 9 + w * h * 2:
        raise SamgukError("맵 지형 크기 오류")


def _fetch(url: str, maximum: int) -> bytes:
    from arena_core import net
    request = urllib.request.Request(net.require_https(url), headers={"User-Agent": "RTS-Arena-SamGuk-Maps",
                                                                         "Cache-Control": "no-cache"})
    with net.make_opener().open(request, timeout=30) as response:
        data = response.read(maximum + 1)
    if len(data) > maximum:
        raise SamgukError("맵 다운로드 크기 초과")
    return data


def install_map(game_dir: Path, entry: dict, download) -> str:                           # [InstallEntry]
    mission = Path(game_dir) / "Mission"
    dest = mission / entry["name"]
    if dest.is_file():
        if dest.stat().st_size == entry["size"] and sha256_file(dest) == entry["hash"]:
            return f"맵 설치 확인: {dest.name}"
        raise SamgukError(f"같은 이름의 다른 맵이 있어 덮어쓰지 않았습니다: {dest.name} / 기존 맵 이름을 바꾼 뒤 다시 받으세요.")
    data = download(entry)
    validate_map(data, entry["size"], entry["hash"])
    mission.mkdir(parents=True, exist_ok=True)
    temp = mission / f".samkook-map-{uuid.uuid4().hex}.tmp"
    try:
        with open(temp, "xb") as f:
            f.write(data)
        if dest.exists():                                  # 그 사이 다른 것이 만든 맵은 덮어쓰지 않는다
            raise SamgukError(f"같은 이름의 맵이 방금 생겼습니다: {dest.name}")
        os.rename(temp, dest)
    finally:
        try:
            temp.unlink()
        except OSError:
            pass
    return f"맵 다운로드 완료: {dest.name}"


def install_maps(game_dir: Path, fetch=None) -> str:                                     # [Install·InstallCatalog]
    """GitHub 의 배포 맵 목록을 보고 없는 맵을 게임의 Mission 폴더에 받는다 (크기·SHA-256 확인, 있는 파일은 덮어쓰지 않음)."""
    if not (Path(game_dir) / GAME_EXE).is_file():
        raise SamgukError("맵을 받을 게임 설치 경로를 먼저 지정하세요.")
    fetch = fetch or _fetch
    try:
        text = fetch(MAP_ROOT + "catalog.tsv?check=" + str(time.time_ns()), 65536).decode("utf-8")
    except Exception as exc:  # noqa: BLE001 — 목록을 못 받으면 통합런처에 들어 있는 목록으로
        log(f"맵 목록을 받지 못해 들어 있는 목록을 씁니다: {exc}")
        text = (CORE / "maps" / "catalog.tsv").read_text(encoding="utf-8")
    entries = parse_catalog(text)
    messages, errors = [], 0
    for entry in entries:
        try:
            messages.append(install_map(game_dir, entry,
                                        lambda e: fetch(MAP_ROOT + urllib.parse.quote(e["source"]), e["size"])))
        except Exception as exc:  # noqa: BLE001 — 맵 하나의 실패가 나머지를 막지 않게
            errors += 1
            messages.append(f"맵 설치 보류: {entry['name']} / {exc}")
    return (f"배포 맵 {len(entries)}개 확인 / 설치·확인 {len(entries) - errors}개 / 보류 {errors}개\n" + "\n".join(messages))
