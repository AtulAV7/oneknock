# The launch film

60 seconds, 60 fps, with its own music, in two shapes: 1920×1080, and 1080×1920 for a phone held upright (Shorts,
Reels). The whole film is one web page (`film.html`) that can draw any second on request, and `render.py` turns it
into an MP4. The music is composed by `score.py` from nothing: no samples, nothing licensed.

**The music is original.** The brief was the feel of a hard-rock anthem over a tech film: a swaggering stop-start
guitar riff, big drums, room to breathe. A commercial recording can't be used in a launch video without a licence,
so `score.py` writes a new track in that spirit, at 96 bpm, with its own riff (A5, A5, a pushed C5, a G5 stab) and
the product's own sound, a knock on a door, doubling the snare. It borrows no melody or riff from any existing song.
An earlier 42-second cut with an electronic score is in the git history (`68e3317`).

```bash
python3 video/score.py                                                  # writes video/assets/score.wav
python3 video/render.py --fps 60 --audio video/assets/score.wav         # writes video/out/oneknock-launch.mp4
python3 video/render.py --vertical --fps 60 --audio video/assets/score.wav   # 1080x1920: oneknock-launch-vertical.mp4
python3 video/render.py --sheet 1.2,4.8,9,14.6,18.9,23.8,25.2,27.3,31.8,36,38.6,41    # stills, for checking
```

`render.py` needs a Python with Playwright (and Chromium or Google Chrome) and ffmpeg; `score.py` needs numpy.
Fonts are the Mac's own (Futura, Avenir Next, SF Mono), so nothing is fetched. Open `film.html` in a browser and
click to watch it with sound; `film.html?still=18.9` shows one frame, and `?v=1` is the upright layout. `video/out/` and the WAV are not in git.

## The story, bar by bar

A beat is 0.625 s and a bar 2.5 s. Every cut, word and hit below lands on one.

| Seconds | Music | On screen |
|---|---|---|
| 0 to 5 | Three knocks, alone; a four-click count-in | A founder's inbox: an email from Alice, a LinkedIn note from Bob, an X message from an agent, all "Hi Asha, loved your work on…" |
| 5 to 8.75 | The riff comes in | **Three knocks. One door.** She answers: "Please stop contacting me." |
| 8.75 to 20 | The riff, then a chugging build to a dead stop | She is one of 420 people. **Two laptops. Three channels. A dozen agents. Zero coordination.** A "contacted twice" counter climbs. **Nobody knows who's been knocked on.** |
| 20 to 22.5 | One knock in silence | The mark. **Before you reach out,** |
| 22.5 to 32.5 | The big riff: A, F, C, G | **claim.** Alice's terminal and Bob's Claude session claim the same person at the same instant: **GRANTED**, **TAKEN**. Email, LinkedIn and X fold into **one person**. |
| 32.5 to 37.5 | Four stop-time hits, rising | **40 threads. 24 clients. 12 processes. 1 grant.** One word per hit. |
| 37.5 to 47.5 | A lighter groove | On paper, the product: **See what's taken. Review possible matches. Built for agents. Fingerprints, not a lead list.** |
| 47.5 to 55 | The riff with a lead line; a roll | The same 420 people, each reached once. **Record the send. Keep the team in sync.** |
| 55 to 60 | One chord left to ring; knock-knock | **OneKnock. One person, one knock.** For teams and their AI agents. |

The scenes keep their own clock; `warp()` in `film.html` stretches it onto the music (the same table is in
`score.py`), and `fx()` adds what happens on the beat: a punch of zoom on every kick, a flash and a shake on the
hits the band lands together, a red glow at the edges on two and four, and sparks on the four biggest moments.

## What the film claims, and what it doesn't

- The claim race is real: the terminal command, the tool call, GRANTED, TAKEN and "alice holds this person" are
  what the product prints. "40 threads, 24 clients, 12 processes, 1 grant" are the races in `tests/`.
- The dashboard, the possible-match card and the fingerprint are redrawn for the film from the real screens, with
  invented people on `example.org`.
- The field of 420 people is an illustration. The film does not say duplicates become impossible: the last scene
  counts people "knocked on once", which is what happens when everyone claims first.
- Nothing in it says OneKnock is deployed or in use by anyone.

## The black cut (`black.html`)

A second film, built from scratch for a song the team supplies. It shares nothing with `film.html`: a black screen,
white condensed type (DIN Condensed), one yellow accent, and one word per chord.

Nothing in it is timed in seconds. Every cut sits on a beat, and the beats are read from the song:

    python3 video/beatmap.py path/to/song.m4a            # writes video/beats.js: tempo, every beat, every strike
    python3 video/render.py --page black.html --audio path/to/song.m4a --out video/out/oneknock-black.mp4
    python3 video/render.py --page black.html --vertical --audio path/to/song.m4a --out video/out/oneknock-black-vertical.mp4

`beatmap.py` only reads the song. `render.py` lays an AAC file (`.m4a`) in exactly as it is, with no re-encode and no
change of level; `--fade 1.2` adds a fade-out over the last 1.2 seconds, which is the one edit a 60-second cut of a
longer song needs, and costs a re-encode at 320 kbps. Put the song at `video/assets/song.m4a` and the page plays
with it in a browser. Without `beats.js` the film runs on a steady 92 bpm grid, which is a guess and is only good for
looking at the picture. The song and `beats.js` stay out of git. Clearing the rights to publish a film with a
commercial recording is the team's job, and platforms mute or remove uploads that have not cleared them.

The words land where the band does: beats 1, 2 and 4 of a bar, and the flashes and shake follow the recording's own
strikes. Scenes 1 to 4 run under the riff, 5 to 8 under the verse, 9 on the chorus, 10 is the name.

The film is ten two-bar scenes after an eight-click count: eight messages to one inbox; KNOCK. KNOCK. KNOCK.; a
corridor of doors; one door and CLAIM.; two laptops racing (GRANTED, TAKEN); 76 requests and 1 grant; three aliases,
one record; the agents asking first; CLI, dashboard, MCP; ONE PERSON. ONE KNOCK.; the name. It claims only what the
tests show, as `film.html` does.

### How the black cut is fitted to the song

- **Beats from the recording.** `beatmap.py` tracks beats with a dynamic-programming tracker, so each beat sits on a
  strike the band actually plays. A fixed tempo is not enough: in the song this was built for, the band goes from
  about 91 to 95 bpm in the chorus, and a steady grid ends up 185 ms late there.
- **One frame of lead.** The picture runs one frame ahead of the sound, which reads as exactly on the beat.
- **Two drivers.** The strikes are the sharp trigger (flash, shake, colour split). The bass level is the smooth one
  (a slight breathing of the whole frame, and a ring behind the type once the singing starts).
- **Cuts inside moves.** Scenes change every two bars. Each change is a camera move that is fastest at the cut, a push
  through the frame or a whip sideways, drawn with motion blur, so the cut is hidden in the move.
- **Impact frames.** Two black frames come before the biggest hits, and the frame flips to negative for an instant
  on the first chord, the first sung line and the chorus.
- **The guitar's answers.** Where the guitar plays alone, the picture steps on each note: the corridor lurches
  forward note by note, and the chorus recap shows one word per note.

### The product on screen

The verse of the black cut shows the product itself, not a drawing of it. `python3 video/capture.py` starts a
throwaway server on this machine with an empty registry and invented people, then does what an operator does: alice
claims Asha in the dashboard (GRANTED), bob tries her with only her LinkedIn (TAKEN), alice marks the message sent.
Each step is photographed in a wide and a tall window, and the same story is run at the command line with its real
output saved. `black.html` moves a camera over those photographs and prints that output. Run `capture.py` before
rendering; the photographs are built, not stored.

Scenes now: the count; KNOCK. KNOCK. KNOCK.; the corridor of doors; one door and CLAIM.; 76 requests and 1 grant;
then four product scenes (alice granted, bob taken, the terminal, marked sent); ONE PERSON. ONE KNOCK.; a recap of one
word per note; the name.

## The launch film (`launch.html`), assembled in DaVinci Resolve

A third film, again from scratch, to the same supplied song and the same beat map. It is HTML laid out in three
dimensions on a warm black: a phone filling with messages, then the real product in floating windows, with
sentence-case type that rises into focus on the band's hits. It says what OneKnock is in the first ten seconds
(the count-in: "Your team just messaged Josh. All of them.") and shows the product working for most of its length.
Two people stand at the edge of the frame and live through it: Josh, whom the whole team is writing to, and Daniel,
who is on the team (see "The two people in it" below).

    python3 video/capture_motion.py                        # the real dashboard, photographed keystroke by keystroke, and what the agent's command prints
    python3 video/beatmap.py video/assets/song.m4a         # the song's beats
    python3 video/render.py --page launch.html --crf 14 --out video/out/launch-master.mp4          # silent picture
    python3 video/render.py --page launch.html --vertical --crf 14 --out video/out/launch-master-vertical.mp4
    python3 video/make_resolve.py                          # writes the Resolve build script into Resolve's Scripts menu

Then, in DaVinci Resolve: Workspace > Scripts > OneKnock Build. The script makes a project, lays the picture on a
60 fps timeline cut at every scene change (each on a beat), puts the song under it, adds a marker per scene and renders
to `video/out/oneknock-resolve-wide.mp4` (and `-vertical`). It reports to `video/resolve/build.log`. The free version
of Resolve does not accept scripts from outside the app, which is why this step is a menu click.

Scenes: the count (eight messages on Josh's phone); One person. Eight knocks. Zero coordination., and what it costs
("So Josh stops answering anyone."); the name and the registry ("One list your whole team checks first."); Daniel
checks for Josh, typed and clicked for real (Granted); Bob finds the same Josh on LinkedIn (Taken); an agent's claim
is refused and the script stops; 76 claims at once, 1 grant; Daniel sends one message, marked sent, and Josh answers;
email, LinkedIn or X, it is the same Josh; One person. One knock.; a recap cut on every note; the name.

Without Resolve, the same film is finished with ffmpeg: the silent master and the song go into one file.

    ffmpeg -t 60 -i video/assets/song.m4a -af afade=t=out:st=58.8:d=1.2 -c:a pcm_s24le video/resolve/song-60s.wav
    ffmpeg -i video/out/launch-master.mp4 -i video/resolve/song-60s.wav -map 0:v -map 1:a -c:v libx264 -crf 19 -c:a aac -b:a 320k video/out/oneknock-launch-final.mp4

How the Resolve build really runs: the free version's Lua has no `io` library and no `dofile`, so the menu script
(`make_resolve.py`, `build.template.lua`) fails silently there; it is kept for the Studio version. On the free
version the film is built by typing the lines in `video/resolve/console.lua` into Workspace > Console. That was done on
23 Dec 2026: Resolve cut the picture into 12 clips on the beats, laid the song under it, marked the scenes and rendered
both shapes. Its renders match the picture masters frame for frame (PSNR above 47 dB on every frame), so no cut drifted.
In Resolve, clip `endFrame` is exclusive: a clip from 0 to 99 lasts 99 frames.

The launch film was revised the same day: nothing zooms on the beat any more. Where the guitar answers in the
registry scene, a highlight tours the dashboard, one stop per note, with a label for each ("Who is claimed.",
"Who said stop.", "Claim here, before you write." and so on); on the big hits a band of light crosses the window.
Both shapes were rebuilt in Resolve as "OneKnock wide v2" and "OneKnock vertical v2" and again match their masters
frame for frame.

### The two people in it

The film was revised again on 23 Dec 2026 to put two people in it. Josh is the person the whole team is writing to
(the contact used to be an invented Asha Rao; the registry in the photographs now holds an invented Josh Hale);
Daniel is the teammate who checks first (the operator who used to be alice). `cast.js` draws and poses them in code
and loads nothing: a figure is a flat set of numbers (where it stands, where each wrist is, how far the eyes are
open and so on), and any two sets can be blended, which is all the animation is. `launch.html` holds the script:
where each of them stands in each scene, in both shapes, and what they do on which beat.

What they live through: every message that lands on the big phone lands on the one in Josh's hand; at "Eight knocks"
he flinches eight times; Daniel comes up with his laptop, sends his own message into the pile and watches everyone
else's land after it, and Josh pulls his headphones on. When the registry arrives Daniel looks it over, types the
claim and gets it; from then on Josh carries a label, "held by daniel", and bob's knock stops at it. The one message
that goes out is the one Josh hears: the headphones come down, he reads it and he answers. On "One knock." their
fists meet.

They stand in the margins beside the windows in the wide cut and under the window in the tall one. A few things moved
to make room: the words sit higher in the type scenes, the window is shorter in the tall cut and the terminal
narrower in the wide one, and the blurred second window in the "Taken" scene is gone, because Daniel stands where it
was.

The tall cut keeps everything that matters above y = 1500 (`SAFE` in `launch.html`). The apps that shape is made for
lay their own captions and buttons over roughly the bottom fifth of the frame (guides put it at 300 to 420 pixels of
1920), so both faces, the phone in Josh's hand, the label he carries and the fists that meet are all above that line,
and only coats and a laptop lid are under it. To fit, the window is 770 high, the count scene puts the phone and Josh
side by side with the words under them, and the closing name sits higher. `capture_motion.py` now also saves what an agent's refused claim prints, so the film needs only its
photographs. The cut before this one is kept as the git tag `film-v2`.

Both shapes were built in Resolve a third time, as "OneKnock wide v3" and "OneKnock vertical v3", from
`launch3-master.mp4` and `launch3-master-vertical.mp4` (the lines are at the end of `resolve/console.lua`), and each
render again matches its master frame for frame (PSNR above 46 dB on every frame of both). The tall cut was then
re-laid above the caption line and built once more, as "OneKnock vertical v3 safe" from
`launch3-master-vertical-safe.mp4`; the tag `film-v3` is the cut before that.

One thing learnt on the way: with Resolve open, the vertical render stopped twice and waited for ever. Each time a
piece had drawn all its frames and then hung closing its browser, before its file was finished. `render.py` now runs
every piece in a process of its own, takes the piece as soon as its file is written, gives the process a few seconds
to close and then stops it, and draws a piece again if it reports nothing in five minutes.

### Said in plain words

Someone seeing the film for the first time was not being told what OneKnock is, only shown it. The fourth cut
(23 Dec 2026) keeps the big lines and rewrites the small ones so that each scene says what is happening to Josh and
Daniel:

| Scene | Was | Now |
| --- | --- | --- |
| Josh's label | Josh | Josh · you want to reach him |
| The problem | (nothing under "Nobody checks first.") | So Josh stops answering anyone. |
| The registry | One shared registry. / Check it before you reach out. | One list your whole team checks first. (up for the whole tour) |
| The claim | Before you reach out, claim. / The first one in holds the door. | Daniel checks for Josh first. / Nobody has Josh yet. He is Daniel's to contact. |
| The refusal | Bob only has his LinkedIn. / Another channel. The same person. | Bob finds Josh on LinkedIn. / Same Josh. Daniel has him. Bob sends nothing. |
| The agent | Your agents ask first. / A refused claim stops the script. Nothing is sent. | AI agents check first. / Told no, the agent stops. Nothing is sent. |
| The proof | 40 threads. 24 clients. 12 processes. / In every run we tested. | 40 try at once. 24 more. 12 more. / In every test we ran, only one got Josh. |
| The message | Send it. Then say so. / On the record. / The whole team sees it. So does every agent. | Daniel sends one message. / Josh answers. / On the record: the whole team sees it, and every agent. |
| One person | However you find him, / One record. One owner. / A matching name alone never merges. It goes to review. | Email, LinkedIn or X? / It's the same Josh. / Only the name matches? Then a person decides. |
| The close | Claim before you reach out. | The list your team checks before messaging anyone. |

The window chips say whose screen it is ("daniel's screen", "bob's screen · same team"), and Josh's answer now
travels back to Daniel so that it lands on the words "Josh answers." The cut before this one is the tag
`film-v3-safe`.

Both shapes were built in Resolve as "OneKnock wide v4" and "OneKnock vertical v4" from `launch4-master.mp4` and
`launch4-master-vertical.mp4`, and each render matches its master frame for frame (PSNR above 46 dB on every frame of
both). A pair finished with ffmpeg (`oneknock-launch-v4-wide.mp4`, `-vertical.mp4`) was made first, for review.

Three warnings for whoever drives Resolve's Console with scripted keystrokes, each learnt the hard way on 23 Dec 2026:

- Check that the Console window is open and Resolve is in front before every line, and stop if not. A line typed after
  the Console had been closed went to Resolve's main window as shortcuts. Checked from the Console afterwards, the
  timeline it landed on still had its 12 clips, its song and its 12 markers, with nothing disabled; only its zoom
  and the render range setting had changed.
- Send every key with no modifier, and never fake a Command-A to clear the input line. A synthetic Command-A left
  Command held for about ten seconds, so the next line arrived as Command shortcuts; one of them pasted the clipboard
  into the Console, where it only raised a syntax error.
- Ask for the machine first. Opening Resolve pulls whoever is at the keyboard out of what they were doing, and
  anything they type or click meanwhile lands in the wrong place.

`resolve/type_line.py` types one line into the Console with the first two of those checks built in: it looks before
the click, between every 90 characters and before Return, and stops if Resolve is not in front, the Console is not
open or a modifier key is down. `resolve/menu_click.py` opens the Console from the Workspace menu. They are the two
scripts as they stood at the end of the fourth build, with both mistakes above already corrected, and were moved into
the repository afterwards. Since the move only `--check`, which looks and types nothing, has been run. Both need
macOS, a Python that has the Quartz module (pyobjc) and Accessibility permission for the program that runs them.

    python3 video/resolve/menu_click.py Workspace Console                   # open the Console
    python3 video/resolve/type_line.py --check                              # could a line be typed now? types nothing
    python3 video/resolve/type_line.py 'print(resolve:GetVersionString())'  # then one line of console.lua at a time

### Sending and posting it

`posting.md` has what goes under the tall cut on Instagram Reels (a caption) and on YouTube Shorts (a title and a
description). Nothing has been posted.

Resolve's renders are about 200 MB each, and the copies of them kept in `video/out/` about 25 MB. The tool used to
attach the film to a chat on 24 Dec 2026 took no file over 10 MB, so a copy of 9.8 MB was made of each shape from
Resolve's render, in two passes at a fixed bitrate with the sound copied untouched:

    ffmpeg -y -i IN.mp4 -map 0:v:0 -an -c:v libx264 -preset veryslow -tune animation -b:v 960k -pass 1 -passlogfile pass -pix_fmt yuv420p -f mp4 /dev/null
    ffmpeg -y -i IN.mp4 -map 0:v:0 -map 0:a:0 -c:v libx264 -preset veryslow -tune animation -b:v 960k -pass 2 -passlogfile pass -pix_fmt yuv420p -c:a copy -movflags +faststart OUT.mp4

Measured frame by frame against Resolve's render, the small copies average 42.1 dB (wide) and 42.7 dB (tall), with a
lowest frame of 36.2 and 37.5 dB, where the 25 MB copies average about 47 dB with a lowest frame of about 42: softer
where the picture moves fast. They are for passing round, not for posting.
