"""PyInstaller 단일 exe 안에 든 데이터 파일 하나를 꺼낸다 (exe 는 실행하지 않는다).

    python tools/pyi_archive.py <exe> <안의 이름> <저장할 경로>

태조왕건 런처는 게임 수정 데이터(runtime-patches.zip)를 exe 안에만 넣어 배포한다.
통합런처 빌드(CI)는 태조왕건 런처 Release 의 exe 에서 이 데이터 파일만 꺼내고
SHA-256 을 arena_games/wanggun_core/UPSTREAM.json 값과 맞춰 본 뒤 통합런처 exe 에 넣는다.
"""
import struct
import sys
import zlib
from pathlib import Path

MAGIC = b"MEI\014\013\012\013\016"
COOKIE = struct.Struct("!8sIIII64s")       # magic, 패키지 길이, TOC 위치, TOC 길이, 파이썬 버전, 라이브러리 이름
ENTRY = struct.Struct("!IIIIBc")           # 항목 길이, 데이터 위치, 압축 길이, 원래 길이, 압축 여부, 종류


def _toc(data: bytes):
    pos = data.rfind(MAGIC)
    if pos < 0:
        raise ValueError("PyInstaller 실행 파일이 아닙니다.")
    _, length, toc_pos, toc_len, _, _ = COOKIE.unpack_from(data, pos)
    start = pos + COOKIE.size - length
    toc = data[start + toc_pos:start + toc_pos + toc_len]
    at = 0
    while at < len(toc):
        size, off, clen, ulen, compressed, kind = ENTRY.unpack_from(toc, at)
        name = toc[at + ENTRY.size:at + size].rstrip(b"\0").decode("utf-8")
        yield name, start + off, clen, ulen, compressed, kind
        at += size


def names(exe) -> list:
    return [n for n, *_ in _toc(Path(exe).read_bytes())]


def extract(exe, member: str) -> bytes:
    data = Path(exe).read_bytes()
    for name, off, clen, ulen, compressed, _ in _toc(data):
        if name.replace("\\", "/") == member:
            blob = data[off:off + clen]
            blob = zlib.decompress(blob) if compressed else blob
            if len(blob) != ulen:
                raise ValueError(f"{member}: 크기가 맞지 않습니다.")
            return blob
    raise KeyError(f"{member} 가 실행 파일 안에 없습니다.")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    out = Path(sys.argv[3])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(extract(sys.argv[1], sys.argv[2]))
    print(f"{sys.argv[2]} -> {out} ({out.stat().st_size} bytes)")
