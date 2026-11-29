"""Refresh user maps before starting an isolated game runtime."""
import hashlib
import shutil
from pathlib import Path


def sync_maps(game_dir, runtime_dir, only_missing=False):
    source = Path(game_dir).resolve() / 'Maps'
    destination = Path(runtime_dir).resolve() / 'Maps'
    if source == destination or not source.is_dir():
        return 0
    count = 0
    for folder in ('Multi', 'Single', 'DOWNLOAD'):
        origin = source / folder
        if not origin.is_dir():
            continue
        for path in origin.rglob('*'):
            if not path.is_file() or path.suffix.lower() != '.wgm':
                continue
            target = destination / folder / path.relative_to(origin)
            data = path.read_bytes()
            if target.exists():
                if only_missing:
                    continue
                old = target.read_bytes()
                if old == data:
                    continue
                # Preserve maps previously saved directly in the runtime folder.
                backup = target.with_name(target.name + '.' + hashlib.sha256(old).hexdigest()[:12] + '.before-sync.bak')
                if not backup.exists():
                    backup.write_bytes(old)
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(target.name + '.sync.tmp')
            temp.write_bytes(data)
            temp.replace(target)
            count += 1
    return count


def sync_registered_maps(runtime_dir):
    """Import old installation maps without letting them override configured maps."""
    import winreg
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'Software\TRIGGER\Wang', 0, winreg.KEY_READ | view) as key:
                game_dir, _ = winreg.QueryValueEx(key, 'GamePath')
            sync_maps(game_dir, runtime_dir, only_missing=True)
        except OSError:
            continue
