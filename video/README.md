# The launch film

42 seconds, 60 fps, with its own music, in two shapes: 1920×1080, and 1080×1920 for a phone held upright
(Shorts, Reels). The upright cut is the same film and the same music with every scene laid out again: headlines
stacked, the two claimers above and below the registry, the product under its headline. The whole film is one web page (`film.html`) that can draw any
second on request, and `render.py` turns it into an MP4. The music is composed by `score.py` from nothing: no
samples, nothing licensed.

```bash
python3 video/score.py                                                  # writes video/assets/score.wav
python3 video/render.py --fps 60 --audio video/assets/score.wav         # writes video/out/oneknock-launch.mp4
python3 video/render.py --vertical --fps 60 --audio video/assets/score.wav   # 1080x1920: oneknock-launch-vertical.mp4
python3 video/render.py --sheet 1.2,4.8,9,14.6,18.9,23.8,25.2,27.3,31.8,36,38.6,41    # stills, for checking
```

`render.py` needs a Python with Playwright (and Chromium or Google Chrome) and ffmpeg; `score.py` needs numpy.
Fonts are the Mac's own (Futura, Avenir Next, SF Mono), so nothing is fetched. Open `film.html` in a browser and
click to watch it with sound; `film.html?still=18.9` shows one frame, and `?v=1` is the upright layout. `video/out/` and the WAV are not in git.

## The story

It keeps the storyline of the first Canva cut ("Two people. One prospect." … "One person, one knock.") and shows
the product where that cut had placeholders. One sound runs through it: a knock on a door.

| Seconds | On screen |
|---|---|
| 0 to 6 | A founder's inbox. Three knocks: an email from Alice, a LinkedIn note from Bob, an X message from an agent, all "Hi Asha, loved your work on…". **Three knocks. One door.** She answers: "Please stop contacting me." |
| 6 to 12 | Pull back: she is one of 420 people. Two laptops, three channels, a dozen agents fire at will, and a counter of people contacted twice climbs. **Nobody knows who's been knocked on.** Cut to black and silence. |
| 12 to 16 | One knock. The mark appears. **Before you reach out, claim.** |
| 16 to 24 | Alice's terminal and Bob's Claude session claim the same person at the same instant. One is **GRANTED**, the other **TAKEN**. Email, LinkedIn and X fold into **one person**. Then what the test suite races: 40 threads, 24 clients, 12 processes, **1 grant**. |
| 24 to 32 | On paper, the dashboard: **See what's taken.** A possible match is put to a person: **Review possible matches.** Claude's tools: **Built for agents.** An address turns into a hash: **Fingerprints, not a lead list.** |
| 32 to 37.5 | The same 420 people, each reached once, in a calm sweep. **Record the send. Keep the team in sync.** |
| 37.5 to 42 | The last knock. **OneKnock. One person, one knock.** For teams and their AI agents. |

## What the film claims, and what it doesn't

- The claim race is real: the terminal command, the tool call, GRANTED, TAKEN and "alice holds this person" are
  what the product prints. "40 threads, 24 clients, 12 processes, 1 grant" are the races in `tests/`.
- The dashboard, the possible-match card and the fingerprint are redrawn for the film from the real screens, with
  invented people on `example.org`.
- The field of 420 people is an illustration. The film does not say duplicates become impossible: the last scene
  counts people "knocked on once", which is what happens when everyone claims first.
- Nothing in it says OneKnock is deployed or in use by anyone.
