#!/usr/bin/env python3
"""Generates the BlackGram launcher icons (white "B" on black) in place.

Usage (from repo root):  python3 tools/blackgram/gen_icons.py
Needs: pip install pillow fonttools   and the DejaVu Sans Bold font.
Re-run after changing the design; it overwrites the icon PNGs and the
monochrome vector drawable in TMessagesProj/src/main/res.
"""
import glob, os, re
from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen

RES = "TMessagesProj/src/main/res"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
BG = (0, 0, 0, 255)
FG = (255, 255, 255, 255)

def draw_b(size, color, scale):
    """Transparent RGBA canvas with a centred 'B' whose height = size*scale."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    target_h = size * scale
    font = ImageFont.truetype(FONT, int(target_h / 0.73))  # cap height ~0.73 em
    d = ImageDraw.Draw(img)
    l, t, r, b = d.textbbox((0, 0), "B", font=font)
    d.text(((size - (r - l)) / 2 - l, (size - (b - t)) / 2 - t), "B", font=font, fill=color)
    return img

def launcher(size, round_):
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask = Image.new("L", (size * 4, size * 4), 0)
    md = ImageDraw.Draw(mask)
    full = size * 4
    if round_:
        md.ellipse((0, 0, full - 1, full - 1), fill=255)
    else:
        md.rounded_rectangle((0, 0, full - 1, full - 1), radius=int(full * 0.22), fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    base.paste(Image.new("RGBA", (size, size), BG), (0, 0), mask)
    base.alpha_composite(draw_b(size, FG, 0.46))
    return base

def foreground(size):
    # adaptive icons: only the central 66% is guaranteed visible
    return draw_b(size, FG, 0.34)

def main():
    n = 0
    for path in sorted(glob.glob(f"{RES}/mipmap-*dpi/*.png")):
        name = os.path.basename(path)
        size = Image.open(path).size[0]
        if "foreground" in name:
            out = foreground(size)
        elif re.fullmatch(r"(ic|icon_\d)_launcher(_round)?\.png", name):
            out = launcher(size, name.endswith("_round.png"))
        else:
            continue  # backgrounds / clip masks are left as they are
        out.save(path, optimize=True)
        n += 1
    print("PNG files rewritten:", n)

    # monochrome themed icon (Android 13+) as a vector, from the font outline
    f = TTFont(FONT)
    gs = f.getGlyphSet()
    name = f.getBestCmap()[ord("B")]
    bp = BoundsPen(gs); gs[name].draw(bp)
    x0, y0, x1, y1 = bp.bounds
    s = (108 * 0.34) / (y1 - y0)
    ox = 54 - s * (x0 + x1) / 2
    oy = 54 + s * (y0 + y1) / 2
    pen = SVGPathPen(gs, ntos=lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
    gs[name].draw(TransformPen(pen, (s, 0, 0, -s, ox, oy)))
    xml = ('<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
           '    android:width="108dp"\n    android:height="108dp"\n'
           '    android:viewportWidth="108"\n    android:viewportHeight="108">\n'
           '  <path\n      android:fillColor="#FFFFFF"\n'
           f'      android:pathData="{pen.getCommands()}" />\n</vector>\n')
    open(f"{RES}/drawable/icon_plane.xml", "w").write(xml)
    open(f"{RES}/drawable/icon_background_sa.xml", "w").write(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<shape xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <gradient\n        android:type="linear"\n        android:angle="90"\n'
        '        android:startColor="#000000"\n        android:endColor="#1C1C1C" />\n</shape>\n')
    print("vector + background written")

if __name__ == "__main__":
    main()
