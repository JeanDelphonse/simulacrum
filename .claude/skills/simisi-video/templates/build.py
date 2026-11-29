"""Timelines for the full video and the short cut, from the voice timings
(vo/<id>.json) and the captured element boxes (boxes.json).

    python build.py        -> tl_full.json, tl_short.json, vo_full.json, vo_short.json

S('id') / E('id') are a narration line's start / end in seconds. Every visual
beat is placed relative to them, so a re-recorded line re-times the video.
"""
import json
import os

from buildlib import CFG, HERE, TL, box, brand_card, captions, ctr, focus, ring, thumbs, vo_times  # noqa: F401

URL = 'simisi.io/TODO'          # the page this video sells; shown on the brand cards


def at(y, z=1.0, cx=960):
    """Camera centred on page y (shot pixels) at zoom z."""
    return {'cx': cx, 'cy': y + 470 / z, 'z': z}


def cam(t, d):
    return dict(d, t=t)


def rb(shot, key, t0, t1, pad=8):
    """Highlight ring around a captured element (key from boxes.json)."""
    return ring(shot, key, t0, t1, pad)


def below(shot, key, t0, t1, h=200):
    """Ring a section that starts at its heading and runs h px down."""
    x, y, w, _ = box(shot, key)
    return {'x': x - 20, 'y': y - 16, 'w': w + 40, 'h': h, 't0': t0, 't1': t1}


def build_full():
    lines = CFG['full']
    # start=3.2: about 3 s of music alone on the brand card before the first word
    T = vo_times(lines, start=3.2, extra={})
    S = lambda i: T[i][0]  # noqa: E731
    E = lambda i: T[i][1]  # noqa: E731
    tl = TL()
    brand_card(tl, URL, t1=3.4)

    # 1 Scene title  (one block per scene; ids from narration.json)
    # t = S('s1a') - 0.3
    # tl.seg(t, 'page_full', url='simisi.io/page', cam=[cam(t, at(150)), cam(S('s1a') + 1.0, at(600))],
    #        rings=[rb('page_full', 'h_Some_heading', S('s1a') + 0.6, E('s1a') + 0.3)])
    # tl.ost(S('s1a') + 0.4, E('s1a') + 0.4, 'Short on-screen callout')
    # tl.chip(S('s2a'), E('s2b'), 'Step 1 <b>Name</b>')
    # tl.mascot.append({'t0': S('s3a'), 't1': E('s3a'), 'x': 1700, 'y': 720, 'size': 140, 'wave': True,
    #                   'say': 'Short bubble', 'bx': 1440, 'by': 680})

    last = lines[-1]['id']
    dur = round(E(last) + 3.5, 2)
    brand_card(tl, URL, t0=S(last) - 0.4, t1=dur + 1)
    return tl, captions(lines, T), T, dur


def build_short():
    lines = CFG['short']
    T = vo_times(lines, start=1.0, gap=0.6, scene_gap=1.0)      # no music intro on the short cut
    S = lambda i: T[i][0]  # noqa: E731
    E = lambda i: T[i][1]  # noqa: E731
    tl = TL()
    # ... a few beats, reusing the full video's shots ...
    last = lines[-1]['id']
    dur = round(E(last) + 3.0, 2)
    brand_card(tl, URL, t0=S(last) - 0.4, t1=dur + 1)
    caps = captions(lines, T, maxlen=36)
    tl.capSize = 80          # big captions: the short plays muted in a small hero
    return tl, caps, T, dur


if __name__ == '__main__':
    for name, fn in (('full', build_full), ('short', build_short)):
        tl, caps, T, dur = fn()
        json.dump(tl.json(caps, dur), open(os.path.join(HERE, 'tl_%s.json' % name), 'w'), indent=0)
        json.dump({'starts': {k_: v[0] for k_, v in T.items()}, 'duration': dur},
                  open(os.path.join(HERE, 'vo_%s.json' % name), 'w'), indent=1)
        print(name, 'duration %.1fs' % dur, 'segments', len(tl.segs), 'captions', len(caps))
