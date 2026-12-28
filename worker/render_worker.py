"""SimiSI Run Videos render worker (RUN_VIDEOS_PLAN.md section 2, option A).

Runs off cPanel (a container job). It pulls work from the app over HTTPS:

    claim -> record narration (app side) -> job -> film frames -> mix audio
          -> upload MP4 + thumbnail          (or report a failure)

    python render_worker.py              # render until the queue is empty, then exit
    python render_worker.py --once       # render at most one video

Environment (the job's secret store, never committed):
    SIMISI_BASE_URL           e.g. https://simisi.io
    RUN_VIDEO_WORKER_TOKEN    the same value as the app's cPanel env var
    FFMPEG                    optional path; defaults to ffmpeg on PATH, then imageio-ffmpeg

Nothing here holds the ElevenLabs key: the app records narration and the
worker only downloads the clips of the video it claimed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE_W, BASE_H = 1280, 720          # the film page's own size


def ffmpeg_exe() -> str:
    exe = os.environ.get('FFMPEG') or shutil.which('ffmpeg')
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


class App:
    """The app's worker API over HTTPS."""

    def __init__(self, base: str, token: str):
        import requests
        self.base = base.rstrip('/')
        self.s = requests.Session()
        self.s.headers['Authorization'] = 'Bearer ' + token
        self.s.headers['User-Agent'] = 'simisi-run-video-worker'

    def _url(self, path):
        return self.base + path

    def post(self, path, payload=None):
        r = self.s.post(self._url(path), json=payload or {}, timeout=180)
        return r.status_code, (r.json() if r.content else {})

    def get(self, path):
        r = self.s.get(self._url(path), timeout=60)
        return r.status_code, (r.json() if r.content else {})

    def get_bytes(self, path) -> bytes:
        r = self.s.get(self._url(path), timeout=120)
        r.raise_for_status()
        return r.content

    def upload(self, path, mp4: bytes, thumb: bytes, fields: dict):
        r = self.s.post(self._url(path), files={'video': ('video.mp4', mp4, 'video/mp4'),
                                                'thumb': ('thumb.jpg', thumb, 'image/jpeg')},
                        data=fields, timeout=300)
        return r.status_code, (r.json() if r.content else {})

    def film_url(self, path):
        return self._url(path)

    def route_pages(self, page):
        """Hook for tests (serve the film page without a network); no-op here."""


def record_clips(app: App, vid: str, max_rounds: int = 60) -> None:
    for _ in range(max_rounds):
        code, out = app.post('/api/run-videos/worker/%s/clips' % vid)
        if code != 200:
            raise RuntimeError(out.get('error') or 'clips_%d' % code)
        if not out.get('pending'):
            return
    raise RuntimeError('clips_timeout')


def film(app: App, job: dict, out_video: str, out_thumb: str) -> float:
    """Step the film page frame by frame into an H.264 file. Returns the duration."""
    from playwright.sync_api import sync_playwright
    fps, dur = int(job['fps']), float(job['duration'])
    scale = float(job['height']) / BASE_H
    n = int(dur * fps)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': BASE_W, 'height': BASE_H}, device_scale_factor=scale)
        app.route_pages(page)
        page.goto(app.film_url(job['film_url']))
        page.wait_for_function('window.FILM && window.FILM.ready', timeout=30000)
        page.wait_for_timeout(500)
        cmd = [ffmpeg_exe(), '-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', str(fps), '-c:v', 'mjpeg',
               '-i', '-', '-vf', 'scale=in_range=pc:out_range=tv,format=yuv420p', '-color_range', 'tv',
               '-c:v', 'libx264', '-preset', 'medium', '-crf', '23', '-pix_fmt', 'yuv420p', '-r', str(fps), out_video]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        thumb_at = int(n * 0.3)
        try:
            for i in range(n):
                page.evaluate('t => window.renderFrame(t)', i / fps)
                shot = page.screenshot(type='jpeg', quality=90)
                proc.stdin.write(shot)
                if i == thumb_at:
                    with open(out_thumb, 'wb') as fh:
                        fh.write(shot)
        finally:
            proc.stdin.close()
            proc.wait()
            browser.close()
        if proc.returncode:
            raise RuntimeError('ffmpeg_video')
    return dur


def audio(app: App, job: dict, workdir: str, out_audio: str) -> None:
    """Narration clips at their start times, music ducked under the voices."""
    ff = ffmpeg_exe()
    dur = float(job['duration'])
    inputs, filters, labels = [], [], []
    for i, cue in enumerate(job['audio']):
        path = os.path.join(workdir, 'clip_%d.mp3' % i)
        with open(path, 'wb') as fh:
            fh.write(app.get_bytes(job['clip_url'].replace('CLIPID', cue['clip_id'])))
        inputs += ['-i', path]
        ms = int(float(cue['start']) * 1000)
        filters.append('[%d:a]aresample=44100,aformat=channel_layouts=stereo,adelay=%d|%d[v%d]' % (i, ms, ms, i))
        labels.append('[v%d]' % i)
    n = len(labels)
    if job.get('music'):
        music = os.path.join(workdir, 'music.wav')
        subprocess.check_call([sys.executable, os.path.join(HERE, 'music.py'), str(dur + 1), music])
        inputs += ['-i', music]
    if n:
        filters.append('%samix=inputs=%d:normalize=0:dropout_transition=0,apad[voice]' % (''.join(labels), n))
    if job.get('music') and n:
        filters.append('[voice]asplit=2[vmix][vsc]')
        filters.append('[%d:a]volume=0.45[mus]' % n)
        filters.append('[mus][vsc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=500:makeup=1[duck]')
        filters.append('[vmix][duck]amix=inputs=2:normalize=0:duration=longest,atrim=0:%.2f,'
                       'loudnorm=I=-16:TP=-1.5:LRA=11[out]' % dur)
    elif n:
        filters.append('[voice]atrim=0:%.2f,loudnorm=I=-16:TP=-1.5:LRA=11[out]' % dur)
    elif job.get('music'):
        filters.append('[0:a]volume=0.45,atrim=0:%.2f[out]' % dur)
    else:
        inputs += ['-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo']
        filters.append('[0:a]atrim=0:%.2f[out]' % dur)
    cmd = [ff, '-y', '-loglevel', 'error'] + inputs + ['-filter_complex', ';'.join(filters), '-map', '[out]',
                                                      '-c:a', 'aac', '-b:a', '128k', '-ar', '44100', out_audio]
    subprocess.check_call(cmd)


def mux(video: str, aud: str, out: str) -> None:
    subprocess.check_call([ffmpeg_exe(), '-y', '-loglevel', 'error', '-i', video, '-i', aud, '-c:v', 'copy',
                           '-c:a', 'copy', '-movflags', '+faststart', '-shortest', out])


def render_one(app: App) -> str | None:
    """Claim and render one video. Returns its id, or None when the queue is empty."""
    code, out = app.post('/api/run-videos/worker/claim')
    if code != 200:
        raise RuntimeError('claim_%d' % code)
    vid = out.get('id')
    if not vid:
        return None
    t0 = time.time()
    work = tempfile.mkdtemp(prefix='rv_')
    try:
        record_clips(app, vid)
        code, job = app.get('/api/run-videos/worker/%s/job' % vid)
        if code != 200:
            raise RuntimeError(job.get('error') or 'job_%d' % code)
        v, a, final, thumb = (os.path.join(work, n) for n in ('v.mp4', 'a.m4a', 'out.mp4', 'thumb.jpg'))
        dur = film(app, job, v, thumb)
        audio(app, job, work, a)
        mux(v, a, final)
        with open(final, 'rb') as fh:
            mp4 = fh.read()
        with open(thumb, 'rb') as fh:
            jpg = fh.read()
        code, res = app.upload('/api/run-videos/worker/%s/upload' % vid, mp4, jpg,
                               {'duration_s': '%.2f' % dur, 'render_seconds': '%.1f' % (time.time() - t0)})
        if code != 200:
            raise RuntimeError(res.get('error') or 'upload_%d' % code)
        print('rendered %s in %.0fs' % (vid, time.time() - t0), flush=True)
    except Exception as exc:          # report and move on; the app decides about retries
        msg = str(exc)[:60] or exc.__class__.__name__
        print('failed %s: %s' % (vid, msg), flush=True)
        try:
            app.post('/api/run-videos/worker/%s/fail' % vid, {'code': msg})
        except Exception:
            pass
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return vid


def main(argv) -> int:
    base = os.environ.get('SIMISI_BASE_URL', '')
    token = os.environ.get('RUN_VIDEO_WORKER_TOKEN', '')
    if not base or not token:
        print('Set SIMISI_BASE_URL and RUN_VIDEO_WORKER_TOKEN.', file=sys.stderr)
        return 2
    app = App(base, token)
    once = '--once' in argv
    done = 0
    while True:
        vid = render_one(app)
        if vid is None or once:
            break
        done += 1
    print('worker finished, %d video(s)' % done, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
