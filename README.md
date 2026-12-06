# RTS-Arena Launcher (통합 RTS 런처)

> **다운로드: [RTS-Arena 설치 프로그램 (ZIP)](https://github.com/japanoxx-afk/rts-arena-launcher/releases/latest/download/RTS-Arena-Setup.zip)** — 압축을 풀고 `RTS-Arena-Setup.exe` 를 실행하면 `%LOCALAPPDATA%\Programs\RTS-Arena` 에 설치하고 바탕화면·시작 메뉴에 바로가기를 만든다 (v1.0.26~ 설치형).
>
> 전적 웹 사이트([rtsarena](https://github.com/japanoxx-afk/rtsarena))와 별개 저장소. 버전을 올려 main 에 push 하면
> GitHub Actions(`.github/workflows/release.yml`)가 Windows 에서 테스트·빌드하고 `v<버전>` Release 에 `RTS-Arena-Setup.exe` 를 올린다.

라크무 · 태조왕건 · 삼국지 천명2 런처를 하나로 묶는 배틀넷 스타일 통합런처입니다.
**라크무**와 **태조왕건**을 지원하고, 삼국지 천명2는 상단 게임 바에 '준비 중'으로 표시됩니다.

## 원칙

모든 게임 기능은 **통합런처가 직접 실행**합니다. 게임별 개별 런처를 띄워 기능을 맡기지 않습니다
(자세한 규칙과 이전 현황: [CLAUDE.md](CLAUDE.md)).

## 화면 구성

- **상단 바**: RTS-ARENA 로고, 디스코드·유튜브 아이콘 (클릭하면 브라우저로 열림)
- **실시간 접속자**: 상단 `● 접속 중 N명`(통합런처 사용자), 게임 아이콘 오른쪽 아래·게임 화면 제목 옆에 그 게임 프리서버 접속자
  (전적 사이트 `/api/online`, rtsarena `deploy/ONLINE.md`). 익명 설치 ID 만 보냅니다.
- **게임 바**: 게임 아이콘. 누르면 그 게임의 런처 화면으로 바뀝니다. **드래그하면 순서가 바뀌고** 저장됩니다.
- **왼쪽**: 게임 로고 / 해상도 / 실행 버튼(라크무 `멀티플레이`·`싱글플레이`, 태조왕건 `게임 시작`) / ⚙(설치 경로)
  - 게임이 없으면 `설치` 버튼 하나만 보입니다.
- **오른쪽 위**: `맵 에디터` · `리플레이` · `<게임> 업데이트 확인` (원본 런처 최신 버전과 비교)
- **상단 바 `⚠ 문제 보내기`**: 에러리포트를 전적 사이트(NAS)로 보냄. 게임 실행이 실패하면 오류 창에도 `에러리포트 보내기` 버튼이 뜹니다.
  보내는 내용(통합런처·게임 버전, PC 사양, 게임 파일 상태, 설정 — 비밀번호·토큰은 가림, 최근 오류·로그)은 `보낼 내용 보기`로 확인할 수 있고,
  보내면 리포트 번호를 알려 줍니다. 서버 쪽은 rtsarena `deploy/REPORTS.md` (`POST /api/reports`, 관리 화면 `/admin/reports`).
- **상단 바 `통합런처 업데이트`**: RTS-Arena 자체 새 버전 확인·설치 (새 게임 추가 등). 시작할 때도 자동 확인하며, 새 버전이 있으면 금색으로 표시
- **가운데**: 업데이트 내역 (각 게임 런처의 패치노트를 그대로 표시)
- **하단 상태 줄**: 다운로드·압축 해제 진행률, 취소

그 밖의 옵션(패치, hosts, 내부 해상도, 리플레이 기록 등)은 화면에 보이지 않고 통합런처 안의 게임 엔진(각 런처 소스)이 자동 적용합니다.
통합런처에는 로컬 서버 기능이 없습니다 (라크무: 싱글은 오프라인, 멀티는 저장된 서버 — 기본 공식 프리서버 /
태조왕건: hosts 를 태조왕건 서버(`arena.json` 의 `games.wanggeon.server_ip`)로 맞춘 뒤 실행, 싱글·멀티는 게임 안 메뉴).

태조왕건은 태조왕건 런처처럼 원본 게임 파일을 고치지 않고 게임 폴더 안 `.wanggun-launcher\` 에 수정본(내부 해상도별)을 준비해
실행하며, 경기를 자동 기록합니다 (기본 20경기, `%LOCALAPPDATA%\RTS-Arena\modules\wanggeon\Replays`).
맵 에디터는 설치 폴더의 `MapEditor.exe` 를 호환 설정·2시·10시 지형 적용 후 엽니다.

## 처음 실행 (게임이 없는 PC)

1. `설치` → "이미 설치되어 있어요" / "새로 설치할게요" 선택
2. 이미 설치됨 → 설치 폴더만 지정 (다운로드·압축 해제 생략)
3. 새로 설치 → 설치 위치 확인 (기본 `C:\Users\<사용자>\Downloads`, 직접 변경 가능)
   → NAS에서 ZIP 다운로드 → 압축 해제 → 게임 폴더를 찾아 설치 경로로 자동 등록
4. 설치 경로는 언제든 ⚙ → `설치 경로 변경`으로 바꿀 수 있습니다.

다운로드가 끊기면 다시 눌렀을 때 이어받습니다. ZIP 안의 한글(CP949) 파일명도 정상 처리합니다.

## 업데이트 구조

```
new-rakum (라크무 런처 소스)
   │  매시간 버전 확인 (sync-rhakmu.yml) → 소스 옮겨 옴 → Windows 테스트(계약 검사)
   ▼
rts-arena-launcher: ARENA_VERSION +1 → (병합 또는 자동) → Release (release.yml) + arena.json 갱신
   ▼
사용자 통합런처: 시작할 때 / '통합런처 업데이트' 버튼 → 새 설치 프로그램을 받아 조용히 실행 → 다시 시작
```

라크무·태조왕건 런처 exe 는 실행하지 않습니다. 각 런처의 소스가 통합런처 안에 들어 있고
(`arena_games/rhakmu_core`, `arena_games/wanggun_core`), 게임 실행·리플레이·맵 에디터 모두 통합런처가 직접 실행합니다.
태조왕건 런처 소스는 GitHub 에 최신본이 없어서, 새 버전이 나오면 sync-wanggun.yml 이 이슈로 알리고
소스 폴더에서 `python tools/sync_wanggun.py <폴더>` 로 옮겨 옵니다 (소스가 wanggun main 에 올라오면 자동).
구조와 규칙은 [CLAUDE.md](CLAUDE.md).

## 실행 / 빌드

```
run.bat              # 빌드 없이 Python 으로 바로 실행
build.bat            # 테스트 → PyInstaller → dist\RTS-Arena\ (폴더) → Inno Setup(installer\RTSArena.iss) → dist\RTS-Arena-Setup.exe
```

## 배포 (새 버전)

1. `arena_core/__init__.py` 의 `ARENA_VERSION` 을 올려 main 에 push 한다.
2. release.yml 이 Windows 에서 테스트 → rkp2p DLL 빌드 → exe 빌드 → `--self-test` → `v<버전>` Release 생성 →
   `arena.json`(버전·주소·크기·SHA256) 갱신까지 처리한다. 이미 설치된 통합런처는 다음 실행 때 업데이트를 안내한다.

라크무 런처가 새 버전을 내면 sync-rhakmu.yml 이 1번까지를 준비해 브랜치와 이슈로 알려 준다 (CLAUDE.md '자동 반영').

## 새 게임 추가

`arena_games/` 에 `GameModule`을 상속한 파일을 만들고 `arena_games/__init__.py`의 `MODULES`에 넣습니다.
필수 항목: `required_files`(설치 폴더 판별), `play_actions`, `check_module_update`, `notes`, `launch`.
`arena.json`의 `games.<id>`에 `version_url`, `setup_url`을 넣으면 됩니다.
프리서버 접속자 표시: 모듈의 `server_key` + 게임 서버 `{"online": n}` + rtsarena `<KEY>_ONLINE_URL`.
조건 정리: 개별 런처 소스를 `<game>_core/` 로 옮겨 오는 sync 도구 + 연결부 엔진 + 계약 검사 테스트 + 자동 반영 워크플로 + `report_sections()`.

## 폴더

| 경로 | 내용 |
|---|---|
| `arena.py` | 메인 화면 |
| `arena_ui.py` | 다크 테마 버튼·다이얼로그 |
| `arena_core/` | 설정, NAS 다운로드(Synology 공유 링크 해석), 압축 해제, 업데이트 |
| `arena_games/` | 게임 모듈 (`rhakmu.py`, `wanggun.py`) |
| `arena_games/rhakmu_core/` | 라크무 런처 소스 복사본 (`tools/sync_rhakmu.py`, 직접 고치지 않음) |
| `arena_games/rhakmu_engine.py` | 라크무 런처 코드를 통합런처 안에서 실행하는 연결부 |
| `arena_games/wanggun_core/` | 태조왕건 런처 소스 복사본 (`tools/sync_wanggun.py`, 직접 고치지 않음) |
| `arena_games/wanggun_engine.py` | 태조왕건 런처 코드를 통합런처 안에서 실행하는 연결부 |
| `arena.json` | 카탈로그 (통합런처 최신 버전·게임별 주소) |
| `tests/` | 설치·연동 테스트 |
