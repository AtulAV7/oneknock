"""Photograph the real product in use, for black.html: writes video/assets/shots/.

    python3 video/capture.py

It starts a throwaway OneKnock server on this machine only, with an empty registry in a temporary folder, fills it with
invented people, and then does what an operator does: alice claims Asha in the dashboard, bob tries the same person and
is refused, alice marks the message sent. Each step is photographed in a wide and a tall window. The same story is
run through the command line and its real output saved as text. Nothing here is drawn or faked; nothing real is used.
Needs Playwright (with Chromium or Google Chrome).
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "assets" / "shots"
PY = sys.executable
SEED = [      # (operator, claim arguments, mark it sent?)
    ("alice", ["--email", "meera.nair@example.org", "--label", "Meera Nair", "--channel", "email"], True),
    ("bob", ["--linkedin", "linkedin.com/in/lena-fischer", "--label", "Lena Fischer", "--channel", "linkedin"], True),
    ("alice", ["--x", "@devkapoor", "--label", "Dev Kapoor", "--channel", "x"], False),
    ("bob", ["--email", "omar.haddad@example.org", "--label", "Omar Haddad", "--channel", "email"], True),
    ("alice", ["--linkedin", "linkedin.com/in/tomas-ruiz", "--label", "Tomas Ruiz", "--channel", "linkedin"], True),
    ("bob", ["--email", "priya.shah@example.org", "--label", "Priya Shah", "--channel", "email"], False),
]
LAYOUTS = {"w": (1440, 900), "t": (720, 1280)}


def cli(port: int, who: str, *args: str) -> tuple[int, str]:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "ONEKNOCK_URL": f"http://127.0.0.1:{port}", "ONEKNOCK_OPERATOR": who}
    env.pop("ONEKNOCK_TOKEN", None)
    r = subprocess.run([PY, "-m", "oneknock.cli", *args], env=env, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


class Server:
    def __init__(self, port: int, seed=None):
        self.port, self.tmp, self.seed = port, tempfile.TemporaryDirectory(), seed or SEED

    def __enter__(self):
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        self.proc = subprocess.Popen([PY, "-m", "oneknock.cli", "serve", "--db", f"{self.tmp.name}/shots.db", "--host", "127.0.0.1",
                                      "--port", str(self.port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        for who, args, sent in self.seed:
            cli(self.port, who, "claim", *args)
            if sent:
                cli(self.port, who, "sent", *args[:2])
        return self

    def __exit__(self, *exc):
        self.proc.terminate()
        self.proc.wait()
        self.tmp.cleanup()


def dashboard(p, key: str, size: tuple[int, int], port: int, boxes: dict) -> None:
    try:
        b = p.chromium.launch()
    except Exception:
        b = p.chromium.launch(channel="chrome")
    page = b.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=2)
    page.goto(f"http://127.0.0.1:{port}/")

    def shot(name: str, *ids: str) -> None:
        page.wait_for_timeout(350)
        page.screenshot(path=str(OUT / f"{key}-{name}.png"))
        for i in ids:      # where each part is in the picture, so the film can move in on it
            r = page.evaluate("(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }", i)
            boxes[f"{key}-{name}{i}"] = [round(v * 2) for v in r]

    def me(who: str) -> None:
        page.fill("#who-input", who)
        page.click("#who button")
        page.wait_for_function("(w) => document.querySelector('#conn').textContent.includes(w) || document.querySelectorAll('#rows tr').length > 0", arg=who)
        page.wait_for_timeout(300)

    me("alice")
    page.evaluate("window.scrollTo(0, 0)")
    shot("1", "#knock", "#rows")
    page.fill("#knock [name=email]", "asha.rao@example.org")
    page.fill("#knock [name=linkedin]", "linkedin.com/in/asha-rao")
    page.fill("#knock [name=label]", "Asha Rao")
    shot("2", "#knock")
    page.click("#knock button.primary")
    page.wait_for_selector("#result:not([hidden])")
    shot("3", "#result")
    me("bob")
    page.fill("#knock [name=linkedin]", "linkedin.com/in/asha-rao")      # bob only has her LinkedIn
    page.check("#knock [name=channel][value=linkedin]", force=True)
    page.click("#knock button.primary")
    page.wait_for_selector("#result:not([hidden])")
    shot("4", "#result")
    me("alice")
    row = page.locator("#rows tr", has_text="Asha Rao")
    row.scroll_into_view_if_needed()
    row.get_by_text("Mark sent").click()
    page.wait_for_function("() => [...document.querySelectorAll('#rows tr')].some(r => r.textContent.includes('Asha Rao') && !r.textContent.includes('Mark sent'))")
    page.evaluate("document.querySelector('#result').hidden = true")
    row = page.locator("#rows tr", has_text="Asha Rao")
    row.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    page.screenshot(path=str(OUT / f"{key}-5.png"))
    r = row.bounding_box()
    boxes[f"{key}-5row"] = [round(r[k] * 2) for k in ("x", "y", "width", "height")]
    b.close()


def terminal(port: int) -> list[dict]:
    """The same story at the command line, with a second person: the real commands and exactly what they print."""
    steps = [("alice", ["check", "--email", "ravi.menon@example.org"]),
             ("alice", ["claim", "--email", "ravi.menon@example.org", "--linkedin", "linkedin.com/in/ravi-menon", "--channel", "email", "--label", "Ravi Menon"]),
             ("bob", ["claim", "--linkedin", "linkedin.com/in/ravi-menon", "--channel", "linkedin"]),
             ("alice", ["sent", "--email", "ravi.menon@example.org"]),
             ("bob", ["check", "--linkedin", "linkedin.com/in/ravi-menon"])]
    out = []
    for who, args in steps:
        code, text = cli(port, who, *args)
        out.append({"who": who, "cmd": "oneknock " + " ".join(a if " " not in a else f'"{a}"' for a in args), "exit": code, "out": text})
    return out


def main() -> int:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    boxes: dict = {}
    with sync_playwright() as p:
        for n, (key, size) in enumerate(LAYOUTS.items()):
            with Server(8793 + n) as s:
                dashboard(p, key, size, s.port, boxes)
                if key == "w":
                    term = terminal(s.port)
    (OUT / "shots.js").write_text("// written by capture.py: where things are in each photograph, and what the command line printed\nwindow.SHOTS = "
                                  + json.dumps({"boxes": boxes, "terminal": term}, indent=1) + ";\n")
    for t in term:
        print(f"[{t['who']}] $ {t['cmd']}  (exit {t['exit']})\n{t['out']}\n")
    print(f"photographs and shots.js -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
