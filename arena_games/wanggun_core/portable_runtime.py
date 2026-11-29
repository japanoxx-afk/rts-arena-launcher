"""Install bundled, hash-checked runtime deltas beside an owned game installation."""
import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def runtime_root(base, config, mode):
    base = Path(base)
    legacy = Path(config.get('viewport_root', base.parent/'research/runtime' if base.name == 'dist' else base/'research/runtime'))
    bundle = Path(getattr(sys, '_MEIPASS', base))/'runtime-patches.zip'
    def terrain_ready(root):
        from terrain_runtime import install_terrain, install_registered_terrain
        with zipfile.ZipFile(bundle) as archive:
            install_registered_terrain(archive)
            install_terrain(root/f'replay-{mode}', archive)
        return root
    versioned = legacy/'0.90073'
    if (versioned/f'replay-{mode}'/'WangGun-Replay-Trial.json').is_file():
        return terrain_ready(versioned)
    bundle = Path(getattr(sys, '_MEIPASS', base))/'runtime-patches.zip'
    if not bundle.is_file():
        raise ValueError('수정 데이터가 없는 런처입니다. v0.90013 이상 전체 실행 파일을 받아 주세요.')
    game = Path(config.get('game_dir', ''))
    with zipfile.ZipFile(bundle) as z:
        from terrain_runtime import install_registered_terrain
        install_registered_terrain(z)
        manifest = json.loads(z.read('manifest.json'))
        for name, expected in manifest['source'].items():
            if not (game/name).is_file():
                raise ValueError(f'게임 설치 폴더에 {name}가 없습니다. WangGun.exe가 있는 폴더를 선택해 주세요.')
            if digest(game/name) != expected:
                raise ValueError(f'지원하지 않는 게임 버전입니다 ({name}). 원본 파일에는 패치를 적용하지 않았습니다.\n검사한 게임 폴더: {game}\n설정 탭에서 지원되는 원본 게임 폴더를 선택해 주세요.')
        root = game/'.wanggun-launcher'/manifest['id']
        folder = root/f'replay-{mode}'
        expected = manifest['modes'][mode]['engine']
        if folder.is_dir() and all((folder/('WangGun-Replay-Trial.exe' if n == 'exe' else n)).is_file() and digest(folder/('WangGun-Replay-Trial.exe' if n == 'exe' else n)) == h for n,h in expected.items()):
            from terrain_runtime import install_terrain
            with zipfile.ZipFile(bundle) as terrain_archive:
                install_terrain(folder, terrain_archive)
            return root
        if folder.exists():
            raise ValueError('기존 수정 폴더가 손상되었습니다. 게임을 종료하고 .wanggun-launcher 폴더를 다른 이름으로 옮긴 뒤 다시 실행해 주세요.')
        root.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix='prepare-', dir=root))
        try:
            for item in game.iterdir():
                if item.name.startswith('.') or item.suffix.lower() in ('.exe', '.err', '.wgr'):
                    continue
                if item.is_dir():
                    shutil.copytree(item, temp/item.name)
                else:
                    shutil.copy2(item, temp/item.name)
            for target, spec in manifest['modes'][mode]['patches'].items():
                data = bytearray((game/spec['source']).read_bytes())
                for offset, member in spec['segments']:
                    replacement = z.read(member)
                    data[offset:offset+len(replacement)] = replacement
                data = data[:spec['size']]
                if hashlib.sha256(data).hexdigest() != spec['sha256']:
                    raise ValueError('내장 수정 데이터의 검증 값이 일치하지 않습니다.')
                (temp/target).write_bytes(data)
            for name, member in manifest['modes'][mode]['files'].items():
                (temp/name).write_bytes(z.read(member))
            for name, h in expected.items():
                if digest(temp/('WangGun-Replay-Trial.exe' if name == 'exe' else name)) != h:
                    raise ValueError('설치된 수정 게임의 검증 값이 일치하지 않습니다.')
            from terrain_runtime import install_terrain
            install_terrain(temp, z)
            temp.rename(folder)
        finally:
            if temp.exists():
                shutil.rmtree(temp)
        return root
