// cast.js: Josh and Daniel, the two people in the launch film, drawn and posed in code. Nothing is loaded.
//
//   Cast.render(ctx, "josh" | "daniel", state, seconds)   draw one of them on a canvas the size of the stage
//   Cast.rest({...})                                       a neutral state with some values changed
//   Cast.mix(a, b, f)                                      a state part-way between two
//   Cast.at(state, x, y)                                   where a point of the figure is on the stage
//
// A state is a flat object of numbers, so any two can be blended. Lengths are in the figure's own units: the head is
// 200 tall and its centre is the origin; x and y put that centre on the stage and s scales the figure.
(function () {
"use strict";
const TAU = Math.PI * 2, RAD = Math.PI / 180;
const WHITE = "#FFF9F0", CORAL = "#FF4B2B", CORALD = "#BF3219";
const LOOK = {
  josh: { skin: "#E6AC87", skinD: "#C38864", hair: "#2C1C15", hairL: "#5A3D2F", top: "#F1E8DA", topD: "#C7B9A3", line: "#472116" },
  daniel: { skin: "#9E6849", skinD: "#774730", hair: "#17100D", hairL: "#372A22", top: "#F2B544", topD: "#C38823", tee: "#2A221E", teeL: "#473A33", line: "#2A130C" },
};
const REST = {
  x: 0, y: 0, s: 1, a: 1, dim: 0.12, light: 1, rim: 1, glow: 0,      // light: 1 is lit from the right, -1 from the left
  lean: 0, tilt: 0, sway: 0, turn: 0, pitch: 0, bob: 0, shy: 0,
  gx: 0, gy: 0, lid: 1, lidB: 1, shut: 1, eye: 1, brow: 0, browA: 0, smile: 0.15, open: 0, grim: 0, mw: 1,
  lx: -152, ly: 512, le: 1, lh: 0, lt: 0, rx: 152, ry: 512, re: 1, rh: 0, rt: 0, back: 0,      // each wrist, which way its elbow goes, the hand's shape, and (lt, rt) whether it is turned to point out to the side
  phone: 0, buzz: 0, hp: 0, notes: 0, laptop: 0, lapY: 300, pocket: 0, sweat: 0, mark: 0,
  cut: 2000,      // how far below the head the figure ends, fading out: a bust, when it has to stand clear of what is under it
};
const KIND = { lh: 1, rh: 1, back: 1 };      // shapes, not amounts: they switch half-way through a blend
const rest = (o) => Object.assign({}, REST, o || {});
function mix(a, b, f) { const o = {}; for (const k in REST) o[k] = KIND[k] ? (f < 0.5 ? a[k] : b[k]) : a[k] + (b[k] - a[k]) * f; return o; }
const at = (st, x, y) => [st.x + x * st.s, st.y + (st.bob + y) * st.s];

// ---- shapes
function rr(g, x, y, w, h, r) { r = Math.min(r, w / 2, h / 2); g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r); g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath(); }
function limb(g, ax, ay, bx, by, wa, wb) {      // a tapered sleeve
  const dx = bx - ax, dy = by - ay, d = Math.hypot(dx, dy) || 1, nx = -dy / d * 0.5, ny = dx / d * 0.5;
  g.beginPath(); g.moveTo(ax + nx * wa, ay + ny * wa); g.lineTo(bx + nx * wb, by + ny * wb); g.lineTo(bx - nx * wb, by - ny * wb); g.lineTo(ax - nx * wa, ay - ny * wa); g.closePath(); g.fill();
  g.beginPath(); g.arc(ax, ay, wa / 2, 0, TAU); g.fill(); g.beginPath(); g.arc(bx, by, wb / 2, 0, TAU); g.fill();
}
function capsule(p, x0, y0, x1, y1, w) { const a = Math.atan2(y1 - y0, x1 - x0), r = w / 2; p.arc(x0, y0, r, a + Math.PI / 2, a - Math.PI / 2); p.arc(x1, y1, r, a - Math.PI / 2, a + Math.PI / 2); p.closePath(); }
function headPath(g) {
  g.beginPath(); g.moveTo(-74, -18); g.bezierCurveTo(-74, -72, -44, -100, 0, -100); g.bezierCurveTo(44, -100, 74, -72, 74, -18);
  g.lineTo(72, 30); g.bezierCurveTo(70, 70, 40, 98, 0, 98); g.bezierCurveTo(-40, 98, -70, 70, -72, 30); g.closePath();
}
function torsoPath(g, shy) {
  g.beginPath(); g.moveTo(-42, 108); g.bezierCurveTo(-84, 116, -134, 126 + shy, -150, 184 + shy); g.bezierCurveTo(-160, 280, -152, 440, -144, 800);
  g.lineTo(144, 800); g.bezierCurveTo(152, 440, 160, 280, 150, 184 + shy); g.bezierCurveTo(134, 126 + shy, 84, 116, 42, 108); g.closePath();
}
function pocketPath(g) { g.beginPath(); g.moveTo(-92, 452); g.lineTo(92, 452); g.bezierCurveTo(106, 500, 118, 560, 126, 612); g.lineTo(-126, 612); g.bezierCurveTo(-118, 560, -106, 500, -92, 452); g.closePath(); }

// ---- the body
function hoodie(g, L, shy) {
  g.fillStyle = L.topD; g.beginPath(); g.moveTo(-92, 168 + shy); g.bezierCurveTo(-108, 96, -70, 56, -24, 60); g.lineTo(24, 60); g.bezierCurveTo(70, 56, 108, 96, 92, 168 + shy); g.closePath(); g.fill();      // the hood, bunched behind the neck
  torsoPath(g, shy); g.fillStyle = L.top; g.fill();
  g.strokeStyle = L.topD; g.lineWidth = 5; pocketPath(g); g.stroke();
}
function hoodieFront(g, L) {      // after the neck: the V it sits in, and the strings
  g.fillStyle = L.top; g.beginPath(); g.moveTo(-48, 102); g.lineTo(0, 152); g.lineTo(48, 102); g.lineTo(70, 176); g.lineTo(-70, 176); g.closePath(); g.fill();
  g.strokeStyle = L.topD; g.lineWidth = 11; g.beginPath(); g.moveTo(-46, 104); g.lineTo(0, 151); g.lineTo(46, 104); g.stroke();
  g.lineWidth = 4.5; g.beginPath(); g.moveTo(-11, 152); g.bezierCurveTo(-16, 180, -10, 214, -15, 244); g.moveTo(11, 152); g.bezierCurveTo(17, 178, 10, 206, 14, 232); g.stroke();
  g.lineWidth = 7; g.beginPath(); g.moveTo(-15, 244); g.lineTo(-15.5, 256); g.moveTo(14, 232); g.lineTo(14.5, 244); g.stroke();
}
function overshirt(g, L, shy) {
  torsoPath(g, shy); g.fillStyle = L.top; g.fill();
  g.fillStyle = L.tee; g.beginPath(); g.moveTo(-40, 104); g.lineTo(40, 104); g.lineTo(70, 800); g.lineTo(-70, 800); g.closePath(); g.fill();      // the tee, where the shirt hangs open
  g.strokeStyle = L.topD; g.lineWidth = 6; g.beginPath(); g.moveTo(-41, 112); g.lineTo(-70, 800); g.moveTo(41, 112); g.lineTo(70, 800); g.stroke();
  g.lineWidth = 4; rr(g, 78, 262, 48, 56, 7); g.stroke(); g.beginPath(); g.moveTo(78, 279); g.lineTo(126, 279); g.stroke();
}
function overshirtFront(g, L) {
  g.fillStyle = L.tee; g.beginPath(); g.moveTo(-44, 102); g.quadraticCurveTo(0, 150, 44, 102); g.lineTo(54, 168); g.lineTo(-54, 168); g.closePath(); g.fill();
  g.strokeStyle = L.teeL; g.lineWidth = 8; g.beginPath(); g.moveTo(-40, 106); g.quadraticCurveTo(0, 146, 40, 106); g.stroke();
  g.strokeStyle = "#F4D488"; g.lineWidth = 3; g.beginPath(); g.moveTo(-26, 126); g.quadraticCurveTo(0, 186, 26, 126); g.stroke();      // a thin chain
  g.fillStyle = L.topD;
  for (const m of [-1, 1]) { g.beginPath(); g.moveTo(m * 42, 100); g.lineTo(m * 88, 120); g.lineTo(m * 54, 184); g.closePath(); g.fill(); }
}
function neck(g, L) {
  g.fillStyle = L.skin; g.fillRect(-29, 62, 58, 78);
  g.fillStyle = L.skinD; g.beginPath(); g.moveTo(-29, 62); g.lineTo(29, 62); g.lineTo(29, 98); g.quadraticCurveTo(0, 122, -29, 98); g.closePath(); g.fill();
}
function cup(g, x, y, rot, w, h) {
  g.save(); g.translate(x, y); g.rotate(rot * RAD); rr(g, -w / 2, -h / 2, w, h, w * 0.42); g.fillStyle = CORAL; g.fill();
  rr(g, -w * 0.27, -h * 0.3, w * 0.54, h * 0.6, w * 0.25); g.fillStyle = CORALD; g.fill();
  g.fillStyle = "rgba(255,255,255,.28)"; g.beginPath(); g.ellipse(-w * 0.3, -h * 0.22, 2.5, 9, 0.2, 0, TAU); g.fill(); g.restore();
}

// ---- the head
function hairJosh(g, L) {      // short at the sides, swept up and over at the front
  g.fillStyle = L.hair; g.beginPath();
  g.moveTo(-77, 0); g.bezierCurveTo(-85, -38, -84, -80, -66, -104); g.bezierCurveTo(-54, -120, -38, -130, -22, -134);
  g.bezierCurveTo(-8, -150, 12, -160, 32, -158); g.lineTo(27, -147); g.bezierCurveTo(44, -162, 64, -160, 76, -143); g.lineTo(69, -135);
  g.bezierCurveTo(85, -126, 93, -104, 90, -78); g.bezierCurveTo(89, -50, 84, -22, 78, 0); g.lineTo(70, -4);
  g.bezierCurveTo(72, -30, 69, -50, 60, -64); g.bezierCurveTo(42, -79, 4, -71, -30, -70); g.bezierCurveTo(-50, -70, -60, -62, -64, -52);
  g.bezierCurveTo(-68, -36, -70, -20, -70, -4); g.closePath(); g.fill();
  g.strokeStyle = L.hairL; g.lineWidth = 6;
  for (const [x0, y0, x1, y1, x2, y2] of [[-40, -78, -22, -108, 14, -128], [-8, -78, 12, -108, 46, -124], [24, -80, 44, -100, 70, -108]]) { g.beginPath(); g.moveTo(x0, y0); g.quadraticCurveTo(x1, y1, x2, y2); g.stroke(); }
}
function hairDaniel(g, L) {
  g.fillStyle = L.hair; g.beginPath();
  g.moveTo(-75, -12); g.bezierCurveTo(-81, -58, -80, -106, -58, -124); g.bezierCurveTo(-34, -138, 34, -138, 58, -124);
  g.bezierCurveTo(80, -106, 81, -58, 75, -12); g.lineTo(69, -16); g.bezierCurveTo(70, -44, 64, -60, 50, -64); g.lineTo(-50, -64);
  g.bezierCurveTo(-64, -60, -70, -44, -69, -16); g.closePath(); g.fill();
  for (const [x, y, r] of [[-52, -125, 15], [-27, -134, 16], [0, -137, 16], [27, -134, 16], [52, -125, 15]]) { g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill(); }
  g.strokeStyle = L.hairL; g.lineWidth = 5;
  for (const [x, y] of [[-36, -112], [-8, -118], [22, -114], [-22, -92], [8, -96], [38, -92]]) { g.beginPath(); g.arc(x, y, 7, 3.4, 5.6); g.stroke(); }
}
function eye(g, L, x, y, st, narrow) {
  const rx = 13.5 * narrow * st.eye, ry = 12 * st.eye, top = y - ry + (1 - st.lid) * 2 * ry, bot = y + ry - (1 - st.lidB) * ry;
  g.strokeStyle = L.line; g.lineCap = "round";
  if (st.lid < 0.14) { g.lineWidth = 4.5; g.beginPath(); g.moveTo(x - rx, y + 2 - st.shut * 2); g.quadraticCurveTo(x, y + 2 + st.shut * 9, x + rx, y + 2 - st.shut * 2); g.stroke(); return; }
  g.save(); g.beginPath(); g.rect(x - rx - 3, top, 2 * rx + 6, Math.max(0, bot - top)); g.clip();
  g.fillStyle = WHITE; g.beginPath(); g.ellipse(x, y, rx, ry, 0, 0, TAU); g.fill();
  const px = x + st.gx * 6.2 * narrow, py = y + st.gy * 4.6;
  g.fillStyle = "#1A100C"; g.beginPath(); g.arc(px, py, 7.2 * st.eye, 0, TAU); g.fill();
  g.fillStyle = "#fff"; g.beginPath(); g.arc(px - 2.4, py - 2.6, 2.1, 0, TAU); g.fill();
  g.restore();
  g.lineWidth = 4; g.beginPath();
  if (st.lid < 0.97) { const w = rx * Math.sqrt(Math.max(0, 1 - Math.pow((top - y) / ry, 2))); g.moveTo(x - w - 1.5, top); g.lineTo(x + w + 1.5, top); }
  else g.ellipse(x, y, rx, ry, 0, Math.PI * 1.08, Math.PI * 1.92);
  g.stroke();
  if (st.lidB < 0.97) { const w = rx * Math.sqrt(Math.max(0, 1 - Math.pow((bot - y) / ry, 2))); g.lineWidth = 3; g.beginPath(); g.moveTo(x - w, bot); g.quadraticCurveTo(x, bot - 3, x + w, bot); g.stroke(); }
}
function mouth(g, L, x, y, st) {
  const w = 21 * st.mw, s = st.smile;
  if (st.grim > 0.5) {      // teeth set
    rr(g, x - w - 4, y - 9, 2 * w + 8, 20, 9); g.fillStyle = WHITE; g.fill(); g.strokeStyle = L.line; g.lineWidth = 4; g.stroke();
    g.lineWidth = 2.5; g.beginPath(); g.moveTo(x - w - 2, y + 1); g.lineTo(x + w + 2, y + 1); for (const i of [-0.5, 0, 0.5]) { g.moveTo(x + i * w * 1.15, y - 8); g.lineTo(x + i * w * 1.15, y + 10); } g.stroke();
    return;
  }
  if (st.open > 0.08) {
    const o = st.open * 26, cy = y - s * 5;
    g.save(); g.beginPath(); g.moveTo(x - w, cy); g.quadraticCurveTo(x, cy - 2 - o * (s < 0 ? 1.5 : 0.25), x + w, cy); g.quadraticCurveTo(x, cy + o * (s < 0 ? 1.0 : 2.0) + Math.max(0, s) * 12, x - w, cy); g.closePath();
    g.fillStyle = "#3B1210"; g.fill(); g.clip();
    if (s >= 0) { g.fillStyle = WHITE; g.fillRect(x - w, cy - 12, 2 * w, 12 + Math.min(8, o * 0.42)); }
    g.fillStyle = "#E0685E"; g.beginPath(); g.ellipse(x, cy + o * (s < 0 ? 0.75 : 1.5) + Math.max(0, s) * 9, w * 0.62, o * 0.6, 0, 0, TAU); g.fill();
    g.restore(); return;
  }
  g.strokeStyle = L.line; g.lineWidth = 5.5; g.lineCap = "round"; g.beginPath(); g.moveTo(x - w, y - s * 5); g.quadraticCurveTo(x, y + s * 15, x + w, y - s * 5); g.stroke();
}
function head(g, L, who, st) {
  const fx = st.turn * 15, fy = st.pitch * 9, dir = st.turn < -0.06 ? -1 : 1;
  g.fillStyle = L.skinD;
  for (const m of [-1, 1]) { g.beginPath(); g.ellipse(m * (77 - Math.max(0, m * st.turn) * 16), 6 + fy * 0.3, 13, 21, 0, 0, TAU); g.fill(); }
  headPath(g); g.fillStyle = L.skin; g.fill();
  g.save(); headPath(g); g.clip(); g.fillStyle = L.skinD; g.globalAlpha = 0.5;      // the far cheek and the jaw sit in shade
  g.beginPath(); g.rect(-130, -150, 260, 300); g.arc(st.light * 34, -22, 98, 0, TAU, true); g.fill("evenodd"); g.restore();
  (who === "josh" ? hairJosh : hairDaniel)(g, L);
  const ey = -6 + fy, xl = -31 * (1 - Math.max(0, -st.turn) * 0.16) + fx, xr = 31 * (1 - Math.max(0, st.turn) * 0.16) + fx;
  eye(g, L, xl, ey, st, 1 - Math.max(0, -st.turn) * 0.2); eye(g, L, xr, ey, st, 1 - Math.max(0, st.turn) * 0.2);
  g.strokeStyle = L.hair; g.lineWidth = 8; g.lineCap = "round";
  for (const [x, m] of [[xl, -1], [xr, 1]]) {      // the inner end of a brow drops when he is cross and lifts when he is worried
    g.save(); g.translate(x, ey - 25 + st.brow); g.rotate(-m * st.browA); g.beginPath(); g.moveTo(-16, 1); g.quadraticCurveTo(0, -5, 16, 1); g.stroke(); g.restore();
  }
  g.strokeStyle = L.skinD; g.lineWidth = 5; g.lineJoin = "round"; g.beginPath(); g.moveTo(fx * 1.3 + 2 * dir, 6 + fy); g.lineTo(fx * 1.3 + 9 * dir, 25 + fy); g.lineTo(fx * 1.3 - 1 * dir, 28 + fy); g.stroke();
  mouth(g, L, fx * 1.1, 57 + fy, st);
  if (who === "daniel") {      // glasses
    g.strokeStyle = "#F6E2B6"; g.lineWidth = 4;
    for (const [x, m] of [[xl, -1], [xr, 1]]) {
      rr(g, x - 24, ey - 21, 48, 41, 15); g.fillStyle = "rgba(255,246,233,.09)"; g.fill(); g.stroke();
      g.beginPath(); g.moveTo(x + m * 24, ey - 5); g.lineTo(m * 75, ey - 3); g.stroke();
      g.save(); g.strokeStyle = "rgba(255,255,255,.4)"; g.lineWidth = 3; g.beginPath(); g.moveTo(x - 13, ey - 4); g.lineTo(x - 5, ey - 13); g.stroke(); g.restore();
    }
    g.beginPath(); g.moveTo(xl + 24, ey - 4); g.quadraticCurveTo((xl + xr) / 2, ey - 11, xr - 24, ey - 4); g.stroke();
  }
  if (who === "josh" && st.hp >= 0.5) {      // headphones on
    g.strokeStyle = CORAL; g.lineWidth = 14; g.beginPath(); g.moveTo(-87, -4); g.bezierCurveTo(-98, -156, 98, -156, 87, -4); g.stroke();
    cup(g, -89, 8, 0, 36, 68); cup(g, 89, 8, 0, 36, 68);
  }
}

// ---- arms, hands and what they hold
function elbow(S, T, el, side) {      // el: 1 puts a hanging arm's elbow outward, -1 inward, less than 1 turns the arm toward us
  const L1 = 172, L2 = 158, dx = T[0] - S[0], dy = T[1] - S[1], d = Math.hypot(dx, dy) || 1, r = Math.min(Math.max(d, 20), L1 + L2 - 1);
  const a = (L1 * L1 - L2 * L2 + r * r) / (2 * r), h = Math.sqrt(Math.max(0, L1 * L1 - a * a)), ux = dx / d, uy = dy / d, k = a * d / r, f = h * el * -side;
  return [S[0] + ux * k - uy * f, S[1] + uy * k + ux * f];
}
function hand(g, L, cx, cy, ang, shape, side) {
  const P = [], ty = 21 * side, add = (fn) => { const p = new Path2D(); fn(p); P.push(p); };
  if (shape === 0) { add((p) => p.ellipse(6, 0, 30, 25, 0, 0, TAU)); add((p) => p.ellipse(4, ty * 0.95, 14, 9.5, 0.5 * side, 0, TAU)); }
  else if (shape === 4) {      // open
    add((p) => p.ellipse(4, 0, 27, 27, 0, 0, TAU));
    for (const i of [-1.5, -0.5, 0.5, 1.5]) add((p) => capsule(p, 18, i * 12, 50 - Math.abs(i) * 5, i * 15, 12.5));
    add((p) => capsule(p, 2, ty * 0.9, 20, ty * 1.9, 13));
  } else {      // a fist, with a finger or the thumb out
    add((p) => { p.moveTo(-16 + 21, -25); p.arcTo(34, -25, 34, 25, 21); p.arcTo(34, 25, -16, 25, 21); p.arcTo(-16, 25, -16, -25, 21); p.arcTo(-16, -25, 34, -25, 21); p.closePath(); });
    if (shape === 2) add((p) => capsule(p, 22, ty * 0.5, 74, ty * 0.5, 17));
    if (shape === 3) add((p) => capsule(p, 8, 0, 8 + Math.cos(-Math.PI / 2 - ang) * 50, Math.sin(-Math.PI / 2 - ang) * 50, 19));
  }
  g.save(); g.translate(cx, cy); g.rotate(ang);
  g.strokeStyle = L.skinD; g.lineWidth = 6; g.lineJoin = "round"; for (const p of P) g.stroke(p);
  g.fillStyle = L.skin; for (const p of P) g.fill(p);
  if (shape >= 1 && shape <= 3) { g.lineWidth = 3; g.beginPath(); for (const i of [-1, 0, 1]) { g.moveTo(30, i * 13 - 4); g.lineTo(30, i * 13 + 4); } g.stroke(); }
  g.restore();
}
function phone(g, L, hx, hy, st, time) {      // held up in front of him; we see its back
  g.save(); g.translate(hx + 6, hy - 46); g.rotate((-7 + st.buzz * Math.sin(time * 75) * 4.5) * RAD);
  g.fillStyle = L.skin; g.strokeStyle = L.skinD; g.lineWidth = 6; g.beginPath(); g.ellipse(-4, 46, 34, 30, 0, 0, TAU); g.stroke(); g.fill();
  if (st.buzz > 0.02) { g.shadowColor = CORAL; g.shadowBlur = 46 * st.buzz; }
  rr(g, -37, -68, 74, 134, 15); g.fillStyle = "#241D1A"; g.fill(); g.shadowBlur = 0; g.strokeStyle = "rgba(255,246,233,.3)"; g.lineWidth = 2.5; g.stroke();
  rr(g, -29, -60, 27, 27, 8); g.fillStyle = "#3C322D"; g.fill(); g.fillStyle = "#120E0C"; for (const [cx, cy] of [[-21, -52], [-10, -41]]) { g.beginPath(); g.arc(cx, cy, 5, 0, TAU); g.fill(); }
  g.fillStyle = L.skin; g.strokeStyle = L.skinD; g.lineWidth = 5;
  g.beginPath(); g.ellipse(35, 24, 10, 19, -0.2, 0, TAU); g.stroke(); g.fill();
  for (const y of [10, 28, 46]) { g.beginPath(); g.ellipse(-36, y, 11, 7.5, 0, 0, TAU); g.stroke(); g.fill(); }
  g.restore();
}
function arm(g, L, side, S, T, el, shape, st, time) {
  const E = elbow(S, T, el, side), vx = T[0] - E[0], vy = T[1] - E[1], vd = Math.hypot(vx, vy) || 1, ux = vx / vd, uy = vy / vd, ang = Math.atan2(uy, ux);
  g.fillStyle = L.topD; limb(g, S[0], S[1], E[0], E[1], 76, 68); limb(g, E[0], E[1], T[0], T[1], 68, 60);      // a darker edge, so a sleeve reads against the body
  g.fillStyle = L.top; limb(g, S[0], S[1], E[0], E[1], 67, 59); limb(g, E[0], E[1], T[0], T[1], 59, 51);
  const turn = side > 0 ? st.rt : st.lt; let ha = ang;
  if (turn > 0.01) { let d = (side > 0 ? 0 : Math.PI) - ang; while (d > Math.PI) d -= TAU; while (d < -Math.PI) d += TAU; ha = ang + d * turn; }
  const hx = T[0] + Math.cos(ha) * 24, hy = T[1] + Math.sin(ha) * 24;
  if (side < 0 && st.phone > 0.5) phone(g, L, hx, hy, st, time); else hand(g, L, hx, hy, ha, Math.round(shape), side);
  g.save(); g.translate(T[0], T[1]); g.rotate(ang); rr(g, -14, -30, 22, 60, 8); g.fillStyle = L.topD; g.fill(); g.restore();      // the cuff
}
function arms(g, L, st, shy, time) { arm(g, L, 1, [132, 188 + shy], [st.rx, st.ry], st.re, st.rh, st, time); arm(g, L, -1, [-132, 188 + shy], [st.lx, st.ly], st.le, st.lh, st, time); }
function laptop(g, st) {
  const y = st.lapY;
  g.save(); g.globalAlpha = Math.min(1, st.laptop);
  rr(g, -198, y + 214, 396, 18, 9); g.fillStyle = "#4A413B"; g.fill();
  rr(g, -174, y, 348, 222, 18); g.fillStyle = "#3A322D"; g.fill(); g.strokeStyle = "rgba(255,246,233,.4)"; g.lineWidth = 3; g.stroke();
  g.strokeStyle = "rgba(255,246,233,.8)"; g.lineWidth = 6.5; g.beginPath(); g.arc(0, y + 112, 15, 0, TAU); g.stroke();
  g.fillStyle = "rgba(255,246,233,.8)"; g.beginPath(); g.arc(0, y + 84, 6, 0, TAU); g.fill(); g.fillStyle = CORAL; g.beginPath(); g.arc(0, y + 142, 4.6, 0, TAU); g.fill();
  g.restore();
}

// ---- one figure
function stand(g, st) { g.translate(st.x, st.y + st.bob * st.s); g.scale(st.s, st.s); g.translate(0, 640); g.rotate(st.lean * RAD); g.translate(0, -640); }
function crane(g, st) { g.translate(st.turn * 6, st.pitch * 5); g.translate(0, 104); g.rotate((st.tilt + st.sway) * RAD); g.translate(0, -104); }
function draw(g, who, st, time) {
  const L = LOOK[who], josh = who === "josh", shy = -st.shy * 14 + Math.sin(time * 1.7 + (josh ? 0 : 2.1)) * 1.6;
  const blink = (time + (josh ? 0.4 : 1.9)) % (josh ? 3.4 : 2.9), eyes = Object.assign({}, st, { lid: st.lid * (blink < 0.14 && st.eye < 1.05 ? Math.abs(blink / 0.07 - 1) : 1) });
  g.save(); stand(g, st); g.lineCap = "round"; g.lineJoin = "round";
  (josh ? hoodie : overshirt)(g, L, shy);
    neck(g, L);
  (josh ? hoodieFront : overshirtFront)(g, L);
  if (st.back >= 0.5) arms(g, L, st, shy, time);      // hands clasped behind the head
  g.save(); crane(g, st); head(g, L, who, eyes); g.restore();
  if (josh && st.hp < 0.5) {      // headphones round his neck: the band goes up behind it
    g.strokeStyle = CORAL; g.lineWidth = 13; g.lineCap = "butt";
    for (const m of [-1, 1]) { g.beginPath(); g.moveTo(m * 66, 170); g.quadraticCurveTo(m * 64, 124, m * 28, 110); g.stroke(); }
    g.lineCap = "round"; cup(g, -70, 192, 14, 52, 64); cup(g, 70, 192, -14, 52, 64);
  }
  if (st.back < 0.5) arms(g, L, st, shy, time);
  if (josh && st.pocket > 0.5) { pocketPath(g); g.fillStyle = L.top; g.fill(); g.strokeStyle = L.topD; g.lineWidth = 5; g.stroke(); }      // hands in the pocket
  if (st.laptop > 0.02) laptop(g, st);
  g.restore();
}
function extras(g, who, st, time) {      // sweat, the lines of someone at the end of his rope, and the music in his ears
  if (st.sweat === 0 && st.mark < 0.02 && st.notes < 0.02) return;
  g.save(); g.globalAlpha = st.a; stand(g, st); crane(g, st); g.lineCap = "round";
  if (st.sweat !== 0) {
    const m = Math.sign(st.sweat), q = (time * 0.9) % 1;
    g.save(); g.globalAlpha = st.a * Math.abs(st.sweat) * Math.sin(q * Math.PI); g.translate(m * 66, -74 + q * 54); g.fillStyle = "#BFE6FB";
    g.beginPath(); g.moveTo(0, -15); g.bezierCurveTo(10, -3, 11, 8, 0, 12); g.bezierCurveTo(-11, 8, -10, -3, 0, -15); g.fill(); g.restore();
  }
  if (st.mark > 0.02) {
    g.strokeStyle = CORAL; g.lineWidth = 8; g.globalAlpha = st.a * st.mark;
    for (const m of [-1, 1]) for (const a of [-0.25, 0.25, 0.75]) { const c = Math.cos(a - 1.35) * m, s2 = Math.sin(a - 1.35), r0 = 150 + 6 * Math.sin(time * 14 + a * 5); g.beginPath(); g.moveTo(c * r0, s2 * r0 + 10); g.lineTo(c * (r0 + 30), s2 * (r0 + 30) + 10); g.stroke(); }
  }
  if (st.notes > 0.02) {
    g.fillStyle = CORAL; g.font = "700 46px -apple-system, 'Apple Symbols', 'Helvetica Neue', sans-serif"; g.textAlign = "center";
    for (let i = 0; i < 3; i++) { const q = (time * 0.62 + i / 3) % 1; g.globalAlpha = st.a * st.notes * Math.sin(q * Math.PI); g.fillText(i % 2 ? "\u266A" : "\u266B", -st.light * (112 + 26 * q + 9 * Math.sin(q * 9 + i)), 20 - 150 * q); }
  }
  g.restore();
}

// ---- lit and laid on the stage: the far side falls into shade, the body into the dark below, and the near edge catches the light
let oc = null, og = null, rc = null, rg = null;
function render(ctx, who, st, time) {
  if (st.a < 0.01) return;
  const W = ctx.canvas.width, H = ctx.canvas.height, s = st.s;
  if (!oc || oc.width !== W || oc.height !== H) { oc = document.createElement("canvas"); rc = document.createElement("canvas"); oc.width = rc.width = W; oc.height = rc.height = H; og = oc.getContext("2d"); rg = rc.getContext("2d"); }
  const bx = Math.max(0, Math.floor(st.x - 470 * s)), by = Math.max(0, Math.floor(st.y - 330 * s)), bw = Math.min(W, Math.ceil(st.x + 470 * s)) - bx, bh = Math.min(H, Math.ceil(st.y + 860 * s)) - by;
  if (bw <= 0 || bh <= 0) return;
  og.setTransform(1, 0, 0, 1, 0, 0); og.globalCompositeOperation = "source-over"; og.globalAlpha = 1; og.clearRect(bx, by, bw, bh);
  draw(og, who, st, time);
  og.setTransform(1, 0, 0, 1, 0, 0); og.globalCompositeOperation = "source-atop";
  let gr;
  if (st.glow > 0.01) { gr = og.createRadialGradient(st.x, st.y + 300 * s, 10, st.x, st.y + 300 * s, 430 * s); gr.addColorStop(0, `rgba(206,228,255,${(0.34 * st.glow).toFixed(3)})`); gr.addColorStop(1, "rgba(206,228,255,0)"); og.fillStyle = gr; og.fillRect(bx, by, bw, bh); }
  gr = og.createLinearGradient(st.x + st.light * 110 * s, 0, st.x - st.light * 210 * s, 0); gr.addColorStop(0, "rgba(10,8,7,0)"); gr.addColorStop(1, "rgba(10,8,7,.45)"); og.fillStyle = gr; og.fillRect(bx, by, bw, bh);
  gr = og.createLinearGradient(0, st.y + 250 * s, 0, st.y + 780 * s); gr.addColorStop(0, "rgba(10,8,7,0)"); gr.addColorStop(1, "rgba(10,8,7,.66)"); og.fillStyle = gr; og.fillRect(bx, by, bw, bh);
  if (st.dim > 0.005) { og.fillStyle = `rgba(10,8,7,${st.dim.toFixed(3)})`; og.fillRect(bx, by, bw, bh); }
  if (st.cut < 1500) { og.globalCompositeOperation = "destination-out"; gr = og.createLinearGradient(0, st.y + (st.cut - 150) * s, 0, st.y + st.cut * s); gr.addColorStop(0, "rgba(0,0,0,0)"); gr.addColorStop(1, "rgba(0,0,0,1)"); og.fillStyle = gr; og.fillRect(bx, by, bw, bh); }
  rg.setTransform(1, 0, 0, 1, 0, 0); rg.globalCompositeOperation = "source-over"; rg.clearRect(bx, by, bw, bh); rg.drawImage(oc, bx, by, bw, bh, bx, by, bw, bh);
  rg.globalCompositeOperation = "destination-out"; rg.drawImage(oc, bx, by, bw, bh, bx - st.light * 6.5 * s, by + 2.5 * s, bw, bh);
  rg.globalCompositeOperation = "source-in"; rg.fillStyle = "#FF6240"; rg.fillRect(bx, by, bw, bh);
  ctx.save(); ctx.globalAlpha = st.a;
  gr = ctx.createRadialGradient(st.x, st.y + 60 * s, 30 * s, st.x, st.y + 60 * s, 380 * s); gr.addColorStop(0, "rgba(255,75,43,.13)"); gr.addColorStop(1, "rgba(255,75,43,0)"); ctx.fillStyle = gr; ctx.fillRect(bx, by, bw, bh);
  ctx.drawImage(oc, bx, by, bw, bh, bx, by, bw, bh);
  ctx.globalAlpha = st.a * st.rim; ctx.drawImage(rc, bx, by, bw, bh, bx, by, bw, bh);
  ctx.restore();
  extras(ctx, who, st, time);
}

window.Cast = { render, rest, mix, at, REST, LOOK };
})();
