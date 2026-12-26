"""Find the beats of a song so black.html can cut to them: writes beats.js beside this file.

    python3 video/beatmap.py path/to/song.m4a [--start 0] [--riff 5.2]

The song is only read, never changed. --start skips into the file (the film then begins there); --riff names the second
the band comes in if the guess printed here is wrong. Needs numpy, scipy and ffmpeg.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy.signal import butter, find_peaks, sosfilt, stft

HERE = Path(__file__).resolve().parent
SR, HOP = 22050, 256
FPS = SR / HOP


def load(path: Path, start: float, length: float) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(start), "-t", str(length), "-i", str(path),
                          "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def envelope(x: np.ndarray) -> np.ndarray:
    """How much louder each moment is than the one before, across the spectrum: peaks where something is struck."""
    _, _, z = stft(x, SR, nperseg=1024, noverlap=1024 - HOP, boundary=None)
    mag = np.log1p(40 * np.abs(z))
    flux = np.maximum(0, np.diff(mag, axis=1)).sum(axis=0)
    flux = np.concatenate([[0], flux])
    return flux / (flux.max() or 1)


def tempo(env: np.ndarray) -> float:
    e = env - env.mean()
    ac = np.correlate(e, e, "full")[len(e) - 1:]
    lags = np.arange(len(ac))
    ok = (lags >= FPS * 60 / 150) & (lags <= FPS * 60 / 70)
    lag = lags[ok][np.argmax(ac[ok])]
    # refine between frames with a parabola through the peak
    a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
    lag = lag + 0.5 * (a - c) / (a - 2 * b + c)
    return 60 * FPS / lag


def grid(env: np.ndarray, bpm: float, t0: float) -> list[float]:
    """Beats from t0 on. Each beat is put where the band strikes, as long as that keeps it about one beat from the last
    (Ellis's dynamic-programming tracker), so a band that pushes the tempo in a chorus is followed and not run over."""
    period = 60 / bpm * FPS
    e = env / (env.std() or 1)
    e[int(round(t0 * FPS))] += 50      # the band coming in is a beat, whatever else is
    best, prev = e.copy(), -np.ones(len(e), dtype=int)
    lo, hi = int(period / 2), int(period * 2)
    for t in range(lo + 1, len(e)):
        k = np.arange(max(0, t - hi), t - lo)
        score = best[k] - 100 * np.log((t - k) / period) ** 2
        j = int(np.argmax(score))
        if score[j] > 0:
            best[t], prev[t] = e[t] + score[j], k[j]
    t = len(e) - int(period) + int(np.argmax(best[-int(period):]))
    path = []
    while t >= 0:
        path.append(t / FPS)
        t = prev[t]
    path = np.array(path[::-1])
    return [round(float(v), 4) for v in path[int(np.argmin(abs(path - t0))):]]


def curve(x: np.ndarray, sos, rate: int = 60) -> list[float]:
    """The loudness of one band, `rate` times a second, between a floor (0) and a ceiling (1) so quiet passages sit still."""
    y = sosfilt(sos, x) if sos is not None else x
    n = SR // rate
    rms = np.sqrt(np.convolve(y ** 2, np.ones(n * 3) / (n * 3), "same"))[::n]
    lo, hi = np.percentile(rms, 20), np.percentile(rms, 98)
    return [round(float(v), 3) for v in np.clip((rms - lo) / (hi - lo or 1), 0, 1)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("song", type=Path)
    ap.add_argument("--start", type=float, default=0.0, help="seconds into the file where the film begins")
    ap.add_argument("--length", type=float, default=75.0)
    ap.add_argument("--riff", type=float, help="second (in the film) where the band comes in, if the guess is wrong")
    ap.add_argument("--out", type=Path, default=HERE / "beats.js")
    a = ap.parse_args()
    x = load(a.song, a.start, a.length)
    env = envelope(x)
    bpm = tempo(env[int(8 * FPS):] if len(env) > 30 * FPS else env)
    if a.riff is None:      # the band comes in where the level first reaches a third of what it settles at
        rms = np.sqrt(np.convolve(x ** 2, np.ones(SR // 5) / (SR // 5), "same"))
        riff = float(np.argmax(rms > 0.33 * np.percentile(rms, 95))) / SR
    else:
        riff = a.riff
    w = int(0.15 * FPS)      # the guess is near the first strike of the band: move it onto that strike
    i = int(riff * FPS)
    riff = (max(0, i - w) + int(np.argmax(env[max(0, i - w): i + w + 1]))) / FPS
    beats = grid(env, bpm, riff)
    peaks, props = find_peaks(env, height=0.25, distance=int(0.09 * FPS))
    hits = [[round(float(p / FPS), 3), round(float(h), 2)] for p, h in zip(peaks, props["peak_heights"])]
    env = {"rate": 60, "bass": curve(x, butter(4, 140, "lowpass", fs=SR, output="sos")), "loud": curve(x, None)}
    data = {"bpm": round(bpm, 2), "first": beats[0], "beats": beats, "hits": hits, "env": env, "source": a.song.name, "start": a.start}
    a.out.write_text("// written by beatmap.py from " + a.song.name + "; do not edit by hand\nwindow.BEATMAP = "
                     + json.dumps(data) + ";\n")
    print(f"{bpm:.2f} bpm, band in at {beats[0]:.2f} s, {len(beats)} beats, {len(hits)} strikes -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
