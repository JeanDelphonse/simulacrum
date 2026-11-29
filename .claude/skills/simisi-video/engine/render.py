"""Render the stage frame by frame and assemble the video.

python render.py full|short preview t1 t2 ...   -> preview_<t>.jpg frames
python render.py full|short video                -> out_<name>.mp4 (with audio)
"""
import json
import os
import subprocess
import sys
import time

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
FPS = 30


def open_stage(p, name):
    b = p.chromium.launch()
    page = b.new_page(viewport={'width': 1920, 'height': 1080}, device_scale_factor=1)
    page.goto('file:///' + os.path.join(HERE, 'stage.html').replace('\\', '/'))
    tl = json.load(open(os.path.join(HERE, 'tl_%s.json' % name)))
    page.evaluate('tl => window.setTL(tl)', tl)
    page.evaluate('() => window.imgsReady()')
    page.wait_for_timeout(1500)      # web font
    return b, page, tl


def preview(name, times):
    with sync_playwright() as p:
        b, page, tl = open_stage(p, name)
        for t in times:
            page.evaluate('t => window.renderFrame(t)', float(t))
            page.wait_for_timeout(50)
            page.screenshot(path=os.path.join(HERE, 'preview_%s_%s.jpg' % (name, t)), type='jpeg', quality=85)
        b.close()


def frames(name, out_path):
    with sync_playwright() as p:
        b, page, tl = open_stage(p, name)
        dur = tl['duration']
        n = int(dur * FPS)
        cmd = [FFMPEG, '-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', str(FPS), '-c:v', 'mjpeg', '-i', '-',
               '-vf', 'scale=in_range=pc:out_range=tv,format=yuv420p', '-color_range', 'tv',
               '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-r', str(FPS), out_path]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        t0 = time.time()
        for i in range(n):
            page.evaluate('t => window.renderFrame(t)', i / FPS)
            proc.stdin.write(page.screenshot(type='jpeg', quality=92))
            if i % 300 == 0:
                print('frame %d/%d  %.0fs' % (i, n, time.time() - t0), flush=True)
        proc.stdin.close()
        proc.wait()
        b.close()
    return dur


def audio(name, dur, out_path):
    """Voice lines at their start times, music ducked under the voice."""
    vo = json.load(open(os.path.join(HERE, 'vo_%s.json' % name)))['starts']
    music = os.path.join(HERE, 'music_%s.wav' % name)
    if not os.path.exists(music):
        subprocess.check_call([sys.executable, os.path.join(HERE, 'music.py'), str(dur + 1), music])
    inputs, filters, labels = [], [], []
    for i, (lid, start) in enumerate(vo.items()):
        inputs += ['-i', os.path.join(HERE, 'vo', lid + '.mp3')]
        ms = int(start * 1000)
        filters.append('[%d:a]aresample=44100,aformat=channel_layouts=stereo,adelay=%d|%d[v%d]' % (i, ms, ms, i))
        labels.append('[v%d]' % i)
    mi = len(vo)
    inputs += ['-i', music]
    filters.append('%samix=inputs=%d:normalize=0:dropout_transition=0,volume=1.0,apad[voice]' % (''.join(labels), len(labels)))
    filters.append('[voice]asplit=2[vmix][vsc]')
    filters.append('[%d:a]volume=0.55[mus]' % mi)
    filters.append('[mus][vsc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=500:makeup=1[duck]')
    filters.append('[vmix][duck]amix=inputs=2:normalize=0:duration=longest,atrim=0:%.2f,'
                   'loudnorm=I=-16:TP=-1.5:LRA=11[out]' % dur)
    cmd = [FFMPEG, '-y', '-loglevel', 'error'] + inputs + ['-filter_complex', ';'.join(filters), '-map', '[out]',
                                                          '-c:a', 'aac', '-b:a', '160k', '-ar', '44100', out_path]
    subprocess.check_call(cmd)


def mux(video, aud, out):
    subprocess.check_call([FFMPEG, '-y', '-loglevel', 'error', '-i', video, '-i', aud, '-c:v', 'copy', '-c:a', 'copy',
                           '-movflags', '+faststart', '-shortest', out])


if __name__ == '__main__':
    name, mode = sys.argv[1], sys.argv[2]
    if mode == 'preview':
        preview(name, sys.argv[3:])
    elif mode == 'audio':
        dur = json.load(open(os.path.join(HERE, 'tl_%s.json' % name)))['duration']
        audio(name, dur, os.path.join(HERE, 'audio_%s.m4a' % name))
    else:
        v = os.path.join(HERE, 'video_%s.mp4' % name)
        a = os.path.join(HERE, 'audio_%s.m4a' % name)
        dur = frames(name, v)
        audio(name, dur, a)
        mux(v, a, os.path.join(HERE, 'out_%s.mp4' % name))
        print('done', name)
