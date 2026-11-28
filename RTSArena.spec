# PyInstaller 빌드 설정 — build.bat / GitHub Actions 가 실행
# 결과: dist\RTS-Arena.exe (단일 파일, 관리자 권한 자동 요청)
#
# 라크무 엔진: arena_games/rhakmu_core 의 라크무 런처 소스를 최상위 모듈(launcher, minimap_patch …)로 넣는다.
# 라크무 모듈들은 데이터 파일을 sys._MEIPASS 기준으로 찾으므로, 라크무 런처 exe 와 같은 상대 위치에 둔다.
import os
from PyInstaller.utils.hooks import collect_data_files

CORE = os.path.join('arena_games', 'rhakmu_core')


def core(path):
    return os.path.join(CORE, path)


hidden = ['launcher', 'sv_ttk']
if os.path.isfile(core('arena_secret.py')):          # 빌드 때 GitHub Secret 으로 만들어짐 (전적 업로드 토큰)
    hidden.append('arena_secret')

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
if os.path.isfile(core(os.path.join('rkp2p', 'TG_Net.dll'))):   # 빌드 때 rkp2p/build.py 로 만든다
    datas.append((core(os.path.join('rkp2p', 'TG_Net.dll')), 'rkp2p'))
datas += collect_data_files('sv_ttk')

a = Analysis(['arena.py'], pathex=[CORE], binaries=[],
             datas=datas,
             hiddenimports=hidden, hookspath=[], hooksconfig={}, runtime_hooks=[],
             excludes=['PIL', 'numpy'], noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='RTS-Arena',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=True,
          console=False, disable_windowed_traceback=False,
          icon='assets/app.ico', uac_admin=True)
