# RTS-Arena Launcher — 작업 규칙

## 핵심 규칙: 통합런처가 직접 실행한다 (2026-11-29, 사용자 지시)

- 개별 게임 런처의 **모든 기능은 통합런처 프로세스 안에서 직접** 실행한다.
- 게임별 개별 런처(예: RhakMuLauncher_vX.exe)를 받거나, 띄우거나, 숨김 모드로 불러 기능을 대신 시키지 않는다.
- 개별 런처 저장소(예: new-rakum)의 **소스 코드를 확인해 통합런처로 옮겨 와서** 그 코드를 실행한다.
  옮겨 온 코드에는 출처(저장소·커밋)를 남기고, 원본이 바뀌면 같이 맞춘다 (아래 '자동 반영').
- 데이터 파일(에디터 HTML·타일·모드 등)은 원본 저장소에서 `arena_core/github_assets.py` 로 받아 캐시한다
  (git blob SHA 검증). 사용자 PC 에서 코드(.py)를 내려받아 실행하지 않는다.

## 배틀넷 주소 = 도메인, hosts 파일을 고치지 않는다 (2026-12-04 사용자 지시)

- 모든 게임의 배틀넷 서버는 `arena.json` `games.<id>.server_host` = **akansas.synology.me** (못 풀 때만 `server_ip`).
  `GameModule.server_target()` → (푼 IP, 게임에 넘길 이름) — `arena_core/net.resolve_ipv4` (캐시 5분, 3초 제한, 시작 때 미리 풂).
- **hosts 파일을 고치지 않는다** (보안 프로그램이 악성 행위로 의심). 게임마다:
  - 라크무·태조왕건: 게임은 없어진 옛 주소(rhakmugame.hangame.naver.com / wanggun.trigger.co.kr·king.e2soft.com)를
    `TGNet_/WGNet_ConnectToServer(hwnd, host, port)`(cdecl)에 넘긴다 → **프록시 DLL 이 그 함수를 직접 받아** ini 의
    `lobby_from` 에 있는 이름을 `lobby_to` 로 바꿔 원래 DLL 에 넘긴다. 소스 = 손으로 쓴 `arena_games/p2p_host/lobby_host.c`
    (`tools/make_wgp2p.py` 가 `wanggun_p2p`·`rhakmu_p2p` 로 복사·이름 바꿈, `--check` 를 테스트가 부름).
  - 라크무 프록시는 통합런처가 따로 만든다: `arena_games/rhakmu_p2p` = 원본 `rkp2p.c` 그대로 + `lobby_host.c`
    (원본 rhakmu_core/rkp2p 의 DLL 은 ConnectToServer 를 그냥 넘긴다). exe 안에서는 라크무 코드가 찾는 `rkp2p/TG_Net.dll` 자리에 넣는다.
    `rhakmu_engine.MemoryHosts` 가 라크무 코드의 `HostsManager` 를 대신하고(기억만 함), `_pin_with_lobby_host` 가 라크무 코드의
    `_pin_game_address`(홀펀칭 프록시 넣기·빼기) 뒤에 프록시 + `lobby_from/lobby_to` 를 넣는다 (로컬·VPN 서버면 홀펀칭은 끈 채로).
    공용 서버 IP 면 도메인을, 사용자가 정한 다른 서버면 그 IP 를 넘긴다. 저장된 서버 IP 가 예전 공용 IP 면 도메인이 가리키는 IP 로 따라간다.
  - 태조왕건: `wanggun_holepunch.install(..., lobby_to, lobby_from)` → `wgp2p.ini`. 수정 게임 exe 는 해시 검사를 받으므로 고치지 않는다.
  - 삼국지천명2: 원래 hosts 를 쓰지 않는다 (게임 실행 파일에 IP 를 넣음) → 도메인을 푼 IP 를 넣는다.
  - 임팩트 오브 파워: 게임은 실행 파일에 넣은 IP(15글자 자리)로 접속한다 → 도메인을 푼 IP 를 넣는다. 그런데 원본 런처는 게임
    시작 때 hosts 에 `<IP> iop.server` 를 적고 확인했다 (런처가 서버를 기억하는 용도뿐, 게임은 안 봄) →
    `iop_engine._virtual_hosts` 가 원본의 `hosts_mapping`·`resolve_server` 를 감싸 그 값을 메모리에만 둔다 (v1.0.24).
    IOP 도구의 [hosts 등록] 버튼(사용자가 직접 누름)은 원본 그대로.
  - 프록시를 넣지 못한 드문 경우(알 수 없는 TG_Net.dll/WG_Net.dll)에만 예전 방식 hosts 로 대신하고 로그에 남긴다.
- 예전 버전이 hosts 에 적어 둔 줄은 그대로 둔다 (지우려면 hosts 를 또 고쳐야 함; 프록시가 먼저 바꾸므로 쓰이지 않는다).
- 시험: `tests/test_server_host.py` (Windows 에서는 실제 프록시 DLL 로 옛 주소 → 새 주소 확인), self-test `lobby_host`.

## 백신이 의심하는 동작을 하지 않는다 (2026-12-04 사용자 지시)

해가 없는 프로그램이지만 서명 없는 단일 exe 가 관리자 권한으로 아래 같은 일을 하면 백신(행위 탐지)이 잡는다. 새 코드도 지킨다.
`tests/test_av_friendly.py` 가 검사한다.

- **숨긴 PowerShell·cmd·tasklist·taskkill·reg·wmic 를 띄우지 않는다** (통합런처 자체 코드). 프로세스 확인은 `arena_core/procs.py`
  (Toolhelp API). 옮겨 온 원본 코드가 실행 경로에서 띄우는 것은 연결부에서 바꾼다:
  - 라크무: 게임 준비 때 `minimap_patch.ensure_closed`(PowerShell Get-CimInstance)·`viewport_patch.ensure_closed`(tasklist)
    → `rhakmu_engine._native_process_checks`.
  - 임팩트 오브 파워: 게임을 띄울 때 PowerShell 5번 + 게임 중 30초마다(`iop_diagnostics.snapshot`·`launch`), 내려받기 실패 때
    PowerShell 로 다시 받기(`iop_http.powershell_fetch`) → `iop_engine._no_powershell` (살필 때만 arena.json `games.iop.powershell_diagnostics: true`).
  - 남은 것(사용자가 직접 누르는 원본 도구 화면): 라크무 통신 진단·Radmin 설정, IOP 도구의 서버 IP 찾기·방화벽 버튼, 에러리포트의 그래픽 카드 이름.
- **hosts 파일을 고치지 않는다** (아래).
- **netsh(방화벽 규칙)는 규칙 하나에 한 번만**: `portmap.firewall_allow` 가 확인·추가한 규칙을 `%LOCALAPPDATA%\RTS-Arena\firewall_rules.json` 에 기억한다.
- **exe**: UPX 를 쓰지 않고(`upx=False`), 파일 속성(회사·제품·설명·버전)을 넣는다 (`RTSArena.spec` `version_info`, 설치 프로그램도 `VersionInfo*`).
- **설치형** (아래 '설치형 배포'): 단일 파일 exe 는 실행할 때마다 임시 폴더(_MEI…)에 DLL 을 풀어 실행해 악성 설치 프로그램처럼 보였다.
- 아직 남은 큰 요인 (사용자 결정 필요): 코드 서명 없음, 항상 관리자 권한(`uac_admin=True`),
  게임 폴더의 프록시 DLL(wsock32.dll·TG_Net.dll·WG_Net.dll)·게임 exe 패치 — 기능에 필요한 것들.

## 보안 점검 (2026-12-06 사용자 지시 '해킹 취약점 점검·개선')

- **받기는 https 만**: `net.download`·`fetch_json` 은 `require_https` + `_HttpsOnlyRedirect`(https → http 되돌리기 거부). 시험은 file:// 을 쓰므로
  `tests/conftest.py` 가 `ARENA_TEST_FILE_URLS=1` 을 켠다 (실제 런처에는 없음).
- **자체 업데이트**: `updater.check_update_source` — 버전 형식, https + `UPDATE_HOSTS`(github 릴리스·akansas.synology.me), SHA-256 64자리 **필수**.
  하나라도 어긋나면 업데이트를 알리지도 받지도 않는다 (arena.json 이 바꿔치기돼도 엉뚱한 실행 파일을 받지 않게).
- 게임 설치본 ZIP: `arena.json games.<id>.setup_sha256` 이 있으면 내용까지 확인 (NAS 설치본은 아직 값 없음 — 넣으면 바로 적용). ZIP 경로 탈출은 원래 막혀 있었다.
- `github_assets._inside`: 저장소 목록·manifest 의 경로가 받는 폴더 밖이면 쓰지도 지우지도 않는다. 채팅: 서버가 준 시각·글 길이를 걸러 화면이 멈추지 않게.
- 서버: rtsarena 0.8.2 — `client_ip` 는 X-Real-IP / X-Forwarded-For **맨 뒤**(프록시가 붙인 값)만 믿는다(꾸민 헤더로 IP 한도 피하기 막음),
  관리 화면 비밀번호 10분 10번 틀리면 잠깐 막음. 천년의신화 서버 1.12 — 비밀번호 10분 10번 틀리면 잠깐 막음(로그인·암호 바꾸기),
  한 주소 1시간 계정 5개까지, 새 암호 20바이트까지.
- 그대로인 것(설계상): 업로드 토큰은 배포된 exe 안에 있어 비밀이 아니다 → 서버는 리플레이를 해석·경기에 붙일 때만 쓰고 IP 한도·크기 한도로 막는다.
  채팅 닉네임은 계정이 없어 남이 같은 이름을 쓸 수 있다. 런처는 늘 관리자 권한(UAC)으로 돈다.

## 설치형 배포 (v1.0.26~, 2026-12-05 사용자 지시)

- 빌드: PyInstaller **폴더형** `dist\RTS-Arena\` (RTS-Arena.exe + `_internal\`, `sys._MEIPASS` = `_internal`) →
  Inno Setup `installer/RTSArena.iss` (UTF-8 BOM) → `dist\RTS-Arena-Setup.exe`. Release 에는 같은 파일을 `RTS-Arena.exe` 이름으로도 올린다
  (예전 다운로드 주소용).
- **내려받기 = ZIP (2026-12-06 사용자 지시)**: 브라우저가 exe 를 바로 받으면 막는 일이 많아 Release 에 `RTS-Arena-Setup.zip`(설치 프로그램 하나) 도 올린다.
  사람에게 주는 주소 = `releases/latest/download/RTS-Arena-Setup.zip` (README·전적 사이트). 자체 업데이트는 그대로 exe.
- 설치 위치: `%LOCALAPPDATA%\Programs\RTS-Arena` (관리자 권한 없이 설치, 바탕화면·시작 메뉴 바로가기, 제어판에서 제거).
  설정·게임 모듈·로그는 예전 그대로 `%LOCALAPPDATA%\RTS-Arena` — 설치 폴더에 사용자 자료를 두지 않는다
  (업데이트 때 `_internal` 을 비우고 새로 넣는다).
- **NAS 사본 (rtsarena 0.7.1 `/download/arena/v<버전>/RTS-Arena-Setup.exe`)**: 옛 런처(1.0.31 까지, truststore 없음)는 일부 PC 에서 GitHub 내려받기
  인증서를 확인하지 못해 자체 업데이트가 CERTIFICATE_VERIFY_FAILED 로 멈춘다 (같은 PC 에서 NAS 는 붙음). NAS 가 arena.json 의 설치 프로그램을 받아 두고(크기·SHA-256)
  내준다. `python tools/release_meta.py mirror https://akansas.synology.me/download/arena` → arena.json `arena_mirror` + `arena_url` 이 사본, `arena_url_github` 에 원래 주소
  (다음 배포도 사본 주소로). NAS 가 0.7.1 이전이면 켜지 말 것 (모든 런처 업데이트가 404).
- 자체 업데이트 (`arena_core/updater.py`): arena.json `arena_url`(= 설치 프로그램)·`arena_sha256` → `%LOCALAPPDATA%\RTS-Arena\update\` 에 받아
  확인한 뒤 `/SILENT /SUPPRESSMSGBOXES /NORESTART /DIR=<지금 설치 폴더>` 로 실행하고 런처를 끝낸다. 설치 프로그램은 런처가 쥔
  뮤텍스 `RTSArenaLauncher`(`updater.hold_running_mutex`)가 없어질 때까지 기다렸다가(조용한 모드 60초) 파일을 바꾸고
  `RTS-Arena.exe --installed-from <설치 프로그램 경로>` 로 다시 띄운다.
- **예전 단일 exe (v1.0.25 까지) 에서 넘어오기**: 예전 런처의 업데이트는 받은 파일을 자기 exe 자리에 놓고 실행한다 → 그 자리에
  설치 프로그램이 놓여 설치 화면이 뜬다 (한 번). 새 런처는 `--installed-from` 이 `RTS-Arena.exe` 이고 옆에 `RTS-Arena.exe.old` 가
  있으면 그 둘을 지운다 (`updater.retire_single_exe` — '설치 프로그램이 된 옛 런처'가 바탕화면에 남지 않게).
- 빌드 검사 (release.yml): 조용히 설치 → 그 위에 다시 설치(옛 파일이 지워지는지) → 설치된 exe 의 `--self-test` → 제거 프로그램 확인,
  켜진 런처의 뮤텍스. `/NOLAUNCH` = 설치 뒤 런처를 띄우지 않는 검사용 옵션. 시험: `tests/test_installer.py`.

## 라크무 구조

| 위치 | 내용 |
|---|---|
| `arena_games/rhakmu_core/` | new-rakum 소스 복사본 (`tools/sync_rhakmu.py` 가 만듦, **직접 고치지 않음**). `UPSTREAM.json` = 원본 커밋·라크무 런처 버전 |
| `arena_games/rhakmu_engine.py` | 연결부. 라크무 런처 `App` 의 실행 메서드(`APP_METHODS`)를 통합런처의 보이지 않는 위젯에 붙여 실행. 설정은 라크무 런처와 같은 `%LOCALAPPDATA%\RhakMu\launcher_config.json` |
| `arena_games/rhakmu.py` | 화면 ↔ 엔진: 싱글·멀티, 리플레이 목록·재생, 맵 에디터, 타일 모드 |
| `tests/test_rhakmu_engine.py` | **계약 검사**: launcher.py 를 읽어 실행 경로가 쓰는 메서드·속성을 엔진이 모두 제공하는지 확인 |

## 태조왕건 구조

| 위치 | 내용 |
|---|---|
| `arena_games/wanggun_core/` | 태조왕건 런처 소스 복사본 (`tools/sync_wanggun.py` 가 만듦, **직접 고치지 않음**). `UPSTREAM.json` = 원본·버전·파일 해시·수정 데이터 SHA-256 |
| `arena_games/wanggun_engine.py` | 연결부. 태조왕건 런처 `App` 메서드(`APP_METHODS`)를 보이지 않는 위젯에 붙여 실행. 라크무와 이름이 같은 모듈(launcher·launcher_update·map_preview)은 `SHADOWED` — 소스 폴더를 sys.path 맨 뒤에 두고 launcher.py 는 `wanggun_launcher` 로 불러온다 |
| `arena_games/wanggun.py` | 화면 ↔ 엔진: 게임 시작(접속 주소는 프록시가 바꿈 — 위 '배틀넷 주소'), 내부 해상도, 리플레이 목록·재생, 맵 에디터(설치 폴더 MapEditor.exe, 호환 설정·지형 적용 후) |
| `tests/test_wanggun_engine.py` | **계약 검사**: 메서드·속성, 맵에디터 실행 과정, 해상도 목록, 모듈 이름 충돌, 복사본 무수정 |

- **리플레이 자동 업로드**: 태조왕건 런처에는 없던 기능. `arena_core/replay_upload.py` 가 Replays\*.wgr 를
  rtsarena `POST /api/wanggun/replays`(X-Arena-Token = 업로드 토큰)로 올린다 (30초마다 + 게임 끝날 때, 처음엔 최근 3일).
  서버가 더미서버 경기(같은 사람·끝 시각)에 붙인다. 자체 업로더가 없는 새 게임도 이 모듈을 쓴다 (임팩트 오브 파워 .ioprep).
- **리플레이 세션 폴더는 영문 경로에 (2026-12-08 사용자 리포트 20261208-130016-72b913 '리플레이 폴더 경로에 한글')**: 태조왕건 코드는 세션을
  `%LOCALAPPDATA%\WGReplay\sessions` 에 두고 게임·WGReplay.dll 이 ANSI 이름을 써서 영문이 아니면 '리플레이 임시 폴더에 영문 경로가 필요합니다' 로 멈춘다
  (Windows 사용자 이름이 한글). `wanggun_engine.session_root()` = LOCALAPPDATA 가 영문이면 그대로, 아니면 `%ProgramData%\RTS-Arena`(그것도 아니면 `C:\RTS-Arena`).
  `_ascii_sessions` 가 원본 `replay_runtime.start_session` 을 감싸 그 안에서만 LOCALAPPDATA 를 그 경로로 보이게 한다 (복사본은 그대로, 게임 환경 변수도 그대로).
  8.3 짧은 이름은 원본의 `Path.resolve()` 가 긴 한글 이름으로 되돌려 쓸 수 없다. 시험 `AsciiSessionTest`.
- **'게임 설치가 잘못 되었습니다. 다시 인스톨 하세요.' (2026-12-07 리포트 20261207-235834-b811c5, D:\WangGun 에 압축만 푼 PC)**: WangGun.exe 는 시작할 때(0x451A60)
  HKLM\Software\TRIGGER\Wang 의 GamePath 를 읽어 그 폴더로 옮기고, 없으면 0x451BD5 에서 이 창을 띄우고 끝난다. 원래는 설치 프로그램·DGGL 이
  게임 폴더 `DOOGIE\_WangGun.reg` 를 넣었다. `arena_games/wanggun_reg.ensure` 가 게임·리플레이 시작 전에 GamePath = 통합런처의 게임 폴더(없거나 다르면),
  나머지 값은 없을 때만 (DOOGIE reg → 없으면 DEFAULTS; 제품 번호 TitleNO·CN 은 저장소에 넣지 않음). 32비트 보기(WOW6432Node), winreg 로 직접.
  진단 리포트에 레지스트리 줄. 시험 `tests/test_wanggun_reg.py`.
- **'Error / Not available CD-KEY' (2026-12-09 리포트 20261209-021612-d48eb4, 통합런처로 설치한 PC)**: KAURI.dll CD 키 검사(0x10060582, 실패 → 0x1005C059 MessageBox 후 종료)의
  키 = 앞 6글자 + '-' + 레지스트리 TitleNO. 앞 6글자는 게임 폴더 `wsk.dat`(정수 6개)에서 각각 `iCARUS_GetFileAge("wsk.dat")`(= 마지막 수정 시각, 지역 시간 DOS 날짜·시간)를 뺀 값이다
  (0x10060344) → **파일 시각이 바뀌면 키가 깨진다.** 1.0.49 까지 `installer.extract` 가 시각을 풀 때 시각으로 남겼다 → 이제 ZIP 시각을 남긴다(`_keep_time`, 모든 게임).
  이미 설치된 것은 `arena_games/wanggun_wsk.repair` 가 게임·리플레이 시작 전에 게임 폴더와 `.wanggun-launcher\*\replay-*` 의 아는 wsk.dat(SHA-256)를 원래 시각(DGGL 판 2014-01-04 17:25:00)으로.
  또 그 PC 에는 예전 정품 설치(C:\Program Files, GameVer 1016)의 TitleNO 가 남아 있었다 → `wanggun_reg.FOLDER_BOUND`(TitleNO·CN·GameVer)는 게임 폴더 DOOGIE reg 값과 다르면 바꾼다.
  기록·리포트에 제품 번호를 남기지 않는다. 진단 리포트에 wsk.dat 줄. 시험 `tests/test_wanggun_wsk.py`. 실제 PC 확인 전.
- **배경음악이 겹쳐 들림 (2026-12-15 사용자 리포트)**: WangGun.exe 의 음악은 스레드 하나(0x424300, 생성자 0x423F60 이 한 번 만듦)가 iCARUS `classDSOUNDSTREAM` 으로 튼다 —
  새 곡(4241E0)은 늘 앞 곡을 멈추고 해제(4242B0)한 뒤에만 틀어, 게임 하나 안에서는 겹칠 길을 찾지 못했다. 겹치는 것은 태조왕건이 둘 떠 있을 때로 본다: 통합런처는 자기가 띄운
  게임만 알아서(`engine.running`), 통합런처를 껐다 켠 뒤·창만 사라지고 안 끝난 게임·다른 런처로 켠 게임 위에 또 띄웠다. `TaejoWanggeon._close_leftover_games` 가 시작·재생 전에
  WangGun.exe·_WangGun.exe·WangGun-Replay-Trial.exe 를 찾아(`procs.running`) 물어보고 끝낸다(`procs.terminate` — Windows API, taskkill 아님). 진단 리포트에 켜져 있는 프로세스 줄.
  시험 `tests/test_wanggun_leftover.py`. 실제 원인 확인 전 — 게임 하나만 떠 있는데도 겹치면 리포트(프로세스 줄)로 다시 본다.
- 경기 결과: 더미서버 2.3+ 는 0x24FF 의 'Results:Win/Lose' 글자로 판단 (첫 바이트는 결과가 아님 — 2026-11-29 실제 확인).
- 경기 기록·재생 감시는 태조왕건 코드가 `sys.executable --replay-worker <request.json>` 로 띄우는 작업 프로세스 → 통합런처 exe 가 받는다 (`arena.py` main).
- 게임 수정 데이터 `runtime-patches.zip`(59 MB)은 저장소에 없다. 빌드 때 `tools/fetch_wanggun_data.py` 가 태조왕건 런처
  Release exe 에서 꺼내(`tools/pyi_archive.py`, 실행하지 않음) SHA-256 을 맞춰 본 뒤 통합런처 exe 안에 넣는다.
- 태조왕건 런처 소스는 GitHub(wanggun)에 최신이 없다(Release exe 만 있음). 새 버전 반영:
  개발 PC 의 소스 폴더(`Documents\ChatGPT\wanggun`)에서 `python tools/sync_wanggun.py <폴더>` 또는 소스를 wanggun main 에 올리면
  `sync-wanggun.yml`(매시 47분)이 자동으로 옮겨 온다. 소스가 없으면 이슈로 알린다. 저장소 변수 `WANGGUN_AUTO_RELEASE=true` 는 사용자가 켜는 설정.

## 삼국지천명2 구조

삼국지천명2 런처(japanoxx-afk/samchun)는 **C# 화면 + Python 리플레이 엔진**이다.

| 위치 | 내용 |
|---|---|
| `arena_games/samchun_core/` | samchun 복사본 (`tools/sync_samchun.py`, **직접 고치지 않음**). tools/ = 리플레이 엔진 Python(import 를 모두 따라감), src/ = C# 원본, assets/ = 게임 패치 데이터·cnc-ddraw. `UPSTREAM.json` = 원본 커밋·버전·해시·`ported`(이식 기준 C# 해시) |
| `arena_games/samchun_engine.py` | **C# 이식**: 게임 패치(GamePatches·rally.bin·selection.bin), 서버 주소(CompatPatch — 리플레이 엔진이 `통합런처exe --patch-replay-network` 로 부름), 화면 설정(cnc-ddraw·ddraw.ini·option.ini), 에디터(EditorLaunch·EditorUpgrade), 리플레이 엔진 실행(`통합런처exe --samchun-replay <인수>` = 원래 samchun-replay-engine.exe) |
| `arena_games/samchun.py` | 화면 ↔ 엔진: 게임 실행(경기 자동 기록), 리플레이 목록·재생·영구 저장, 에디터, 톱니 메뉴 설정(창모드·가득 채우기·비디오 모드·그래픽 복원), 업로드(.screplay → rtsarena /api/samchun/replays) |
| `tests/test_samchun_engine.py` | 복사본 무수정, **이식 계약**(원본 C# 이 바뀌면 실패), Windows 에서 원본 CompatPatch.cs 컴파일 결과와 바이트 비교, 리플레이 엔진 실행 |

- 원본 C# 런처·게임 패치가 바뀌면: samchun_engine.py 를 맞추고 `python tools/sync_samchun.py --mark-ported`.
  게임 패치 결과는 리플레이 엔진이 다시 검사한다(MODERN_BASELINES 해시) — 이식이 틀리면 게임이 안 뜬다.
- 관전 도구 samchun-replay-controls.exe 는 빌드 때 원본 C# 을 컴파일(`tools/build_samchun_controls.py`) → exe 안 _MEIPASS.
- **dgVoodoo(Direct3D·Voodoo 모드)는 exe 에 넣지 않는다** (여러 프로그램용 런처에 넣는 배포를 허용하지 않는 라이선스).
  사용자가 Direct3D·Voodoo 를 고르면 그 PC 에서 공식 배포 압축 파일(GitHub dege-diosg/dgVoodoo2 2.87.6)을 받아
  SHA-256(압축 파일 + DLL 3개, 리플레이 엔진 hardware_video.py 와 같은 값)을 확인하고 `%LOCALAPPDATA%\SamchunLauncher\dgvoodoo\` 에 둔다.
  엔진 프로세스가 시작할 때 엔진이 찾는 곳(_MEIPASS\hardware-video)에 복사한다 (`samchun_engine.ensure_dgvoodoo / provide_dgvoodoo`).
- 비디오 모드는 왼쪽 패널 해상도 위 라디오 버튼 (`GameModule.radio_groups()` — 다른 게임도 같은 방식으로 쓸 수 있다).
- 게임 패치 hook 목록은 원본 `GamePatches.cs` 와 같아야 한다 (`test_same_hooks_as_original_csharp`). 패치가 바뀌면 리플레이 엔진
  허용 해시(samchun `tools/build_replay_probe.py` MODERN_BASELINES)에도 새 해시가 있어야 게임이 뜬다
  (`SAMCHUN_GAME_EXE=<원본 3kd2.exe>` 를 주면 `test_patched_game_is_a_replay_baseline` 이 확인).
- Shift+숫자 = 선택한 유닛을 그 부대에 추가 (samchun 1.3.63, .rally+2d00). 로비 유저 목록·채팅 중복은 서버(compat_server 1.3.63) 쪽 수정.
- 톱니 `Voodoo 전체화면 깜빡임 줄이기 (시험)` → 리플레이 엔진에 `SAMCHUN_VOODOO_PRESENTATION=seq` (기본 꺼짐, 효과 미확인).
- 게임이 튕기면 세션 폴더(`%LOCALAPPDATA%\SamchunLauncher\replay\sessions\<id>`)의 `game-exit.json`·`crash-native.json` 이 에러리포트에 들어간다.
- 자동 반영: `sync-samchun.yml`(매시 37분, Launcher.cs AssemblyVersion 비교). 변수 `SAMCHUN_AUTO_RELEASE=true` 는 사용자가 켜는 설정.
- 설치본: NAS `Samchun2_setup.zip` (arena.json games.cheonmyeong2.setup_url = sharing/0LEC3l6Km).

## 임팩트 오브 파워 구조

임팩트 오브 파워 런처(japanoxx-afk/iop)는 Python(Tk) 창 하나(탭 여러 개)다 → 원본 코드를 그대로 실행한다.

| 위치 | 내용 |
|---|---|
| `arena_games/iop_core/` | iop 복사본 (`tools/sync_iop.py`, **직접 고치지 않음**): iop_launcher 가 쓰는 모든 .py(iop_server 포함), 웹 맵 에디터 HTML, cnc-ddraw. 게임 exe 는 넣지 않음(원본처럼 GitHub 에서 받아 해시 확인) |
| `arena_games/iop_engine.py` | 원본 `Launcher` 의 메서드를 **숨긴 Toplevel** 에 붙여 만든다. 바꾼 것만: 자체 업데이트 막기, 게임 폴더는 통합런처 기준, 작업 폴더 = 모듈 폴더, 닫기 = 숨기기 |
| `arena_games/iop.py` | 게임 실행 = 원본 `launch_private_game`, 맵 에디터 = 원본 웹 맵 에디터, 톱니 [IOP 도구] = 원본 창 보이기(밸런스·프리서버 ON/OFF·리플레이·맵 뷰어·맵 에디터·생산 단축키), 리플레이 목록·재생·보관, 화면 모드 라디오·해상도(4:3/16:9) |
| `tests/test_iop_engine.py` | 복사본 무수정, import 전부 복사, 관리자 인수·해상도가 원본과 같음, 숨긴 창 생성 |

- 관리자 작업: 원본이 `sys.executable --set-hosts|--set-hosts-auto|--radmin-firewall <값>` 을 띄운다 → 통합런처 exe 가 받는다 (`arena.py` main).
- 멀티: arena.json `games.iop.server_host`(akansas.synology.me)를 푼 IP(못 풀면 `server_ip`)가 접속 주소다. 게임 시작 때 예전 런처 설정에 남은 주소(Radmin 등)를
  공용 서버로 바꾸고 로비 포트(6305)를 확인한다 — 못 붙으면 알리고 혼자 하기로 실행할지 묻는다 (원본은 말없이 '로컬 실행'으로 넘어가
  게임이 옛 주소 211.239.125.103 으로 접속을 시도한다). 파일 목록 포트(6306)는 막혀 있어도 된다 (`iop_engine.NAS_SERVERS`).
  원본 방식(A PC 가 IOP 도구에서 서버 ON, B 는 A 의 Radmin IP)은 톱니 `개인 서버 사용` 을 켜면 그대로 (홀펀칭 프록시도 뺀다).
- **리플레이 (원본 v0.041 = 541c7c4, 지금 복사본은 그 위의 v0.041.1 `preverian-ground` — main 에는 아직 v0.040)**: 게임이 경기를 직접 녹화한다
  (`iop_replay_patch` 가 iop.exe 에 넣는 .iopr 섹션).
  **v0.042(ca3a4c3) 는 쓰지 않는다**: '집결지 채집' 코드가 경기 시작 직후 게임을 죽인다 (접근 위반 iop.exe+0x384872 = .iopr `obj_info`,
  객체 표를 훑다가 건물 객체에서 [객체+4]→+4 를 오프셋으로 읽음 — 2026-12-02 사용자 덤프 4개, 싱글·멀티·녹화 끔 모두).
  v1.0.14·15 가 v0.042 로 패치한 exe 는 `iop_engine.undo_newer_hooks` 가 게임 시작·재생 전에 v0.042 전용 hook 4곳을 되돌린다.
  원본에서 고쳐지기 전에는 v0.042 로 올리지 않는다 (`tools/sync_iop.py` SKIP_VERSIONS·`iop.SKIP_VERSIONS`).
  `Replays\LastReplay.ioprep`, `Replays\Auto\*.ioprep`. 통합런처 리플레이 창: 목록(`iop_replay.list_replays`)·재생(원본
  `ReplayTab.play_replay` — 재생 조절 창 포함)·영구 저장(`keep_replay`). 이름 바꾸기·가져오기·내보내기는 [IOP 도구] 리플레이 탭.
  **원본 새 버전 확인**: UPSTREAM.json `ref`(따라가는 브랜치, sync 때 폴더의 브랜치 또는 `--ref`)와 main 의 `iop_launcher.py` VERSION 을
  둘 다 보고 높은 쪽 (`tools/sync_iop.py --check` — sync-iop.yml, 앱의 `check_module_update` 도 같은 규칙). 브랜치가 병합돼 지워져도 main 으로 이어짐.
- **프리베리안 = 지상 유닛 (2026-12-03 사용자 지시, 멀티·싱글·캠페인 모두) — 원본 런처 패치**: iop `preverian-ground` 브랜치
  v0.041.1 (2735d9d, PR japanoxx-afk/iop#1) 의 `iop_ground.py`. 0x13400011 → 0x05400011 (iop.exe 45곳·data/*.res·script/*.dll·*.SCR,
  Guair 레코드 빼기·Actor.res 다시 정렬). 원본이 준비 첫 단계에 되돌리고, 게임 띄우기 직전에 적용하고, `iop_diagnostics.launch(on_exit=)`
  로 끝나면 되돌린다. A·B 비교는 원래 파일 해시 + `feature/preverian_ground`. 설정 = 원본 cfg `preverian_ground`(IOP 도구 [프리서버] 체크박스,
  기본 켬). arena.json `games.iop.preverian_ground` 가 있으면 그 값을 원본 cfg 에 넣는다(`iop._sync_ground_setting`). 통합런처는
  `restore_ground`(시작·실행 전·종료 후)만 — 원본 모듈이 v1.0.19 통합런처가 남긴 `.arena-ground` 도 되돌린다. 시험: `tests/test_iop_ground.py`.
- 업데이트 내역(`iop.notes`) = 원본 README 의 `- **vX:** …` 줄. 버전 옆 날짜는 `tools/sync_iop.py` 가 그 줄이 처음 들어간 원본 커밋
  날짜로 UPSTREAM.json `version_dates` 에 적는다 (저장소 첫 커밋 전에 나온 옛 버전은 날짜 없음, 아는 날짜는 다음 sync 때 유지).
- **_inmm.dll 오류 창**: iop.exe 는 WINMM 대신 `_inmm.dll`(CD 음악 → BGM\Track*.wav)을 쓰고, 이 DLL 은 레지스트리
  `HKCU\Software\irori\_inmm.dll` 이 없거나 덜 적혀 있으면 게임이 뜰 때마다 오류 창을 띄운다 ("Registry information is invalid" 등).
  원래는 DGGL 이 `DOOGIE\_inmm.reg` 를 넣어 줬다. `arena_games/iop_inmm.ensure` 가 게임·리플레이 시작 전에 모자라거나 잘못된 값만 채운다
  (기준 = 게임 폴더 DOOGIE\_inmm.reg, 올바른 기존 값은 그대로). 시험: `tests/test_iop_inmm.py`.
- **경기 자동 녹화**: 원본 설정 `replay_record` (IOP 도구 리플레이 탭 체크박스). 꺼져 있으면 원본이 게임 시작 때 녹화 코드를 뺀다
  → 리플레이가 남지 않는다. 통합런처 톱니 메뉴 `경기 자동 녹화` 로 같은 값을 바꾸고, 꺼져 있는데 사용자가 그렇게 정한 기록
  (`recording_off_ok`)이 없으면 게임 시작 때 한 번 묻는다 (`iop._ask_recording`). 진단 리포트에 상태가 들어간다.
- **전적·리플레이 업로드 (2026-12-04 사용자 지시, 원본 런처에는 없던 기능)**:
  - 승패: 게임은 경기가 끝나면 브레인넷 로비에 결과를 보낸다 (kind 13, value 0 = 승리 `REPORT VICTORY` · 1 = 패배, 본문 13바이트 —
    사람끼리 한 경기이고 2700틱(약 3분) 넘었을 때만; iop.exe 0x4184D0 · 0x418570). 원본 `iop_server` 는 받기만 한다 →
    NAS 서버 1.3 (`deploy/iop-live/app/iop_nas_server.py` `Matches`)이 방장의 경기 시작(kind 12, 방 상태 0 → 0 아님) 때 방에 있던 계정을
    기억했다가 `data/matches.json` 에 적는다 (라크무·태조왕건 서버와 같은 형식, `/matches.json` 6308 로도 줌). 결과 없이 나간 1:1 상대는
    반대 결과 + `dis`. 로비 유저 목록의 승·패 숫자도 이 기록 (`ArenaClient.user_record`).
  - 전적 사이트: rtsarena 0.4.0 `arena/games/iop.py` (`IOP_MATCHES_FILE` = 같은 볼륨 `iop-live/data/matches.json`, compose 기본값).
  - 리플레이: `arena_core/replay_upload.py` 가 `Replays\LastReplay.ioprep`·`Replays\Auto\*.ioprep` 를 `POST /api/iop/replays` 로 올린다.
    사람 둘 이상인 멀티(mode 2)만 (`ImpactOfPower.worth_uploading` — `ReplayUploader(accept=)`), 같은 내용은 한 번. 서버가 참가자·끝 시각으로 경기에 붙인다.
  - 종족: 리플레이 설정 블록의 값(1~3)과 이름의 대응을 확인하지 못해 사이트에서 숨김 (`iop.RACES` 비움).
- **마우스 잠금 누수 (게임 안 메뉴를 열면 화면·마우스가 굳음, 2026-12-04)**: 게임은 DirectInput 마우스를 별도 스레드(0x4B6220 → 0x4B6720)로
  읽는다. 버튼 이벤트가 겹치면('눌린 상태에서 또 눌림'·'뗀 상태에서 또 뗌' — cnc-ddraw 가 마우스가 안 잡힌 동안 이벤트를 지우거나
  DirectInput 버퍼 16개가 넘칠 때) EnterCriticalSection(0x781348) 뒤 Leave 없이 넘어가, 화면 쪽 커서 그리기(0x4B6C80, 25곳에서 부름)가
  영영 기다린다. `arena_games/iop_mousefix.py` 가 그 건너뛰기 4곳(6바이트)을 잠금 푸는 자리 0x4B69E4 로 보낸다.
  `iop_engine._mouse_fix` 가 원본 `iop_diagnostics.launch` 를 감싸 **띄우기 직전에 넣고 끝나면 되돌린다** (리플레이 재생 exe 도),
  `iop_stability.normalize` 도 감싸 원본의 실행 파일 검사·A·B 비교는 원래 파일로 본다. 끄기: arena.json `games.iop.mouse_fix: false`.
  정적 분석으로 찾은 것 — 실제 게임에서 증상이 사라지는지는 사용자 확인 필요. 시험: `tests/test_iop_mousefix.py`.
- 설정은 원본과 같은 `%LOCALAPPDATA%\IOPLauncher\config.json`.
- **공용 NAS 서버 + 홀펀칭 (iopp2p)**: 게임은 WSOCK32 를 직접 쓴다 — 방 = 방장 TCP 4801, 게임 데이터 = 모두가 UDP 4802 로 서로 직접.
  `arena_games/iop_p2p/` = 게임 폴더의 `wsock32.dll` 프록시 (`tools/make_iopp2p.py` 가 rkp2p 엔진 + `glue.c` 로 만듦 — glue.c 만 고친다,
  `--check` 를 테스트가 부름; 빌드 `python arena_games/iop_p2p/build.py`). UDP 4802 는 rkp2p 그대로 홀펀칭·중계, TCP 4801 은 방장이
  서버 방 중계에 등록돼 있으면 서버를 거쳐 접속 (게임에는 서로의 공인 주소로 보이게 getpeername·getsockname·accept 를 맞춤).
  이미 있던 wsock32.dll(IPXWrapper)은 `wsock32_ipx.dll` 로 두고 그쪽으로 넘긴다. `arena_games/iop_holepunch.py` 가 게임 시작 때
  `games.iop.server_ip` 가 공인 주소일 때만 넣고 아니면 원래대로 되돌린다. `p2p_ports = TCP 4801 · UDP 4802`.
- 서버: `deploy/iop-live/` (`iop_nas_server.py` 1.3 = 원본 `iop_server` 로비 + 경기 결과 기록(matches.json) + RKP2 중개 UDP 6307 + 방 중계 TCP 6307 + 파일 목록 TCP 6306 +
  `/healthz` 6308). NAS 에는 방장 게임 폴더가 없어 파일 목록 대신 '비교 안 함'(arena_nas)을 주고, `iop_engine._lenient_compare` 가 알아본다.
  시험: `tests/test_iopp2p.py` (서버는 모든 OS, Windows 에서는 시험 게임 둘이 실제 서버 코드를 거쳐 방 접속·UDP).
- **CD 키**: 인터넷 대전 첫 접속 때 묻는 키는 `BIGBRAIN.DAT`(32바이트: 1 + "IMPACTOFPOWER\0" + 키 16글자 + \0)에 저장된다.
  게임 시작 때 파일이 없으면 만든다 (`iop_holepunch.ensure_key`). 키는 저장소에 넣지 않는다 — Secret `IOP_CD_KEY` → 빌드 때 `arena_games/iop_secret.py`.
- 설치본: NAS `IOP_Win.zip` (arena.json games.iop.setup_url = sharing/WASQj8cDc).
- 자동 반영: `sync-iop.yml`(매시 7분, 위 '원본 새 버전 확인'). 변수 `IOP_AUTO_RELEASE=true` 는 사용자가 켜는 설정.

## 천년의신화 구조 (게임 모듈 2026-12-05 — 사용자 지시 "기존 통합규칙에 맞게 천년의신화 추가")

천년의신화 런처(japanoxx-afk/1000year)는 **C# 화면 + 게임 안에서 도는 엔진(C++ MythReplay.dll)** 이다. 게임 = MMyth.exe V1.070KR
(SHA-256 1b70b78e…). 천년의신화 런처 exe 는 받지도, 실행하지도 않는다.

| 위치 | 내용 |
|---|---|
| `arena_games/mmyth_core/` | 1000year 복사본 (`tools/sync_mmyth.py`, **직접 고치지 않음**). src/ = C# 원본, native/ = 엔진 C++ 소스, compat/ = 실행 파일 패치 레시피(원본·결과 SHA-256 고정), third-party/ = cnc-ddraw, scripts/build.ps1(레시피 ↔ 리소스 이름). `UPSTREAM.json` = 원본 커밋·버전·해시·`ported` |
| `arena_games/mmyth_engine.py` | **C# 이식**: 실행 파일 준비(Core.Prepare — MMyth.<모드>.exe + ddraw.dll·ddraw.ini + `.1000year-*` 표시), 맵 에디터(PrepareEditor), 그래픽 복원, 단축키(Hotkeys), 리플레이 파일(ReplayArchive — 읽기·만들기·맵/참가자/진영), 보관함·세션(Replays — record·play·publish·recover), 게임에 넘기는 환경 변수(ReplayProcess.Start) |
| `arena_games/mmyth.py` | 화면 ↔ 엔진: 게임 시작(리플레이 기록), 해상도 5개, 톱니 메뉴(전체 화면·꽉 채우기·영웅 초상화·마우스 가두기·리플레이 기록·커뮤니티 서버·음량·단축키 설정·그래픽 복원), 리플레이 목록·재생(+ 재생 조절 창), 맵 에디터, 진단 |
| `arena_games/mmyth_loader/` | **엔진 불러오기 DLL** (게임 폴더 `wsock32.dll`, 손으로 쓴 `loader.c` — `build.py`, zig). 아래 '엔진을 넣는 방법' |
| `tools/build_mmyth_engine.py` | 빌드 때 엔진을 MSVC x86 으로 컴파일 → `arena_games/mmyth_bin/MythReplay.dll` (원본 `native/build-replay.cmd` 의 `cl` 줄을 그대로 읽어 씀) |
| `tests/test_mmyth_engine.py` | 복사본 무수정, **이식 계약**(레시피 이름·옛 리플레이 해시·화면 모드·ddraw.ini·엔진이 읽는 환경 변수·리플레이 구조 상수를 원본 글에서 확인), 리플레이 파일, Windows 에서 실제 불러오기 DLL 시험. `MMYTH_GAME_EXE=<원본 MMyth.exe>` 를 주면 레시피 13개를 실제로 적용해 해시 확인 |

- **엔진을 넣는 방법만 원본과 다르다 (백신 규칙)**: 원본 `ReplayProcess.Inject` 는 x86 런처가 OpenProcess · WriteProcessMemory ·
  CreateRemoteThread(LoadLibraryW) 로 게임 프로세스에 DLL 을 넣는다 — 백신이 가장 먼저 잡는 동작이고 64비트 Python 에서는 할 수도 없다.
  통합런처는 게임이 원래 불러오는 `WSOCK32.dll`(이름으로 15개 함수) 자리에 `mmyth_loader` 를 둔다: Winsock 은 모두 그대로 넘기고
  (옆에 `wsock32_org.dll` = 원래 있던 것(IPXWrapper 등)이 있으면 그쪽, 아니면 Windows 것), 환경 변수 `MYTH_ENGINE` 이 있으면
  **게임 창이 뜨고 메시지를 처리하기 시작한 뒤**(원본의 WaitForInputIdle 과 같은 때) 새 스레드에서 `LoadLibraryW(엔진)` — 원본의 원격
  스레드가 하던 것과 같은 호출. 결과는 세션 폴더 `engine.txt`("OK" / "FAIL <오류>") → `mmyth_engine.Game` 이 읽는다 (거부·시간 초과면
  원본처럼 게임을 닫고 알림). `MYTH_ENGINE` 없이 뜬 게임(원본 런처·직접 실행)에서는 아무 일도 하지 않는다.
  실행 파일·엔진은 원본과 같으므로 리플레이(PatchSHA256)·멀티 호환은 그대로다.
- 엔진 DLL 은 `%LOCALAPPDATA%\1000year\Engine\<해시 12자>\` 로 복사해 쓴다 (원본과 같은 곳 — 게임이 쥐고 있어도 통합런처 업데이트를 막지 않는다).
- **자료 위치는 원본 런처와 같다**: 세션 `%LOCALAPPDATA%\1000year\R\<id>`, 보관함 `%LOCALAPPDATA%\1000year\Replays`(+ 게임 폴더 `Replays`),
  음량 `music-volume.txt`, 기록 `launcher.log`. 서로의 리플레이가 보이고 재생된다 (.mythreplay 형식 같음 — 시험이 확인).
  설정(화면 모드·확인란·단축키)은 통합런처 settings (원본 `settings.json` 은 읽지도 쓰지도 않는다).
- 리플레이 저장: 원본은 `--replay-watch` 프로세스를 따로 띄웠다 → 통합런처는 `Game` 의 감시 스레드가 첫 경기가 끝나면(`status.txt` = COMPLETE)
  보관함에 넣고, 못 넣은 것은 다음에 통합런처를 켜거나 리플레이 목록을 열 때 `recover()` 가 마저 넣는다.
- **지운 리플레이가 되살아남 (2026-12-11 사용자 리포트)**: 원본 `Replays.Recover`(= `recover()`)는 `R\<id>` 의 끝난 세션마다 보관함에 파일이 없으면 다시 만든다 →
  보관함에서 지워도 런처를 켜거나 리플레이 목록을 열 때마다 되살아났다 (원본 1000year 런처도 같음). 이제 `publish` 가 세션에 `published.txt` 를 남기고
  `recover` 는 그 세션을 건너뛴다. 표시 전의 세션은 처음 한 번(`R\markers.txt` 없음) 하루 지난 것을 이미 넣은 것으로 표시. 시험 `test_deleted_replay_stays_deleted`.
- 인터넷 대전: arena.json `games.mmyth` `server_host`(akansas.synology.me) · `lobby_port` 6114 · `relay_port` 6116 → 엔진 환경 변수
  (`MYTH_HQNET_*`·`MYTH_RELAY_*`, 엔진 `native/online.h` 가 실행 중인 게임 메모리에 적용 — 실행 파일·hosts 는 그대로). 톱니 메뉴에서 끌 수 있다.
  `mmyth_net.py`·`mmyth_edit.py`(실행 파일을 고치는 방식)는 엔진 방식이 나오기 전 시험용으로, 게임 모듈은 쓰지 않는다.
- **옮기지 않은 것**: 원본 런처 자체 업데이트(통합런처가 대신), `.mythreplay` 파일 연결 등록(레지스트리 — 원본 런처와 겹침), 리플레이 창의
  [파일 열기](통합런처 리플레이 창은 보관함·게임 폴더 목록만).
- **리플레이 자동 업로드 (2026-12-06 사용자 지시)**: `Millennium.uploader()` = `arena_core/replay_upload` (보관함 + 게임 폴더 Replays 의 .mythreplay →
  rtsarena 0.8.0 `POST /api/mmyth/replays`, 서버 경기에 붙임). `worth_uploading` = 파일 머리 JSON 의 `Players`(명령을 낸 자리) 중 이름 있는 사람이 둘 이상.
  게임이 끝나면 `Game.after_exit` 로 바로 한 번, 그 뒤 30초마다. rtsarena `arena/games/mmyth.py parse_replay` (SHA-256 검사, RecordedAt = 기록 시작 UTC → KST).
- **경기 결과(23) 에는 73 00 으로 답해야 한다 (서버 1.10, 2026-12-06)**: MMyth.exe 경기 뒤 화면(0x4AD820)은 23 을 3초마다 다시 보내고 73/71 을 받아야
  멈추고 로비(0x132)로 돌아간다 — 21 은 보고가 끝난 뒤에야 보낸다. 1.9 까지는 73 을 21 에만 답해 경기 뒤 로비로 못 돌아갔다. 1.10 은 23 마다 73 +
  방 나가기 처리 + 로비 채팅 안내('전적에 기록했습니다: 승리' / 무효 까닭).
  **무효(03)는 게임이 정한다**: 승리는 1700틱·패배는 1500틱(50 ms → 약 1분 25초·1분 15초) 이하, 기권해 나간 사람(0xCED8E8)·관전은 03
  (0x4727D0·0x4716F8). 2026-12-06 시험 경기(1530틱)는 그래서 승리 쪽이 무효였다.
- **명령 단추 단축키 (2026-12-06 사용자 지시 '사수 O → H')**: 전투 명령 단추 = 0x7A12C0 의 16바이트 표 (+6 단축키 VK, +7 소문자, +8 이름 글),
  0x420AC0 이 한 번 채운다 (`420A50(종류, 아이콘, 플래그, 키, 소문자, &이름, 0)`). 이름 = text.dat 12000 + 100×번호 (포인터 표 0xCA1B3C).
  엔진 `native/button_keys.h` 가 사수(22번, 이름 13700)를 표와 채우는 push(0x420CEE) 둘 다 O → H (원래 값일 때만). 격려 설정(43번)도 H 라
  두 단추가 함께 있는 부대는 키로 앞의 것만 눌린다. 시험 `test_hold_position_key_on_the_real_game` (`MMYTH_GAME_EXE`).
- **HUD 세로 가운데 · 빨간 막대와 테두리 맨 아래 가운데 (2026-12-06 사용자 지시, 1000year 8a31d12)**: 넓은 화면 모드(800×600·1024×768·1280×720) 레시피만.
  HUD 를 DY=(H-480)/2 에 두고(0.3.1 방식 — 0.3.2 에서 막대 띠가 화면 가운데 떠 보여 되돌렸던 것), 배경 Blt 를 셋으로 나눠 막대 테두리(원본 x 0..519,
  y 461..479)를 ((W-520)/2, H-19) 에, 막대는 그 안 (+6, +7). 배경 파일 `fnt\pannel.spr` 는 그대로 (게임 폴더에 파일을 만들지 않는다).
  투명 픽셀 판정도 테두리·HUD 빈 띠에 맞춤. 예전 실행본은 `replay-{hd,wide,svga}-0.7.5.json`(LegacyHD075 등). 실제 화면 확인 전.
  톱니 `HUD 배치` (settings `hud` = centered 기본 / classic, 2026-12-06 사용자 지시): classic 이면 `mmyth_engine.CLASSIC_HUD` = 0.7.5 레시피로 실행
  (게임 규칙이 같아 섞여 멀티 가능). 리플레이 재생은 이 설정과 상관없이 기록한 실행본. 원본 1000year 런처에는 이 선택이 없다.
  HUD 를 옮기자 원래 HUD 에 가려 있던 게임 로고(스프라이트 23 = fnt\imjin2.spr, 0x46C22E 가 (W-80, [CA106C]-33-40) 에 그림)가 오른쪽 아래에 보였다 →
  개선된 HUD 레시피에서 그 호출만 NOP (1000year 3eed309). 1.0.40 의 첫 개선 HUD 실행본은 `replay-*-0.7.5-hud.json`(Legacy*075H).
- **리플레이는 보는 사람의 해상도로 (2026-12-06 사용자 지시)**: 원본 런처는 기록한 해상도(실행본)로만 재생한다 → 640×480 으로 기록한 경기는 원본 해상도로 보였다.
  0.6.12 부터 모든 해상도가 같은 게임 규칙이고 다른 해상도로 기록한 리플레이도 끝까지 같은 상태로 재생된다 (1000year analysis/SYNC.md, 실제 게임 확인)
  → `mmyth_engine.replay_view` 가 기록 실행본이 속한 규칙 묶음(`RULE_SETS` — 지금·0.7.5·0.7.5H / 0.7.1 / 0.6.12)에서 지금 고른 해상도·HUD 의 실행본을 고른다.
  묶음에 없는 옛 기록(0.6.11 원본·0.6.0 넓은 화면)은 기록 그대로. **레시피를 새로 만들어 게임 규칙이 바뀌면 묶음을 새로 나눌 것** (옛 실행본은 그 묶음에 남긴다).
- **리플레이에서 모든 참가자의 장수 등장·퇴장 알림 (2026-12-06 사용자 지시, 1000year 0dc8504)**: 장수 생산(45E8ED)·전사(40E559) 때 초상화·이름·대사 알림(453280)은
  원래 '내 장수'(소유자 +76 == [CBDC3C])만 보여 리플레이에서는 기록한 사람 것만 나왔다 → 재생 때만 그 분기를 NOP. 실제 경기에서도 PC 마다 따로 도는 화면 처리라
  게임 진행과 무관 (`tests/test_hero_notice.py` in 1000year — 건너뛴 코드는 알림 함수만 부르고, 닿는 133개 함수가 난수를 쓰지 않음). 실제 게임 확인 전.
- **한글 ID (2026-12-06 사용자 지시)**: 게임의 ID·암호 검사 0x4AE6E0 은 한글 분기가 있는데 맨 앞 `test al,0x80 / jne 실패`(0x4AE6EE)가 모든 상위 바이트를
  막아 '숫자, 영문만…' 이 떴다. 엔진 `online.h onlineKoreanNames` 가 그 4바이트를 NOP (실행 파일은 그대로).
  서버 1.11: 글자를 EUC-KR 이 아니라 **CP949** 로 읽고 쓴다 — 게임 검사는 확장 한글(똠·햏 등, 앞 바이트 0x81~0xA0)도 통과시키는데
  EUC-KR 로는 못 읽어 이름이 깨졌다 (Python euc-kr 은 그런 글자를 8바이트 조합형으로 써서 게임이 못 보여 준다). 시험 `test_extended_hangul_name`.
- **HUD 우클릭 취소 (2026-12-06 사용자 지시, 1000year f82aeda `native/hud_cancel.h`)**: 유닛·연구 단추 우클릭 = 그 단추 명령 + 오른쪽 비트(A6EF84|=4)
  → 패킷 flag 1 → 생산 분기 461784 가 건물 예약 목록(+0x41C, 12바이트, 개수 +0xF0, 최대 20)에서 그 종류 하나를 빼고 값을 돌려준다(439590).
  ① 레시피의 랠리 hook(46CCF0)이 같은 프레임에서 HUD 단추 뒤에 돌아 그 명령을 랠리로 덮어썼다 → 엔진 `rallyGate`: 걸린 명령이 없거나 커서 기본 명령(A6EF84==8)일 때만 랠리.
  ② 원래 439590 은 **맨 앞**(생산 중인 것)을 뺀다 → `cancelLatest`(4617CA 호출 교체)가 **맨 뒤**를 빼 대기 중인 예약부터 취소.
  ②는 시뮬레이션 규칙이라 모두 같은 엔진이어야 한다 (재생에도 적용). 실행 파일·레시피 해시는 그대로.
- **채팅 @멘션 (2026-12-06 사용자 지시)**: 글에 '@내 닉네임' 이 있으면 창이 열려 있어도 트레이 풍선으로 알림 (`chat.mentions`, `Tray.notify` — 아이콘이 없으면
  잠깐 띄웠다가 15초 뒤 거둠). 채팅 창을 보고 있을 때만 빼고, 설정 `mention_notify`(기본 켬). 채팅 창에서 '@닉네임' 부분만 강조(나 = 금색 바탕, 다른 사람 = 파란 글씨 — `chat.tag_spans`), 접속자 목록을 두 번 누르면 '@닉네임 '.
  입력 칸에 '@' 를 치면 접속자 고르기 목록(`chat.complete_candidates` — 친 글자로 시작하는 이름 먼저), ↑↓ 로 고르고 Tab·Enter·클릭으로 채움.
  Esc 는 열린 것부터 하나씩 닫는다: @목록 → 접속자 목록 → 채팅 창 (`ChatWindow._escape`).
- **에러리포트 게임 고르기 (2026-12-06 사용자 지시)**: `ReportDialog` 맨 위 '어느 게임인가요?' 드롭박스 — 기본 = 지금 보고 있는 게임 창의 게임, 바꾸면 진단·리플레이 목록이 그 게임으로.
- **나가기로 끝낸 인터넷 대전도 스코어보드 (2026-12-09 사용자 지시, 1000year a89dae1)**: 게임 메뉴의 나가기(41E268 → 명령 0x55, 20틱 뒤 46C6C7 → 472F20)는
  인터넷 대전이면 결과만 적고 곧바로 경기 뒤 로비(0x140)로 가 스코어보드를 건너뛰었다. 승리·패배는 0x1C(472770) → 0x1D(4727D0: 스코어보드 439CC0, 그 뒤 같은 결과 계산 → 0x140) 로 간다.
  엔진 `online.h onlineScoreboard` 가 472F33 을 A6EF5C=0 · 다음 상태 0x1C 로 (오프라인 나가기 472E90 과 같은 길). 결과·전송은 같다 (1500틱 정각만 무효 쪽). 남은 사람이
  승리 판정을 받으면 원래대로 스코어보드. 실제 게임 확인 전. 시험 1000year `tests/test_leave_scoreboard.py EXE`.
- **장수 초상화 막대를 장수 등장 알림 아래에 (2026-12-09 사용자 지시)**: 알림(4532B0)은 그리기 3단계(46BEA0, 46C368)에서 그리는데 막대는 마지막 단계(observerHud)에서 그려 알림을 덮었다.
  `installHeroLayer` 가 46C353 호출(452AB0 '알림 있나')을 `heroLayer` 로 바꿔 그 직전에 막대를 그린다. 시험 1000year `tests/test_hero_layer.py EXE`.
- **승리·패배 배너 가운데 · 장수 초상화 막대 맨 아래 · 새로운 이야기 지도 (2026-12-15 사용자 지시, 1000year c0315a4 `native/menu_fixes.h`)**:
  ① 배너(yfnt\\winlogo·loselogo.spr, 448750 이 4487EC·44881F 에서 (0,0)에 그림)를 ((W-w)/2,(H-h)/2) 로 — 화면 크기 115E2FC/115E300.
  ② 초상화 막대를 46C353(등장 알림 직전) 대신 **46C1A1**(466520 = GDI 채팅·알림 글 직전, 표면 잠금 풀린 자리)에서 그려 채팅·HUD·등장 초상화가 모두 그 위에.
  ③ 새로운 이야기(상태 0x0F, 41B3D0)의 지도는 위치 4E6608(0/-640/-1280/-1920)을 속도 4E9AF8(누르는 동안 프레임마다 ±1, 떼면 프레임마다 감소)로 민다 →
  이동 거리가 프레임 수의 제곱이라 요즘 PC 에서는 한 번 눌러도 2부를 지나쳤다. 41B6E9 의 41BA80(속도) 호출을 `stageScroll` 로 바꿔 한 번 누르면 640(0.3초, 시계 기준),
  누르고 있으면 0.6초 뒤 다음 장. 모두 원래 바이트일 때만, 화면·메뉴 입력뿐. 시험 1000year `tests/test_menu_fixes.py`·`test_hero_layer.py` (원본 + 레시피 실행본 18개). 실제 게임 확인 전.
- **대기실에서 플레이어 색 고르기 (2026-12-24 사용자 지시 '멀티 팀색상 변경, 모두 같게 보임, 로비에서 자연스럽게', 1000year dd51414 `native/team_colors.h`)**:
  유닛 그림은 소유자 색을 팔레트 237~239 로 칠하고, 자리별 256바이트 변환표 `4D893C + 자리×256`(237~239 만 다름: 0 파랑 237 · 1 빨강 234 · 2 주황 219 ·
  3 보라 222 · 4 청록 225 · 5 노랑 228 · 6 초록 231 · 7 흰색 216)과 시작할 때 한 번 만드는 표 셋(밝기 9단계 `64CD00`, 강조 `4E9B00`·`4EA300`), 미니맵 점(`4172E0` 의 즉값 8개)으로 그린다
  — 시뮬레이션은 읽지 않음. 엔진이 시작 때 값의 사본을 두고 자리 s 에 색 c 의 세 칸을 그대로 옮긴다.
  대기실(상태 5, `43B280` 들어옴 / `43B6A0` 한 프레임 — 혼자하기 설정도 같은 화면) 배경 `yfnt\titlelobby.spr` 에 이미 '색' 열(점 8개, (176, 41+24×줄))이 있다 → 그 점을 누르면
  방에서 아무도 안 쓰는 다음 색으로, 그 색의 점 그림을 자기 줄에 복사해 보여 준다 (자기 줄, 방장·혼자하기는 컴퓨터 줄도).
  **모두 같게**: 방장이 표를 갖는다. 모르는 종류의 글은 게임이 오류 창을 띄우므로(`487D02`) 새 종류를 만들지 않고 게임의 핑(0x108, 16바이트)에 12바이트를 덧붙인다 —
  방장 → 모두(바뀔 때 보장 전송 + 1초마다), 참가자 → **방장에게만** 요청(모두에게 보내면 옛 게임들이 남의 시계로 퐁을 보내 방장의 핑 평균 = 명령 지연이 틀어진다).
  이 코드가 없는 게임은 그냥 핑으로 처리한다. 방장이 옛 버전이면 점이 눌리지 않고 모두 원래 색, 옛 버전 참가자는 자기 화면만 원래 색.
  방에 들어올 때·뒤로 나갈 때 원래 색으로, 시작하면 그 전투 동안 유지하고 전투가 끝나면 원래 색으로 (`teamcolor::tick`, 메인 루프).
  리플레이는 아직 원래 색으로 재생된다 (색을 기록하지 않음). 시험 1000year `tests/test_team_colors.py [--room titlelobby.spr] EXE…` (원본 + 해상도 실행본 3개 주소, 실제 그림으로 점 범위, 색 규칙),
  통합런처 `test_engine_team_colors`. **실제 게임 확인 전** (점 그림·클릭·두 대 동기화 모두).
- **리플레이에서 다른 플레이어·컴퓨터 건물의 생산·연구 진행 (2026-12-29 사용자 지시, 1000year b5bf61a)**: 유닛 하나를 고르면 선택 단계가 `424760`(46C303) → `407A70` 으로
  그 유닛의 패널을 그리는데, 세 부분은 소유자(+76)가 [CBDC3C] 일 때만 그린다 — `407D30`(건물이 만들고 있는 유닛·연구·업그레이드의 아이콘·게이지·이름, 407D6C),
  `408340`(태우고 있는 유닛 아이콘, 40836C), `407AF0`(건물의 움직이는 부분, 407B01). 그래서 리플레이에서는 기록한 사람 건물에서만 보였다 → 재생 때만 세 분기를 NOP (원래 바이트일 때만).
  읽고 그리기만 한다 (세 함수는 패널에서만 불리고, 닿는 75개 함수가 난수를 쓰지 않음 — 1000year `tests/test_replay_panel.py EXE`). 통합런처 시험 `test_engine_shows_every_players_production_in_replay`.
  **실제 게임 확인 전.** 오른쪽 아래 명령 단추 칸은 그대로다 (기록한 사람 기준).
- **리플레이가 간헐적으로 저장되지 않음 (2026-12-29 사용자 리포트)**: 엔진은 게임을 한 번 켜면 **첫 전투만** 기록했다 (`finish()` 가 `completed` 를 세우고 그 뒤 `advanceHook` 이 그냥 넘김) →
  로비에서 게임을 끄지 않고 한 둘째 판부터는 리플레이가 없었고, 런처는 아무 말도 하지 않았다. 그 밖의 경우: 엔진이 `status.txt` 에 `ERROR: …` 를 적고 멈춤, 경기 도중 게임이 꺼짐(`RECORDING n 틱` 그대로).
  엔진: 기록이 끝나면 다음 전투의 첫 틱에 `nextRecording()` 이 `<세션>-2, -3 …` 폴더를 만들어(identity.json 복사 + RecordedAt = 지금) 다시 기록한다 (`recordRoot`).
  통합런처: `Game._watch_recordings` 가 게임이 떠 있는 동안 끝난 세션마다 보관함에 넣고(`follow_sessions`), 게임이 끝났을 때 저장되지 않은 기록은 까닭을 상태 줄에 알린다(`recording_problem` — READY 는 알리지 않음).
  진단 리포트 '천년의신화 리플레이 기록 상태'(`recordings_report` — 최근 세션 20개의 상태·파일 크기·보관함에 넣었는지 + 런처 기록의 저장 문제 줄). 전용 런처는 다음에 켤 때 `Recover` 가 나머지 폴더를 넣는다.
  **실제 게임 확인 전** (엔진은 clang 문법 검사와 CI 의 MSVC 빌드까지만). 리포트가 오면 그 칸의 상태로 가른다.
- **전적 사이트의 최근 경기에 리플레이가 없음 (2026-12-30 사용자 리포트, 사이트 기록으로 확인)**: ① 12-29 저녁 같은 두 사람의 다섯 판 중 21:30 첫 판만 리플레이가 있고 22:02~23:05 네 판은 없다 =
  위 '첫 전투만 기록' (엔진 고침은 v1.0.66 부터). ② 12-26 은 리플레이가 서버 경기에 붙지 못하고 '결과 미확인' 경기로 따로 생겼다: 서버 기록은 방의 4명, 리플레이 참가자는 명령을 낸 2~3명(인원 수가 같아야 잇던 규칙),
  게다가 RecordedAt 이 게임을 켠 때라 '기록 시각 + 길이' = 끝 시각이 로비에 머문 만큼 이르다. → rtsarena 0.9.8 `Store._loose_record`(mmyth `LOOSE_LINK`: 리플레이 사람들이 모두 들어 있고 서버 시각이
  [끝 - 3분, 끝 + 45분] 인 가장 가까운 기록, 그 경기에 길이가 90초 넘게 다른 리플레이가 이미 있으면 건너뜀) + `relink_replays`(동기화 때 따로 남은 리플레이 경기를 서버 경기로 옮김).
  통합런처 `battle_start`: 보관함에 넣을 때 RecordedAt 을 전투 시작(initial.dat 시각, 12시간 안에서 더 늦을 때)으로 — 둘째 판부터는 엔진이 이미 시작 시각을 적는다.
  전용 런처로만 한 경기는 올리는 기능이 없어 리플레이가 없다.
- **진영 = 고구려·백제·신라·고려 (2026-12-31 리포트 20261230-141758-bf0bfb '고려인데 고구려로 표기')**: 플레이어 표(B137BC, +0)의 코드는 1 고구려 · 2 백제 · 3 신라 · **4 고려** (6 관전) —
  고려는 V1.06 '왕건 패치' 가 넣은 나라(text.dat 62100, MMyth.exe 0040F234·0040F30B·0040F5F5 가 코드 4 에 고려 장수를 준다)이고 고구려와 같은 일꾼·영웅(종류 23·7·49)으로 시작한다.
  예전에는 4 를 '랜덤' 으로 읽고 시작 유닛으로 진영을 정해 고려가 모두 고구려로 나왔다 (사용자 PC 리플레이 13개: 코드 4 인 자리 다섯 모두 고구려 유닛). '랜덤' 은 전투가 시작할 때 이미 실제 코드로 바뀌어 있다.
  고친 곳: 1000year `ReplayArchive.Nation`(1d4e602) · 통합런처 `mmyth_engine._nation` · rtsarena 0.9.9 `mmyth.RACES`(넷째 = 고려, 번호 3) + `RACE_REFRESH`(올라와 있는 리플레이의 진영을 한 번 다시 읽음).
- **'Registry information is invalid / quit the program and execute _inmmcnf.exe' 창 (2027-01-02 리포트 20270102-012329-b2e606·20270102-004018-27411d)**: MMyth.exe 도 `_INMM.dll` 을 불러온다
  (import 표; 게임 폴더에 `_inmm.dll`·`DOOGIE\_inmm.reg`·`DOOGIE\_inmmserv.exe`). 통합런처로 설치한 PC 는 DGGL 이 넣어 주던 레지스트리(HKCU\Software\irori\_inmm.dll)가 없거나 덜 적혀 있다.
  그 창이 떠 있는 동안 게임 창이 메시지를 돌리지 못해 엔진도 붙지 못한다 ('엔진 연결 실패: timeout'). `Millennium._music_registry` 가 게임·리플레이 시작 전에 `iop_inmm.ensure` (임팩트 오브 파워·삼국통일과 같은 처리),
  진단 리포트에 배경음악 줄. 시험 `test_music_registry_is_filled_before_the_game`. **_INMM.dll 을 쓰는 새 게임은 처음부터 이 처리를 넣을 것.**
- **HUD 그림 (.spr, 2026-12-06)**: 머리 u32 9·너비·높이·프레임 수, 0x4C0 프레임 오프셋 표, 자료는 0xBF4 부터. 줄마다 `FE n` = 투명 n칸, 그 밖 = 팔레트 번호
  (0x4B0F50 그리기 함수). 전투 팔레트 = pal\myth.pal (6비트). 전투 HUD 본판 = fnt\pannel.spr (640×480). 초록 = 플레이어 색 자리.
- **실제 게임으로 확인하지 못한 것**: 통합런처로 띄운 게임에서 엔진이 붙는지(불러오기 DLL 은 Windows CI 에서 시험용 게임·엔진으로만 확인),
  아래 서버·중계·입력 칸 배율.
- 자동 반영: `sync-mmyth.yml`(매시 27분, 1000year `src/Core.cs` Version 비교). 엔진(C++)·레시피만 바뀐 버전은 그대로 통과하고,
  C# 이 바뀌면 이식 계약이 실패해 이슈로 알린다 → 이식을 맞추고 `python tools/sync_mmyth.py --mark-ported`.
  변수 `MMYTH_AUTO_RELEASE=true` 는 사용자가 켜는 설정.
- 아이콘(`icon_mmyth*.png`)·대표 그림(`hero_mmyth_*.png`)은 사용자가 준 게임 원본 아이콘(32×32)·메인 화면(640×480)이다 (2026-12-05).
- 설치본: NAS (arena.json `games.mmyth.setup_url` = sharing/DwoKa400W), 기본 폴더 `Downloads\rtsarena\MMyth`.

### 천년의신화 서버·중계 (2026-12-05 사용자 지시: 서버·멀티부터)

- **서버** `deploy/mmyth-live/app/mmyth_nas_server.py` 1.13: HQnet 로비(**TCP 6114** — 게임 원래 포트 6112 는 같은 NAS 의 태조왕건 서버가 써서
  `address already in use` 로 뜨지 못했다(2026-12-05). 게임 쪽 포트도 `mmyth_net` 이 6114 로 바꾼다; 게임 안 '인터넷 대전') + 전적 `data/matches.json`
  + `/healthz`·`/matches.json`(6113). 규약은 Jeongyong-park/hqnet-server(다른 분의 비공개 저장소)의 `docs/protocol.md` 를 참고해
  새로 썼다 (사용자 지시 — 그 저장소의 코드는 복사하지 않는다). 패킷 = `[길이 LE 2][XOR][data]`. 로그인 뒤 보내는 순서
  63 → 74 → 76 → 75 → 08 → 68 (63 이 76 보다 먼저), 사용자 목록은 보는 사람 자신이 맨 끝, 패킷은 4096바이트 이하,
  방 목록의 방장 IP 는 4바이트를 뒤집어서.
  **방 목록 항목(27바이트) = 이름 20 + 상태 + 비밀번호 있음(0·1) + IP 4 + 종류** — MMyth.exe 방 목록 화면(0x4A9420~)은 고른 방이
  대기 중이고 종류가 맞을 때만 **[참가] 단추**를 그린다 (방을 고른 뒤 그 단추로 들어간다 — 더블클릭은 없음): 비밀번호 없는 방 =
  종류 0x0D·0x0E(천년의신화 값), 비밀번호 방(비밀번호 칸이 켜짐) = 0x0B·0x0C. 1.4 까지는 21번째 바이트에 최대 인원, 종류에
  조선의반격 값 0x0F 를 보내 단추가 안 나와 아무도 방에 못 들어갔다 (2026-12-05 사용자 화면 → 1.5). 08 의 세 번째 값 = '총 개설방 수'
  (0x49F800), 둘째는 경기 중인 방 수로 보낸다. 경기 결과 23 (01 승·02 패·03 무효) → 방 단위로 matches.json.
  시험 `tests/test_mmyth_server.py` (게임 흉내 클라이언트). **실제 게임으로는 아직 확인하지 못했다.**
- **만든 방이 다른 사람 화면에 처음엔 안 보임 (2026-12-26 사용자 리포트 → 서버 1.13, 원인은 좁히기만 함)**: 게임의 방 목록 처리(MMyth.exe 0x4A0DB0)를 읽어 보니
  ① 방 하나 추가·삭제(75 01·02)는 '전체 목록을 받았다' 표시(로비 객체 0xF6F060 +0x384)가 있을 때만 받아들이고, 없으면 버린 뒤 27(다시 요청)을 보낸다 —
  그 표시는 경기 뒤 화면들의 시작(0x49E4D0 — 0x4AD75A·0x4ADC07)에서 지워진다 ② 추가(0x4A12C9)는 **방장 주소가 같은 줄을 덮어쓴다** (같은 공유기 뒤 두 방은 하나만)
  ③ 경기·방에서 돌아오는 화면이 목록 상자들을 스스로 비운다(0x4ADFAF·0x4AE0DE) — 1.12 까지는 목록을 73 **앞에** 한 번, 그것도 서버가 아직 그 사람을 방 안으로 볼 때만 보냈다
  (방장이 먼저 나가 방이 닫힌 뒤에 온 21·23 에는 73 뿐). 어느 것이 실제 원인인지는 서버 기록 없이 확정하지 못했다.
  서버 1.13: 전체 목록(75 00 — 언제나 받아들이고 고른 줄도 지킨다)을 **방이 바뀐 1초 뒤 모두에게**, **로비로 돌아온 사람에게 1.5초·5초 뒤**(사용자 목록 76 포함),
  **방이 있는 동안 15초마다** 다시 보낸다 (`Lobby.games_changed`·`refresh_returned`·`refresh_all`, 방 안에 있는 사람은 빼고). 'ROOM created' 기록에 그때 로비에서 보던 사람 이름.
  시험 `test_whole_room_list_follows_every_change`. 실제 게임 확인 전 — 그래도 안 보이면 NAS `mmyth-live` 기록의 그 줄을 본다.
- **접속 주소** `arena_games/mmyth_net.py`: 실행 파일의 로비 이름(20바이트 칸 = akansas.synology.me 19글자)·예비 IP 2곳을 바꾸고,
  채팅 이름(16바이트 칸이라 도메인이 안 들어감)은 그 주소를 쓰는 `push`(0x9F9B9)를 로비 이름으로 돌린다. 포트는 `push 6112`
  2곳(0x9E435 로비·0x9F218 채팅)을 6114 로. hosts 를 고치지 않는다.
  원본·1000year 실행본(Wide/HD/SVGA/Portable) 모두 같은 위치. 시험 `tests/test_mmyth_net.py`.
- **입력 칸** `arena_games/mmyth_edit.py` (2026-12-05 — 인터넷 대전 화면에서 이름·암호 칸이 어두운 상자로만 보이고 글자가 안 보임):
  게임은 이름·암호·채팅을 진짜 Win32 `Edit` 자식 창으로 받고 매 프레임 `MoveWindow` 로 게임 좌표에 놓는다 (0x4A4EA0).
  cnc-ddraw 아래에서는 ① 게임 창에 WS_CLIPCHILDREN 이 없어 렌더러가 Edit 를 덮어 그리고 ② 화면을 늘려도 Edit 는 원래 좌표·크기다
  (cnc-ddraw 는 "Edit" 를 자식 창 처리에서 빼고 AoE2 용으로 하나만 맞춘다). → 게임 창 스타일 `push`(0x71599)에 WS_CLIPCHILDREN,
  `call [MoveWindow]`(0xA4EC0)를 새 섹션 `.arena` 의 코드로: 실제 창 크기(GetWindowInfo — GetClientRect 는 cnc-ddraw 가 hook=3 으로 바뀌어 GetProcAddress 로 받아도 가짜다) / 게임 해상도
  (게임 import 의 GetSystemMetrics = cnc-ddraw 가 바꿔 준 값) 비율로 위치·크기·글꼴을 맞춘다 (ddraw.ini `maintas`·`boxing` 이면 검은 띠만큼 밀기).
  배율 1 이면 원래 MoveWindow. 코드 = `arena_games/mmyth_edit_src/edit.c` → `python tools/make_mmyth_edit.py` (zig, 위치 무관 코드)
  → `mmyth_edit_blob.py` (**직접 고치지 않음**). 시험 `tests/test_mmyth_edit.py` (Unicorn 으로 기계어 실행, Windows API 는 흉내).
  입력 칸이 보이는 것은 실제 화면에서 확인(2026-12-05), 배율 맞춤은 GetWindowInfo 로 고친 뒤 아직 확인 전.
- **전적 사이트** rtsarena 0.5.0 `arena/games/mmyth.py` (`MMYTH_MATCHES_FILE`, `MMYTH_ONLINE_URL` compose 기본값). 리플레이 업로드는 아직.
- **경기 연결 = DirectPlay TCP/IP → 서버 중계 (mmp2p, 2026-12-05 사용자 지시 "공유기 사용자도 플레이 가능하도록")**:
  DirectPlay(dpwsockx.dll)는 참가자마다 TCP 2300~ 을 열고 UDP 2350~ 을 묶어 **서로에게** 접속한다 (방 찾기 = 방장:47624 로
  UDP+TCP → dplaysvr.exe 가 방장 게임의 UDP 소켓으로 넘김 → 방장이 참가자의 TCP 포트로 접속해 답함; 보장 글 = 보내는 쪽이
  상대 TCP 포트로 접속(연결 하나는 한 방향); 비보장 글 = UDP 직접 — CI 에서 실제 dpwsockx 의 Winsock 호출을 기록해 확인).
  방장뿐 아니라 참가자도 들어오는 연결이 필요하고 TCP 위주라 라크무식 UDP 홀펀칭으로는 안 된다 → **모두 서버로 중계**한다.
  - `arena_games/mmyth_p2p/mmp2p.c` (→ `build.py` → mmp2p.dll, 게임 폴더에 `mmp2p.ini` [mmp2p] server·port·log 와 함께):
    dpwsockx 의 import 표에서 Winsock 9개(socket·bind·connect·accept·getpeername·sendto·recvfrom·ioctlsocket·closesocket)를 받는다.
    서버에 조종 연결 → **가상 IP 10.207.x.y** 를 받고 DirectPlay 는 서로를 가상 IP 로만 안다 (주소는 받는 쪽이 '연결해 온 주소'로
    채우므로 accept·recvfrom 이 돌려주는 주소만 맞추면 된다). sendto(방장:47624) → 서버 `ENUM`, 방장 쪽은 dplaysvr 처럼
    머리(b0fa→b0ca, 주소 = 보낸 사람 가상 IP)를 고쳐 자기 UDP 소켓에 넣는다. connect(가상 IP) → 그 소켓을 서버에 붙이고 `OUT`,
    받는 쪽은 `IN` 을 받아 `ACC` 연결 + 127.0.0.1:<게임 listen 포트> 를 잇는다. UDP 는 서버가 감싸 전달.
    서버에 못 붙으면 아무것도 바꾸지 않는다 (원래 DirectPlay). 기록 = 게임 폴더 `mmp2p.log`.
  - 불러오기: 게임 실행 파일의 `.arena` 코드(`mmyth_edit_src/edit.c` prepare — 인터넷 대전 화면에 처음 들어올 때)가
    `LoadLibrary("mmp2p.dll")` + `mmp2p_start()`. DLL 이 없으면 원래대로.
  - 서버: `mmyth_nas_server.py` 1.4 `Relay` — **TCP+UDP 6116** (공유기에서 NAS 로 전달). `/healthz` 의 `relay`.
  - 방장 주소: 로비 서버가 본 접속 주소 = 중계 서버가 본 주소 (같은 PC·같은 서버라 같다) → `ENUM <그 주소>` 를 그 주소에서
    붙은 게임 모두에게 준다 (같은 공유기 뒤에 여럿이면 방장만 답한다).
  - 시험: `python arena_games/mmyth_p2p/test/run.py` — **실제 DirectPlay** 로 방장 1 + 참가자 2 (`test/dptest.c`, 게임과 같은
    IDirectPlay4A·세션 플래그)가 진짜 서버 코드를 거쳐 방 찾기·들어가기·TCP·UDP·참가자끼리. `.github/workflows/mmyth-p2p.yml`
    (windows-latest 에서 `dism /enable-feature DirectPlay`, 관련 파일이 바뀔 때만). 서버 쪽 규약은 `tests/test_mmyth_server.py` RelayTest.
  - **방에 못 들어감 = 대개 한쪽 게임이 중계에 안 붙음 (2026-12-05 실제 기록)**: 참가자 `mmp2p.log` 에 `ENUM <방장 주소>: 중계를 쓰는 게임 없음 → 직접`
    이 되풀이되고 게임은 "방장이나 이용자의 통신 상태가 고르지 못합니다. 시도중"을 보인다. 중계는 **양쪽 모두** 엔진이 있어야 한다
    (통합런처 1.0.26+ 또는 1000year 런처 0.7.5+; 시험용 `MMyth.Online.exe` 만 받은 사람은 로비는 되지만 중계가 없다).
    서버 1.6: 그런 방에 들어가려 하면 참가자·방장에게 로비 채팅으로 안내(`Lobby.JOIN_NOTICE`·`HOST_NOTICE`, 방을 만든 8초 뒤에도 방장에게),
    로비 주소와 중계 주소가 다른 방장(통신사 공유 주소)은 `Relay.enum_targets` 가 '짝 없는 중계 접속'으로 찾아 보낸다. `/healthz` relay 에
    `addresses`·`enum_misses`·`enum_orphans`.
  - 통합런처 쪽 알림 (v1.0.29~): `mmyth_engine.Game._watch_relay` 가 세션 `mmp2p.log` 를 따라 읽어 상태 줄에 알린다 (`RELAY_NOTICES` —
    중계 연결됨 / 서버에 붙지 못함 / 방장이 중계에 없음 / DirectPlay 꺼짐). 게임 시작 때 `directplay_installed()`(SysWOW64 `dpwsockx.dll`)가
    아니면 알리고 Windows 기능 창(OptionalFeatures.exe)을 열어 준다 — 켜는 것은 사용자. 진단 리포트에도 들어간다.
    양쪽 다 통합런처인데 방장이 중계에 안 붙은 사례(2026-12-05)의 원인은 방장 PC 기록을 받아야 안다 (DirectPlay 꺼짐 의심).
  - **방장이 그 판 내내 중계에 없던 원인 (2026-12-05 고침)**: 예전 mmp2p 는 게임이 소켓을 처음 쓸 때 **한 번만** 서버에 붙어 보고, 실패하면
    (DNS·일시적 끊김) 방장의 UDP 포트도 등록하지 않아 그 판 동안 ENUM 을 못 받았다. 지금은 `mmp2p_start` 때 `connector_thread` 가
    바로 붙고 끊기거나 실패하면 5초마다 다시 붙으며, 게임의 UDP 포트는 서버 연결과 상관없이 기억했다가 붙는 즉시 등록(`register_udp_ports`)한다.
    실패 까닭(주소를 찾지 못함·TCP 연결 안 됨·응답 이상)을 기록한다. 통합런처는 중계 서버를 **푼 IP** 로 넘긴다(`online()["relay_host"]`).
    CI `run.py late` = 서버가 늦게 뜰 때 방장이 다시 붙어 참가자가 들어오는지.
    **문제 보내기**에 '천년의신화 경기 중계 기록 (mmp2p.log)' 칸 — 최근 5개 세션, 맨 위 `relay_summary` 한 줄(시작·DirectPlay 연결 수·중계 연결/실패·UDP 등록·방 찾기)
    + `fold_repeats`(바로 앞 4줄 안에 나온 줄은 접음 — 방 찾기는 두 줄이 번갈아 수백 번) (2026-12-05 사용자 지시).
    리포트를 보낸 뒤 창에 [번호 복사] 단추 (`arena.report_sent`).
    리포트 맨 앞 칸 'Windows DirectPlay 확인' (`mmyth_engine.directplay_report` — dpwsockx.dll 판정 + SysWOW64 DirectPlay DLL·Windows 기능 선택값·CLSID_DirectPlay 등록, winreg 로 읽음).
    ⚠ 엔진은 `CoCreateInstance(CLSID_DirectPlay)` 가 **성공해야** mmp2p 를 시작한다 (`online.h onlineCreate`) → Windows DirectPlay 가 꺼진 PC 는
    mmp2p.log 자체가 없다. 2026-12-05 19시 시험에서도 상대(58.29.97.183)는 1.0.30 인데 중계에 한 번도 안 붙음 — 가장 유력한 원인. 서버 1.7 안내 글에 DirectPlay 를 넣었다. 1000year `native/mmp2p.c` 에도 같은 내용 (a608803).
  - **게임 폴더의 dpwsockx.dll (IPXWrapper — DGGL 판 게임 폴더) 때문에 방장이 방 찾기를 못 받음 (2026-12-05 상대 리포트)**: DirectPlay 는
    'dpwsockx.dll' 을 게임 폴더에서 먼저 찾는다 → 대체본이 올라오면 mmp2p 가 Winsock 9개 중 일부만 잡아(`Winsock 함수 5개`, `UDP 등록 0번`)
    중계에는 붙어도 방장 UDP 를 등록하지 못한다 → 참가자 쪽은 '중계를 쓰는 게임 없음'. 고침 두 겹: mmp2p `load_system` 이 Windows 의
    dpwsockx.dll 을 먼저 불러 둔다(이미 올라온 같은 이름을 DirectPlay 가 씀), 통합런처는 중계를 켠 경기 동안 게임 폴더 것을
    `dpwsockx.dll.arena-off` 로 치웠다가 게임이 끝나면 되돌린다(`mmyth_engine.set_aside_dpwsockx`/`restore_dpwsockx`). 일부만 잡히면 '일부만 연결 — 못 잡은 함수: …' 기록.
  - **방에는 들어갔는데 'Host를 기다리고 있습니다' · 이름 안 보임 · 방장 화면엔 입장 안 함 (2026-12-05 22:14, 상대 IPXWrapper 없는 폴더로 옮긴 뒤)**:
    방 찾기·참가 요청(TCP)은 중계로 오갔다. DirectPlay 는 참가 요청을 보낸 **뒤에** UDP 를 묶어(로그상 35 ms 뒤) 등록이 늦고, 그 사이 온 방장의 UDP 는
    서버가 버렸다 → 서버 1.8: 등록 안 된 포트로 온 UDP 를 5초(64개까지) 맡아 두었다가 등록 즉시 넘김 (`RelayClient.early`, `/healthz` relay 의
    `datagrams_early`·`datagrams_dropped`·`streams_unanswered`, 연결마다 LOG). mmp2p 는 'IN n 받음'·'IN n 닫힘 (받음·보냄 바이트)'·'UDP →/← 상대 (중계, 처음)' 기록.
    그 판에 방장이 연 TCP 15개쯤 중 참가자 쪽 IN 은 2개뿐이었다 — 원인 미확인, 다음 기록으로 확인.
  - **1.0.34 시험 (23:05)**: 방 찾기·참가 요청(참가자→방장 TCP 434바이트)·방장→참가자 TCP 589바이트·UDP 양쪽 모두 중계로 오갔는데도 참여자가 안 보임.
    의심: DirectPlay 는 자기 주소를 gethostname+gethostbyname 으로 알아내 서로에게 알린다 → 공유기 안쪽 주소가 전달돼 그 뒤 연결이 중계 밖으로 샌다
    (CI 는 한 PC 라 이 문제가 안 보인다). mmp2p `h_gethostbyname` 이 내 이름이면 가상 IP 로 답하고, 가상 IP 가 아닌 곳으로의 connect·UDP 를
    '중계 밖 주소 (직접)' 로 기록(처음 20번). 확인 전.
  - **1.0.35 시험 (2026-12-06 00:07)**: gethostbyname 은 가상 IP 로 답했지만 여전히 참여자 안 보임. 참가자 기록에
    `connect 211.248.245.185:2560 — 중계 밖 주소 (직접)` = DirectPlay 가 방장의 **공인 주소:게임 포트**로 바로 TCP 접속 (게임이 로비에서 받은 방장 IP;
    게임 포트는 TCP·UDP 모두 2560). 방장이 공유기 없이 닿으면 방장은 참가자를 공인 주소로, 중계로는 가상 IP 로 알아 참가가 끝나지 않는다
    (CI 는 127.0.0.1 이라 그 직접 연결이 그냥 된다). 고침: 서버 1.9 `ENUMR <IP> <수> <방장 가상 IP>`, mmp2p 는 그 공인 주소로 가는 connect·UDP 를
    방장 가상 IP 로 돌린다 ('방장의 가상 IP … 로 돌림'). 서버 1.9 가 없으면 예전처럼 직접. 확인 전.
    같은 날: 참가자가 방을 나오면 목록에서 방이 사라져 보임 → 서버 1.9 `back_to_lobby` 가 방 목록(75)·수(08)를 다시 보낸다 (추정 — 서버 로그 미확인).
  - **1.0.37 추적 (2026-12-06 01:37)**: 중계로 DirectPlay 참가는 끝까지 된다 (01 방 찾기 답 → 05·07 ID → 13 AddForward → 29 SuperEnumPlayersReply → 08 CreatePlayer,
    그 뒤 16/17 핑이 UDP 로 양쪽에 오감). 그런데 **게임이 자기 글을 한 번도 보내지 않는다** (TCP·UDP 모두 핑뿐, 26초 뒤 0b DeletePlayer) → 참여자 안 보임.
    게임(MMyth.exe)이 참가 뒤 무엇을 기다리는지는 미확인 (플레이어 주소가 가상 IP 인 것과 관련 있을 수 있음 — RE 필요).
  - **경기 연결 방식 (2026-12-06, 사용자 동의 '안 되면 포트 열기 방식 추가')**: 기본 = **직접 연결** (`Mmyth.link()` = direct, settings `link` / arena.json `games.mmyth.link`).
    `online()` 이 중계 주소를 넘기지 않아 엔진이 mmp2p 를 켜지 않고, `p2p_ports` = TCP·UDP 2560 + 47624 → `arena_core/portmap` 이 방화벽 허용 + 공유기 UPnP 전달.
    DirectPlay 는 양방향(방장도 참가자에게 역연결)이라 **방장·참가자 모두** 포트가 열려야 한다 (hqnet-server docs/directplay_win11.md 의 실측: 양쪽 TCP+UDP 2560 포트포워딩 뒤 참가 성공).
    UPnP 실패면 상태 줄에 수동 포트포워딩 안내 (`portmap_failed_note`), 진단 리포트에 방식·포트 열기 결과. 톱니 메뉴에서 '서버 중계 (시험 중)' 로 바꿀 수 있다 — 방장·참가자가 같은 방식이어야 한다.
    게임 폴더의 대체 dpwsockx.dll 은 두 방식 모두에서 경기 동안 치운다.
  - **1.0.38 직접 연결 시험 (2026-12-06 02:27) — 방에 못 들어감, 원인 = 사용자 PC 의 공유기가 두 겹**: 안쪽 공유기(192.168.0.x)의 바깥 주소가
    192.168.219.100(사설 IP — 통신사 공유기 192.168.219.1 뒤). 안쪽 공유기만 열어서는(UPnP·수동 모두) 방장의 역연결(TCP 2560)이 못 들어온다.
    `portmap._open_outer`: 안쪽 공유기 바깥 주소가 사설 IP 면 바깥 공유기(같은 대역 .1/.254)에 SSDP 를 **직접** 보내(멀티캐스트는 못 넘음) 같은 포트를
    '안쪽 공유기 주소로' 전달 건다 (바깥에서 보면 요청자 = 안쪽 공유기라 UPnP 가 받아 준다). 안 되면 상태 줄·리포트에 '바깥 공유기(주소)에서 … 로 열기' 안내
    (`Mmyth.portmap_failed_note` — result `outer`). 실제 두 겹 공유기에서는 확인 전. 같은 PC 의 IOP·태조왕건 포트 열기도 이 때문에 늘 '실패'였다.
  - **참여자가 안 보이던 원인을 찾음 (2026-12-06 03시, 사용자 지시 '공유기 설정 없이 되게') → 기본을 다시 서버 중계로**: MMyth.exe 를 읽어 보니
    게임은 자기 글을 `IDirectPlay4::SendEx` 로 보낸다 (0x4B5120 — idTo 0 = 모두, flags 0 = 비보장; 방장은 DPSYS_CREATEPLAYERORGROUP 을 받으면
    (0x487FA0) 참여자 표 0x10B(0x170바이트)를 그렇게 보낸다). dpwsockx 는 SendEx 의 UDP 를 `sendto` 가 아니라 ws2_32 `WSASendTo` 로 내보내 mmp2p 의
    import 표 hook 을 거치지 않았다 → 가상 IP 로 그대로 나가 사라짐. DirectPlay 자체의 글(참가 절차·핑)만 중계를 탔던 까닭. 시험 프로그램은 `Send` 만 써서 못 잡았다.
    고침: mmp2p `hook_wsasendto` — ws2_32!WSASendTo 첫 5바이트를 jmp 로 (`h_WSASendTo`, 완료 함수·OVERLAPPED 는 게임이 보낸 크기로 맞춰 넘김).
    기록 'WSASendTo 연결', '게임의 글(SendEx → WSASendTo)도 중계로 보냄', `UDP ⇒`. `test/dptest.c` 방장이 게임처럼 SendEx — CI 에서 고치기 전 실패(sendex=0)·고친 뒤 통과 확인.
    `Mmyth.link()` 기본 = relay (직접 연결은 톱니 메뉴 선택). 실제 게임 두 대로는 확인 전. 받는 쪽(recvfrom)은 핑이 오간 것으로 보아 그대로 됨.
  - **명령 지연 줄이기 (2026-12-06 04시, 사용자 지시 '응답속도 개선')**: 경기 기록으로 보니 중계 왕복은 20~45 ms 로 문제가 아니고, 늦는 것은
    게임 자체의 lockstep 지연이었다. 턴 50 ms, 방장이 시작할 때 방의 최대 평균 핑(4858B0)을 `(max(100, 핑)/100 + 1)*100` ms 로 바꿔 모두에게 보내고(0x101),
    각자 `ms/50 + 1` 턴(최소 4, 486580)을 기다린다 → **핑 100 ms 미만이면 늘 5턴 = 250 ms** (게임 자체 최소는 4턴). 엔진 `online.h onlineTurnDelay`
    가 100 ms 바닥(`mov edx,0x64` 4858B1)을 0 으로 → 100 ms 미만 핑에서 4턴(200 ms), 그 위는 그대로. 방장 값만 쓰이고 최소 4턴은 모든 판이 같아
    옛 판과 섞여도 턴 수가 맞는다. 4턴 아래로는 모든 사람의 게임을 같이 바꿔야 해서 하지 않음. 시험: `test_command_delay_on_the_real_game`
    (`MMYTH_GAME_EXE` — 실제 코드를 Unicorn 으로). 근거 1000year `analysis/ONLINE.md` 'Command delay'. 실제 체감은 사용자 확인 전.
  - 직접 연결(진짜 홀펀칭)은 없다 — 모든 경기 자료가 NAS 를 거친다. **실제 게임(MMyth.exe)으로는 아직 확인하지 못했다.**
- **원본 런처 0.7.5 배포 (2026-12-05 사용자 지시 "MMyth.Online.exe 의 기능과 리플레이 개선을 합쳐 배포")** — japanoxx-afk/1000year main:
  - 인터넷 대전: 위 접속 주소·입력 칸·중계를 **런처가 주입하는 엔진(MythReplay.dll)이 실행 중인 게임 메모리에** 적용한다
    (`native/online.h` + `native/mmp2p.c` = 이 저장소 `arena_games/mmyth_p2p/mmp2p.c` 복사본, `MMP2P_EMBEDDED`; 근거 `analysis/ONLINE.md`).
    실행 파일은 그대로라 리플레이 PatchSHA256·멀티 호환이 바뀌지 않는다. 주소 = `Core.OnlineHost`(akansas.synology.me:6114, 중계 6116),
    끄기 = settings.json `CommunityServer:false`. 창 스타일은 cnc-ddraw 가 SetWindowLong 을 삼키므로 user32 export 표로 직접,
    중계는 게임의 `CoCreateInstance(CLSID_DirectPlay)` 호출 3곳(4B3CFA·4B3DF1·4B43DC)을 감싸 그때 시작 (미리 dpwsockx 를 불러오면
    DirectPlay 안 쓰는 사람에게 Windows 설치 안내가 뜰 수 있다; import 칸은 cnc-ddraw 가 다시 쓴다). **mmp2p.c 를 고치면 그쪽에도 복사.**
  - 리플레이 관전: 상대 유닛 클릭(`46D590` 호출 `46E3E0` 에 관전 덮어쓰기), 미니맵 점(유닛 `+20`), 플레이어 이름(`7A0D38` 이름표 →
    names.bin → 아카이브 `PlayerNames`), 목록에 플레이 시간·맵·참가자·진영(`ReplayArchive.Describe` — 시작 세이브 해석). 근거 `analysis/REPLAY.md` 끝.
  - 중계 서버 1.4: `ENUMR <IP> <수>` — 그 주소에 중계를 쓰는 게임이 없으면(같은 공유기 안·VPN·예전 런처) 게임이 원래대로 직접 보낸다.
  - 실제 게임 두 대로는 아직 확인 전 (입력 칸 보임만 확인). 그 저장소의 `feature/relay`(0.7.4, 서버 30614)는 다른 세션의 별개 중계로 쓰지 않는다.
  - 게임 폴더의 `MMyth.Online.exe`·`mmp2p.dll`·`mmp2p.ini` 는 시험용이었다 (런처 0.7.5 로 실행하면 필요 없다).
- 남은 일: 실제 게임 두 대로 서버·중계·엔진 확인, 리플레이 업로드(rtsarena 받는 곳 + `arena_core/replay_upload.py`).

## 조선의반격(ESL) 구조 (2026-12-13 다시 넣음 — 사용자 지시 "ESL 런처 기능을 이식, 둘을 같이 운영, ESL 런처가 업데이트되면 통합런처도 자동으로")

ESL 런처(japanoxx-afk/esl)는 **C# 화면 + 게임 안 DLL(C, esl_menu.dll)** 이다. 게임 = `[ESL]Syw2plus.exe`. ESL 런처 exe 는 받지도, 실행하지도 않는다.

| 위치 | 내용 |
|---|---|
| `arena_games/esl_core/` | esl 복사본 (`tools/sync_esl.py`, **직접 고치지 않음**). src/ = C# 원본, native/ = 게임 안 DLL C 소스·build.cmd, PATCHNOTES.md. `UPSTREAM.json` = 원본 커밋·버전·해시·`ported`(이식 기준 C# 해시) |
| `arena_games/esl_engine.py` | **C# 이식**: 리플레이 파일(ReplayFile — ESLRPL01·섹션·맵 이름·플레이어 표), 목록(ReplayLibrary — %LOCALAPPDATA%\ESL\Replays + 게임 폴더 Replays), 재생 확인(같은 exe SHA-256), 업로드 판정(ArenaUpload.Inspect — net=1·사람 둘), DxWnd 창모드·와이드(WindowMode·WideScreen.PrepareDxWnd), 게임 환경 변수(GameSession.Start), 실행 중 게임에 재생 요청(PlayReplay 이벤트 + play-request-<pid>.txt), 게임의 '리플레이' 단추(OpenReplays 이벤트) |
| `arena_games/esl.py` | 화면 ↔ 엔진 (`JoseonEsl`, server_key `esl`): 게임 시작, 해상도 800×600 / 800×600 을 16:9 로 늘리기(0.5.26 `Stretch`, DxWnd 의 ADAPTIVERATIO 를 끄고 sizx:sizy=16:9) / 1024×600(와이드), 톱니(인트로 건너뛰기·자동 녹화·장수 프로필(0.5.17 `ESL_HERO_PROFILE`)·재생 배속·창모드·창 크기·마우스 가두기), 리플레이 목록·재생(게임이 켜져 있으면 게임 안에서 — `plays_in_running_game`), 업로드(/api/esl/replays), 진단 |
| `arena_games/esl_loader/` | **불러오기 DLL** (게임 폴더 `wsock32.dll`, 원래 것은 `wsock32_org.dll` 로 넘김, `build.py`, zig) — 아래 |
| `tools/build_esl_engine.py` | 빌드 때 원본 `native/build.cmd` 의 gcc 줄(소스·라이브러리·옵션)을 읽어 zig 로 `arena_games/esl_bin/esl_menu.dll` |
| `tests/test_esl_engine.py` | 복사본 무수정, **이식 계약**(인트로·와이드 주소·메인 메뉴 상태·환경 변수·이벤트 이름·리플레이 형식·배속·창 크기·업로드 규칙·기본값을 원본 글에서 확인), 리플레이 파일, 창모드 ini, 불러오기 설치 |

- **넣는 방법만 원본과 다르다 (백신 규칙)**: 원본 GameSession 은 게임을 멈춘 채 띄워 WriteProcessMemory 로 인트로 call 2곳(0x424790·0x424760 → NOP5)·화면 모드 표(0x464B68, 1024×600)를
  고치고, 메인 메뉴(WORD [0x4ED818] == 9)에서 CreateRemoteThread(LoadLibraryW) 로 esl_menu.dll 을 넣는다. 통합런처는 `esl_loader` 가 게임 프로세스 안 DllMain 에서
  같은 주소·같은 원래 바이트 확인으로 고치고(`ESL_SKIP_INTRO`·`ESL_WIDE`), 새 스레드가 메인 메뉴를 기다렸다가(상태 분기 0x4233B8 의 바이트로 주소 확인, 60초) `LoadLibraryW(ESL_ENGINE)`.
  결과 = 세션(`%LOCALAPPDATA%\ESL\arena\<시각>`) `engine.txt`. `ESL_ENGINE` 없이 뜬 게임(원본 ESL 런처·직접 실행)에서는 아무것도 하지 않는다 → 두 런처를 같이 써도 된다.
  1.0.51 의 코드 변경 기록용 wsock32.dll(mmyth 표시)은 바꿔 끼운다 (원래 것 wsock32_org.dll 은 그대로).
- 게임 안 DLL 은 `%LOCALAPPDATA%\ESL\bin\esl_menu-<해시12>.dll` 로 복사해 쓴다. 자료 위치는 원본과 같다 (Replays, launcher.log·menu-hook.log — 통합런처 줄은 `[RTS-Arena]`).
  설정은 통합런처 settings (원본 settings.json 은 읽지 않는다).
- 인터넷 대전: 톱니 `대전 서버` (settings `match_server`, ESL 0.5.19 기본 = chungmugong 충무공넷 hqnet.cqcq.kr·원래 IPX / rtsarena = akansas.synology.me 로비 6118·중계 6120) → `ESL_NET_SERVER`, 게임 안 DLL(esl_net.c)이 적용. 충무공넷 경기도 리플레이(result=)로 rtsarena 에 올라간다.
- **1.0.52 는 게임이 안 떴다 (리포트 20261214-052758-951b4b)**: `JoseonEsl.settings()` 가 `GameModule.settings`(설정 객체)에 가려 "'Settings' object is not callable" → `prefs()`. `ModuleRunTest` 가 실행 길 전체를 돌린다 — 새 모듈 메서드 이름이 base 의 인스턴스 속성(settings·_catalog)과 겹치지 않게. 전적 사이트 /esl/ (rtsarena `arena/games/esl.py`, ESL_ONLINE_URL :6119).
- **톱니 메뉴 선택 항목 (2026-12-24 리포트 20261224-203426-8e1efe '서버 선택시 에러')**: `_module_options` 가 선택값을 `tk.IntVar` 에 넣어, 값이 글자인
  `대전 서버`(chungmugong·rtsarena)를 고르면 'expected floating-point number but got "chungmugong"' 로 멈췄다 (1.0.53~1.0.55, 설정은 안 바뀜).
  `arena.choice_entries` — 라디오 단추는 칸 번호로만 묶고 값은 그대로 넘긴다. 새 선택 항목은 값이 숫자가 아니어도 된다. 시험 `ModuleRunTest`.
- **게임이 꺼짐 (2026-12-20 리포트 20261220-135534-eaa2fc 외 3건, 같은 PC — 원인 미확인)**: 컴퓨터 7명·랜덤맵 180x180·와이드·장수 프로필 켬. 30분쯤 한 경기 둘이
  36027·35690틱에서 꺼지고(2초 뒤 다시 실행), 그 경기의 저장(35126·31945틱)을 불러오면 매번 2초 안에 0~1틱에서 다시 꺼졌다 (9번). 더 오래된 저장(45465·63651틱)은 불러와진다.
  menu-hook.log 에는 'game closed' 뿐이라 위치를 알 수 없었다 (DLL_PROCESS_DETACH 가 불리므로 누군가 예외를 잡고 ExitProcess — 게임 폴더 ddraw.dll 래퍼가 덤프를 쓰는 것으로 보임).
  ESL 0.5.20: `native/esl_crash.c` 가 `crash:` 줄(예외 코드·모듈+오프셋·레지스터·스택의 코드 주소)을 남기고, 녹화 저널을 바로 써 다음 시작 때 복구,
  시작 세이브를 `%LOCALAPPDATA%\ESL\crash` 에 최근 3개. 장수 초상화는 그리기 전에 그림 묶음·프레임 범위 확인(`esl_hero.c` — 원인이라는 증거는 없음, 안전 검사).
  통합런처: 게임이 끝나면 `esl_engine.crash_lines(pid)` → 상태 줄 알림(`JoseonEsl._crash_notice`), 진단 리포트 '조선의반격 오류 종료 기록'
  (crash 줄 + `crash_files` = ESL\crash·CrashDumps·게임 폴더 덤프·`ESL_error.log` 끝부분). **다음 리포트의 crash 줄로 원인을 찾는다** — 가르는 시험: 장수 프로필 끄기 / 800×600.
  Windows CI 시험 `CrashRecordTest` (실제 esl_menu.dll + `tests/esl_crashtest.c`).
- **리플레이를 본 뒤 'FKJE8567 / GAMEMENU000' 창 (2026-12-25 사용자 리포트, 전용 런처도 같음 → ESL 0.5.21)**: 재생은 메인 메뉴(0x494BC0)·불러오기 화면(0x493CA0)을
  실행하지 않고 지나가 두 화면의 '나갈 때 정리'가 빠졌다 → 메인 메뉴 그림(0x9E1DE0)이 남아, 재생 중 게임 메뉴(Esc)를 열면 0x493FF0 이 그 창을 띄웠다
  (두 번째 재생은 0x4D60B0 의 'GAMEMENU0000001'). 게임 안 DLL 이 게임이 부르는 정리 함수(0x4950D0·0x4D6BE0)를 같은 때에 부른다. 시험 esl `tests/test_replay_menu.py EXE`. 실제 게임 확인 전.
- **런처 사용자 ↔ 미사용자·해상도가 달라도 멀티 동기 (2026-12-25 사용자 지시 '다시 검증, 리포트 항목 추가')**: 게임은 턴마다 **틱 시작 때 난수 상태 4비트**를 주고받아
  다르면 '컴퓨터 간의 동기가 끊어졌습니다' (0x43ACAC 보냄 · 0x43B410 비교 · 0x4390A0 알림). 실행 파일을 읽어 확인(esl `tests/test_sync.py EXE`, 직접 호출만):
  난수(0x8924C4)를 진행시키는 79개 함수 중 그리기·스크롤·미니맵·화면 출력·저장·장수 선택에서 닿는 것 없음, 와이드가 고치는 112곳은 시뮬레이션이 닿는 함수 밖,
  시뮬레이션이 화면 사각형을 읽는 4곳은 그릴 위치·알림용(카메라처럼 PC 마다 원래 다른 값). **실제 두 대로 확인한 것은 아니다** (포인터 호출·게임 모드 DLL 은 못 봄).
  그래서 ESL 0.5.21 `syncWatch` 가 네트워크 전투 프레임마다 게임의 검사(0x43B410)를 물어 `menu-hook.log` 의 `sync:` 줄과 리플레이 기록 정보
  (`screen=`·`sync=ok|lost|unknown`·`syncLostTick=`…)에 남긴다. 통합런처: 진단 리포트 '조선의반격 대전 동기 확인'(`esl_engine.sync_report` — 최근 네트워크 경기마다 화면 크기·결과 + sync 줄),
  어긋난 경기가 끝나면 상태 줄 알림. 미사용자 쪽은 기록이 없으므로 런처 사용자 쪽 기록으로 본다. 시험 `SyncTest`.
- **리플레이 화면 정리 (2026-12-26 사용자 지시, ESL 0.5.22)**: 재생 중에는 ① 장수 영상(등장 `train*`·사망 `die*`·부활 `recover*` — 재생 호출 0x47F774·0x409C5E·0x43FF56 만 건너뜀,
  0.5.11 의 '모든 플레이어의 등장 영상'도 없앰) ② 장수 초상화(장수 프로필 — 일반 게임에서만) ③ 오른쪽 아래 명령·생산 단추(칸을 채우는 유일한 호출 0x498E9A — 전에는 녹화한 플레이어 것만 보였다)를
  보이지 않는다. 자원 현황은 같은 동맹 번호(플레이어 표 +5)끼리 묶어, 두 명 이상인 팀이 있으면 'N팀' 줄·팀 색으로 나눈다. 모두 게임 안 DLL(esl_replay.c) — 통합런처 쪽 코드는 없다.
  시험 esl `tests/test_replay_clips.py EXE`. 실제 게임 확인 전.
- **'게임이 바로 종료되었습니다' (2026-12-26 사용자 리포트, 일부 PC·먼저 켜지 않았는데 — 그 PC 들의 원인은 미확인, ESL 0.5.23)**: 게임은 시작할 때(0x423CE9 → 0x4637E0)
  공유 메모리 `조선의반격` 을 만들고 이미 있으면 안내 없이 종료 코드 0 으로 끝난다. `[HQ]Syw2plus.exe`·`Map edit3.exe` 도 같은 이름을 써서, 그중 하나만 켜져 있어도 그렇게 된다 (실행 파일을 읽어 확인).
  → 시작 전 `JoseonEsl._close_other_games` (표시가 있으면 3초 기다리고, 남은 프로그램 이름을 알려 주고 끝낼지 물음). 그래도 메인 메뉴 전에 끝나면 `esl_engine.LaunchTrace` 가 종료 코드·
  `ESL_error.log`(ESL 코어 초기화 실패 = 종료 코드 238)·켜져 있던 프로그램으로 까닭을 말하고 에러리포트를 권한다. 리포트 '조선의반격 마지막 실행'. 메인 메뉴 도달 여부 = 세션 `engine.txt`.
  **다음 리포트의 종료 코드로 원인을 가린다.** 게임에 `__COMPAT_LAYER` 를 넘기지 않는다. 에러리포트 화면(C# ErrorReport·ReportForm)은 옮기지 않는다 — 통합런처 것이 이미 있다. 시험 `LaunchTraceTest`.
- **배경음악이 안 나옴 (2026-12-26 사용자 리포트 '리플레이·일반 게임 모두', ESL 0.5.27)**: 음악은 `[ESL]Syw2plus.dll` 이 게임의 CD 음악 호출(0x406366…)을 받아 `bgm\TrackNN.mp3` 를 튼다.
  게임은 설정 블록 0x669590(468바이트 = `config.hq` 그대로)의 +8(0x669598)이 1일 때만 전투 시작(0x41B7AF·0x42497B)에서 재생을 부르는데, **배포된 게임 폴더의 config.hq 는 그 값이 0** 이었다.
  톱니 `배경음악`(settings `music`, 기본 켬) → 게임 시작 전에 `esl_engine.set_music`(= 원본 `GameConfig.SetMusic`)이 +8·+12 를 맞춘다 (파일이 468바이트일 때만; 없으면 게임이 켬으로 만든다).
  게임 안 설정 화면에서 끄면 다음 시작 때 다시 옵션값으로 돌아간다. 실제 게임 확인 전 — 켜도 안 나오면 DLL 쪽(mp3 재생)을 본다.
- **옮기지 않은 것**: 자체 업데이트(통합런처가 대신), 게임 다운로드(통합런처 설치 — 같은 NAS 링크 `games.esl.setup_url`), .eslreplay 파일 연결·단일 실행 뮤텍스·트레이.
- **자동 반영**: `sync-esl.yml`(매시 57분, esl `src/AppInfo.cs` Version 비교) → `tools/sync_esl.py` → Windows 에서 DLL 빌드·테스트 → ARENA_VERSION 올린 커밋.
  게임 안 DLL(C)만 바뀐 버전은 그대로 통과. C# 이 바뀌면 이식 계약이 실패해 이슈 → esl_engine.py 를 맞추고 `python tools/sync_esl.py --mark-ported`.
  변수 `ESL_AUTO_RELEASE=true` 는 사용자가 켜는 설정 (켜면 main·Release 까지, 아니면 `sync/esl-v<버전>` 브랜치 + 이슈).
  build.cmd 컴파일 줄 형식이 바뀌면 `build_esl_engine.py` 가 멈춘다 (새 소스 파일 추가는 자동으로 따라감).
- 아이콘·대표 그림은 1.0.51 때 사용자가 준 것 (`icon_esl*.png`·`logo_esl.png`·`hero_esl_*.png`). 설치 폴더 기본 `Downloads\rtsarena\[ESL]Syw2plus` (+ `Downloads\[ESL]Syw2plus` 자동 찾기).
- **실제 게임으로 확인하지 못한 것**: 불러오기 DLL 이 인트로·와이드를 고치고 메인 메뉴에서 esl_menu.dll 을 올리는지 (원본 GameSession 과 같은 주소·확인이지만, [ESL]Syw2plus.dll 이 그 전에 같은 곳을 고치면 '바이트가 달라 건너뜀' 으로 기록된다).

## 삼국통일 대륙을 꿈꾸며 구조 (2026-12-25 사용자 지시 "삼국통일 추가, 기능은 samguk 소스 참고, 더미서버도 NAS 에")

삼국통일 FreeNet 런처(japanoxx-afk/samguk, `SamKookLauncher/`)는 **C# 하나**다: 게임 실행 파일을 패치한 사본을 만들어 띄우고, 런처 안에 로비 서버가 들어 있다.
게임 = `SamKook.exe` (SHA-256 39a11e76… — 패치가 이 판만 받는다). 삼국통일 런처 exe 는 받지도, 실행하지도 않는다.

| 위치 | 내용 |
|---|---|
| `arena_games/samguk_core/` | samguk 복사본 (`tools/sync_samguk.py`, **직접 고치지 않음**). src/ = C# 원본·패치 목록(*.manifest)·build.ps1, cnc-ddraw/, maps/catalog.tsv, README.md(업데이트 내역). `UPSTREAM.json` = 원본 커밋·버전·해시·`ported` |
| `arena_games/samguk_patcher/Main.cs` + `tools/build_samguk_patcher.py` | **패치 도우미 `samguk-patch.exe`**: 원본 `*Patch.cs` 전부 + 패치 목록을 빌드 때 그대로 컴파일(csc, .NET Framework 4). Main.cs(손으로 쓴 연결부)가 원본 StartGame 과 같은 순서로 부른다 (`patch`·`report`). 결과는 파일로 받는다 |
| `arena_games/samguk_engine.py` | **C# 이식**: 설정 기본값·화면 준비(GameOptions — cnc-ddraw 를 만든 exe 옆에만), 실행·동기화 기록 감시(StartGame), 맵 내려받기(MapDownloads) |
| `arena_games/samguk_server.py` | **C# 이식**: 로비 서버(LobbyServer·AccountStore·LegacyHash) — NAS 서버이자 '이 PC 에서 서버 열기'. `deploy/samguk-live/app/samguk_nas_server.py` 는 **같은 파일의 사본** (고치면 복사 — 시험이 확인) |
| `arena_games/samguk.py` | 화면 ↔ 엔진 (`Samguk`, server_key `samguk`): 게임 시작, 화면 모드 3개(해상도 자리), 톱니(접속 서버·대전 연결 방식·IP 입력·연결 확인·이 PC 에서 서버 열기·확인란 8개·맵 다운로드·sync-logs 폴더), 진단 |
| `arena_games/samguk_p2p/` | **불러오기 DLL** (패치한 실행 파일 옆의 `wsock32.dll`): 경기 중계(천년의신화 mmp2p 포함 — 아래 '대전 연결') + 리플레이 기록·재생(`replay.c` — 아래 '리플레이') |
| `arena_games/samguk_replay.py`·`samguk_reg.py` | 리플레이 파일(목록·줄이기·풀기) · 설치 정보(레지스트리) |
| `tests/test_samguk_engine.py`·`test_samguk_server.py` | 복사본 무수정, **이식 계약**(패치 순서·컴파일하는 패치 파일·기본값·화면 설정·맵 규칙을 원본 글에서 확인), 맵 내려받기, 패치 도우미(Windows csc / mono), 서버 규약(게임 흉내 클라이언트). `SAMGUK_GAME_EXE=<원본 SamKook.exe>` 를 주면 실제 패치 적용·서버 응답을 실제 게임의 받는 코드(Unicorn)에 넣어 확인 |

- **패치는 손으로 옮기지 않는다 (다른 게임과 다른 점)**: 멀티는 모든 PC 의 실행본이 같아야 하고(실행 파일에 동기화 프로필 해시가 들어가 다르면 대전 연결이 안 된다),
  원본이 자주 바뀐다(1.14.x) → 원본 소스를 컴파일한 도우미가 한다 (삼국지천명2 관전 도구와 같은 방식). 전용 런처 사용자와 같은 판·같은 ★ 설정이면 함께 대전한다.
  원본 SamKook.exe 는 그대로 — 패치한 사본 = `%LOCALAPPDATA%\RTS-Arena\modules\samguk\runtime\<original|display>\SamKook.FreeNet.exe`, 작업 폴더 = 게임 폴더.
  동기화 보호 기록 `modules\samguk\sync-logs\sync-*.bin`(경로가 실행 파일에 들어간다) → 도우미 `report` 가 글로 풀어 `.txt` + 상태 줄 알림 + 진단 리포트.
- **★ 설정 넷(멀티 저지연·쌀 집결·36명 선택·관전자)** = `SyncSafetyPatch.Profile` 의 인수 → 방의 모든 PC 가 같아야 한다 (`E.SYNC_SETTINGS`).
- **접속 서버**: 기본 = 공용 서버(arena.json `games.samguk.server_host` 를 푼 IP — 게임에는 숫자 IP 만 들어간다 [QueuePatch.ApplyAddress], TCP 7104 는 게임에 고정).
  ⚙ `직접 입력한 IP` = 원본 방식(친구 PC·Radmin VPN), `이 PC 에서 서버 열기` = 통합런처 안에서 같은 서버를 스레드로 (`samguk_server.LocalServer`, 계정 = modules\samguk\accounts.db).
- **서버 (`deploy/samguk-live`, NAS)**: TCP 7104 로비 + TCP 7105 `/healthz` {"ok","online","rooms","version","relay"} + TCP·UDP 7106 경기 중계(아래). 규약 = `E1 [종류] [길이 LE 2]`. 비밀번호는 서버에 오지 않는다
  (검증값 16 + 토큰 4 저장, 로그인 = 난수 + `legacy_hash` 증명 — 표준 SHA-1 아님, mono 로 원본과 같은 값 확인). 계정 파일은 원본 accounts.db 와 같은 형식.
  원본에 없던 것: 주소별 한도(접속 16·계정 1시간 5개·로그인 실패 10분 10번), 12시간 말 없으면 끊기, `--public-host`(서버와 같은 공유기 안의 방장을 밖에는 공인 주소로).
  게임이 경기 결과를 보내지 않는다 → 서버에는 전적이 없고, 전적은 리플레이로 만든다 (아래 '전적·리플레이 자동 업로드'). rtsarena 접속자 수 = 0.9.4 `SAMGUK_ONLINE_URL` 기본 :7105.
- **대전 연결 = DirectPlay TCP/IP → 서버 중계 (2026-12-25 사용자 지시 '다른 게임처럼 서버에 홀펀칭 기능')**: 로비는 방장 주소만 알려 주고 대전은 서로의 PC 에
  DirectPlay 로 붙는다 (게임이 포트를 정하지 않아 기본값 — 방 찾기 47624, TCP 2300~·UDP 2350~). DirectPlay 는 방장·참가자 모두 들어오는 연결이 필요하고 TCP 위주라
  UDP 홀펀칭으로는 안 된다 (천년의신화에서 확인) → **천년의신화의 중계(mmp2p)를 그대로 쓴다**.
  - `arena_games/samguk_p2p/` (`loader.c`·`wsock32.def`·`build.py`, zig): `wsock32.dll` = 게임이 로비용으로 불러오는 WSOCK32 14개 함수(순서 번호 3·4·9·10·11·16·19·22·23·57·101·111·115·116)를
    Windows 것으로 그대로 넘기고, `#include "../mmyth_p2p/mmp2p.c"`(MMP2P_EMBEDDED)로 중계 코드를 넣어 컴파일. **패치한 실행 파일 옆(runtime 폴더)에만** 둔다 — 게임 폴더는 그대로
    (`E.install_loader` — 리플레이 때문에 직접 연결이어도 그대로 두고, 중계는 변수가 있을 때만 한다). 환경 변수 `SAMGUK_RELAY_SERVER`·`_PORT`·`_DIR` 이 있으면 게임 창이 뜬 뒤 `mmp2p_start_with` — Windows DirectPlay 가 꺼져 있으면(dpwsockx.dll 없음) 시작하지 않는다.
    결과 `modules\samguk\relay\relay.txt`(OK·NODP·FAIL — NODP·FAIL 은 상태 줄 알림), 기록 `relay\mmp2p.log`(진단 리포트에 들어감). **mmp2p.c 를 고치면 이 DLL 도 바뀐다.**
  - 서버 1.1 `Relay` (TCP+UDP **7106**, `--relay-port`): 천년의신화 서버의 Relay 를 옮김 (같은 규약 — CTL·ENUM·ENUMR·OUT·IN·ACC·UDP MMR). 다른 점: `same_place` —
    서버와 같은 공유기 안의 방장(사설 주소로 보임)은 방 목록에 서버 공인 주소로 나가므로, 그 주소로 온 방 찾기는 사설 주소의 중계 접속에게도 보낸다. `/healthz` 의 `relay`.
  - ⚙ `대전 연결 방식` (settings `link` / arena.json `games.samguk.link`): relay(기본) / direct(= `p2p_ports` 로 방화벽·UPnP, 앞의 포트 둘씩). 직접 입력한 IP(친구 PC·VPN)는 늘 직접.
  - 방장·참가자가 **모두 통합런처(중계)** 여야 중계로 이어진다. 상대가 전용 런처면 서버가 'ENUMR 0' → 게임이 원래대로 직접 보낸다 (그때는 포트가 열려 있어야 한다).
  - 시험: `tests/test_samguk_server.py RelayTest`, `test_samguk_engine.py RelayLoaderTest`(순서 번호·Windows 에서 불러오기 실행), **실제 DirectPlay** = `mmyth-p2p.yml` 의
    `run.py samguk` (방장 1 + 참가자 2 가 삼국통일 서버의 중계를 거쳐 방 찾기·들어가기·TCP·UDP). **실제 게임(SamKook) 두 대로는 확인 전.**
- **리플레이 (2026-12-25 사용자 지시 '리플레이 기능이 없다면 추가' — 원본 게임·전용 런처에는 없다, 시험 기능)**: 게임 안에서 불러오기 DLL 이 한다
  (`arena_games/samguk_p2p/replay.c`, loader.c 에 넣어 컴파일 — 그래서 DLL 은 이제 **늘** 패치한 실행 파일 옆에 놓는다; `E.install_loader`).
  - 게임 구조 (SamKook.exe): 혼자하기·대전 모두 프레임 끝에서 439DB0 이 플레이어별 명령 고리(0x49871C + 1168×자리)를 43A210(자리, 명령)으로 실행한다
    (명령 = [+0 종류|자리][+4 플레이어 프레임][+8 전체 길이][+9 내용], 0x8000 = 묶음 끝). 틱 = 442660·442800·403BD0·442AD0 (컴퓨터 AI 4422C0 은 그 안, 모든 PC 가 스스로 돌림).
    난수 4436C0 하나 (씨앗 6124E0·횟수 6124E8). 전투 = 443080 (준비 442060 → 5173E4≠0 이면 대전 루프, 아니면 혼자하기 루프 442E90). 메인 루프 443410, 상태 611E14 (0x41 메뉴 430B50).
  - **기록** (`SAMGUK_REPLAY_DIR`): 준비(443115·443340 의 call — 동기화 보호가 먼저 받는 자리라 이어 부른다) 직후·첫 틱 전에 게임의 저장 함수(42B250 → `Save\~arena.sav`, 읽고 지움)로
    시작 상태를 얻고 난수·자리·관전자 표(0x63B000)·맵 파일(.SKM 통째)을 함께 적는다. 43A12A 의 call 43A210 에서 실행되는 모든 명령(프레임·자리·바이트),
    자기 묶음 끝마다 난수 확인값, 명령 아닌 길로 플레이어를 빼는 곳 셋(4397EB·439BF9·443793 → 441310)을 적는다. 게임 진행은 읽기만 → 기록 여부가 달라도·전용 런처와도 대전된다.
  - **재생** (`SAMGUK_REPLAY_PLAY`): 메뉴 호출(44355E) 대신 게임의 '저장한 게임 불러오기'와 같은 값(611E1A |= 1, 상태 0x43, 59E550 = 이름)을 넣는다 → 442060 이 42B890 으로 불러온다.
    그 뒤 난수·관전자 표를 되돌리고, 혼자하기 프레임의 438A90(명령 만들기, 442F08)은 건너뛰고 439DB0(442F12) 자리에서 그 프레임의 기록을 순서대로 43A210 에 넣는다
    (0x8000·0x8400 은 대전 지연 계산뿐이라 건너뜀, 보는 사람이 누른 명령은 고리를 비워 버림). 시작 안내 창(477FA8 = 0x10)은 0 으로. 끝나면 상태 0x43 → 전투 뒤 0xC0 (게임 닫힘).
  - ⚠ 게임은 불러올 때 **맵 파일을 저장 파일 속 경로로 다시 연다** (441E50 → 415FE0 → 415850, 저장 파일 = [자리][임무][임무 0 이면 맵 정보 0x132 — 앞 0x100 이 전체 경로]…
    사용자 PC 의 실제 Quick.sav 로 배치를 바이트까지 확인). 그래서 재생 때 기록 속 맵을 `MISSION\~arena.SKM` 으로 잠깐 놓고 저장 파일 속 경로를 그리로 바꾼다
    (다른 PC·다른 폴더·맵이 바뀐 뒤에도 재생). 임시 파일 둘은 준비가 끝나면 지우고, 남았으면 다음 실행 때 `E.clean_replay_temp`.
  - ⚠ 재생은 보는 사람 PC 가 다시 계산하는 것이다. 이 게임은 같은 명령으로도 PC 마다 결과가 달라진 사례가 있어(동기화 보호 기록) 중간부터 실제 경기와 달라질 수 있다 —
    난수 확인값이 다르면 DLL 이 `replay.log` 에 `play: OUT OF SYNC at frame N` 을 한 번 적고, 게임이 끝나면 모듈이 상태 줄에 알린다. 저장 파일이 담지 않는 게임 상태가 있으면 그것도 여기서 드러난다.
  - 받는 자리는 모두 call 5바이트이고 원래 대상이 맞을 때만 바꾼다 (`game_matches` — 다른 판이면 아무것도 안 함). 원본·패치한 사본 넷(옵션 조합)에서 자리가 그대로인지 시험이 확인 (`SAMGUK_GAME_EXE`).
    **원본 런처가 이 자리들을 건드리는 패치를 내면 리플레이가 꺼진다** (`replay: this is not the supported game build`, 시험 실패) → replay.c 를 맞춘다.
  - 파일: `%LOCALAPPDATA%\RTS-Arena\modules\samguk\replays\replay-<시각>.sgreplay` (게임이 쓴 `.sgreplay.raw` 를 게임이 끝난 뒤 gzip — `samguk_replay.collect`, 300프레임 미만은 버림).
    머리 1024바이트(`REPLAY_HEAD` ↔ `samguk_replay.HEAD`) + 시작 상태 + 맵 파일 + 기록 줄. 재생은 기록할 때의 패치 옵션(머리 `info` = 패치 flags)으로 띄운다, 화면 설정은 지금 것.
    글자: 게임 자체의 글(진영·'컴퓨터')은 **조합형(johab)**, 로비 이름은 cp949 (`samguk_replay.text`).
  - 화면: ▶ 리플레이(목록·재생), ⚙ `경기 자동 기록`(기본 켬)·`리플레이 재생 속도`(1·2·4·8배 = 혼자하기 프레임 간격 47690A). 재생은 기록한 사람의 화면(시야)이다.
  - 시험: `tests/test_samguk_replay.py` — replay.c 를 **가짜 게임**(`samguk_p2p/test/replay_host.c`: 진짜와 같은 주소 배치(옮긴 값 `rp_delta`)·같은 자리의 call)에 붙여 기록 → 재생이 같은 순서·같은 끝 상태인지,
    어긋남 알림, 잘린 파일, 맵 없는 기록, 다른 폴더. Windows 는 진짜 Win32, 그 밖은 32비트 Linux + `test/fake/windows.h`(Win32 흉내, zig `-fshort-wchar -fno-builtin -mstackrealign`).
  - **실제 게임으로 확인한 것은 없다.** 특히: 대전 중 저장 함수 호출, 그 저장을 혼자하기로 불러와 이어 계산한 결과가 실제 경기와 같은지, 메뉴를 건너뛴 시작.
- **전적·리플레이 자동 업로드 (2027-01-01 사용자 지시 '전적 사이트에 삼국통일이 없다 — 전적 기록 + 리플레이 자동 업로드')**: 게임은 결과를 어디에도 보내지 않는다 → **전적은 리플레이로 만든다.**
  - 게임의 플레이어 표(0x49B028, 0x464바이트 × 8): +0x1E 상태 (2 컴퓨터 · 3 사람 · **0xFE 나감·전멸** [441310 — 부르는 곳 4397EB·439BF9·443793(연결 끊김: 뒤에 0xFD 로) + 43B827(명령 실행 중) + 448926(유닛이 하나도 없는 자리, 4488D0)]),
    +0x20 동맹 비트(1 << 자리; 441310 은 나간 자리를 모두와 동맹으로 만든다), +0xA0 + 2×종류(1~44) 유닛·건물 수. 남은 자리가 둘 미만이면 게임이 상태 0x46 으로 전투를 끝낸다 (439830).
  - 불러오기 DLL `replay.c`: 끝 줄(4) 뒤에 **결과 줄(5, 50바이트)** — 자리 상태·동맹·남은 유닛 수·게임 상태. 전투 뒤 화면이 표를 지운 것으로 보이면(참가 자리의 상태가 2·3·FD·FE 가 아님)
    프레임마다 찍어 둔 값(`snap_players`)을 쓴다 (출처 바이트 0 지금 값 · 1 찍어 둔 값). 옛 재생기는 끝 줄에서 멈추므로 그대로 읽는다.
  - 승패 규칙 (`samguk_replay.results` = rtsarena `arena/games/samguk.py results` — **둘을 같이 고친다**): 기록이 끝났을 때 남은 사람(상태 2·3, 유닛 > 0)이 모두 서로 동맹이고 나간 사람이 있으면
    남은 쪽 승 · 나간 쪽 패. 먼저 나간 사람의 기록(모두 남은 채 끝남)·게임이 꺼진 기록은 모름 → 이긴 쪽이 올린 리플레이가 가린다. 결과 줄이 없는 옛 기록(1.0.67 까지)은 혼자 남았을 때만. 관전자 자리는 뺀다.
  - 업로드: `Samguk.uploader()` = `arena_core/replay_upload` (`.sgreplay` → rtsarena 0.9.10 `POST /api/samguk/replays`), `samguk_replay.worth_uploading` = 끝까지 기록된 인터넷 대전 · 사람 둘 이상 · 컴퓨터 없음.
    게임이 끝나 리플레이를 모은 직후 한 번 + 30초마다. `stats_url` = 사이트 `/samguk/` (전적 사이트 단추가 생긴다).
  - 사이트: 같은 경기 = 참가자 + 시작 난수(모든 PC 가 같다). 리플레이로 가린 승패를 리더보드에 넣는 유일한 게임(`REPLAY_RESULTS`). 두 리플레이의 승패가 다르면(서로 상대가 끊겼다고 본 경기) '확인 불가'.
  - 시험 `tests/test_samguk_replay.py`(규칙·가짜 게임으로 결과 줄) · rtsarena `SamgukTests`. **실제 게임 확인 전** — 특히 스스로 나간 사람의 상태가 상대 PC 에서 0xFE 가 되는지, 전투가 끝난 직후의 표가 그대로인지(출처 바이트로 보인다).
- **설치 정보(레지스트리)**: SamKook.exe 는 시작할 때(0x4104E0) HKLM `…\Uninstall\U2D_SAM` 의 CDDir·InstallDirectory·KEY·SN 을 읽고(없으면 '게임을 먼저 설치 하셔야 합니다'),
  InstallDirectory(0x476930)를 자료 폴더로 쓴다. DGGL 이 넣던 것 → `arena_games/samguk_reg.ensure` 가 게임·재생 전에 InstallDirectory = 통합런처의 게임 폴더,
  나머지는 게임 폴더 `DOOGIE\_SamKook.reg` 값으로 (winreg, 32비트 보기; DisplayName 은 넣지 않음; 제품 번호 KEY·SN 은 저장소·기록에 넣지 않는다). 값이 없고 채울 파일도 없으면 실행 전에 알린다.
- **게임 시작을 눌러도 반응 없음 = 0xC0000135 (v1.0.58, 2026-12-25 사용자 PC `freenet.log`)**: 패치한 실행 파일은 runtime 폴더에 있고 게임 폴더의 `_INMM.dll` 은
  '작업 폴더에서 찾기'로 불러온다. 설치형 통합런처(PyInstaller)가 부른 SetDllDirectory(_internal) 은 **자식 프로세스에 물려지고 작업 폴더를 DLL 찾는 길에서 뺀다** → DLL 없음.
  `E.spawn_game`: 띄우는 동안만 `SetDllDirectoryW(None)` (뒤에 되돌림) + 게임 폴더를 PATH 맨 앞에. 바로 끝난 종료 코드는 상태 줄에 알린다 (`EXIT_NOTES`).
  **실행 파일을 게임 폴더 밖에서 띄우는 새 게임은 같은 처리를 할 것** (개발 PC 의 python 실행·CI 시험에서는 드러나지 않는다).
- **뜨자마자 꺼짐 (종료 코드 0, v1.0.59 사용자 PC) → 화면 모드 기본 = 창모드 (2026-12-25 사용자 지시)**: 원본 전체화면에서는 게임이 1~2초 만에 창 없이 끝났고 창모드(cnc-ddraw)는 정상.
  게임은 화면 준비(0x44AF6B 의 44C9A0)가 실패하면 오류 창 없이 끝난다. `E.DEFAULT_DISPLAY = 1` (원본 런처 기본은 0 — 이것만 다르다), 8초 안에 끝나면 상태 줄에 화면 모드를 바꿔 보라는 안내,
  `replay.log` 의 `game closed (state, main menu N times, matches N)` 로 어디까지 갔는지 남긴다.
- **메뉴 화면의 입력 칸·단추가 그림과 어긋남 (2026-12-27 사용자 리포트 '1280 해상도로 인터넷 플레이 — 로그인·계정 만들기·방 만들기')**: 게임의 메뉴는 Win32 대화상자다
  (리소스 16개, 모두 320×240 단위 · 글꼴 "System" 10pt · WS_POPUP; CreateDialogParamA 7곳·DialogBoxParamA 9곳). System 글꼴이 8×16 일 때 640×480 픽셀이고 게임은 그 위에 640×480 그림을 그린다.
  창모드의 cnc-ddraw 는 프로세스를 DPI 인식으로 바꾼다 → **Windows 배율이 100% 가 아니면**(125% = 글꼴 10×20) 대화상자와 컨트롤이 그만큼 커지고 그림은 그대로 (원본 전체화면은 cnc-ddraw 가 없어 맞는다).
  `arena_games/samguk_p2p/dialogs.c`(불러오기 DLL 에 넣어 컴파일, 표시 문자열 `… loader 3`): 실행 파일 import 표의 두 함수를 받아, 게임이 WM_INITDIALOG 를 처리한 직후 단위(MapDialogRect)가 8×16 이 아니면
  대화상자·컨트롤의 자리·크기를 8/가로 · 16/세로 로 줄이고 16픽셀 글꼴(System, 안 되면 굴림)을 넣는다. 콤보 상자는 펼친 높이로. 배율 100% 면 아무것도 안 함. 끄기 = 환경 변수 `SAMGUK_DIALOG_FIT=0`.
  게임은 컨트롤을 스스로 옮기지 않는다(SetWindowPos 없음). 시험 `tests/test_samguk_dialogs.py` (Windows: `test/dialog_host.c` + `dialog.rc` — 글꼴을 크게 한 대화상자로 같은 상황). **실제 게임 확인 전.**
  남은 것: 메뉴는 여전히 창의 왼쪽 위 640×480 자리에만 나온다 (cnc-ddraw `fixchilds=2` — 창 크기만큼 늘리지는 않는다, 원본 런처도 같음).
- 배경음악: SamKook.exe 도 `_INMM.dll` 을 쓴다 → 게임 시작 전에 `iop_inmm.ensure` (임팩트 오브 파워와 같은 처리, 원본 런처에는 없던 것).
- 맵: 게임 시작 때·⚙ `맵 다운로드` — GitHub `maps/catalog.tsv` (못 받으면 들어 있는 목록)의 맵을 게임 `Mission` 폴더에 (크기·SHA-256·P32M 확인, 있는 파일은 덮어쓰지 않음).
- **옮기지 않은 것** (삼국통일): 자체 업데이트(통합런처가 대신), 충돌 진단 모드(GameMonitor.exe — 게임을 디버거로 띄움: 백신 규칙), 맵 미니맵 프리뷰(MapPreviewRenderer.exe — 게임의 MapEditor.dll 을 쓰는 x86 도우미),
  hosts 파일 열기, 네트워크 지연 측정(ICMP), F2 등 게임 안 기능은 패치에 들어 있어 그대로 된다.
- **자동 반영**: `sync-samguk.yml`(매시 12분, SamKookLauncher.cs AssemblyVersion 비교). 패치(*Patch.cs·manifest)만 바뀐 판은 그대로 통과.
  손으로 옮긴 파일(`sync_samguk.PORTED`)은 **판 번호만 바뀐 것은 같은 것으로 본다**(`port_hash`) — 그 밖에 바뀌면 이식 계약 실패 → 이슈 → 맞추고 `python tools/sync_samguk.py --mark-ported`.
  원본이 새 `*Patch.cs` 를 더하면 도우미는 자동으로 컴파일하지만 Main.cs 가 부르지 않으므로 `test_patch_order_is_the_launchers` 가 실패한다. 변수 `SAMGUK_AUTO_RELEASE=true` 는 사용자가 켜는 설정.
- 아이콘 = 사용자가 준 SamKook.exe 의 32×32 256색 아이콘, 대표 그림 = 사용자가 준 그림 (2026-12-25). 설치본: NAS (arena.json `games.samguk.setup_url` = sharing/mXG0x0YNC), 기본 폴더 `Downloads\rtsarena\SamKook`.
- **실제 게임으로 확인하지 못한 것**: 전부 — 통합런처로 띄운 게임(패치는 원본 코드 그대로, mono 에서 실제 SamKook.exe 로 적용·해시 확인), NAS 서버 접속(서버 응답은 실제 게임의 받는 코드에 넣어 확인),
  NAS 설치본의 SamKook.exe 가 지원하는 판인지, Windows 의 csc 로 만든 도우미(첫 배포 빌드의 self-test `samguk_patcher` 가 확인).

## 설치 위치 (모든 게임 공통, 2026-12-01 사용자 지시)

- 기본 `C:\Users\<사용자>\Downloads\rtsarena\<게임 폴더>` (게임 모듈 `fallback_folder`: RhakMu · WangGun · Samchun2 · IOP · MMyth · [ESL]Syw2plus · SamKook).
  NAS ZIP 을 그 폴더에 풀고(ZIP 이 폴더 하나로 감싸져 있으면 벗김 — `installer.game_target` + `extract(strip=)`)
  설치 경로를 자동으로 지정한다. 설치 창에서 rtsarena 대신 다른 상위 폴더를 고를 수 있다.

## 전적 사이트 링크 (모든 게임 공통, 2026-12-04 사용자 지시)

- 게임 화면 오른쪽 위 `🏆 전적 사이트` = `GameModule.stats_url()` = `arena.json site_url` + `/<server_key>/`
  (rakmu · wanggun · samchun · iop · mmyth · esl). `games.<id>.stats_url` 로 바꿀 수 있다. `server_key` 가 없는 게임은 버튼이 없다.
  삼국통일(samguk)도 1.0.68 부터 버튼이 있다 (전적은 올린 리플레이로 만든다).

## 에러리포트

- **HTTPS 확인은 Windows 가 한다** (`net.use_system_trust` = truststore, `arena.main` 맨 앞 — 2026-12-05 다른 PC 에서 `CERTIFICATE_VERIFY_FAILED unable to get issuer certificate`).
  Python 은 Windows 저장소에 이미 있는 루트만 읽고, Windows 가 필요할 때 내려받는 루트·중간 인증서(자동 루트 업데이트·AIA)는 못 쓴다. 검사를 끄지 않는다.
  빌드 의존성 `truststore` (release.yml·build.bat), self-test 가 exe 안에 있는지 확인.
- `arena_core/reporter.py`: 리포트 만들기·보내기. 서버 = rtsarena `POST /api/reports` (X-Arena-Token = 업로드 토큰),
  주소는 `arena.json` 의 `report_url`. 서버에 못 붙으면 리포트를 `다운로드\RTS-Arena-error-report-<시각>.json` 으로 저장하고 알린다 (`save_unsent`). 로그: `%LOCALAPPDATA%\RTS-Arena\arena.log`.
- **분석 링크** (rtsarena 0.7.0, 2026-12-05 사용자 지시 "Claude 가 리포트를 분석할 수 있게"): 서버가 리포트마다 열쇠를 만들어 응답 `share` = `/r/<번호>/<열쇠>` →
  `reporter.send` 가 돌려주는 `Sent`(번호 문자열)의 `.share` = 리포트 주소 + 경로. 보낸 뒤 창에 [분석 링크 복사]. 그 링크는 로그인 없이 리포트 글(text/plain)을
  준다 (3일, IP·첨부 원본 제외) — 사용자가 Claude 대화에 붙여 넣으면 WebFetch·브라우저로 읽어 분석한다. 관리 화면 상세에도 같은 링크(옛 리포트는 열 때 열쇠 생성).
- 게임 모듈은 `report_sections()` 로 진단 정보를 넣는다 (라크무 = 라크무 런처 `diag_report.build_report`).
  새 게임도 같은 방식으로 진단 정보를 제공한다. 비밀번호·토큰은 넣지 않는다.
- 리포트 창: 문제 종류(게임 중 튕김·무승부 / 방 입장 튕김 / 실행 오류 / 기타) + **첨부할 경기 리플레이**(기본 = 최근 경기).
  리플레이는 base64 로 첨부(1.4 MB 까지)하고 게임 모듈 `replay_summary(path)` 가 (경기 정보 `{"key","label"}`, 요약 글)을 준다.
  `key` = 같은 경기면 모든 PC 에서 같은 값 (라크무: 맵·시드·참가자, 태조왕건: 맵·참가자·끝난 시각 10분 단위).
  서버(rtsarena `reports.py`)는 같은 키의 리포트를 묶고, 라크무 .rkr 둘의 검사값(rand·유닛 해시·유닛 수; LCG 는 PC 마다 달라 제외)을
  비교해 **처음 어긋난 프레임·경기 시간**을 `/admin/reports/<번호>` 에 보여 준다. 새 게임도 `replay_summary` 를 구현한다.

## 실시간 접속자 (모든 게임 공통 — 새 게임도 똑같이)

- 상단 `● 접속 중 N명` = 통합런처를 켜 둔 사람 수, 게임 아이콘 오른쪽 아래 `● n` / 게임 화면 `● 서버 접속 n명` = 그 게임 프리서버 접속자.
- `arena_core/presence.py`: 30초마다 rtsarena `POST /api/presence` (익명 설치 ID·보고 있는 게임·실행 중 게임·버전·채팅 닉네임), 응답으로 접속자 수.
  닫을 때 leave. 서버가 없거나 실패하면 표시만 숨김. 주소 = `arena.json` 의 `presence_url` 또는 `site_url` + `/api/presence`.
- 서버(rtsarena `arena/online.py`, `deploy/ONLINE.md`)가 각 게임 서버 상태 JSON(`<KEY>_ONLINE_URL`, 키 `online`)을 모아 준다.
- **새 게임 추가 조건**: 게임 모듈에 `server_key`(= rtsarena 키) 지정 + 게임 서버가 `{"online": n}` JSON 을 주고 rtsarena 스택에
  `<KEY>_ONLINE_URL` 추가. `tests/test_presence.py` 가 모든 모듈의 server_key 를 검사한다.
  현재: rhakmu→rakmu(server 0.9025 /online 필요, new-rakum PR #37), wanggeon→wanggun(/healthz sessions), cheonmyeong2→samchun(/healthz),
  iop→iop(iop 스택 /healthz 6308 — rtsarena 스택에 `IOP_ONLINE_URL` 이 있어야 보인다. rtsarena compose 기본값에 넣음, arena 0.3.0),
  mmyth→mmyth(mmyth 스택 /healthz 6113, rtsarena 0.5.0 `MMYTH_ONLINE_URL`).
  ⚠ NAS 의 rtsarena 가 0.5.0 보다 옛 버전이면 `/api/online` 의 servers 에 mmyth 가 없어 천년의신화 접속자가 안 보인다 (2026-12-05 실제 확인).
  사이트가 서버 목록은 줬는데 그 게임이 없으면 아이콘에 회색 `● ?`, 게임 화면에 '서버 접속자 정보 없음 (전적 사이트 업데이트 필요)' (`Presence.has_servers`).

## 채팅 (상단 `● 접속 중 N명 · 채팅` 을 누르면 열림, 2026-12-03 사용자 지시)

- 도배 제한(간격·1분 글 수)은 없다 (rtsarena 0.8.1, 2026-12-06 사용자 지시).
- `arena_core/chat.py` ↔ rtsarena `/api/chat` (arena 0.3.0, `arena/chat.py`, deploy/ONLINE.md). 주소 = `arena.json` 의 `chat_url` 또는 `site_url` + `/api/chat`.
  글은 서버 메모리에 최근 200개만. 쓰려면 접속자(presence 하트비트를 보낸 익명 설치 ID)여야 한다. 계정·이름은 보내지 않는다.
- 닉네임: 처음엔 무작위(`chat.nickname` — 형용사 + 동물 + 숫자), 채팅 창 [닉네임 바꾸기] 또는 상단 ⚙ 메뉴 `닉네임 바꾸기…`로 직접 정할 수 있다(`chat.set_nickname`, 16자 이하)
  · [닉네임 다시 뽑기]. settings.json `chat_nick` 에 저장돼 통합런처를 다시 켜도 그대로다 (2026-12-05 사용자 지시).
- **접속자 닉네임 목록 (2026-12-05 사용자 지시)**: 채팅 창의 `● 접속 중 N명` 을 누르면 지금 통합런처를 켜 둔 사람들의 닉네임이 나온다
  (`ChatWindow.show_users`). 런처가 하트비트에 닉네임을 함께 보내고, rtsarena 0.6.0 이 `/api/chat` 응답 `users` 로 돌려준다
  (`Presence.nicks` — 닉네임을 안 보내는 옛 런처는 '이름 없음 n명'; 설치 ID·IP 는 내보내지 않는다). 옛 전적 사이트면 '아직 받지 못했습니다'.
- 알림 글: `enter` = 통합런처에서 게임을 멀티로 실행했을 때 런처가 보냄 (`on_play`, action 이 `single` 이 아니면 — 새 게임도 자동),
  `room` = rtsarena 가 게임 서버 상태 JSON 의 `rooms` 가 늘어난 것을 보고 직접 남김 (게임 서버는 고칠 것 없음, 누가 만들었는지는 모름).
- 채팅 창이 열려 있으면 3초, 아니면 12초마다 읽는다. 새 글 수는 상단 표시에, 트레이에 숨어 있을 때는 풍선 알림으로 (설정 `tray_notify`).
- 화면은 `arena.ChatWindow`. 스레드 → 화면은 `app.events.put(("call", fn))`. 시험: `tests/test_chat.py`.

## 트레이 아이콘 (2026-12-03 사용자 지시)

- 창을 닫을 때 트레이로 남길지 묻는다 (`arena.ask_close`, [다음부터 묻지 않기] → settings `close_action` = tray / exit / 없음=묻기).
  상단 ⚙ 메뉴에서 바꿀 수 있다 (닫을 때 동작·알림·지금 트레이로 보내기).
- `arena_core/tray.py`: 추가 라이브러리 없이 Win32(ctypes) — 자기 스레드의 숨은 창 + Shell_NotifyIcon. 왼쪽 클릭 = 열기,
  오른쪽 클릭 = 메뉴(열기·채팅·알림·종료), 풍선 클릭 = 채팅. 아이콘은 창이 숨어 있을 때만 뜬다. 아이콘을 못 띄우면 숨기지 않고 종료한다.
- 통합런처를 한 번 더 실행하면 이미 켜진 창을 앞으로 보여 주고 새 프로세스는 끝난다 (`tray.find_and_show`, 숨어 있든 아니든 — 둘이 뜨면
  트레이 아이콘도 둘. 끝나는 중(`Tray.closing`)인 창은 거절해 자체 업데이트 뒤 다시 시작은 그대로). 트레이에 있어도 접속자·채팅·리플레이 업로드 등은 계속 돈다.
- **트레이 아이콘은 하나만 (2026-12-08 사용자 지시)**: 고정 GUID(`tray.ICON_GUID`, NIF_GUID)로 넣고 넣기 전에 같은 GUID 를 지운다 → 강제 종료·튕김으로
  지우지 못한 예전 프로세스의 '유령' 아이콘이 쌓이지 않는다. GUID 로 안 되면 예전 uID 방식. Windows 끄기·로그아웃(WM_ENDSESSION)에도 지운다.
- self-test(`--self-test`)가 exe 안에서 트레이 창이 만들어지는지 확인한다.

## P2P 게임 포트 (방장 PC 로 직접 접속하는 게임 — 새 게임도 똑같이)

- 게임 모듈 `p2p_ports = [("UDP", 6112)]` (태조왕건). 게임 시작 때 `arena_core/portmap.py` 가 윈도우 방화벽 인바운드 허용 +
  공유기 UPnP 포트 전달을 한다. 실패해도 창은 띄우지 않는다(홀펀칭·중계로 방장도 됨, 사용자 확인) — 결과는 로그·진단 리포트에만. 닫을 때 전달 해제.
- **태조왕건 홀펀칭 (wgp2p)**: 라크무 rkp2p 를 `tools/make_wgp2p.py` 가 이름·포트만 바꿔 `arena_games/wanggun_p2p/` 로 만든다
  (WG_Net.dll 은 TG_Net.dll 과 같은 구조: WGNet_*, UDP 6112. 만든 파일은 직접 고치지 않음, `--check` 를 테스트가 부름).
  게임 시작 때 `arena_games/wanggun_holepunch.py` 가 **수정 게임 폴더**(.wanggun-launcher\…\replay-<해상도>)의 WG_Net.dll 을
  프록시로 바꾸고(원래 것은 WGNetOrg.dll) wgp2p.ini(server = games.wanggeon.server_ip : p2p_port 9000)를 쓴다. 공인 IP 서버일 때만 켬.
  서버 = 태조왕건 더미서버 2.2+ UDP 9000 (wanggun PR #1, 라크무 P2PRendezvous 와 같은 RKP2 규약). 실패해도 예전처럼 직접 보냄.
  빌드: `python arena_games/wanggun_p2p/build.py` (zig). 시험: tests/test_wgp2p.py (Windows 에서 두 시험 게임이 실제로 홀펀칭·중계).
- 이유: NAS 로비 서버는 참가자에게 방장의 공인 IP 를 준다. 방장 공유기가 그 포트를 막으면 참가자가 방에 들어가자마자 로비로 튕긴다
  (예전엔 Radmin VPN 가상 LAN 이라 문제없었음). 라크무는 자체 홀펀칭(rkp2p)이 있어 쓰지 않는다.

## 현재 상태 (규칙 대비)

싱글/멀티, 리플레이 목록·게임 화면 재생, 맵 에디터, 타일 모드, 리플레이 자동 기록, 전적 업로드,
마우스 가두기, 방 알림, 설치(NAS ZIP) — 모두 통합런처가 직접 실행. 라크무 런처 exe 는 쓰지 않음.
태조왕건: 게임 시작(수정 게임 준비·경기 자동 기록), 리플레이 목록·재생, 맵 에디터(MapEditor.exe 호환 적용), 설치(NAS ZIP)
— 통합런처가 직접 실행. 태조왕건 런처 exe 는 쓰지 않음 (빌드 때 데이터 파일만 꺼냄).
삼국지천명2: 게임 실행(패치·서버 주소·경기 자동 기록), 리플레이 목록·재생·영구 저장, 에디터, 화면 설정, 리플레이 업로드
— 통합런처가 직접 실행 (C# 은 Python 이식, 리플레이 엔진은 원본 Python). 삼국지천명2 런처 exe 는 쓰지 않음.
천년의신화: 게임 시작(실행 파일 준비·리플레이 기록·인터넷 대전 서버·중계), 리플레이 목록·재생, 맵 에디터, 단축키·음량 설정
— 통합런처가 직접 실행 (C# 은 Python 이식, 게임 엔진은 원본 C++ 을 빌드 때 컴파일). 천년의신화 런처 exe 는 쓰지 않음.

## 자동 반영 (라크무 런처 → 통합런처)

- `.github/workflows/sync-rhakmu.yml` (매시 17분): new-rakum 라크무 런처 버전이 `UPSTREAM.json` 보다 새로우면
  소스를 다시 옮겨 오고 Windows 에서 테스트(계약 검사 포함), `ARENA_VERSION` 을 올린 커밋을 만든다.
- 기본: `sync/rhakmu-v<버전>` 브랜치 + 이슈로 알림 → 사람이 main 에 병합하면 release.yml 이 배포.
  저장소 변수 `RHAKMU_AUTO_RELEASE=true` 는 사용자가 직접 켜는 설정이며, 켜면 바로 main·Release 까지 간다.
- 계약 검사 실패 = 라크무 쪽에 새 메서드·속성이 생김 → 배포하지 않고 이슈. `rhakmu_engine.py` 를 맞춘다.
- 전적 업로드 토큰: 저장소 Secret `ARENA_UPLOAD_TOKEN` (new-rakum·NAS rtsarena 와 같은 값). **없으면 라크무·태조왕건 리플레이 업로드가 401** (에러리포트는 토큰 없이 받음).

## 빌드 (release.yml, 2026-12-25 사용자 지시 '빌드 시간 최적화' — 8~15분 → 약 4분 + 올리기)

- 작업 셋: **test**(시험) 와 **build**(exe·설치 프로그램·self-test·설치 시험)가 나란히 돌고, 둘 다 통과해야 **publish**(Release·arena.json)가 돈다.
  공통 준비(도구 설치·게임 안 DLL·도우미 빌드·비밀 값)는 `.github/actions/prepare/action.yml` 하나 — **새 빌드 단계는 여기에** 넣는다.
- 시험은 `pytest -n 4 --dist loadfile` (파일 하나는 한 작업자에서 차례로, 파일끼리 나란히 — 387초 → 80초). 한 파일 안의 시험끼리만 순서·포트를 공유한다고 볼 것:
  **다른 시험 파일과 같은 고정 포트·같은 임시 파일 이름을 쓰지 않는다.** 건너뛴 시험 수(지금 Windows 13)가 늘면 까닭을 본다 (`-rs`).
- pip·zig 결과는 보관(cache)하지만 실제로 줄어든 시간은 대부분 '나란히' 에서 나왔다. sync-*.yml 은 예전 그대로 (원본이 바뀔 때만 돈다).

## 배포

README '배포 (새 버전)' 참고. Release 는 사용자가 배포를 요청했을 때만 만든다.
