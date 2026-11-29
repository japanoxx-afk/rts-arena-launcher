"""Version-aware launcher downloads with no running-file replacement."""
import os
from pathlib import Path
import re
import struct
import urllib.request
import json
import time
import base64

VERSION=re.compile(r"[0-9]+(?:\.[0-9]+){1,3}")
def version_key(version):
    if not isinstance(version,str) or not VERSION.fullmatch(version):raise ValueError("잘못된 런처 버전입니다.")
    parts=tuple(map(int,version.split('.')))
    return parts+(0,)*(4-len(parts))

def update_filename(version):
    version_key(version)
    return f"WangGunLauncher-v{version}.exe"

def check_manifest(url, current):
    request=urllib.request.Request(url+('&' if '?' in url else '?')+'t='+str(time.time_ns()),headers={'Cache-Control':'no-cache','Pragma':'no-cache','User-Agent':'WangGunLauncher/'+current})
    with urllib.request.urlopen(request,timeout=10) as response:
        data=json.loads(response.read())
    if data.get('encoding') == 'base64' and 'content' in data:
        data=json.loads(base64.b64decode(data['content']))
    latest=data.get('launcher_version')
    remote_key=version_key(latest)
    if remote_key < version_key(current):
        raise ValueError(f'서버 버전 정보(v{latest})가 현재 런처(v{current})보다 오래되었습니다. 최신 여부를 확인할 수 없습니다.')
    if remote_key == version_key(current):return None,None
    download=data.get('launcher_url','')
    if not isinstance(download,str) or not download.startswith('https://'):
        raise ValueError(f'v{latest}의 다운로드 주소가 등록되지 않았습니다.')
    return latest,download

def download_version(url,version,directory):
    if not isinstance(url,str) or not url.startswith('https://'):raise ValueError("업데이트 다운로드 주소가 올바르지 않습니다.")
    target=Path(directory)/update_filename(version)
    temporary=target.with_suffix('.exe.download')
    try:
        with urllib.request.urlopen(url,timeout=30) as response,temporary.open('wb') as output:
            while chunk:=response.read(1024*1024):output.write(chunk)
        with temporary.open('rb') as downloaded:
            header=downloaded.read(64)
            if len(header)<64 or header[:2]!=b'MZ':raise ValueError("다운로드한 파일이 Windows 실행 파일이 아닙니다.")
            offset=struct.unpack_from('<I',header,60)[0]
            downloaded.seek(offset)
            if downloaded.read(4)!=b'PE\0\0':raise ValueError("실행 파일 형식 검증에 실패했습니다.")
        os.replace(temporary,target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
