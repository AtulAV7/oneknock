"""Record the real product being used, keystroke by keystroke, for launch.html: writes video/assets/motion/.

    python3 video/capture_motion.py

Like capture.py, this runs a throwaway OneKnock server on this machine only, with invented people, and drives the real
dashboard. Here every few keystrokes are photographed, so the film can play the typing, the click and the answer as
they happened: alice claims Asha, bob is refused with only her LinkedIn, alice marks the message sent.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture import Server  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "assets" / "motion"
SIZE, SCALE = (1440, 900), 4 / 3      # photographs come out 1920 x 1200


def main() -> int:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    seqs: dict[str, list[str]] = {"a": [], "b": [], "c": []}
    boxes: dict[str, list[int]] = {}
    with sync_playwright() as p, Server(8797) as s:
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

        # alice claims Asha
        me("alice")
        snap("a")
        for key, sel in (("a.email", "#knock [name=email]"), ("a.linkedin", "#knock [name=linkedin]"), ("a.label", "#knock [name=label]"),
                         ("a.claim", "#knock button.primary"), ("a.card", "#knock"), ("a.list", "#rows")):
            box(key, sel)
        type_in("a", "#knock [name=email]", "asha.rao@example.org", 2)
        type_in("a", "#knock [name=linkedin]", "linkedin.com/in/asha-rao", 3)
        type_in("a", "#knock [name=label]", "Asha Rao", 2)
        page.click("#knock button.primary")
        page.wait_for_selector("#result:not([hidden])")
        page.evaluate("document.activeElement.blur()")
        snap("a")
        box("a.result", "#result")
        page.evaluate("(s) => { const r = [...document.querySelectorAll('#rows tr')].find(r => r.textContent.includes('Asha Rao')); r.id = 'asha'; }", None)
        box("a.row", "#asha")

        # bob has only her LinkedIn
        me("bob")
        page.evaluate("document.querySelector('#result').hidden = true")
        snap("b")
        type_in("b", "#knock [name=linkedin]", "linkedin.com/in/asha-rao", 3)
        page.check("#knock [name=channel][value=linkedin]", force=True)
        snap("b")
        box("b.linkedin", "#knock [name=linkedin]")
        box("b.claim", "#knock button.primary")
        page.click("#knock button.primary")
        page.wait_for_selector("#result:not([hidden])")
        page.evaluate("document.activeElement.blur()")
        snap("b")
        box("b.result", "#result")

        # alice sends it and says so
        me("alice")
        page.evaluate("document.querySelector('#result').hidden = true; document.querySelector('#knock').reset()")
        snap("c")
        row = page.locator("#rows tr", has_text="Asha Rao")
        r = row.get_by_text("Mark sent").bounding_box()
        boxes["c.sent"] = [round(r[k] * SCALE) for k in ("x", "y", "width", "height")]
        r = row.bounding_box()
        boxes["c.row"] = [round(r[k] * SCALE) for k in ("x", "y", "width", "height")]
        row.get_by_text("Mark sent").click()
        page.wait_for_function("() => [...document.querySelectorAll('#rows tr')].some(r => r.textContent.includes('Asha Rao') && !r.textContent.includes('Mark sent'))")
        page.evaluate("document.querySelector('#result').hidden = true")
        snap("c")
        b.close()
    (OUT / "motion.js").write_text("// written by capture_motion.py: the photographs in order, and where things are in them\nwindow.MOTION = "
                                   + json.dumps({"size": [round(SIZE[0] * SCALE), round(SIZE[1] * SCALE)], "seqs": seqs, "boxes": boxes}, indent=1) + ";\n")
    print({k: len(v) for k, v in seqs.items()}, "->", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
