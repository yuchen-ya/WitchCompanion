# /// script
# requires-python = ">=3.12"
# dependencies = ["lz4==4.4.5"]
# ///
"""Isolate Unity window preferences and diagnostic folders on the tested Steam build."""

import shutil
import struct
import sys
from pathlib import Path

import lz4.block

CLIENTS = Path(__file__).resolve().parents[1] / "build" / "clients"
PRODUCT = b"Witch's Apocalyptic Journey"
# UnityFS v8 with an LZ4 directory at the start and 16-byte block alignment.
HEADER = b"UnityFS\0\0\0\0\x085.x.x\x006000.0.46f1\0"


def isolate(source: Path, debug_pair: bool, native: bool = False):
    clients = CLIENTS.parent / "debug" / "clients" if debug_pair else CLIENTS
    profiles = [("host", b"WitchCompanion - Local Host"), ("companion", b"WitchCompanion - Local Peer")]
    if native:
        clients = CLIENTS.parent / "native" / "clients"
        profiles = [(seat, b"WitchCompanion - Native " + seat.encode()) for seat in ("ai1", "ai2", "ai3")]
    with source.open("rb") as stream:
        header = bytearray(stream.read(64))
        size, packed, plain, flags = struct.unpack_from(">QIII", header, len(HEADER))
        if not header.startswith(HEADER) or flags != 0x243 or size != source.stat().st_size:
            raise ValueError("Review UnityFS layout for this game build before launching")
        index = bytearray(lz4.block.decompress(stream.read(packed), uncompressed_size=plain))
        blocks, length, compressed, codec = struct.unpack_from(">IIIH", index, 16)
        if codec != 2 or index[44 + blocks * 10:].split(b"\0", 1)[0] != b"globalgamemanagers":
            raise ValueError("Expected PlayerSettings in the first LZ4 block")
        stream.seek((64 + packed + 15) & ~15)
        block = lz4.block.decompress(stream.read(compressed), uncompressed_size=length)
        rest = stream.tell()
        if block.count(PRODUCT) != 1 or b"MeowAlive\0\0\0\x1b\0\0\0" + PRODUCT not in block:
            raise ValueError("Unexpected Unity product name")

        # Only the first block contains the product name. Copy remaining blocks verbatim.
        for seat, title in profiles:
            if debug_pair:
                title = title.replace(b"Local", b"Debug")
            if len(title) != len(PRODUCT):
                raise ValueError("Product name must preserve serialized offsets")
            changed = lz4.block.compress(block.replace(PRODUCT, title), store_size=False)
            struct.pack_into(">I", index, 24, len(changed))
            directory = lz4.block.compress(index, store_size=False)
            padding = bytes(-len(directory) % 16)
            new_size = 64 + len(directory) + len(padding) + len(changed) + size - rest
            struct.pack_into(">QI", header, len(HEADER), new_size, len(directory))
            target = clients / seat / source.parent.name
            temporary = target / "data.unity3d.tmp"
            with temporary.open("wb") as output:
                output.writelines((header, directory, padding, changed))
                stream.seek(rest)
                shutil.copyfileobj(stream, output)
            temporary.replace(target / "data.unity3d")
            (target / "app.info").write_bytes(b"MeowAlive\n" + title + b"\n")


if __name__ == "__main__":
    isolate(Path(sys.argv[1]), "--debug-pair" in sys.argv, "--native" in sys.argv)
