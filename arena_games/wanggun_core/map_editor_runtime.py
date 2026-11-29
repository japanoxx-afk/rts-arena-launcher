"""Install the bundled DirectDraw compatibility layer for the supported editor."""
import hashlib
import re
import sys
import zipfile
from pathlib import Path

EDITOR_HASH = '0ec003f7d393e3962691074dfe5c6f519212aab415efb7bb2127d03b52ddc649'
WRAPPER_HASH = '85e0f7d530dfda134793a57cb3e76b0287dcc96892ee57162dd68f47283b03a9'
PROFILE = '\n[MapEditor]\nrenderer=gdi\nwindowed=true\nfullscreen=false\nwidth=0\nheight=0\nmaintas=false\nboxing=false\ndevmode=true\nadjmouse=false\nsavesettings=0\n'


def prepare_editor(game_dir, base_dir):
    game = Path(game_dir)
    editor = game / 'MapEditor.exe'
    if not editor.is_file():
        return 'MapEditor.exe 없음'
    backup_editor = game / 'MapEditor.exe.before-directions-v69.bak'
    checked_editor = backup_editor if backup_editor.exists() else editor
    if hashlib.sha256(checked_editor.read_bytes()).hexdigest() != EDITOR_HASH:
        return '지원하지 않는 MapEditor 버전: 호환 설정을 변경하지 않았습니다.'
    dll = game / 'ddraw.dll'
    if dll.exists() and hashlib.sha256(dll.read_bytes()).hexdigest() != WRAPPER_HASH:
        return '다른 ddraw.dll이 있어 MapEditor 자동 수정을 생략했습니다.'
    ini = game / 'ddraw.ini'
    before = ini.read_bytes() if ini.exists() else None
    # Preserve every other executable's settings and the original file encoding.
    text = before.decode('utf-8-sig') if before is not None else '[ddraw]\nrenderer=auto\n'
    matches = list(re.finditer(r'^\s*\[([^]\r\n]+)\][^\r\n]*', text, re.M))
    for index, match in enumerate(matches):
        if match.group(1).strip().lower() == 'mapeditor':
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            text = text[:match.start()] + text[end:]
            break
    output = (text.rstrip() + '\n' + PROFILE).encode('utf-8')
    if not dll.exists():
        bundle = Path(getattr(sys, '_MEIPASS', base_dir)) / 'runtime-patches.zip'
        with zipfile.ZipFile(bundle) as archive:
            data = archive.read('1280x720/ddraw.dll')
        if hashlib.sha256(data).hexdigest() != WRAPPER_HASH:
            raise ValueError('MapEditor 호환 파일 검증 실패')
        dll.write_bytes(data)
    if output != before:
        backup = game / 'ddraw.ini.before-mapeditor.bak'
        if before is not None and not backup.exists():
            backup.write_bytes(before)
        temp = game / 'ddraw.ini.mapeditor.tmp'
        temp.write_bytes(output)
        temp.replace(ini)
    from terrain_runtime import install_editor
    bundle = Path(getattr(sys, '_MEIPASS', base_dir)) / 'runtime-patches.zip'
    with zipfile.ZipFile(bundle) as archive:
        install_editor(game, archive)
    return 'MapEditor 호환 설정 및 2시·10시 지형 적용 완료'
