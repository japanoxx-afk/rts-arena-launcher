# 삼국지 천명2 설치본 만들기 — 게임 폴더에서 꼭 필요한 파일만 새 폴더로 복사한 뒤 ZIP 으로 압축한다.
# 원래 게임 폴더는 건드리지 않는다 (복사만). 실행: 이 파일 오른쪽 클릭 → "PowerShell에서 실행"
$ErrorActionPreference = 'Stop'
$src = 'C:\Users\seo\Downloads\DGGL\Games\3KD2120g_Win'
$out = Join-Path $env:USERPROFILE 'Downloads\3KD2_설치본'
$game = Join-Path $out 'Samchun2'
$zip = Join-Path $env:USERPROFILE 'Downloads\Samchun2_setup.zip'

# 빼는 것: 런처·리플레이 엔진이 만든 실행 파일(3kd2-*.exe, 3kd2Edit-modern.exe), 그래픽 설정(통합런처가 다시 깖),
#          오류 기록, 개인 저장·스크린샷·리플레이, 백업, DGGL 실행기 파일
$files = @('3kd2-*.exe', '3kd2-*.bak', '3kd2Edit-modern.exe', 'ABORT*.TXT', 'ddraw.dll', 'ddraw.ini', 'ddraw.log',
           'option.ini', 'QUICK.SAV', '_3kd2.exe', '_3kd2Edit.exe', 'Woff.bat', 'Won.bat')
$dirs = @('launcher-backup', 'samchun-video', 'Replays', 'Screenshots', 'SAVE', 'DOOGIE', 'DosBox')

if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force $game | Out-Null
robocopy $src $game /E /NFL /NDL /NJH /NP /XF $files /XD ($dirs | ForEach-Object { Join-Path $src $_ }) | Out-Null
if ($LASTEXITCODE -ge 8) { throw "복사 실패 (robocopy $LASTEXITCODE)" }
New-Item -ItemType Directory -Force (Join-Path $game 'SAVE') | Out-Null      # 게임이 쓰는 빈 폴더
New-Item -ItemType Directory -Force (Join-Path $game 'Replays') | Out-Null

$orig = (Get-FileHash (Join-Path $game '3kd2.exe') -Algorithm SHA256).Hash
if ($orig -ne 'A0EE96931B3B74FCE739062D8E58253892510EF863E9127648AC38FD4D515F99') { throw "3kd2.exe 가 원본 1.20g 가 아닙니다: $orig" }

$size = (Get-ChildItem $game -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
"복사 완료: {0:N0} MB → {1}" -f $size, $game
if (Test-Path $zip) { Remove-Item -Force $zip }
"압축 중… (몇 분 걸립니다)"
Compress-Archive -Path $game -DestinationPath $zip -CompressionLevel Optimal
"설치본: {0} ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)
Read-Host "Enter 를 누르면 닫습니다"
