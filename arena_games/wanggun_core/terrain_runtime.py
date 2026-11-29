"""Hash-gated installation of additive editor terrain assets."""
import hashlib
import json
from pathlib import Path


def install_terrain(game, archive):
    game = Path(game)
    manifest = json.loads(archive.read('terrain/manifest.json'))
    pending = []
    for name, spec in manifest['files'].items():
        target = game / name
        if not target.is_file():
            raise ValueError(f'지형 파일 없음: {name}')
        current = target.read_bytes()
        digest = hashlib.sha256(current).hexdigest()
        if digest == spec['after']:
            continue
        source = current
        if digest == spec.get('previous') and digest != spec['before']:
            backup = target.with_name(target.name + '.before-directions-v69.bak')
            if not backup.is_file():
                raise ValueError(f'이전 지형의 원본 백업이 없습니다: {name}')
            source = backup.read_bytes()
        if hashlib.sha256(source).hexdigest() != spec['before']:
            raise ValueError(f'지원하지 않는 지형 파일: {name}. 원본은 변경하지 않았습니다.')
        data = source + archive.read(spec['member']) if spec['append'] else archive.read(spec['member'])
        if hashlib.sha256(data).hexdigest() != spec['after']:
            raise ValueError('지형 패키지 검증 실패')
        pending.append((target, current, data))
    for target, current, data in pending:
        backup = target.with_name(target.name + '.before-directions-v69.bak')
        if not backup.exists():
            backup.write_bytes(current)
        temporary = target.with_name(target.name + '.terrain.tmp')
        temporary.write_bytes(data)
        temporary.replace(target)


def install_editor(game, archive):
    from tools.build_editor_directions import patch_editor, EDITOR_HASH
    game = Path(game)
    target = game / 'MapEditor.exe'
    backup = game / 'MapEditor.exe.before-directions-v69.bak'
    original = backup.read_bytes() if backup.exists() else target.read_bytes()
    if hashlib.sha256(original).hexdigest() != EDITOR_HASH:
        raise ValueError('지원하지 않는 맵에디터입니다.')
    manifest = json.loads(archive.read('terrain/manifest.json'))
    output = patch_editor(original, manifest['labels'], asset_root=game)
    current = target.read_bytes()
    if current != original and current != output:
        raise ValueError('다른 수정 맵에디터가 있어 자동 적용하지 않았습니다.')
    install_terrain(game, archive)
    if current != output:
        if not backup.exists():
            backup.write_bytes(original)
        temp = target.with_suffix('.terrain.tmp')
        temp.write_bytes(output)
        temp.replace(target)


def install_registered_terrain(archive):
    """Keep the original authentication/startup flow and update its asset source."""
    import winreg
    seen = set()
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'Software\TRIGGER\Wang', 0, winreg.KEY_READ | view) as key:
                folder, _ = winreg.QueryValueEx(key, 'GamePath')
        except OSError:
            continue
        game = Path(folder).resolve()
        if game in seen:
            continue
        seen.add(game)
        # This directory supplies assets, not the launched executable. All six
        # archives are hash-checked together by install_terrain before mutation.
        install_terrain(game, archive)
