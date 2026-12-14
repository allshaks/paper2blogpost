#!/usr/bin/env python3
"""Render the paper2blogpost app icon ("math to prose": a page whose Σ turns into
flowing terracotta lines) to PNGs, with Pillow. Geometry lives on a 110-unit tile.

  python make_icon.py            # writes icon-1024.png (full bleed), icon-180.png
                                 # (apple-touch-icon), and macos-1024.png (macOS grid:
                                 # rounded tile inset to 824 px, transparent margin)

Re-run after changing the design; chat-server.py embeds icon-180.png as base64
(see ICON_PNG_B64 there — regenerate it with --b64).
"""
import base64
import io
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
INK, CREAM, TERRA, LINE = (35, 32, 27), (255, 253, 249), (184, 85, 47), (35, 32, 27, 115)
SERIF = ["/System/Library/Fonts/Supplemental/Georgia.ttf", "/System/Library/Fonts/NewYork.ttf"]


def wave(x0, y, halves):
    """Points along 'q5-5 10 0 t10 0 …' — alternating quadratic half-waves, 10 units each."""
    pts = []
    for h in range(halves):
        a = (x0 + 10 * h, y)
        c = (x0 + 10 * h + 5, y - 5 if h % 2 == 0 else y + 5)
        b = (x0 + 10 * h + 10, y)
        for i in range(25):
            t = i / 24
            pts.append(((1-t)**2*a[0] + 2*(1-t)*t*c[0] + t*t*b[0],
                        (1-t)**2*a[1] + 2*(1-t)*t*c[1] + t*t*b[1]))
    return pts


def tile(size, rounded):
    """The 110-unit design drawn at `size` px (supersampled 4x for smooth edges)."""
    ss = 4
    S = size * ss
    k = S / 110
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if rounded:
        d.rounded_rectangle([0, 0, S - 1, S - 1], radius=24 * k, fill=INK)
    else:
        d.rectangle([0, 0, S, S], fill=INK)
    d.rounded_rectangle([24 * k, 16 * k, 86 * k, 94 * k], radius=5 * k, fill=CREAM)
    # Σ, top-left of the page
    font = next((ImageFont.truetype(f, int(26 * k)) for f in SERIF if Path(f).exists()), None)
    d.text((31.5 * k, 44 * k), "∑", font=font, fill=INK, anchor="ls")
    # two short "dense text" rules beside it
    over = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    od = ImageDraw.Draw(over)
    od.rectangle([54 * k, 28 * k, 78 * k, 30.5 * k], fill=LINE)
    od.rectangle([54 * k, 36 * k, 72 * k, 38.5 * k], fill=LINE)
    img = Image.alpha_composite(img, over)
    d = ImageDraw.Draw(img)
    # flowing prose lines
    w = 3 * k
    for y, halves in ((60, 4), (71, 4), (82, 2)):
        pts = [(x * k, yy * k) for x, yy in wave(32, y, halves)]
        d.line(pts, fill=TERRA, width=int(w), joint="curve")
        for px, py in (pts[0], pts[-1]):
            d.ellipse([px - w / 2, py - w / 2, px + w / 2, py + w / 2], fill=TERRA)
    return img.resize((size, size), Image.LANCZOS)


def macos(size=1024):
    """Apple's macOS icon grid: the tile is 824/1024 of the canvas, centred."""
    inner = round(size * 824 / 1024)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(tile(inner, rounded=True), ((size - inner) // 2,) * 2)
    return canvas


def main():
    if "--b64" in sys.argv:
        buf = io.BytesIO()
        tile(180, rounded=False).convert("RGB").save(buf, "PNG", optimize=True)
        print(base64.b64encode(buf.getvalue()).decode())
        return
    tile(1024, rounded=False).save(HERE / "icon-1024.png")
    tile(180, rounded=False).convert("RGB").save(HERE / "icon-180.png", optimize=True)
    macos().save(HERE / "macos-1024.png")
    print("wrote icon-1024.png, icon-180.png, macos-1024.png in", HERE)


if __name__ == "__main__":
    main()
