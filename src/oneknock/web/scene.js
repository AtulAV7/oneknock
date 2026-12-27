// scene.js: the evening street behind the dashboard. It decides nothing and app.js knows nothing of it: it watches what
// app.js writes on the page, and has the doors show the same. An answer is a door that opens, or one that doesn't.
"use strict";
(() => {
  const $ = (id) => document.getElementById(id), root = document.documentElement, calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const TAN = 0.30, CELL = 1.64, FLOOR = 3.34, LOW = 0.34, OVER = 0.42, DEEP = ["pillar", "bottle", "prussian", "plum", "oxblood", "teal", "aubergine"];
  let d = null, s = null, shown = "", opening = 0;

  // ---- the door the form is on: its picture is laid exactly under the page's own box for it
  function fit() {
    const leaf = $("leaf"), way = $("doorway"), wall = $("wall"), style = root.style, wide = getComputedStyle(way).position === "sticky";
    const face = [...document.querySelectorAll(".face")].find((f) => !f.hidden), u = leaf.offsetWidth / 0.914;
    // high enough that the whole form is in the window, and no higher than leaves the light above the door in sight
    style.removeProperty("--lift");
    if (wide && face) { const want = parseFloat(getComputedStyle(leaf).top), most = innerHeight - 16 - face.offsetTop - tall(face); if (most < want) style.setProperty("--lift", Math.max(most, -0.10 * u) + "px"); }
    if (!wide && face) way.style.minHeight = leaf.offsetTop + face.offsetTop + face.offsetHeight + 40 + "px"; else way.style.minHeight = "";
    wall.style.height = wide ? "" : way.offsetTop + way.offsetHeight + "px";
    if (!d) return;
    const w = wall.clientWidth, h = wall.clientHeight, x = (wide ? 0 : way.offsetLeft) + leaf.offsetLeft, y = (wide ? 0 : way.offsetTop) + leaf.offsetTop;
    d.set({ x: (w / 2 - x) / u - 0.457, y: 2.07 - (h / 2 - y) / u, far: h / 2 / TAN / u - 0.08 });
    way.style.perspective = h / 2 / TAN + "px"; way.style.perspectiveOrigin = `${w / 2 - (wide ? 0 : way.offsetLeft)}px ${h / 2 - (wide ? 0 : way.offsetTop)}px`;
  }
  // The claim form is the tallest, so the door hangs where that one fits, whichever form is on it: it must not jump when
  // they change. A form that is hidden is measured through a class, which the watcher below doesn't look at: un-hiding
  // it for a moment made the watcher call this again, for ever.
  function tall(face) { const ask = $("ask"); ask.classList.add("measured"); const h = ask.offsetHeight; ask.classList.remove("measured"); return Math.max(h, face.offsetHeight); }
  const swing = () => { const a = d.view.open; $("leaf").style.transform = a > 0.0005 ? `rotateY(${a.toFixed(4)}rad)` : ""; };

  const wait = (ms) => new Promise((r) => setTimeout(r, ms)), noisy = () => { try { return localStorage.getItem("oneknock.sound") === "on"; } catch { return false; } };
  async function open(far, stay) {      // it swings in, the light falls out, and it shuts again: ready for the next person
    const mine = ++opening; if (calm) return;
    d.to({ room: 1.1 }, 260, "out"); await d.to({ open: far }, 620, "out"); await wait(stay); if (mine !== opening) return;
    await d.to({ open: 0 }, 640); if (mine === opening) { if (noisy()) Doors.sound.latch(); d.to({ room: 0 }, 200); }
  }
  const shut = () => { opening++; d.to({ open: 0, room: 0 }, 320, "out"); };
  const light = (o, ms = 200) => d.door(0, 0, o, ms);
  function answer() {
    const box = $("result"), kind = box.hidden ? "" : (box.className.split(" ")[1] || ""); if (kind === shown) return; shown = kind;
    root.dataset.light = kind; if (!d) return;
    if (!kind) { light({ light: 0.42, tint: 0, dim: 0 }, 300); shut(); }
    if (kind === "go") { opening++; d.knock(); }                                        // the rest follows when the ring lands
    if (kind === "stop") { shut(); light({ light: 0.42, tint: 0 }, 0); d.refuse(); }
    if (kind === "ask") { opening++; light({ light: 0.9, tint: 0, dim: 0 }); d.to({ open: 0.075, room: 0.9 }, 420, "out"); }      // on the chain
    if (kind === "note") { shut(); light({ light: 0.9, tint: 3, dim: 0 }); }
  }

  // ---- the street of everybody in the list, in the list's own order: whoever is newest is at the top left
  let cols = 0, rows = 0, people = [], lit = [];
  function read() {
    people = [...$("rows").children].map((tr) => { const m = tr.querySelector(".mini"); return { tr, id: Number(tr.dataset.id), state: m ? m.classList[1] : "", name: (tr.querySelector("b") || {}).textContent || "", how: (tr.querySelector(".pill") || {}).textContent || "", by: (tr.querySelector(".held b") || {}).textContent || "" }; });
  }
  const LOOK = { claimed: { light: 1, tint: 0, dim: 0 }, sent: { light: 1, tint: 1, dim: 0 }, expired: { light: 0.2, tint: 0, dim: 0 }, free: { light: 0, tint: 0, dim: 0 }, do_not_contact: { light: 0, tint: 0, dim: 0.95 } };
  const spot = (i) => [i % cols, rows - 1 - Math.floor(i / cols)];
  function street(fresh) {
    if (!d && root.classList.contains("plain")) {        // no picture to draw it in: the same doors as the list's, larger
      const box = $("houses"), most = Math.floor((box.clientWidth + 13) / 68); box.replaceChildren($("row"), $("whose"));
      for (let i = 0; i < most; i++) { const p = people[i], e = document.createElement("i"); e.className = p ? "mini " + p.state + " p" + p.id % 12 : "mini p9"; box.append(e); } return;
    }
    if (!s) return; const w = $("row").clientWidth, h = $("row").clientHeight; if (!w || !h) return;
    const r = Math.max(1, Math.round(h / 150)), m = h / (r * FLOOR + OVER), c = Math.max(1, Math.floor((w - 8) / (CELL * m)));
    if (r !== rows || c !== cols) { rows = r; cols = c; lit = []; fresh = true; s.edge([0, 0, cols - 1, rows - 1]); }
    s.set({ x: (cols - 1) / 2 * CELL, y: (rows * FLOOR + OVER) / 2 - LOW, far: 30, tan: h / 2 / m / 30 });
    for (let i = 0; i < cols * rows; i++) {
      const p = people[i], key = p ? p.id + p.state : "-"; if (lit[i] === key) continue; lit[i] = key;
      const [x, y] = spot(i); s.door(x, y, p ? { paint: p.id % 12, ...(LOOK[p.state] || LOOK.free) } : { paint: 9, light: 0, dim: 0.9 }, fresh ? 260 : 700, fresh && !calm ? 30 * (i % cols) + 60 * Math.floor(i / cols) : 0);
    }
  }
  let over = -1;
  function point(i, at) {               // a door you point at opens a little, and says whose it is
    const p = people[i], tag = $("whose"); if (i !== over) { over = i; if (p) { const [x, y] = spot(i); s.set({ hereX: x, hereY: y, open: 0 }); s.to({ open: p.state === "do_not_contact" ? 0 : 0.9, room: 1 }, 260, "out"); } else s.to({ open: 0, room: 0 }, 160); }
    tag.hidden = !p || !at; if (tag.hidden) return;
    tag.textContent = p.name + ": " + (p.how || "").toLowerCase() + (p.by ? " by " + (p.by === "You" ? "you" : p.by) : "");
    const box = $("houses"); tag.style.left = Math.max(0, Math.min(at.x - tag.offsetWidth / 2, box.clientWidth - tag.offsetWidth)) + "px"; tag.style.top = Math.max(-34, at.y - tag.offsetHeight - 16) + "px";
  }
  const under = (e) => { const b = $("row").getBoundingClientRect(), m = b.height / (rows * FLOOR + OVER), x = Math.floor((e.clientX - b.left - b.width / 2) / m / CELL + cols / 2), y = Math.floor(((e.clientY - b.top) / m - OVER) / FLOOR); return x < 0 || x >= cols || y < 0 || y >= rows ? -1 : y * cols + x; };
  $("row").addEventListener("pointermove", (e) => { if (!s) return; const b = $("houses").getBoundingClientRect(); point(under(e), { x: e.clientX - b.left, y: e.clientY - b.top }); });
  $("row").addEventListener("pointerleave", () => { if (s) point(-1); });
  $("row").addEventListener("click", (e) => { const p = s && people[under(e)]; if (!p) return; p.tr.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" }); p.tr.classList.add("found"); setTimeout(() => p.tr.classList.remove("found"), 1200); });
  $("rows").addEventListener("pointerover", (e) => { const tr = e.target.closest("tr"), i = tr ? people.findIndex((p) => p.tr === tr) : -1; if (s && i !== over) point(i < cols * rows ? i : -1); });
  $("rows").addEventListener("pointerleave", () => { if (s) point(-1); });

  // ---- which form is on the door, and which project's door it is
  let face = "", paint = "";
  function look() {
    const now = ["signin", "first", "main"].find((id) => !$(id).hidden) || "", was = face; face = now;
    const say = { signin: "Who's there?", first: "Nobody's knocked yet" }[now] || ""; $("greeting").textContent = say; $("greeting").hidden = !say;
    const id = $("account").hidden ? "" : $("project").value, sum = [...id].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 9973, 0), want = id ? DEEP[sum % DEEP.length] : "pillar";
    if (now !== was) fit();
    if (want !== paint) { paint = want; root.style.setProperty("--paint", window.Doors ? Doors.PAINTS[want] : ""); if (d) light({ paint: want }, 0); }
    if (d && was === "signin" && now && now !== "signin") { light({ light: 1, tint: 1 }, 120); if (noisy()) Doors.sound.knock(0.8); open(1.15, 260).then(() => { if (!shown) light({ light: 0.42, tint: 0 }, 500); }); }      // come in
    if (now === "main") { read(); next(); street(now !== was); }
  }
  const next = () => {                 // the big words, while there is no answer to show
    const n = $("n-all").textContent, say = $("account").hidden && !$("who-input").value ? "Who's there?" : n === "0" ? "Nobody's knocked yet" : "Who's next?";
    $("next").textContent = say; $("next").classList.toggle("long", say.length > 14);
  };
  const watch = (id, what, f) => new MutationObserver(f).observe($(id), what), hides = { attributes: true, attributeFilter: ["hidden", "class"] };
  for (const id of ["signin", "first", "main", "account"]) watch(id, hides, look);
  watch("project", { childList: true }, look); $("project").addEventListener("change", () => setTimeout(look)); watch("result", hides, answer);
  watch("rows", { childList: true }, () => { read(); next(); street(); }); watch("n-all", { childList: true }, next);
  watch("leaf", { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["hidden"] }, () => fit());      // a message on the door makes its form longer
  let size = 0; addEventListener("resize", () => { clearTimeout(size); size = setTimeout(() => { fit(); street(true); }, 80); });

  const speaker = $("btn-sound"), heard = () => { speaker.textContent = noisy() ? "Turn the sound off" : "Turn the sound on"; speaker.setAttribute("aria-pressed", String(noisy())); };
  speaker.addEventListener("click", () => { Doors.sound.turn(!noisy()); heard(); if (noisy()) Doors.sound.knock(0.6); });

  const plain = () => { d = null; root.classList.remove("live"); root.classList.add("plain"); $("leaf").style.transform = ""; fit(); street(); };
  async function begin() {
    fit(); look(); if (!window.Doors || !window.WebGL2RenderingContext) return plain();
    const x = await Doors.on($("wall"), { layout: { ...Doors.BARE, knob: false }, knocker: 1.76, words: true, calm, dpr: 1.75, view: { night: 1, tan: TAN, shade: 0.12 } }); if (!x) return plain();
    d = x; d.room("#f7b52c"); light({ paint: paint || "pillar", light: 0.42, tint: 0 }, 0); fit(); d.on("frame", swing); d.on("lost", plain);
    d.on("strike", () => { if (shown !== "go") return; if (noisy()) Doors.sound.knock(1); light({ light: 1, tint: 0, dim: 0 }, 120); if (opening && !d.view.open) open(0.80, 520); });
    d.on("stuck", () => { if (shown !== "stop") return; if (noisy()) Doors.sound.stuck(); light({ light: 1, tint: 2 }, 160); });
    speaker.hidden = false; heard(); root.classList.add("live"); shown = "?"; answer();
    const y = await Doors.on($("row"), { knocker: 1.52, detail: 640, calm, dpr: 2, view: { night: 1, shade: 0, bloom: 0.9 } }); if (!y) return;
    s = y; s.room("#f7b52c"); s.on("lost", () => { s = null; $("row").hidden = true; }); read(); street(true);
  }
  begin();
})();
