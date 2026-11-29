"""태조왕건 서버 런처 — 서버 관리 + 호스트 파일 조작 GUI.

단일 exe로 빌드하면 dummyserver.py가 내장된다.
  - 더블클릭: GUI 런처
  - 내부적으로 "서버 시작" 클릭 시 같은 exe를 --server 모드로 재실행
"""

import ctypes
import hashlib
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from display_config import read_global, update_global
from game_launch import MODES, resolve_game
from launcher_update import version_key, download_version, check_manifest
from process_launch import independent_popen, external_popen

APP_VERSION = "0.90074"

DEFAULT_DOMAINS = [
    "wanggun.trigger.co.kr",
    "king.e2soft.com",
    "king.trigger.co.kr",
]
DEFAULT_IP = "26.157.67.215"
SERVER_LOOPBACK = "127.0.0.1"
HOSTS_PATH = r"C:\Windows\System32\drivers\etc\hosts"
CONFIG_FILE = "launcher_config.json"
GITHUB_RAW_BASE = "https://raw.githubusercontent.com/japanoxx-afk/wanggun/main/"
GITHUB_RAW_URL = GITHUB_RAW_BASE + "dummyserver.py"
VERSION_CHECK_URL = "https://api.github.com/repos/japanoxx-afk/wanggun/contents/version.json?ref=main"
DEFAULT_GAME_DIR = r"C:\Program Files\태조왕건"
DDRAW_INI = "ddraw.ini"
RESOLUTIONS = [
    "640x480", "800x600", "1024x768", "1280x720", "1280x960", "1280x1024",
    "1600x900", "1920x1080", "2560x1440", "3440x1440", "3840x2160",
]
SHADERS = [
    ("선명하게 (Lanczos)", "Lanczos"),
    ("부드럽게 (Bicubic)", "Bicubic"),
    ("기본 (Bilinear)", "Bilinear"),
    ("픽셀아트 보간 (xBR-lv2)", "xBR-lv2"),
    ("도트 그대로 (Nearest)", "Nearest neighbor"),
    ("catmull-rom (기본값)", "Shaders\\interpolation\\catmull-rom-bilinear.glsl"),
]
SHADER_VALUES = {label: val for label, val in SHADERS}


def get_base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def read_server_version(path_or_bytes):
    """dummyserver.py에서 SERVER_VERSION 값을 읽는다. 없으면 None(구버전)."""
    try:
        if isinstance(path_or_bytes, bytes):
            text = path_or_bytes.decode("utf-8", errors="ignore")
        else:
            with open(path_or_bytes, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
        match = re.search(r'^SERVER_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
        return match.group(1) if match else None
    except OSError:
        return None


def get_effective_server_script():
    """서버 시작 시 실제로 실행될 dummyserver.py 경로를 반환.

    run_server_mode()와 같은 우선순위: exe 옆 로컬 파일 → 내장 파일.
    """
    base = get_base_dir()
    local = os.path.join(base, "dummyserver.py")
    if os.path.isfile(local):
        return local, "로컬(업데이트본)"
    bundled = os.path.join(get_resource_dir(), "dummyserver.py")
    if os.path.isfile(bundled):
        return bundled, "exe 내장본"
    return None, "없음"


def get_resource_dir():
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def run_as_admin():
    if is_admin():
        return
    if getattr(sys, "frozen", False):
        exe = sys.executable
        args = ""
    else:
        exe = sys.executable
        args = f'"{os.path.abspath(__file__)}"'
    ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 1)
    sys.exit()


def find_python():
    for candidate in [
        shutil.which("python"),
        shutil.which("python3"),
        r"C:\Users\seo\AppData\Local\Programs\Python\Python314\python.exe",
    ]:
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def load_config(base_dir):
    path = os.path.join(base_dir, CONFIG_FILE)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def save_config(base_dir, cfg):
    path = os.path.join(base_dir, CONFIG_FILE)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# ═══════════════════════════════════════════════════════
#  자동 업데이트
# ═══════════════════════════════════════════════════════

def check_for_update(strict=False):
    try:
        return check_manifest(VERSION_CHECK_URL, APP_VERSION)
    except Exception:
        if strict:
            raise
    return None, None


def do_self_update(download_url, version):
    import urllib.request
    if not getattr(sys, "frozen", False):
        return False, "개발 모드에서는 자동 업데이트를 사용할 수 없습니다."

    try:
        target = download_version(download_url, version, get_base_dir())
        independent_popen([str(target)], cwd=get_base_dir())
    except (OSError, ValueError) as e:
        return False, f"업데이트 실패:\n{e}"
    return True, ""


# ═══════════════════════════════════════════════════════
#  서버 모드 (--server)
# ═══════════════════════════════════════════════════════

def run_server_mode():
    kernel32 = ctypes.windll.kernel32
    kernel32.AllocConsole()
    kernel32.SetConsoleTitleW("태조왕건 더미 서버")

    sys.stdout = open("CONOUT$", "w", encoding="utf-8")
    sys.stderr = open("CONOUT$", "w", encoding="utf-8")
    sys.stdin = open("CONIN$", "r", encoding="utf-8")

    base = get_base_dir()
    os.chdir(base)

    # 업데이트된 로컬 파일을 우선, 없으면 exe 내장 버전 사용
    script = os.path.join(base, "dummyserver.py")
    if not os.path.isfile(script):
        script = os.path.join(get_resource_dir(), "dummyserver.py")

    if not os.path.isfile(script):
        print("오류: dummyserver.py를 찾을 수 없습니다.")
        input("Enter를 눌러 종료...")
        return

    with open(script, "r", encoding="utf-8") as f:
        code = f.read()

    exec(compile(code, script, "exec"), {
        "__name__": "__main__",
        "__file__": os.path.join(base, "dummyserver.py"),
    })


# ═══════════════════════════════════════════════════════
#  GUI 모드
# ═══════════════════════════════════════════════════════

class ServerManager:
    def __init__(self, base_dir):
        self.base_dir = base_dir
        self.proc = None

    def start(self):
        if self.proc and self.proc.poll() is None:
            return False, "서버가 이미 실행 중입니다."

        try:
            HostsManager.apply_ip(SERVER_LOOPBACK, DEFAULT_DOMAINS)
        except OSError:
            pass

        if getattr(sys, "frozen", False):
            self.proc = independent_popen(
                [sys.executable, "--server"],
                cwd=self.base_dir,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
            return True, "서버를 시작했습니다. (hosts → 127.0.0.1)"

        bat = os.path.join(self.base_dir, "서버시작.bat")
        if os.path.isfile(bat):
            self.proc = subprocess.Popen(
                ["cmd", "/c", bat],
                cwd=self.base_dir,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
            return True, "서버를 시작했습니다."

        python = find_python()
        script = os.path.join(self.base_dir, "dummyserver.py")
        if not python:
            return False, "Python이 설치되어 있지 않습니다."
        if not os.path.isfile(script):
            return False, "dummyserver.py를 찾을 수 없습니다."
        self.proc = subprocess.Popen(
            [python, script],
            cwd=self.base_dir,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
        return True, "서버를 시작했습니다."

    def stop(self):
        if not self.proc or self.proc.poll() is not None:
            return False, "실행 중인 서버가 없습니다."
        self.proc.terminate()
        self.proc = None
        return True, "서버를 종료했습니다."

    def restart(self):
        self.stop()
        return self.start()

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None


class HostsManager:
    @staticmethod
    def read_current_ip(domains):
        try:
            with open(HOSTS_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("#") or not line:
                        continue
                    for d in domains:
                        if d in line:
                            return line.split()[0]
        except OSError:
            pass
        return DEFAULT_IP

    @staticmethod
    def apply_ip(ip, domains):
        try:
            with open(HOSTS_PATH, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError:
            content = ""

        for domain in domains:
            pattern = re.compile(
                rf"^[^\S\n]*\S+\s+{re.escape(domain)}\s*$",
                re.MULTILINE,
            )
            content = pattern.sub("", content)

        content = content.rstrip("\n") + "\n"
        for domain in domains:
            content += f"{ip} {domain}\n"

        with open(HOSTS_PATH, "w", encoding="utf-8") as f:
            f.write(content)

    @staticmethod
    def open_hosts_file():
        subprocess.Popen(["notepad.exe", HOSTS_PATH])


class WindowModeManager:
    def __init__(self, game_dir):
        self.game_dir = game_dir

    @property
    def ini_path(self):
        return os.path.join(self.game_dir, DDRAW_INI)

    @property
    def available(self):
        return os.path.isfile(self.ini_path)

    def read_settings(self):
        result = {"windowed": False, "width": 800, "height": 600,
                  "shader": "", "maintas": False, "renderer": "auto"}
        if not self.available:
            return result
        try:
            with open(self.ini_path, "r", encoding="utf-8", newline="") as f:
                for key, val in read_global(f.read()).items():
                    if key == "windowed":
                        result["windowed"] = val.lower() == "true"
                    elif key == "width" and val.isdigit():
                        result["width"] = int(val)
                    elif key == "height" and val.isdigit():
                        result["height"] = int(val)
                    elif key == "shader":
                        result["shader"] = val
                    elif key == "maintas":
                        result["maintas"] = val.lower() == "true"
                    elif key == "renderer":
                        result["renderer"] = val
        except (OSError, ValueError):
            pass
        return result

    def apply_settings(self, windowed, width, height, shader="", maintas=False, renderer=None):
        if not (320 <= width <= 7680 and 200 <= height <= 4320):
            return False, "출력 크기는 320×200 이상, 7680×4320 이하로 지정하세요."
        if not self.available:
            return False, f"ddraw.ini를 찾을 수 없습니다.\n({self.ini_path})"
        try:
            with open(self.ini_path, "r", encoding="utf-8", newline="") as f:
                content = f.read()
        except OSError as e:
            return False, str(e)

        values = dict(windowed="true" if windowed else "false",
                      fullscreen="false" if windowed else "true",
                      width=width, height=height, maintas="true" if maintas else "false")
        if shader:
            values["shader"] = shader
        if renderer is not None:
            if renderer not in ("auto", "gdi", "direct3d9", "opengl"):
                return False, "지원하지 않는 렌더러입니다."
            values["renderer"] = renderer
        try:
            content = update_global(content, values)
        except ValueError as e:
            return False, str(e)

        try:
            shutil.copy2(self.ini_path, self.ini_path + ".backup-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns()))
            with open(self.ini_path, "w", encoding="utf-8", newline="") as f:
                f.write(content)
        except OSError as e:
            return False, str(e)

        mode = "창모드" if windowed else "전체화면"
        return True, f"{mode} ({width}x{height}) 적용 완료."


# ═══════════════════════════════════════════════════════
#  게임 패치 (비침습적: 게임 파일을 수정하지 않는다)
# ═══════════════════════════════════════════════════════

GAME_EXE_NAME = "wanggun.exe"
# 바이너리 패치(2·3번)를 대비한 백업 대상 파일들.
PATCH_TARGET_FILES = ["WangGun.exe", "KAURI.dll", "iCARUS.dll"]
BACKUP_DIR_NAME = "_원본백업"


def _proc_name(pid):
    """pid의 실행 파일 이름(소문자)."""
    if not pid:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(260)
        size = wintypes.DWORD(260)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    except OSError:
        pass
    finally:
        k32.CloseHandle(h)
    return ""


def _find_game_hwnd(exe_name=GAME_EXE_NAME):
    """실행 중인 게임의 최상위 창 HWND를 찾는다. 없으면 0."""
    user32 = ctypes.windll.user32
    result = {"hwnd": 0}

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if _proc_name(pid.value) == exe_name:
            result["hwnd"] = hwnd
            return False
        return True

    user32.EnumWindows(_cb, 0)
    return result["hwnd"]


class ImeFixHelper:
    """게임 창이 포커스일 때 영문 입력을 강제해 한글 IME로 단축키가 막히는 문제를
    해결한다. 게임 파일을 수정하지 않는 백그라운드 감시 스레드."""

    def __init__(self, exe_name=GAME_EXE_NAME):
        self.exe_name = exe_name.lower()
        self._thread = None
        self._stop = threading.Event()

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        user32 = ctypes.windll.user32
        imm32 = ctypes.windll.imm32
        user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
        user32.PostMessageW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        ]
        WM_INPUTLANGCHANGEREQUEST = 0x0050
        KLF_ACTIVATE = 0x00000001
        en_hkl = user32.LoadKeyboardLayoutW("00000409", KLF_ACTIVATE)
        while not self._stop.is_set():
            try:
                hwnd = user32.GetForegroundWindow()
                if hwnd:
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if _proc_name(pid.value) == self.exe_name:
                        # 게임 창을 영문 레이아웃으로 전환 + IME 컨텍스트 해제.
                        user32.PostMessageW(
                            hwnd, WM_INPUTLANGCHANGEREQUEST, 0, en_hkl or 0
                        )
                        imm32.ImmAssociateContextEx(hwnd, 0, 0)
            except OSError:
                pass
            self._stop.wait(0.4)


class TimerOverlay:
    """게임 창 상단 중앙에 경과 시간을 표시하는 투명·클릭통과 오버레이.

    'arm'하면 게임 창이 나타날 때 자동으로 타이머가 뜨고(0부터), 게임 창이
    사라지면 숨는다. 즉 게임을 실행하면 자동으로 타이머가 시작된다.
    """

    def __init__(self, master, exe_name=GAME_EXE_NAME):
        self.master = master
        self.exe_name = exe_name.lower()
        self.win = None
        self.label = None
        self._start = 0.0
        self._after = None
        self.armed = False
        self._watch_after = None
        self._game_present = False
        self._hotkey_vk = 0x91   # Scroll Lock: 전투 시작 시 타이머 0부터
        self._hotkey_down = False
        self._counting = False   # 핫키를 누르기 전에는 00:00에서 대기

    @property
    def running(self):
        return self.win is not None

    def arm(self):
        """자동 시작 활성화: 게임 창을 감시해 나타나면 타이머를 띄운다."""
        self.armed = True
        self._game_present = False
        self._watch()

    def disarm(self):
        self.armed = False
        if self._watch_after is not None:
            try:
                self.master.after_cancel(self._watch_after)
            except tk.TclError:
                pass
            self._watch_after = None
        self.stop()

    def _watch(self):
        if not self.armed:
            return
        try:
            present = bool(_find_game_hwnd(self.exe_name))
            if present and not self._game_present:
                # 게임 창 등장 → 타이머 새로 시작(0부터)
                self.stop()
                self.start()
            elif not present and self._game_present:
                self.stop()
            self._game_present = present
        except Exception:
            pass
        self._watch_after = self.master.after(1000, self._watch)

    def start(self):
        if self.win:
            return
        self._start = time.time()
        self._counting = False   # 전투 시작(핫키) 전에는 대기 상태
        self.win = tk.Toplevel(self.master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        # 반투명 창(-alpha)으로 렌더링. -transparentcolor는 수동 layered 스타일과
        # 충돌해 검은 박스만 나오고 글자가 안 보이는 문제가 있어 사용하지 않는다.
        try:
            self.win.attributes("-alpha", 0.82)
        except tk.TclError:
            pass
        self.win.configure(bg="#0d0d0d")
        self.label = tk.Label(
            self.win, text="00:00", fg="#FFD54A", bg="#0d0d0d",
            font=("Consolas", 22, "bold"), padx=12, pady=2,
        )
        self.label.pack()
        self.win.update_idletasks()
        self._make_clickthrough()
        self._tick()

    def reset(self):
        # 전투 시작 시점: 0부터 카운트 시작.
        self._start = time.time()
        self._counting = True

    def stop(self):
        if self._after is not None:
            try:
                self.master.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None

    def _make_clickthrough(self):
        # -alpha가 이미 WS_EX_LAYERED를 켰으므로, 클릭 통과용 WS_EX_TRANSPARENT와
        # 포커스 방지 WS_EX_NOACTIVATE만 기존 스타일에 추가한다.
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            GWL_EXSTYLE = -20
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_NOACTIVATE = 0x08000000
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd, GWL_EXSTYLE, ex | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE,
            )
        except OSError:
            pass

    def _tick(self):
        if self.win is None:
            return
        try:
            # 전투 시작 핫키(Scroll Lock) 감지 → 0부터 카운트 시작.
            down = bool(ctypes.windll.user32.GetAsyncKeyState(self._hotkey_vk) & 0x8000)
            if down and not self._hotkey_down:
                self.reset()
            self._hotkey_down = down

            if self._counting:
                elapsed = int(time.time() - self._start)
                self.label.config(text="%02d:%02d" % (elapsed // 60, elapsed % 60))
            else:
                # 전투 시작 전: 대기 표시
                self.label.config(text="00:00")
            self.win.update_idletasks()
            game = _find_game_hwnd(self.exe_name)
            if game:
                user32 = ctypes.windll.user32
                rect = wintypes.RECT()
                if user32.GetWindowRect(game, ctypes.byref(rect)):
                    w = max(self.win.winfo_reqwidth(), 60)
                    cx = rect.left + (rect.right - rect.left - w) // 2
                    self.win.geometry(f"+{cx}+{rect.top + 6}")
                    self.win.deiconify()
                    self.win.attributes("-topmost", True)
            # 게임 창을 못 찾아도 숨기지 않는다(탐지 실패 시 사라지는 문제 방지).
        except tk.TclError:
            return
        self._after = self.master.after(250, self._tick)


class GameFileBackup:
    """게임 원본 파일 백업/복원 (2·3번 바이너리 패치용 롤백 프레임)."""

    def __init__(self, game_dir):
        self.game_dir = game_dir

    def backup_dir(self):
        return os.path.join(self.game_dir, BACKUP_DIR_NAME)

    def has_backup(self):
        bd = self.backup_dir()
        return any(
            os.path.isfile(os.path.join(bd, f)) for f in PATCH_TARGET_FILES
        )

    def backup(self):
        bd = self.backup_dir()
        os.makedirs(bd, exist_ok=True)
        done = []
        for f in PATCH_TARGET_FILES:
            src = os.path.join(self.game_dir, f)
            dst = os.path.join(bd, f)
            if os.path.isfile(src) and not os.path.isfile(dst):
                shutil.copy2(src, dst)
                done.append(f)
        return done

    def restore(self):
        bd = self.backup_dir()
        done = []
        for f in PATCH_TARGET_FILES:
            src = os.path.join(bd, f)
            dst = os.path.join(self.game_dir, f)
            if os.path.isfile(src):
                shutil.copy2(src, dst)
                done.append(f)
        return done


class BinaryPatch:
    """게임 실행 파일의 여러 바이트 구간을 안전하게 패치/복원한다.

    각 편집(edit)은 패치 구간을 앞(prefix)·뒤(suffix) 고정 문맥으로 특정한다.
    패치 후 구간이 바뀌어도 prefix/suffix는 그대로라 위치를 다시 찾을 수 있고,
    조합이 유일하며 구간이 orig/patched 중 하나일 때만 동작해 안전하다.
    edit = dict(prefix=bytes, orig=bytes, patched=bytes, suffix=bytes)
    """

    def __init__(self, game_dir, filename, edits, supported_hashes=None):
        self.game_dir = game_dir
        self.filename = filename
        self.edits = edits
        self.supported_hashes = supported_hashes

    def _supported(self, data):
        if self.supported_hashes is None:
            return True
        normalized = bytearray(data)
        for edit in self.edits:
            pos = self._find_edit(data, edit)
            if pos < 0 or len(edit["orig"]) != len(edit["patched"]):
                return False
            normalized[pos:pos + len(edit["orig"])] = edit["orig"]
        return hashlib.sha256(normalized).hexdigest() in self.supported_hashes

    def _path(self):
        return os.path.join(self.game_dir, self.filename)

    def _read(self):
        with open(self._path(), "rb") as f:
            return f.read()

    def _find_edit(self, data, edit):
        """편집 구간의 시작 위치. 유일하지 않으면 -2, 없으면 -1."""
        prefix, suffix = edit["prefix"], edit["suffix"]
        olen = len(edit["orig"])
        plen = len(prefix)
        matches = []
        start = 0
        while True:
            i = data.find(prefix, start)
            if i < 0:
                break
            rpos = i + plen
            region = data[rpos:rpos + olen]
            if (region in (edit["orig"], edit["patched"])
                    and data[rpos + olen: rpos + olen + len(suffix)] == suffix):
                matches.append(rpos)
            start = i + 1
        if not matches:
            return -1
        if len(matches) > 1:
            return -2
        return matches[0]

    def status(self):
        """'applied' | 'original' | 'partial' | 'notfound' | 'ambiguous' | 'nofile'"""
        if not os.path.isfile(self._path()):
            return "nofile"
        data = self._read()
        if not self._supported(data):
            return "notfound"
        states = []
        for edit in self.edits:
            pos = self._find_edit(data, edit)
            if pos == -1:
                return "notfound"
            if pos == -2:
                return "ambiguous"
            region = data[pos:pos + len(edit["orig"])]
            states.append("applied" if region == edit["patched"] else "original")
        if all(s == "applied" for s in states):
            return "applied"
        if all(s == "original" for s in states):
            return "original"
        return "partial"

    def _set(self, use_patched):
        data = bytearray(self._read())
        if not self._supported(data):
            raise RuntimeError("지원하지 않는 실행 파일 버전입니다. 파일을 수정하지 않았습니다.")
        # 먼저 모든 편집 위치를 확인(하나라도 실패하면 파일을 건드리지 않음)
        plan = []
        for edit in self.edits:
            pos = self._find_edit(bytes(data), edit)
            if pos < 0:
                raise RuntimeError("패치 위치를 찾을 수 없습니다 (버전 불일치?)")
            plan.append((pos, edit))
        for pos, edit in plan:
            region = edit["patched"] if use_patched else edit["orig"]
            data[pos:pos + len(region)] = region
        shutil.copy2(self._path(), self._path() + ".backup-" + str(time.time_ns()))
        with open(self._path(), "wb") as f:
            f.write(bytes(data))

    def apply(self):
        self._set(True)

    def revert(self):
        self._set(False)


# ② 건설 중 랠리포인트 (WangGun.exe 패치, 역분석 기반)
# 랠리 설정 핸들러(0x40a640, waypoint[0] 좌표를 0x7eb58a에 저장)가 0x40a68d에서
# 건설 중(state & 0x1000; 건설시작 0x40a2b1이 state=0x100d 설정)이면 명령을
# 거부(jne 0x40ae0f)한다. 이 jne(6바이트)를 NOP으로 없애 건설 중에도 랠리를
# 받게 한다. 아울러 명령 그룹 필터(0x409880)의 건설 제외 분기도 jne→jmp로
# 풀어 건설 건물이 그룹에 남도록 한다.
RALLY_PATCH = dict(
    filename="WangGun.exe",
    supported_hashes={
        "f4c68c2123faacdb58aa5419908c5da21859f17b5f74262d83b2d2a64d80e2d8",
        "5e80aad54982ddf8cafbb367b70e65b9438b093ade414f36b3959e9e8b08e5fe",
    },
    edits=[
        # 랠리 설정 핸들러의 건설 게이트: jne 0x40ae0f → NOP×6
        dict(
            prefix=bytes.fromhex("250010000066 85c0".replace(" ", "")),  # and eax,0x1000; test ax,ax
            orig=bytes.fromhex("0f857c070000"),                          # jne 0x40ae0f
            patched=bytes.fromhex("909090909090"),                       # nop×6
            suffix=bytes.fromhex("8b5c2428"),                            # mov ebx,[esp+0x28]
        ),
        # 명령 그룹 필터의 건설 제외 분기: jne(0x75) → jmp(0xEB)
        dict(
            prefix=bytes.fromhex("6681f90010"),                          # cmp cx,0x1000
            orig=bytes.fromhex("75"),                                    # jne
            patched=bytes.fromhex("eb"),                                 # jmp
            suffix=bytes.fromhex("0966ff8d74768500eb13"),                # 09; dec word[..]; jmp
        ),
    ],
)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"태조왕건 서버 런처 v{APP_VERSION}")
        self.geometry("540x680")
        self.resizable(True, True)
        self.minsize(480, 600)

        self.base_dir = get_base_dir()
        self.server = ServerManager(self.base_dir)
        self.cfg = load_config(self.base_dir)
        self.domains = list(self.cfg.get("domains", DEFAULT_DOMAINS))

        game_dir = self.cfg.get("game_dir", DEFAULT_GAME_DIR)
        self._prepare_map_editor(game_dir)
        self.winmode = WindowModeManager(game_dir)

        notebook = ttk.Notebook(self)

        self._build_server_tab(notebook)
        self._build_client_tab(notebook)
        self._build_settings_tab(notebook)
        self._build_replay_tab(notebook)
        from map_preview import MapPreviewTab
        self.map_preview = MapPreviewTab(notebook, lambda: self.gamedir_var.get())

        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # 게임 실행 버튼을 하단에 먼저 고정(항상 보이도록) → 그 위에 탭이 채워짐.
        launch_frame = ttk.Frame(self)
        launch_frame.pack(side="bottom", fill="x", padx=8, pady=(4, 10))
        controls = ttk.Frame(launch_frame)
        controls.pack(fill="x", pady=(0, 4))
        self.launcher_update_button = ttk.Button(controls, text="런처 업데이트", command=self._on_launcher_update)
        self.launcher_update_button.pack(side="left")
        ttk.Button(controls, text="수정 맵에디터 실행", command=self._on_launch_map_editor).pack(side="left", padx=6)
        ttk.Button(controls, text="패치노트", command=self._on_patch_notes).pack(side="right")
        self.game_mode_var = tk.StringVar(value=self.cfg.get("game_mode", "1280x720"))
        ttk.Label(launch_frame, text="게임 내부 해상도 (최신 수정 적용)").pack(anchor="w")
        ttk.Combobox(launch_frame, textvariable=self.game_mode_var, values=MODES,
                     state="readonly", width=16).pack(anchor="w", pady=(2, 4))
        ttk.Button(
            launch_frame, text="▶  게임 실행",
            command=self._on_launch_game,
        ).pack(anchor="center", ipadx=8, ipady=6, fill="x")

        notebook.pack(side="top", fill="both", expand=True, padx=8, pady=(8, 4))

        self._update_status()

    def _build_server_tab(self, notebook):
        frame = ttk.Frame(notebook, padding=16)
        notebook.add(frame, text="  호스트 (서버)  ")

        ttk.Label(frame, text="더미 서버 관리", font=("맑은 고딕", 12, "bold")).pack(
            anchor="w", pady=(0, 12)
        )

        self.status_var = tk.StringVar(value="서버 상태: 꺼짐")
        ttk.Label(frame, textvariable=self.status_var, font=("맑은 고딕", 10)).pack(
            anchor="w", pady=(0, 12)
        )

        btn_frame = ttk.Frame(frame)
        btn_frame.pack(fill="x")

        self.btn_start = ttk.Button(
            btn_frame, text="서버 시작", command=self._on_start, width=14
        )
        self.btn_start.pack(side="left", padx=(0, 8))

        self.btn_restart = ttk.Button(
            btn_frame, text="서버 재시작", command=self._on_restart, width=14
        )
        self.btn_restart.pack(side="left", padx=(0, 8))

        self.btn_stop = ttk.Button(
            btn_frame, text="서버 종료", command=self._on_stop, width=14
        )
        self.btn_stop.pack(side="left")

        update_frame = ttk.Frame(frame)
        update_frame.pack(fill="x", pady=(12, 0))

        ttk.Button(
            update_frame, text="서버 업데이트 (GitHub)", command=self._on_update, width=24
        ).pack(side="left")

        self.update_status_var = tk.StringVar()
        ttk.Label(update_frame, textvariable=self.update_status_var, foreground="gray").pack(
            side="left", padx=(8, 0)
        )

        ttk.Separator(frame, orient="horizontal").pack(fill="x", pady=16)

        # 서버 시작 시 실제로 실행될 스크립트와 그 버전을 표시한다.
        # 구버전(버전 표기 없음)이 실행될 상황이면 빨간색으로 경고.
        self.server_ver_var = tk.StringVar()
        self.server_ver_label = ttk.Label(frame, textvariable=self.server_ver_var)
        self.server_ver_label.pack(anchor="w")
        self._refresh_server_version()

    def _refresh_server_version(self):
        script, source = get_effective_server_script()
        if script is None:
            self.server_ver_var.set("※ dummyserver.py를 찾을 수 없습니다.")
            self.server_ver_label.configure(foreground="red")
            return

        version = read_server_version(script)
        if version:
            self.server_ver_var.set(f"서버 스크립트: v{version} ({source})")
            self.server_ver_label.configure(foreground="green")
        else:
            self.server_ver_var.set(
                f"서버 스크립트: 구버전 ({source}) — [서버 업데이트] 버튼을 눌러주세요!"
            )
            self.server_ver_label.configure(foreground="red")

    def _on_start(self):
        ok, msg = self.server.start()
        self._update_status()
        if not ok:
            messagebox.showwarning("서버", msg)

    def _on_stop(self):
        ok, msg = self.server.stop()
        self._update_status()
        if not ok:
            messagebox.showinfo("서버", msg)

    def _on_restart(self):
        ok, msg = self.server.restart()
        self._update_status()
        if not ok:
            messagebox.showwarning("서버", msg)

    def _on_update(self):
        import urllib.request
        import urllib.error

        self.update_status_var.set("다운로드 중...")
        self.update()

        dest = os.path.join(self.base_dir, "dummyserver.py")
        try:
            req = urllib.request.Request(GITHUB_RAW_URL)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = resp.read()

            with open(dest, "wb") as f:
                f.write(data)

            size_kb = len(data) / 1024
            new_ver = read_server_version(data) or "?"
            self.update_status_var.set(f"완료 v{new_ver} ({size_kb:.0f}KB)")
            self._refresh_server_version()
            messagebox.showinfo(
                "업데이트",
                f"dummyserver.py를 v{new_ver}(으)로 업데이트했습니다.\n"
                f"({size_kb:.0f}KB 다운로드)\n\n"
                f"서버가 실행 중이면 재시작해야 적용됩니다.",
            )
        except urllib.error.URLError as e:
            self.update_status_var.set("실패")
            messagebox.showerror("업데이트 실패", f"다운로드 오류:\n{e}")
        except OSError as e:
            self.update_status_var.set("실패")
            messagebox.showerror("업데이트 실패", f"파일 저장 오류:\n{e}")

    def _update_status(self):
        if self.server.running:
            self.status_var.set("서버 상태: 실행 중 ●")
            self.btn_start.state(["disabled"])
        else:
            self.status_var.set("서버 상태: 꺼짐 ○")
            self.btn_start.state(["!disabled"])
        self.after(2000, self._update_status)

    def _build_client_tab(self, notebook):
        frame = ttk.Frame(notebook, padding=16)
        notebook.add(frame, text="  클라 (접속)  ")

        ttk.Label(frame, text="호스트 파일 관리", font=("맑은 고딕", 12, "bold")).pack(
            anchor="w", pady=(0, 8)
        )

        ip_frame = ttk.LabelFrame(frame, text="서버 호스트 변경", padding=10)
        ip_frame.pack(fill="x", pady=(0, 8))

        ip_row = ttk.Frame(ip_frame)
        ip_row.pack(fill="x")

        ttk.Label(ip_row, text="서버 IP:").pack(side="left")
        current_ip = HostsManager.read_current_ip(self.domains)
        self.ip_var = tk.StringVar(value=current_ip)
        ttk.Entry(ip_row, textvariable=self.ip_var, width=22).pack(
            side="left", padx=(6, 8)
        )
        ttk.Button(ip_row, text="IP 적용", command=self._on_apply_ip, width=10).pack(
            side="left"
        )

        domain_frame = ttk.LabelFrame(frame, text="매핑 도메인 목록 (편집 가능)", padding=8)
        domain_frame.pack(fill="both", expand=True, pady=(0, 8))

        list_container = ttk.Frame(domain_frame)
        list_container.pack(fill="both", expand=True)

        scrollbar = ttk.Scrollbar(list_container, orient="vertical")
        scrollbar.pack(side="right", fill="y")

        self.domain_listbox = tk.Listbox(
            list_container,
            height=6,
            font=("Consolas", 10),
            yscrollcommand=scrollbar.set,
        )
        self.domain_listbox.pack(fill="both", expand=True)
        scrollbar.config(command=self.domain_listbox.yview)

        for d in self.domains:
            self.domain_listbox.insert(tk.END, d)

        domain_btn_frame = ttk.Frame(domain_frame)
        domain_btn_frame.pack(fill="x", pady=(6, 0))

        ttk.Button(
            domain_btn_frame, text="추가", command=self._on_add_domain, width=8
        ).pack(side="left", padx=(0, 4))
        ttk.Button(
            domain_btn_frame, text="삭제", command=self._on_remove_domain, width=8
        ).pack(side="left", padx=(0, 4))
        ttk.Button(
            domain_btn_frame, text="기본값 복원", command=self._on_reset_domains, width=12
        ).pack(side="left")

        bottom_frame = ttk.Frame(frame)
        bottom_frame.pack(fill="x")

        ttk.Button(
            bottom_frame, text="호스트 파일 열기", command=self._on_open_hosts
        ).pack(side="left")

    def _sync_domains(self):
        self.domains = list(self.domain_listbox.get(0, tk.END))
        self.cfg["domains"] = self.domains
        save_config(self.base_dir, self.cfg)

    def _on_add_domain(self):
        dlg = tk.Toplevel(self)
        dlg.title("도메인 추가")
        dlg.geometry("340x100")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()

        ttk.Label(dlg, text="도메인 주소:").pack(anchor="w", padx=12, pady=(12, 4))
        var = tk.StringVar()
        entry = ttk.Entry(dlg, textvariable=var, width=40)
        entry.pack(padx=12)
        entry.focus_set()

        def confirm(event=None):
            val = var.get().strip()
            if val:
                self.domain_listbox.insert(tk.END, val)
                self._sync_domains()
            dlg.destroy()

        entry.bind("<Return>", confirm)
        ttk.Button(dlg, text="추가", command=confirm).pack(pady=8)

    def _on_remove_domain(self):
        sel = self.domain_listbox.curselection()
        if not sel:
            messagebox.showinfo("알림", "삭제할 도메인을 선택하세요.")
            return
        self.domain_listbox.delete(sel[0])
        self._sync_domains()

    def _on_reset_domains(self):
        self.domain_listbox.delete(0, tk.END)
        for d in DEFAULT_DOMAINS:
            self.domain_listbox.insert(tk.END, d)
        self._sync_domains()

    def _on_apply_ip(self):
        ip = self.ip_var.get().strip()
        if not ip:
            messagebox.showwarning("입력 오류", "IP 주소를 입력하세요.")
            return
        self._sync_domains()
        if not self.domains:
            messagebox.showwarning("입력 오류", "도메인 목록이 비어 있습니다.")
            return
        try:
            HostsManager.apply_ip(ip, self.domains)
            messagebox.showinfo(
                "완료",
                "호스트 파일이 업데이트되었습니다.\n\n"
                + "\n".join(f"{ip}  {d}" for d in self.domains),
            )
        except PermissionError:
            messagebox.showerror(
                "권한 오류",
                "호스트 파일 수정에 관리자 권한이 필요합니다.\n"
                "런처를 관리자 권한으로 실행해 주세요.",
            )
        except OSError as e:
            messagebox.showerror("오류", str(e))

    def _on_open_hosts(self):
        HostsManager.open_hosts_file()

    def _on_launcher_update(self):
        self.launcher_update_button.state(["disabled"])
        self.launcher_update_button.config(text="업데이트 확인 중…")
        def worker():
            try:
                latest, url = check_for_update(strict=True)
                error = None
            except Exception as e:
                latest, url, error = None, None, str(e)
            self.after(0, lambda: self._finish_launcher_update(latest, url, error))
        threading.Thread(target=worker, daemon=True).start()

    def _finish_launcher_update(self, latest, url, error):
        self.launcher_update_button.state(["!disabled"])
        self.launcher_update_button.config(text="런처 업데이트")
        if error:
            messagebox.showerror("업데이트 확인 실패", error)
        elif not latest:
            messagebox.showinfo("런처 업데이트", f"현재 v{APP_VERSION}이 최신 버전입니다.")
        elif not url:
            messagebox.showinfo("런처 업데이트", f"v{latest}의 다운로드 파일이 아직 등록되지 않았습니다.")
        elif messagebox.askyesno("런처 업데이트", f"v{APP_VERSION} → v{latest}\n새 버전을 내려받아 실행할까요?"):
            self.launcher_update_button.state(["disabled"])
            self.launcher_update_button.config(text="다운로드 중…")
            def worker():
                ok, error = do_self_update(url, latest)
                self.after(0, lambda: self._finish_launcher_download(ok, error))
            threading.Thread(target=worker, daemon=True).start()

    def _finish_launcher_download(self, ok, error):
        if ok:
            self.destroy()
        else:
            self.launcher_update_button.state(["!disabled"])
            self.launcher_update_button.config(text="런처 업데이트")
            messagebox.showerror("업데이트 실패", error)

    def _on_patch_notes(self):
        from patch_notes import FEATURE_NOTES
        window = tk.Toplevel(self)
        window.title(f"기능 추가 패치노트 — v{APP_VERSION}")
        window.geometry("620x520")
        window.minsize(460, 360)
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="기능 추가 내역", font=("맑은 고딕", 13, "bold")).pack(anchor="w")
        ttk.Label(frame, text="현재 수정본에 포함된 기능입니다.").pack(anchor="w", pady=(4, 12))
        body = ttk.Frame(frame)
        body.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(body)
        scrollbar.pack(side="right", fill="y")
        text = tk.Text(body, wrap="word", font=("맑은 고딕", 10), padx=10, pady=10,
                       yscrollcommand=scrollbar.set)
        text.pack(fill="both", expand=True)
        scrollbar.config(command=text.yview)
        text.insert("1.0", FEATURE_NOTES)
        text.config(state="disabled")
        ttk.Button(frame, text="닫기", command=window.destroy).pack(anchor="e", pady=(12, 0))

    def _on_close(self):
        self.destroy()

    def _on_launch_game(self):
        try:
            mode = self.game_mode_var.get()
            self.cfg['game_dir'] = self.gamedir_var.get().strip()
            self.cfg['original_windowed'] = self.windowed_var.get()
            self.cfg.setdefault('display',{}).update(
                windowed=self.windowed_var.get(),maintas=self.maintas_var.get(),
                integer_scaling=self.integer_var.get(),renderer=self.renderer_var.get())
            config = dict(self.cfg, game_dir=self.cfg.get("game_dir", DEFAULT_GAME_DIR))
            exe = resolve_game(self.base_dir, config, mode)
            self.cfg["game_mode"] = mode
            save_config(self.base_dir, self.cfg)
            from replay_runtime import start_session
            session = start_session(self.base_dir, config, '800x600' if mode=='원본' else mode)
            self.replay_status_var.set('경기 기록 중: 경기 종료 후 설정한 개수만큼 자동 보관합니다.')
            self._watch_replay_session(session)
        except (OSError, ValueError) as e:
            messagebox.showerror("실행 오류", str(e))

    def _build_replay_tab(self, notebook):
        from replay_store import ReplayStore
        count = self.cfg.get('replay_keep_matches', 20)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 1000:
            count = 20
        self.cfg['replay_keep_matches'] = count
        self.replay_store = ReplayStore(Path(self.base_dir) / "Replays", count)
        frame = ttk.Frame(notebook, padding=12)
        notebook.add(frame, text=" 리플레이 ")
        ttk.Label(frame, text="리플레이 자동 저장 · 자유 카메라 관전", font=("맑은 고딕", 11, "bold")).pack(anchor="w")
        ttk.Label(frame, text="전체 전장 관전 · 유닛·건물 클릭으로 정보와 생산 항목 확인\n1: 기본 / 2: 2배속 / 4: 4배속 / I: 자원 현황 표시·숨김\n미니맵·가장자리: 카메라 이동 / Esc: 종료", wraplength=440).pack(anchor="w", pady=8)
        retention = ttk.Frame(frame)
        retention.pack(fill='x', pady=(0, 8))
        ttk.Label(retention, text='자동 보관 개수:').pack(side='left')
        self.replay_keep_var = tk.StringVar(value=str(count))
        ttk.Spinbox(retention, from_=1, to=1000, width=6, textvariable=self.replay_keep_var).pack(side='left', padx=6)
        ttk.Button(retention, text='저장', command=self._save_replay_retention).pack(side='left')
        self.replay_checked = set()
        self.replay_tree = ttk.Treeview(frame, columns=("check", "date", "map", "time", "resolution", "storage"), show="headings", height=6)
        for name, label, width in (("check", "선택", 38), ("date", "종료 시각", 100), ("map", "맵", 105), ("time", "경기 시간", 65), ("resolution", "해상도", 80), ("storage", "보관", 65)):
            self.replay_tree.heading(name, text=label)
            self.replay_tree.column(name, width=width)
        self.replay_tree.pack(fill="both", expand=True)
        self.replay_tree.bind('<Double-1>', self._double_click_replay)
        self.replay_tree.bind('<Button-1>', self._check_replay)
        self.replay_tree.bind('<<TreeviewSelect>>', self._show_replay_details)
        self.replay_detail_var = tk.StringVar(value='경기를 클릭하면 참가자 이름과 진영이 표시됩니다.')
        details = ttk.LabelFrame(frame, text='경기 상세 · 참가자')
        details.pack(fill='x', pady=(6,0))
        self.replay_detail_text = tk.Text(details, height=4, width=45, wrap='word', state='disabled', font=('맑은 고딕',9))
        scroll = ttk.Scrollbar(details, command=self.replay_detail_text.yview)
        scroll.pack(side='right',fill='y')
        self.replay_detail_text.configure(yscrollcommand=scroll.set)
        self.replay_detail_text.pack(fill='x',padx=6,pady=4)
        def update_details(*_):
            self.replay_detail_text.configure(state='normal')
            self.replay_detail_text.delete('1.0','end')
            self.replay_detail_text.insert('1.0',self.replay_detail_var.get())
            self.replay_detail_text.configure(state='disabled')
        self.replay_detail_var.trace_add('write',update_details)
        update_details()
        self.replay_loading = ttk.Progressbar(frame, mode='indeterminate')
        self._replay_preparing = False
        speed_row=ttk.Frame(frame);speed_row.pack(fill='x',pady=(6,0))
        ttk.Label(speed_row,text='시작 재생 속도:').pack(side='left')
        self.replay_speed_var=tk.IntVar(value=1)
        for speed in (1,2,4):
            ttk.Radiobutton(speed_row,text=f'{speed}배속',variable=self.replay_speed_var,value=speed).pack(side='left',padx=8)
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=8)
        ttk.Button(row, text="새로고침", command=self._refresh_replays).pack(side="left")
        ttk.Button(row, text="리플레이 불러오기", command=self._open_replay_folder).pack(side="left", padx=6)
        ttk.Button(row, text="영구저장", command=self._keep_replay).pack(side="left")
        ttk.Button(row, text="체크 삭제", command=self._delete_replays).pack(side="left", padx=6)
        ttk.Button(row, text="선택 경기 관전", command=self._play_replay).pack(side="right")
        ttk.Button(frame, text="외부 리플레이 파일 가져오기", command=self._import_replay).pack(anchor="w", pady=(0,6))
        self.replay_status_var = tk.StringVar(value="모든 지원 해상도에서 종료된 경기를 자동 보관합니다.")
        ttk.Label(frame, textvariable=self.replay_status_var, wraplength=440).pack(anchor="w")
        self._refresh_replays()

    def _save_replay_retention(self):
        try:
            count = int(self.replay_keep_var.get())
            if not 1 <= count <= 1000:
                raise ValueError
        except ValueError:
            messagebox.showerror('리플레이 보관 설정', '1~1000 사이의 정수를 입력해 주세요.')
            return
        updated = dict(self.cfg, replay_keep_matches=count)
        try:
            save_config(self.base_dir, updated)
        except OSError as error:
            messagebox.showerror('리플레이 보관 설정', str(error))
            return
        self.cfg.update(updated)
        self.replay_store.keep_matches = count
        self.replay_status_var.set(f'자동 보관 {count}개로 저장했습니다. 다음 게임 실행부터 적용하며, 경기 저장 시 오래된 자동 기록을 정리합니다. 영구저장은 유지합니다.')

    def _refresh_replays(self):
        from datetime import datetime
        import ntpath
        from replay_store import ReplayStore
        unique = {}
        for folder, label in ((self.replay_store.root,'자동'),(self.replay_store.root/'Imported','가져옴'),(self.replay_store.root/'Permanent','영구')):
            store = ReplayStore(folder)
            store.rename_legacy_files()
            for item in store.list_matches():
                unique[item['id']] = dict(item, storage=label)
        items = list(unique.values())
        self.replay_rows = {item["path"]: item for item in sorted(items, key=lambda item: item['finished_at'], reverse=True)}
        self.replay_checked.intersection_update(self.replay_rows)
        self.replay_tree.delete(*self.replay_tree.get_children())
        self.replay_detail_var.set('경기를 클릭하면 참가자 이름과 진영이 표시됩니다.')
        for identity, item in self.replay_rows.items():
            stamp = datetime.fromisoformat(item["finished_at"]).astimezone().strftime("%m/%d %H:%M")
            seconds = int(item.get("duration_seconds", 0))
            map_name = ntpath.splitext(ntpath.basename(item.get("map", "")))[0]
            self.replay_tree.insert("", "end", iid=identity, values=('☑' if identity in self.replay_checked else '☐', stamp, map_name, f"{seconds // 60:02}:{seconds % 60:02}", item.get("resolution", ""), item['storage']))

    def _check_replay(self, event):
        tree = self.replay_tree
        row = tree.identify_row(event.y)
        if row and tree.identify_column(event.x) == '#1':
            if row in self.replay_checked:
                self.replay_checked.remove(row)
            else:
                self.replay_checked.add(row)
            tree.set(row, 'check', '☑' if row in self.replay_checked else '☐')
            tree.selection_set(row)
            return 'break'

    def _show_replay_details(self, event=None):
        from replay_details import read_participants
        import zipfile
        selected = self.replay_tree.selection()
        if not selected or selected[0] not in self.replay_rows:
            return
        try:
            players = read_participants(selected[0])
            self.replay_detail_var.set('\n'.join(f"P{p['slot']}  {p['name']} · {p['faction']}" for p in players) or '참가자 정보가 없습니다.')
        except (OSError, ValueError, EOFError, zipfile.BadZipFile) as error:
            self.replay_detail_var.set(f'참가자 정보 확인 실패: {error}')

    def _delete_replays(self):
        from replay_store import ReplayStore
        if self._replay_preparing:
            messagebox.showinfo('리플레이 삭제', '재생 준비가 끝난 뒤 삭제해 주세요.')
            return
        ids = {self.replay_rows[path]['id'] for path in self.replay_checked if path in self.replay_rows}
        if not ids:
            messagebox.showinfo('리플레이 삭제', '삭제할 경기의 체크박스를 선택해 주세요.')
            return
        targets = []
        for folder in (self.replay_store.root, self.replay_store.root/'Imported', self.replay_store.root/'Permanent'):
            store = ReplayStore(folder)
            targets.extend((store,item['path']) for item in store.list_matches() if item['id'] in ids)
        if not messagebox.askyesno('리플레이 삭제', f'{len(ids)}개 경기의 파일 {len(targets)}개를 삭제하시겠습니까?\n영구저장·가져온 사본도 함께 삭제하며 복구할 수 없습니다.'):
            return
        errors = []
        for store,path in targets:
            try:
                store.delete_match(path)
            except (OSError, ValueError) as error:
                errors.append(str(error))
        self.replay_checked.clear()
        self._refresh_replays()
        self.replay_status_var.set('체크한 리플레이를 삭제했습니다.' if not errors else '일부 파일을 삭제하지 못했습니다.')
        if errors:
            messagebox.showerror('리플레이 삭제', '\n'.join(errors))

    def _open_replay_folder(self):
        try:
            self.replay_store.root.mkdir(parents=True, exist_ok=True)
            os.startfile(str(self.replay_store.root))
        except OSError as error:
            messagebox.showerror("리플레이 폴더", str(error))

    def _keep_replay(self):
        selected = self.replay_tree.selection()
        if not selected:
            messagebox.showinfo("영구저장", "영구저장할 경기를 선택해 주세요.")
            return
        if getattr(self, '_keeping_replay', False):
            return
        self._keeping_replay = True
        source = selected[0]
        self.replay_status_var.set("리플레이를 검증하고 영구저장하고 있습니다.")
        import queue
        results = queue.Queue()
        def work():
            try:
                results.put((self.replay_store.keep_permanently(source), None))
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                results.put((None, str(error)))
        def done():
            try:
                target, error = results.get_nowait()
            except queue.Empty:
                self.after(100, done)
                return
            self._keeping_replay = False
            if error:
                messagebox.showerror("영구저장", error)
            else:
                self._refresh_replays()
                self.replay_tree.selection_set(str(target))
                self.replay_tree.see(str(target))
                self.replay_status_var.set("영구저장 완료. 이 경기는 자동 정리에서 삭제되지 않습니다.")
        threading.Thread(target=work, daemon=True).start()
        self.after(100, done)

    def _import_replay(self):
        selected = filedialog.askopenfilename(title="다른 PC의 리플레이 불러오기", filetypes=[("왕건 리플레이", "*.wgr")])
        if not selected:
            return
        self.replay_status_var.set("리플레이 파일과 게임 버전을 확인하고 있습니다.")
        # Large archives are verified off the Tk thread; deliver only via queue.
        import queue
        results = queue.Queue()
        config, base = dict(self.cfg), self.base_dir
        def work():
            try:
                from replay_store import ReplayStore
                from replay_runtime import replay_executable
                source = Path(selected).resolve()
                meta = ReplayStore(source.parent).inspect(source)
                exe, engine = replay_executable(base, config, meta['resolution'])
                from replay_state import validate_state
                target = self.replay_store.import_archive(source, expected_engine=engine,
                    validator=lambda staging: validate_state(exe, staging))
                results.put((target, None))
            except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
                results.put((None, str(error)))
        def done():
            try:
                target, error = results.get_nowait()
            except queue.Empty:
                self.after(100, done)
                return
            if error:
                self.replay_status_var.set("리플레이를 불러오지 못했습니다.")
                messagebox.showerror("리플레이 불러오기", error)
            else:
                self._refresh_replays()
                self.replay_tree.selection_set(str(target))
                self.replay_tree.see(str(target))
                self.replay_status_var.set("불러오기 완료. 선택 경기 관전을 누르세요. 가져온 경기는 별도로 보관합니다.")
        threading.Thread(target=work, daemon=True).start()
        self.after(100, done)

    def _double_click_replay(self, event):
        if self.replay_tree.identify_column(event.x) == '#1':
            return 'break'
        row = self.replay_tree.identify_row(event.y)
        if row:
            self.replay_tree.selection_set(row)
            self._play_replay()

    def _play_replay(self):
        if self._replay_preparing:
            return
        selected = self.replay_tree.selection()
        if not selected:
            messagebox.showinfo('리플레이', '관전할 경기를 선택해 주세요.')
            return
        item = self.replay_rows[selected[0]]
        mode = self.game_mode_var.get()
        if mode == '원본': mode = '800x600'
        config = dict(self.cfg,replay_speed=self.replay_speed_var.get())
        self._replay_preparing = True
        self.replay_loading.pack(fill='x', pady=4)
        self.replay_loading.start(15)
        self.replay_status_var.set('리플레이 로딩: 파일 검증·압축 해제·게임 준비 중…')
        import queue
        results = queue.Queue()
        def work():
            try:
                from replay_runtime import start_session
                results.put((start_session(self.base_dir,config,mode,item['path']),None))
            except Exception as error:
                results.put((None,str(error)))
        def done():
            try:
                session,error=results.get_nowait()
            except queue.Empty:
                self.after(100,done)
                return
            self._replay_preparing=False
            self.replay_loading.stop()
            self.replay_loading.pack_forget()
            if error:
                self.replay_status_var.set('리플레이 실행 실패: '+error)
                messagebox.showerror('리플레이 실행 오류',error)
            else:
                self.replay_status_var.set('리플레이 게임을 시작하고 있습니다.')
                self._watch_replay_session(session)
        threading.Thread(target=work,daemon=True).start()
        self.after(100,done)

    def _watch_replay_session(self, session):
        def check():
            try:
                status = json.loads((session / "status.json").read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.after(1000, check)
                return
            if status["state"] == "failed":
                self.replay_status_var.set("리플레이 오류: " + status.get("message", ""))
            elif status["state"] == "finished":
                self._refresh_replays()
                if status.get("action") == "record":
                    summary = f"경기 기록 완료: {len(status.get('saved', []))}경기 저장."
                    if status.get("warnings"):
                        summary += f" 기록 오류 {len(status['warnings'])}건: " + status['warnings'][-1]
                    self.replay_status_var.set(summary)
                else:
                    self.replay_status_var.set("경기 끝까지 재생·검증 완료." if status.get("verified_end") else "관전을 종료했습니다.")
            else:
                if status.get("saved"):
                    self._refresh_replays()
                self.after(1000, check)
        self.after(1000, check)

    # ── 설정 탭 ──────────────────────────────────────────
    def _build_settings_tab(self, notebook):
        frame = ttk.Frame(notebook, padding=16)
        notebook.add(frame, text="  설정  ")

        ttk.Label(frame, text="게임 창모드 설정", font=("맑은 고딕", 12, "bold")).pack(
            anchor="w", pady=(0, 12)
        )

        # ── 게임 경로 ──
        path_frame = ttk.LabelFrame(frame, text="게임 설치 경로", padding=10)
        path_frame.pack(fill="x", pady=(0, 10))

        self.gamedir_var = tk.StringVar(value=self.winmode.game_dir)
        ttk.Entry(path_frame, textvariable=self.gamedir_var, width=48).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(
            path_frame, text="찾기", command=self._on_browse_game, width=6
        ).pack(side="left")

        # ── 창모드 ──
        mode_frame = ttk.LabelFrame(frame, text="디스플레이 모드", padding=12)
        mode_frame.pack(fill="x", pady=(0, 10))

        settings = self.winmode.read_settings()

        from display_config import migrate_display
        display=migrate_display(self.cfg)
        save_config(self.base_dir,self.cfg)
        self.windowed_var = tk.BooleanVar(value=display.get('windowed',settings["windowed"]))
        ttk.Checkbutton(
            mode_frame, text="창모드로 실행 (Alt+Enter로 토글 가능)",
            variable=self.windowed_var,
        ).pack(anchor="w", pady=(0, 6))

        self.maintas_var = tk.BooleanVar(value=display.get('maintas',True))
        ttk.Checkbutton(
            mode_frame, text="게임 해상도 비율 유지 (해제하면 화면 채우기)",
            variable=self.maintas_var,
        ).pack(anchor="w", pady=(0, 10))
        self.integer_var=tk.BooleanVar(value=display.get('integer_scaling',False))
        ttk.Checkbutton(mode_frame,text="선명한 정수 배율 (찌그러짐 방지·여백 허용)",
                        variable=self.integer_var).pack(anchor='w',pady=(0,6))

        res_row = ttk.Frame(mode_frame)
        res_row.pack(fill="x", pady=(0, 4))

        ttk.Label(res_row, text="출력 크기:").pack(side="left")
        current_res = f"{display.get('width',settings['width'])}x{display.get('height',settings['height'])}"
        self.res_var = tk.StringVar(value=current_res)
        res_combo = ttk.Combobox(
            res_row, textvariable=self.res_var, values=RESOLUTIONS, width=14
        )
        res_combo.pack(side="left", padx=(6, 0))
        renderer_row = ttk.Frame(mode_frame)
        renderer_row.pack(fill="x", pady=(6, 0))
        ttk.Label(renderer_row, text="렌더러:").pack(side="left")
        self.renderer_var = tk.StringVar(value=display.get('renderer',settings["renderer"]))
        ttk.Combobox(renderer_row, textvariable=self.renderer_var,
                     values=("auto", "gdi", "direct3d9", "opengl"), state="readonly", width=14).pack(side="left", padx=6)
        ttk.Label(mode_frame, text="검은 화면이면 gdi를 선택한 뒤 게임을 다시 실행하세요.",
                  foreground="gray").pack(anchor="w", pady=(4, 0))

        # ── 업스케일 셰이더 ──
        shader_frame = ttk.LabelFrame(frame, text="업스케일 셰이더 (고해상도 화질 개선)", padding=12)
        shader_frame.pack(fill="x", pady=(0, 10))

        current_shader = display.get('shader',settings.get("shader", ""))
        shader_label = current_shader
        for label, val in SHADERS:
            if val == current_shader:
                shader_label = label
                break

        self.shader_var = tk.StringVar(value=shader_label)
        shader_labels = [label for label, _ in SHADERS]
        shader_combo = ttk.Combobox(
            shader_frame, textvariable=self.shader_var,
            values=shader_labels, width=30, state="readonly",
        )
        shader_combo.pack(anchor="w", pady=(0, 6))

        ttk.Label(
            shader_frame,
            text="Lanczos = 가장 선명  |  xBR-lv2 = 도트를 곡선으로 보간\n"
                 "게임 내부 800x600 → 설정 해상도로 업스케일합니다.",
            foreground="gray",
        ).pack(anchor="w")

        # ── 적용 ──
        ttk.Button(
            frame, text="설정 적용", command=self._on_apply_winmode, width=14
        ).pack(anchor="w", pady=(4, 0))

        if not self.winmode.available:
            ttk.Label(
                frame,
                text="※ 원본 폴더에 ddraw.ini가 없습니다. 고해상도 실행 시 별도 수정 폴더에 자동 준비합니다.",
                foreground="red",
            ).pack(anchor="w", pady=(8, 0))

    def _on_launch_map_editor(self):
        from map_editor_runtime import prepare_editor
        game = Path(self.gamedir_var.get().strip())
        try:
            status = prepare_editor(game, self.base_dir)
            if '적용 완료' not in status:
                raise ValueError(status)
            external_popen([str(game / 'MapEditor.exe')], cwd=str(game))
        except (OSError, ValueError, zipfile.BadZipFile, KeyError) as exc:
            messagebox.showerror('맵에디터 실행 오류', str(exc))

    def _prepare_map_editor(self, game_dir):
        from map_editor_runtime import prepare_editor
        try:
            status = prepare_editor(game_dir, self.base_dir)
        except (OSError, ValueError, zipfile.BadZipFile, KeyError) as exc:
            status = f"MapEditor 자동 수정 실패: {exc}"
        self.editor_compat_status = status
        try:
            (Path(self.base_dir) / 'mapeditor-compat.log').write_text(status, encoding='utf-8')
        except OSError:
            pass

    def _on_browse_game(self):
        from tkinter import filedialog
        d = filedialog.askdirectory(
            title="태조왕건 설치 폴더 선택",
            initialdir=self.gamedir_var.get(),
        )
        if d:
            self._prepare_map_editor(d)
            self.gamedir_var.set(d)
            self.winmode.game_dir = d
            self.cfg["game_dir"] = d
            save_config(self.base_dir, self.cfg)

    def _on_apply_winmode(self):
        game_dir = self.gamedir_var.get().strip()
        self._prepare_map_editor(game_dir)
        if game_dir != self.winmode.game_dir:
            self.winmode.game_dir = game_dir
            self.cfg["game_dir"] = game_dir
            save_config(self.base_dir, self.cfg)

        res = self.res_var.get().strip()
        try:
            w, h = res.split("x")
            width, height = int(w), int(h)
        except (ValueError, AttributeError):
            messagebox.showwarning("입력 오류", "해상도 형식: 800x600")
            return

        shader_label = self.shader_var.get()
        shader_val = SHADER_VALUES.get(shader_label, shader_label)
        self.cfg['original_windowed'] = self.windowed_var.get()
        self.cfg['display']=dict(profile='fill-v19',windowed=self.windowed_var.get(),width=width,height=height,
                                 shader=shader_val,maintas=self.maintas_var.get(),
                                 integer_scaling=self.integer_var.get(),renderer=self.renderer_var.get())
        save_config(self.base_dir,self.cfg)
        manager=self.winmode
        mode=self.game_mode_var.get()
        if mode != '원본':
            try:
                from replay_runtime import replay_executable
                from display_config import apply_runtime_display
                exe,_=replay_executable(self.base_dir,self.cfg,mode)
                apply_runtime_display(exe.parent,mode,self.cfg)
                messagebox.showinfo('설정','화면 설정을 실제 게임 실행 폴더에 적용했습니다. 게임을 다시 실행하세요.')
            except (OSError,ValueError) as error:
                messagebox.showerror('설정 오류',str(error))
            return
        if self.game_mode_var.get() == '원본' and self.windowed_var.get():
            try:
                manager=WindowModeManager(str(resolve_game(self.base_dir,self.cfg,'원본').parent))
            except (OSError,ValueError) as error:
                messagebox.showerror('설정 오류',str(error));return
        ok, msg = manager.apply_settings(
            self.windowed_var.get(), width, height,
            shader=shader_val, maintas=self.maintas_var.get(),
            renderer=self.renderer_var.get(),
        )
        if ok and mode=='원본' and self.windowed_var.get():
            from display_config import apply_runtime_display
            apply_runtime_display(manager.game_dir,'800x600',self.cfg)
        if ok:
            messagebox.showinfo("설정", msg)
        else:
            messagebox.showerror("오류", msg)


# ═══════════════════════════════════════════════════════
#  엔트리포인트
# ═══════════════════════════════════════════════════════

if __name__ == "__main__":
    if "--replay-worker" in sys.argv:
        from replay_runtime import run_worker
        run_worker(sys.argv[sys.argv.index("--replay-worker") + 1])
    elif "--server" in sys.argv:
        run_server_mode()
    else:
        run_as_admin()

        latest, url = check_for_update()
        if latest and url:
            import tkinter as _tk
            _root = _tk.Tk()
            _root.withdraw()
            do_update = messagebox.askyesno(
                "업데이트 알림",
                f"새 버전이 있습니다!\n\n"
                f"현재: v{APP_VERSION}  →  최신: v{latest}\n\n"
                f"지금 업데이트하시겠습니까?",
            )
            _root.destroy()
            if do_update:
                ok, err = do_self_update(url, latest)
                if ok:
                    sys.exit()
                else:
                    _root2 = _tk.Tk()
                    _root2.withdraw()
                    messagebox.showerror("업데이트 실패", err)
                    _root2.destroy()
        elif latest and not url:
            import tkinter as _tk
            _root = _tk.Tk()
            _root.withdraw()
            messagebox.showinfo(
                "업데이트 알림",
                f"새 버전 v{latest}이 있습니다.\n"
                f"GitHub에서 다운로드해 주세요.\n\n"
                f"https://github.com/japanoxx-afk/wanggun/releases",
            )
            _root.destroy()

        app = App()
        app.mainloop()
