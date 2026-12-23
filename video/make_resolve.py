"""Write the DaVinci Resolve build script for launch.html: resolve/OneKnock Build.lua, also copied into Resolve's Scripts menu.

    python3 video/make_resolve.py

The free version of Resolve only runs scripts from its own menu, so the film is assembled there with one click:
Workspace > Scripts > OneKnock Build. The script makes a project, lays the picture on the timeline cut at every scene
change (each cut on a beat of the song), puts the song under it, marks the scenes and renders. It writes what it did
to resolve/build.log.
"""
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
FPS = 60
NAMES = ["The count: eight messages", "One person. Eight knocks.", "OneKnock: the registry", "Daniel claims: Granted", "bob is refused: Taken",
         "An agent asks first", "76 claims, 1 grant", "Marked sent: on the record", "One record, one owner", "One person. One knock.", "Recap", "The name"]


def main() -> None:
    beats = json.loads(re.search(r"window.BEATMAP = (.*);", (HERE / "beats.js").read_text()).group(1))["beats"]
    cuts = [0] + [round(beats[b] * FPS) for b in (0, 8, 16, 24, 32, 40, 48, 56, 64, 72, 76)] + [60 * FPS]
    scenes = ",\n".join(f'  {{ from = {a}, to = {b}, name = "{n}" }}' for a, b, n in zip(cuts, cuts[1:], NAMES))
    lua = (HERE / "resolve" / "build.template.lua").read_text().replace("--SCENES--", scenes).replace("--OUT--", str(OUT)).replace("--DIR--", str(HERE / "resolve"))
    target = HERE / "resolve" / "OneKnock Build.lua"
    target.write_text(lua)
    menu = Path.home() / "Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility"
    menu.mkdir(parents=True, exist_ok=True)
    shutil.copy(target, menu / target.name)
    print(f"{len(NAMES)} scenes, cuts at frames {cuts}\n-> {target}\n-> {menu / target.name}")


if __name__ == "__main__":
    main()
