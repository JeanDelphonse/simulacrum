"""Generated logos for ventures that have none (SDVA ventures).

A geometric mark on a rounded square, drawn with Pillow (already a
dependency). The venture name seeds the mark and the palette, so the same
name always gets the same logo; ``variant`` picks another design for the
same name. No model call, no outside service, no text in the image (the
name sits next to the logo everywhere it is shown). Works on Pillow 10+.
"""
from __future__ import annotations

import hashlib
import io

SIZE = 512                 # output, px
_S = 2                     # drawn at 2x, then downsampled for smooth edges

# (background, mark, accent): light mark on a dark, saturated ground.
PALETTES = (
    ('#14213D', '#F7F3E8', '#E9B949'),   # navy / cream / gold
    ('#0F5E57', '#FFFFFF', '#F2C14E'),   # deep teal / white / amber
    ('#4B2E83', '#F5F0FF', '#F28C6A'),   # plum / lilac white / coral
    ('#1F4D2B', '#F1F7EE', '#C9E265'),   # forest / mint white / lime
    ('#B4432F', '#FFF6EE', '#FFD27A'),   # brick / warm white / butter
    ('#23395B', '#EEF4FB', '#5EC2C6'),   # slate blue / ice / aqua
)

MOTIFS = ('orbit', 'stack', 'peak', 'bloom', 'split', 'chevron', 'grid', 'link')


def _seed(name: str, variant: int) -> bytes:
    return hashlib.sha256(('%s|%d' % ((name or '').strip().lower(), int(variant or 0))).encode('utf-8')).digest()


def design(name: str, variant: int = 0) -> dict:
    """Which motif and palette a name gets (for tests and the admin note)."""
    h = _seed(name, variant)
    return {'motif': MOTIFS[h[0] % len(MOTIFS)], 'palette': h[1] % len(PALETTES), 'flip': bool(h[2] % 2)}


def render(name: str, variant: int = 0) -> bytes:
    """PNG bytes, SIZE x SIZE, transparent corners."""
    from PIL import Image, ImageDraw

    d = design(name, variant)
    bg, mark, accent = PALETTES[d['palette']]
    n = SIZE * _S
    img = Image.new('RGBA', (n, n), (0, 0, 0, 0))
    g = ImageDraw.Draw(img)
    g.rounded_rectangle((0, 0, n - 1, n - 1), radius=int(n * 0.22), fill=bg)

    c, u = n / 2.0, n / 100.0          # centre and 1% of the side
    m = d['motif']
    if m == 'orbit':                   # a ring with a planet on it
        r, w = 26 * u, int(7 * u)
        g.ellipse((c - r, c - r, c + r, c + r), outline=mark, width=w)
        g.ellipse((c - 9 * u, c - 9 * u, c + 9 * u, c + 9 * u), fill=mark)
        px, py = c + r * 0.71, c - r * 0.71
        g.ellipse((px - 8 * u, py - 8 * u, px + 8 * u, py + 8 * u), fill=accent)
    elif m == 'stack':                 # three staggered bars
        h, gap = 11 * u, 6 * u
        top = c - (3 * h + 2 * gap) / 2
        for i, (x0, x1, col) in enumerate(((26, 66, mark), (34, 74, accent), (26, 66, mark))):
            y = top + i * (h + gap)
            g.rounded_rectangle((x0 * u, y, x1 * u, y + h), radius=int(h / 2), fill=col)
    elif m == 'peak':                  # two overlapping peaks
        g.polygon([(20 * u, 72 * u), (44 * u, 30 * u), (68 * u, 72 * u)], fill=mark)
        g.polygon([(44 * u, 72 * u), (62 * u, 42 * u), (80 * u, 72 * u)], fill=accent)
    elif m == 'bloom':                 # four petals around a centre
        r = 15 * u
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            x, y = c + dx * 11 * u, c + dy * 11 * u
            g.ellipse((x - r, y - r, x + r, y + r), fill=mark)
        g.ellipse((c - 8 * u, c - 8 * u, c + 8 * u, c + 8 * u), fill=accent)
    elif m == 'split':                 # a disc in two halves, offset
        r = 27 * u
        g.pieslice((c - r, c - r, c + r, c + r), 90, 270, fill=mark)
        g.pieslice((c - r + 5 * u, c - r, c + r + 5 * u, c + r), 270, 90, fill=accent)
    elif m == 'chevron':               # two nested chevrons pointing right
        for off, col in ((0, mark), (18, accent)):
            x = 26 * u + off * u
            g.polygon([(x, 26 * u), (x + 14 * u, 26 * u), (x + 34 * u, 50 * u), (x + 14 * u, 74 * u),
                       (x, 74 * u), (x + 20 * u, 50 * u)], fill=col)
    elif m == 'grid':                  # 2 x 2 tiles, one in the accent
        s, gap = 20 * u, 6 * u
        x0 = c - s - gap / 2
        for i in range(4):
            x, y = x0 + (i % 2) * (s + gap), x0 + (i // 2) * (s + gap)
            g.rounded_rectangle((x, y, x + s, y + s), radius=int(5 * u), fill=accent if i == 1 else mark)
    else:                              # link: two interlocking rings
        r, w = 20 * u, int(7 * u)
        a = (c - 11 * u - r, c - r, c - 11 * u + r, c + r)
        b = (c + 11 * u - r, c - r, c + 11 * u + r, c + r)
        g.ellipse(a, outline=mark, width=w)
        g.ellipse(b, outline=accent, width=w)
        g.arc(a, 300, 340, fill=mark, width=w)      # the left ring passes over the right one once

    if d['flip']:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    img = img.resize((SIZE, SIZE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, 'PNG', optimize=True)
    return out.getvalue()
