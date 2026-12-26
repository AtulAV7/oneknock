"""Compose the launch film's music and sound from nothing and write video/assets/score.wav.

    python3 video/score.py

An original hard-rock track, 60 seconds at 96 bpm (a beat every 0.625 s, a bar every 2.5 s), written for this film.
Everything is synthesised here with numpy: plucked-string guitars (Karplus-Strong) pushed through a modelled amp and
double-tracked, a bass, drums, and one sound that ties it to the product, a knock on a door, which opens the film,
doubles the snare on two and four, and closes it. No samples, no loops, nothing licensed, no borrowed riff.

    bar  seconds     music                                           picture
    0-1  0 to 5      three knocks, alone; a four-click count-in      the three messages land
    2-5  5 to 15     the riff: A5, A5, a pushed C5, a G5 stab        Three knocks. One door. / the chaos
    6-7  15 to 20    chugging build, snare doubling; a dead stop     Nobody knows who's been knocked on.
    8    20 to 22.5  one knock in silence                            Before you reach out,
    9-12 22.5-32.5   the big riff: A5, F5, C5, G5, ringing           claim. / the claim race / one person
    13-14 32.5-37.5  four stop-time hits, rising A C D E             40 threads, 24 clients, 12 processes, 1 grant.
    15-18 37.5-47.5  groove: muted guitar, bass, drums               the product, on paper
    19-21 47.5-55    the riff again with a lead line; a roll into    Record the send. Keep the team in sync.
    22-23 55 to 60   one A chord left to ring; knock-knock           OneKnock.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, lfilter

SR = 48000
DUR = 60.0
N = int(SR * DUR)
BEAT = 0.625
BAR = 4 * BEAT
S16 = BEAT / 4
rng = np.random.default_rng(20261223)
BUS = {name: [np.zeros(N + SR * 6), np.zeros(N + SR * 6)] for name in ("gtr", "bass", "drums", "fx", "lead")}

# where the picture's old cut points land in this one (the same table as WARP in film.html)
OLD = [0, 0.5, 2.0, 3.0, 3.5, 4.25, 5.0, 6.0, 6.7, 7.7, 8.7, 9.9, 11.75, 12.0, 12.5, 13.0, 14.0, 15.4, 16.0, 17.6, 18.0, 18.5,
       20.0, 20.3, 21.4, 21.9, 22.0, 22.5, 23.0, 23.5, 24.0, 26.5, 28.5, 30.2, 32.0, 34.4, 37.0, 37.5, 38.0, 38.8, 39.6, 42.0]
NEW = [0, 0.625, 1.875, 3.125, 5.0, 6.25, 7.5, 8.75, 10.0, 11.25, 12.5, 15.0, 19.7, 20.0, 20.625, 21.25, 22.5, 24.4, 25.0, 27.0,
       27.5, 28.125, 29.8, 30.0, 31.25, 32.2, 32.5, 33.75, 35.0, 36.25, 37.5, 40.0, 42.5, 45.0, 47.5, 50.0, 54.4, 55.0, 56.25,
       57.5, 58.4, 60.0]


def put(bus: str, sig: np.ndarray, at: float, gain: float = 1.0, pan: float = 0.0) -> None:
    i = int(at * SR)
    if i < 0 or i >= N:
        return
    a = (pan + 1) * np.pi / 4
    BUS[bus][0][i:i + len(sig)] += sig * gain * np.cos(a)
    BUS[bus][1][i:i + len(sig)] += sig * gain * np.sin(a)


def t_(dur: float) -> np.ndarray:
    return np.arange(int(dur * SR)) / SR


def hz(note: str) -> float:
    names = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    semis = names[note[0]] + (1 if "#" in note else 0) + 12 * (int(note[-1]) + 1)
    return 440.0 * 2 ** ((semis - 69) / 12)


def filt(x: np.ndarray, kind: str, cutoff: float, order: int = 2) -> np.ndarray:
    b, a = butter(order, cutoff / (SR / 2), kind)
    return lfilter(b, a, x)


ROOM = filt(rng.standard_normal(int(SR * 1.4)), "low", 5000) * np.exp(-t_(1.4) / 0.28)


def roomy(x: np.ndarray, wet: float) -> np.ndarray:
    tail = np.convolve(x, ROOM) * 0.02 * wet
    tail[: len(x)] += x
    return tail


# ---- guitar: a plucked string, then an amp
def string(freq: float, dur: float, damp: float = 0.997, cents: float = 0.0) -> np.ndarray:
    """Karplus-Strong: a burst of noise going round a delay line, losing a little brightness each lap."""
    f = freq * 2 ** (cents / 1200)
    n = max(2, int(round(SR / f - 0.5)))
    buf = rng.uniform(-1, 1, n)
    buf = 0.5 * (buf + np.roll(buf, 1))
    laps = int(dur * SR / n) + 1
    out = np.empty(laps * n)
    for k in range(laps):
        out[k * n:(k + 1) * n] = buf
        buf = damp * 0.5 * (buf + np.roll(buf, 1))
    out = out[: int(dur * SR)]
    out[-min(len(out), 400):] *= np.linspace(1, 0, min(len(out), 400))       # the hand comes down
    return out


def amp(x: np.ndarray, gain: float) -> np.ndarray:
    """Tighten the lows, overdrive twice, then a speaker cabinet: no fizz above 4.5 kHz, a bump in the mids."""
    x = filt(x, "high", 140)
    x = np.tanh(x * gain)
    x = np.tanh(x * 2.2 + 0.08) - np.tanh(0.08)
    x = filt(filt(x, "low", 4500, 4), "high", 85)
    return x + 0.5 * filt(filt(x, "low", 1900), "high", 700)


def power(root: str, at: float, dur: float, gain: float = 9.0, mute: bool = False, vol: float = 1.0, third: bool = False) -> None:
    f = hz(root)
    for side, cents in ((-0.85, -4.0), (0.85, 5.0)):
        sig = np.zeros(int((dur + 0.02) * SR))
        for i, mult in enumerate((1.0, 1.4983, 2.0) + ((2.5198,) if third else ())):
            s = string(f * mult, dur, 0.93 if mute else 0.9975, cents + rng.uniform(-2, 2))
            o = int(i * 0.004 * SR)
            sig[o:o + len(s)] += s[: len(sig) - o] * (0.8 if i else 1.0)
        put("gtr", amp(sig, gain), at + rng.uniform(0, 0.006), 0.33 * vol, side)
    bass(root, at, min(dur, 1.2), vol)


def note(n: str, at: float, dur: float, mute: bool = True, vol: float = 1.0, gain: float = 7.0, low: bool = True) -> None:
    for side, cents in ((-0.85, -3.0), (0.85, 4.0)):
        put("gtr", amp(string(hz(n), dur, 0.95 if mute else 0.997, cents), gain), at + rng.uniform(0, 0.005), 0.3 * vol, side)
    if low:
        bass(n, at, dur, vol * 0.8)


def bass(n: str, at: float, dur: float, vol: float = 1.0) -> None:
    f = hz(n)
    while f > 70:
        f /= 2
    s = string(f, dur, 0.9985)
    put("bass", filt(np.tanh(s * 2.5), "low", 900, 3), at, 0.7 * vol)
    t = t_(dur)
    put("bass", np.sin(2 * np.pi * f * t) * np.exp(-t / 0.35) * np.minimum(1, t / 0.005), at, 0.5 * vol)


def lead(n: str, at: float, dur: float, vol: float = 1.0) -> None:
    t = t_(dur)
    f = hz(n) * (1 + 0.006 * np.sin(2 * np.pi * 5.6 * t) * np.clip((t - 0.18) / 0.2, 0, 1))
    ph = 2 * np.pi * np.cumsum(f) / SR
    saw = sum(np.sin(k * ph) / k for k in range(1, 11))
    env = np.minimum(1, t / 0.012) * np.minimum(1, (dur - t) / 0.06)
    sig = amp(saw * env * 0.5, 5.0)
    put("lead", sig, at, 0.2 * vol, -0.15)
    put("lead", sig, at + 0.234, 0.07 * vol, 0.5)             # a slap of echo, a dotted sixteenth late


# ---- drums
def knock(weight: float = 1.0, wet: float = 0.5) -> np.ndarray:
    t = t_(0.5)
    f = 78 + 110 * np.exp(-t / 0.018)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / (0.075 * weight))
    wood = np.sin(2 * np.pi * 410 * t) * np.exp(-t / 0.022) * 0.45 + np.sin(2 * np.pi * 730 * t) * np.exp(-t / 0.012) * 0.25
    click = rng.standard_normal(len(t)) * np.exp(-t / 0.0035) * 0.5
    return roomy(body + wood + click, wet)


def _kick() -> np.ndarray:
    t = t_(0.45)
    f = 44 + 120 * np.exp(-t / 0.022)
    return np.tanh((np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.17) + rng.standard_normal(len(t)) * np.exp(-t / 0.002) * 0.3) * 1.6)


def _snare() -> np.ndarray:
    t = t_(0.4)
    crack = filt(rng.standard_normal(len(t)), "high", 1500) * np.exp(-t / 0.085)
    shell = (np.sin(2 * np.pi * 186 * t) + 0.6 * np.sin(2 * np.pi * 331 * t)) * np.exp(-t / 0.06)
    hit, wood = roomy(np.tanh(crack * 0.9 + shell * 0.9), 1.4), knock(0.9, 0.3) * 0.5      # the knock is in the snare
    n = min(len(hit), len(wood))
    return hit[:n] + wood[:n]


def _hat(length: float) -> np.ndarray:
    t = t_(0.3)
    return filt(rng.standard_normal(len(t)), "high", 7000, 3) * np.exp(-t / length)


def _crash() -> np.ndarray:
    t = t_(2.6)
    return filt(rng.standard_normal(len(t)), "high", 3500, 2) * (np.exp(-t / 0.7) + 0.3 * np.exp(-t / 0.05))


KICK, SNARE, HAT, OPEN, CRASH = _kick(), _snare(), _hat(0.03), _hat(0.12), _crash()


def drums(bar: int, kicks, hats: str = "8", vol: float = 1.0, crash: bool = False) -> None:
    at = bar * BAR
    for k in kicks:
        put("drums", KICK, at + k * BEAT, 0.95 * vol)
    for b in (1, 3):
        put("drums", SNARE, at + b * BEAT, 0.62 * vol)
    step = {"8": 0.5, "16": 0.25}[hats]
    for i in range(int(4 / step)):
        put("drums", HAT, at + i * step * BEAT, (0.13 if i % int(1 / step) == 0 else 0.08) * vol, 0.3)
    if crash:
        put("drums", CRASH, at, 0.28 * vol, -0.2)


def tone(freq: float, dur: float, decay: float, harmonics=(1.0,)) -> np.ndarray:
    t = t_(dur)
    return sum(a * np.sin(2 * np.pi * freq * (k + 1) * t) for k, a in enumerate(harmonics)) * np.exp(-t / decay) * np.minimum(1.0, t / 0.004)


def swell(dur: float, power: float = 2.5) -> np.ndarray:
    t = t_(dur)
    return filt(rng.standard_normal(len(t)), "high", 2500) * (t / dur) ** power


# ---- the riff (two bars). Chords are choked short; the C is pushed a sixteenth early and left to ring.
def riff(bar: int, end_lick: bool, vol: float = 1.0) -> None:
    for b in (bar, bar + 1):
        at = b * BAR
        power("A2", at, 0.26, vol=vol)
        power("A2", at + 2 * S16, 0.26, vol=vol)
        power("C3", at + 5 * S16, 0.72, vol=vol)
        power("G2", at + 10 * S16, 0.3, vol=vol)
        if b == bar or not end_lick:
            note("A2", at + 14 * S16, 0.14, vol=vol)
            note("A2", at + 15 * S16, 0.14, vol=vol)
        else:                                                   # the answer: four notes up, landing on a held D
            for i, n in enumerate(("E3", "G3", "A3", "C4")):
                note(n, at + (12 + i) * S16, 0.15, mute=False, vol=vol)
        drums(b, (0, 0.5, 1.25, 2.5), crash=(b == bar))


# ---- 0 to 5: three knocks and a count-in
for at in (0.625, 1.875, 3.125):
    put("fx", knock(1.0, 0.8), at, 0.95)
    put("fx", knock(0.8, 0.8), at + 0.17, 0.62)
t = t_(4.4)
put("fx", np.sin(2 * np.pi * 55 * t) * (t / 4.4) ** 2, 0.6, 0.2)                    # something is coming
put("gtr", amp(string(hz("A1"), 1.9, 0.9993) * np.linspace(0, 1, int(1.9 * SR)) ** 2, 3.0), 3.1, 0.25)      # amp hum, feeding back
for i in range(4):
    put("drums", OPEN, 3.75 + i * BEAT / 2, 0.16 + 0.05 * i, 0.3)                    # tss, tss, tss, tss

# ---- 5 to 15: the riff, twice
riff(2, True)
riff(4, True)
put("gtr", amp(string(hz("D#2"), 1.2, 0.998) + string(hz("A2"), 1.2, 0.998), 6.0), 7.5, 0.16)     # "Please stop contacting me."

# ---- 15 to 20: the build, then nothing
for i in range(32):                                                                   # sixteenths, climbing
    at = 15.0 + i * S16
    if at >= 19.68:
        break
    n = ("A2", "A2", "A2", "C3", "A2", "A2", "D3", "E3")[i % 8] if i < 16 else ("A2", "C3", "D3", "E3")[i % 4]
    note(n, at, 0.13, vol=0.75 + 0.012 * i)
    if i % 4 == 0:
        put("drums", KICK, at, 0.9)
    if i >= 16 or i % 2 == 0:
        put("drums", SNARE, at, (0.16 + 0.016 * i) * (1.0 if i >= 16 else 0.8))
power("E3", 19.375, 0.3, vol=1.1)
put("fx", swell(4.7, 2.2), 15.0, 0.22)
for i in range(300):                                                                  # a tick for every message the picture sends
    old = 6.9 + 4.9 * (i / 300) ** 0.62
    put("fx", tone(rng.choice([1320, 1568, 1760, 2093, 2349]), 0.05, 0.012), float(np.interp(old, OLD, NEW)), 0.03 + 0.04 * i / 300, rng.uniform(-0.9, 0.9))
for b in BUS.values():                                                                # the dead stop
    b[0][int(19.7 * SR):] = 0.0
    b[1][int(19.7 * SR):] = 0.0

# ---- 20 to 22.5: one knock, alone
put("fx", knock(1.6, 1.8), 20.625, 1.2)
put("fx", tone(49, 1.5, 0.5), 20.625, 0.5)
for i in range(4):                                                                    # the drummer picks it back up
    put("drums", SNARE, 21.875 + i * S16, 0.3 + 0.1 * i)

# ---- 22.5 to 32.5: the big riff. Each chord rings, the low string chugs under it, and the next one arrives early.
for i, root in enumerate(("A2", "F2", "C3", "G2")):
    at = (9 + i) * BAR
    power(root, at, 1.2, vol=1.1)
    for k in range(4):
        note(root, at + (8 + k * 2) * S16, 0.14, vol=0.9)
    power(("F2", "C3", "G2", "A2")[i], at + 15 * S16, 0.15, vol=0.9)                  # the push
    drums(9 + i, (0, 1.5, 2, 2.5, 3.75), crash=True)
put("fx", knock(1.7, 1.6), 22.5, 0.9)                                                 # "claim."
put("fx", swell(0.5, 2.0), 27.0, 0.35)                                                # two claims fly in
put("fx", tone(hz("E6"), 0.9, 0.3, (1, 0.3)) + tone(hz("B6"), 0.9, 0.2), 27.5, 0.13)
for i, n in enumerate(("A5", "C#6", "E6")):                                           # granted
    put("fx", tone(hz(n), 0.8, 0.28, (1, 0.25)), 28.125 + i * 0.06, 0.11, 0.3 - 0.3 * i)
put("fx", tone(hz("G5"), 1.0, 0.35, (1, 0.4)) + tone(hz("D6"), 1.0, 0.3), 31.25, 0.12)   # three channels, one person

# ---- 32.5 to 37.5: four hits
for i, root in enumerate(("A2", "C3", "D3", "E3")):
    at = 32.5 + i * 2 * BEAT
    last = i == 3
    power(root, at, 1.2 if last else 0.5, vol=1.25, third=last)
    put("drums", KICK, at, 1.0), put("drums", SNARE, at, 0.7), put("drums", CRASH, at, 0.32 if last else 0.2)
    put("fx", knock(1.5, 1.4), at, 0.8)
    if not last:
        put("drums", KICK, at + 1.5 * BEAT, 0.7), put("drums", KICK, at + 1.75 * BEAT, 0.8)   # ba-dum, into the next

# ---- 37.5 to 47.5: the groove, for the product on paper
for i, (root, notes) in enumerate((("A2", ("A3", "E4", "A4", "C5")), ("F2", ("F3", "C4", "F4", "A4")),
                                   ("C3", ("C4", "G4", "C5", "E5")), ("G2", ("G3", "D4", "G4", "B4")))):
    at = (15 + i) * BAR
    drums(15 + i, (0, 1.5, 2.5), hats="16", vol=0.85, crash=(i == 0))
    for e in range(8):
        bass(root, at + e * BEAT / 2, 0.28, 0.85)
        for s in range(2):
            n = notes[(e * 2 + s) % 4] if (e * 2 + s) % 8 not in (3, 7) else notes[3]
            put("gtr", amp(string(hz(n), 0.2, 0.975), 2.2), at + (e * 2 + s) * S16, 0.17, 0.7 if (e * 2 + s) % 2 else -0.7)
    power(root, at, 0.2, gain=5.0, vol=0.55)
for old in (25.5, 26.0):                                                              # a status turns to Contacted
    put("fx", tone(hz("G6"), 0.2, 0.05), float(np.interp(old, OLD, NEW)), 0.05, 0.5)
put("fx", tone(2600, 0.03, 0.006), float(np.interp(27.72, OLD, NEW)), 0.16, 0.4)      # the click
put("fx", tone(hz("D#3"), 0.5, 0.2, (1, 0.5)), float(np.interp(27.9, OLD, NEW)), 0.16)   # taken
for k in range(30):                                                                   # an address becomes a fingerprint
    put("fx", tone(rng.uniform(1800, 4200), 0.03, 0.008), 45.5 + k * 1.1 / 30, 0.04, rng.uniform(-0.7, 0.7))

# ---- 47.5 to 55: the riff, with a voice on top, and the roll
riff(19, False, 1.05)
at = 21 * BAR
power("F2", at, 1.1, vol=1.1), power("G2", at + 2 * BEAT, 1.1, vol=1.15)
drums(21, (0, 0.5, 2, 2.5), crash=True)
for i in range(8):
    put("drums", SNARE, at + 3 * BEAT + i * S16 / 2, 0.22 + 0.07 * i)
put("fx", swell(1.2, 2.6), at + 1.3, 0.3)
MELODY = [("E4", 0, 1.5), ("G4", 1.5, 0.5), ("A4", 2, 2), ("C5", 4, 1.5), ("B4", 5.5, 0.5), ("A4", 6, 1), ("G4", 7, 1),
          ("A4", 8, 1.5), ("C5", 9.5, 0.5), ("D5", 10, 1), ("E5", 11, 1)]
for n, b, d in MELODY:
    lead(n, 47.5 + b * BEAT, d * BEAT * 0.96)

# ---- 55 to 60: the last chord
power("A2", 55.0, 4.6, vol=1.3, third=True)
power("A3", 55.0, 4.6, gain=5.0, vol=0.6, third=True)
put("drums", KICK, 55.0, 1.0), put("drums", SNARE, 55.0, 0.75), put("drums", CRASH, 55.0, 0.4)
put("fx", knock(1.9, 2.2), 55.0, 1.1)
put("fx", tone(42, 2.0, 0.7), 55.0, 0.5)
put("drums", KICK, 56.25, 0.9), put("drums", CRASH, 56.25, 0.22)                      # "OneKnock."
lead("E5", 55.0, 1.2, 0.8), lead("A5", 56.25, 2.6, 0.9)
put("fx", knock(1.1, 1.2), 58.75, 0.8), put("fx", knock(0.9, 1.2), 58.92, 0.6)        # knock-knock

# ---- mix and master
LEVEL = {"gtr": 1.0, "bass": 0.8, "drums": 1.0, "fx": 0.9, "lead": 1.0}
mix = np.stack([sum(BUS[k][c][:N] * LEVEL[k] for k in BUS) for c in (0, 1)])
mix = np.tanh(mix * 1.1)
mix /= np.max(np.abs(mix)) / 0.80                 # 2 dB of room, so the AAC encode never clips
ramp = np.ones(N)
ramp[: int(0.005 * SR)] = np.linspace(0, 1, int(0.005 * SR))
ramp[-int(1.2 * SR):] = np.linspace(1, 0, int(1.2 * SR)) ** 1.5
mix *= ramp
out = Path(__file__).resolve().parent / "assets" / "score.wav"
out.parent.mkdir(exist_ok=True)
with wave.open(str(out), "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((mix.T * 32767).astype("<i2").tobytes())
print(f"{out}  {DUR:.0f} s  peak {np.max(np.abs(mix)):.2f}  rms {20 * np.log10(np.sqrt(np.mean(mix ** 2))):.1f} dBFS")
