"""Compose the launch film's music and sound from nothing and write video/assets/score.wav.

    python3 video/score.py

Everything is synthesised here with numpy: no samples, no loops, nothing licensed. The piece is built around one
sound, a knock on a door. It is the only thing you hear for the first seconds, it is the snare of the beat once the
product arrives, and it is the last hit. 120 bpm, so a beat every half second, which is the grid film.html is cut on.

    0 to 6      a quiet room; three knocks; a low drone creeps in; one sour note when she says stop
    6 to 12     a tick for every message sent, faster and faster, under a rising wall of noise; cut to nothing
    12.5        one knock, alone, with a long tail; a warm chord opens under "claim."
    16 to 24    the beat: kick, knock on two and four, a bass pulse, a bright arpeggio (A minor, F, C, G)
    24 to 32    the same, lighter and higher, for the product on paper
    32 to 37.5  everything back in, building; a roll into
    37.5        the last knock and a C major chord left to ring
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 48000
DUR = 42.0
N = int(SR * DUR)
rng = np.random.default_rng(20261223)
L = np.zeros(N + SR * 4)
R = np.zeros(N + SR * 4)


def put(sig: np.ndarray, at: float, gain: float = 1.0, pan: float = 0.0) -> None:
    """Mix a mono signal in at `at` seconds. pan: -1 left to 1 right."""
    i = int(at * SR)
    if i < 0 or i >= N:
        return
    n = len(sig)
    a = (1 - pan) / 2
    L[i:i + n] += sig * gain * np.cos((1 - a) * np.pi / 2)
    R[i:i + n] += sig * gain * np.sin((1 - a) * np.pi / 2)


def t_(dur: float) -> np.ndarray:
    return np.arange(int(dur * SR)) / SR


def lowpass(x: np.ndarray, hz: float) -> np.ndarray:
    a = np.exp(-2 * np.pi * hz / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):          # one-pole; fine for the short sounds it is used on
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def smooth(x: np.ndarray, width: int) -> np.ndarray:
    """A cheap low-pass for long noise: a moving average."""
    return np.convolve(x, np.ones(width) / width, mode="same")


ROOM = smooth(rng.standard_normal(int(SR * 1.6)), 9) * np.exp(-t_(1.6) / 0.33)       # a small wooden room


def roomy(x: np.ndarray, wet: float) -> np.ndarray:
    tail = np.convolve(x, ROOM)[: len(x) + len(ROOM)] * 0.02
    out = np.zeros(len(tail))
    out[: len(x)] = x
    return out + tail * wet


def knock(weight: float = 1.0, wet: float = 0.5) -> np.ndarray:
    """Knuckles on wood: a pitched thump that drops fast, a woody overtone, and the click of contact."""
    t = t_(0.5)
    f = 78 + 110 * np.exp(-t / 0.018)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / (0.075 * weight))
    wood = np.sin(2 * np.pi * 410 * t) * np.exp(-t / 0.022) * 0.45 + np.sin(2 * np.pi * 730 * t) * np.exp(-t / 0.012) * 0.25
    click = rng.standard_normal(len(t)) * np.exp(-t / 0.0035) * 0.5
    return roomy(body + wood + click, wet)


def kick() -> np.ndarray:
    t = t_(0.4)
    f = 46 + 95 * np.exp(-t / 0.03)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.15) + rng.standard_normal(len(t)) * np.exp(-t / 0.002) * 0.15


def hat(length: float = 0.03) -> np.ndarray:
    t = t_(0.12)
    n = rng.standard_normal(len(t))
    return np.diff(n, prepend=0.0) * np.exp(-t / length)


def tone(freq: float, dur: float, decay: float, harmonics=(1.0,), attack: float = 0.004) -> np.ndarray:
    t = t_(dur)
    sig = sum(a * np.sin(2 * np.pi * freq * (k + 1) * t) for k, a in enumerate(harmonics))
    return sig * np.exp(-t / decay) * np.minimum(1.0, t / attack)


def pad(freqs, dur: float, attack: float, release: float) -> np.ndarray:
    t = t_(dur)
    sig = np.zeros(len(t))
    for f in freqs:
        for det in (-0.35, 0.0, 0.4):
            ff = f * 2 ** (det / 100)
            sig += np.sin(2 * np.pi * ff * t + rng.uniform(0, 6.28)) + 0.3 * np.sin(2 * np.pi * 2 * ff * t) + 0.12 * np.sin(2 * np.pi * 3 * ff * t)
    env = np.minimum(1.0, t / attack) * np.minimum(1.0, (dur - t) / release)
    return sig * env / (len(freqs) * 3)


def swell(dur: float, bright: int = 6, power: float = 2.5) -> np.ndarray:
    """Noise that grows: the breath before a hit."""
    t = t_(dur)
    return np.diff(smooth(rng.standard_normal(len(t)), bright), prepend=0.0) * (t / dur) ** power * 6


def hz(note: str) -> float:
    names = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    semis = names[note[0]] + (1 if "#" in note else 0) + 12 * (int(note[-1]) + 1)
    return 440.0 * 2 ** ((semis - 69) / 12)


# ---- 0 to 6: three knocks, one door
for at in (0.5, 2.0, 3.0):
    put(knock(1.0, 0.7), at, 0.9)
    put(knock(0.8, 0.7), at + 0.16, 0.6)                 # knock-knock
t = t_(3.2)
put(np.sin(2 * np.pi * 55 * t) * (t / 3.2) ** 2, 2.9, 0.16)                                            # the drone
put((np.sin(2 * np.pi * hz("A5") * t) + np.sin(2 * np.pi * hz("A#5") * t)) * (t / 3.2) ** 2 * (0.6 + 0.4 * np.sin(2 * np.pi * 7 * t)), 2.9, 0.018)
put(tone(hz("F#2"), 1.2, 0.5, (1, 0.5, 0.2)) + tone(hz("C3"), 1.2, 0.5, (1, 0.4)), 5.0, 0.22)         # "please stop"
put(knock(1.3, 0.9), 5.0, 0.45)

# ---- 6 to 12: nobody knows who's been knocked on
M = 300
for i in range(0, M):
    at = 6.9 + 4.9 * (i / M) ** 0.62                     # the same moments film.html draws its lines
    put(tone(rng.choice([1320, 1568, 1760, 2093, 2349]), 0.05, 0.012), at, 0.035 + 0.05 * i / M, rng.uniform(-0.9, 0.9))
t = t_(6.0)
put(swell(6.0, 14, 2.2), 6.0, 0.3, -0.2)
put(swell(6.0, 4, 3.0), 6.0, 0.18, 0.3)
put(np.sin(2 * np.pi * np.cumsum(60 + 500 * (t / 6.0) ** 3) / SR) * (t / 6.0) ** 2, 6.0, 0.12)
for k in range(24):                                      # a pulse that doubles, then doubles again
    put(kick(), 9.0 + k * 0.125 if k >= 8 else 7.0 + k * 0.25, 0.25 + 0.02 * k)
L[int(12.0 * SR):] = 0.0                                 # and everything stops
R[int(12.0 * SR):] = 0.0

# ---- 12.5: one knock, alone
put(knock(1.6, 1.6), 12.5, 1.25)
put(tone(49, 1.6, 0.5), 12.5, 0.5)
put(pad([hz("A2"), hz("E3"), hz("C4"), hz("B4")], 3.6, 1.6, 0.5), 12.6, 0.2)
put(knock(1.2, 1.0), 14.0, 0.8)                           # "claim."
put(tone(hz("E5"), 1.5, 0.5, (1, 0.3)), 14.0, 0.08)
put(swell(1.0, 5, 3.0), 15.0, 0.2)

# ---- 16 to 37.5: the beat
CHORDS = [("A", ["A3", "C4", "E4", "A4", "C5", "E5"]), ("F", ["F3", "A3", "C4", "F4", "A4", "C5"]),
          ("C", ["G3", "C4", "E4", "G4", "C5", "E5"]), ("G", ["G3", "B3", "D4", "G4", "B4", "D5"])]
BASS = {"A": hz("A1"), "F": hz("F1"), "C": hz("C2"), "G": hz("G1")}
ARP = [0, 2, 1, 3, 2, 4, 3, 5, 4, 3, 2, 4, 1, 3, 2, 1]
KICK, HAT, SNARE = kick(), hat(), knock(0.9, 0.5)
beat = 0.5
for bar in range(11):                                    # two seconds each, 16.0 to 38.0
    start = 16.0 + bar * 2.0
    if start >= 37.5:
        break
    name, notes = CHORDS[bar % 4]
    part = 0 if start < 24 else 1 if start < 32 else 2   # dark, paper, dark again
    lift = 2.0 if part == 1 else 1.0
    put(pad([hz(n) * (2 if part == 1 else 1) / 2 for n in notes[:4]], 2.15, 0.25, 0.3), start, 0.10 if part != 1 else 0.07)
    for b in range(4):
        at = start + b * beat
        if at >= 37.5:
            break
        put(KICK, at, 0.95 if part != 1 else 0.7)
        if b % 2 == 1:
            put(SNARE, at, 0.6 if part != 1 else 0.42)                       # the knock, on two and four
        put(HAT, at + 0.25, 0.10)
        if part == 2:
            put(HAT, at + 0.125, 0.05, 0.4), put(HAT, at + 0.375, 0.05, -0.4)
        for e in range(2):                                                    # bass in eighths
            put(tone(BASS[name], 0.24, 0.16, (1, 0.45, 0.2, 0.08)), at + e * 0.25, 0.42 if part != 1 else 0.28)
        for s in range(4):                                                    # the arpeggio in sixteenths
            idx = ARP[(b * 4 + s) % 16]
            f = hz(notes[idx]) * lift
            vel = 0.085 + 0.03 * (s == 0) + 0.02 * part
            put(tone(f, 0.4, 0.13, (1, 0.5, 0.25, 0.12, 0.05)), at + s * 0.125, vel, 0.6 if (b * 4 + s) % 2 else -0.6)
put(swell(1.2, 3, 2.0)[::-1] * 0.5, 16.0, 0.5)            # a crash into the beat
put(swell(0.9, 3, 2.0)[::-1] * 0.5, 24.0, 0.35)
put(swell(0.9, 3, 2.0)[::-1] * 0.5, 32.0, 0.4)

# ---- what happens on screen
put(swell(0.4, 4, 2.0), 17.6, 0.22)                        # two claims fly in
put(tone(hz("E6"), 0.9, 0.3, (1, 0.3)) + tone(hz("B6"), 0.9, 0.2), 18.0, 0.10)
for i, n in enumerate(("C6", "E6", "G6")):                # granted
    put(tone(hz(n), 0.7, 0.25, (1, 0.25)), 18.5 + i * 0.06, 0.09, 0.3 - 0.3 * i)
put(tone(hz("G5"), 1.0, 0.35, (1, 0.4)) + tone(hz("D6"), 1.0, 0.3), 21.4, 0.10)     # three channels, one person
for at, w in ((22.0, 0.75), (22.5, 0.8), (23.0, 0.85)):   # 40 threads, 24 clients, 12 processes
    put(knock(1.3, 1.0), at, w)
put(knock(1.7, 1.6), 23.5, 1.1)                           # 1 grant.
put(tone(46, 1.2, 0.45), 23.5, 0.45)
for n in ("C5", "E5", "G5", "C6"):
    put(tone(hz(n), 1.4, 0.5, (1, 0.3, 0.1)), 23.5, 0.06)
for at in (25.5, 26.0):                                   # a status turns to Contacted
    put(tone(hz("G6"), 0.2, 0.05), at, 0.06, 0.5)
put(tone(2600, 0.03, 0.006), 27.72, 0.12, 0.4)            # the click
put(tone(hz("D#3"), 0.5, 0.2, (1, 0.5)), 27.9, 0.12)      # taken
for k in range(24):                                       # an address becomes a fingerprint
    put(tone(rng.uniform(1800, 4200), 0.03, 0.008), 30.55 + k * 0.8 / 24, 0.03, rng.uniform(-0.7, 0.7))

# ---- 36.5 to the end: the roll, the last knock, the chord left ringing
for k in range(16):
    put(knock(0.6, 0.3), 36.5 + k * 0.0625, 0.12 + 0.03 * k)
put(swell(1.0, 4, 2.6), 36.5, 0.3)
put(knock(1.9, 2.2), 37.5, 1.3)
put(tone(42, 2.0, 0.7), 37.5, 0.5)
put(pad([hz("C3"), hz("G3"), hz("C4"), hz("E4"), hz("G4"), hz("C5")], 4.5, 0.03, 3.6), 37.5, 0.34)
for i, n in enumerate(("C5", "E5", "G5", "C6", "E6", "G6")):
    put(tone(hz(n), 2.6, 0.9, (1, 0.35, 0.12)), 37.5 + i * 0.07, 0.07, -0.6 + 0.24 * i)
put(knock(1.0, 1.2), 38.0, 0.5)                           # "OneKnock."

# ---- master: gentle saturation, a clean start and a fade at the very end
mix = np.stack([L[:N], R[:N]])
mix = np.tanh(mix * 1.15)
mix /= np.max(np.abs(mix)) / 0.89
ramp = np.ones(N)
ramp[: int(0.005 * SR)] = np.linspace(0, 1, int(0.005 * SR))
ramp[-int(0.7 * SR):] = np.linspace(1, 0, int(0.7 * SR)) ** 2
mix *= ramp
out = Path(__file__).resolve().parent / "assets" / "score.wav"
out.parent.mkdir(exist_ok=True)
with wave.open(str(out), "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((mix.T * 32767).astype("<i2").tobytes())
rms = np.sqrt(np.mean(mix ** 2))
print(f"{out}  {DUR:.0f} s  peak {np.max(np.abs(mix)):.2f}  rms {20 * np.log10(rms):.1f} dBFS")
