"""Render film.html to an MP4, or to a sheet of stills for checking.

    python3 video/render.py --sheet 1,4,8,13,18.6,23.6,25,27.5,29.5,31.4,35,40     # video/out/sheet.png
    python3 video/score.py && python3 video/render.py --fps 60 --audio video/assets/score.wav --gain -3.5
    python3 video/render.py --vertical --fps 60 --audio video/assets/score.wav --gain -3.5   # 1080x1920
    python3 video/render.py --page black.html --audio song.m4a --out video/out/oneknock-black.mp4

The page draws any second on request (window.seek), so the film is cut into pieces, each rendered by its own
headless browser straight into its own ffmpeg, then joined and the music laid in. Needs Playwright (with Chromium or
Google Chrome) and ffmpeg. Fonts are the Mac's own (Futura, Avenir Next, SF Mono); nothing is fetched.
"""
from __future__ import annotations

import argparse
import base64
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERTICAL = os.environ.get("ONEKNOCK_VERTICAL") == "1"      # set by --vertical; the worker processes inherit it
PAGE = (HERE / os.environ.get("ONEKNOCK_PAGE", "film.html")).as_uri() + "?render=1" + ("&v=1" if VERTICAL else "")
SIZE = (1080, 1920) if VERTICAL else (1920, 1080)


def _browser(p):
    try:
        return p.chromium.launch()
    except Exception:      # no Playwright Chromium on this machine: use the installed Chrome
        return p.chromium.launch(channel="chrome")


def _open(p):
    b = _browser(p)
    page = b.new_page(viewport={"width": SIZE[0], "height": SIZE[1]}, device_scale_factor=1)
    page.goto(PAGE)
    page.wait_for_function("window.seek && document.fonts.status === 'loaded'")
    return b, page, page.context.new_cdp_session(page)


def _frame(page, cdp, t: float) -> bytes:
    page.evaluate(f"window.seek({t})")
    return base64.b64decode(cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 96})["data"])


def _piece(job) -> int:
    start, end, fps, out, crf = job
    from playwright.sync_api import sync_playwright
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg",
                            "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-pix_fmt", "yuv420p", out],
                           stdin=subprocess.PIPE)
    with sync_playwright() as p:
        b, page, cdp = _open(p)
        for i in range(start, end):
            enc.stdin.write(_frame(page, cdp, i / fps))
        b.close()
    enc.stdin.close()
    if enc.wait():
        raise RuntimeError(f"ffmpeg failed on frames {start}-{end}")
    return end - start


def video(out: Path, fps: int, workers: int, audio: Path | None, crf: int, gain: float = 0.0, audio_start: float = 0.0, fade: float = 0.0) -> None:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b, page, _ = _open(p)
        duration = page.evaluate("window.DURATION")
        b.close()
    total = round(duration * fps)
    step = -(-total // (workers * 3))
    with tempfile.TemporaryDirectory() as tmp:
        jobs = [(s, min(s + step, total), fps, f"{tmp}/piece{n:03d}.mp4", crf) for n, s in enumerate(range(0, total, step))]
        with ProcessPoolExecutor(workers) as pool:
            done = 0
            for n in pool.map(_piece, jobs):
                done += n
                print(f"\r{done}/{total} frames", end="", flush=True)
        Path(tmp, "pieces.txt").write_text("".join(f"file '{j[3]}'\n" for j in jobs))
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", f"{tmp}/pieces.txt"]
        if audio:
            cmd += ["-ss", f"{audio_start:.3f}", "-i", str(audio), "-map", "0:v", "-map", "1:a", "-t", f"{total / fps:.3f}"]
            if audio.suffix.lower() in (".m4a", ".aac", ".mp4") and not gain and not fade:
                cmd += ["-c:a", "copy"]      # a song that is already AAC goes in exactly as it is, not re-encoded
            else:
                af = ([f"volume={gain}dB"] if gain else []) + ([f"afade=t=out:st={total / fps - fade:.3f}:d={fade}"] if fade else [])
                cmd += (["-af", ",".join(af)] if af else []) + ["-c:a", "aac", "-b:a", "320k"]
        subprocess.run([*cmd, "-c:v", "copy", "-movflags", "+faststart", str(out)], check=True)
    print(f"\n{total} frames at {fps} fps -> {out}", "with sound" if audio else "silent")


def sheet(times: list[float], out: Path, cols: int) -> None:
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        b, page, cdp = _open(p)
        for n, t in enumerate(times):
            Path(tmp, f"{n:03d}.jpg").write_bytes(_frame(page, cdp, t))
        b.close()
        rows = -(-len(times) // cols)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "1", "-i", f"{tmp}/%03d.jpg", "-vf",
                        f"scale={360 if VERTICAL else 640}:-1,tile={cols}x{rows}", "-frames:v", "1", str(out)], check=True)
    print(f"{len(times)} stills -> {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--vertical", action="store_true", help="1080x1920, for a phone held upright")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--crf", type=int, default=16)
    ap.add_argument("--audio", type=Path)
    ap.add_argument("--audio-start", type=float, default=0.0, help="seconds into the audio file where the film begins")
    ap.add_argument("--gain", type=float, default=0.0, help="dB added to the audio; score.wav needs -3.5 to stay clear of clipping")
    ap.add_argument("--fade", type=float, default=0.0, help="seconds of fade-out at the very end of the audio; nothing else is touched")
    ap.add_argument("--page", default="film.html", help="which film: film.html or black.html")
    ap.add_argument("--sheet", help="comma-separated seconds: stills in one contact sheet instead of a video")
    ap.add_argument("--cols", type=int, default=3)
    a = ap.parse_args()
    if (a.vertical and not VERTICAL) or os.environ.get("ONEKNOCK_PAGE", "film.html") != a.page:      # start again with the film and layout chosen before anything is forked
        os.environ["ONEKNOCK_PAGE"] = a.page
        if a.vertical:
            os.environ["ONEKNOCK_VERTICAL"] = "1"
        os.execv(sys.executable, [sys.executable, *sys.argv])
    a.out = a.out or HERE / "out" / ("oneknock-launch-vertical.mp4" if VERTICAL else "oneknock-launch.mp4")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    if a.sheet:
        sheet([float(x) for x in a.sheet.split(",")], a.out.with_name("sheet.png") if a.out.suffix == ".mp4" else a.out, a.cols)
    else:
        video(a.out, a.fps, a.workers, a.audio, a.crf, a.gain, a.audio_start, a.fade)


if __name__ == "__main__":
    sys.exit(main())
