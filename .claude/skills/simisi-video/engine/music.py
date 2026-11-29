"""Original upbeat background track, synthesized with numpy (no samples).

python music.py <seconds> <out.wav>

108 BPM, I-V-vi-IV in C major. Sections: intro (pad + pluck), groove (adds
bass, kick, clap, hats), lift (adds bell melody), breakdown, groove, outro
fade. The structure stretches to the requested length.
"""
import sys
import wave

import numpy as np

SR = 44100
BPM = 108.0
BEAT = 60.0 / BPM
BAR = 4 * BEAT
rng = np.random.default_rng(7)


def midi(n):
    return 440.0 * 2 ** ((n - 69) / 12.0)


# I-V-vi-IV: C, G, Am, F (voicings as MIDI notes)
CHORDS = [
    [60, 64, 67, 72], [55, 62, 67, 71], [57, 64, 69, 72], [53, 60, 65, 69],
]
ROOTS = [36, 43, 45, 41]
MELODY = [  # one phrase per 4 bars, (beat offset, midi, beats)
    (0, 76, 1), (1, 74, 0.5), (1.5, 72, 0.5), (2, 74, 1.5), (4, 74, 1), (5, 72, 0.5), (5.5, 71, 0.5),
    (6, 67, 1.5), (8, 72, 1), (9, 74, 0.5), (9.5, 76, 0.5), (10, 79, 1.5), (12, 77, 1), (13, 76, 1), (14, 72, 2),
]


def env_adsr(n, a=0.01, d=0.1, s=0.6, r=0.2):
    t = np.arange(n) / SR
    dur = n / SR
    e = np.ones(n) * s
    e[t < a] = t[t < a] / a
    m = (t >= a) & (t < a + d)
    e[m] = 1 - (1 - s) * (t[m] - a) / d
    rel = t > dur - r
    e[rel] *= np.clip((dur - t[rel]) / r, 0, 1)
    return e


def add(buf, start, sig):
    i = int(start * SR)
    if i >= len(buf):
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += sig[:j - i]


def onepole_lp(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    # vectorised IIR via cumulative trick is unstable; block recursion instead
    y = np.empty_like(x)
    acc = 0.0
    step = 4096
    for s in range(0, len(x), step):
        blk = x[s:s + step]
        out = np.empty_like(blk)
        for k in range(len(blk)):
            acc = (1 - a) * blk[k] + a * acc
            out[k] = acc
        y[s:s + step] = out
    return y


def pad_note(freq, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = np.zeros(n)
    for det in (-0.06, 0.0, 0.07):
        f = freq * 2 ** (det / 12)
        # soft saw: a few harmonics with falling weights
        for h in range(1, 7):
            sig += np.sin(2 * np.pi * f * h * t + h) / (h ** 1.6)
    return sig * env_adsr(n, a=0.4, d=0.3, s=0.8, r=0.6) * 0.05


def pluck(freq, dur=0.45):
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = (np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * 2 * freq * t)
           + 0.12 * np.sin(2 * np.pi * 3 * freq * t))
    return sig * np.exp(-t * 7.5) * 0.11


def bell(freq, dur):
    n = int((dur + 0.8) * SR)
    t = np.arange(n) / SR
    sig = (np.sin(2 * np.pi * freq * t) + 0.4 * np.sin(2 * np.pi * freq * 2.76 * t) * np.exp(-t * 3)
           + 0.2 * np.sin(2 * np.pi * freq * 5.4 * t) * np.exp(-t * 6))
    return sig * np.exp(-t * 2.2) * 0.07


def bass(freq, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * 2 * freq * t)
    return sig * env_adsr(n, a=0.005, d=0.12, s=0.7, r=0.08) * 0.16


def kick():
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    f = 50 + 90 * np.exp(-t * 30)
    ph = 2 * np.pi * np.cumsum(f) / SR
    return np.sin(ph) * np.exp(-t * 9) * 0.42


def clap():
    n = int(0.22 * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    noise = noise - np.concatenate([[0], noise[:-1]])          # crude high-pass
    e = np.exp(-t * 22) + 0.6 * np.exp(-np.maximum(t - 0.012, 0) * 26) * (t > 0.012)
    return noise * e * 0.06


def hat(open_=False):
    n = int((0.18 if open_ else 0.05) * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    noise = noise - np.concatenate([[0], noise[:-1]])
    noise = noise - np.concatenate([[0], noise[:-1]])
    return noise * np.exp(-t * (14 if open_ else 70)) * 0.022


def reverb(x, seconds=1.6, mix=0.22):
    ir_n = int(seconds * SR)
    t = np.arange(ir_n) / SR
    ir = rng.standard_normal(ir_n) * np.exp(-t * 4.0)
    ir /= np.sqrt(np.sum(ir ** 2))
    block = 1 << 17
    nfft = 1 << int(np.ceil(np.log2(block + ir_n)))
    IR = np.fft.rfft(ir, nfft)
    out = np.zeros(len(x) + ir_n)
    for s in range(0, len(x), block):
        seg = x[s:s + block]
        y = np.fft.irfft(np.fft.rfft(seg, nfft) * IR, nfft)[:len(seg) + ir_n]
        out[s:s + len(y)] += y
    return x * (1 - mix) + out[:len(x)] * mix


def build(seconds):
    n = int(seconds * SR)
    pads = np.zeros(n)
    keys = np.zeros(n)
    drums = np.zeros(n)
    low = np.zeros(n)
    bars = int(np.ceil(seconds / BAR))
    # Section plan by bar fraction
    for b in range(bars):
        t0 = b * BAR
        frac = b / max(1, bars - 1)
        ci = b % 4
        intro = b < 4
        outro = b >= bars - 4
        breakdown = 0.48 < frac < 0.56
        lift = (0.25 < frac < 0.48) or (0.62 < frac < 0.9)
        for note in CHORDS[ci]:
            add(pads, t0, pad_note(midi(note), BAR + 0.3))
        # pluck arpeggio in eighths
        arp = CHORDS[ci] + [CHORDS[ci][1] + 12]
        for k in range(8):
            if breakdown and k % 2:
                continue
            add(keys, t0 + k * BEAT / 2, pluck(midi(arp[(k * 3) % len(arp)] + 12)))
        if not intro and not breakdown:
            for beat in range(4):
                add(drums, t0 + beat * BEAT, kick())
                add(drums, t0 + beat * BEAT + BEAT / 2, hat(open_=(beat == 3)))
                add(drums, t0 + beat * BEAT + BEAT / 4 * 3, hat())
            for beat in (1, 3):
                add(drums, t0 + beat * BEAT, clap())
            for beat, length in ((0, 1.5), (1.5, 0.5), (2, 1.5), (3.5, 0.5)):
                add(low, t0 + beat * BEAT, bass(midi(ROOTS[ci]), length * BEAT * 0.95))
        if lift and not outro and b % 4 == 0:
            for off, note, length in MELODY:
                add(keys, t0 + off * BEAT, bell(midi(note), length * BEAT))
    mix = reverb(pads + keys, 1.8, 0.3) + drums + low
    # fade in / out
    fi = int(2.0 * SR)
    fo = int(4.0 * SR)
    mix[:fi] *= np.linspace(0, 1, fi)
    mix[-fo:] *= np.linspace(1, 0, fo)
    mix = np.tanh(mix * 1.4) / np.tanh(1.4)
    mix /= np.max(np.abs(mix)) + 1e-9
    mix *= 0.85
    # light stereo: delay keys a little on the right
    left = mix
    right = np.concatenate([np.zeros(int(0.012 * SR)), mix[:-int(0.012 * SR)]]) * 0.97 + mix * 0.03
    return np.stack([left, right], axis=1)


def write(path, data):
    pcm = (np.clip(data, -1, 1) * 32767).astype('<i2')
    with wave.open(path, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


if __name__ == '__main__':
    secs = float(sys.argv[1])
    write(sys.argv[2], build(secs))
    print('wrote', sys.argv[2], secs)
