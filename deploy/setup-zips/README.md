# 게임 설치본(ZIP) 만들기

NAS 에 올려 두는 게임 설치본(`Samchun2_setup.zip`, `IOP_Win.zip` 등)을 개발 PC 의 게임 폴더에서 다시 만드는 스크립트.
통합런처가 `arena.json games.<id>.setup_url` 의 NAS 공유 링크에서 받아 `Downloads\rtsarena\<게임 폴더>` 에 푼다.

| 스크립트 | 원본 폴더 | 결과 | 확인 |
|---|---|---|---|
| `삼국지천명2-설치본-만들기.ps1` | `Downloads\DGGL\Games\3KD2120g_Win` | `Downloads\Samchun2_setup.zip` | `3kd2.exe` SHA-256 = 원본 1.20g |
| `임팩트오브파워-설치본-만들기.ps1` | `Downloads\DGGL\Games\IOP_Win` | `Downloads\IOP_setup.zip` | `iop.exe` = 패치 전 기준 파일 (`iop.exe.brainnet_backup`) |

- 원래 게임 폴더는 복사만 하고 고치지 않는다. 런처가 만드는 실행 파일·그래픽 설정·세이브·리플레이·개인 설정은 뺀다.
- IOP 는 CD 키 파일(`BIGBRAIN.DAT`)을 넣지 않는다 — 키는 저장소에 두지 않는다 (통합런처가 빌드 Secret 으로 만든다).
- 실행: 파일 오른쪽 클릭 → "PowerShell에서 실행". 원본 폴더 경로가 다르면 맨 위 `$src` 를 고친다.
- 천년의신화·태조왕건·라크무 설치본은 스크립트 없이 만든 것이다 (NAS 의 공유 파일).
