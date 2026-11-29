"""Launcher-side replay process supervision and configurable automatic retention."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from replay_commands import validate_events
from replay_store import ReplayStore, ReplayError
from replay_state import validate_state, adapt_resolution
from process_launch import independent_popen, external_popen


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def replay_executable(base, config, mode):
    if mode not in ('800x600','1024x576','1280x720','1024x768', '1280x1024', '1920x1080'):
        raise ReplayError('리플레이는 수정된 고해상도 게임에서 지원합니다.')
    base = Path(base)
    from portable_runtime import runtime_root
    root = runtime_root(base, config, mode)
    root = root.resolve()
    exe = root / f'replay-{mode}' / 'WangGun-Replay-Trial.exe'
    from map_sync import sync_maps, sync_registered_maps
    sync_registered_maps(exe.parent)
    sync_maps(config.get('game_dir', ''), exe.parent)
    try:
        metadata = json.loads(exe.with_suffix('.json').read_text(encoding='utf-8'))
        expected = metadata['engine']
        actual = {name: _digest(exe.parent / name) for name in expected if name != 'exe'}
        actual['exe'] = _digest(exe)
        if actual != expected or metadata['sha256'] != actual['exe']:
            raise ReplayError('리플레이 실행 파일의 검증 값이 일치하지 않습니다.')
        if f"{metadata['width']}x{metadata['height']}" != mode:
            raise ReplayError('리플레이 해상도가 일치하지 않습니다.')
        return exe, expected
    except (OSError, KeyError, json.JSONDecodeError) as error:
        raise ReplayError('리플레이 게임 파일이 설치되어 있지 않습니다.') from error


def _write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix('.next')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def start_session(base, config, mode, archive=None):
    speed=config.get('replay_speed',1)
    if speed not in (1,2,4):raise ReplayError('리플레이 배속은 1, 2, 4배만 지원합니다.')
    exe, engine = replay_executable(base, config, mode)
    from display_config import apply_runtime_display
    apply_runtime_display(exe.parent,mode,config)
    # Fast replay needs more render opportunities; normal recording stays at 60.
    from display_config import update_global
    ini=exe.parent/'ddraw.ini'
    ini.write_bytes(update_global(ini.read_bytes().decode('utf-8'),
                                 {'maxfps':240 if archive else 60}).encode('utf-8'))
    store = ReplayStore(Path(base) / 'Replays', config.get('replay_keep_matches', 20))
    session = Path(os.environ.get('LOCALAPPDATA', str(Path(base)))) / 'WGReplay' / 'sessions' / str(uuid.uuid4())
    session.mkdir(parents=True)
    # Native game/CRT uses ANSI filenames. Never substitute a '?' path.
    try:
        str(session).encode('ascii')
    except UnicodeEncodeError:
        raise ReplayError('리플레이 임시 폴더에 영문 경로가 필요합니다.')
    if archive is not None:
        parent = Path(archive).resolve().parent
        if parent not in (store.root, store.root / 'Imported', store.root / 'Permanent'):
            raise ReplayError('먼저 런처에서 리플레이를 불러와 주세요.')
        meta = ReplayStore(parent).inspect(archive)
        recorded_exe, recorded_engine = replay_executable(base, config, meta['resolution'])
        meta = ReplayStore(parent).extract(archive, session, expected_engine=recorded_engine)
        if meta.get('kind') != 'commands':
            raise ReplayError('자유 카메라 경기 리플레이가 아닙니다.')
        validate_events(session / '000001.events.bin')
        adapt_resolution(recorded_exe, exe, session)
        from replay_map import prepare_map
        prepare_map(session)
    total_ms = 0
    if archive is not None:
        import struct
        with (session/'000001.events.bin').open('rb') as events:
            version = events.read(8)
            while header := events.read(12):
                kind, frame, size = struct.unpack('<III', header)
                payload = events.read(size)
                if kind == 1 and version == b'WGEVENT2' and not struct.unpack_from('<I',payload)[0]:
                    total_ms += struct.unpack_from('<I',payload,len(payload)-4)[0]
    request = dict(builder_vehicle=2 if archive is None or meta.get('build_rules')=='escrow-v3' else 1 if meta.get('build_rules')=='escrow-v2' else 0, total_ms=total_ms,exe=str(exe), engine=engine, mode=mode,
                   keep_matches=store.keep_matches, action='play' if archive else 'record', store=str(store.root), session=str(session),replay_speed=speed,
                   navigation=archive is None or meta.get('navigation_rules')=='shared-waypoint-v1',
                   adjacent_spawn=archive is None or meta.get('spawn_rules')=='adjacent-perimeter-v2',
                   worker_phasing=2 if archive is None or meta.get('worker_rules')=='mobile-pass-v2' else 1 if meta.get('worker_rules')=='mobile-pass-v1' else 0,
                   build_reservations=archive is None or meta.get('build_rules') in ('escrow-v1','escrow-v2','escrow-v3')
                       or meta['engine']['WGReplay.dll']==engine['WGReplay.dll'])
    _write_json(session / 'request.json', request)
    args = [sys.executable]
    if not getattr(sys, 'frozen', False):
        args.append(str(Path(__file__).with_name('launcher.py')))
    args += ['--replay-worker', str(session / 'request.json')]
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    independent_popen(args, cwd=exe.parent, creationflags=flags)
    return session


def finalize_match(store, session, prefix, engine, mode, build_reservations=True, navigation=True, adjacent_spawn=True, worker_phasing=2):
    session = Path(session)
    if len(prefix) != 6 or not prefix.isascii() or not prefix.isdigit():
        raise ReplayError('잘못된 경기 기록 이름입니다.')
    if (session / f'{prefix}.failed').exists():
        raise ReplayError('기록 중 오류가 발생한 경기는 보관하지 않습니다.')
    done = session / f'{prefix}.done'
    if not done.is_file():
        raise ReplayError('경기 기록이 아직 마무리되지 않았습니다.')
    stats = validate_events(session / f'{prefix}.events.bin')
    rows = done.read_bytes().decode('cp949', errors='replace').splitlines()
    if not rows or int(rows[0]) != stats['last_frame']:
        raise ReplayError('경기 종료 프레임과 기록이 다릅니다.')
    payload = {f'000001.{suffix}': session / f'{prefix}.{suffix}'
               for suffix in ('initial.sav', 'state.bin', 'events.bin')}
    bundled_map = session / f'{prefix}.map.wgm'
    if bundled_map.is_file():
        payload['000001.map.wgm'] = bundled_map
    duration = max(0, done.stat().st_mtime - payload['000001.initial.sav'].stat().st_mtime)
    return store.finish_match(dict(kind='commands', engine=engine, resolution=mode,
                                   navigation_rules='shared-waypoint-v1' if navigation else 'native',
                                   spawn_rules='adjacent-perimeter-v2' if adjacent_spawn else 'native',
                                   worker_rules='mobile-pass-v2' if worker_phasing==2 else 'mobile-pass-v1' if worker_phasing else 'native',
                                   build_rules='escrow-v3' if build_reservations else 'native',
                                   map=rows[1] if len(rows) > 1 else '', map_embedded=bundled_map.is_file(), duration_seconds=round(duration),
                                   camera='free', perspective='observer', **stats), payload)


def run_worker(request_path):
    request_path = Path(request_path)
    request = json.loads(request_path.read_text(encoding='utf-8'))
    session, exe = Path(request['session']), Path(request['exe'])
    status = session / 'status.json'
    try:
        # Recheck after the launcher hands off, before starting the process.
        engine = dict(request['engine'])
        actual = {name: _digest(exe.parent / name) for name in engine if name != 'exe'}
        actual['exe'] = _digest(exe)
        if actual != engine:
            raise ReplayError('리플레이 게임 파일이 실행 전에 변경되었습니다.')
        action = request['action']
        speed=request.get('replay_speed',1)
        if speed not in (1,2,4):raise ReplayError('지원하지 않는 리플레이 배속입니다.')
        if action not in ('record', 'play'):
            raise ReplayError('지원하지 않는 리플레이 실행 방식입니다.')
        if action == 'play':
            validate_events(session / '000001.events.bin')
            validate_state(exe, session)
        process = external_popen([str(exe)], cwd=exe.parent,
                    env=dict(os.environ, WG_BUILDER_VEHICLE=str(request.get('builder_vehicle',2 if action=='record' else 0)), WG_REPLAY_TOTAL_MS=str(request.get('total_ms',0)), WG_REPLAY_MODE=action, WG_REPLAY_SESSION=str(session),WG_REPLAY_SPEED=str(speed),
                             WG_NAVIGATION='1' if request.get('navigation', action=='record') else '0',
                             WG_ADJACENT_SPAWN='1' if request.get('adjacent_spawn', action=='record') else '0',
                             WG_WORKER_PHASING=str(int(request.get('worker_phasing',2 if action=='record' else 0))),
                             WG_BUILD_RESERVATIONS='1' if request.get('build_reservations', True) else '0'))
        _write_json(status, dict(state='running', pid=process.pid, action=action))
        store = ReplayStore(request['store'], request.get('keep_matches', 20))
        seen = set()
        saved = []
        warnings = []
        def collect():
            for done in session.glob('*.done'):
                prefix = done.stem
                if prefix in seen:
                    continue
                seen.add(prefix)
                try:
                    archive = finalize_match(store, session, prefix, engine, request['mode'],request.get('build_reservations',True),request.get('navigation',action=='record'),request.get('adjacent_spawn',action=='record'),request.get('worker_phasing',2 if action=='record' else 0))
                    saved.append(str(archive))
                    # Finalized archives own the payload now; retaining staging
                    # copies would keep every match despite the configured retention limit.
                    for suffix in ('initial.sav','state.bin','events.bin','map.wgm','done'):
                        (session / f'{prefix}.{suffix}').unlink(missing_ok=True)
                except (OSError, ValueError) as error:
                    warnings.append(f'{prefix}: {error}')
                _write_json(status, dict(state='running', action=action, saved=saved, warnings=warnings))
        while process.poll() is None:
            if action == 'record':
                collect()
            time.sleep(.5)
        if action == 'record':
            collect()
        errors = list(session.glob('*.failed'))
        if errors:
            raise ReplayError(errors[-1].read_text(encoding='ascii', errors='replace'))
        # This game's native WinMain returns 1 on normal shutdown, including
        # verified playback. Windows exception exit codes still indicate failure.
        if process.returncode not in (0, 1):
            raise ReplayError(f'게임이 비정상 종료되었습니다 (종료 코드 {process.returncode}). 완료된 기록은 유지됩니다.')
        if action == 'play' and not any(session.glob('*.played')) and not any(session.glob('*.cancelled')):
            raise ReplayError('리플레이의 정상 종료를 확인하지 못했습니다.')
        if action == 'record' and list(session.glob('*.events.bin')):
            warnings.append('종료되지 않은 경기 기록은 보관하지 않았습니다.')
        _write_json(status, dict(state='finished', action=action, saved=saved, warnings=warnings,
                                verified_end=bool(list(session.glob('*.played')))))
        if action == 'play':
            for suffix in ('initial.sav','state.bin','events.bin','map.wgm'):
                (session / f'000001.{suffix}').unlink(missing_ok=True)
    except (OSError, ValueError) as error:
        _write_json(status, dict(state='failed', message=str(error)))
