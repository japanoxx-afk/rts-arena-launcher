# 임팩트 오브 파워 설치본 만들기 — 게임 폴더에서 필요한 파일만 새 폴더로 복사한 뒤 ZIP 으로 압축한다.
# 원래 게임 폴더는 건드리지 않는다 (복사만). 실행: 이 파일 오른쪽 클릭 → "PowerShell에서 실행"
# 더 작게: PowerShell 에서  .\임팩트오브파워-설치본-만들기.ps1 -NoVideo   (오프닝·종족 동영상 326MB 제외 — 게임에서 확인 필요)
param([switch]$NoVideo)
$ErrorActionPreference = 'Stop'
$src = 'C:\Users\seo\Downloads\DGGL\Games\IOP_Win'
$out = Join-Path $env:USERPROFILE 'Downloads\IOP_설치본'
$game = Join-Path $out 'IOP'
$zip = Join-Path $env:USERPROFILE 'Downloads\IOP_setup.zip'

# 빼는 것: 시험·백업 실행 파일, 단축키 백업(*.bak), 그래픽 설정(통합런처가 다시 깖), 오류 기록, 개인 설정·프로필,
#          원본 데이터 중복 사본, 예전 화면 도구(dxwnd·DDrawCompat), 세이브·리플레이, DGGL 실행기 화면 자료
$files = @('_iop.exe', 'iop_private.exe', 'iop_replay.exe', 'iop.exe', 'iop.exe.brainnet_backup', '*.bak',
           'ddraw.dll', 'ddraw.ini', 'ERROR*.TXT', 'iop_launcher_config.json', '*.IID', 'BIGBRAIN.DAT', 'IOP.DAT')
$dirs = @('data_backup_original', 'dxwnd_new', '_ddrawcompat_backup', '_balance_patch', 'Replays', 'savegame', 'DosBox')
if ($NoVideo) { $dirs += 'Avi' }

if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force $game | Out-Null
robocopy $src $game /E /NFL /NDL /NJH /NP /XF $files /XD ($dirs | ForEach-Object { Join-Path $src $_ }) | Out-Null
if ($LASTEXITCODE -ge 8) { throw "복사 실패 (robocopy $LASTEXITCODE)" }
foreach ($d in 'savegame', 'char') { New-Item -ItemType Directory -Force (Join-Path $game $d) | Out-Null }

# 게임 실행 파일: 서버 주소·단축키 패치가 들어가지 않은 기준 파일(SHA-256 확인)을 iop.exe 로 넣는다
$want = '489f2217dc13e9b7b8b3fee97bd78843e70a2166f4ce50efc429c5cb1ec86028'
$clean = Join-Path $src 'iop.exe.brainnet_backup'
if ((Get-FileHash $clean -Algorithm SHA256).Hash.ToLower() -ne $want) { throw "기준 iop.exe 를 찾지 못했습니다: $clean" }
Copy-Item $clean (Join-Path $game 'iop.exe')

$size = (Get-ChildItem $game -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
"복사 완료: {0:N0} MB → {1}" -f $size, $game
if (Test-Path $zip) { Remove-Item -Force $zip }
"압축 중… (몇 분 걸립니다)"
Compress-Archive -Path $game -DestinationPath $zip -CompressionLevel Optimal
"설치본: {0} ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)
Read-Host "Enter 를 누르면 닫습니다"
