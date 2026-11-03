"""
make_icons.py - Draws the app icons (a glowing ring on a dark square) as PNG files.

It needs no image library: it computes every pixel and writes the PNG by hand.
Run it only if you want to change the design:  python web/make_icons.py
"""

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).parent / "static" / "icons"

BACKGROUND = (15, 23, 42)  # Dark navy
CYAN = (34, 211, 238)
BLUE = (59, 130, 246)


def _png(width: int, height: int, rows: list[bytes]) -> bytes:
    """A PNG file (8-bit RGBA) from raw pixel rows."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in rows)  # Filter type 0 (none) at the start of each row.
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _mix(base: tuple, top: tuple, amount: float) -> tuple:
    amount = max(0.0, min(1.0, amount))
    return tuple(base[i] * (1 - amount) + top[i] * amount for i in range(3))


def _edge(distance: float, softness: float) -> float:
    """1 inside a shape, 0 outside, with a soft edge (anti-aliasing). Distance < 0 means inside."""
    return max(0.0, min(1.0, 0.5 - distance / softness))


def draw(size: int, maskable: bool) -> bytes:
    """One icon. A maskable icon fills the whole square and keeps the drawing in its safe middle."""
    scale = 0.78 if maskable else 1.0
    center = size / 2
    soft = max(1.2, size / 256)
    corner = size * 0.22
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            # The rounded square (not for the maskable one: the system crops it).
            if maskable:
                inside = 1.0
            else:
                qx, qy = abs(x + 0.5 - center) - (center - corner), abs(y + 0.5 - center) - (center - corner)
                outer = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - corner
                inside = _edge(outer, soft)

            d = math.hypot(x + 0.5 - center, y + 0.5 - center) / (size * scale)  # 0 at the center, 0.5 at the edge
            color = BACKGROUND
            # Soft glow around the outer ring.
            color = _mix(color, CYAN, 0.30 * math.exp(-(((d - 0.34) / 0.07) ** 2)))
            # Outer ring, a thin inner ring and the core.
            color = _mix(color, CYAN, _edge((abs(d - 0.34) - 0.018) * size * scale, soft))
            color = _mix(color, BLUE, 0.8 * _edge((abs(d - 0.245) - 0.008) * size * scale, soft))
            core = _edge((d - 0.15) * size * scale, soft)
            color = _mix(color, _mix(BLUE, CYAN, 1 - min(1.0, d / 0.15)), core)

            row += bytes((round(color[0]), round(color[1]), round(color[2]), round(255 * inside)))
        rows.append(bytes(row))
    return _png(size, size, rows)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size, maskable in (("icon-192.png", 192, False), ("icon-512.png", 512, False), ("icon-maskable-512.png", 512, True)):
        (OUT / name).write_bytes(draw(size, maskable))
        print(f"wrote {OUT / name}")


if __name__ == "__main__":
    main()
