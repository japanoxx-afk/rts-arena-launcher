"""Read participants from the native initial save, including older replays."""
import struct
import zipfile
from replay_store import ReplayError

PLAYER_OFFSET = 2 + 0x1d53ec
PLAYER_SIZE = 0x640
FACTIONS = ('왕건군', '견훤군', '궁예군')

def decode_players(data):
    if len(data) != 9 * PLAYER_SIZE:
        raise ReplayError('참가자 정보가 잘렸습니다.')
    result = []
    for slot in range(8):
        row = data[slot*PLAYER_SIZE:(slot+1)*PLAYER_SIZE]
        # Native status: 0x10 computer, 0x20 player, 0x80 observer.
        if not row[5] & 0x30 or row[5] & 0x80:
            continue
        name = row[7:27].split(b'\0',1)[0].decode('cp949',errors='replace')
        name = ''.join(c for c in name if c.isprintable()).strip()
        faction = FACTIONS[row[4]] if row[4] < len(FACTIONS) else '확인 불가'
        result.append(dict(slot=slot+1, name=name or ('컴퓨터' if row[6] else f'플레이어 {slot+1}'), faction=faction))
    return result

def read_participants(archive):
    with zipfile.ZipFile(archive) as z:
        try:
            with z.open('000001.initial.sav') as f:
                if f.read(2) != struct.pack('<H',0x65):
                    raise ReplayError('지원하지 않는 초기 저장 형식입니다.')
                f.seek(PLAYER_OFFSET)
                return decode_players(f.read(9*PLAYER_SIZE))
        except KeyError as e:
            raise ReplayError('이 리플레이에는 참가자 정보가 없습니다.') from e
