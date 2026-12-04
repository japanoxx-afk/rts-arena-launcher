"""천년의신화 입력 칸 배율 코드(arena_games/mmyth_edit_src/edit.c)를 기계어로 만든다.

    python tools/make_mmyth_edit.py            # arena_games/mmyth_edit_blob.py 를 다시 만든다 (zig 필요: pip install ziglang)
    python tools/make_mmyth_edit.py --check    # 지금 blob 이 소스로 만든 것과 같은지

위치와 상관없이 실행되는 코드(-fpie, 재배치 없음)라 어느 주소의 섹션에 넣어도 된다 — 원본 MMyth.exe 와 1000year 실행본은
섹션 수가 달라 들어갈 주소가 다르다. 만든 파일(mmyth_edit_blob.py)은 직접 고치지 않는다 (edit.c 를 고친다).
"""
import hashlib
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "arena_games" / "mmyth_edit_src"
OUT = ROOT / "arena_games" / "mmyth_edit_blob.py"
CFLAGS = ["-target", "x86-freestanding", "-march=i586", "-Os", "-fpie", "-ffreestanding", "-nostdlib",
          "-fno-stack-protector", "-fno-asynchronous-unwind-tables", "-fno-unwind-tables", "-fno-builtin",
          "-fvisibility=hidden"]
POSITION_INDEPENDENT = {9, 10, 2}                # R_386_GOTOFF, R_386_GOTPC, R_386_PC32


def zig(*args):
    subprocess.run([sys.executable, "-m", "ziglang", *args], check=True)


def sections(elf: bytes):
    shoff, = struct.unpack_from("<I", elf, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", elf, 0x2E)
    heads = [struct.unpack_from("<10I", elf, shoff + i * shentsize) for i in range(shnum)]
    names = heads[shstrndx][4]
    for name, kind, _flags, _addr, offset, size, *_ in heads:
        end = elf.index(b"\0", names + name)
        yield elf[names + name:end].decode(), kind, elf[offset:offset + size]


def build() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        obj, out = Path(tmp) / "edit.o", Path(tmp) / "edit.elf"
        zig("cc", *CFLAGS, "-c", str(SRC / "edit.c"), "-o", str(obj))
        for name, kind, body in sections(obj.read_bytes()):
            if kind == 9:                        # SHT_REL: 절대 주소를 쓰는 재배치가 있으면 안 된다
                bad = {body[i + 4] for i in range(0, len(body), 8)} - POSITION_INDEPENDENT
                if bad:
                    raise SystemExit(f"{name}: 위치에 묶이는 재배치 {sorted(bad)} — 전역 포인터 초기값 등을 없앨 것")
        zig("ld.lld", "-T", str(SRC / "edit.ld"), str(obj), "-o", str(out))
        blob = next(body for name, _kind, body in sections(out.read_bytes()) if name == ".all")
    return blob + b"\0" * (-len(blob) % 16)


def render(blob: bytes) -> str:
    source = hashlib.sha256((SRC / "edit.c").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    lines = [f'    "{blob[i:i + 32].hex()}"' for i in range(0, len(blob), 32)]
    return ('"""천년의신화 입력 칸 배율 코드 — tools/make_mmyth_edit.py 가 arena_games/mmyth_edit_src/edit.c 로 만든 파일.\n'
            '직접 고치지 않는다."""\n'
            f'SOURCE_SHA256 = "{source}"\n'
            "BLOB = bytes.fromhex(\n" + "\n".join(lines) + "\n)\n")


def main():
    text = render(build())
    if "--check" in sys.argv:
        if OUT.read_text(encoding="utf-8") != text:
            raise SystemExit("mmyth_edit_blob.py 가 edit.c 와 다르다 — python tools/make_mmyth_edit.py")
        print("ok")
        return
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"{OUT.name}: {len(build())} bytes")


if __name__ == "__main__":
    main()
