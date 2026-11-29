"""Validate native replay streams before invoking the old command dispatcher."""
import struct
from pathlib import Path
from replay_store import ReplayError

HEADER = struct.Struct('<III')
RANDOM = struct.Struct('<IIIII')
MAX_EVENT_BYTES = 131072
MAX_EVENTS = 20_000_000


def _random(data, offset):
    if len(data) < offset + RANDOM.size:
        raise ReplayError('난수 상태가 잘렸습니다.')
    count = RANDOM.unpack_from(data, offset)[2]
    end = offset + RANDOM.size + count * 4
    if count > 4096 or end > len(data):
        raise ReplayError('난수 상태 크기가 올바르지 않습니다.')
    return end


def _packets(data):
    offset = 0
    while offset < len(data):
        if len(data) - offset < 4:
            raise ReplayError('경기 명령 헤더가 잘렸습니다.')
        _, size = struct.unpack_from('<HH', data, offset)
        # Native code advances by the signed 16-bit length. Zero and negative
        # lengths can loop forever or read memory outside the recorded packet.
        if size < 4 or size > 32767 or offset + size > len(data):
            raise ReplayError('경기 명령 길이가 올바르지 않습니다.')
        offset += size


def validate_events(path):
    frames = packets = 0
    current = None
    ended = False
    with Path(path).open('rb') as f:
        magic=f.read(8)
        if magic not in (b'WGEVENT1', b'WGEVENT2'):
            raise ReplayError('지원하지 않는 경기 명령 기록입니다.')
        version2=magic==b'WGEVENT2'
        for _ in range(MAX_EVENTS):
            head = f.read(HEADER.size)
            if len(head) != HEADER.size:
                raise ReplayError('경기 종료 기록이 없습니다.')
            kind, frame, size = HEADER.unpack(head)
            if size > MAX_EVENT_BYTES:
                raise ReplayError('경기 명령 기록이 너무 큽니다.')
            data = f.read(size)
            if len(data) != size:
                raise ReplayError('경기 기록이 잘렸습니다.')
            if kind == 1:
                if ended or current is not None or (frames and frame != last_frame + 1):
                    raise ReplayError('경기 프레임 순서가 올바르지 않습니다.')
                if len(data) < 8 or any(value > 1 for value in struct.unpack_from('<II', data)):
                    raise ReplayError('경기 정지 상태가 올바르지 않습니다.')
                if _random(data, 8) != len(data)-(4 if version2 else 0):
                    raise ReplayError('프레임 상태 크기가 올바르지 않습니다.')
                if version2 and not 1<=struct.unpack_from('<I',data,len(data)-4)[0]<=1000:
                    raise ReplayError('경기 진행 시간이 올바르지 않습니다.')
                current = frame
            elif kind == 2:
                if current != frame or len(data) < 4 or struct.unpack_from('<i', data)[0] not in range(9):
                    raise ReplayError('플레이어 명령 순서가 올바르지 않습니다.')
                offset = _random(data, 4)
                if offset == len(data):
                    raise ReplayError('비어 있는 경기 명령입니다.')
                _packets(data[offset:])
                packets += 1
            elif kind == 3:
                if current is None or frame != current + 1 or size != (8 if version2 else 4):
                    raise ReplayError('경기 검증 프레임이 올바르지 않습니다.')
                last_frame = current
                current = None
                frames += 1
            elif kind == 4:
                if current is not None or not frames or frame != last_frame + 1 or size or f.read(1):
                    raise ReplayError('경기 종료 기록이 올바르지 않습니다.')
                ended = True
                break
            else:
                raise ReplayError('알 수 없는 경기 기록 유형입니다.')
        if not ended:
            raise ReplayError('경기 기록이 너무 길거나 종료되지 않았습니다.')
    return {'frames': frames, 'packets': packets, 'last_frame': last_frame + 1}
