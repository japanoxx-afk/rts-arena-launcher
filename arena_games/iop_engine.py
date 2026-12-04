"""임팩트 오브 파워 엔진 — 임팩트 오브 파워 런처(iop_core, 원본 Python 그대로)를 통합런처 안에서 실행한다.

원본 런처는 Tk 창 하나(Launcher = 탭 여러 개)다. 그 클래스의 메서드를 그대로 가져와 **보이지 않는 창**(Toplevel)에
붙여 만든다. 통합런처 화면의 [게임 실행]은 이 창의 `launch_private_game`(원본 [게임 시작]과 같은 함수)을 부르고,
톱니 메뉴 [IOP 도구]는 이 창을 보여 준다 → 밸런스 편집·프리서버 ON/OFF·멀티 맵 뷰어·맵 에디터·생산 단축키가 원본 그대로.

통합런처에서 다르게 한 것 (원본 파일은 고치지 않고 여기서 덮어씀):
- 런처 자체 업데이트(check_update/do_update): 통합런처 exe 를 바꾸면 안 되므로 막는다 (통합런처 업데이트로 반영).
- 게임 폴더 지정: 통합런처 설정(톱니 메뉴)이 기준.
- 작업 폴더(서버 데이터·진단 로그): exe 옆이 아니라 통합런처 모듈 폴더.
- 창 닫기 = 숨기기 (서버·타이머는 계속 돈다). 통합런처를 닫을 때 정리한다.
- 관리자 작업(hosts 등록·방화벽): 원본은 `런처exe --set-hosts …` 를 관리자 권한으로 다시 띄운다 →
  통합런처 exe 가 같은 인수를 받아 iop_admin.run_admin_action 을 실행한다 (arena.py main).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent / "iop_core"
ADMIN_FLAGS = ("--set-hosts", "--set-hosts-auto", "--radmin-firewall")
REPLACED = ("__init__", "_startup_check", "check_update", "do_update", "choose_game_dir")
_window_class = None


def upstream() -> dict:
    try:
        return json.loads((CORE / "UPSTREAM.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def core():
    """iop_launcher 모듈 (원본). 처음 부를 때 iop_core 를 import 경로에 올린다."""
    if str(CORE) not in sys.path:
        sys.path.insert(0, str(CORE))
    import iop_launcher  # noqa: E402
    return iop_launcher


def run_admin_action(argv: list[str]) -> int:
    """`통합런처exe --set-hosts <IP>` 등 — 원본 런처 main 의 관리자 작업 분기."""
    core()
    from iop_admin import run_admin_action as run
    return int(run(argv) or 0)


def window_class():
    """원본 Launcher 의 메서드를 가진 Toplevel 클래스 (tk.Tk 대신 통합런처 창의 자식)."""
    global _window_class
    if _window_class is not None:
        return _window_class
    import tkinter as tk
    from tkinter import messagebox
    L = core()
    methods = {k: v for k, v in vars(L.Launcher).items() if k not in REPLACED and not k.startswith("__")}

    tabs = tuple(t for t in (getattr(L, "ReplayTab", None), L.MapViewerTab, L.HotkeyTab, L.ServerTab) if t)

    class IopWindow(*tabs, tk.Toplevel):
        def __init__(self, master, base_dir, game_dir=None):
            tk.Toplevel.__init__(self, master)
            self.withdraw()
            self._home = Path(base_dir)
            self._home.mkdir(parents=True, exist_ok=True)
            L.EXE_DIR = str(self._home)                       # 옛 설정 찾기·'exe 옆 게임' 판단을 모듈 폴더 기준으로
            self.title("임팩트 오브 파워 도구 — 밸런스 · 서버 · 맵 · 단축키")
            self.geometry(f"{min(1440, self.winfo_screenwidth() - 80)}x{min(900, self.winfo_screenheight() - 100)}")
            self.cfg = L.load_cfg()
            if hasattr(self, "_migrate_hotkeys"):                # v0.042: 권장 단축키 한 번 적용
                self._migrate_hotkeys()
            self.launcher_version = L.VERSION
            self.all_rows, self.rows_meta = [], {}
            self.sort_col, self.sort_desc = None, False
            self.game_dir = str(game_dir) if game_dir and L.is_game_dir(str(game_dir)) else ""
            self._sync_iob()
            self._build()
            self._refresh_gamedir_label()
            self.protocol("WM_DELETE_WINDOW", self.withdraw)     # 닫기 = 숨기기
            if self.game_dir:
                self.after(300, self._check_local_sync)          # 원본 시작 때 하던 화염병 수정·A 서버 파일 비교
                if hasattr(self, "finalize_recordings"):         # 지난번에 마무리 못 한 경기 기록 → 리플레이 파일
                    self.after(600, self.finalize_recordings)

        @staticmethod
        def _launcher_home():
            return IopWindow._home_dir

        def check_update(self):
            messagebox.showinfo("업데이트", "임팩트 오브 파워 런처 기능은 통합런처에 들어 있습니다.\n"
                                "새 버전은 '통합런처 업데이트'로 받습니다.", parent=self)

        do_update = check_update

        def choose_game_dir(self):
            messagebox.showinfo("게임 폴더", "게임 폴더는 통합런처의 톱니(⚙) 메뉴 → '설치 경로 변경'에서 바꿉니다.",
                                parent=self)

        # ── 통합런처가 부르는 것 ──
        def set_game_dir(self, path):
            path = str(path) if path else ""
            if path == self.game_dir or (path and not L.is_game_dir(path)):
                return
            self.game_dir = path
            self.cfg["game_dir"] = path
            L.save_cfg(self.cfg)
            self._sync_iob()
            self._refresh_gamedir_label()
            if self.all_rows:
                self.load_balance()
            if hasattr(self, "map_tree"):
                self._refresh_maps()

        def play(self, mode, aspect, resolution):
            """통합런처 [게임 실행] = 원본 [게임 시작] (화염병 수정·단축키·고지대 시야·서버 주소·파일 비교 → 실행)."""
            self.mode_var.set(mode)
            self.aspect_var.set(aspect)
            self._aspect_changed(keep_current=True)
            self.resolution_var.set(resolution)
            self.launch_private_game()

        def game_state(self):
            """None = 준비 중이거나 게임 실행 중, 숫자 = 끝남(또는 시작하지 못함)."""
            if self._launch_pending:
                return None
            proc = self._game_process
            return 0 if proc is None else proc.poll()

        def replay_state(self):
            """리플레이 재생: None = 재생 중, 숫자 = 끝남(또는 시작하지 못함)."""
            proc = getattr(self, "_replay_process", None)
            return 0 if proc is None else proc.poll()

        def busy(self):
            return self.game_state() is None or self.replay_state() is None

        def show(self):
            self.deiconify()
            self.lift()
            self.focus_force()

        def shutdown(self):
            try:
                self._save_network()
            except Exception:  # noqa: BLE001
                pass
            if self._game_timer:
                self._game_timer.stop()
            self.server.stop()
            editor = getattr(self, "_web_editor", None)
            if editor is not None and hasattr(editor, "stop"):
                try:
                    editor.stop()
                except Exception:  # noqa: BLE001
                    pass

    _lenient_compare()
    _virtual_hosts()
    _mouse_fix()
    _no_powershell()
    for name, fn in methods.items():
        if name not in vars(IopWindow):
            setattr(IopWindow, name, fn)
    _window_class = IopWindow
    return IopWindow


# 원본 v0.042 가 iop.exe 에 넣던 추가 hook 4곳 (파일 위치: v0.042 가 쓴 바이트 → 원래 바이트).
# v0.042 의 '집결지 채집' 코드는 경기 시작 직후 접근 위반으로 게임을 죽인다 (.iopr+0x872 obj_info: 건물 객체의 구조가
# 달라 [객체+4] 를 가상 기반 표로 읽으면 안 됨 — 2026-12-02 덤프 4개로 확인). 그래서 복사본을 v0.041 로 되돌렸는데,
# v0.041 코드는 이 4곳을 모른다: 통합런처 v1.0.14·v1.0.15 가 패치한 exe 에 그대로 남으면 엉뚱한 코드로 뛴다.
V042_ONLY_HOOKS = {
    0x0247D0: (bytes.fromhex("e962f835009090"), bytes.fromhex("568b3500835000")),
    0x0495C0: (bytes.fromhex("e977aa33009090909090"), bytes.fromhex("53558be98b850dfbffff")),
    0x049B30: (bytes.fromhex("e90ca5330090909090"), bytes.fromhex("538bd98b830dfbffff")),
    0x049CD0: (bytes.fromhex("e971a3330090909090"), bytes.fromhex("538bd98b830dfbffff")),
}


def undo_newer_hooks(game_dir) -> int:
    """iop.exe 와 재생용 사본에 남은 v0.042 전용 hook 을 원래 바이트로 되돌린다. 되돌린 곳 수."""
    core()
    try:
        import iop_replay_patch
    except ImportError:
        return 0
    if any(o in getattr(iop_replay_patch, "ORIGINAL", {}) for o in V042_ONLY_HOOKS):
        return 0                                   # 복사본이 그 hook 을 아는 버전이면 손대지 않는다
    done = 0
    for name in ("iop.exe", getattr(iop_replay_patch, "PLAY_EXE", "iop_replay.exe")):
        path = Path(game_dir) / name
        try:
            data = bytearray(path.read_bytes())
        except OSError:
            continue
        hits = [o for o, (patched, _) in V042_ONLY_HOOKS.items() if bytes(data[o:o + len(patched)]) == patched]
        if not hits:
            continue
        for o in hits:
            original = V042_ONLY_HOOKS[o][1]
            data[o:o + len(original)] = original
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(bytes(data))
        os.replace(tmp, path)
        done += len(hits)
    return done


NAS_SERVERS = set()        # arena.json games.iop.server_ip (iop.py 가 채운다): 방장 PC 가 아닌 공용 서버


def _lenient_compare():
    """공용 NAS 서버에는 '방장 PC 의 게임 폴더'가 없다. 서버가 '비교 안 함'(arena_nas, 파일 목록 없음)이라고 답하면
    원본의 A·B 파일 비교를 건너뛴다 (다른 서버 — 원본 런처의 서버 ON — 는 예전처럼 비교한다)."""
    core()
    import iop_sync
    if getattr(iop_sync.compare, "_arena", False):
        return
    original = iop_sync.compare

    def compare(local, remote):
        if isinstance(remote, dict) and remote.get("arena_nas") and remote.get("protocol") == 1 and not remote.get("files"):
            return sum(1 for name in local["files"] if not name.startswith("feature/"))
        return original(local, remote)
    compare._arena = True
    iop_sync.compare = compare
    fetch = iop_sync.fetch_manifest

    def fetch_manifest(ip, port=iop_sync.SYNC_PORT):
        """공용 서버(NAS_SERVERS)는 파일 목록 포트(6306)가 막혀 있어도 로비만 열려 있으면 접속한다."""
        try:
            return fetch(ip, port)
        except (OSError, ValueError):
            if str(ip) not in NAS_SERVERS:
                raise
            return {"protocol": 1, "files": {}, "arena_nas": True}
    iop_sync.fetch_manifest = fetch_manifest


VIRTUAL_HOSTS = {"ip": None}   # 'iop.server' 가 가리키는 주소 — hosts 파일 대신 여기에만 둔다


def _virtual_hosts():
    """hosts 파일을 고치지 않는다.

    원본은 게임 시작 때 hosts 에 `<서버 IP> iop.server` 를 적고(관리자 작업 --set-hosts-auto) 다시 읽어 확인한 뒤에야
    게임을 띄운다. 그런데 게임 자체는 hosts 를 보지 않는다 — 실행 파일에 넣은 숫자 IP 로 접속한다
    (iop_network.prepare_private_exe). 즉 hosts 의 iop.server 는 런처가 '지난번 서버'를 기억하는 용도뿐이다.
    그래서 원본이 주소를 풀 때(resolve_server) 그 IP 를 여기에 기억하고, hosts_mapping()·iop.server 풀이가 그 값을
    돌려주게 한다 → 원본의 확인은 통과하고 hosts 는 건드리지 않는다. 기억한 값이 없으면(IOP 도구에서 iop.server 만
    정해 둔 경우) 원래대로 hosts 를 읽는다. IOP 도구의 [hosts 등록] 버튼(사용자가 직접 누름)은 그대로 둔다."""
    core()
    import iop_network
    import iop_server_tab
    if getattr(iop_server_tab.hosts_mapping, "_arena", False):
        return
    real_mapping, real_resolve = iop_network.hosts_mapping, iop_network.resolve_server
    name = iop_network.SERVER_NAME

    def hosts_mapping():
        return VIRTUAL_HOSTS["ip"] or real_mapping()

    def resolve_server(address):
        by_name = str(address).strip().lower() == name
        if by_name and VIRTUAL_HOSTS["ip"]:
            return VIRTUAL_HOSTS["ip"]
        ip = real_resolve(address)
        if not by_name:
            VIRTUAL_HOSTS["ip"] = ip
        return ip
    hosts_mapping._arena = True
    iop_server_tab.hosts_mapping, iop_server_tab.resolve_server = hosts_mapping, resolve_server


POWERSHELL_DIAGNOSTICS = False   # arena.json games.iop.powershell_diagnostics (iop.py 가 채운다)


def _no_powershell():
    """원본은 게임을 띄울 때마다 숨긴 PowerShell 을 5번쯤(그래픽 카드·모니터·프로세스·모듈 목록·Windows 이벤트 기록),
    게임 중에는 30초마다 한 번씩 띄워 진단 기록에 넣는다 (iop_diagnostics.snapshot·launch). 서명 없는 프로그램이 숨긴
    PowerShell 로 프로세스·이벤트를 읽는 것은 백신이 정보 수집으로 의심하는 동작이다 → 통합런처에서는 띄우지 않는다
    (파일 해시·설정·종료 코드·덤프 등 나머지 진단은 그대로). 내려받기가 안 될 때 PowerShell 로 다시 받는 것(iop_http)도 하지 않는다.
    문제를 살필 때만 arena.json games.iop.powershell_diagnostics: true 로 켠다."""
    core()
    import iop_diagnostics
    import iop_http
    if getattr(iop_diagnostics.powershell, "_arena", False):
        return
    real, real_fetch = iop_diagnostics.powershell, iop_http.powershell_fetch

    def powershell(script):
        if POWERSHELL_DIAGNOSTICS:
            return real(script)
        return {"exit_code": 0, "output": "", "error": "통합런처: PowerShell 진단을 하지 않음"}

    def powershell_fetch(url, timeout=30, runner=None):
        if POWERSHELL_DIAGNOSTICS:
            return real_fetch(url, timeout) if runner is None else real_fetch(url, timeout, runner)
        raise OSError("통합런처는 PowerShell 로 다시 받지 않습니다")
    powershell._arena = True
    iop_diagnostics.powershell = powershell
    iop_http.powershell_fetch = powershell_fetch


MOUSE_FIX = True           # arena.json games.iop.mouse_fix (iop.py 가 채운다). False 면 넣지 않는다


def _mouse_fix():
    """게임(·리플레이 재생)을 띄우는 원본 `iop_diagnostics.launch` 를 감싸, 띄우기 바로 전에 마우스 잠금 누수를 고친
    실행 파일로 바꾸고 끝나면 되돌린다 (arena_games/iop_mousefix — 게임 안 메뉴를 열면 화면·마우스가 굳던 문제).
    원본의 실행 파일 검사·A·B 비교·프리베리안 패치는 모두 이보다 먼저 원래 파일로 끝난다."""
    core()
    import iop_diagnostics
    if getattr(iop_diagnostics.launch, "_arena", False):
        return
    original = iop_diagnostics.launch
    from . import iop_mousefix

    def launch(exe, game_dir, on_report=None, on_exit=None):
        done = 0
        if MOUSE_FIX:
            try:
                done = iop_mousefix.apply(exe)
                iop_diagnostics.event("arena_mouse_fix", executable=str(exe), changed=done)
            except Exception:  # noqa: BLE001 — 고치지 못해도 게임은 띄운다
                done = 0

        def after():
            try:
                iop_mousefix.restore(exe)
            finally:
                if on_exit:
                    on_exit()
        try:
            return original(exe, game_dir, on_report=on_report, on_exit=after)
        except BaseException:
            iop_mousefix.restore(exe)
            raise
    launch._arena = True
    iop_diagnostics.launch = launch

    # 고친 실행 파일이 남아 있어도(게임 실행 중 · 런처가 먼저 꺼짐) 원본의 실행 파일 검사·A·B 비교가 원래 파일로 보게 한다.
    # 원본의 모든 정규화 경로(iop_assets · iop_sync · iop_network · iop_hotkeys)가 이 함수를 쓸 때마다 불러온다.
    import iop_stability
    base = iop_stability.normalize

    def normalize(data):
        return base(iop_mousefix.patched(data, False) if iop_mousefix.state(data) == "fixed" else data)
    normalize._arena = True
    iop_stability.normalize = normalize


def create(master, base_dir, game_dir=None):
    cls = window_class()
    cls._home_dir = Path(base_dir)
    return cls(master, base_dir, game_dir)
