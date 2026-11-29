"""Build the video timelines (full and short) from the voiceover timings and
the element boxes recorded at capture time. Writes tl_full.json /
tl_short.json and vo_full.json / vo_short.json (line start times)."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SH = os.path.join(HERE, 'shots')
BOX = json.load(open(os.path.join(HERE, 'boxes.json')))
CFG = json.load(open(os.path.join(HERE, 'narration.json'), encoding='utf-8'))
MASCOT = open(os.path.join(HERE, 'mascot_wave.svg'), encoding='utf-8').read()

from PIL import Image  # noqa: E402

_size = {}


def img(name):
    p = os.path.join(SH, name + '.png')
    if name not in _size:
        _size[name] = Image.open(p).size
    return 'file:///' + p.replace('\\', '/'), _size[name]


def box(shot, key):
    return BOX[shot][key]


def ctr(shot, key):
    x, y, w, h = box(shot, key)
    return x + w / 2, y + h / 2


def vo_times(lines, start=1.2, gap=0.45, scene_gap=1.0, extra=None):
    extra = extra or {}
    T, t = {}, start
    for i, ln in enumerate(lines):
        a = json.load(open(os.path.join(HERE, 'vo', ln['id'] + '.json'), encoding='utf-8'))['alignment']
        d = a['character_end_times_seconds'][-1]
        t += extra.get(ln['id'], 0)
        T[ln['id']] = (round(t, 3), round(t + d, 3))
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        t = t + d + (scene_gap if nxt and nxt['scene'] != ln['scene'] else gap)
    return T


def captions(lines, T, maxlen=58):  # noqa: C901
    caps = []
    for ln in lines:
        t0, t1 = T[ln['id']]
        a = json.load(open(os.path.join(HERE, 'vo', ln['id'] + '.json'), encoding='utf-8'))
        ends = a['alignment']['character_end_times_seconds']
        text = ln['text']
        words = text.split()
        chunks, cur = [], ''
        for w in words:
            if cur and (len(cur) + 1 + len(w) > maxlen or re.search(r'[.:;?!]$', cur) and len(cur) >= 12):
                chunks.append(cur)
                cur = w
            else:
                cur = (cur + ' ' + w).strip()
        if cur:
            chunks.append(cur)
        if len(chunks) > 1 and len(chunks[-1]) < 16:
            last = chunks.pop()
            chunks[-1] = chunks[-1] + ' ' + last
        total = len(text)
        pos = 0
        for i, ch in enumerate(chunks):
            f0 = pos / total
            pos += len(ch) + 1
            f1 = min(1.0, pos / total)
            n = len(ends)
            s = t0 + (ends[int(f0 * (n - 1))] if i else 0)
            e = t0 + ends[min(n - 1, int(f1 * (n - 1)))]
            if i == len(chunks) - 1:
                e = t1 + 0.25
            caps.append({'t0': round(s, 3), 't1': round(e, 3), 'text': ch})
    return caps


class TL:
    def __init__(self):
        self.segs, self.chips, self.osts, self.mascot = [], [], [], []
        self.ov = {}
        self.preload = []
        self.frameVis = None

    def seg(self, t0, shot, cam=None, cursor=None, rings=None, url='simisi.io', xf=0.45, chips=None, file=None,
            cursorHold=0.8):
        src, (w, h) = img(shot)
        cam = cam or [{'t': t0, 'cx': w / 2, 'cy': min(h, w * 911 / 1620) / 2, 'z': 1}]
        self.segs.append({'t0': t0, 'src': src, 'w': w, 'h': h, 'cam': cam, 'cursor': cursor or [], 'rings': rings or [],
                          'url': url, 'xf': xf, 'chips': chips or [], 'file': file, 'cursorHold': cursorHold})

    def chip(self, t0, t1, html):
        self.chips.append({'t0': t0, 't1': t1, 'html': html})

    def ost(self, t0, t1, html):
        self.osts.append({'t0': t0, 't1': t1, 'html': html})

    def json(self, caps, dur):
        return {'capSize': getattr(self, 'capSize', None), 'segs': self.segs, 'chips': self.chips, 'osts': self.osts, 'mascot': self.mascot, 'ov': self.ov,
                'caps': caps, 'mascotSvg': MASCOT, 'preload': self.preload, 'frameVis': self.frameVis,
                'duration': dur}


def ring(shot, key, t0, t1, pad=0):
    x, y, w, h = box(shot, key)
    return {'x': x - pad, 'y': y - pad, 'w': w + 2 * pad, 'h': h + 2 * pad, 't0': t0, 't1': t1}


def fit(shot):
    _, (w, h) = img(shot)
    return {'cx': w / 2, 'cy': min(h, w * 911 / 1620) / 2, 'z': 1}


def focus(shot, key, z=1.4, dy=0):
    cx, cy = ctr(shot, key)
    return {'cx': cx, 'cy': cy + dy, 'z': z}


def k(t, d):
    return dict(d, t=t)


def thumbs(names):
    """Recap overlay thumbnails: shots/thumb_<name>.png for each name."""
    return [img('thumb_' + n)[0] for n in names]


def brand_card(tl, url, t0=None, t1=3.4):
    """The SimiSI brand card (mascot, logo, url) as an overlay.

    Opening (t0=None): the full video's music-only intro. Pair it with
    vo_times(start=3.2) so the voice starts as the card dissolves (t1). It
    sits above every other layer and is fully opaque from frame 0.
    Closing (t0=a time): the end card, held to t1 (usually the duration + 1).
    """
    key, start = ('hook_open', -1.0) if t0 is None else ('hook_close', t0)
    tl.ov[key] = {'t0': start, 't1': t1, 'fade': 0.5, 'url': url,
                  'beats': {'tiles': -99, 'layers': -99, 'logo': 0.1}}
