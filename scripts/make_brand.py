"""Draw the Voice alarms logo: an alarm clock whose face is a voice waveform.

Writes the brand images Home Assistant shows for the integration, and an SVG
of the same drawing. Needs only Python. Run from the repository root:

    python scripts/make_brand.py
"""

from __future__ import annotations

from math import hypot
from pathlib import Path
import struct
import zlib

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "custom_components" / "voice_alarms" / "brand"
SVG = ROOT / "images" / "icon.svg"

CANVAS = 512

BLUE = (0x1E, 0x88, 0xE5)
DARK_BLUE = (0x15, 0x65, 0xC0)
WHITE = (0xFF, 0xFF, 0xFF)

BODY = (256, 292)
BODY_R = 178
FACE_R = 144
BAR_X = (-100, -50, 0, 50, 100)
BAR_H = (64, 132, 196, 132, 64)
BAR_W = 30

BELL_R = 68
BELL_AT = BODY_R + 12
D = 0.70710678


def bell(side: int) -> list[tuple[tuple, tuple[int, int, int]]]:
    """Return a bell: a dome tilted away from the face, on a short stem."""
    nx, ny = side * D, -D
    cx, cy = BODY[0] + nx * BELL_AT, BODY[1] + ny * BELL_AT
    return [
        (("capsule", BODY[0] + nx * (BODY_R - 10), BODY[1] + ny * (BODY_R - 10), cx, cy, 9), DARK_BLUE),
        (("dome", cx, cy, BELL_R, nx, ny), DARK_BLUE),
    ]


# Back to front. ("circle", cx, cy, r), ("capsule", x1, y1, x2, y2, r) or
# ("dome", cx, cy, r, nx, ny): the half of a circle on the side nx, ny points to.
SHAPES: list[tuple[tuple, tuple[int, int, int]]] = [
    *bell(-1),
    *bell(1),
    (("capsule", 214, 92, 298, 92, 13), DARK_BLUE),  # handle
    (("capsule", 256, 92, 256, 122, 11), DARK_BLUE),
    (("capsule", 156, 424, 122, 476, 19), DARK_BLUE),  # feet
    (("capsule", 356, 424, 390, 476, 19), DARK_BLUE),
    (("circle", *BODY, BODY_R), BLUE),
    (("circle", *BODY, FACE_R), WHITE),
    *[
        (
            ("capsule", BODY[0] + x, BODY[1] - h / 2 + BAR_W / 2,
             BODY[0] + x, BODY[1] + h / 2 - BAR_W / 2, BAR_W / 2),
            BLUE,
        )
        for x, h in zip(BAR_X, BAR_H)
    ],
]


def distance(shape: tuple, x: float, y: float) -> float:
    """Return the signed distance from a point to a shape's edge."""
    if shape[0] == "circle":
        _, cx, cy, r = shape
        return hypot(x - cx, y - cy) - r
    if shape[0] == "dome":
        _, cx, cy, r, nx, ny = shape
        return max(hypot(x - cx, y - cy) - r, -((x - cx) * nx + (y - cy) * ny))
    _, x1, y1, x2, y2, r = shape
    dx, dy = x2 - x1, y2 - y1
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length2))
    return hypot(x - (x1 + t * dx), y - (y1 + t * dy)) - r


def bounds(shape: tuple) -> tuple[float, float, float, float]:
    """Return a shape's box: left, top, right, bottom."""
    if shape[0] in ("circle", "dome"):
        _, cx, cy, r = shape[:4]
        return cx - r, cy - r, cx + r, cy + r
    _, x1, y1, x2, y2, r = shape
    return min(x1, x2) - r, min(y1, y2) - r, max(x1, x2) + r, max(y1, y2) + r


def render(size: int) -> bytes:
    """Return the drawing as RGBA pixels, edges smoothed."""
    scale = CANVAS / size
    pixels = [[0.0, 0.0, 0.0, 0.0] for _ in range(size * size)]  # premultiplied
    for shape, color in SHAPES:
        left, top, right, bottom = bounds(shape)
        for py in range(max(0, int(top / scale) - 1), min(size, int(bottom / scale) + 2)):
            y = (py + 0.5) * scale
            for px in range(max(0, int(left / scale) - 1), min(size, int(right / scale) + 2)):
                cover = 0.5 - distance(shape, (px + 0.5) * scale, y) / scale
                if cover <= 0:
                    continue
                a = min(1.0, cover)
                p = pixels[py * size + px]
                for i in range(3):
                    p[i] = color[i] / 255 * a + p[i] * (1 - a)
                p[3] = a + p[3] * (1 - a)
    out = bytearray()
    for p in pixels:
        a = p[3]
        if a == 0:
            out += b"\0\0\0\0"
        else:
            out += bytes(round(min(1.0, c / a) * 255) for c in p[:3]) + bytes([round(a * 255)])
    return bytes(out)


def png(size: int, rgba: bytes) -> bytes:
    """Return RGBA pixels as a PNG file."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\0" + rgba[y * size * 4:(y + 1) * size * 4] for y in range(size))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def svg() -> str:
    """Return the drawing as SVG."""
    parts = []
    for shape, color in SHAPES:
        fill = "#%02X%02X%02X" % color
        if shape[0] == "circle":
            _, cx, cy, r = shape
            parts.append(f'<circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="{fill}"/>')
        elif shape[0] == "dome":
            _, cx, cy, r, nx, ny = shape
            # The flat edge runs across the circle, square to nx, ny.
            ax, ay = cx - ny * r, cy + nx * r
            bx, by = cx + ny * r, cy - nx * r
            # Sweep 1 runs clockwise on screen; take it if its midpoint is on the dome side.
            sweep = 1 if (ax - cx) * ny - (ay - cy) * nx > 0 else 0
            parts.append(
                f'<path d="M{ax:.1f} {ay:.1f}A{r:g} {r:g} 0 0 {sweep} {bx:.1f} {by:.1f}Z" fill="{fill}"/>'
            )
        else:
            _, x1, y1, x2, y2, r = shape
            parts.append(
                f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" stroke="{fill}" '
                f'stroke-width="{2 * r:g}" stroke-linecap="round"/>'
            )
    body = "\n  ".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {CANVAS} {CANVAS}" '
        f'width="{CANVAS}" height="{CANVAS}">\n  <title>Voice alarms</title>\n  {body}\n</svg>\n'
    )


def main() -> None:
    BRAND.mkdir(parents=True, exist_ok=True)
    SVG.parent.mkdir(parents=True, exist_ok=True)
    for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
        (BRAND / name).write_bytes(png(size, render(size)))
        print(f"wrote {BRAND / name} ({size}x{size})")
    SVG.write_bytes(svg().encode("utf-8"))
    print(f"wrote {SVG}")


if __name__ == "__main__":
    main()
