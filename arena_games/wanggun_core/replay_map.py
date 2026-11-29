"""Use the embedded map only inside the private replay session."""
import struct
from pathlib import Path
from replay_store import ReplayError

MAP_OFFSET = 2 + 0x1d53ec + 9*0x640

def prepare_map(session):
    session = Path(session)
    map_file = session/'000001.map.wgm'
    if not map_file.is_file():
        return False
    if not 8 <= map_file.stat().st_size <= 64*1024*1024:
        raise ReplayError('리플레이 지도 데이터 크기가 올바르지 않습니다.')
    path = str(map_file.resolve()).encode('ascii')
    if len(path) >= 260:
        raise ReplayError('리플레이 지도 임시 경로가 너무 깁니다.')
    save = session/'000001.initial.sav'
    data = save.read_bytes()
    if len(data) < MAP_OFFSET+2:
        raise ReplayError('리플레이 초기 저장 파일이 잘렸습니다.')
    length = struct.unpack_from('<H',data,MAP_OFFSET)[0]
    end = MAP_OFFSET+2+length
    if not 0 < length < 260 or end > len(data):
        raise ReplayError('리플레이 지도 경로 정보가 올바르지 않습니다.')
    temporary = save.with_suffix('.next')
    temporary.write_bytes(data[:MAP_OFFSET]+struct.pack('<H',len(path))+path+data[end:])
    temporary.replace(save)
    return True
