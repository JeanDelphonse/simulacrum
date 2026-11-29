"""Web-encode a rendered cut and its poster into app/static/media.

    python publish.py <slug> full|short [--poster SECONDS]

Reads out_<cut>.mp4 (render.py output, with audio) from this folder and writes
    app/static/media/simisi_<slug>_full.mp4 / .jpg     (cut = full)
    app/static/media/simisi_<slug>_60s.mp4 / .jpg      (cut = short)

The encode is H.264 CRF 23, yuv420p in TV range, AAC copied, faststart, so
browsers start playing before the download ends. The poster is the frame at
--poster (default: 1.5 s before the end, the brand end card). Pick a moment
with no burned-in caption.
"""
import argparse
import os
import re
import subprocess
import sys

import imageio_ffmpeg

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
MEDIA = os.path.join(ROOT, 'app', 'static', 'media')
FF = imageio_ffmpeg.get_ffmpeg_exe()


def probe(path):
    out = subprocess.run([FF, '-hide_banner', '-i', path], capture_output=True, text=True).stderr
    dur = re.search(r'Duration: (\d+):(\d+):([\d.]+)', out)
    secs = int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3)) if dur else 0
    pix = re.search(r'Video: .*?(yuvj?420p\([a-z]+)', out)
    return secs, (pix.group(1) + ')') if pix else '?'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('slug')
    ap.add_argument('cut', choices=['full', 'short'])
    ap.add_argument('--poster', type=float, default=None)
    a = ap.parse_args()
    src = os.path.join(HERE, 'out_%s.mp4' % a.cut)
    if not os.path.exists(src):
        sys.exit('missing %s: run render.py %s video first' % (src, a.cut))
    base = os.path.join(MEDIA, 'simisi_%s_%s' % (a.slug, 'full' if a.cut == 'full' else '60s'))
    subprocess.check_call([FF, '-y', '-loglevel', 'error', '-i', src,
                           '-vf', 'scale=in_range=auto:out_range=tv,format=yuv420p', '-color_range', 'tv',
                           '-c:v', 'libx264', '-preset', 'slow', '-crf', '23', '-pix_fmt', 'yuv420p',
                           '-c:a', 'copy', '-movflags', '+faststart', base + '.mp4'])
    dur, pix = probe(base + '.mp4')
    at = a.poster if a.poster is not None else max(0.0, dur - 1.5)
    subprocess.check_call([FF, '-y', '-loglevel', 'error', '-ss', '%.2f' % at, '-i', base + '.mp4',
                           '-frames:v', '1', '-vf', 'scale=1280:-2', '-q:v', '3', base + '.jpg'])
    size = os.path.getsize(base + '.mp4') / 1e6
    print('%s.mp4  %.1f s  %.1f MB  %s' % (base, dur, size, pix))
    print('%s.jpg  poster at %.1f s' % (base, at))
    if 'yuvj' in pix or '(pc' in pix:
        sys.exit('WRONG COLOR RANGE: %s (expected yuv420p(tv))' % pix)


if __name__ == '__main__':
    main()
