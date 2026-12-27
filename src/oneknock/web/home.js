// home.js: what happens on the street. The page reads without it; this adds the doors, the knock and the demonstrations.
"use strict";
(() => {
  const $ = (id) => document.getElementById(id), all = (s) => [...document.querySelectorAll(s)], root = document.documentElement;
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches, clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const smooth = (a, b, v) => { const t = clamp((v - a) / (b - a)); return t * t * (3 - 2 * t); }, wait = (ms) => new Promise((r) => setTimeout(r, calm ? 0 : ms));
  // If the doors' own script never arrived, the page works without the picture and the sound.
  const still = () => {}, Doors = window.Doors || { on: async () => null, sound: { on: false, turn: still, knock: still, stuck: still },
    NAMES: ["pillar", "bottle", "prussian", "canary", "plum", "duckegg", "oxblood", "teal", "rose", "railings", "aubergine", "tangerine"] };
  const PEOPLE = [["Josh", "pillar"], ["Asha", "bottle"], ["Chen", "prussian"], ["Dana", "plum"], ["Emeka", "teal"], ["Gita", "tangerine"], ["Ben", "aubergine"], ["Farah", "oxblood"], ["Imran", "railings"]];
  const CELL = 1.64, TAN = 0.30, KNOCKER = 1.592, SIGN = { left: "KN", right: "CK", cap: 0.285, gap: 0.113, y: 1.4825, half: 0.2, doors: PEOPLE.length };
  let d = null, scene = "", W = 0, H = 0, C = 0, hero = {}, at = 0;
  const had = new Set(), slim = matchMedia("(max-width: 860px) and (max-aspect-ratio: 13/10)"), wide = () => !slim.matches;

  // ---- the hero. KNOCK is as large as the space above the words allows, and the words stay on the door
  function fit() {
    W = root.clientWidth; H = root.classList.contains("live") ? document.querySelector(".pin").clientHeight : innerHeight; C = $("street").clientHeight || H;
    // The largest door on which everything fits: the sign, the line under its ring, and the words, which must stay on
    // the paint. A smaller door makes the words narrower and so taller, so this looks from the largest down; and where
    // a window is too low for any, it looks again with smaller words, and at last with the headline alone. Each line
    // below is how large the words are, the smallest door to try them on as a part of the window, and whether that is so.
    const TRY = [[1, 0.6], [0.92, 0.6], [0.84, 0.6], [0.76, 0.6], [0.68, 0.5], [0.84, 0.5, true], [0.68, 0.2, true]];
    const box = $("top"), words = $("words"), say = $("say"), text = $("tell"), bar = !wide() ? 60 : H > 540 ? 74 : 58, tall = box.clientHeight; let k = 0, band = 0, cy = 0;
    const room = (size) => { const pad = Math.max(wide() ? W * 0.05 : 20, W / 2 - 0.415 * size); words.style.paddingLeft = words.style.paddingRight = pad + "px"; band = tall - words.offsetHeight - bar;
      return [...words.children].some((e) => e.scrollWidth > e.clientWidth + 1) ? 0 : Math.min(band * 2.53, (band / 2 - 26) / 0.167); };
    const hang = () => {
      k = 0;
      for (const [small, least, brief] of TRY) {
        words.style.setProperty("--w", small); words.classList.toggle("low", small < 1 && wide()); words.classList.toggle("brief", !!brief);
        for (let size = Math.min(W * 1.074, 2600); size > W * least && !k; size *= 0.965) if (size <= room(size)) k = size;
        if (k) break;
      }
      if (!k) { k = W * 0.5; room(k); }
      cy = bar + band / 2 - 0.025 * k;
    };
    say.style.removeProperty("--h"); text.style.cssText = ""; words.classList.toggle("asked", !$("next").hidden); hang();
    // The knob can be level with the words. The headline then stops short of it, and the lines of the text go round it.
    const top = (e) => { let y = 0; for (let n = e; n && n !== box; n = n.offsetParent) y += n.offsetTop; return y; };
    for (let i = 0, by = 1, was = ""; i < 4; i++) {
      const edge = W / 2 + 0.364 * k - 10, high = cy + 0.4265 * k - 6, low = high + 0.072 * k + 12, beside = (e) => e.offsetHeight && top(e) < low && top(e) + e.offsetHeight > high;
      const line = document.createRange(); line.selectNodeContents(say); const a = line.getBoundingClientRect(), b = text.getBoundingClientRect(); let round = "";
      if (beside(say) && a.right > edge) by = Math.max(0.8, by * (edge - a.left) / a.width - 0.005);
      if (beside(text) && b.right > edge) round = `--aw: ${Math.ceil(b.right - edge)}px; --at: ${Math.max(0, Math.round(high - top(text)))}px; --ah: ${Math.round(low - top(text))}px`;
      if (was === by + round) break;
      was = by + round; say.style.setProperty("--h", by); text.style.cssText = round; hang();
    }
    box.style.setProperty("--k", k); box.style.setProperty("--cy", cy + "px");
    hero = { far: C / 2 / TAN / k - 0.08, y: SIGN.y - (C / 2 - cy) / k, k };
  }
  // Where the camera stands for each part. `m` is pixels to a metre.
  const stand = {
    hero: () => ({ x: at * CELL, y: hero.y, far: hero.far, night: 0 }),
    wall: () => { const m = wide() ? H / 20.4 : W / (7.2 * CELL); return { x: wide() ? -0.95 + 0.04 * W / m : 0, y: wide() ? 2.7 : 3.05 + (words("wall") - C / 2) / m, far: C / 2 / TAN / m, night: 1 }; },
    how: () => { const m = wide() ? H / 3.5 : Math.min((H - words("how")) / 3.05, W / 1.9); return { x: wide() ? -0.19 * W / m : 0, y: wide() ? 1.40 + (H - C) / 2 / m : -0.12 + (H - C / 2) / m, far: C / 2 / TAN / m, night: 1 }; },
    through: () => ({ x: 0.05, y: 1.10, far: 0.32, night: 1 }),
    end: () => {                       // at the very foot of the page the doors begin just under the last words
      const s = stand.wall(); if (wide()) return s;
      const m = C / 2 / TAN / s.far, deep = $("end").querySelector(".paint").getBoundingClientRect().bottom + scrollY - (root.scrollHeight - innerHeight);
      return { ...s, y: 3.05 + (Math.min(deep + 30, H * 0.8) - C / 2) / m };
    },
  };
  // on a narrow screen the words are above the doors: how far down they come
  function words(id) {
    const pin = $(id).querySelector(".pin"), deep = Math.max(...[...pin.querySelectorAll(".paint, .steps li")].map((e) => e.getBoundingClientRect().bottom)) - pin.getBoundingClientRect().top;
    return Math.min(deep + 34, H * 0.8);
  }
  function between(a, b, t) {          // a straight walk from one to the other, at a pace that feels even
    const far = a.far * (b.far / a.far) ** t, s = Math.abs(b.far - a.far) < 1e-6 ? t : (far - a.far) / (b.far - a.far);
    return { far, x: a.x + (b.x - a.x) * s, y: a.y + (b.y - a.y) * s, night: a.night + (b.night - a.night) * t };
  }

  // ---- scrolling: which part this is, and so where to stand
  const place = {};
  function measure() {
    fit(); const top = (id) => $(id).getBoundingClientRect().top + scrollY;
    Object.assign(place, { wall: top("wall"), how: top("how"), end: top("end") });
    place.wallEnd = place.wall + $("wall").offsetHeight - H; place.howEnd = place.how + $("how").offsetHeight - H;
    if (d) d.edge(wide() ? [0, -4, 46, 5] : [-22, -10, 22, 0]);
    terrace(); scroll();
  }
  function scroll() {
    const y = scrollY;
    for (const r of all(".room")) { const t = r.getBoundingClientRect().top; if (t < H * 1.1 && t > -H) r.style.setProperty("--g", smooth(H, H * 0.12, t).toFixed(4)); }
    dusk();
    if (!d) return;
    const covered = y > place.howEnd + H * 0.45 && y < place.end - H * 1.02; d.sleep(covered); if (covered) return;
    let c, now;
    if (y < H * 0.10) { now = "hero"; c = stand.hero(); c.y -= y / hero.k; }
    else if (y < place.wall + H * 0.05) { const t = smooth(H * 0.10, place.wall, y); now = t < 0.45 ? "hero" : "wall"; c = between({ ...stand.hero(), y: hero.y - H * 0.10 / hero.k }, stand.wall(), t); }
    else if (y < place.wallEnd + H * 0.2) { now = "wall"; c = stand.wall(); }
    else if (y < place.how) { const t = smooth(place.wallEnd + H * 0.2, place.how, y); now = t < 0.5 ? "wall" : "one"; c = between(stand.wall(), stand.how(), t); }
    else if (y < place.end - H * 1.02) {
      const q = (y - place.how) / (place.howEnd - place.how), s = $("how").style; now = q < 0.23 ? "one" : q < 0.46 ? "two" : q < 0.68 ? "three" : "through";
      c = q < 0.68 ? stand.how() : between(stand.how(), stand.through(), smooth(0.68, 0.835, q)); s.setProperty("--say", 1 - smooth(0.68, 0.715, q)); s.setProperty("--fill", smooth(0.785, 0.832, q));
    }
    else { now = "end"; c = stand.end(); }
    $("words").style.opacity = 1 - smooth(H * 0.12, H * 0.42, y); $("nudge").style.opacity = y > 20 ? 0 : "";
    d.follow(c); if (now !== scene) enter(now);
  }
  let queued = false;
  addEventListener("scroll", () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; scroll(); }); } }, { passive: true });
  let size = 0; addEventListener("resize", () => { clearTimeout(size); size = setTimeout(measure, 120); });

  function enter(now) {
    const was = scene; scene = now;
    all(".steps li").forEach((li, i) => li.classList.toggle("on", ["one", "two", "three"][i] === now || (now === "through" && i === 2) || !d));
    for (const li of all(".callers li")) { li.getAnimations().forEach((a) => a.cancel()); li.className = ""; }
    if (now === "hero") { stop(); clear(); d.set({ hereX: at }); d.to({ open: 0, room: 0 }, 300); for (const i of had) d.door(i, 0, { light: 1, tint: 0 }); }
    if (now === "wall") { d.to({ open: 0, room: 0 }, 300); if (was === "hero" || !was) simulate($("with").getAttribute("aria-pressed") === "true"); }
    if (["one", "two", "three", "through"].includes(now)) { d.set({ hereX: 0 }); if (was === "wall" || was === "hero") { stop(); clear(700, true); } }
    if (now === "one") { d.to({ open: 0, room: 0 }, 500); d.door(0, 0, { light: 0, dim: 0 }, 200); wait(420).then(() => { if (scene === "one") d.knock(); }); }
    if (now === "two") { d.door(0, 0, { light: 1, tint: 0, dim: 0 }, 250); d.to({ open: 1.02, room: 0.95 }, 1100); }
    if (now === "three") { d.to({ open: 0, room: 0 }, 800); d.door(0, 0, { light: 1, tint: 1, dim: 0 }, 300); callers(); }
    if (now === "through") { d.door(0, 0, { light: 1, dim: 0 }, 200); d.to({ open: 1.46, room: 1.15 }, 900); }
    if (now === "end") { stop(); d.to({ open: 0, room: 0 }, 10); for (let r = -10; r < 7; r++) for (let c = -22; c < 32; c++) d.door(c, r, { dim: 0, light: 1, tint: 0 }, 260, calm ? 0 : 200 + Math.hypot(c, r * 2) * 110); }
  }
  const clear = (ms = 250, but = false) => { for (let r = -10; r < 7; r++) for (let c = -22; c < 32; c++) if (!but || c || r) d.door(c, r, { light: 0, dim: 0 }, ms); };

  // Two more people try the door that was marked sent. Each reaches the ring, and it does not move.
  async function callers() {
    for (const [i, li] of all(".callers li").entries()) {
      await wait(700); if (scene !== "three") return;
      const p = d.where(0, KNOCKER - 0.14, 0), from = [p.x + p.metre * (0.95 - i * 0.1), p.y + p.metre * (0.55 + i * 0.25)], to = [p.x + p.metre * 0.13, p.y + p.metre * 0.05];
      const move = (x, y) => `translate(${x}px, ${y}px)`;
      li.animate([{ transform: move(...from), opacity: 0 }, { transform: move(...from), opacity: 1, offset: 0.25 }, { transform: move(...to), opacity: 1 }], { duration: calm ? 1 : 620, easing: "cubic-bezier(.4,0,.2,1)", fill: "both" });
      await wait(640); if (scene !== "three") return;
      d.refuse(); await wait(230); li.textContent = li.textContent.split(":")[0] + ": taken"; li.className = "told";
      li.animate([{ transform: move(...to), opacity: 1 }, { transform: move(Math.min(to[0] + p.metre * 0.32, W - li.offsetWidth - 10), to[1] + Math.max(p.metre * (0.10 + i * 0.20), 8 + i * 52)), opacity: 1 }], { duration: calm ? 1 : 420, easing: "cubic-bezier(.2,1.4,.4,1)", fill: "both" });
    }
  }

  // ---- one knock each
  const name = () => PEOPLE[at][0];
  function tell(title, text) {
    for (const [id, t] of [["say", title], ["tell", text]]) { const e = $(id); e.textContent = t; e.classList.remove("swap"); void e.offsetWidth; e.classList.add("swap"); }
    fit(); if (scene === "hero") scroll();
  }
  const granted = () => tell(`Granted. ${name()} is yours.`, `You asked first. For the next three days, anybody else on your team who asks about ${name()} is told “Taken”, and so are their agents.`);
  function struck() {
    if (!had.has(at)) {
      had.add(at); if (d) d.door(at, 0, { light: 1, tint: 0 }, 160);
      $("next").hidden = false; $("nudge").textContent = "Now try it again."; $("nudge").classList.remove("gone"); granted();      // last: it measures them all
    }
  }
  function taken() {
    $("nudge").classList.add("gone");
    tell("Taken. One person, one knock.", `${name()} has had theirs. That's all OneKnock does, for everyone on your team and every agent they run.`);
  }
  function shake(px) {
    if (calm) return;
    const k = [0, 1, -0.6, 0.35, -0.15, 0].map((v) => ({ transform: `translate(${v * px * 0.3}px, ${v * px}px)` }));
    $("street").animate(k, 260); $("words").animate(k, 260); if (navigator.vibrate) navigator.vibrate(px > 4 ? 28 : 12);
  }
  let hasty = -1;
  function press() {
    if (!d) { if (had.has(at)) { Doors.sound.stuck(); taken(); } else { Doors.sound.knock(); struck(); } return; }
    if (d.ringing) { hasty = at; return; }                       // the second of two quick knocks waits for the ring to be still
    hasty = -1; if (had.has(at)) d.refuse(); else d.knock();
  }
  $("next").addEventListener("click", () => {
    at = (at + 1) % PEOPLE.length; $("ring").setAttribute("aria-label", `Knock on ${name()}'s door`);
    if (d) { d.set({ hereX: at }); scroll(); }
    $("nudge").textContent = had.has(at) ? "" : "One knock."; $("nudge").classList.toggle("gone", had.has(at)); $("next").hidden = !had.has(at);
    if (had.has(at)) taken(); else tell(`This door is ${name()}'s.`, `Nobody has asked about ${name()} yet. Go on, you get one here too.`);
  });
  const ring = $("ring"); let grip = null;
  ring.addEventListener("pointerdown", (e) => { if (e.button) return; grip = { x: e.clientX, y: e.clientY, far: 0 }; try { ring.setPointerCapture(e.pointerId); } catch { /* a pointer that is already gone */ } });
  ring.addEventListener("pointermove", (e) => {
    if (!grip || !d) return;
    grip.far = Math.max(grip.far, Math.hypot(e.clientX - grip.x, e.clientY - grip.y));
    if (grip.far > 6 && !d.ringing || grip.held) { if (had.has(at)) { if (!grip.tried) { grip.tried = true; d.refuse(); } return; } grip.held = true; d.lift(Math.hypot(e.clientX - grip.x, e.clientY - grip.y) / (hero.k * 0.17)); }
  });
  const let_go = () => { const g = grip; grip = null; if (g && g.held) { g.dropped = true; if (!d.drop()) d.knock(); ring.dataset.dragged = "1"; } else if (g && g.tried) ring.dataset.dragged = "1"; };
  ring.addEventListener("pointerup", let_go); ring.addEventListener("pointercancel", let_go);
  ring.addEventListener("click", () => { if (ring.dataset.dragged) { delete ring.dataset.dragged; return; } press(); });
  const quiet = $("sound"), heard = () => { quiet.textContent = Doors.sound.on ? "Sound on" : "Sound off"; quiet.setAttribute("aria-pressed", String(Doors.sound.on)); };
  quiet.addEventListener("click", () => { Doors.sound.turn(!Doors.sound.on); heard(); if (Doors.sound.on) Doors.sound.knock(0.5); }); heard(); quiet.hidden = !window.Doors;

  // ---- six people, one evening, one street. The numbers are counted as it runs, not written down beforehand
  let turn = 0; const stop = () => { turn++; };
  function doorsInView() {
    if (!d) return all(".doors i").map((e) => ({ e }));
    const s = stand.wall(), out = [], m = C / 2 / TAN / s.far, [x0, y0, x1, y1] = wide() ? [0, -4, 46, 5] : [-22, -10, 22, 0];
    for (let r = y0; r <= y1; r++) for (let c = x0; c <= x1; c++) { const px = W / 2 + (c * CELL - s.x) * m, py = C / 2 - (r * 3.34 + 1.3 - s.y) * m; if (px > 8 && px < W - 8 && py > -20 && py < H + 10) out.push({ c, r }); }
    return out;
  }
  function simulate(shared) {
    const mine = ++turn, doors = doorsInView(), n = doors.length, got = new Uint8Array(n), each = Math.min(n, Math.max(4, Math.round(n * 1.7 / 6))); let sent = 0;
    const pull = doors.map(() => 0.3 + Math.random() ** 3 * 3), lists = Array.from({ length: 6 }, () => {        // some people are on everybody's list
      const left = pull.map((p, i) => [Math.random() ** (1 / p), i]).sort((a, b) => b[0] - a[0]); return left.slice(0, each).map(([, i]) => i).sort(() => Math.random() - 0.5);
    });
    const calls = []; for (let j = 0; j < each; j++) for (const l of lists) calls.push(l[j]);
    if (d) for (const o of doors) d.door(o.c, o.r, { light: 0, dim: 0 }, 260); else for (const o of doors) o.e.className = "";
    const count = () => { $("t-sent").textContent = sent; $("t-one").textContent = got.reduce((a, v) => a + (v > 0), 0); $("t-more").textContent = got.reduce((a, v) => a + (v > 1), 0); };
    $("verdict").textContent = shared ? "Each light is a message. This time everyone asks first." : "Each light is a message."; count();
    const one = (i) => {
      if (shared && got[i]) return; sent++; got[i]++; const { c, r, e } = doors[i], v = got[i]; if (!d) { e.className = "n" + Math.min(v, 4); return; }
      if (v < 4) d.door(c, r, { light: 1, tint: v - 1 }, 110); else if (v === 4) { d.door(c, r, { tint: 2, light: 0, dim: 0.92 }, 700); }
    };
    const end = () => { $("verdict").textContent = shared ? "Same six people, same evening. Each door was knocked on once." : "Red doors have had three messages from one company. Dark ones have stopped answering."; };
    if (calm) { calls.forEach(one); count(); end(); return; }
    const began = performance.now() + 500, long = 6200; let done = 0;
    const tick = (t) => {
      if (mine !== turn) return;
      const upto = Math.floor(clamp((t - began) / long) * calls.length); while (done < upto) one(calls[done++]);
      count(); if (done < calls.length) requestAnimationFrame(tick); else end();
    };
    requestAnimationFrame(tick);
  }
  for (const [id, shared] of [["without", false], ["with", true]]) $(id).addEventListener("click", () => { $("with").setAttribute("aria-pressed", String(shared)); $("without").setAttribute("aria-pressed", String(!shared)); simulate(shared); });

  // ---- the race: who wins is a coin toss each time, and there is always one winner
  let racing = 0;
  async function race() {
    const mine = ++racing, a = $("out-a"), b = $("out-b"), [first, second] = Math.random() < 0.5 ? [a, b] : [b, a];
    for (const o of [a, b]) { o.textContent = ""; o.className = "out"; }
    await wait(520); if (mine !== racing) return; first.textContent = "Granted"; first.className = "out go";
    await wait(130); if (mine !== racing) return; second.textContent = "Taken"; second.className = "out no";
  }
  $("again").addEventListener("click", race);
  if ("IntersectionObserver" in window) { const seen = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) { seen.disconnect(); race(); } }, { threshold: 0.5 }); seen.observe(document.querySelector(".terms")); } else race();

  // ---- the command to connect an agent
  $("mcp").textContent = location.origin + "/mcp";
  $("copy").addEventListener("click", async (e) => {
    const b = e.currentTarget, text = $("cmd").textContent.replace(/\\\n\s*/g, "");
    try { await navigator.clipboard.writeText(text); b.textContent = "Copied"; } catch { getSelection().selectAllChildren($("cmd")); b.textContent = "Selected: copy it"; }
    setTimeout(() => { b.textContent = "Copy the command"; }, 2200);
  });

  // ---- a fingerprint: SHA-256 of what is typed, and ridges drawn from its bits
  function sha256(text) {
    const m = new TextEncoder().encode(text), n = ((m.length + 8 >> 6) + 1) * 64, b = new Uint8Array(n), v = new DataView(b.buffer), K = [], h = [], r = (x, k) => (x >>> k) | (x << (32 - k)), prime = (x) => { for (let i = 2; i * i <= x; i++) if (x % i === 0) return false; return true; };
    for (let p = 2; K.length < 64; p++) if (prime(p)) { if (h.length < 8) h.push((Math.sqrt(p) % 1 * 2 ** 32) | 0); K.push((Math.cbrt(p) % 1 * 2 ** 32) | 0); }
    b.set(m); b[m.length] = 0x80; v.setUint32(n - 4, m.length * 8);
    for (let o = 0; o < n; o += 64) {
      const w = Array.from({ length: 16 }, (_, i) => v.getInt32(o + i * 4)); for (let i = 16; i < 64; i++) w[i] = (w[i - 16] + (r(w[i - 15], 7) ^ r(w[i - 15], 18) ^ w[i - 15] >>> 3) + w[i - 7] + (r(w[i - 2], 17) ^ r(w[i - 2], 19) ^ w[i - 2] >>> 10)) | 0;
      let [a, B, c, D, e, f, g, H2] = h;
      for (let i = 0; i < 64; i++) { const t = (H2 + (r(e, 6) ^ r(e, 11) ^ r(e, 25)) + (e & f ^ ~e & g) + K[i] + w[i]) | 0, u = ((r(a, 2) ^ r(a, 13) ^ r(a, 22)) + (a & B ^ a & c ^ B & c)) | 0; H2 = g; g = f; f = e; e = (D + t) | 0; D = c; c = B; B = a; a = (t + u) | 0; }
      [a, B, c, D, e, f, g, H2].forEach((x, i) => { h[i] = (h[i] + x) | 0; });
    }
    return h.flatMap((x) => [24, 16, 8, 0].map((s) => x >>> s & 255));
  }
  function print() {
    const raw = $("try").value.trim().toLowerCase(), k = sha256("email:" + raw), hex = k.map((x) => x.toString(16).padStart(2, "0")).join(""), [who, home] = raw.split("@");
    $("hash").textContent = raw ? hex : "nothing yet"; $("hint").textContent = raw ? `kept with the hint ${home ? who.slice(0, 1) + "•••@" + home : raw.slice(0, 3) + "•••"}` : "";
    const paths = [], turnBy = (k[0] / 255 - 0.5) * 1.5, lean = (k[1] / 255 - 0.5) * 0.5, wave = [2, 3, 4].map((f, i) => [f, 0.035 + k[2 + i] / 255 * 0.09 / (i + 1), k[5 + i] / 40]), mid = [200 + (k[8] / 255 - 0.5) * 50, 236 + (k[9] / 255 - 0.5) * 60];
    for (let i = 0; i < 24; i++) {
      const R = 8 + i * 11.6; let line = "", down = false;
      for (let j = 0; j <= 120; j++) {
        const a = j / 120 * Math.PI * 2 + i * 0.07 * turnBy, bit = Math.floor(j / 15) % 8, cut = !(k[(i * 3 + 7) % 32] >> bit & 1) && j % 15 < 3 + (k[(i + bit) % 32] & 3) && i > 1;
        let r2 = R; for (const [f, amt, ph] of wave) r2 += R * amt * Math.cos(f * a + ph + i * 0.11);
        const x = mid[0] + r2 * Math.cos(a) + lean * r2 * Math.sin(a) * 0.4, y = mid[1] + r2 * 1.2 * Math.sin(a), out = ((x - 200) / 176) ** 2 + ((y - 240) / 226) ** 2 > 1;
        if (cut || out) { down = false; continue; } line += (down ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1); down = true;
      }
      if (line) paths.push(line);
    }
    const svg = $("print"); while (svg.childNodes.length > paths.length) svg.lastChild.remove(); while (svg.childNodes.length < paths.length) svg.append(document.createElementNS("http://www.w3.org/2000/svg", "path"));
    paths.forEach((p, i) => svg.childNodes[i].setAttribute("d", p));
  }
  $("try").addEventListener("input", print); print();

  // ---- the prices are on doors, where there is room for them
  let t = null, making = false;
  function terrace() {
    // As large as fits, and in most windows small enough that the price shows as soon as you get here.
    const box = $("pricing"), cards = all(".terrace article").filter((a) => !a.hidden), n = cards.length, m = Math.min(W * 0.97 / (n * CELL - 0.2), clamp(H * 0.36, 290, 360)), on = Boolean(t) && m >= 276;
    box.classList.toggle("painted", on); if (!on) { cards.forEach((a) => a.style.removeProperty("left")); return; }
    box.style.setProperty("--m", m); cards.forEach((a, i) => { a.style.left = W / 2 + ((i - (n - 1) / 2) * CELL - 0.385) * m + "px"; t.door(i, 0, { paint: a.dataset.door }); });
    const whole = box.offsetHeight, foot = document.querySelector(".terrace").offsetTop + 3.0 * m;       // where the doors stand
    t.edge([0, 0, n - 1, 0]); t.set({ x: (n - 1) / 2 * CELL, y: (foot - whole / 2) / m, far: 12, tan: whole / 2 / m / 12 }); dusk();
  }
  let late = -1;                       // evening comes on as you scroll past them, and joins up with the night after
  function dusk() {
    if (!t) return; const end = $("pricing").getBoundingClientRect().bottom; if (end < -H || end > H * 3) return;
    const n = Math.round(smooth(H * 1.12, H * 0.62, end) * 50) / 50; if (n !== late) { late = n; t.set({ night: n }); all(".terrace article").filter((a) => !a.hidden).forEach((a, i) => { if (!a.matches(":hover, :focus-within")) t.door(i, 0, { light: n, tint: 0 }); }); }
  }
  function build() {
    if (making || !d || !wide()) return; making = true;
    Doors.on($("terrace"), { layout: Doors.BARE, knocker: 1.76, words: true, detail: 900, dpr: 1.5, calm }).then((x) => {
      t = x; if (!t) return; t.on("lost", () => { t = null; terrace(); });
      all(".terrace article").forEach((a) => {
        const i = () => all(".terrace article").filter((b) => !b.hidden).indexOf(a), light = (v) => () => { if (!t) return; t.door(i(), 0, { light: Math.max(v, late), tint: 0 }, 220); if (v) { t.set({ hereX: i() }); t.refuse(); } };
        a.addEventListener("pointerenter", light(1)); a.addEventListener("pointerleave", light(0)); a.addEventListener("focusin", light(1)); a.addEventListener("focusout", light(0));
      });
      measure();
    });
  }
  if ("IntersectionObserver" in window) new IntersectionObserver((e, me) => { if (e.some((x) => x.isIntersecting) && d) { me.disconnect(); build(); } }, { rootMargin: "1400px" }).observe($("pricing"));

  // ---- what this server offers besides
  fetch("/api/health").then((r) => r.json()).then((h) => {
    if (h.repo) for (const e of all("[data-repo]")) { e.hidden = false; if (e.href !== undefined) e.href = h.repo; }
    measure();
  }).catch(() => {});

  // ---- and the doors themselves. Until they are ready, or where they can't be drawn, the page is painted plainly
  function plain() {
    d = null; root.classList.remove("live", "drawn"); root.classList.add("plain"); all(".room").forEach((r) => r.style.removeProperty("--g"));
    if (!document.querySelector(".doors")) {
      const wall = document.createElement("div"); wall.className = "doors"; wall.setAttribute("aria-hidden", "true");
      for (let i = 0; i < 60; i++) { const e = document.createElement("i"); e.style.background = `var(--${Doors.NAMES[(i * 5 + (i * i) % 7) % 12]})`; wall.append(e); }
      $("wall").querySelector(".pin").append(wall); const go = () => simulate($("with").getAttribute("aria-pressed") === "true");
      if ("IntersectionObserver" in window) new IntersectionObserver((e, me) => { if (e.some((x) => x.isIntersecting)) { me.disconnect(); go(); } }, { threshold: 0.4 }).observe(wall); else go();
    }
    enter("plain"); measure();
  }
  async function open() {
    fit();
    if (!window.WebGL2RenderingContext) return plain();
    if (!calm) root.classList.add("live");
    measure(); try { await document.fonts.load("40px Doorstep", "KNOCK"); } catch { /* drawn in the next best letters */ }
    const x = await Doors.on($("street"), { sign: { ...SIGN, layout: wide() ? Doors.FLAT : Doors.BARE }, knocker: KNOCKER, words: true, calm, detail: wide() ? 1280 : 900, view: { ...stand.hero(), tan: TAN } });
    if (!x) return plain();
    d = x; d.room("#f7b52c");
    for (let r = -16; r < 16; r++) for (let c = -32; c < 32; c++) d.door(c, r, { paint: (((c * 5 + r * 3 + (Math.sin(c * 12.99 + r * 78.23) > 0 ? 1 : 0)) % 12) + 12) % 12, light: 0 });
    PEOPLE.forEach(([, paint], i) => d.door(i, 0, { paint }));
    d.on("strike", (f) => { if (scene === "hero") { Doors.sound.knock(0.55 + 0.45 * f); shake(4 + 5 * f); struck(); } else if (scene === "one") d.door(0, 0, { light: 1, tint: 0 }, 180); });
    d.on("stuck", () => { if (scene === "hero") { Doors.sound.stuck(); shake(2.5); taken(); } }); d.on("lost", plain);
    d.on("rest", () => { if (hasty === at && had.has(at) && scene === "hero") d.refuse(); hasty = -1; });
    addEventListener("pointermove", (e) => { if (e.pointerType !== "touch") d.lean(clamp(e.clientX / W * 2 - 1, -1, 1), clamp(1 - e.clientY / H * 2, -1, 1)); }, { passive: true });
    if (calm) { root.classList.add("live", "drawn"); } measure(); requestAnimationFrame(() => requestAnimationFrame(() => root.classList.add("drawn")));
  }
  open();
})();
