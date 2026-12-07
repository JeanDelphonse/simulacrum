"""Server-rendered SVG charts for the redesigned startup page (sql/089).

Inline SVG rather than the app's Chart.js (canvas, CDN, admin-only) or d3
(interactive diagrams): the investor page needs charts that work without
JavaScript, scale to a 375px phone through viewBox, print, and carry a text
alternative. Every chart is role="img" with an aria-label summary and a
<title>; the page also lists the numbers in a visually hidden table.

Midnight Gold: navy #1A3557, gold #C9952A, teal #2E7D8C. Actual figures are
solid navy; founder projections are dashed gold with a light fill.
"""
from __future__ import annotations

import math

from markupsafe import Markup, escape

NAVY, GOLD, TEAL = '#1A3557', '#C9952A', '#2E7D8C'
INK, MUTE, RULE = '#0F172A', '#475569', '#E2E8F0'
GOLD_INK = '#7A5512'          # gold text on white at >= 4.5:1
FONT = "font-family=\"Archivo, system-ui, sans-serif\""


def _svg(w, h, label, body, cls='') -> Markup:
    return Markup('<svg class="v2-chart%s" viewBox="0 0 %d %d" role="img" aria-label="%s" '
                  'preserveAspectRatio="xMidYMid meet" %s><title>%s</title>%s</svg>'
                  % ((' ' + cls) if cls else '', w, h, escape(label), FONT, escape(label), body))


def pair(fn, *args) -> Markup:
    """The chart twice: full width and compact (for phones). CSS shows one;
    the other is display:none, so assistive technology meets only one."""
    return Markup(fn(*args, compact=False)) + Markup(fn(*args, compact=True))


def _t(x, y, text, size=13, fill=INK, anchor='middle', weight=400) -> str:
    return ('<text x="%.1f" y="%.1f" font-size="%d" fill="%s" text-anchor="%s" font-weight="%d">%s</text>'
            % (x, y, size, fill, anchor, weight, escape(text)))


def revenue_bars(rows, fmt, compact=False) -> Markup:
    """Monthly revenue bars (actual months). The latest bar is gold with its
    value; customer counts sit under the first and last bars."""
    w, h, left, right, top, bottom = (340, 250, 8, 8, 30, 56) if compact else (640, 280, 16, 16, 34, 64)
    n = len(rows)
    top_val = max(r.revenue_cents for r in rows) or 1
    slot = (w - left - right) / float(n)
    bw = max(6.0, min(48.0, slot * 0.62))
    ih = h - top - bottom
    step = max(1, int(math.ceil(n / (4.0 if compact else 9.0))))   # month labels that fit
    parts = ['<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s"/>' % (left, h - bottom, w - right, h - bottom, RULE)]
    for i, r in enumerate(rows):
        x = left + slot * i + (slot - bw) / 2.0
        bh = max(2.0, ih * r.revenue_cents / float(top_val))
        y = h - bottom - bh
        last = i == n - 1
        parts.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="3" fill="%s"/>'
                     % (x, y, bw, bh, GOLD if last else NAVY))
        cx = x + bw / 2.0
        if i % step == 0 or last:
            parts.append(_t(cx, h - bottom + 18, r.month.strftime('%b %y'), 12, MUTE))
        if last:
            parts.append(_t(cx, y - 8, fmt(r.revenue_cents), 14, GOLD_INK, weight=700))
        if (i == 0 or last) and r.customers is not None:
            parts.append(_t(cx, h - bottom + 38, '%s cust.' % '{:,}'.format(r.customers), 12, INK, weight=600))
    label = 'Bar chart of monthly revenue, %s to %s: %s in %s, rising to %s in %s.' % (
        rows[0].month.strftime('%B %Y'), rows[-1].month.strftime('%B %Y'), fmt(rows[0].revenue_cents),
        rows[0].month.strftime('%B %Y'), fmt(rows[-1].revenue_cents), rows[-1].month.strftime('%B %Y'))
    return _svg(w, h, label, ''.join(parts), 'v2-sm' if compact else 'v2-lg')


def market_circles(layers) -> Markup:
    """Nested TAM, SAM, SOM circles (area proportional to value, with a
    minimum size so the SOM stays visible), bottom-aligned."""
    w, h = 320, 300
    vals = [max(1, l['value_cents']) for l in layers]
    rmax = 138.0
    radii = []
    for v in vals:
        r = rmax * math.sqrt(v / float(vals[0]))
        radii.append(r)
    radii[1] = min(max(radii[1], 64.0), rmax - 18)
    radii[2] = min(max(radii[2], 30.0), radii[1] - 16)
    base = h - 8
    fills = (('#E8EEF6', NAVY), ('#D5ECEF', TEAL), ('#F6EAD3', GOLD))
    parts = []
    for (l, r, (fill, stroke)) in zip(layers, radii, fills):
        parts.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" stroke="%s" stroke-width="2"/>'
                     % (w / 2.0, base - r, r, fill, stroke))
    for (l, r) in zip(layers, radii):
        ytop = base - 2 * r
        parts.append(_t(w / 2.0, ytop + 20, l['label'], 13, INK, weight=700))
        parts.append(_t(w / 2.0, ytop + 37, l['value'], 13, INK))
    label = 'Nested market circles: TAM %s, SAM %s, SOM %s.' % tuple(l['value'] for l in layers)
    return _svg(w, h, label, ''.join(parts))


def ladder_bar(rung, titles, compact=False) -> Markup:
    """A five-segment evidence ladder bar with the current rung marked. The
    compact version shows rung numbers and the current rung's title."""
    w, h, gap = (340, 64, 4) if compact else (600, 66, 6)
    seg = (w - gap * 4) / 5.0
    parts = []
    for i in range(5):
        n = i + 1
        x = i * (seg + gap)
        reached = n <= rung
        parts.append('<rect x="%.1f" y="6" width="%.1f" height="16" rx="5" fill="%s"%s/>'
                     % (x, seg, TEAL if reached else '#EEF2F7',
                        (' stroke="%s" stroke-width="3"' % GOLD) if n == rung else ''))
        parts.append(_t(x + seg / 2.0, 40, ('%d' if compact else 'Rung %d') % n, 13 if compact else 12,
                        INK if reached else MUTE, weight=700 if n == rung else 400))
        if not compact:
            title = titles[i] if i < len(titles) else ''
            parts.append(_t(x + seg / 2.0, 58, title, 11, INK if reached else MUTE))
    current = titles[rung - 1] if 0 < rung <= len(titles) else ''
    if compact:
        parts.append(_t(0, 60, 'Rung %d of 5: %s' % (rung, current), 13, INK, 'start', 700))
    label = 'Evidence ladder: rung %d of 5 reached (%s).' % (rung, current)
    return _svg(w, h, label, ''.join(parts), 'v2-sm' if compact else 'v2-lg')


def plan_line(actual, plan, milestone, fmt, compact=False) -> Markup:
    """Monthly revenue: recent actual months (solid navy on a shaded band),
    then the founders' projection (dashed gold, light fill); an optional
    milestone line; the end value labelled."""
    w, h, left, right, top, bottom = (340, 250, 6, 62, 26, 34) if compact else (660, 300, 20, 86, 30, 40)
    pts = [(r.month, r.revenue_cents, False) for r in actual] + [(p.month, p.revenue_cents, True) for p in plan]
    n = len(pts)
    top_val = max(v for _m, v, _p in pts) or 1
    iw, ih = w - left - right, h - top - bottom

    def X(i):
        return left + (iw * i / float(max(1, n - 1)))

    def Y(v):
        return top + ih - ih * v / float(top_val)
    parts = ['<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s"/>' % (left, top + ih, left + iw, top + ih, RULE)]
    na = len(actual)
    if na:
        parts.append('<rect x="%d" y="%d" width="%.1f" height="%d" fill="#F1F5F9"/>'
                     % (left, top, max(4.0, X(na - 1) - left + 6), ih))
        parts.append(_t(left + 6, top + 16, 'Actual', 12, NAVY, 'start', 700))
        a = ' '.join('%.1f,%.1f' % (X(i), Y(pts[i][1])) for i in range(na))
        parts.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="3" stroke-linejoin="round"/>' % (a, NAVY))
    start = max(0, na - 1)
    proj_idx = list(range(start, n)) if na else list(range(0, n))
    if len(proj_idx) >= 1:
        line = ' '.join('%.1f,%.1f' % (X(i), Y(pts[i][1])) for i in proj_idx)
        area = '%.1f,%.1f %s %.1f,%.1f' % (X(proj_idx[0]), top + ih, line, X(proj_idx[-1]), top + ih)
        parts.append('<polygon points="%s" fill="%s" fill-opacity=".12"/>' % (area, GOLD))
        parts.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="3" stroke-dasharray="8 6" '
                     'stroke-linejoin="round"/>' % (line, GOLD))
        parts.append(_t(X(proj_idx[0]) + 8, top + 16, 'Projection' if compact else 'Founder projection', 12,
                        GOLD_INK, 'start', 700))
    for i, (m, _v, _p) in enumerate(pts):
        if i == 0 or i == n - 1 or (not compact and i % max(1, int(math.ceil(n / 7.0))) == 0):
            anchor = 'start' if i == 0 else 'end' if i == n - 1 else 'middle'
            parts.append(_t(X(i), h - bottom + 20, m.strftime('%b %y'), 11, MUTE, anchor))
    if milestone and milestone.get('month'):
        key = milestone['month']
        idx = next((i for i, (m, _v, _p) in enumerate(pts) if m.strftime('%Y-%m') == key), None)
        if idx is not None:
            parts.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-dasharray="3 4"/>'
                         % (X(idx), top, X(idx), top + ih, TEAL))
            if not compact:
                parts.append(_t(X(idx) + 6, top + 34, milestone.get('text', ''), 12, TEAL, 'start', 700))
    end_v = pts[-1][1]
    parts.append('<circle cx="%.1f" cy="%.1f" r="5" fill="%s"/>' % (X(n - 1), Y(end_v), GOLD))
    parts.append(_t(X(n - 1) + 10, Y(end_v) + 5, fmt(end_v), 14, GOLD_INK, 'start', 700))
    label = ('Line chart of monthly revenue: actual %s, then the founders\' projection to %s in %s.'
             % ('up to %s in %s' % (fmt(actual[-1].revenue_cents), actual[-1].month.strftime('%B %Y')) if actual else 'none',
                fmt(end_v), pts[-1][0].strftime('%B %Y')))
    return _svg(w, h, label, ''.join(parts), 'v2-sm' if compact else 'v2-lg')
