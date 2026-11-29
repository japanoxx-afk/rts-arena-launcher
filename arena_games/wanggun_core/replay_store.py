"""Atomic local match archives; never counts partial files as completed replays."""
import hashlib
import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
import zipfile

FORMAT_VERSION = 1
KEEP_MATCHES = 20
MAX_ARCHIVE_BYTES = 2 * 1024 ** 3
MAX_MEMBERS = 32
MAX_METADATA_BYTES = 65536
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\Z")
# v0.90009 command simulation is unchanged; v0.90010 adds observer drawing.
COMPATIBLE_BRIDGES = {
    # v66 replays use mobile-pass-v1; v67 chooses rules from recording metadata.
    '6136d2d56c5e426636c3edf0816ea541cc9ab6e151e5ec98b4cf8539b7304a6e',

    # Reviewed pre-v66 bridges; legacy movement rule chosen from match metadata.
    '5e7c0e7e620dbcee4dd549513d7874934202c463a684b19ee95471863119ca06',
    '764df8a2bf54b96bd0aba04609611b62cc02e2308b5994c63c170799ac44f1a9',
    'd6983e0847b75d6b5645dcb94cf9dc94f8f3d1464c84036ccf1fc225bcef570a',
    'f125b9372c5242ef7b6b4f8f0efbc997891efea22d4cf895ffae3747c781566e',
    'ff6d79f1867323bf2618427f98019202521a265e7bbeaba87d66f6150950a088',

    '5e7c0e7e620dbcee4dd549513d7874934202c463a684b19ee95471863119ca06', # v64: replay worker disables new mobile-pass rules for older recordings

    # v59-v63: reviewed display/input-only changes; command simulation unchanged.
    '764df8a2bf54b96bd0aba04609611b62cc02e2308b5994c63c170799ac44f1a9',
    'd6983e0847b75d6b5645dcb94cf9dc94f8f3d1464c84036ccf1fc225bcef570a',
    'f125b9372c5242ef7b6b4f8f0efbc997891efea22d4cf895ffae3747c781566e',

    'ccbadc51b16585ce1bfb513edf81d82f90c8e75c3eb67377ed1da95877854667', # v58: observer input and exit only
    '18cc55654de778f72635d81d5313cffca96ee342e6914df13afb3ac5f8a80e51', # v57: replay observer display only
    '8c30e2d810f9c4cd9ae53ab68ca6da0ddf9b41dd898bfee1d74c13e6a9878a7b', # v56: tooltip position only
    'b4e91696748e4f797afe3d97380fa1c89ec776fd2d12ea74dda60cbe1b62a548', # v55: same simulation, HUD hover correction only
    'e83c6594c3ca7a15c4f2a905c97f5b1c92355e83b04a8f6d3b37851c7d9cd7ba', # v54: same simulation; tooltip drawing changed only
    '42ff53860d1265ee4aba6d545f345b30a16f4561f4f70615430323f1520ee1d8', # v53 playback uses escrow-v2 builder rules
    'f25af1c7bf636f28f35b5d871369aac443e75d26dcb2d209dad46fa553e98cc6', # v52: legacy builder rules selected during playback
    'aad1c50f8c19bb357986e1093b38029f659cb95508d68a32952d04d5e97e0e82', # v48-v51: same simulation; v52 display and replay exit changes only
    '265ba4aa4510fff0448cf0b77b6080896b5a7645791e6261c7c1182d6419cbc4', # v47: static entrance rendering only
    '2ee0b2cd54ba7d67d032024e8462674acdf2350e8c2f94eb0b41366b802e9fb2', # v46: UI and ground entrance minimap display only
    'd6a914e19ffb1ae12ec4a87b8070b8f16fe8281c3152c8ac6e27ba6b7680e19b', # v45: resource preview changes rendering only
    'a473f9f765d97209e0efe876b62fb5633d43420f2f58414d691e5b934711a450', # v44: terrain drawing and minimap markers only
    '090426ea5170faeddaba7f577fbc9249926a1633cb09a0f1c33e58cd146b9eb2', # v43: terrain preview changes rendering only
    'e3f2ed2a4d4374399ac0438d3de45e4aa217b94be63d13084813145f417f9ae2', # v42: map portability does not change command simulation
    '0ae2086509b6537e6009318538cb2cc847638d7ac1a70fcf7ca81382b6feb4da', # v41: legacy replay keeps its original spawn rule
    '6756eca0d95c8c2829b907e6cc221eba1ef5acfc30553d6cbddd867ca91701e9', # v40: replay_runtime disables navigation for legacy recordings

    '5eb002eec71b1dc8881c73f49af4173219a2254284bcc329a7cb18a9e84ba84a', # v39: idle label visibility/position only

    '749fcc5199477da471718b03d0d616338812751a32481071b6d3816c52ee9ebc', # v38: v39 only adds idle count and observer HUD visibility
    '4ac55b995764ab96e132cb3541ff37ebfea9cc829960e37687123af3b30c84cb', # v37: replay_runtime disables new build escrow for legacy recordings
    '081bd94969160414e965d12a55b96501c3cff9bc2d1826f03a55ec826b9c2c4c', # v36: bottom edge input only
    'cd8648bea1dc679ca6d79cbd72bbc2fe6763973cd524d644346d2cfda727d1dc', # v35: observer elapsed clock only
    'a84155b28f314f44a9beecde0214f231743e1d5e06ecf62c63a857130f4846b8', # v34: HUD scroll input and passive network diagnostics only
    'e7fcd04ba3e9cbfb180c8c8c8bc0166bcf1954017fd9eedd5a629f1c5a267c3c', # v0.90033: native hero group shortcut and compositor only
    '9d0d641a39c7b57f76f6de9be4533842e43c58738cdb09b08d14655c6b4c1899', # v0.90032: hero layout and observer display only
    'a091cb0a57c7507c49a7a71c1a9ea76204c8cb7b4a7077c0f30b521c4aa05c7b', # v0.90031: HUD cache and notifications only
    '764ac8c8345c41d881e32c43dbc7adefb57fbbacf2021daf404f59e29153f36c', # v0.90030: visual filtering only
    'de76bef4f583486db7215c3207b60c1e66c5fcf00c68647604b85fb961c7cac5', # v0.90029: hero font readability
    '02bf03fd3d9604d977cd91896d3598011c553a662d5ef57cf3aa46b3fff3124c', # v0.90028: hero selection packet fix
    '9f75c1bfe0a9935ab5063ca50c275097ce5378c21bdf239b5eac08175bb63916', # v0.90027: hero display/input only
    '44a3ce67d53618042770454233f68cdf54f59cead90e13ba7d784b7e2af45f1a', # v0.90026: hero panel size only changed
    '868645e6820711181fb9d25c342ff968559090885dda3934c7672884cec0c963',
    # v23 HUD compositor; v24 changes replay waiting only, preserving simulation.
    'b5c30d2d6bde1048db1da23083d5716953122bb761289d8d5d7f1ea85ac5b176',
    'e21760ccb4f3dcaff4e241aa05f051fa852feb94617e372b33c9bd3563c90aaa',
    'bb4cedb75ee445f1e5810ffc100c9202a0a50386f7c4a8446ea23dd34f2a0c3c',
    '0a0d0c91289556e818ac68652b0acd8203f9719a19d0a4e645c4063faf47d9ea',
    '2ccb9a40680abccf4688bab4ea54996368791d1373be8f6ac4c9f16877730593',
    'fc311f0688d45d0b8dc61e3ff88723fc0921494166f4a97861e049f8cbdf388e',
    '0d162ae056f6de5de477a744159b7813506fc1d0c83e00a0166327f28d246410',
    'c80fda365fd9ca1a260e701ba80f9c8724987eb6ddf2fd1bd926dfa4dea5cdfd',
    '2420314be2ffc5b2ea7439229d9250043bce7d5123aba6130ab80b018276e74e',
}

# v17 changes only timer drawing and the short viewport's presentation callback.
# Exact reviewed pairs retain old recordings without accepting arbitrary EXEs.
DISPLAY_ONLY_EXE_PAIRS = {
    # v66 camera HUD margin only; same-resolution replay state/code verified identical.
    ('0494ad399f949d5936c769211525f98c989a88ea6404389cacc77f0e9c146396', 'b2f8ac0484312b99faa4f090b6734db78367b8ffd69a8fd3c02f5d84efec59bf'),
    ('12548a2c7fd80e2705236548a3aacd212441a2b9e4c7a7be3b7cb22f220ebbc7', '13c8613f81f50937472b605c69c7a899a3cd1724ff63c0f71c52a472c959a966'),
    ('1aa603750f0188bdc3ff2cb34753512391ebf2c580af4a1038be8f380d8f88cc', 'd9708301d5beeca5a911f01cbd6307a9ede9e3844d3182f4a6414723d327b377'),
    ('3c6ffa201178c5c25aea4f9d8d2d37e1ad3cc74351f1e694f52cd00a474cc641', '13c8613f81f50937472b605c69c7a899a3cd1724ff63c0f71c52a472c959a966'),
    ('3cb34edabcb2af887d18a4daa862372e7258b118358d1486ba552d1567c7d71c', 'd9708301d5beeca5a911f01cbd6307a9ede9e3844d3182f4a6414723d327b377'),
    ('3da86bea88899fc827935b8354b9f4708671f17ff2e4d7c2dc0c03309f245c61', '3ed068116e8a975a9965d114415735ef1b51d5827a5ef665d2017de53543d1f9'),
    ('698dcbee441cb41ffa1f40c25afb076922f77da7bbf23167f32b1f4121bd7dfa', 'b2f8ac0484312b99faa4f090b6734db78367b8ffd69a8fd3c02f5d84efec59bf'),
    ('74b8b24803383d3a34c34c8375d18a70f529a39ce61f95403c21e9fefdd515c0', 'f5337c84f72555cfd7395b1f56b2ab3d8f200a73d2d5266d91f542c10da6ad45'),
    ('9016a48246fe86bb3fcd87d199761865859c8bff4e0b7ecbbafe7df4b89f045d', 'f5337c84f72555cfd7395b1f56b2ab3d8f200a73d2d5266d91f542c10da6ad45'),
    ('a8b67573915ce196c3f3458b2278975eadfbde34874ae14fd72db066b2fb1e30', '35126da660d80b7ecc7a4c08723c0369406c3597255e1c976495afcc0716386b'),
    ('cd95f20830baaadb5ea6433e6783a1b7d6cabe162eccf6ac7efb25d8e030a251', '35126da660d80b7ecc7a4c08723c0369406c3597255e1c976495afcc0716386b'),
    ('e97a2111dcaa27776fe60152374fb427fa5bf11cb6a65dcf436a4bf518149cfa', '3ed068116e8a975a9965d114415735ef1b51d5827a5ef665d2017de53543d1f9'),

    # v64 restores the original gold tooltip call, outside simulation/state data.
    ('0494ad399f949d5936c769211525f98c989a88ea6404389cacc77f0e9c146396', '698dcbee441cb41ffa1f40c25afb076922f77da7bbf23167f32b1f4121bd7dfa'),
    ('12548a2c7fd80e2705236548a3aacd212441a2b9e4c7a7be3b7cb22f220ebbc7', '3c6ffa201178c5c25aea4f9d8d2d37e1ad3cc74351f1e694f52cd00a474cc641'),
    ('1aa603750f0188bdc3ff2cb34753512391ebf2c580af4a1038be8f380d8f88cc', '3cb34edabcb2af887d18a4daa862372e7258b118358d1486ba552d1567c7d71c'),
    ('9016a48246fe86bb3fcd87d199761865859c8bff4e0b7ecbbafe7df4b89f045d', '74b8b24803383d3a34c34c8375d18a70f529a39ce61f95403c21e9fefdd515c0'),
    ('a8b67573915ce196c3f3458b2278975eadfbde34874ae14fd72db066b2fb1e30', 'cd95f20830baaadb5ea6433e6783a1b7d6cabe162eccf6ac7efb25d8e030a251'),
    ('e97a2111dcaa27776fe60152374fb427fa5bf11cb6a65dcf436a4bf518149cfa', '3da86bea88899fc827935b8354b9f4708671f17ff2e4d7c2dc0c03309f245c61'),

    ('766b5fcecdfa039e26ddcc64f81db3901b9cccbfe24d46ff9a757f7da2552445', 'cd95f20830baaadb5ea6433e6783a1b7d6cabe162eccf6ac7efb25d8e030a251'),
    ('d082bf5481724e991dc22bd1233d7c49287be9671908751e2d5f548800bd7834', '74b8b24803383d3a34c34c8375d18a70f529a39ce61f95403c21e9fefdd515c0'),
    ('e73a18c886114c435dbe14341e077c2cf5206e4b88fe811e0069b542c9f07e4c', '698dcbee441cb41ffa1f40c25afb076922f77da7bbf23167f32b1f4121bd7dfa'),
    ('bf3375b984be6e3624cf4145458f67ad98810794ece79990a57dc12110d03386', '3c6ffa201178c5c25aea4f9d8d2d37e1ad3cc74351f1e694f52cd00a474cc641'),
}


# Reviewed menu presentation/input transforms only; simulation EXE is unchanged.
DISPLAY_ONLY_MENU_PAIRS = {('ec086be40b6847b56f969a53af4b633703c84c0fa4215366f37e1e70c163a434', 'a8ee4e480b3b8eaba31a6c0cd1416f2a67533ea14ef5eea7c942011a440d9018')}

def compatible_engine(recorded, current):
    if recorded == current:
        return True
    if not isinstance(recorded, dict) or not isinstance(current, dict):
        return False
    bridge_ok = (recorded.get('WGReplay.dll') == current.get('WGReplay.dll')
                 or recorded.get('WGReplay.dll') in COMPATIBLE_BRIDGES)
    exe_ok = (recorded.get('exe') == current.get('exe')
              or (recorded.get('exe'),current.get('exe')) in DISPLAY_ONLY_EXE_PAIRS)
    menu_ok = (recorded.get('KAURI.dll') == current.get('KAURI.dll')
               or (recorded.get('KAURI.dll'),current.get('KAURI.dll')) in DISPLAY_ONLY_MENU_PAIRS)
    return (set(recorded) == set(current) and bridge_ok and exe_ok and menu_ok
            and all(recorded[name] == current[name] for name in current if name not in ('WGReplay.dll','exe','KAURI.dll')))


class ReplayError(ValueError):
    pass


def file_digest(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            digest.update(block)
    return digest.digest()


class ReplayStore:
    def __init__(self, root, keep_matches=KEEP_MATCHES):
        if isinstance(keep_matches, bool) or not isinstance(keep_matches, int) or not 1 <= keep_matches <= 1000:
            raise ReplayError('자동 보관 개수는 1~1000 사이의 정수여야 합니다.')
        self.root = Path(root).resolve()
        self.keep_matches = keep_matches

    def _publish_dated(self, temporary, meta):
        """Publish a complete file without replacing another match at the same second."""
        stamp = datetime.fromisoformat(meta['finished_at']).astimezone(timezone(timedelta(hours=9)))
        name = stamp.strftime('%Y-%m-%d_%H-%M-%S')
        suffix = 0
        while True:
            target = self.root / (name + (f'_{suffix}' if suffix else '') + '.wgr')
            try:
                if os.name == 'nt':
                    # Windows rename is atomic and refuses to replace an existing file;
                    # unlike hard links it also works on removable FAT/exFAT drives.
                    os.rename(temporary, target)
                else:
                    os.link(temporary, target)
                    Path(temporary).unlink()
                break
            except FileExistsError:
                suffix += 1
        return target

    def rename_legacy_files(self):
        for item in self.list_matches():
            path = Path(item['path'])
            if path.stem == item['id']:
                self._publish_dated(path, item)

    def keep_permanently(self, archive):
        """Keep a verified independent copy outside automatic retention."""
        source = Path(archive).resolve()
        if source.parent not in (self.root, self.root/'Imported', self.root/'Permanent'):
            raise ReplayError('허용되지 않은 리플레이 경로입니다.')
        meta = ReplayStore(source.parent).inspect(source)
        permanent = ReplayStore(self.root/'Permanent')
        permanent.root.mkdir(parents=True, exist_ok=True)
        for item in permanent.list_matches():
            if item['id'] == meta['id']:
                target = Path(item['path'])
                if file_digest(target) != file_digest(source):
                    raise ReplayError('동일한 경기 ID의 다른 리플레이가 이미 있습니다.')
                permanent.inspect(target)
                return target
        temporary = permanent.root / (str(uuid.uuid4())+'.partial')
        try:
            shutil.copyfile(source, temporary)
            with temporary.open('r+b') as f:
                f.flush(); os.fsync(f.fileno())
            if file_digest(temporary) != file_digest(source):
                raise ReplayError('영구저장 중 리플레이 파일이 변경되었습니다.')
            return permanent._publish_dated(temporary, meta)
        finally:
            temporary.unlink(missing_ok=True)

    def delete_match(self, archive):
        path = Path(archive)
        if path.is_symlink():
            raise ReplayError('연결된 리플레이 파일은 삭제할 수 없습니다.')
        # inspect enforces this store's direct parent and the .wgr extension.
        self.inspect(path, verify_payload=False)
        path.unlink()

    def list_matches(self, *, verify_payload=False):
        if not self.root.exists():
            return []
        result = []
        for path in self.root.glob('*.wgr'):
            try:
                meta = self.inspect(path, verify_payload=verify_payload)
                result.append(dict(meta, path=str(path)))
            except (ReplayError, OSError, zipfile.BadZipFile):
                continue
        return sorted(result, key=lambda item: (item['finished_at'], item['id']), reverse=True)

    def inspect(self, archive, *, verify_payload=True):
        path = Path(archive).resolve()
        if path.parent != self.root or path.suffix.lower() != '.wgr':
            raise ReplayError('허용되지 않은 리플레이 경로입니다.')
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ReplayError('리플레이 파일이 너무 큽니다.')
        with zipfile.ZipFile(path) as z:
            entries = z.infolist()
            names = [entry.filename for entry in entries]
            if len(entries) > MAX_MEMBERS or len(set(names)) != len(names):
                raise ReplayError('리플레이 파일 목록이 올바르지 않습니다.')
            if any(not SAFE_NAME.fullmatch(name) for name in names):
                raise ReplayError('리플레이에 허용되지 않은 파일명이 있습니다.')
            if sum(entry.file_size for entry in entries) > MAX_ARCHIVE_BYTES:
                raise ReplayError('리플레이 데이터가 너무 큽니다.')
            if 'manifest.json' not in names or z.getinfo('manifest.json').file_size > MAX_METADATA_BYTES:
                raise ReplayError('리플레이 정보가 없거나 너무 큽니다.')
            try:
                meta = json.loads(z.read('manifest.json'))
                if meta['format'] != FORMAT_VERSION or meta['complete'] is not True:
                    raise ReplayError('지원하지 않거나 저장이 끝나지 않은 리플레이입니다.')
                if meta['kind'] not in ('commands', 'video'):
                    raise ReplayError('지원하지 않는 리플레이 형식입니다.')
                uuid.UUID(meta['id'])
                datetime.fromisoformat(meta['finished_at'])
                if not isinstance(meta['payload'], dict) or not meta['payload']:
                    raise ReplayError('리플레이 경기 데이터가 없습니다.')
                if set(meta['payload']) != set(names) - {'manifest.json'}:
                    raise ReplayError('리플레이 데이터 목록이 일치하지 않습니다.')
                for name, value in meta['payload'].items():
                    if value['size'] != z.getinfo(name).file_size:
                        raise ReplayError('리플레이 데이터 크기가 일치하지 않습니다.')
                    if verify_payload:
                        digest = hashlib.sha256()
                        with z.open(name) as f:
                            for block in iter(lambda: f.read(1024 * 1024), b''):
                                digest.update(block)
                        if digest.hexdigest() != value['sha256']:
                            raise ReplayError('리플레이 데이터가 손상되었습니다.')
            except (KeyError, TypeError, ValueError, UnicodeError) as e:
                if isinstance(e, ReplayError):
                    raise
                raise ReplayError('리플레이 정보가 올바르지 않습니다.') from e
        return meta

    def finish_match(self, metadata, payload):
        self.root.mkdir(parents=True, exist_ok=True)
        if not payload or len(payload) >= MAX_MEMBERS:
            raise ReplayError('경기 기록이 없거나 파일이 너무 많습니다.')
        if any(not SAFE_NAME.fullmatch(name) or name == 'manifest.json' for name in payload):
            raise ReplayError('허용되지 않은 경기 기록 파일명입니다.')
        match_id = str(uuid.uuid4())
        meta = dict(metadata, format=FORMAT_VERSION, complete=True, id=match_id,
                    finished_at=datetime.now(timezone.utc).isoformat(), payload={})
        partial = self.root / (match_id + '.partial')
        archive = None
        try:
            total = 0
            with zipfile.ZipFile(partial, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
                for name, source in payload.items():
                    source = Path(source)
                    size = source.stat().st_size
                    total += size
                    if size <= 0 or total > MAX_ARCHIVE_BYTES:
                        raise ReplayError('빈 경기 기록이거나 기록이 너무 큽니다.')
                    digest = hashlib.sha256()
                    with source.open('rb') as f, z.open(name, 'w', force_zip64=True) as out:
                        for block in iter(lambda: f.read(1024 * 1024), b''):
                            digest.update(block)
                            out.write(block)
                    meta['payload'][name] = dict(size=size, sha256=digest.hexdigest())
                data = json.dumps(meta, ensure_ascii=False).encode('utf-8')
                if len(data) > MAX_METADATA_BYTES:
                    raise ReplayError('경기 정보가 너무 큽니다.')
                z.writestr('manifest.json', data)
            with partial.open('r+b') as f:
                f.flush()
                os.fsync(f.fileno())
            archive = self._publish_dated(partial, meta)
            self.inspect(archive)
        except BaseException:
            partial.unlink(missing_ok=True)
            if archive is not None:
                archive.unlink(missing_ok=True)
            raise
        self.prune()
        return archive

    def prune(self):
        for item in self.list_matches(verify_payload=True)[self.keep_matches:]:
            Path(item['path']).unlink(missing_ok=True)

    def extract(self, archive, destination, *, expected_engine=None):
        meta = self.inspect(archive)
        if expected_engine is not None and not compatible_engine(meta.get('engine'), expected_engine):
            raise ReplayError('현재 게임 패치와 리플레이 버전이 다릅니다.')
        destination = Path(destination).resolve()
        destination.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as z:
            for name in meta['payload']:
                target = destination / name
                if target.exists():
                    raise ReplayError('리플레이 재생 준비 파일이 이미 있습니다.')
            for name in meta['payload']:
                with z.open(name) as source, (destination / name).open('xb') as out:
                    for block in iter(lambda: source.read(1024 * 1024), b''):
                        out.write(block)
        return meta

    def import_archive(self, source, *, expected_engine, validator=None):
        """Validate a foreign archive in staging, then atomically keep a copy.

        Imported games have separate retention from automatic saves.
        The original PC's filename/path is never used for extraction.
        """
        from replay_commands import validate_events
        import tempfile
        source = Path(source).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.import-', dir=self.root) as staging:
            staging = Path(staging)
            copy = staging / 'incoming.wgr'
            if source.stat().st_size > MAX_ARCHIVE_BYTES:
                raise ReplayError('리플레이 파일이 너무 큽니다.')
            shutil.copyfile(source, copy)
            store = ReplayStore(staging)
            meta = store.inspect(copy)
            required = {f'000001.{suffix}' for suffix in ('initial.sav','state.bin','events.bin')}
            if meta.get('kind') != 'commands' or set(meta['payload']) not in (required, required | {'000001.map.wgm'}):
                raise ReplayError('지원하는 경기 리플레이 데이터가 아닙니다.')
            store.extract(copy, staging / 'data', expected_engine=expected_engine)
            stats = validate_events(staging / 'data' / '000001.events.bin')
            if validator is not None:
                validator(staging / 'data')
            if stats['last_frame'] != meta.get('last_frame'):
                raise ReplayError('리플레이 종료 프레임 정보가 다릅니다.')
            imported = self.root / 'Imported'
            imported.mkdir(exist_ok=True)
            existing = next((item for item in ReplayStore(imported).list_matches() if item['id']==meta['id']), None)
            if existing:
                target = Path(existing['path'])
                if target.read_bytes() != copy.read_bytes():
                    raise ReplayError('동일한 경기 ID의 다른 리플레이가 이미 있습니다.')
            else:
                with copy.open('r+b') as file:
                    file.flush()
                    os.fsync(file.fileno())
                target = ReplayStore(imported)._publish_dated(copy, meta)
            return target
