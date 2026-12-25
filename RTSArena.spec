# PyInstaller 빌드 설정 — build.bat / GitHub Actions 가 실행
# 결과: dist\RTS-Arena\ (폴더형: RTS-Arena.exe + _internal, 관리자 권한 자동 요청) → installer\RTSArena.iss 가 설치 프로그램으로 묶는다
#
# 라크무 엔진: arena_games/rhakmu_core 의 라크무 런처 소스를 최상위 모듈(launcher, minimap_patch …)로 넣는다.
# 라크무 모듈들은 데이터 파일을 sys._MEIPASS 기준으로 찾으므로, 라크무 런처 exe 와 같은 상대 위치에 둔다.
#
# 태조왕건 엔진: arena_games/wanggun_core 는 라크무와 이름이 같은 모듈(launcher 등)이 있어 PYZ 에 넣지 않고
# .py 그대로 같은 경로에 넣는다 (wanggun_engine 이 그 폴더에서 불러온다). 그 모듈들이 쓰는 표준 라이브러리·
# Pillow·pefile 은 아래에서 소스를 읽어 hiddenimports 로 넣는다. 게임 수정 데이터 runtime-patches.zip 은
# 태조왕건 코드가 찾는 위치(sys._MEIPASS)에 둔다 — 빌드 전에 tools/fetch_wanggun_data.py 로 준비.
#
# 삼국지천명2 엔진: samchun_core/tools(리플레이 엔진 원본 Python)·assets 를 그대로 넣는다 (아래).
import ast
import os
from PyInstaller.utils.hooks import collect_data_files

CORE = os.path.join('arena_games', 'rhakmu_core')


def core(path):
    return os.path.join(CORE, path)


hidden = ['launcher', 'sv_ttk']
if os.path.isfile(core('arena_secret.py')):          # 빌드 때 GitHub Secret 으로 만들어짐 (전적 업로드 토큰)
    hidden.append('arena_secret')
if os.path.isfile(os.path.join('arena_games', 'iop_secret.py')):   # 빌드 때 GitHub Secret 으로 만들어짐 (임팩트 오브 파워 CD 키)
    hidden.append('arena_games.iop_secret')

datas = [
    ('assets', 'assets'),
    (core('UPSTREAM.json'), CORE),                     # 라크무 엔진 버전 표시
    (core('viewport_release.json'), '.'),
    (core('minimap_release.json'), '.'),
    (core('map_preview_colors.json'), '.'),
    (core('map_preview_tiles'), 'map_preview_tiles'),
    (core('cnc_ddraw'), 'cnc_ddraw'),
    (core(os.path.join('game_1000d', 'Rhakmu.exe')), 'game_1000d'),
]
# 라크무 프록시 DLL: 통합런처가 만든 것(rhakmu_p2p = 원본 rkp2p.c + 접속 주소 바꾸기 lobby_host.c)을
# 라크무 코드가 찾는 자리(rkp2p/TG_Net.dll)에 넣는다. hosts 파일을 고치지 않으려면 이 DLL 이 꼭 있어야 한다.
rkp2p = os.path.join('arena_games', 'rhakmu_p2p', 'TG_Net.dll')
if not os.path.isfile(rkp2p):
    raise SystemExit('rhakmu_p2p/TG_Net.dll 없음: 먼저 python arena_games/rhakmu_p2p/build.py')
datas.append((rkp2p, 'rkp2p'))
datas += collect_data_files('sv_ttk')

WG = os.path.join('arena_games', 'wanggun_core')
wg_local = set()
for folder, _, files in os.walk(WG):
    if '__pycache__' in folder:
        continue
    for f in files:
        if f.endswith(('.py', '.json')):
            datas.append((os.path.join(folder, f), folder))
            if f.endswith('.py'):
                wg_local.add(os.path.splitext(f)[0])
wg_local.add('tools')
for folder, _, files in os.walk(WG):
    for f in files:
        if not f.endswith('.py'):
            continue
        for n in ast.walk(ast.parse(open(os.path.join(folder, f), encoding='utf-8').read())):
            mods = ([a.name for a in n.names] if isinstance(n, ast.Import) else
                    [n.module] + [f'{n.module}.{a.name}' for a in n.names]
                    if isinstance(n, ast.ImportFrom) and n.module and n.level == 0 else [])
            hidden += [m for m in mods if m.split('.')[0] not in wg_local]
hidden += ['PIL.Image', 'PIL.ImageTk', 'pefile', 'winreg', 'uuid', 'queue']
wgp2p = os.path.join('arena_games', 'wanggun_p2p', 'WG_Net.dll')     # 태조왕건 홀펀칭 (wanggun_p2p/build.py)
if not os.path.isfile(wgp2p):
    raise SystemExit('wanggun_p2p/WG_Net.dll 없음: 먼저 python arena_games/wanggun_p2p/build.py')
datas.append((wgp2p, 'wanggun_p2p'))
iopp2p = os.path.join('arena_games', 'iop_p2p', 'wsock32.dll')         # 임팩트 오브 파워 홀펀칭 (iop_p2p/build.py)
if not os.path.isfile(iopp2p):
    raise SystemExit('iop_p2p/wsock32.dll 없음: 먼저 python arena_games/iop_p2p/build.py')
datas.append((iopp2p, 'iop_p2p'))
patches = os.path.join(WG, 'runtime-patches.zip')
if not os.path.isfile(patches):
    raise SystemExit('runtime-patches.zip 없음: 먼저 python tools/fetch_wanggun_data.py')
datas.append((patches, '.'))

# 삼국지천명2: 리플레이 엔진(원본 Python)은 .py 그대로 넣고 samchun_engine 이 그 폴더를 sys.path 에 넣어 실행한다.
# 엔진이 _MEIPASS 에서 찾는 관전 도구 exe 는 빌드 때 tools/build_samchun_controls.py 로 원본 C# 을 컴파일한다.
SC = os.path.join('arena_games', 'samchun_core')
sc_local = {os.path.splitext(f)[0] for f in os.listdir(os.path.join(SC, 'tools')) if f.endswith('.py')}
for folder, _, files in os.walk(SC):
    if '__pycache__' in folder or os.sep + 'src' in folder:
        continue
    for f in files:
        datas.append((os.path.join(folder, f), folder))
        if f.endswith('.py'):
            for n in ast.walk(ast.parse(open(os.path.join(folder, f), encoding='utf-8-sig').read())):
                mods = ([a.name for a in n.names] if isinstance(n, ast.Import) else
                        [n.module] if isinstance(n, ast.ImportFrom) and n.module and n.level == 0 else [])
                hidden += [m for m in mods if m.split('.')[0] not in sc_local]
hidden += ['psutil', 'pefile', 'concurrent.futures']
controls = os.path.join('arena_games', 'samchun_bin', 'samchun-replay-controls.exe')
if not os.path.isfile(controls):
    raise SystemExit('samchun-replay-controls.exe 없음: 먼저 python tools/build_samchun_controls.py')
datas.append((controls, '.'))

# 천년의신화: C# 은 mmyth_engine.py 에 이식. 넣는 것 = 실행 파일 패치 레시피·cnc-ddraw·패치노트(mmyth_core),
# 게임 엔진(원본 C++ 을 빌드 때 MSVC 로 컴파일 — tools/build_mmyth_engine.py), 엔진 불러오기 DLL(mmyth_loader/build.py).
MC = os.path.join('arena_games', 'mmyth_core')
for sub in ('compat', 'third-party'):
    for f in os.listdir(os.path.join(MC, sub)):
        datas.append((os.path.join(MC, sub, f), os.path.join(MC, sub)))
for f in ('PATCHNOTES.md', 'UPSTREAM.json'):
    datas.append((os.path.join(MC, f), MC))
mmyth_engine_dll = os.path.join('arena_games', 'mmyth_bin', 'MythReplay.dll')
if not os.path.isfile(mmyth_engine_dll):
    raise SystemExit('mmyth_bin/MythReplay.dll 없음: 먼저 python tools/build_mmyth_engine.py (MSVC x86)')
datas.append((mmyth_engine_dll, 'mmyth_bin'))
mmyth_loader = os.path.join('arena_games', 'mmyth_loader', 'wsock32.dll')
if not os.path.isfile(mmyth_loader):
    raise SystemExit('mmyth_loader/wsock32.dll 없음: 먼저 python arena_games/mmyth_loader/build.py')
datas.append((mmyth_loader, 'mmyth_loader'))
# 조선의반격(ESL): C# 은 esl_engine.py 에 이식. 넣는 것 = 패치노트·UPSTREAM(esl_core), 게임 안 DLL(원본 C 소스를 tools/build_esl_engine.py 로 컴파일)·불러오기 DLL(esl_loader/build.py)
for esl_file, esl_dest, esl_build in ((os.path.join('arena_games', 'esl_bin', 'esl_menu.dll'), 'esl_bin', 'tools/build_esl_engine.py'),
                                      (os.path.join('arena_games', 'esl_loader', 'wsock32.dll'), 'esl_loader', 'arena_games/esl_loader/build.py')):
    if not os.path.isfile(esl_file):
        raise SystemExit(f'{esl_file} 없음: 먼저 python {esl_build}')
    datas.append((esl_file, esl_dest))
ESC = os.path.join('arena_games', 'esl_core')
for f in ('PATCHNOTES.md', 'UPSTREAM.json'):
    datas.append((os.path.join(ESC, f), ESC))

# 삼국통일: 게임 실행 파일 패치는 원본 C# 을 그대로 컴파일한 도우미(tools/build_samguk_patcher.py)가 한다. 나머지 C# 은
# samguk_engine.py·samguk_server.py 에 이식. 넣는 것 = 도우미 exe, 화면 모듈(cnc-ddraw)·맵 목록·패치노트(samguk_core).
samguk_patcher = os.path.join('arena_games', 'samguk_bin', 'samguk-patch.exe')
if not os.path.isfile(samguk_patcher):
    raise SystemExit('samguk_bin/samguk-patch.exe 없음: 먼저 python tools/build_samguk_patcher.py')
datas.append((samguk_patcher, 'samguk_bin'))
samguk_loader = os.path.join('arena_games', 'samguk_p2p', 'wsock32.dll')   # 경기 중계 불러오기 (mmp2p 포함)
if not os.path.isfile(samguk_loader):
    raise SystemExit('samguk_p2p/wsock32.dll 없음: 먼저 python arena_games/samguk_p2p/build.py')
datas.append((samguk_loader, 'samguk_p2p'))
SGC = os.path.join('arena_games', 'samguk_core')
for f in ('README.md', 'UPSTREAM.json'):
    datas.append((os.path.join(SGC, f), SGC))
for sub in ('cnc-ddraw', 'maps'):
    for f in os.listdir(os.path.join(SGC, sub)):
        datas.append((os.path.join(SGC, sub, f), os.path.join(SGC, sub)))

# 임팩트 오브 파워: iop_core(원본 Python 런처)를 .py 그대로 넣고 iop_engine 이 그 폴더를 sys.path 에 넣어 실행한다.
# 원본이 sys._MEIPASS 에서 찾는 웹 맵 에디터(map_editor_web)·cnc-ddraw(game-assets)는 exe 최상위에도 둔다.
IC = os.path.join('arena_games', 'iop_core')
ic_local = {os.path.splitext(f)[0] for f in os.listdir(IC) if f.endswith('.py')} | {'iop_server'}
for folder, _, files in os.walk(IC):
    if '__pycache__' in folder:
        continue
    for f in files:
        full = os.path.join(folder, f)
        datas.append((full, folder))
        rel = os.path.relpath(folder, IC)
        if rel.split(os.sep)[0] in ('map_editor_web', 'game-assets'):
            datas.append((full, rel))
        if f.endswith('.py'):
            for n in ast.walk(ast.parse(open(full, encoding='utf-8-sig').read())):
                mods = ([a.name for a in n.names] if isinstance(n, ast.Import) else
                        [n.module] if isinstance(n, ast.ImportFrom) and n.module and n.level == 0 else [])
                hidden += [m for m in mods if m.split('.')[0] not in ic_local]
hidden += ['asyncio', 'sqlite3', 'csv', 'tkinter.filedialog', 'tkinter.messagebox']
hidden = sorted(set(hidden))

a = Analysis(['arena.py'], pathex=[CORE], binaries=[],
             datas=datas,
             hiddenimports=hidden, hookspath=[], hooksconfig={}, runtime_hooks=[],
             excludes=['numpy'], noarchive=False, optimize=0)
pyz = PYZ(a.pure)

# 파일 속성(제품 이름·버전·설명). 속성이 비어 있고 압축(UPX)된 실행 파일은 백신이 더 의심한다 → 속성을 넣고 UPX 는 쓰지 않는다.
import re
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)
_ver = re.search(r'ARENA_VERSION\s*=\s*"([^"]+)"', open(os.path.join('arena_core', '__init__.py'), encoding='utf-8').read()).group(1)
_nums = tuple(int(x) for x in (re.findall(r'\d+', _ver) + ['0'] * 4)[:4])
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_nums, prodvers=_nums, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0),
    kids=[StringFileInfo([StringTable('041204B0', [
        StringStruct('CompanyName', 'RTS-Arena (github.com/japanoxx-afk)'),
        StringStruct('FileDescription', 'RTS-Arena 통합런처 (고전 RTS 게임 실행·업데이트)'),
        StringStruct('FileVersion', _ver),
        StringStruct('InternalName', 'RTS-Arena'),
        StringStruct('LegalCopyright', 'https://github.com/japanoxx-afk/rts-arena-launcher'),
        StringStruct('OriginalFilename', 'RTS-Arena.exe'),
        StringStruct('ProductName', 'RTS-Arena Launcher'),
        StringStruct('ProductVersion', _ver)])]),
          VarFileInfo([VarStruct('Translation', [0x0412, 1200])])])
# 폴더형(onedir): dist\RTS-Arena\RTS-Arena.exe + _internal\ — 설치 프로그램(installer\RTSArena.iss)이 이 폴더를 설치한다.
# 단일 파일 exe 는 실행할 때마다 자기 안의 DLL·데이터를 임시 폴더(_MEI…)에 풀어 실행하는데, 백신이 악성 설치 프로그램과
# 같은 동작으로 본다 (2026-12-05 사용자 지시로 설치형). 코드에서 sys._MEIPASS 는 그대로 _internal 폴더를 가리킨다.
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='RTS-Arena',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False, version=version_info,
          console=False, disable_windowed_traceback=False,
          icon='assets/app.ico', uac_admin=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='RTS-Arena')
