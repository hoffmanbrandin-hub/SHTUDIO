"""Beats of a song, for timeline markers (cut and pop things on the beat). numpy only (no scipy).

Onset strength = how much louder each moment gets across frequency bands (spectral flux), tempo = the beat spacing
that best repeats that pattern (autocorrelation, 60-200 BPM), phase = where on that grid the strongest onsets fall;
each beat is then nudged to the nearest real onset (drummers aren't metronomes)."""
import subprocess

import numpy as np

SR, HOP, WIN = 11025, 256, 1024
LAG = 0.02  # measured: the flux peak comes this much before the hit itself


def _decode(path, max_s=900):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-t", str(max_s), "-vn", "-ac", "1", "-ar", str(SR),
                          "-f", "f32le", "-"], capture_output=True, timeout=180).stdout
    return np.frombuffer(raw[: len(raw) // 4 * 4], np.float32)


def onset_envelope(x):
    if len(x) < WIN * 4:
        return np.zeros(0, np.float32)
    n = 1 + (len(x) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(WIN).astype(np.float32)
    mag = np.log1p(30 * np.abs(np.fft.rfft(frames, axis=1)))
    flux = np.maximum(0, np.diff(mag, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux])
    k = 16  # remove the slow loudness trend (keeps the hits)
    flux = flux - np.convolve(flux, np.ones(k) / k, mode="same")
    flux = np.maximum(flux, 0)
    return (flux / (flux.max() or 1)).astype(np.float32)


def beats(path, min_bpm=60, max_bpm=200):
    """-> {"bpm": float, "beats": [seconds in the song], "downbeats": [every 4th beat]} ({} when no clear beat)."""
    env = onset_envelope(_decode(path))
    fps = SR / HOP
    if len(env) < fps * 4:
        return {}
    e = env - env.mean()
    ac = np.correlate(e, e, mode="full")[len(e) - 1:]
    lo, hi = int(fps * 60 / max_bpm), int(fps * 60 / min_bpm)
    lags = np.arange(lo, min(hi, len(ac) - 1))
    if not len(lags):
        return {}
    # prefer tempos near 120 BPM a little (half / double tempo ambiguity), as beat trackers usually do
    bpm = 60 * fps / lags
    weight = np.exp(-0.5 * (np.log2(bpm / 120) / 1.0) ** 2)
    score = ac[lags] * weight
    lag = int(lags[np.argmax(score)])
    if ac[lag] <= 0.05 * ac[0]:
        return {}
    # sub-frame period from the peak's neighbours
    if 1 <= lag < len(ac) - 1:
        a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
        den = a - 2 * b + c
        period = lag + (0.5 * (a - c) / den if den else 0)
    else:
        period = float(lag)
    phases = np.arange(int(period))
    grid = lambda ph: np.arange(ph, len(env), period).astype(int)  # noqa: E731
    best = max(phases, key=lambda ph: env[grid(ph)].sum())
    out, hit, r = [], [], max(1, int(0.07 * fps))
    for i in grid(best):
        j0, j1 = max(0, i - r), min(len(env), i + r + 1)
        strong = env[j0:j1].max() > 0.15
        j = j0 + int(np.argmax(env[j0:j1])) if strong else i
        out.append(round((j * HOP + WIN / 2) / SR + LAG, 3))  # (a frame's onset belongs to its window's centre)
        hit.append(strong)
    if any(hit):  # (no beats over the silence before the song starts / after it ends)
        first, last = hit.index(True), len(hit) - 1 - hit[::-1].index(True)
        out = out[first:last + 1]
    kept = []
    for t in sorted(set(out)):  # (two beats nudged onto almost the same hit: keep one)
        if not kept or t - kept[-1] > 0.5 * period / fps:
            kept.append(t)
    out = kept
    # downbeats: of the 4 possible bar starts, the one whose beats carry the most onset strength
    if len(out) >= 8:
        idx = [int(round((t - LAG - WIN / 2 / SR) * fps)) for t in out]
        bar = max(range(4), key=lambda s: sum(env[min(len(env) - 1, idx[k])] for k in range(s, len(idx), 4)))
        down = out[bar::4]
    else:
        down = out[:1]
    return {"bpm": round(float(60 * fps / period), 1), "beats": [float(t) for t in out], "downbeats": [float(t) for t in down]}
