"""RTS-Arena Launcher — 여러 RTS 게임 런처를 하나로 묶은 통합런처.

구조
  arena.py          화면 (배틀넷 스타일: 상단 게임 바 → 게임별 실행 화면)
  arena_ui.py       다크 테마 위젯/다이얼로그
  arena_core/       설정·다운로드(NAS)·압축 해제·카탈로그/자체 업데이트
  arena_games/      게임 모듈 (라크무, 준비 중인 게임들)
"""
import ctypes
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
import webbrowser
from pathlib import Path
from tkinter import ttk

from arena_core import ARENA_NAME, ARENA_VERSION, DISCORD_URL, YOUTUBE_URL
from arena_core import chat as chatmod
from arena_core import portmap, presence, reporter, tray, updater
from arena_core.installer import extract, find_dir_with, game_target
from arena_core.net import Cancelled, download
from arena_core.paths import app_data_dir, asset, default_install_root
from arena_core.settings import Settings
from arena_games import MODULES, NotReady
from arena_ui import (C, Dialog, FlatButton, ProgressWindow, Tooltip, alert, ask_folder, ask_text, choose,
                      confirm, font)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True                      # 윈도우가 아니면 검사하지 않음


def relaunch_as_admin():
    """hosts 수정·게임 패치에 관리자 권한이 필요 (exe는 매니페스트로 자동 요청)."""
    if os.name != "nt" or is_admin() or getattr(sys, "frozen", False):
        return
    params = " ".join(f'"{a}"' for a in [os.path.abspath(__file__), *sys.argv[1:]])
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
    sys.exit(0)


def open_folder(path):
    if os.name == "nt":
        os.startfile(str(path))          # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])


UPDATE_POLL_MS = 30 * 60 * 1000          # 켜 둔 동안 통합런처 새 버전을 다시 보는 간격


def choice_entries(item) -> tuple:
    """톱니 메뉴의 선택 항목 → (지금 고른 칸 번호, [(칸 번호, 글, 값)]).
    라디오 단추는 칸 번호(정수)로만 묶는다 — 값이 글자("chungmugong")인 선택도 있어, 값을 Tk 정수 변수에 넣으면
    고를 때 'expected floating-point number' 로 멈춘다 (리포트 20261224-203426-8e1efe, 조선의반격 대전 서버)."""
    entries = [(i, label, value) for i, (value, label) in enumerate(item["choices"])]
    selected = next((i for i, _, value in entries if value == item["value"]), -1)
    return selected, entries


class ArenaApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{ARENA_NAME}  v{ARENA_VERSION}")
        self.configure(bg=C["bg"])
        # 고DPI 모니터에서 창 크기 보정 (글꼴은 tk가 자동 보정)
        self.k = max(1.0, self.winfo_fpixels("1i") / 96.0)
        self.geometry(f"{self.px(1180)}x{self.px(740)}")
        self.minsize(self.px(1040), self.px(660))
        try:
            self.iconbitmap(str(asset("app.ico")))
        except tk.TclError:
            pass

        self.settings = Settings()
        self.catalog, _ = updater.load_catalog(online=False)
        self.modules = [cls(self.settings, lambda: self.catalog) for cls in MODULES]
        order = self.settings.get("game_order") or []          # 사용자가 드래그로 정한 순서
        rank = {gid: i for i, gid in enumerate(order)}
        self.modules.sort(key=lambda m: rank.get(m.id, len(rank) + MODULES.index(type(m))))
        self.images = {}
        self.events = queue.Queue()
        self.task_window = None                         # 진행 창 (설치 등)
        self.busy = False
        self.cancel_flag = False
        self.running = {}                 # game_id -> Popen (게임 실행 중)
        self.last_error = None            # 최근 오류 (문제 보내기에 자동으로 붙음)

        self._style()
        self._build_shell()
        for m in self.modules:          # 게임별 백그라운드 기능(리플레이 기록·업로드·알림 등) 시작
            try:
                m.attach(self)
            except Exception:
                pass
        sel = self.settings.get("selected", "rhakmu")
        self.select(next((m for m in self.modules if m.id == sel and m.available), self.modules[0]))
        self.after(100, self._pump)
        self.after(300, self._startup_checks)
        self._update_offered = self._update_ballooned = None
        self.after(UPDATE_POLL_MS, self._poll_arena_update)
        # 실시간 접속자 (통합런처 사용자 수 + 게임별 프리서버 접속자): 전적 사이트에 30초마다 알리고 받음
        self.presence = presence.Presence(self._presence_url, reporter.upload_token,
                                          presence.install_id(self.settings),
                                          lambda: (self.current.id, list(self.running)),
                                          nick_fn=lambda: chatmod.nickname(self.settings))
        self.presence.start()
        # 배틀넷 서버 도메인(games.<id>.server_host)을 미리 풀어 둔다 (게임 실행 때 기다리지 않게)
        threading.Thread(target=lambda: [m.server_ip() for m in self.modules], name="resolve-servers",
                         daemon=True).start()
        # 채팅 (상단 '접속 중' 을 누르면 열림): 닉네임은 무작위, 배틀넷 접속·방 생성 알림도 여기에 나온다
        self.chat = chatmod.Chat(self._chat_url, presence.install_id(self.settings),
                                 lambda: chatmod.nickname(self.settings))
        self.chat.start()
        self.chat_window = None
        # 트레이 아이콘: 창을 닫을 때 트레이로 남길 수 있다 (설정 close_action: 없음=묻기 / tray / exit)
        self.tray = tray.Tray(asset("app.ico"), ARENA_NAME, self.show_from_tray, self._tray_menu,
                              lambda fn: self.events.put(("call", fn)), on_balloon=self.open_chat)
        self.tray.start()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(1500, self._refresh_online)

    # ── 기본 골격 ─────────────────────────────────────────
    def px(self, v):
        return int(v * self.k)

    def img(self, name):
        if name not in self.images:
            try:
                self.images[name] = tk.PhotoImage(file=str(asset(name)))
            except tk.TclError:
                self.images[name] = None
        return self.images[name]

    def hero_img(self, base):
        """<base>_100/125/150/200.png 중 현재 화면 배율에 가장 가까운 것."""
        pct = min((100, 125, 150, 200), key=lambda p: abs(p - self.k * 100))
        return self.img(f"{base}_{pct}.png") or self.img(f"{base}_100.png")

    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("Arena.Horizontal.TProgressbar", troughcolor=C["card"], background=C["blue"],
                    bordercolor=C["card"], lightcolor=C["blue"], darkcolor=C["blue"], thickness=6)
        s.configure("Arena.Vertical.TScrollbar", troughcolor=C["card"], background=C["card_hi"],
                    bordercolor=C["card"], arrowcolor=C["muted"], lightcolor=C["card_hi"],
                    darkcolor=C["card_hi"], gripcount=0)
        s.layout("Arena.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        s.map("Arena.Vertical.TScrollbar", background=[("active", C["line"])])
        s.configure("Arena.TCombobox", fieldbackground=C["card"], background=C["card_hi"], foreground=C["text"],
                    arrowcolor=C["muted"], bordercolor=C["line"], lightcolor=C["card"], darkcolor=C["card"])
        s.map("Arena.TCombobox", fieldbackground=[("readonly", C["card"])], foreground=[("readonly", C["text"])],
              selectbackground=[("readonly", C["card"])], selectforeground=[("readonly", C["text"])])
        self.option_add("*TCombobox*Listbox.background", C["card"])
        self.option_add("*TCombobox*Listbox.foreground", C["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", C["blue"])
        s.configure("Arena.Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                    bordercolor=C["card"], lightcolor=C["card"], darkcolor=C["card"],
                    rowheight=self.px(30), font=font(10))
        s.map("Arena.Treeview", background=[("selected", C["blue_dn"])], foreground=[("selected", "#ffffff")])
        s.configure("Arena.Treeview.Heading", background=C["panel"], foreground=C["muted"], relief="flat",
                    bordercolor=C["panel"], lightcolor=C["panel"], darkcolor=C["panel"], font=font(9, "bold"))
        s.map("Arena.Treeview.Heading", background=[("active", C["panel"])])

    def _build_shell(self):
        # 상단 바: 로고 / 커뮤니티 아이콘
        top = tk.Frame(self, bg=C["top"], height=self.px(58))
        top.pack(fill="x")
        top.pack_propagate(False)
        tk.Label(top, image=self.img("arena_logo.png"), bg=C["top"]).pack(side="left", padx=(20, 8))
        tk.Label(top, text=f"v{ARENA_VERSION}", bg=C["top"], fg=C["dim"], font=font(9)).pack(side="left")
        for icon, url, tip in (("youtube.png", YOUTUBE_URL, "유튜브 채널"),
                               ("discord.png", DISCORD_URL, "디스코드 커뮤니티")):
            b = FlatButton(top, image=self.img(icon), variant="ghost", padx=10, pady=8,
                           command=lambda u=url: webbrowser.open(u))
            b.pack(side="right", padx=(0, 6) if icon == "youtube.png" else (0, 2))
            Tooltip(b, tip)
        tk.Frame(top, bg=C["line"], width=1).pack(side="right", fill="y", pady=16, padx=8)
        # 통합런처 자체 업데이트 (수동). 새 버전이 발견되면 금색으로 바뀐다.
        self.arena_update_btn = FlatButton(top, text="⟳  통합런처 업데이트", variant="ghost", size=9,
                                           weight="normal", padx=12, pady=6,
                                           command=self.on_check_arena_update)
        self.arena_update_btn.pack(side="right")
        self.online_lbl = tk.Label(top, text="", bg=C["top"], fg=C["green"], font=font(9, "bold"), cursor="hand2")
        self.online_lbl.bind("<ButtonRelease-1>", lambda e: self.open_chat())
        Tooltip(self.online_lbl, "지금 통합런처를 켜 둔 사람 수 — 누르면 채팅 창이 열립니다")
        gear = FlatButton(top, text="⚙", variant="ghost", size=11, weight="normal", padx=10, pady=5,
                          command=lambda: self._app_menu(gear))
        gear.pack(side="right", padx=(0, 4))
        Tooltip(gear, "통합런처 설정 (닫을 때 동작 · 채팅 알림 · 닉네임)")
        b = FlatButton(top, text="⚠  문제 보내기", variant="ghost", size=9, weight="normal", padx=12, pady=6,
                       command=lambda: self.open_report())
        b.pack(side="right")
        self.online_lbl.pack(side="right", padx=(0, 10))
        Tooltip(b, "에러리포트를 서버로 보내 문제 분석을 요청합니다")
        Tooltip(self.arena_update_btn, "RTS-Arena 런처 새 버전 확인 (새 게임 추가 등)")

        # 게임 바 (배틀넷 즐겨찾기 줄)
        strip = tk.Frame(self, bg=C["strip"], height=self.px(84))
        strip.pack(fill="x", padx=10, pady=(8, 0))
        strip.pack_propagate(False)
        tk.Label(strip, text="게임", bg=C["strip"], fg=C["muted"], font=font(10, "bold")).pack(side="left", padx=(20, 14))
        self.tiles = {}                 # game_id -> 선택 표시 줄
        self.tile_badges = {}           # game_id -> 프리서버 접속자 표시 (아이콘 오른쪽 아래)
        self.tile_wraps = {}            # game_id -> 타일 틀 (드래그로 순서 바꿈)
        for m in self.modules:
            self.tiles[m.id] = self._make_tile(strip, m)
        tk.Label(strip, text="드래그해서 순서 변경", bg=C["strip"], fg=C["dim"],
                 font=font(8)).pack(side="right", padx=16)

        # 본문
        self.body = tk.Frame(self, bg=C["bg"])
        self.body.pack(fill="both", expand=True, padx=10, pady=10)

        # 하단 상태 바
        bar = tk.Frame(self, bg=C["top"], height=self.px(34))
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        self.status = tk.StringVar(value="준비 완료")
        tk.Label(bar, textvariable=self.status, bg=C["top"], fg=C["muted"], font=font(9),
                 anchor="w").pack(side="left", padx=16, fill="x", expand=True)
        self.cancel_btn = FlatButton(bar, text="취소", variant="ghost", size=9, pady=3,
                                     command=self._request_cancel)
        self.pct = tk.Label(bar, text="", bg=C["top"], fg=C["text"], font=font(9, "bold"), width=6)
        self.progress = ttk.Progressbar(bar, style="Arena.Horizontal.TProgressbar", length=280,
                                        mode="determinate", maximum=1000)

    def _make_tile(self, parent, module):
        wrap = tk.Frame(parent, bg=C["strip"])
        wrap.pack(side="left", fill="y", padx=2)
        tile = tk.Label(wrap, image=self.img(module.icon), bg=C["strip"], cursor="hand2",
                        padx=14, pady=10)
        tile.pack(fill="both", expand=True)
        line = tk.Frame(wrap, height=3, bg=C["strip"])
        line.pack(fill="x", side="bottom")
        tip = module.name if module.available else f"{module.name} (준비 중)"
        Tooltip(tile, tip)
        badge = tk.Label(tile, text="", bg=C["top"], fg=C["green"], font=font(7, "bold"), padx=3, pady=0)
        badge.bind("<ButtonPress-1>", lambda e: self._drag_start(e, module, tile))
        badge.bind("<B1-Motion>", self._drag_move)
        badge.bind("<ButtonRelease-1>", lambda e: self._drag_end(module, tile))
        self.tile_badges[module.id] = badge
        tile.bind("<Enter>", lambda e: self._drag is None and tile.config(bg=C["card"]))
        tile.bind("<Leave>", lambda e: self._drag is None and tile.config(bg=C["strip"]))
        tile.bind("<ButtonPress-1>", lambda e: self._drag_start(e, module, tile))
        tile.bind("<B1-Motion>", self._drag_move)
        tile.bind("<ButtonRelease-1>", lambda e: self._drag_end(module, tile))
        self.tile_wraps[module.id] = wrap
        return line

    # ── 게임 아이콘 드래그로 순서 바꾸기 ───────────────────
    _drag = None

    def _drag_start(self, event, module, tile):
        self._drag = {"id": module.id, "x0": event.x_root, "moved": False}

    def _drag_move(self, event):
        d = self._drag
        if d is None:
            return
        if not d["moved"]:
            if abs(event.x_root - d["x0"]) < 8:         # 살짝 흔들린 클릭은 선택으로 처리
                return
            d["moved"] = True
            w = self.tile_wraps[d["id"]]
            for child in w.winfo_children():
                child.config(bg=C["card_hi"])
            w.config(bg=C["card_hi"])
            self.config(cursor="fleur")
        ids = [m.id for m in self.modules]
        wraps = [self.tile_wraps[i] for i in ids]
        centers = [w.winfo_rootx() + w.winfo_width() / 2 for w in wraps]
        target = sum(1 for i, c in enumerate(centers) if ids[i] != d["id"] and event.x_root > c)
        current = ids.index(d["id"])
        if target != current:
            moving = self.modules.pop(current)
            self.modules.insert(target, moving)
            self._repack_tiles()

    def _repack_tiles(self):
        for w in self.tile_wraps.values():
            w.pack_forget()
        for m in self.modules:
            self.tile_wraps[m.id].pack(side="left", fill="y", padx=2)

    def _drag_end(self, module, tile):
        d, self._drag = self._drag, None
        self.config(cursor="")
        if d and d["moved"]:
            w = self.tile_wraps[d["id"]]
            w.config(bg=C["strip"])
            for child in w.winfo_children():
                child.config(bg=C["strip"])
            self.tiles[d["id"]].config(bg=C["blue"] if self.current.id == d["id"] else C["strip"])
            self.settings.set("game_order", [m.id for m in self.modules])
            self.status.set("게임 순서를 저장했습니다.")
        else:
            self.select(module)

    # ── 게임 선택 / 화면 구성 ─────────────────────────────
    def select(self, module):
        self.current = module
        if getattr(self, "presence", None):
            self.presence.poke()
        if module.available:
            self.settings.set("selected", module.id)
        for gid, line in self.tiles.items():
            line.config(bg=C["blue"] if gid == module.id else C["strip"])
        self.render()

    def render(self):
        for w in self.body.winfo_children():
            w.destroy()
        m = self.current
        left = tk.Frame(self.body, bg=C["panel"], width=self.px(380))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        right = tk.Frame(self.body, bg=C["bg"])
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))
        self._render_left(left, m)
        self._render_right(right, m)

    def _render_left(self, left, m):
        if m.hero:   # 패널 폭을 꽉 채우는 대표 그림 (화면 배율에 맞는 크기 선택)
            tk.Label(left, image=self.hero_img(m.hero), bg=C["panel"], bd=0).pack(fill="x")
        else:
            tk.Label(left, image=self.img(m.logo), bg=C["panel"]).pack(pady=(26, 0))
        tk.Frame(left, bg=C["panel"]).pack(fill="both", expand=True)
        box = tk.Frame(left, bg=C["panel"], padx=22)
        box.pack(fill="x", pady=(0, 18))

        if not m.available:
            b = FlatButton(box, text="준비 중", variant="primary", size=16, pady=14)
            b.pack(fill="x")
            b.set_enabled(False)
            tk.Label(box, text="이 게임은 곧 통합런처에 추가됩니다.", bg=C["panel"], fg=C["muted"],
                     font=font(9)).pack(anchor="w", pady=(8, 0))
            return

        running = m.id in self.running
        if not m.is_installed:
            row = tk.Frame(box, bg=C["panel"])
            row.pack(fill="x")
            self.main_btn = FlatButton(row, text="설치", variant="primary", size=16, pady=14,
                                       command=self.on_install)
            self.main_btn.pack(side="left", fill="x", expand=True)
            self._gear(row, m)
            self.main_btn.set_enabled(not self.busy)
            tk.Label(box, text="게임이 설치되지 않았습니다.", bg=C["panel"], fg=C["muted"],
                     font=font(9)).pack(anchor="w", pady=(8, 0))
            self.play_buttons = [self.main_btn]
            return

        self._radio_vars = []
        for group in m.radio_groups():          # 게임별 라디오 설정 (삼국지천명2 비디오 모드)
            tk.Label(box, text=group["label"], bg=C["panel"], fg=C["muted"], font=font(9, "bold"),
                     anchor="w").pack(fill="x")
            grid = tk.Frame(box, bg=C["panel"])
            grid.pack(fill="x", pady=(2, 12))
            var = tk.IntVar(value=group["value"])
            self._radio_vars.append(var)
            for i, (value, label) in enumerate(group["choices"]):
                rb = tk.Radiobutton(grid, text=label, value=value, variable=var, bg=C["panel"], fg=C["text"],
                                    selectcolor=C["card"], activebackground=C["panel"], activeforeground=C["text"],
                                    font=font(10), anchor="w", bd=0, highlightthickness=0, cursor="hand2",
                                    state="disabled" if self.busy or running else "normal",
                                    command=lambda g=group, v=var: self._set_radio(g, v))
                rb.grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 18), pady=1)
            grid.columnconfigure(0, weight=1)
            grid.columnconfigure(1, weight=1)

        # 해상도 선택
        if m.resolutions:
            tk.Label(box, text="해상도", bg=C["panel"], fg=C["muted"], font=font(9, "bold"),
                     anchor="w").pack(fill="x")
            cur = m.state.get("resolution", m.default_resolution)
            label = dict(m.resolutions).get(cur, cur)
            self.res_btn = FlatButton(box, text=f"{label}   ▾", variant="card", weight="normal",
                                      anchor="w", pady=9, command=lambda: self._res_menu(m))
            self.res_btn.pack(fill="x", pady=(4, 14))

        self.play_buttons = []
        for i, (action, label) in enumerate(m.play_actions):
            row = tk.Frame(box, bg=C["panel"])
            row.pack(fill="x", pady=(0 if i == 0 else 8, 0))
            b = FlatButton(row, text=label, variant="primary" if i == 0 else "secondary",
                           size=16 if i == 0 else 13, pady=14 if i == 0 else 10,
                           command=lambda a=action: self.on_play(a))
            b.pack(side="left", fill="x", expand=True)
            if i == 0:
                self._gear(row, m)
            b.set_enabled(not self.busy and not running, "게임 실행 중" if running and i == 0 else None)
            self.play_buttons.append(b)

        ver = m.module_version()
        info = f"{m.name} 엔진 v{ver} (통합런처 내장)" if ver else ""
        tk.Label(box, text=info, bg=C["panel"], fg=C["muted"], font=font(9), anchor="w").pack(fill="x", pady=(10, 0))
        path = tk.Label(box, text=f"설치 위치: {m.game_dir}", bg=C["panel"], fg=C["dim"], font=font(8),
                        anchor="w", cursor="hand2", wraplength=self.px(330), justify="left")
        path.pack(fill="x")
        path.bind("<ButtonRelease-1>", lambda e: open_folder(m.game_dir))
        Tooltip(path, "클릭하면 설치 폴더를 엽니다")

    def _gear(self, row, m):
        g = FlatButton(row, text="⚙", variant="primary", size=14, padx=14, pady=11,
                       command=lambda: self._gear_menu(g, m))
        g.pack(side="left", padx=(2, 0), fill="both")
        Tooltip(g, "설치 경로·게임 설정")

    def _render_right(self, right, m):
        actions = tk.Frame(right, bg=C["bg"])
        actions.pack(fill="x")
        self.action_buttons = []
        for text, cmd in ((f"⟳  {m.name} 업데이트 확인", self.on_check_update),
                          ("▶  리플레이", self.on_replay),
                          ("🗺  맵 에디터", self.on_map_editor)):
            b = FlatButton(actions, text=text, command=cmd, variant="card", size=10)
            b.pack(side="right", padx=(8, 0))
            b.set_enabled(m.available and not self.busy and (m.is_installed or "업데이트" in text))
            self.action_buttons.append(b)
        stats = m.stats_url() if m.available else ""
        if stats.startswith(("https://", "http://")):       # 게임별 전적 사이트 (순위·경기 기록·리플레이)
            b = FlatButton(actions, text="🏆  전적 사이트", variant="card", size=10,
                           command=lambda u=stats: webbrowser.open(u))
            b.pack(side="right", padx=(8, 0))
            Tooltip(b, f"{m.name} 전적 사이트를 브라우저로 엽니다\n{stats}")
        tk.Label(actions, text=m.name, bg=C["bg"], fg=C["text"], font=font(18, "bold")).pack(side="left")
        self.server_lbl = tk.Label(actions, text="", bg=C["bg"], fg=C["green"], font=font(10, "bold"))
        self.server_lbl.pack(side="left", padx=(14, 0))
        Tooltip(self.server_lbl, f"{m.name} 프리서버에 지금 접속한 사람 수")
        self._refresh_online(schedule=False)

        card = tk.Frame(right, bg=C["panel"])
        card.pack(fill="both", expand=True, pady=(14, 0))
        head = tk.Frame(card, bg=C["panel"], padx=24, pady=18)
        head.pack(fill="x")
        tk.Label(head, text="업데이트 내역", bg=C["panel"], fg=C["blue"], font=font(10, "bold"),
                 anchor="w").pack(fill="x")
        ver = m.module_version()
        title = f"{m.name} v{ver}" if ver else m.name
        tk.Label(head, text=title, bg=C["panel"], fg=C["text"], font=font(16, "bold"), anchor="w").pack(fill="x")
        tk.Frame(card, bg=C["line"], height=1).pack(fill="x", padx=24)
        wrap = tk.Frame(card, bg=C["panel"], padx=24, pady=14)
        wrap.pack(fill="both", expand=True)
        sb = ttk.Scrollbar(wrap, style="Arena.Vertical.TScrollbar", orient="vertical")
        sb.pack(side="right", fill="y")
        text = tk.Text(wrap, bg=C["panel"], fg=C["text"], font=font(10), relief="flat", wrap="word",
                       highlightthickness=0, padx=0, pady=0, spacing1=2, spacing3=4,
                       yscrollcommand=sb.set, cursor="arrow")
        text.pack(fill="both", expand=True)
        sb.config(command=text.yview)
        text.tag_configure("ver", foreground=C["gold"], font=font(11, "bold"), spacing1=10)
        text.tag_configure("gap", font=font(3))
        for line in (m.notes() or "").splitlines():
            stripped = line.strip()
            is_ver = (stripped.startswith("v") and stripped[1:2].isdigit()) or "— v" in stripped
            text.insert("end", line + "\n", "ver" if is_ver else ("gap" if not stripped else ()))
        text.config(state="disabled")

    def _set_radio(self, group, var):
        """라디오 선택: 받아야 할 것이 있으면(예: dgVoodoo) 받은 뒤에 저장한다. 실패하면 원래 값으로."""
        value = var.get()
        work = group["task"](value) if group.get("task") else None
        if work is None:
            group["set"](value)
            return
        var.set(group["value"])                  # 받기가 끝나야 바뀐다

        def done(_result):
            group["set"](value)
            self.render()
        self.run_task(group.get("task_label", "준비 중…"), work, done)

    def _res_menu(self, m):
        menu = tk.Menu(self, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["blue"],
                       activeforeground="#fff", font=font(10), bd=0)
        for key, label in m.resolutions:
            menu.add_command(label=label, command=lambda k=key: self._set_res(m, k))
        b = self.res_btn
        menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def _set_res(self, m, key):
        m.state["resolution"] = key
        m.save()
        self.render()

    def _gear_menu(self, btn, m):
        menu = tk.Menu(self, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["blue"],
                       activeforeground="#fff", font=font(10), bd=0)
        menu.add_command(label="설치 경로 변경…", command=self.on_change_path)
        if m.is_installed:
            menu.add_command(label="설치 폴더 열기", command=lambda: open_folder(m.game_dir))
            self._module_options(menu, m)
            menu.add_separator()
            menu.add_command(label="게임 다시 설치…", command=lambda: self.on_install(reinstall=True))
        menu.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())

    def _module_options(self, menu, m):
        """게임별 설정 (m.options(): 확인란·선택·동작) — 개별 런처 화면에 있던 설정을 톱니 메뉴에 둔다."""
        items = m.options()
        if not items:
            return
        menu.add_separator()
        self._option_vars = []
        for it in items:
            if it["type"] == "check":
                var = tk.BooleanVar(value=bool(it["value"]))
                self._option_vars.append(var)
                menu.add_checkbutton(label=it["label"], variable=var,
                                     command=lambda v=var, f=it["set"]: f(v.get()))
            elif it["type"] == "choice":
                sub = tk.Menu(menu, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["blue"],
                              activeforeground="#fff", font=font(10), bd=0)
                selected, entries = choice_entries(it)
                var = tk.IntVar(value=selected)
                self._option_vars.append(var)
                for index, label, value in entries:
                    sub.add_radiobutton(label=label, value=index, variable=var,
                                        command=lambda val=value, f=it["set"]: f(val))
                menu.add_cascade(label=it["label"], menu=sub)
            elif it["type"] == "action":
                menu.add_command(label=it["label"] + "…",
                                 command=lambda f=it["run"], t=it["label"]: self._run_option(t, f))

    def _run_option(self, title, fn):
        try:
            msg = fn()
        except NotReady as exc:
            alert(self, title, str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self.error_dialog(title, str(exc), traceback.format_exc(), module=self.current)
            return
        if msg:
            self.status.set(msg)
            alert(self, title, msg, "ok")

    # ── 백그라운드 작업 ───────────────────────────────────
    def run_task(self, label, fn, done=None, show_progress=True, window=None):
        """fn(progress, cancelled)을 스레드에서 실행하고 결과를 UI 스레드로 전달.
        window = {"title", "steps", "subtitle"} 이면 진행 창도 띄운다 (설치처럼 오래 걸리는 작업)."""
        if self.busy:
            if self.task_window is not None:
                self.task_window.show()
                return
            alert(self, "작업 중", "다른 작업이 진행 중입니다. 잠시 후 다시 시도하세요.", "warn")
            return
        self.busy = True
        self.cancel_flag = False
        self.status.set(label)
        if show_progress:
            self._show_progress(True)
        if window:
            self.task_window = ProgressWindow(self, window["title"], window.get("steps", ()),
                                              on_cancel=self._request_cancel, subtitle=window.get("subtitle", ""))
            self.task_window.update_progress(0, 0, label)
        self.render()

        def progress(doneb, total, msg=None):
            self.events.put(("progress", doneb, total, msg))

        def worker():
            try:
                result = fn(progress, lambda: self.cancel_flag)
                self.events.put(("done", done, result, None))
            except Exception as exc:  # noqa: BLE001 — 사용자에게 그대로 안내
                exc._arena_tb = traceback.format_exc()
                self.events.put(("done", done, None, exc))

        threading.Thread(target=worker, daemon=True).start()

    def _pump(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[0] == "call":                    # 다른 스레드(트레이)가 화면 스레드에서 실행해 달라고 넘긴 함수
                    try:
                        ev[1]()
                    except Exception:  # noqa: BLE001
                        reporter.log.exception("화면 동작 실패")
                elif ev[0] == "progress":
                    _, d, t, msg = ev
                    if self.task_window is not None:
                        self.task_window.update_progress(d, t, msg)
                    if msg:
                        self.status.set(msg)
                    if t:
                        self.progress.config(mode="determinate", value=int(d * 1000 / t))
                        self.pct.config(text=f"{d * 100 // t}%")
                        if not msg and d < t:
                            self.status.set(self.status.get().split("  ·")[0] + f"  ·  {d / 2**20:,.1f} / {t / 2**20:,.1f} MB")
                elif ev[0] == "done":
                    _, cb, result, exc = ev
                    self.busy = False
                    self._show_progress(False)
                    if self.task_window is not None:
                        self.task_window.close()
                        self.task_window = None
                    if isinstance(exc, Cancelled):
                        self.status.set("취소했습니다. 다시 시도하면 이어서 받습니다.")
                    elif exc is not None:
                        self.status.set("오류가 발생했습니다.")
                        if isinstance(exc, NotReady):
                            alert(self, "안내", str(exc), "info")
                        else:
                            self.error_dialog("오류", str(exc), getattr(exc, "_arena_tb", ""))
                    else:
                        self.status.set("준비 완료")
                    self.render()
                    if exc is None and cb:
                        cb(result)
        except queue.Empty:
            pass
        # 실행 중인 게임 감시
        for gid, proc in list(self.running.items()):
            if proc.poll() is not None:
                del self.running[gid]
                self.status.set("게임이 종료되었습니다.")
                if self.current.id == gid:
                    self.render()
        self.after(100, self._pump)

    def _show_progress(self, on):
        if on:
            self.progress.config(value=0)
            self.cancel_btn.pack(side="right", padx=(0, 10))
            self.pct.pack(side="right")
            self.progress.pack(side="right", padx=8)
            self.pct.config(text="")
        else:
            for w in (self.progress, self.pct, self.cancel_btn):
                w.pack_forget()

    def _request_cancel(self):
        self.cancel_flag = True
        self.status.set("취소하는 중…")
        if self.task_window is not None and not self.task_window.cancelled:
            self.task_window.cancel()

    # ── 시작 시 점검 ──────────────────────────────────────
    def _startup_checks(self):
        def work(progress, cancelled):
            self.catalog, online = updater.load_catalog(online=True)
            msgs = []
            if True:  # 카탈로그가 없어도 내장 주소로 게임 런처 확인은 시도
                for m in self.modules:
                    if m.available:
                        try:
                            msgs.append(m.check_module_update(progress))
                        except Exception as exc:  # noqa: BLE001
                            msgs.append(f"{m.name}: 업데이트 확인 실패 ({exc})")
            return online, msgs

        def done(result):
            online, msgs = result
            self.status.set(" / ".join(msgs) if msgs else "준비 완료")
            latest = updater.arena_update_available(self.catalog)
            if latest:
                self._update_offered = latest
                self._mark_arena_update(latest)
                self._offer_arena_update(latest)

        self.run_task("업데이트 확인 중…", work, done, show_progress=False)

    # 트레이에 둔 채 며칠씩 켜 두는 사람이 많다 → 시작할 때만 보면 새 버전을 영영 모른다 (2026-12-06: 1.0.40 을 켜 둔 채
    # 1.0.41 의 고침(한글 ID)을 못 받음). 30분마다 다시 보고, 버전마다 한 번만 묻는다 (게임 중·트레이면 풍선 알림 후 창을 열 때).
    def _poll_arena_update(self):
        def work():
            try:
                cat, online = updater.load_catalog(online=True)
            except Exception:  # noqa: BLE001 — 다음 번에 다시
                return
            if online:
                self.events.put(("call", lambda: self._update_found(cat)))
        threading.Thread(target=work, name="update-poll", daemon=True).start()
        self.after(UPDATE_POLL_MS, self._poll_arena_update)

    def _update_found(self, catalog=None):
        if catalog is not None:
            self.catalog = catalog
        latest = updater.arena_update_available(self.catalog)
        if not latest:
            return
        self._mark_arena_update(latest)
        if self._update_offered == latest:
            return
        if self.running or self.tray.visible:
            if self.tray.visible and self._update_ballooned != latest:
                self._update_ballooned = latest
                self.tray.balloon(ARENA_NAME, f"새 통합런처 v{latest} 가 나왔습니다. 창을 열면 업데이트할 수 있습니다.")
            return
        self._update_offered = latest
        self._offer_arena_update(latest)

    # ── 설치 ─────────────────────────────────────────────
    def on_install(self, reinstall=False):
        m = self.current
        if not reinstall:
            choice = choose(self, f"{m.name} 설치",
                            f"이 PC에 {m.name}가 이미 설치되어 있나요?",
                            [("have", "이미 설치되어 있어요",
                              "설치된 폴더만 지정하면 다운로드 없이 바로 사용합니다."),
                             ("new", "새로 설치할게요",
                              "NAS 서버에서 설치본을 받아 지정한 폴더에 압축을 풉니다.")])
            if choice is None:
                return
            if choice == "have":
                self.on_change_path()
                return
        self._install_new(m)

    def _install_new(self, m):
        url = m.catalog.get("setup_url")
        if not url:
            alert(self, "설치 불가", "설치본 주소가 등록되어 있지 않습니다.", "error")
            return

        def check_root(value):
            if not value:
                return "설치할 폴더를 입력하세요."
            if not os.path.isabs(value):
                return "전체 경로를 입력하세요. 예) C:\\Users\\이름\\Downloads"
            return None

        root = ask_folder(self, "설치 위치",
                          f"게임들을 설치할 폴더입니다. {m.name}는 이 폴더 아래 '{m.fallback_folder}' 폴더에 설치되고 "
                          "설치 경로가 자동으로 지정됩니다.",
                          initial=str(default_install_root()), button="설치 시작", must=check_root)
        if not root:
            return

        def work(progress, cancelled):
            zip_path = app_data_dir() / "downloads" / f"{m.id}_setup.zip"
            part = zip_path.with_name(zip_path.name + ".part")
            resumed = part.stat().st_size if part.exists() else 0
            progress(0, 0, f"{m.name} 설치본 받는 중…" + (f" (이어 받기: {resumed / 2**20:,.0f} MB 받아 둔 것부터)"
                                                         if resumed else ""))
            download(url, zip_path, progress, cancelled, expect_zip=True,      # arena.json setup_sha256 이 있으면 내용까지 확인
                     sha256=str(m.catalog.get("setup_sha256") or ""))
            target, top = game_target(zip_path, Path(root), m.fallback_folder)   # rtsarena\<게임 폴더>
            progress(0, 0, f"압축 해제 중… ({target})")
            extract(zip_path, target, lambda d, t: progress(d, t, None), cancelled, strip=top)
            search_from = target
            progress(0, 0, "게임 파일 확인 중…")
            game_dir = find_dir_with(search_from, m.required_files)
            if not game_dir:
                raise RuntimeError("압축은 풀었지만 게임 실행 파일(" + ", ".join(m.required_files) +
                                   f")을 찾지 못했습니다.\n위치: {search_from}")
            m.set_game_dir(game_dir)
            zip_path.unlink(missing_ok=True)
            return game_dir

        def installed(d):
            m.attach(self)              # 엔진(리플레이 기록 등) 시작
            alert(self, "설치 완료", f"{m.name} 설치가 끝났습니다.\n\n설치 위치: {d}", "ok")

        self.run_task(f"{m.name} 설치 준비 중…", work, installed,
                      window={"title": f"{m.name} 설치",
                              "subtitle": f"설치 위치: {Path(root) / m.fallback_folder}",
                              "steps": [("받기", ("받는", "링크", "준비")), ("압축 풀기", ("압축",)),
                                        ("마무리", ("확인", "찾는", "설정"))]})

    def on_change_path(self):
        m = self.current

        def must(value):
            return None if m.validate(value) else (
                "이 폴더에서 " + ", ".join(m.required_files) + " 파일을 찾지 못했습니다.")

        path = ask_folder(self, "설치 경로 지정",
                          f"{m.name}가 설치된 폴더를 선택하세요. (" + ", ".join(m.required_files) + " 이 있는 폴더)",
                          initial=m.guess_existing_dir() or str(default_install_root()), must=must)
        if path:
            m.set_game_dir(path)
            m.attach(self)
            self.status.set(f"설치 경로를 저장했습니다: {m.game_dir}")
            self.render()

    # ── 실행 ─────────────────────────────────────────────
    def on_play(self, action):
        """게임 실행 — 통합런처 안에서 직접 (라크무 런처의 실행 과정을 그대로 수행).
        게임 코드가 Tk 대화상자·타이머를 쓰므로 화면 스레드에서 실행한다."""
        m = self.current
        if m.id in self.running or self.busy:
            return
        res = m.state.get("resolution", m.default_resolution)
        label = dict(m.play_actions).get(action, "게임 시작")
        self.status.set(f"{m.name} {label} 준비 중… (게임 파일 확인·패치 적용)")
        for b in getattr(self, "play_buttons", []):
            b.set_enabled(False)
        self.update_idletasks()
        try:
            handle, _direct = m.launch(action, res)
        except Exception as exc:  # noqa: BLE001
            if type(exc).__name__ == "Reported":      # 게임 쪽 코드가 이미 오류 창을 보여 줌
                self.status.set(f"{m.name} 실행 중단: {exc}")
                self.offer_report(f"{m.name} {label} 실행 중단", str(exc), module=m)
            elif isinstance(exc, NotReady):
                alert(self, label, str(exc))
                self.status.set("준비 완료")
            else:
                self.status.set("오류가 발생했습니다.")
                self.error_dialog(f"{m.name} {label}", f"게임을 실행하지 못했습니다.\n{exc}",
                                  traceback.format_exc(), module=m)
            self.render()
            return
        self.running[m.id] = handle
        self.presence.poke()
        if action != "single":                         # 채팅 창에 '○○ 님이 △△ 배틀넷에 접속했습니다'
            self.after(1500, lambda gid=m.id: self.chat.enter(gid))   # 접속자 알림(하트비트)이 먼저 가야 서버가 받는다
        self._open_p2p_ports(m)
        self.status.set(f"{m.name} {label} 실행 중 — 게임을 종료하면 다시 시작할 수 있습니다.")
        self.render()

    # ── 에러리포트 ───────────────────────────────────────
    def report_callback_exception(self, exc, val, tb):
        """Tk 콜백에서 처리되지 않은 오류 → 기록하고 리포트를 권한다."""
        text = "".join(traceback.format_exception(exc, val, tb))
        reporter.log.error("unhandled: %s", text)
        try:
            self.error_dialog("예상하지 못한 오류", str(val) or exc.__name__, text, module=self.current)
        except Exception:
            pass

    def _remember_error(self, title, message, tb="", module=None):
        reporter.log.error("%s: %s\n%s", title, message, tb)
        self.last_error = {"title": title, "message": message, "traceback": tb, "time": time.time(),
                           "game": getattr(module or self.current, "id", "")}
        return self.last_error

    def error_dialog(self, title, message, tb="", module=None):
        """오류 안내 + [에러리포트 보내기]."""
        from arena_ui import Dialog
        err = self._remember_error(title, message, tb, module)
        d = Dialog(self, title)
        tk.Label(d.body, text=title, bg=C["panel"], fg=C["red"], font=font(13, "bold"), anchor="w").pack(fill="x")
        tk.Label(d.body, text=message, bg=C["panel"], fg=C["text"], font=font(10), justify="left",
                 anchor="w", wraplength=410).pack(fill="x", pady=(8, 0))
        tk.Label(d.body, text="문제 분석을 위해 에러리포트를 보내 주시면 원인을 찾는 데 도움이 됩니다.",
                 bg=C["panel"], fg=C["muted"], font=font(9), anchor="w", wraplength=410,
                 justify="left").pack(fill="x", pady=(10, 0))
        d.add_button("닫기", lambda: d.done(False))
        d.add_button("에러리포트 보내기", lambda: d.done(True), "primary")
        if d.run():
            self.open_report(err, module or self.current)

    def offer_report(self, title, message, module=None):
        """게임 쪽 코드가 이미 오류 창을 띄운 경우: 리포트만 권한다."""
        err = self._remember_error(title, message, "", module)
        if confirm(self, "에러리포트", f"{title}\n{message}\n\n문제 분석을 위해 에러리포트를 보낼까요?",
                   "에러리포트 보내기", "닫기"):
            self.open_report(err, module or self.current)

    def open_report(self, error=None, module=None):
        module = module or self.current
        if error is None and self.last_error and time.time() - self.last_error["time"] < 3600:
            error = self.last_error                    # 최근 1시간 안의 오류는 자동으로 붙인다
        ReportDialog(self, module, error)

    def on_check_update(self):
        m = self.current

        def work(progress, cancelled):
            self.catalog, _ = updater.load_catalog(online=True)
            try:
                return m.check_module_update(progress)
            except OSError as exc:
                raise RuntimeError(f"업데이트 서버에 연결할 수 없습니다. 인터넷 연결을 확인하세요.\n({exc})")

        def done(msg):
            alert(self, f"{m.name} 업데이트 확인", msg, "ok")
            latest = updater.arena_update_available(self.catalog)
            if latest:
                self._mark_arena_update(latest)

        self.run_task(f"{m.name} 업데이트 확인 중…", work, done)

    # ── 통합런처 자체 업데이트 ─────────────────────────────
    def on_check_arena_update(self):
        def work(progress, cancelled):
            self.catalog, online = updater.load_catalog(online=True)
            if not online:
                raise RuntimeError("업데이트 서버에 연결할 수 없습니다. 인터넷 연결을 확인하세요.")
            return updater.arena_update_available(self.catalog)

        def done(latest):
            if latest:
                self._mark_arena_update(latest)
                self._offer_arena_update(latest)
            else:
                alert(self, "통합런처 업데이트", f"최신 버전입니다. (v{ARENA_VERSION})", "ok")

        self.run_task("통합런처 업데이트 확인 중…", work, done, show_progress=False)

    def _mark_arena_update(self, latest):
        b = self.arena_update_btn
        b._fg = C["gold"]
        b.config(text=f"●  새 버전 v{latest}", fg=C["gold"])

    def _offer_arena_update(self, latest):
        if not confirm(self, "통합런처 업데이트",
                       f"새 통합런처가 있습니다.\n\n현재 v{ARENA_VERSION}  →  최신 v{latest}\n\n"
                       "업데이트하면 런처가 다시 시작됩니다. 지금 업데이트할까요?",
                       "업데이트", "나중에"):
            return
        if self.running:
            alert(self, "통합런처 업데이트", "게임이 실행 중입니다. 게임을 종료한 뒤 다시 눌러 주세요.", "warn")
            return
        self.run_task(f"통합런처 v{latest} 받는 중…",
                      lambda p, c: updater.apply_arena_update(self.catalog, p),
                      lambda r: self.destroy(),
                      window={"title": f"통합런처 v{latest} 업데이트",
                              "subtitle": "받기가 끝나면 설치 프로그램이 새 버전으로 바꾸고 통합런처를 다시 시작합니다."})

    def on_replay(self):
        self.open_replays(self.current)

    def open_replays(self, m, topmost=False):
        """리플레이 창. topmost = 게임 위에 (조선의반격: 게임 메뉴의 '리플레이' 단추 — esl.JoseonEsl._replay_button)."""
        try:
            rows = m.list_replays()
        except NotReady as exc:
            alert(self, "리플레이", str(exc))
            return
        w = ReplayWindow(self, m, rows)
        if topmost:
            try:
                w.attributes("-topmost", True)
                w.deiconify()
                w.lift()
                w.focus_force()
            except tk.TclError:
                pass

    def on_map_editor(self):
        m = self.current

        def done(result):
            url, note = result
            if url:          # 웹 에디터 (라크무)
                self.status.set(f"맵 에디터 실행 중 — 브라우저에서 편집 ({url}). 통합런처를 닫으면 에디터도 종료됩니다.")
            else:            # 게임 폴더의 에디터 프로그램 (태조왕건 MapEditor.exe)
                self.status.set(f"{m.name} 맵 에디터를 실행했습니다.")
            if note:
                alert(self, "맵 에디터", note)
        self.run_task("맵 에디터 준비 중…", lambda p, c: m.open_map_editor(p), done)

    # ── P2P 게임 포트 (방장 PC 로 직접 접속하는 게임) ──────
    _portmap_pending = None

    def _open_p2p_ports(self, m):
        """방화벽 허용 + 공유기 UPnP 전달을 뒤에서. 실패하면 한 번 안내 (방장을 하면 상대가 못 들어올 수 있음)."""
        if not m.p2p_ports:
            return

        def work():
            try:
                m.portmap_result = portmap.open_ports(m.p2p_ports, f"RTS-Arena {m.name}")
            except Exception as exc:  # noqa: BLE001
                m.portmap_result = {"ok": False, "lines": [f"포트 열기 오류: {exc}"]}
            self._portmap_pending = m
        threading.Thread(target=work, name="portmap", daemon=True).start()

    def _check_portmap(self):
        m, self._portmap_pending = self._portmap_pending, None
        if m is None or not m.portmap_result:
            return
        if m.portmap_result.get("ok"):
            self.status.set(f"{m.name} 실행 중 — 게임 포트 자동 열기 완료 (방장 가능)")
            return
        # 실패해도 창은 띄우지 않는다: 홀펀칭(wgp2p)·서버 중계가 있어 방장도 대부분 문제없이 된다 (사용자 확인).
        # 결과는 로그·진단 리포트에 남는다.
        reporter.log.info("%s 게임 포트 자동 열기 실패: %s", m.name, " / ".join(m.portmap_result.get("lines", [])))
        note = getattr(m, "portmap_failed_note", "")      # 포트가 꼭 열려야 하는 게임(천년의신화 직접 연결)은 상태 줄에 알린다
        self.status.set(f"{m.name} 실행 중" + (f" — {note}" if note else ""))

    # ── 실시간 접속자 ───────────────────────────────────
    def _presence_url(self):
        c = self.catalog or {}
        return c.get("presence_url") or (c.get("site_url") or "https://akansas.synology.me").rstrip("/") + "/api/presence"

    def _refresh_online(self, schedule=True):
        """접속자 표시 갱신: 상단(통합런처 사용자), 게임 아이콘·게임 화면(프리서버 접속자)."""
        p = getattr(self, "presence", None)
        if p is not None:
            n = p.launcher_online()
            new = self.chat.unread() if getattr(self, "chat", None) else 0
            self.online_lbl.config(text="" if n is None else f"●  접속 중 {n}명 · 채팅" + (f" (새 글 {new})" if new else ""),
                                   fg=C["gold"] if new else C["green"])
            self._chat_notify(n)
            for m in self.modules:
                badge = self.tile_badges.get(m.id)
                v = p.server_online(m.online_key()) if m.online_key() else None
                if badge is None:
                    continue
                if v is None and m.online_key() and p.has_servers():
                    # 전적 사이트가 이 게임 서버를 아직 모른다 (옛 rtsarena) — 숨기면 고장처럼 보이므로 '?' 로 둔다
                    badge.config(text="● ?", fg=C["dim"])
                    badge.place(relx=1.0, rely=1.0, x=-6, y=-4, anchor="se")
                elif v is None or v is False:
                    badge.place_forget()
                else:
                    badge.config(text=f"● {v}", fg=C["green"])
                    badge.place(relx=1.0, rely=1.0, x=-6, y=-4, anchor="se")
            lbl = getattr(self, "server_lbl", None)
            if lbl is not None and lbl.winfo_exists():
                key = self.current.online_key()
                v = p.server_online(key) if key else None
                unknown = v is None and key and p.has_servers()
                lbl.config(text="●  서버 접속자 정보 없음 (전적 사이트 업데이트 필요)" if unknown else
                           "" if v is None else ("●  서버 상태 확인 불가" if v is False else f"●  서버 접속 {v}명"),
                           fg=C["dim"] if (v is False or unknown) else C["green"])
        self._check_portmap()
        if schedule:
            self.after(2000, self._refresh_online)

    # ── 채팅 ─────────────────────────────────────────────
    def _chat_url(self):
        c = self.catalog or {}
        return c.get("chat_url") or (c.get("site_url") or "https://akansas.synology.me").rstrip("/") + "/api/chat"

    def open_chat(self):
        if self.state() == "withdrawn":
            self.show_from_tray()
        w = self.chat_window
        if w is not None and w.winfo_exists():
            w.deiconify()
            w.lift()
            w.entry.focus_set()
            return
        self.chat_window = ChatWindow(self)

    def _chat_notify(self, online):
        """트레이에 숨어 있을 때: 새 글·알림을 풍선으로, 아이콘 설명에 접속자 수.
        '@내 닉네임' 이 들어간 글은 창이 열려 있어도 트레이 알림으로 (채팅 창을 보고 있을 때만 빼고)."""
        fresh = self.chat.take_fresh()
        me = chatmod.nickname(self.settings)
        called = [m for m in fresh if m.get("kind") == "chat" and chatmod.mentions(m.get("text"), me)]
        if called and self.settings.get("mention_notify", True) and not self._chat_window_active():
            m = called[-1]
            more = f" (외 {len(called) - 1}개)" if len(called) > 1 else ""
            self.tray.notify(f"RTS-Arena 채팅 — {m['nick']} 님이 불렀습니다{more}", m["text"])
            if self.tray.visible:
                return                                     # 같은 글로 풍선을 두 번 띄우지 않는다
        if not self.tray.visible:
            return
        self.tray.set_tooltip(ARENA_NAME + (f" — 접속 중 {online}명" if online is not None else ""))
        w = self.chat_window
        if w is not None and w.winfo_exists() and w.state() == "normal":      # 채팅 창을 보고 있으면 알릴 것 없음
            return
        if fresh and self.settings.get("tray_notify", True):
            m = fresh[-1]
            more = f" (외 {len(fresh) - 1}개)" if len(fresh) > 1 else ""
            self.tray.balloon("RTS-Arena 채팅" + more, m["text"] if m["kind"] != "chat" else f"{m['nick']}: {m['text']}")

    def _chat_window_active(self) -> bool:
        """채팅 창이 앞에 떠서 입력을 받고 있나 (그때는 @멘션도 따로 알리지 않는다)."""
        w = self.chat_window
        try:
            return bool(w is not None and w.winfo_exists() and w.state() == "normal" and w.focus_displayof() is not None)
        except tk.TclError:
            return False

    # ── 닫기 / 트레이 ────────────────────────────────────
    def on_close(self):
        """창 닫기: 처음에는 트레이로 남길지 묻는다 (설정 close_action). 트레이를 못 쓰면 그냥 끈다."""
        action = self.settings.get("close_action")
        if not self.tray.hwnd:
            action = "exit"
        if action not in ("tray", "exit"):
            action, remember = ask_close(self)
            if action is None:
                return
            if remember:
                self.settings.set("close_action", action)
        if action == "tray" and self.to_tray():
            return
        self.destroy()

    def to_tray(self) -> bool:
        if not self.tray.show():
            return False
        self.withdraw()
        if not self.settings.get("tray_tip_shown"):
            self.settings.set("tray_tip_shown", True)
            self.tray.balloon(ARENA_NAME, "트레이에서 계속 실행 중입니다. 아이콘을 누르면 다시 열립니다.")
        return True

    def show_from_tray(self):
        self.tray.hide()
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except tk.TclError:
            pass
        if hasattr(self, "_update_offered"):                # 트레이에 있는 동안 나온 새 버전
            self.after(500, self._update_found)

    def _toggle(self, key, default=True):
        self.settings.set(key, not self.settings.get(key, default))

    def _tray_menu(self):
        """트레이 아이콘 오른쪽 클릭 메뉴 [(글, 함수, 체크)]."""
        return [("RTS-Arena 열기", self.show_from_tray, None),
                ("채팅 열기", self.open_chat, None),
                (None, None, None),
                ("새 글·방 알림 표시", lambda: self._toggle("tray_notify"), bool(self.settings.get("tray_notify", True))),
                (None, None, None),
                ("종료", self.destroy, None)]

    def _app_menu(self, btn):
        menu = tk.Menu(self, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["blue"],
                       activeforeground="#fff", font=font(10), bd=0)
        self._close_var = tk.StringVar(value=self.settings.get("close_action") or "ask")
        sub = tk.Menu(menu, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["blue"],
                      activeforeground="#fff", font=font(10), bd=0)
        for value, label in (("ask", "매번 묻기"), ("tray", "트레이 아이콘으로 남기기"), ("exit", "종료하기")):
            sub.add_radiobutton(label=label, value=value, variable=self._close_var,
                                command=lambda v=value: self.settings.set("close_action", None if v == "ask" else v))
        menu.add_cascade(label="창을 닫을 때", menu=sub)
        self._notify_var = tk.BooleanVar(value=bool(self.settings.get("tray_notify", True)))
        menu.add_checkbutton(label="트레이에 있을 때 새 글·방 알림 표시", variable=self._notify_var,
                             command=lambda: self.settings.set("tray_notify", self._notify_var.get()))
        menu.add_separator()
        menu.add_command(label="채팅 열기", command=self.open_chat)
        menu.add_command(label=f"닉네임 바꾸기… (지금: {chatmod.nickname(self.settings)})", command=self.rename_nick)
        menu.add_command(label="지금 트레이로 보내기", command=self.to_tray,
                         state="normal" if self.tray.hwnd else "disabled")
        menu.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())

    def rename_nick(self, parent=None):
        """채팅 닉네임을 직접 정한다 → settings.json (통합런처를 다시 켜도 그대로). 바꿨으면 새 닉네임, 아니면 None."""
        new = ask_text(parent or self, "닉네임 바꾸기", f"채팅에 보일 닉네임을 입력하세요. ({chatmod.MAX_NICK}자까지)",
                       initial=chatmod.nickname(self.settings), button="저장", validate=chatmod.nick_problem)
        if new is None:
            return None
        nick = chatmod.set_nickname(self.settings, new)
        self.presence.poke()                       # 접속자 목록의 닉네임도 바로 바뀌게
        self.status.set(f"닉네임을 '{nick}'(으)로 바꿨습니다.")
        return nick

    def destroy(self):
        if getattr(self, "tray", None):
            self.tray.stop()
        if getattr(self, "chat", None):
            self.chat.stop()
        if getattr(self, "presence", None):
            self.presence.stop()
        portmap.close_ports()
        for m in getattr(self, "modules", []):
            try:
                m.stop_services()
            except Exception:
                pass
        super().destroy()

def ask_close(master):
    """창을 닫을 때: (동작 'tray'|'exit'|None, 다음부터 묻지 않기)."""
    d = Dialog(master, "RTS-Arena 닫기")
    d.heading("트레이 아이콘으로 남길까요?",
              "트레이에 남기면 창만 닫히고 통합런처는 계속 켜져 있습니다.\n"
              "채팅 새 글·방 생성 알림을 받고, 아이콘을 누르면 바로 다시 열립니다.")
    remember = tk.BooleanVar(value=False)
    tk.Checkbutton(d.body, text="다음부터 묻지 않기 (⚙ 메뉴에서 바꿀 수 있습니다)", variable=remember, bg=C["panel"],
                   fg=C["muted"], selectcolor=C["card"], activebackground=C["panel"], activeforeground=C["text"],
                   font=font(9), anchor="w", bd=0, highlightthickness=0).pack(fill="x", pady=(14, 0))
    d.add_button("취소", lambda: d.done(None))
    d.add_button("종료", lambda: d.done("exit"))
    d.add_button("트레이로 남기기", lambda: d.done("tray"), "primary")
    d.bind("<Return>", lambda e: d.done("tray"))
    return d.run(), remember.get()


class ChatWindow(tk.Toplevel):
    """채팅 창 — 통합런처를 켜 둔 사람끼리의 대화 + 알림 글(배틀넷 접속·방 생성). 닉네임은 무작위."""

    def __init__(self, app):
        super().__init__(app, bg=C["panel"])
        self.app, self.chat = app, app.chat
        self.title("RTS-Arena 채팅")
        self.geometry(f"{app.px(480)}x{app.px(560)}")
        self.minsize(app.px(360), app.px(320))
        try:
            self.iconbitmap(str(asset("app.ico")))
        except tk.TclError:
            pass

        head = tk.Frame(self, bg=C["panel"], padx=16, pady=12)
        head.pack(fill="x")
        tk.Label(head, text="채팅", bg=C["panel"], fg=C["text"], font=font(14, "bold")).pack(side="left")
        self.count = tk.Label(head, text="", bg=C["panel"], fg=C["green"], font=font(9, "bold"), cursor="hand2")
        self.count.pack(side="left", padx=10)
        self.count.bind("<Button-1>", lambda e: self.show_users())
        Tooltip(self.count, "누르면 접속 중인 사람들의 닉네임을 봅니다.")
        self.users_window = None
        b = FlatButton(head, text="닉네임 다시 뽑기", command=self.reroll, size=9, weight="normal", padx=10, pady=4)
        b.pack(side="right")
        Tooltip(b, "무작위 닉네임을 새로 뽑습니다.")
        b = FlatButton(head, text="닉네임 바꾸기", command=self.rename, size=9, weight="normal", padx=10, pady=4)
        b.pack(side="right", padx=(0, 6))
        Tooltip(b, "닉네임을 직접 정합니다 (16자까지). 통합런처를 다시 켜도 유지됩니다.")
        self.nick = tk.Label(head, text="", bg=C["panel"], fg=C["blue_hi"], font=font(10, "bold"))
        self.nick.pack(side="right", padx=8)

        foot = tk.Frame(self, bg=C["panel"], padx=16, pady=12)
        foot.pack(fill="x", side="bottom")
        self.note = tk.Label(foot, text="", bg=C["panel"], fg=C["muted"], font=font(9), anchor="w")
        self.note.pack(fill="x", side="bottom", pady=(6, 0))
        self.send_btn = FlatButton(foot, text="보내기", command=self.send, variant="primary", padx=16, pady=7)
        self.send_btn.pack(side="right", padx=(8, 0))
        self.var = tk.StringVar()
        self.entry = tk.Entry(foot, textvariable=self.var, bg=C["card"], fg=C["text"], insertbackground=C["text"],
                              relief="flat", font=font(11), highlightthickness=1, highlightbackground=C["line"],
                              highlightcolor=C["blue"])
        self.entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.entry.bind("<Return>", lambda e: self._mention_complete() if self._popup is not None else self.send())
        self.var.trace_add("write", lambda *a: len(self.var.get()) > chatmod.MAX_TEXT
                           and self.var.set(self.var.get()[:chatmod.MAX_TEXT]))

        body = tk.Frame(self, bg=C["panel"], padx=16)
        body.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(body, orient="vertical", style="Arena.Vertical.TScrollbar")
        self.text = tk.Text(body, bg=C["card"], fg=C["text"], relief="flat", font=font(10), wrap="word",
                            state="disabled", padx=12, pady=10, highlightthickness=0, cursor="arrow",
                            yscrollcommand=scroll.set, spacing1=3, spacing3=3)
        scroll.config(command=self.text.yview)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("time", foreground=C["dim"], font=font(8))
        self.text.tag_configure("nick", foreground=C["blue_hi"], font=font(10, "bold"))
        self.text.tag_configure("me", foreground=C["green"], font=font(10, "bold"))
        self.text.tag_configure("enter", foreground=C["gold"])
        self.text.tag_configure("room", foreground=C["green"])
        self.text.tag_configure("tag", foreground=C["blue_hi"], font=font(10, "bold"))
        self.text.tag_configure("tag_me", foreground="#1a1a1a", background=C["gold"], font=font(10, "bold"))
        self.text.tag_configure("empty", foreground=C["dim"], justify="center", spacing1=40)

        self._seen = -1
        self._busy = False
        self.chat.active = True
        self.chat.poke()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self._escape)
        self._popup = None                                  # '@' 를 치면 뜨는 접속자 고르기 목록
        self.entry.bind("<KeyRelease>", self._mention_key, add="+")
        self.entry.bind("<Tab>", self._mention_complete)
        self.entry.bind("<Down>", lambda e: self._mention_move(1))
        self.entry.bind("<Up>", lambda e: self._mention_move(-1))
        self.entry.bind("<FocusOut>", lambda e: self.after(150, self._mention_close_if_unfocused))
        self.bind("<Configure>", lambda e: self._mention_close(), add="+")
        self.entry.focus_set()
        self._tick()

    def _escape(self, _event=None):
        """Esc: 열린 것부터 하나씩 닫는다 — @목록 → 접속자 목록 → 채팅 창 (2026-12-06 사용자 지시)."""
        if self._popup is not None:
            self._mention_close()
        elif self.users_window is not None and self.users_window.winfo_exists():
            self.users_window.destroy()
            self.users_window = None
            self.entry.focus_set()
        else:
            self.close()
        return "break"

    # ── '@' 자동 완성 ─────────────────────────────────────
    def _mention_query(self):
        """입력 칸 커서 앞의 '@검색어' → (시작 위치, 검색어) 또는 None."""
        text, cur = self.var.get(), self.entry.index("insert")
        at = text.rfind("@", 0, cur)
        if at < 0 or (at > 0 and not text[at - 1].isspace()):
            return None
        return at, text[at + 1:cur]

    def _mention_key(self, event):
        if event.keysym in ("Up", "Down", "Tab", "Return", "Escape", "Shift_L", "Shift_R"):
            return
        q = self._mention_query()
        if q is None:
            return self._mention_close()
        names = chatmod.complete_candidates(self.chat.users or [], q[1], chatmod.nickname(self.app.settings))
        if not names:
            return self._mention_close()
        self._mention_show(names)

    def _mention_show(self, names):
        if self._popup is None:
            p = self._popup = tk.Toplevel(self, bg=C["line"])
            p.overrideredirect(True)
            p.attributes("-topmost", True)
            self._popup_list = tk.Listbox(p, bg=C["card"], fg=C["text"], font=font(10), relief="flat", bd=0,
                                          highlightthickness=0, activestyle="none", selectbackground=C["blue"],
                                          selectforeground="#ffffff", exportselection=False)
            self._popup_list.pack(fill="both", expand=True, padx=1, pady=1)
            self._popup_list.bind("<ButtonRelease-1>", lambda e: self._mention_complete())
        box = self._popup_list
        old = box.get(box.curselection()[0]) if box.curselection() else None
        box.delete(0, "end")
        for n in names[:8]:
            box.insert("end", n)
        i = names.index(old) if old in names[:8] else 0
        box.selection_set(i)
        box.see(i)
        rows = min(len(names), 8)
        h = self.app.px(22) * rows + 4
        x = self.entry.winfo_rootx()
        y = self.entry.winfo_rooty() - h - 2
        self._popup.geometry(f"{max(self.app.px(200), 120)}x{h}+{x}+{y}")
        box.config(height=rows)

    def _mention_move(self, step):
        if self._popup is None:
            return None
        box = self._popup_list
        cur = box.curselection()
        i = max(0, min(box.size() - 1, (cur[0] if cur else 0) + step))
        box.selection_clear(0, "end")
        box.selection_set(i)
        box.see(i)
        return "break"

    def _mention_complete(self, _event=None):
        """Tab·Enter·클릭: 고른 닉네임으로 '@검색어' 를 채운다. 목록이 없으면 Tab 은 그대로 둔다."""
        if self._popup is None:
            return None if _event is None or getattr(_event, "keysym", "") != "Tab" else "break"
        box = self._popup_list
        cur = box.curselection()
        q = self._mention_query()
        if not cur or q is None:
            self._mention_close()
            return "break"
        name, (at, query) = box.get(cur[0]), q
        text = self.var.get()
        end = at + 1 + len(query)
        rest = text[end:]
        self.var.set(text[:at] + "@" + name + " " + rest.lstrip(" "))
        self.entry.icursor(at + len(name) + 2)
        self._mention_close()
        self.entry.focus_set()
        return "break"

    def _mention_close(self):
        if self._popup is not None:
            self._popup.destroy()
            self._popup = None

    def _mention_close_if_unfocused(self):
        try:
            focus = self.focus_get()
        except (tk.TclError, KeyError):
            focus = None
        if self._popup is not None and focus is not self.entry and focus is not getattr(self, "_popup_list", None):
            self._mention_close()

    def close(self):
        self.chat.active = False
        self.app.chat_window = None
        self.destroy()

    def reroll(self):
        chatmod.nickname(self.app.settings, new=True)
        self.app.presence.poke()
        self._seen = -1

    def show_users(self):
        """'접속 중 N명' 을 누르면: 지금 통합런처를 켜 둔 사람들의 닉네임 목록 (열어 두면 계속 갱신)."""
        if self.users_window is not None and self.users_window.winfo_exists():
            self.users_window.lift()
            return
        self.chat.poke()
        w = self.users_window = tk.Toplevel(self, bg=C["panel"])
        w.title("접속 중인 사람")
        w.transient(self)
        w.geometry(f"{self.app.px(280)}x{self.app.px(380)}+{self.winfo_rootx() + self.app.px(40)}+{self.winfo_rooty() + self.app.px(60)}")
        self.users_title = tk.Label(w, text="", bg=C["panel"], fg=C["text"], font=font(12, "bold"), anchor="w")
        self.users_title.pack(fill="x", padx=14, pady=(12, 6))
        frame = tk.Frame(w, bg=C["panel"])
        frame.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        bar = ttk.Scrollbar(frame, orient="vertical", style="Arena.Vertical.TScrollbar")
        self.users_list = tk.Listbox(frame, bg=C["card"], fg=C["text"], font=font(10), relief="flat", bd=0,
                                     highlightthickness=0, activestyle="none", selectbackground=C["card"],
                                     selectforeground=C["text"], yscrollcommand=bar.set)
        bar.config(command=self.users_list.yview)
        self.users_list.pack(side="left", fill="both", expand=True)
        self.users_list.bind("<Double-Button-1>", self._call_user)
        bar.pack(side="right", fill="y")
        w.bind("<Escape>", lambda e: self._escape())
        self._fill_users()

    def _fill_users(self):
        if self.users_window is None or not self.users_window.winfo_exists():
            return
        users, me = self.chat.users, chatmod.nickname(self.app.settings)
        box = self.users_list
        top = box.yview()[0] if box.size() else 0
        box.delete(0, "end")
        if users is None:
            self.users_title.config(text="접속 중인 사람")
            box.insert("end", "접속자 목록을 아직 받지 못했습니다.")
            box.insert("end", "(전적 사이트가 새 버전이어야 보입니다)")
            return
        n = self.app.presence.launcher_online()
        self.users_title.config(text=f"접속 중인 사람 {n if n is not None else len(users)}명")
        for i, name in enumerate(users):
            box.insert("end", f"  {name}" + ("   (나)" if name == me else ""))
            if name == me:
                box.itemconfig(i, fg=C["gold"])
        box.yview_moveto(top)

    def _call_user(self, _event=None):
        """접속자 목록에서 두 번 누르면 입력 칸에 '@닉네임 ' 을 넣는다 (그 사람에게 트레이 알림이 간다)."""
        users = self.chat.users or []
        sel = self.users_list.curselection()
        if not sel or sel[0] >= len(users):
            return
        name = users[sel[0]]
        if name and name != chatmod.nickname(self.app.settings):
            self.var.set((self.var.get().rstrip() + " " if self.var.get().strip() else "") + f"@{name} ")
            self.entry.focus_set()
            self.entry.icursor("end")

    def rename(self):
        """닉네임 직접 정하기 → settings.json (다시 켜도 그대로)."""
        if self.app.rename_nick(self) is None:
            return
        self.nick.config(text=chatmod.nickname(self.app.settings))
        self._seen = -1

    def send(self):
        text = self.var.get().strip()
        if not text or self._busy:
            return
        self._busy = True
        self.var.set("")
        self.send_btn.set_enabled(False)

        def work():
            try:
                self.chat.send(text)
                err = ""
            except chatmod.ChatError as exc:
                err = str(exc)
            self.app.events.put(("call", lambda: self._sent(text, err)))
        threading.Thread(target=work, name="chat-send", daemon=True).start()

    def _sent(self, text, err):
        if not self.winfo_exists():
            return
        self._busy = False
        self.send_btn.set_enabled(True)
        if err:
            self.var.set(text)                     # 못 보낸 글은 다시 채워 둔다
            self.note.config(text=err, fg=C["red"])
            self.after(4000, lambda: self.winfo_exists() and self._note())
        self.entry.focus_set()

    def _note(self):
        self.note.config(text=self.chat.error or "Enter = 보내기 · @닉네임 = 그 사람에게 알림 · 최근 글만 보입니다",
                         fg=C["red"] if self.chat.error else C["muted"])

    def _tick(self):
        if not self.winfo_exists():
            return
        n = self.app.presence.launcher_online()
        self.count.config(text=f"●  접속 중 {n}명" if n is not None else "")
        if self.chat.version != self._seen:
            self._seen = self.chat.version
            self.nick.config(text=chatmod.nickname(self.app.settings))
            self._render()
            self._fill_users()
            self._note()
        if self.state() == "normal":
            self.chat.mark_read()
            self._seen = self.chat.version
        self.after(400, self._tick)

    def _render(self):
        rows = self.chat.snapshot()
        t = self.text
        bottom = t.yview()[1] >= 0.999
        t.config(state="normal")
        t.delete("1.0", "end")
        if not rows:
            t.insert("end", "아직 글이 없습니다. 먼저 인사해 보세요.", "empty")
        for m in rows:
            t.insert("end", time.strftime("%H:%M  ", time.localtime(m["t"])), "time")
            if m["kind"] == "chat":
                t.insert("end", m["nick"], "me" if m["mine"] else "nick")
                t.insert("end", "  ")
                me = chatmod.nickname(self.app.settings)
                pos, text = 0, m["text"]
                for start, end, name in chatmod.tag_spans(text, list(self.chat.users or []) + [me]):
                    t.insert("end", text[pos:start])
                    # @멘션 강조: 나를 부른 것은 금색, 다른 사람을 부른 것은 파란색 (2026-12-06 사용자 지시)
                    t.insert("end", text[start:end], "tag_me" if name.lower() == me.lower() and not m["mine"] else "tag")
                    pos = end
                t.insert("end", text[pos:] + "\n")
            else:
                t.insert("end", ("▶ " if m["kind"] == "enter" else "★ ") + m["text"] + "\n",
                         "enter" if m["kind"] == "enter" else "room")
        t.config(state="disabled")
        if bottom:
            t.see("end")


class ReplayWindow(tk.Toplevel):
    """리플레이 목록 (최신순). 더블클릭 또는 '재생' = 게임 화면으로 재생."""

    def __init__(self, app, module, rows):
        super().__init__(app, bg=C["panel"])
        self.app, self.m = app, module
        self.title(f"{module.name} 리플레이")
        self.geometry(f"{app.px(860)}x{app.px(520)}")
        self.minsize(app.px(640), app.px(360))
        self.transient(app)

        head = tk.Frame(self, bg=C["panel"], padx=20, pady=14)
        head.pack(fill="x")
        tk.Label(head, text=f"{module.name} 리플레이", bg=C["panel"], fg=C["text"],
                 font=font(15, "bold")).pack(side="left")
        self.count = tk.Label(head, text="", bg=C["panel"], fg=C["muted"], font=font(9))
        self.count.pack(side="left", padx=10)
        FlatButton(head, text="새로고침", command=self.refresh, size=9).pack(side="right")
        FlatButton(head, text="폴더 열기", command=self.open_folder, size=9).pack(side="right", padx=6)

        body = tk.Frame(self, bg=C["panel"], padx=20)
        body.pack(fill="both", expand=True)
        cols = ("date", "map", "players")
        self.tree = ttk.Treeview(body, columns=cols, show="headings", style="Arena.Treeview",
                                 selectmode="browse")
        for c, t, w in (("date", "날짜", 140), ("map", "맵", 170), ("players", "참가자 (진영)", 420)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=app.px(w), anchor="w", stretch=(c == "players"))
        sb = ttk.Scrollbar(body, orient="vertical", style="Arena.Vertical.TScrollbar", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.play())
        self.tree.bind("<Return>", lambda e: self.play())
        self.empty = tk.Label(body, text="아직 저장된 리플레이가 없습니다.\n\n통합런처로 게임을 하면 경기마다 자동으로 저장됩니다.",
                              bg=C["card"], fg=C["muted"], font=font(10), justify="center")

        foot = tk.Frame(self, bg=C["panel"], padx=20, pady=14)
        foot.pack(fill="x")
        tk.Label(foot, text=getattr(module, "replay_hint", None)
                 or "더블클릭하면 게임 화면으로 재생합니다 · 재생 중 1·2·4 배속, Esc → 나가기",
                 bg=C["panel"], fg=C["dim"], font=font(9)).pack(side="left")
        self.play_btn = FlatButton(foot, text="▶  재생", variant="primary", command=self.play, padx=22)
        self.play_btn.pack(side="right")
        if hasattr(module, "keep_replay"):      # 자동 저장을 최신 몇 개만 남기는 게임 (삼국지천명2)
            FlatButton(foot, text="영구 저장", command=self.keep, size=10).pack(side="right", padx=8)
        self.rows = {}
        self.fill(rows)

    def fill(self, rows):
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        for i, r in enumerate(rows):
            iid = str(i)
            self.rows[iid] = r
            self.tree.insert("", "end", iid=iid, values=(r["date"], r["map"] + ("" if r["ok"] else " (손상)"),
                                                          r["players"]))
        self.count.config(text=f"{len(rows)}개")
        if rows:
            self.empty.place_forget()
            self.tree.selection_set("0")
            self.tree.focus("0")
        else:
            self.empty.place(relx=0.5, rely=0.45, anchor="center", relwidth=0.9, relheight=0.5)
        self.play_btn.set_enabled(bool(rows))

    def refresh(self):
        try:
            self.fill(self.m.list_replays())
        except Exception as exc:  # noqa: BLE001
            alert(self, "리플레이", str(exc), "error")

    def open_folder(self):
        for d in self.m.replay_dirs():
            d.mkdir(parents=True, exist_ok=True)
            open_folder(d)
            return

    def keep(self):
        sel = self.tree.selection()
        if not sel:
            return
        try:
            kept = self.m.keep_replay(self.rows[sel[0]]["path"])
            self.refresh()
            self.app.status.set(f"영구 저장했습니다 (자동 정리 대상에서 제외): {kept.name}")
        except NotReady as exc:
            alert(self, "리플레이", str(exc))
        except Exception as exc:  # noqa: BLE001
            self.app.error_dialog(f"{self.m.name} 리플레이", str(exc), traceback.format_exc(), module=self.m)

    def play(self):
        sel = self.tree.selection()
        if not sel:
            return
        row = self.rows[sel[0]]
        if self.m.id in self.app.running and not getattr(self.m, "plays_in_running_game", False):
            alert(self, "리플레이", "게임이 실행 중입니다. 게임을 끈 뒤 다시 재생하세요.")
            return
        try:
            handle = self.m.play_replay(row["path"])
            if handle is not None:
                self.app.running[self.m.id] = handle
                self.app.render()
            self.app.status.set(f"리플레이 재생: {row['map']} ({row['date']})")
        except NotReady as exc:
            alert(self, "리플레이", str(exc))
        except Exception as exc:  # noqa: BLE001
            if type(exc).__name__ == "Reported":          # 게임 쪽 코드가 이미 오류 창을 보여 줌
                self.app.offer_report(f"{self.m.name} 리플레이 재생 중단", str(exc), module=self.m)
            else:
                self.app.error_dialog(f"{self.m.name} 리플레이", str(exc), traceback.format_exc(), module=self.m)

class ReportDialog:
    """에러리포트 보내기: 문제 종류·첨부할 경기 고르기 + 설명 → (보낼 내용 보기) → 보내기 → 번호 안내.
    게임 중 튕김·무승부는 최근 경기 리플레이를 첨부해 두 PC 기록을 서버가 비교할 수 있게 한다."""
    KIND_ORDER = ("desync", "join", "error", "other")

    def __init__(self, app, module, error=None):
        from arena_ui import Dialog
        self.app, self.m = app, module
        self.error = {k: v for k, v in (error or {}).items() if k in ("title", "message", "traceback")} or None
        d = self.d = Dialog(app, "에러리포트 보내기", width=600)
        d.heading("에러리포트 보내기",
                  "문제 분석을 위해 아래 정보를 전적 사이트 서버로 보냅니다.\n"
                  "통합런처·게임 버전, PC 사양, 게임 파일 상태, 설정(비밀번호·토큰은 가림), 최근 오류와 로그, 고른 경기 리플레이.")
        # 어느 게임의 문제인가 — 기본 = 지금 보고 있는 게임 창의 게임 (2026-12-06 사용자 지시)
        tk.Label(d.body, text="어느 게임인가요?", bg=C["panel"], fg=C["muted"], font=font(9),
                 anchor="w").pack(fill="x", pady=(12, 4))
        self.games = list(getattr(app, "modules", None) or [module])
        if module not in self.games:
            self.games.insert(0, module)
        self.game_var = tk.StringVar(value=module.name)
        game_box = ttk.Combobox(d.body, textvariable=self.game_var, values=[g.name for g in self.games],
                                state="readonly", font=font(10), style="Arena.TCombobox")
        game_box.pack(fill="x")
        game_box.bind("<<ComboboxSelected>>", lambda e: self.set_game(self.game_var.get()))
        if self.error:
            tk.Label(d.body, text=f"함께 보낼 오류: {self.error.get('title', '')}", bg=C["panel"], fg=C["gold"],
                     font=font(9, "bold"), anchor="w", wraplength=540, justify="left").pack(fill="x", pady=(10, 0))

        tk.Label(d.body, text="어떤 문제인가요?", bg=C["panel"], fg=C["muted"], font=font(9),
                 anchor="w").pack(fill="x", pady=(12, 4))
        row = tk.Frame(d.body, bg=C["panel"])
        row.pack(fill="x")
        self.kind = "error" if self.error else "desync"
        self.kind_btns = {}
        for k in self.KIND_ORDER:
            b = FlatButton(row, reporter.KINDS[k], lambda k=k: self.set_kind(k), size=9, padx=10, pady=5)
            b.pack(side="left", padx=(0, 6))
            self.kind_btns[k] = b

        tk.Label(d.body, text="첨부할 경기 리플레이", bg=C["panel"], fg=C["muted"], font=font(9),
                 anchor="w").pack(fill="x", pady=(12, 4))
        self.replays = self._recent_replays()
        names = ["첨부 안 함"] + [f"{r['date']}  {r['map']}  {r['players']}"[:90] for r in self.replays]
        self.replay_var = tk.StringVar(value=names[1] if len(names) > 1 else names[0])
        self.replay_names = names
        box = self.replay_box = ttk.Combobox(d.body, textvariable=self.replay_var, values=names, state="readonly",
                                             font=font(9), style="Arena.TCombobox")
        box.pack(fill="x")
        self.hint = tk.Label(d.body, text="", bg=C["panel"], fg=C["dim"], font=font(8), anchor="w",
                             wraplength=540, justify="left")
        self.hint.pack(fill="x", pady=(4, 0))

        tk.Label(d.body, text="어떤 상황이었는지 적어 주세요 (몇 분쯤, 무엇을 하던 중, 상대 화면은 어땠는지)",
                 bg=C["panel"], fg=C["muted"], font=font(9), anchor="w").pack(fill="x", pady=(12, 4))
        self.text = tk.Text(d.body, height=5, bg=C["card"], fg=C["text"], insertbackground=C["text"],
                            relief="flat", font=font(10), wrap="word", highlightthickness=1,
                            highlightbackground=C["line"], highlightcolor=C["blue"])
        self.text.pack(fill="x")
        self.text.focus_set()
        link = tk.Label(d.body, text="보낼 내용 보기", bg=C["panel"], fg=C["blue"], cursor="hand2",
                        font=font(9, "underline"), anchor="w")
        link.pack(fill="x", pady=(8, 0))
        link.bind("<ButtonRelease-1>", lambda e: self.preview())
        self.set_kind(self.kind)
        d.add_button("취소", d.cancel)
        d.add_button("보내기", self.send, "primary")
        d.run()

    def set_game(self, name):
        """게임을 바꾸면 그 게임의 진단 정보·리플레이 목록으로 바뀐다."""
        module = next((g for g in self.games if g.name == name), self.m)
        if module is self.m:
            return
        self.m = module
        self.replays = self._recent_replays()
        self.replay_names = ["첨부 안 함"] + [f"{r['date']}  {r['map']}  {r['players']}"[:90] for r in self.replays]
        self.replay_box.config(values=self.replay_names)
        self.replay_var.set(self.replay_names[1] if len(self.replay_names) > 1 else self.replay_names[0])
        self.set_kind(self.kind)

    def _recent_replays(self):
        try:
            return self.m.list_replays()[:10]
        except Exception:  # noqa: BLE001 — 리플레이가 없는 게임·설치 전
            return []

    HINTS = {"desync": "같은 경기를 한 상대도 에러리포트를 보내면, 서버가 두 리플레이를 비교해 "
                       "처음 어긋난 순간(프레임·경기 시간)을 찾습니다. 가장 최근 경기가 기본으로 골라져 있습니다.",
             "join": "방장과 들어간 사람 모두 보내 주시면 연결(홀펀칭·포트) 기록을 함께 볼 수 있습니다.",
             "error": "오류 내용과 로그가 함께 갑니다.", "other": ""}

    def set_kind(self, kind):
        self.kind = kind
        for k, b in self.kind_btns.items():
            on = k == kind
            b._bg = C["blue"] if on else C["card"]
            b._fg = "#ffffff" if on else C["text"]
            b.config(bg=b._bg, fg=b._fg)
        self.hint.config(text=self.HINTS.get(kind, "") if self.replays or kind != "desync"
                         else "이 게임의 리플레이가 없습니다 (리플레이 자동 기록이 켜져 있어야 첨부할 수 있습니다).")

    def _replay(self):
        try:
            i = self.replay_names.index(self.replay_var.get())
        except ValueError:
            return None
        return self.replays[i - 1]["path"] if i > 0 else None

    def _build(self):
        return reporter.build(self.m, self.kind, self.text.get("1.0", "end"), self.error, self._replay())

    def preview(self):
        self.d.config(cursor="watch")
        self.d.update_idletasks()
        try:
            text = reporter.preview_text(self._build())
        finally:
            self.d.config(cursor="")
        win = tk.Toplevel(self.d, bg=C["panel"])
        win.title("보낼 내용")
        win.geometry(f"{self.app.px(820)}x{self.app.px(560)}")
        box = tk.Text(win, bg=C["card"], fg=C["text"], font=("Consolas", 9), wrap="none", relief="flat")
        sb = ttk.Scrollbar(win, orient="vertical", style="Arena.Vertical.TScrollbar", command=box.yview)
        box.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        box.pack(fill="both", expand=True, padx=10, pady=10)
        box.insert("1.0", text)
        box.config(state="disabled")

    def send(self):
        description = self.text.get("1.0", "end")
        module, error, kind, replay = self.m, self.error, self.kind, self._replay()
        url = self.app.catalog.get("report_url") or reporter.DEFAULT_REPORT_URL
        self.d.done(True)

        def done(rid):
            try:
                self.app.clipboard_clear()
                self.app.clipboard_append(rid)
            except tk.TclError:
                pass
            self.app.last_error = None
            more = ("\n\n같은 경기를 한 상대에게도 에러리포트(같은 경기 리플레이 첨부)를 보내 달라고 하면 "
                    "두 PC 기록을 자동으로 비교합니다.") if kind in ("desync", "join") and replay else ""
            report_sent(self.app, rid, more, getattr(rid, "share", ""))
        self.app.run_task("에러리포트 만드는 중… (진단 정보·리플레이 수집)",
                          lambda p, c: reporter.send(reporter.build(module, kind, description, error, replay), url),
                          done, show_progress=False)


def report_sent(app, rid, more="", share=""):
    """리포트를 보낸 뒤: 번호와 [번호 복사] 단추 (누르면 클립보드에 리포트 번호).
    share = 분석 링크 (서버 0.7.0+): 로그인 없이 리포트 글을 보는 주소 → [분석 링크 복사] (Claude 등에 건네 분석을 맡길 때)."""
    d = Dialog(app, "에러리포트를 보냈습니다")
    tk.Label(d.body, text="에러리포트를 보냈습니다", bg=C["panel"], fg=C["green"], font=font(13, "bold"),
             anchor="w").pack(fill="x")
    row = tk.Frame(d.body, bg=C["panel"])
    row.pack(fill="x", pady=(8, 0))
    tk.Label(row, text="리포트 번호:", bg=C["panel"], fg=C["text"], font=font(10)).pack(side="left")
    number = tk.Entry(row, font=font(10, "bold"), bg=C["card"], fg=C["gold"], relief="flat", bd=4,
                      readonlybackground=C["card"], width=len(rid) + 2)
    number.insert(0, rid)
    number.config(state="readonly")
    number.pack(side="left", padx=(6, 0))
    hint = tk.Label(d.body, text="(클립보드에 복사했습니다)", bg=C["panel"], fg=C["muted"], font=font(9), anchor="w")
    hint.pack(fill="x")

    def copy():
        try:
            app.clipboard_clear()
            app.clipboard_append(rid)
            app.update()                                  # 창을 닫아도 클립보드에 남게
            hint.config(text="리포트 번호를 복사했습니다 — 디스코드 등에 붙여 넣으세요 (Ctrl+V)", fg=C["green"])
        except tk.TclError:
            hint.config(text="복사하지 못했습니다 — 번호를 직접 선택해 복사하세요", fg=C["red"])

    tk.Label(d.body, text=f"디스코드에 이 번호와 함께 상황을 알려 주시면 빠르게 확인할 수 있습니다.{more}", bg=C["panel"],
             fg=C["text"], font=font(10), justify="left", anchor="w", wraplength=410).pack(fill="x", pady=(8, 0))
    if share:
        tk.Label(d.body, text="분석 링크 — 이 링크를 Claude 등에 붙여 넣으면 로그인 없이 리포트를 읽고 분석합니다 (3일 동안, 공개된 곳에는 올리지 마세요).",
                 bg=C["panel"], fg=C["muted"], font=font(9), justify="left", anchor="w", wraplength=410).pack(fill="x", pady=(8, 0))

        def copy_share():
            try:
                app.clipboard_clear()
                app.clipboard_append(share)
                app.update()
                hint.config(text="분석 링크를 복사했습니다 — Claude 대화에 붙여 넣으세요 (Ctrl+V)", fg=C["green"])
            except tk.TclError:
                hint.config(text="복사하지 못했습니다", fg=C["red"])
    d.add_button("확인", lambda: d.done(True), "primary")
    d.copy_button = d.add_button("번호 복사", copy)
    d.share_button = d.add_button("분석 링크 복사", copy_share) if share else None
    d.bind("<Return>", lambda e: d.done(True))
    copy()
    hint.config(text="(클립보드에 복사했습니다)", fg=C["muted"])
    return d.run()


def self_test(out_path):
    """배포 전 검사 (CI): 패키지된 exe 안에서 라크무 엔진과 데이터 파일이 제대로 들어 있는지."""
    import json
    result = {"arena_version": ARENA_VERSION, "ok": False}
    try:
        from arena_games import rhakmu_engine
        L = rhakmu_engine.core()
        result["engine"] = rhakmu_engine.upstream().get("launcher_version")
        result["launcher_version"] = L.APP_VERSION
        result["viewport"] = L.viewport_patch.manifest().get("version")
        result["minimap"] = L.minimap_patch.manifest().get("version")
        result["game_1000d"] = bool(L.game_version.bundled_path()) if hasattr(L.game_version, "bundled_path") else None
        res = L.get_resource_dir()
        result["cnc_ddraw"] = os.path.isfile(os.path.join(res, "cnc_ddraw", "ddraw.dll"))
        result["rkp2p"] = os.path.isfile(os.path.join(res, "rkp2p", "TG_Net.dll"))
        # 배틀넷 접속 주소를 바꾸는 프록시(lobby_host.c)가 들어 있는가: ConnectToServer 를 원래 DLL 로 넘기지 않아야 한다
        proxies = ((os.path.join(res, "rkp2p", "TG_Net.dll"), b"TGNetOrg.TGNet_", b"TGNetOrg.TGNet_ConnectToServer"),
                   (os.path.join(res, "wanggun_p2p", "WG_Net.dll"), b"WGNetOrg.WGNet_", b"WGNetOrg.WGNet_ConnectToServer"))
        result["lobby_host"] = True
        for path, mark, forwarded in proxies:
            with open(path, "rb") as f:
                data = f.read()
            if mark not in data or forwarded in data or b"lobby_to" not in data:
                result["lobby_host"] = False
        result["rkp2p"] = bool(result["rkp2p"] and result["lobby_host"])
        result["notes"] = bool(L.NOTES)
        import truststore  # noqa: F401 — HTTPS 를 Windows 가 확인하게 하는 모듈이 exe 에 들어 있는가
        result["truststore"] = True
        result["ok"] = (result["engine"] == L.APP_VERSION and result["viewport"] == 10 and result["minimap"] == 1
                        and result["cnc_ddraw"] and result["rkp2p"] and result["notes"]
                        and result["game_1000d"] is not False)
    except Exception as exc:  # noqa: BLE001
        result["error"] = repr(exc)
    try:   # 태조왕건 엔진: 소스·수정 데이터·맵에디터 패치에 쓰는 라이브러리가 exe 안에 있는지
        import hashlib
        from arena_games import wanggun_engine
        W = wanggun_engine.core()
        info = wanggun_engine.upstream()
        z = wanggun_engine.patches_path(".")
        result["wanggun_engine"] = info.get("launcher_version")
        result["wanggun_launcher_version"] = W.APP_VERSION
        result["wanggun_patches"] = (z.is_file() and hashlib.sha256(z.read_bytes()).hexdigest()
                                     == info["runtime_patches"]["sha256"])
        for name in ("replay_runtime", "portable_runtime", "map_editor_runtime", "replay_details",
                     "patch_notes", "tools.build_editor_directions"):
            wanggun_engine.mod(name)
        result["wanggun_modules"] = True
        from arena_games import wanggun_holepunch
        result["wanggun_p2p"] = wanggun_holepunch.is_proxy(wanggun_holepunch.proxy_path().read_bytes())
        result["ok"] = bool(result["ok"] and result["wanggun_engine"] == W.APP_VERSION and result["wanggun_patches"]
                            and result["wanggun_p2p"])
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["wanggun_error"] = repr(exc)
    try:   # 삼국지천명2 엔진: 리플레이 엔진 원본 코드·관전 도구·게임 패치 데이터가 exe 안에 있는지
        from arena_games import samchun_engine as S
        if str(S.TOOLS) not in sys.path:
            sys.path.insert(0, str(S.TOOLS))
        import replay_engine  # noqa: F401
        import build_replay_probe
        result["samchun_engine"] = S.launcher_version()
        result["samchun_controls"] = os.path.isfile(os.path.join(getattr(sys, "_MEIPASS", ""),
                                                                 "samchun-replay-controls.exe"))
        result["samchun_assets"] = all((S.ASSETS / n).is_file() for n in
                                       ("rally.bin", "selection.bin", "editor-upgrade.bin", "cnc-ddraw.dll"))
        result["samchun_baselines"] = len(build_replay_probe.MODERN_BASELINES)
        result["ok"] = bool(result["ok"] and result["samchun_engine"] and result["samchun_controls"]
                            and result["samchun_assets"])
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["samchun_error"] = repr(exc)
    try:   # 임팩트 오브 파워 엔진: 원본 런처 코드·웹 맵 에디터·cnc-ddraw 가 exe 안에 있는지
        from pathlib import Path
        from arena_games import iop_engine
        IL = iop_engine.core()
        import iop_assets
        import iop_map_web
        result["iop_engine"] = iop_engine.upstream().get("launcher_version")
        result["iop_launcher_version"] = IL.VERSION
        result["iop_graphics"] = all(iop_assets._bundled(n) is not None for n in ("ddraw.dll", "ddraw.ini"))
        result["iop_editor"] = any(p.name == "IOPMapEditor.html" for p in
                                   (Path(getattr(sys, "_MEIPASS", iop_engine.CORE)) / "map_editor_web").iterdir())
        from arena_games import iop_holepunch
        result["iop_p2p"] = iop_holepunch.is_proxy(iop_holepunch.proxy_path().read_bytes())
        result["iop_cd_key"] = bool(iop_holepunch.cd_key())          # 키 자체는 적지 않는다
        result["ok"] = bool(result["ok"] and result["iop_engine"] == IL.VERSION and result["iop_graphics"]
                            and result["iop_editor"] and iop_map_web is not None and result["iop_p2p"])
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["iop_error"] = repr(exc)
    try:   # 천년의신화 엔진: 패치 레시피·cnc-ddraw·게임 엔진 DLL·엔진 불러오기 DLL 이 exe 안에 있는지
        from arena_games import mmyth_engine as M
        result["mmyth_engine"] = M.launcher_version()
        result["mmyth_recipes"] = all((M.COMPAT / f).is_file() for f in M.RECIPES.values())
        result["mmyth_ddraw"] = (M.CORE / "third-party" / "ddraw.dll").is_file()
        result["mmyth_engine_dll"] = M.engine_source().is_file() and M.engine_source().read_bytes()[:2] == b"MZ"
        result["mmyth_loader"] = M.loader_path().is_file() and M.is_loader(M.loader_path().read_bytes())
        result["ok"] = bool(result["ok"] and result["mmyth_engine"] and result["mmyth_recipes"]
                            and result["mmyth_ddraw"] and result["mmyth_engine_dll"] and result["mmyth_loader"])
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["mmyth_error"] = repr(exc)
    try:   # 조선의반격: 게임 안 DLL(esl_menu.dll)·불러오기 DLL·원본 버전 정보가 exe 안에 있는지
        from arena_games import esl_engine as EE
        from arena_games.esl import JoseonEsl
        result["esl_source"] = JoseonEsl.engine_info(None).get("launcher_version", "")
        result["esl_engine_dll"] = EE.engine_source().is_file() and EE.engine_source().read_bytes()[:2] == b"MZ"
        result["esl_loader"] = EE.loader_path().is_file() and EE.LOADER_MARK in EE.loader_path().read_bytes()
        result["ok"] = bool(result["ok"] and result["esl_source"] and result["esl_engine_dll"] and result["esl_loader"])
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["esl_error"] = repr(exc)
    try:   # 삼국통일: 패치 도우미(원본 C# 을 컴파일한 exe)가 exe 안에서 실제로 도는지, 화면 모듈·맵 목록·로비 서버
        import struct
        import tempfile
        from arena_games import samguk_engine as SG
        from arena_games import samguk_server
        result["samguk_source"] = SG.launcher_version()
        result["samguk_ddraw"] = SG.sha256_file(SG.CORE / "cnc-ddraw" / "ddraw.dll") == SG.DDRAW_SHA256
        result["samguk_maps"] = len(SG.parse_catalog((SG.CORE / "maps" / "catalog.tsv").read_text(encoding="utf-8")))
        record = bytearray(256)
        struct.pack_into("<IIII", record, 0, 0x314E5953, 3, 5, 777)
        with tempfile.TemporaryDirectory() as folder:
            sync = Path(folder) / "sync-selftest.bin"
            sync.write_bytes(record)
            result["samguk_patcher"] = "frame=777" in (SG.read_report(sync) or "")
        result["samguk_relay_loader"] = SG.relay_loader().is_file() and SG.LOADER_MARK in SG.relay_loader().read_bytes()
        from arena_games import samguk_reg, samguk_replay
        result["samguk_replay"] = (SG.relay_loader().is_file() and samguk_replay.MAGIC in SG.relay_loader().read_bytes()
                                   and bool(samguk_reg.KEY))      # 리플레이 기록·재생 코드가 불러오기 DLL 에 들어 있다
        result["samguk_server"] = samguk_server.legacy_hash(b"abc").hex() == "7a7af57b99e91bcce6dc75f981fe2255d6c878ab"
        result["ok"] = bool(result["ok"] and result["samguk_source"] and result["samguk_ddraw"] and result["samguk_maps"]
                            and (result["samguk_patcher"] or os.name != "nt") and result["samguk_server"]
                            and result["samguk_relay_loader"] and result["samguk_replay"])
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["samguk_error"] = repr(exc)
    try:                                              # 트레이 아이콘 창 (Win32) 이 exe 안에서 만들어지는지
        t = tray.Tray(asset("app.ico"), ARENA_NAME, lambda: None, lambda: [], lambda fn: fn())
        result["tray"] = bool(t.start()) and bool(t._icon)
        result["tray_icon_shown"] = t.show()           # 작업 표시줄이 없는 CI 에서는 False 일 수 있다 (참고용)
        t.stop()
        result["ok"] = bool(result["ok"] and (result["tray"] or os.name != "nt"))
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["tray_error"] = repr(exc)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return 0 if result["ok"] else 1


def main():
    from arena_core import net as _net
    _net.use_system_trust()           # HTTPS 인증서는 Windows 가 확인 (새 PC 의 CERTIFICATE_VERIFY_FAILED)
    if len(sys.argv) > 1 and sys.argv[1] == "--samchun-replay":
        # 삼국지천명2 리플레이 엔진 (원래 samchun-replay-engine.exe) — 통합런처가 기록·재생·검사 때 이 exe 로 띄운다
        from arena_games import samchun_engine
        sys.exit(samchun_engine.run_replay_engine(sys.argv[2:]))
    if len(sys.argv) == 4 and sys.argv[1] == "--patch-replay-network":
        # 삼국지천명2 리플레이 엔진이 부르는 서버 주소 패치 (원래 삼국지천명2 런처 exe 의 같은 명령)
        from arena_games import samchun_engine
        sys.exit(samchun_engine.run_network_helper(sys.argv[2], sys.argv[3]))
    if len(sys.argv) == 3 and sys.argv[1] in ("--set-hosts", "--set-hosts-auto", "--radmin-firewall"):
        # 임팩트 오브 파워 관리자 작업 (원본 런처가 자기 exe 를 관리자 권한으로 다시 띄우는 명령)
        from arena_games import iop_engine
        sys.exit(iop_engine.run_admin_action(sys.argv[1:]))
    if "--replay-worker" in sys.argv:
        # 태조왕건 경기 기록·재생 감시 프로세스 (태조왕건 코드가 sys.executable = 통합런처 exe 로 띄운다)
        from arena_games import wanggun_engine
        wanggun_engine.run_worker(sys.argv[sys.argv.index("--replay-worker") + 1])
        return
    if "--self-test" in sys.argv:
        sys.exit(self_test(sys.argv[sys.argv.index("--self-test") + 1]))
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    relaunch_as_admin()
    if tray.find_and_show():          # 이미 켜져 있음(트레이에 숨어 있든 아니든) → 그 창을 앞으로 보여 주고 끝낸다
        return
    reporter.setup_logging()
    reporter.log.info("RTS-Arena %s start (frozen=%s)", ARENA_VERSION, getattr(sys, "frozen", False))
    updater.hold_running_mutex()          # 설치 프로그램(자체 업데이트)이 런처가 꺼지기를 기다리는 신호
    updater.cleanup_old_binaries()
    if "--installed-from" in sys.argv[1:-1]:      # 설치 프로그램이 방금 설치·업데이트하고 띄움
        source = sys.argv[sys.argv.index("--installed-from") + 1]
        reporter.log.info("installed from %s", source)
        threading.Thread(target=lambda: reporter.log.info("retired old launcher files: %s",
                                                          [str(p) for p in updater.retire_single_exe(source)]),
                         name="retire-single-exe", daemon=True).start()
    ArenaApp().mainloop()


if __name__ == "__main__":
    main()
