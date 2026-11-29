"""Imported snapshots may contain mutable state, never foreign executable code."""
import json
import struct
from pathlib import Path
from replay_store import ReplayError


def viewport_state(executable):
    image = Path(executable).read_bytes()
    nt = struct.unpack_from('<I', image, 0x3c)[0]
    optional = nt + 24
    base = struct.unpack_from('<I', image, optional + 28)[0]
    sections = optional + struct.unpack_from('<H', image, nt + 20)[0]
    for index in range(struct.unpack_from('<H', image, nt + 6)[0]):
        offset = sections + index * 40
        if image[offset:offset+8] == b'.wgprobe':
            length, rva, _, raw = struct.unpack_from('<IIII', image, offset+8)
            return base+rva, image[raw:raw+length-223]
    raise ReplayError('지원하는 리플레이 게임 코드가 없습니다.')


def adapt_resolution(recorded_exe, playback_exe, session):
    """Validate foreign code, then transplant only reviewed simulation storage."""
    validate_state(recorded_exe, session)
    if Path(recorded_exe).resolve() == Path(playback_exe).resolve():
        return
    old = json.loads(Path(recorded_exe).with_suffix('.json').read_text(encoding='utf-8'))
    new = json.loads(Path(playback_exe).with_suffix('.json').read_text(encoding='utf-8'))
    # Air clearance and selection arrays have stable layouts/addresses. Rendering
    # scratch and IME pointers are deliberately initialized from the new image.
    ranges = old['replay_mutable_regions'][1:3]
    if ranges != new['replay_mutable_regions'][1:3] or ranges != [[2112,20440],[24096,37968]]:
        raise ReplayError('해상도 간 경기 상태 구조가 호환되지 않습니다.')
    path = Path(session)/'000001.state.bin'
    data = path.read_bytes()
    begin = 36 + struct.unpack_from('<I', data, 24)[0]*4
    address, original = viewport_state(playback_exe)
    state = bytearray(original)
    for offset, size in ranges:
        state[offset:offset+size] = data[begin+offset:begin+offset+size]
    header = bytearray(data[:begin])
    struct.pack_into('<II', header, 8, address, len(state))
    temporary = path.with_suffix('.next')
    temporary.write_bytes(header+state)
    temporary.replace(path)
    validate_state(playback_exe, session)


def validate_state(executable, session):
    executable, session = Path(executable), Path(session)
    image = executable.read_bytes()
    nt = struct.unpack_from('<I', image, 0x3c)[0]
    count = struct.unpack_from('<H', image, nt+6)[0]
    optional = nt+24
    base = struct.unpack_from('<I', image, optional+28)[0]
    sections = optional + struct.unpack_from('<H', image, nt+20)[0]
    for index in range(count):
        offset = sections+index*40
        if image[offset:offset+8] == b'.wgprobe':
            length, rva, _, raw = struct.unpack_from('<IIII', image, offset+8)
            length -= 223
            original = image[raw:raw+length]
            break
    else:
        raise ReplayError('지원하는 리플레이 게임 코드가 없습니다.')
    data = (session/'000001.state.bin').read_bytes()
    if len(data)<36:
        raise ReplayError('리플레이 초기 상태가 잘렸습니다.')
    magic, address, size, _, _, random_count, _, _ = struct.unpack_from('<8s7I',data)
    start=36+random_count*4
    if (magic!=b'WGSTATE1' or address!=base+rva or size!=length or random_count>4096
            or len(data)!=start+length):
        raise ReplayError('리플레이 초기 상태가 현재 게임과 다릅니다.')
    snapshot=bytearray(data[start:])
    metadata=json.loads(executable.with_suffix('.json').read_text(encoding='utf-8'))
    for offset,size in metadata['replay_mutable_regions']:
        if offset<0 or size<0 or offset+size>length:
            raise ReplayError('게임 상태 영역 정보가 올바르지 않습니다.')
        snapshot[offset:offset+size]=original[offset:offset+size]
    # TerrainFog changes only the rel32 operand of the air-composition helper
    # at runtime. Never execute an address copied from another process: replace
    # this verified call operand with the shipped native target before restore.
    runtime_operands=[]
    for offset in range(len(original)-5):
        if original[offset:offset+5] == b'\xe8'+struct.pack('<i',0x4490b0-(base+rva+offset+5)):
            if original[offset+5:offset+8] == b'\x60\x0f\xbf':
                runtime_operands.append(offset+1)
    if len(runtime_operands)>1:
        raise ReplayError('지원하는 지형 렌더링 호출을 확인할 수 없습니다.')
    operand=runtime_operands[0] if runtime_operands else None
    if operand is not None:
        snapshot[operand:operand+4]=original[operand:operand+4]
    if snapshot!=original:
        raise ReplayError('리플레이에 현재 게임과 다른 실행 코드가 포함되어 있습니다.')
    # Canonicalize only after every immutable byte passed validation.
    canonical=bytearray(data)
    if operand is not None:
        canonical[start+operand:start+operand+4]=original[operand:operand+4]
    if canonical!=data:
        temporary=(session/'000001.state.bin').with_suffix('.next')
        temporary.write_bytes(canonical)
        temporary.replace(session/'000001.state.bin')
    with (session/'000001.initial.sav').open('rb') as f:
        if f.read(2)!=b'\x65\x00' or (session/'000001.initial.sav').stat().st_size<2+0x1d53ec+9*0x640+2:
            raise ReplayError('지원하는 왕건 초기 저장 파일이 아닙니다.')
