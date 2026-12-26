"""Record the real product being used, keystroke by keystroke, for launch.html: writes video/assets/motion/.

    python3 video/capture_motion.py

Like capture.py, this runs a throwaway OneKnock server on this machine only, with invented people, and drives the real
dashboard. Here every few keystrokes are photographed, so the film can play the typing, the click and the answer as
they happened: Daniel claims Josh, bob is refused with only his LinkedIn, Daniel marks the message sent. An agent then
tries the same person at the command line, and what it is told is kept as text.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture import SEED, Server, cli  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "assets" / "motion"
SIZE, SCALE = (1440, 900), 4 / 3      # photographs come out 1920 x 1200
ME, OTHER = "daniel", "bob"      # the two operators; the film's Daniel is the first
PERSON = {"email": "josh.hale@example.org", "linkedin": "linkedin.com/in/josh-hale", "label": "Josh Hale"}      # invented


def main() -> int:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    seqs: dict[str, list[str]] = {"a": [], "b": [], "c": []}
    boxes: dict[str, list[int]] = {}
    seed = [(ME if who == "alice" else who, args, sent) for who, args, sent in SEED]      # the people already in the registry
    with sync_playwright() as p, Server(8797, seed) as s:
        try:
            b = p.chromium.launch()
        except Exception:
            b = p.chromium.launch(channel="chrome")
        page = b.new_page(viewport={"width": SIZE[0], "height": SIZE[1]}, device_scale_factor=SCALE)
        page.goto(f"http://127.0.0.1:{s.port}/")

        def snap(seq: str) -> None:
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(120)
            name = f"{seq}{len(seqs[seq]):03d}.jpg"
            page.screenshot(path=str(OUT / name), type="jpeg", quality=92)
            seqs[seq].append(name)

        def box(key: str, sel: str) -> None:
            r = page.evaluate("(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }", sel)
            boxes[key] = [round(v * SCALE) for v in r]

        def me(who: str) -> None:
            page.fill("#who-input", who)
            page.click("#who button")
            page.wait_for_function("(w) => document.querySelector('#conn').textContent.includes(w)", arg=who)
            page.wait_for_timeout(300)

        def type_in(seq: str, sel: str, text: str, step: int) -> None:
            page.click(sel)
            for i in range(0, len(text), step):
                page.keyboard.type(text[i:i + step])
                snap(seq)

        # Daniel claims Josh
        me(ME)
        snap("a")
        for key, sel in (("a.email", "#knock [name=email]"), ("a.linkedin", "#knock [name=linkedin]"), ("a.label", "#knock [name=label]"),
                         ("a.claim", "#knock button.primary"), ("a.card", "#knock"), ("a.list", "#rows")):
            box(key, sel)
        type_in("a", "#knock [name=email]", PERSON["email"], 2)
        type_in("a", "#knock [name=linkedin]", PERSON["linkedin"], 3)
        type_in("a", "#knock [name=label]", PERSON["label"], 2)
        page.click("#knock button.primary")
        page.wait_for_selector("#result:not([hidden])")
        page.evaluate("document.activeElement.blur()")
        snap("a")
        box("a.result", "#result")
        page.evaluate("(n) => { const r = [...document.querySelectorAll('#rows tr')].find(r => r.textContent.includes(n)); r.id = 'person'; }", PERSON["label"])
        box("a.row", "#person")

        # bob has only his LinkedIn
        me(OTHER)
        page.evaluate("document.querySelector('#result').hidden = true")
        snap("b")
        type_in("b", "#knock [name=linkedin]", PERSON["linkedin"], 3)
        page.check("#knock [name=channel][value=linkedin]", force=True)
        snap("b")
        box("b.linkedin", "#knock [name=linkedin]")
        box("b.claim", "#knock button.primary")
        page.click("#knock button.primary")
        page.wait_for_selector("#result:not([hidden])")
        page.evaluate("document.activeElement.blur()")
        snap("b")
        box("b.result", "#result")

        # an agent tries him too, at the command line: the real command and exactly what it prints
        args = ["claim", "--linkedin", PERSON["linkedin"], "--channel", "linkedin"]
        code, text = cli(s.port, "agent-7", *args)
        terminal = [{"who": "agent-7", "cmd": "oneknock " + " ".join(args), "exit": code, "out": text}]

        # Daniel sends it and says so
        me(ME)
        page.evaluate("document.querySelector('#result').hidden = true; document.querySelector('#knock').reset()")
        snap("c")
        row = page.locator("#rows tr", has_text=PERSON["label"])
        r = row.get_by_text("Mark sent").bounding_box()
        boxes["c.sent"] = [round(r[k] * SCALE) for k in ("x", "y", "width", "height")]
        r = row.bounding_box()
        boxes["c.row"] = [round(r[k] * SCALE) for k in ("x", "y", "width", "height")]
        row.get_by_text("Mark sent").click()
        page.wait_for_function("(n) => [...document.querySelectorAll('#rows tr')].some(r => r.textContent.includes(n) && !r.textContent.includes('Mark sent'))", arg=PERSON["label"])
        page.evaluate("document.querySelector('#result').hidden = true")
        snap("c")
        b.close()
    (OUT / "motion.js").write_text("// written by capture_motion.py: the photographs in order, and where things are in them\nwindow.MOTION = "
                                   + json.dumps({"size": [round(SIZE[0] * SCALE), round(SIZE[1] * SCALE)], "seqs": seqs, "boxes": boxes, "terminal": terminal}, indent=1) + ";\n")
    print({k: len(v) for k, v in seqs.items()}, "->", OUT)
    print(f"$ {terminal[0]['cmd']}  (exit {terminal[0]['exit']})\n{terminal[0]['out']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
