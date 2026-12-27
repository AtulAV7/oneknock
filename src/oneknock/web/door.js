// door.js: the front door. Every person is a painted door with a brass knocker, drawn live by the graphics chip.
// One picture does all of it: up close it is one door, and from further back a whole wall of them, because the same
// door repeats and each reads its paint and its light from a small table.
//
//   const d = await Doors.on(canvas, {...})   null when the browser can't draw it; the page then keeps its plain colours
//   d.to({ x, y, far, ... }, ms)              move the eye, or change what the doors are doing (see VIEW)
//   d.door(col, row, { paint, light, ... }, ms)
//   d.lift(angle), d.drop(), d.knock(), d.refuse()    the ring on the door named by `here`; d.on("strike", f) hears it, and "rest" says it is still again
//
// The door is worked out once when the page opens, into two pictures: which way each point faces and how much light
// reaches it, and what it is made of. A frame only has to light those, so a wall of two hundred doors moves smoothly on a
// phone. Nothing is drawn while nothing changes: at rest the last picture is sharpened over a few frames and left.
"use strict";
window.Doors = (() => {
  const PAINTS = {
    pillar: "#c9200f", bottle: "#0c5239", prussian: "#0f3a75", canary: "#f2a900", plum: "#5a1a47", duckegg: "#7cb8b2",
    oxblood: "#64131a", teal: "#075e6c", rose: "#e8909a", railings: "#24303e", aubergine: "#38215a", tangerine: "#ea5f14",
  };
  const NAMES = Object.keys(PAINTS);
  const linear = (hex) => [1, 3, 5].map((i) => { const v = parseInt(hex.slice(i, i + 2), 16) / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });

  // ---- the pieces every shader shares. Lengths are metres; a door is 0.91 wide and 2.07 tall.
  const VERT = `#version 300 es
in vec2 p; void main() { gl_Position = vec4(p, 0., 1.); }`;
  const HEAD = `#version 300 es
precision highp float; precision highp sampler2D;
const vec2 CELL = vec2(1.64, 3.34), LOW = vec2(-.82, -.34);
const float AW = .52, AH = 2.18, FACE = -.080, PI = 3.14159265;      // the opening's half width, where its arch begins, the door's face
float hash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f); return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y); }
float fbm(vec2 p) { float a = .5, s = 0.; for (int i = 0; i < 4; i++) { s += a * noise(p); p = p * 2.03 + 7.1; a *= .5; } return s; }
float box2(vec2 p, vec2 b) { vec2 d = abs(p) - b; return length(max(d, 0.)) + min(max(d.x, d.y), 0.); }
float box3(vec3 p, vec3 b, float r) { vec3 d = abs(p) - b + r; return length(max(d, 0.)) + min(max(d.x, max(d.y, d.z)), 0.) - r; }
mat2 rot(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
float graze(float d) { return pow(clamp(1. - d, 0., 1.), 5.); }
float arch(vec2 p) { return min(box2(p - vec2(0., AH * .5 - .5), vec2(AW, AH * .5 + .5)), length(p - vec2(0., AH)) - AW); }
// a direction (how far round, how steep) and its place in the picture of the street, which has more room for what is straight ahead
vec2 placed(vec2 a) { a.y -= .05; return .5 + .5 * a * vec2(1.509, 1.32) / (abs(a) + vec2(.8, .5)); }
vec2 ahead(vec2 u) { u = (u * 2. - 1.) / vec2(1.509, 1.32); return u * vec2(.8, .5) / (1. - abs(u)) + vec2(0., .05); }
`;

  // ---- once: one doorway seen square on. First picture: facing (x, y), how open to the sky, how much sun. Second: how
  // much of each point is paint, white timber, brass and glass; the rest is wall.
  const BAKE = HEAD + `
layout(location = 0) out vec4 oFace; layout(location = 1) out vec4 oStuff;
uniform vec2 uRes, uCols; uniform vec4 uRows[3]; uniform vec3 uSun; uniform float uBare;
float inset(vec2 p) {
  float d = -1.;
  for (int i = 0; i < 3; i++) {
    vec4 r = uRows[i]; bool two = uCols.x > 1.5;
    vec2 c = vec2(two ? (r.z + r.w) * .5 : 0., (r.x + r.y) * .5), h = vec2(two ? (r.w - r.z) * .5 : r.w, (r.y - r.x) * .5);
    d = max(d, -box2(vec2(two ? abs(p.x) : p.x, p.y) - c, h));
  }
  return d;
}
// a panel: a bead round its edge, a sunk margin, and a slope up to the raised field
float relief(float d) { return .009 * smoothstep(-.013, .0, d) * smoothstep(.024, .007, d) - .021 * smoothstep(.013, .032, d) + .0165 * smoothstep(.047, .098, d); }
vec2 U(vec2 a, float d, float m) { return d < a.x ? vec2(d, m) : a; }
vec2 map(vec3 p) {
  float a = arch(p.xy), band = abs(fract(p.y / .4175 + .5) - .5) * .4175;
  vec2 r = vec2(max(p.z + .013 * smoothstep(.015, .004, band), -max(a, -p.y - .04)), 0.);
  float f = max(length(max(vec2(abs(a - .058) - .050, abs(p.z) - .034), 0.)) - .008, -p.y);              // the architrave
  f = min(f, max(length(max(vec2(abs(a - .098) - .012, abs(p.z) - .052), 0.)) - .008, -p.y));
  r = U(r, f, 1.);
  vec2 k = p.xy - vec2(0., AH + AW + .075); r = U(r, box3(vec3(k.x / (1. + k.y * 1.6), k.y, p.z), vec3(.058, .098, .072), .010), 1.);      // its keystone
  r = U(r, box3(vec3(abs(p.x) - .492, p.y - 1.05, p.z + .085), vec3(.030, 1.1, .040), .006), 1.);        // the frame, and the bar over the door
  r = U(r, box3(p - vec3(0., AH - .055, -.062), vec3(.53, .055, .052), .010), 1.);
  vec2 g = p.xy - vec2(0., AH);
  r = U(r, max(p.z + (g.y > -.03 ? .108 : .13), a), 4.);                                                // the glass, and bars that fan out over it
  if (g.y > -.06) {
    float len = length(g), an = atan(g.x, max(g.y, .0001)), st = PI / 6.; an = mod(an + st * .5, st) - st * .5;
    float b = max(abs(len * sin(an)) - .0085, .150 - len); b = min(b, abs(len - .158) - .0085); b = min(b, abs(len - (AW - .012)) - .014);
    r = U(r, max(max(b, abs(p.z + .098) - .020), -g.y - .02), 1.);
  }
  r = U(r, box3(p - vec3(0., 1.040, FACE - .025), vec3(.457, 1.030, .025), .004) * .8 - relief(inset(p.xy)) * .8, 2.);      // the door
  float plate = box3(p - vec3(0., .905, FACE), vec3(.135, .034, .012), .010);                            // the letter plate and its flap
  plate = max(plate, -box3(p - vec3(0., .905, FACE + .014), vec3(.112, .0165, .006), .004));
  if (uBare < .5) r = U(r, min(plate, box3(p - vec3(0., .905, FACE + .003), vec3(.110, .0150, .006), .004)), 3.);
  r = U(r, box3(p - vec3(0., -.045, .06), vec3(.70, .045, .150), .008), 5.);                             // the step
  return r;
}
void main() {
  vec2 c = LOW + gl_FragCoord.xy / uRes * CELL;
  float z = .24; vec2 h = vec2(0.);
  for (int i = 0; i < 60; i++) { h = map(vec3(c, z)); if (h.x < .0002) break; z -= h.x * .85; }
  vec3 p = vec3(c, z); const vec2 k = vec2(1, -1); const float e = .0011;
  vec3 n = normalize(k.xyy * map(p + k.xyy * e).x + k.yyx * map(p + k.yyx * e).x + k.yxy * map(p + k.yxy * e).x + k.xxx * map(p + k.xxx * e).x);
  float s = 1., t = .010;
  for (int i = 0; i < 26; i++) { vec3 q = p + n * .003 + uSun * t; if (q.z > .22) break; float d = map(q).x; s = min(s, 15. * d / t); t += clamp(d, .008, .07); if (s < .01) break; }
  s = mix(clamp(s, 0., 1.), 1., smoothstep(.68, .82, c.x));      // the shadow of the step fades out before the next house, where it would stop at a line
  float o = 0., w = 1.; for (int i = 1; i <= 4; i++) { float d = .013 * float(i * i); o += (d - map(p + n * d).x) * w; w *= .62; }
  oFace = vec4(n.xy * .5 + .5, clamp(1. - 3.4 * o, 0., 1.), smoothstep(0., 1., s));
  int m = int(h.y + .5);
  oStuff = vec4(m == 2, m == 1, m == 3, m == 4);
}`;

  // ---- once, and again when the sky changes: what paint and brass reflect. Behind you, across the road, is another terrace:
  // sash windows, some of them lit with their curtains half drawn, a painted door to each house, and two street lamps.
  const STREET = HEAD + `
out vec4 o; uniform vec2 uRes; uniform vec3 uSun, uSunC, uSkyC; uniform float uNight;
float line(float d, float r, float e) { return smoothstep(r + e, r - e, abs(d)) * min(1., 2. * r / e); }
void main() {
  vec2 a = ahead(gl_FragCoord.xy / uRes), e = fwidth(a) * .7; float az = a.x, h = a.y, m = max(e.x, e.y);
  float cloud = fbm(vec2(az * 2.2 + 3., h * 3.4));
  vec3 c = mix(mix(vec3(1.7, 1.75, 1.82), vec3(.30, .20, .34), uNight), uSkyC * 2.8, smoothstep(.1, 1.3, h)) * (1. + 1.2 * (1. - uNight) * smoothstep(.45, .8, cloud));
  float no = round(az / .36), x = az - no * .36, bay = clamp(round(x / .115), -1., 1.), wx = x - bay * .115, party = .18 - abs(x);      // which house, and which window of its three
  vec3 own = vec3(hash(vec2(no, 3.)), hash(vec2(no, 8.)), hash(vec2(no, 5.)));
  float roof = .250 + .045 * own.x, top = mix(roof, .335 + .020 * step(.35, fract(party * 100.)), smoothstep(.030 + e.x, .030 - e.x, party));      // chimneys stand on the walls between
  vec3 wall = mix(mix(vec3(.66, .64, .61), vec3(.50, .40, .34), step(.6, own.y) * step(-.045, h)), vec3(.050, .060, .110) * (.75 + .5 * own.y), uNight);
  wall *= 1. + .35 * (line(h + .045, .005, e.y) + line(h - roof + .010, .008, e.y));
  vec3 white = mix(vec3(.82, .81, .78), vec3(.105, .115, .175), uNight);
  if (h < -.045 && bay == (own.z < .5 ? -1. : 1.)) {
    vec2 q = vec2(wx, h + .086); float r = length(q), d = q.y > 0. ? r - .027 : box2(q + vec2(0., .06), vec2(.027, .06)), an = atan(q.x, max(q.y, .0001));
    vec3 paint = own.x < .25 ? vec3(.62, .02, .01) : own.x < .5 ? vec3(.01, .17, .09) : own.x < .75 ? vec3(.02, .07, .34) : vec3(.82, .47, .04);
    vec3 fan = mix(vec3(.11, .13, .16), vec3(2.6, 1.65, .75) * (.25 + .75 * step(.3, own.y)), uNight);
    vec3 in1 = q.y > .003 ? mix(fan, white, .85 * line(sin(an * 3.) * r / 3., .0012, m)) : q.y > -.005 ? white : paint * mix(.6, .06, uNight);
    wall = mix(mix(wall, white, smoothstep(m, -m, d - .008)), in1, smoothstep(m, -m, d));
  } else {
    vec2 q = h < -.045 ? vec2(-.112, .044) : h < .118 ? vec2(.036, .060) : vec2(.180, .036), w = vec2(wx, h - q.x), t = w;
    float k = hash(vec2(no * 3. + bay, q.x * 50.)), j = hash(vec2(k * 31., no)), lit = step(.46, k) * uNight; t -= vec2((j - .5) * .03, -.010);
    vec3 room = mix(vec3(2.7, 1.50, .58), vec3(2.3, 1.70, 1.0), j) * (.50 + .75 * exp(-dot(t, t) * 1600.));
    room *= mix(vec3(1.), j < .5 ? vec3(.40, .15, .09) : vec3(.52, .42, .28), smoothstep(-m, m, abs(wx) - .027 + .016 * smoothstep(-.6, 1., w.y / q.y) * (.4 + j)));      // the curtains
    vec3 dark = mix(vec3(.09, .11, .14) + .12 * smoothstep(-1., 1., w.y / q.y), vec3(.028, .036, .066), uNight);
    float bars = max(max(line(abs(wx) - .009, .0015, e.x), line(w.y, .0026, e.y)), line(abs(w.y) - q.y * .5, .0015, e.y));
    wall = mix(wall, white, .9 * smoothstep(m, -m, box2(w, vec2(.034, q.y + .007))));
    wall = mix(wall, mix(mix(dark, room, lit), white * (1. - .5 * lit), bars * .85), smoothstep(m, -m, box2(w, vec2(.027, q.y))));
  }
  c = mix(wall, c, smoothstep(top - e.y, top + e.y, h));
  c = mix(mix(vec3(.28, .28, .29), vec3(.03, .035, .06), uNight) * (1. + .5 * step(-.235, h)), c, smoothstep(-.200 - e.y, -.200 + e.y, h));
  vec2 l = vec2(abs(az - .07) - .59, h - .075); float far = length(l);
  c = mix(c, vec3(.02), max(line(l.x, .0035, e.x) * step(h, .062) * step(-.21, h), (1. - uNight) * smoothstep(m, -m, box2(l, vec2(.009, .015)))));
  c += uNight * (vec3(9., 6.2, 3.) * exp(-far * far * 5200.) + vec3(.55, .36, .16) * exp(-far * 22.));
  vec3 d = normalize(vec3(sin(az), h, cos(az))); float sun = max(dot(d, uSun), 0.);
  o = vec4(c + uSunC * (.5 * pow(sun, 40.) + 9. * pow(sun, 900.)), 1.);
}`;

  // ---- every frame
  const LOOK = HEAD + `
out vec4 outColor;
uniform vec2 uRes, uJit, uLean, uHere; uniform vec4 uEdge; uniform vec3 uEye, uSun, uSunC, uSkyC, uGround, uRoom, uPaint[12]; uniform float uTan, uFine, uPin, uWall, uWords; uniform vec2 uKnob;
uniform vec4 uRing, uSign;                 // the ring's angle, seconds since it struck, how far the door is open, light in the room
uniform sampler2D uFace, uStuff, uFace2, uStuff2, uStreet, uDoors, uGold, uNoise;    // the second pair is the one door that carries lettering

vec4 table(vec2 id) { vec2 n = vec2(textureSize(uDoors, 0)); return texture(uDoors, (mod(id + floor(n * .5), n) + .5) / n); }
// soft cloudy noise, and fine grain; both about nought
float cloudy(vec2 p) { return texture(uNoise, p * .11).r - .5; }
float grainy(vec2 p) { return texture(uNoise, p * .034).g - .5; }
vec3 street(vec3 d, float blur) {
  vec2 a = vec2(atan(d.x, max(d.z, .001)), d.y / max(length(d.xz), .001));
  vec3 c = textureLod(uStreet, clamp(placed(a), .002, .998), blur * 7.).rgb;
  vec2 y = vec2(a.x - uLean.x * .30, a.y + .10); float b = .03 + blur * .3;                                // and you, standing close
  float you = min(length((y - vec2(0., .10)) * vec2(1., .82)) - .060, box2(y - vec2(0., -.22), vec2(.115, .20)) - .05);
  return c * (1. - .60 * smoothstep(.05 + b, -.04 - b, you));
}
// The brass that stands out from the door, in the proportions of the mark: a stud, a ring that hangs from it, what it
// strikes. The point is measured from the stud, on the door's face. Then the knob, its neck and the plate behind it.
float brass(vec3 p, float swing) {
  float b = min(length(p - vec3(0., 0., .020)) - .033, max(length(p + vec3(0., 0., .040)) - .066, -p.z));
  vec3 s = p - vec3(0., -.006, .036); s.yz = rot(swing) * s.yz; s.y += .115;
  b = min(b, length(vec2(length(s.xy) - .082, s.z)) - .0185);
  return min(b, length(p - vec3(0., -.216, -.006)) - .026);
}
float knob(vec3 p) {
  vec2 q = vec2(length(p.xy) - .030, abs(p.z) - .003); float plate = length(max(q, 0.)) + min(max(q.x, q.y), 0.) - .004;
  return min(plate, min(length(p - vec3(0., 0., .050)) - .029, max(length(p.xy) - .012, abs(p.z - .02) - .03)));
}

struct Lit { vec3 sun, sky, lamp; vec4 tab; vec3 tint; };
vec2 W0; float PX;                   // where on the whole wall this point is, and how much of it one dot of the screen covers
vec3 spill(vec2 w) {
  vec2 q = w - uHere * CELL - vec2(-.05, 1.04); float d = max(box2(q, vec2(.40, 1.03)), 0.);
  return vec3(1., .66, .32) * uRing.w * min(uRing.z * 1.6, 1.) * (.22 * exp(-3.2 * d) + .10 * exp(-1.1 * d));
}
// bend: how sharply the brass curves: a thin ring shrinks the whole street into a few dots, so it is read already blended
vec3 brassy(vec3 n, vec3 v, vec2 c, float occ, float sun, Lit l, vec3 paint, float bend) {
  float old = clamp((1. - occ) * 1.3 + .10 * (cloudy(c * 40.) + .5), 0., 1.);
  vec3 f0 = mix(vec3(1., .67, .24), vec3(.36, .17, .04), old * .75), r = reflect(-v, n);
  vec3 e = r.z > 0. ? street(r, max(.22 + .16 * old, (log2(max(PX * bend * 800., 1.)) - 1.4) / 7.)) : mix(paint * (l.sun * .25 + l.sky * .7) * mix(1., .40, -r.z), street(vec3(r.xy, -r.z), .45), .07 + .93 * graze(-r.z));      // the door, a mirror itself where it is seen edge on
  float nh = max(dot(n, normalize(uSun + v)), 0.);
  return e * (f0 + (1. - f0) * graze(max(dot(n, v), .14))) * (.32 + .68 * occ) + l.sun * sun * f0 * (5. * pow(nh, 260.) + .22 * pow(nh, 14.)) + f0 * (l.sky * .14 + l.lamp * 1.4);
}

// The lamp over the door as brass shows it: a broad bright patch, for a whole fanlight is glowing.
vec3 lampOn(vec3 p, vec3 n, vec3 v, Lit l) {
  vec3 d = vec3(0., AH + .16, .14) - p; float far = dot(d, d); d *= inversesqrt(far);
  return l.tint * l.tab.y * uPin * (.45 * max(dot(n, d), 0.) + 1.7 * pow(max(dot(reflect(-v, n), d), 0.), 4.)) / (.22 + 1.3 * far);
}

// One point of a doorway: what it is, how it faces, and so what colour it is.
vec3 at(vec2 c, vec2 dx, vec2 dy, vec2 id, vec3 v, bool deep, bool here, Lit l, vec3 paint, float turn) {
  vec2 u = (c - LOW) / CELL, gx = dx / .914, gy = dy / .914; dx /= CELL; dy /= CELL;
  bool sign = uSign.w > .5 && uSign.z > .001 && id.y == 0. && id.x >= 0. && id.x < uSign.w;
  vec4 f = textureGrad(uFace, u, dx, dy), m = textureGrad(uStuff, u, dx, dy); if (sign) { f = mix(f, textureGrad(uFace2, u, dx, dy), uSign.z); m = mix(m, textureGrad(uStuff2, u, dx, dy), uSign.z); }
  vec3 n = vec3(f.xy * 2. - 1., 0.); n.z = sqrt(max(1. - dot(n.xy, n.xy), .02)); n = normalize(n);
  if (turn > 0.) n.xz = rot(turn) * n.xz;
  float occ = f.z, sun = max(dot(n, uSun), 0.) * f.w;
  vec3 lp = vec3(0., AH + .10, .16) - vec3(c, deep ? FACE : 0.); float ld = dot(lp, lp);
  l.lamp = l.tint * l.tab.y * uPin * max(dot(n, normalize(lp)), 0.) / (.12 + 3.6 * ld) * smoothstep(.82, .50, abs(c.x)) * smoothstep(-.34, .10, c.y) * smoothstep(3., 2.66, c.y);
  vec3 col = vec3(0.); float wall = 1. - dot(m, vec4(1));
  vec2 kp = c - vec2(0., uWall);                                         // where the knocker hangs
  float near = 0.;
  vec3 toRing = vec3(0., -.105, .04) - vec3(kp, 0.); float along = max(dot(toRing, uSun), 0.);
  if (m.x > .004 && turn == 0. && length(toRing - uSun * along) < .215) {        // the ring's own shadow, live
    float s = 1., t = .006, swing = here ? uRing.x : 0.;
    for (int i = 0; i < 14; i++) { vec3 q = vec3(kp, .001) + uSun * t; if (q.z > .20) break; float d = brass(q, swing); s = min(s, 16. * d / t); t += clamp(d, .006, .05); if (s < .01) break; }
    sun *= smoothstep(0., 1., s); occ *= 1. - .45 * exp(-max(brass(vec3(kp, .002), swing), 0.) * 38.);
  }
  vec2 kq = c - uKnob;
  if (abs(kq.x) < .14 && abs(kq.y) < .14 && m.x + m.z > .1) { float s = 1., t = .006; for (int i = 0; i < 8; i++) { float d = knob(vec3(kq, .004) + uSun * t); s = min(s, 14. * d / t); t += clamp(d, .008, .05); } sun *= smoothstep(0., 1., s); }
  if (m.x > .004) {                                                       // lacquer
    vec2 g = c + id * 3.7; float g1 = grainy(vec2(g.x * 150., g.y * 5.)) * uFine, g2 = cloudy(g * vec2(5., 2.6));
    vec3 s = n; s.xy += vec2(g2 * .018, g2 * .011);                        // brushed on by hand, and not quite flat
    if (here && uRing.y < 2.6) { vec2 w = c - vec2(0., uWall - .216); float r = length(w), q = r - uRing.y * 1.3; s.xy += w / max(r, .02) * .11 * sin(q * 58.) * exp(-q * q * 26.) * exp(-uRing.y * 1.9); }
    vec3 z = normalize(s + vec3(g1 * .0011, 0., 0.)); s = normalize(s + vec3(g1 * .006, 0., 0.));
    float words = smoothstep(uWords + .06, uWords - .08, c.y), seen = mix(.13, .66, words);      // behind words the paint is deeper and the street only a haze
    paint *= 1. - .10 * words;
    float fr = .062 + .938 * graze(dot(z, v)), nh = max(dot(s, normalize(uSun + v)), 0.);
    vec3 k = paint * (l.sun * sun * .90 + l.sky * occ * .95 + l.lamp * 2.4) + street(reflect(-v, z), seen) * fr * (.35 + .65 * occ) * mix(1.15, .30, words);
    k += l.sun * sun * (fr * 14. * pow(nh, 900.) + .05 * pow(nh, 60.));
    if (sign && deep && abs(c.y - uSign.x) < uSign.y) {                    // gold leaf, with a dark shade to one side as a signwriter paints it
      vec2 gu = vec2((c.x + .457) / .914, (c.y - uSign.x) / uSign.y * .5 + .5);
      vec2 ga = vec2(gx.x, dy.y * CELL.y / (uSign.y * 2.)); vec4 q = textureGrad(uGold, gu, vec2(ga.x, 0.), vec2(0., ga.y));
      float e = clamp(length(ga) * 90., .02, .49), leaf = smoothstep(.5 - e, .5 + e, q.r) * uSign.z, dark = smoothstep(.5 - e, .5 + e, q.g) * (1. - leaf) * uSign.z;
      vec2 tile = floor(c * 12. + cloudy(c * 26.) * .10); float sheet = hash(tile) - .5, crease = cloudy(c * 46.);
      vec3 gn = normalize(s + vec3(sheet * .030 + crease * .10, crease * .12 + sheet * .02, 0.) + vec3(q.b - .5, q.a - .5, 0.) * 1.1 + vec3(c.x * .16, (c.y - uSign.x) / uSign.y * .30 + .02, 0.));
      vec3 F = vec3(1., .66, .20) * (1. + .12 * sheet), r = reflect(-v, gn); float gh = max(dot(gn, normalize(uSun + v)), 0.);
      vec3 far = street(r, .72); far = mix(far, vec3(dot(far, vec3(.30, .59, .11))), .8);      // gold keeps its own colour, whatever stands across the road
      vec3 gold = far * F * .88 + F * vec3(.95, .74, .50) * (l.sun * sun * .30 + l.sky * occ * .30 + l.lamp * 1.2) + l.sun * sun * F * (.55 * pow(gh, 30.) + 5. * pow(gh, 600.));
      k = mix(k, paint * .16 * (l.sun * sun + l.sky) + street(reflect(-v, z), seen) * fr * .7, dark * .92);
      k = mix(k, gold * (.55 + .45 * occ), leaf);
    }
    col += m.x * mix(k, vec3(dot(k, vec3(.30, .55, .15))) * .55, l.tab.w);
  }
  if (m.y > .004) col += m.y * (vec3(.80, .815, .81) * (l.sun * sun * .92 + l.sky * occ + l.lamp * 1.9) + street(reflect(-v, n), .45) * .035 * occ);
  if (m.z > .004) col += m.z * brassy(n, v, c, occ, sun, l, paint, 10.);
  if (m.w > .004) { float r = length(c - vec2(0., AH)); col += m.w * (street(reflect(-v, n), .10) * .085 + l.tint * l.tab.y * uPin * (2.6 * exp(-r * 2.6) + .75)); }
  if (wall > .004) { float grain = grainy(W0 * 60.) * uFine, wide = cloudy(W0 * 1.1); col += wall * uGround * (1. + .07 * grain + .12 * wide) * (l.sun * sun * .92 + l.sky * occ + l.lamp * 2.); }
  return col;
}

void main() {
  vec2 uv = (gl_FragCoord.xy + uJit - .5 * uRes) / uRes.y * 2.;
  float lean = .055 * min(uEye.z, 4.);
  vec3 ro = vec3(uEye.xy + uLean * lean, uEye.z), rd = normalize(vec3(uv * uTan, -1.)); rd = normalize(rd - vec3(uLean * lean / uEye.z, 0.));
  vec2 w0 = ro.xy + rd.xy * (ro.z / -rd.z), w1 = ro.xy + rd.xy * ((ro.z - FACE) / -rd.z);      // where it meets the wall, and the door behind it
  vec2 id = vec2(round(w0.x / CELL.x), floor((w0.y - LOW.y) / CELL.y)), c0 = w0 - id * CELL, c1 = w1 - id * CELL, dx = dFdx(w0), dy = dFdy(w0);
  bool blank = any(lessThan(id, uEdge.xy)) || any(greaterThan(id, uEdge.zw));
  float px = length(vec2(dx.x, dy.y)) * .75, a0 = max(arch(c0), -c0.y - .04), a1 = max(arch(c1), -c1.y - .04);
  bool here = all(lessThan(abs(id - uHere), vec2(.5)));
  Lit l; l.sun = uSunC; l.sky = uSkyC; l.tab = table(id); l.lamp = vec3(0.);
  l.tint = l.tab.z < .2 ? vec3(1., .60, .24) : l.tab.z < .45 ? vec3(1., .88, .64) : l.tab.z < .7 ? vec3(1., .08, .04) : vec3(.25, 1., .50);
  W0 = w0; PX = px;
  vec3 paint = uPaint[int(l.tab.x * 255. + .5) % 12], v = -rd, col = vec3(0.);
  if (blank) { l.tab = vec4(0.); vec3 k = at(vec2(LOW.x + .004, c0.y), dx, dy, id, v, false, false, l, paint, 0.); if (uRing.z > .001) k += spill(w0) * uGround * 1.4; outColor = vec4(clamp(k, 0., 24.), 1.); return; }
  float in0 = smoothstep(px, -px, a0);
  if (in0 < .999) col += (1. - in0) * at(c0, dx, dy, id, v, false, here, l, paint, 0.);
  if (in0 > .001) {
    vec3 k; float side = smoothstep(-px, px, a1);
    if (side > .001) {                                                    // the reveal: the thickness of the wall
      vec3 n = c1.y > AH ? vec3(-normalize(c1 - vec2(0., AH)), .1) : c1.y < 0. ? vec3(0., 1., .1) : vec3(-sign(c1.x), 0., .1);
      float d = clamp(a1 * 6., 0., 1.); k = vec3(.78, .80, .80) * (l.sun * max(dot(n, uSun), 0.) * .8 + l.sky * mix(.55, .95, d) + l.tint * l.tab.y * uPin * .5 * exp(-2.2 * max(AH - c1.y, 0.)));
    }
    if (side < .999) {
      vec3 q; float open = here ? uRing.z : 0.; bool leaf = box2(c1 - vec2(0., 1.04), vec2(.457, 1.03)) < 0.;
      vec3 o3 = vec3(ro.xy - id * CELL, ro.z), d3 = rd; vec2 cl = c1; bool gone = false;
      if (open > .001 && leaf) {                                          // a door standing open, and the room behind it
        const vec3 hinge = vec3(-.458, 0., FACE); o3 -= hinge; o3.xz = rot(-open) * o3.xz; o3 += hinge; d3.xz = rot(-open) * d3.xz;
        cl = o3.xy + d3.xy * ((o3.z - FACE) / -d3.z); gone = d3.z > -.001 || cl.x < -.458 || cl.x > .457;
        vec2 g = c1 - vec2(-.05, 1.30); float glow = exp(-dot(g, g) * 5.); q = uRing.w * (uRoom * (.95 + .55 * glow) + vec3(1., .82, .52) * .9 * glow * glow);
      } else open = 0.;
      if (!gone) {
        vec3 d = at(cl, dx, dy, id, v, true, here, l, paint, open);
        if (open > 0.) d += paint * vec3(1., .70, .36) * uRing.w * .22 * (cl.x + .46);
        vec2 kp = cl - vec2(0., uWall); vec3 ok = o3 - vec3(0., uWall, FACE);
        if (abs(kp.x) < .19 && kp.y > -.34 && kp.y < .17) {               // the knocker
          float swing = here ? uRing.x : 0., t = (ok.z - .27) / -d3.z, e1 = 1., best = 1., tb = t, near0 = min(.0004, px * .4); vec3 p;
          // reaching the metal covers the whole dot; passing close by covers some of it, which is what makes the edge smooth
          for (int i = 0; i < 48; i++) { p = ok + d3 * t; e1 = brass(p, swing); if (e1 < best) { best = e1; tb = t; } if (e1 < near0) { best = 0.; break; } if (p.z < .0) break; t += max(e1 * .92, px * .3); }
          float cover = smoothstep(px * .9, 0., best);
          if (cover > .002) {
            p = ok + d3 * tb;
            const vec2 k2 = vec2(1, -1); const float e = .0008;
            vec3 n = normalize(k2.xyy * brass(p + k2.xyy * e, swing) + k2.yyx * brass(p + k2.yyx * e, swing) + k2.yxy * brass(p + k2.yxy * e, swing) + k2.xxx * brass(p + k2.xxx * e, swing));
            float sh = 1., st = .012; for (int i = 0; i < 9; i++) { float b = brass(p + n * .003 + uSun * st, swing); sh = min(sh, 12. * b / st); st += clamp(b, .010, .05); }
            float occ = clamp(brass(p + n * .03, swing) / .03, .25, 1.) * clamp(.45 + p.z * 9., 0., 1.);
            if (open > 0.) n.xz = rot(open) * n.xz;
            l.lamp = lampOn(p + vec3(0., uWall, FACE), n, v, l);
            d = mix(d, brassy(n, v, kp, occ, max(dot(n, uSun), 0.) * smoothstep(0., 1., sh), l, paint, 54.), cover);
          }
        }
        vec2 kq = cl - uKnob;
        if (abs(kq.x) < .07 && abs(kq.y) < .07) {
          vec3 on = o3 - vec3(uKnob, FACE), p; float t = (on.z - .09) / -d3.z, e1 = 1., best = 1., tb = t, near0 = min(.0004, px * .4);
          for (int i = 0; i < 64; i++) { p = on + d3 * t; e1 = knob(p); if (e1 < best) { best = e1; tb = t; } if (e1 < near0) { best = 0.; break; } if (p.z < 0.) break; t += max(e1, px * .5); }
          float cover = smoothstep(px * .9, 0., best);
          if (cover > .002) {
            p = on + d3 * tb;
            const vec2 k3 = vec2(1, -1); const float e = .0012;
            vec3 n = normalize(k3.xyy * knob(p + k3.xyy * e) + k3.yyx * knob(p + k3.yyx * e) + k3.yxy * knob(p + k3.yxy * e) + k3.xxx * knob(p + k3.xxx * e));
            float sh = 1., st = .008; for (int i = 0; i < 6; i++) { float b = knob(p + n * .002 + uSun * st); sh = min(sh, 12. * b / st); st += clamp(b, .006, .03); }
            float occ = clamp(knob(p + n * .014) / .014, .3, 1.) * clamp(.62 + p.z * 8., 0., 1.);
            if (open > 0.) n.xz = rot(open) * n.xz;
            l.lamp = lampOn(p + vec3(uKnob, FACE), n, v, l);
            d = mix(d, brassy(n, v, kq, occ, max(dot(n, uSun), 0.) * smoothstep(0., 1., sh), l, paint, p.z > .009 ? 34. : length(p.xy) > .029 ? 230. : 12.), cover);
          }
        }
        q = open > 0. ? mix(q, d, smoothstep(.457, .450, cl.x)) : d;
      }
      k = side > .001 ? mix(q, k, side) : q;
      if (here && uRing.w > .001) { float gap = abs(box2(c1 - vec2(0., 1.04), vec2(.457, 1.03))); k += vec3(1., .66, .30) * uRing.w * .75 * exp(-gap * 46.) * (1. - side); }
    }
    col += in0 * k;
  }
  // light in the air in front of a lit fanlight, and what spills out of an open door
  col += l.tint * l.tab.y * uPin * .15 * exp(-7. * max(length(c0 - vec2(0., AH + .12)) - .32, 0.)) * smoothstep(.82, .60, abs(c0.x)) * smoothstep(3., 2.7, c0.y);
  if (uRing.z > .001 && !(here && in0 > .5)) col += spill(w0) * uGround * 1.4;
  outColor = vec4(clamp(col, vec3(0.), vec3(24.)), 1.);
}`;

  // ---- the bright parts, small, so they can be blurred into a glow; and the last step, from light to a screen's colours
  const BRIGHT = HEAD + `out vec4 o; uniform sampler2D uPic; uniform vec2 uRes, uPart; void main() { vec3 c = texture(uPic, gl_FragCoord.xy / uRes * uPart).rgb; float l = max(c.r, max(c.g, c.b)); o = vec4(c * smoothstep(1.1, 2.4, l), 1.); }`;
  const SHOW = HEAD + `out vec4 o; uniform sampler2D uPic, uGlow; uniform vec2 uRes, uPart; uniform float uExp, uBloom, uShade;
vec3 soft(vec2 u, float lod) { vec2 e = exp2(lod) / vec2(textureSize(uGlow, 0)) * .75; return (textureLod(uGlow, u + e * vec2(1, .4), lod).rgb + textureLod(uGlow, u + e * vec2(-.4, 1), lod).rgb + textureLod(uGlow, u + e * vec2(-1, -.4), lod).rgb + textureLod(uGlow, u + e * vec2(.4, -1), lod).rgb) * .25; }
void main() {
  vec2 u = gl_FragCoord.xy / uRes; vec3 c = texture(uPic, u * uPart).rgb;
  c += (soft(u, 1.) * .30 + soft(u, 2.) * .26 + soft(u, 3.) * .22 + soft(u, 4.) * .16 + soft(u, 5.) * .10) * uBloom;
  vec2 q = u - .5; c *= uExp * (1. - uShade * smoothstep(.25, .95, dot(q, q) * 2.2));
  c = (c * (2.51 * c + .03)) / (c * (2.43 * c + .59) + .14); c = pow(clamp(c, 0., 1.), vec3(1. / 2.2));
  o = vec4(c + (hash(gl_FragCoord.xy + .5) - .5) / 255., 1.);
}`;

  // What can be set, and what it is to begin with.
  const VIEW = {
    x: 0, y: 1.42, far: 1.62, tan: 0.30,                 // the eye: where, how far from the wall, and how wide it sees
    hereX: 0, hereY: 0, open: 0, room: 0,                // the door that is being knocked on, how far open, how bright inside
    night: 0, exposure: 0.80, bloom: 0.7, shade: 0.25,
  };
  const DAY = { sun: [2.5, 2.25, 1.9], sky: [0.40, 0.49, 0.60], ground: [0.60, 0.66, 0.68] };
  const DUSK = { sun: [0.055, 0.075, 0.17], sky: [0.040, 0.060, 0.150], ground: [0.40, 0.50, 0.62] };
  const SUN = [-0.46, 0.62, 0.64].map((v, i, a) => v / Math.hypot(...a));
  const PLAIN = { cols: 2, rows: [[0.20, 0.80, 0.065, 0.375], [1.01, 1.98, 0.065, 0.375], [5, 5.01, 0.1, 0.2]] };
  const FLAT = { cols: 2, rows: [[0.20, 0.80, 0.065, 0.375], [5, 5.01, 0.1, 0.2], [5, 5.01, 0.1, 0.2]] };      // smooth above, for lettering
  const BARE = { cols: 2, bare: true, rows: [[5, 5.01, 0.1, 0.2], [5, 5.01, 0.1, 0.2], [5, 5.01, 0.1, 0.2]] };           // smooth all over
  const LEAN = 0.055;
  // The light that ends up on the screen as this colour, once the last step has squeezed it: for a room the page then continues.
  const unshown = (hex, by) => linear(hex).map((y) => { y = Math.min(y, 0.94); const a = 2.51 - 2.43 * y, b = 0.03 - 0.59 * y; return (-b + Math.sqrt(b * b + 0.56 * a * y)) / (2 * a) / by; });
  const EASE = { out: (t) => 1 - (1 - t) ** 3, inout: (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2), line: (t) => t };
  const SCALES = [1, 0.8, 0.64, 0.5, 0.4];

  // The lettering, as four pictures in one: the letters, the dark shade beside them, and which way their rounded edges lean.
  function lettering(sign) {
    const W = 1536, H = Math.round(W * sign.half * 2 / 0.914), m = W / 0.914, cv = document.createElement("canvas"); cv.width = W; cv.height = H;
    const c = cv.getContext("2d", { willReadFrequently: true }); c.font = `${sign.cap * m / 0.8}px Doorstep`; c.textBaseline = "alphabetic"; c.fillStyle = "#fff";
    const base = H / 2 + sign.cap * m / 2, write = (dx, dy) => {
      c.textAlign = "right"; c.fillText(sign.left, W / 2 - sign.gap * m + dx, base + dy); c.textAlign = "left"; c.fillText(sign.right, W / 2 + sign.gap * m + dx, base + dy);
    };
    const read = () => { const d = c.getImageData(0, 0, W, H).data, o = new Float32Array(W * H); for (let i = 0; i < o.length; i++) o[i] = d[i * 4 + 3] / 255; c.clearRect(0, 0, W, H); return o; };
    const blur = (q, r, times = 2) => {      // with a box, along and then down, and over again
      const n = 2 * r + 1; let a = q, b = new Float32Array(q.length);
      for (let k = 0; k < times; k++) {
        for (let y = 0; y < H; y++) { let t = 0; const o = y * W; for (let x = -r; x < W; x++) { if (x + r < W) t += a[o + x + r]; if (x - r - 1 >= 0) t -= a[o + x - r - 1]; if (x >= 0) b[o + x] = t / n; } }
        const d = new Float32Array(q.length);
        for (let x = 0; x < W; x++) { let t = 0; for (let y = -r; y < H; y++) { if (y + r < H) t += b[(y + r) * W + x]; if (y - r - 1 >= 0) t -= b[(y - r - 1) * W + x]; if (y >= 0) d[y * W + x] = t / n; } }
        a = d;
      }
      return a;
    };
    write(0, 0); const fill = read(), round = blur(fill, 5, 4), edge = blur(fill, 1);
    for (let i = 1; i <= 15; i++) write(-i, i * 0.9); const dark = blur(read(), 1);
    const px = new Uint8Array(W * H * 4);
    for (let y = 1; y < H - 1; y++) for (let x = 1; x < W - 1; x++) {
      const i = y * W + x, o = ((H - 1 - y) * W + x) * 4;
      px[o] = edge[i] * 255; px[o + 1] = dark[i] * 255; px[o + 2] = 128 + (round[i - 1] - round[i + 1]) * 900; px[o + 3] = 128 + (round[i + W] - round[i - W]) * 900;
    }
    return { W, H, px };
  }

  // The sound, made on the spot: knuckles of brass on a hollow door, and a little of the street coming back.
  const sound = (() => {
    let c = null, out, quiet = false, rest = 0;
    try { quiet = localStorage.getItem("oneknock.sound") === "off"; } catch { /* a browser that keeps nothing */ }
    function ready() {
      if (!c) {
        const A = window.AudioContext || window.webkitAudioContext; if (!A) return false;
        c = new A(); out = c.createGain(); out.gain.value = 0.55; out.connect(c.destination);
        const echo = c.createDelay(0.3), back = c.createGain(), low = c.createBiquadFilter(); echo.delayTime.value = 0.085; back.gain.value = 0.20; low.type = "lowpass"; low.frequency.value = 1100;
        out.connect(low); low.connect(echo); echo.connect(back); back.connect(c.destination); back.connect(echo);
      }
      if (c.state !== "running") c.resume().catch(() => {});
      clearTimeout(rest); rest = setTimeout(() => c.suspend(), 3000);      // left on, it would keep the computer awake
      return true;
    }
    // Safari lets a page make a sound only if it asks during a press, a tap or a key. The ring lands a moment after one,
    // so each of those gets the sound ready. A finger counts when it lifts, a mouse button when it goes down.
    const woken = (e) => { if (!quiet && !(e.type === "pointerdown" && e.pointerType !== "mouse")) ready(); };
    for (const e of ["pointerdown", "pointerup", "touchend", "click", "keydown"]) addEventListener(e, woken, { capture: true, passive: true });
    const tone = (t, f0, f1, long, loud, kind = "sine") => { const o = c.createOscillator(), g = c.createGain(); o.type = kind; o.frequency.setValueAtTime(f0, t); o.frequency.exponentialRampToValueAtTime(f1, t + long * 0.6); g.gain.setValueAtTime(loud, t); g.gain.exponentialRampToValueAtTime(0.0001, t + long); o.connect(g); g.connect(out); o.start(t); o.stop(t + long); };
    const click = (t, f, q, long, loud) => { const n = Math.ceil(c.sampleRate * long), b = c.createBuffer(1, n, c.sampleRate), d = b.getChannelData(0); for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n) ** 2; const s = c.createBufferSource(), e = c.createBiquadFilter(), g = c.createGain(); s.buffer = b; e.type = "bandpass"; e.frequency.value = f; e.Q.value = q; g.gain.value = loud; s.connect(e); e.connect(g); g.connect(out); s.start(t); };
    const play = (f) => { if (!quiet && ready()) f(c.currentTime + 0.002); };
    return {
      get on() { return !quiet; },
      turn(yes) { quiet = !yes; try { localStorage.setItem("oneknock.sound", yes ? "on" : "off"); } catch { /* as above */ } },
      knock(v = 1) { play((t) => { tone(t, 168, 58, 0.24, 0.95 * v); tone(t, 236, 205, 0.11, 0.42 * v, "triangle"); tone(t, 418, 380, 0.07, 0.24 * v, "triangle"); tone(t, 1870, 1862, 0.20, 0.035 * v); tone(t, 2905, 2900, 0.13, 0.022 * v); click(t, 1700, 0.8, 0.016, 0.9 * v); }); },
      stuck() { play((t) => { for (const w of [0, 0.115]) { tone(t + w, 96, 70, 0.09, 0.5, "triangle"); click(t + w, 900, 1.2, 0.02, 0.7); tone(t + w, 1240, 1236, 0.06, 0.02); } }); },
      latch() { play((t) => { click(t, 2400, 2, 0.012, 0.5); tone(t, 150, 110, 0.07, 0.25, "triangle"); click(t + 0.07, 1300, 1.5, 0.02, 0.6); tone(t + 0.07, 120, 80, 0.10, 0.35, "triangle"); }); },
    };
  })();

  async function on(canvas, opts = {}) {
    const g = canvas.getContext("webgl2", { antialias: false, alpha: false, depth: false, powerPreference: "high-performance" });
    if (!g || !g.getExtension("EXT_color_buffer_float")) return null;
    const aniso = g.getExtension("EXT_texture_filter_anisotropic"), side = g.getExtension("KHR_parallel_shader_compile");
    const program = (frag) => {
      const p = g.createProgram(), fs = [[g.VERTEX_SHADER, VERT], [g.FRAGMENT_SHADER, frag]].map(([k, t]) => { const s = g.createShader(k); g.shaderSource(s, t); g.compileShader(s); g.attachShader(p, s); return s; });
      g.bindAttribLocation(p, 0, "p"); g.linkProgram(p); return { p, fs };
    };
    const made = { bake: program(BAKE), street: program(STREET), look: program(LOOK), bright: program(BRIGHT), show: program(SHOW) }, all = Object.values(made);
    // Building the drawing programs takes a few hundred milliseconds. The page goes on working meanwhile.
    const later = (ms) => new Promise((r) => setTimeout(r, ms));
    if (side) while (!all.every((m) => g.getProgramParameter(m.p, side.COMPLETION_STATUS_KHR))) { if (g.isContextLost()) return null; await later(20); }
    for (const m of all) {
      if (!g.getProgramParameter(m.p, g.LINK_STATUS)) { console.error("door:", g.getShaderInfoLog(m.fs[1]) || g.getProgramInfoLog(m.p)); return null; }
      m.at = {}; for (let i = 0, n = g.getProgramParameter(m.p, g.ACTIVE_UNIFORMS); i < n; i++) { const name = g.getActiveUniform(m.p, i).name.replace(/\[0\]$/, ""); m.at[name] = g.getUniformLocation(m.p, name); }
    }
    g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW);
    g.enableVertexAttribArray(0); g.vertexAttribPointer(0, 2, g.FLOAT, false, 0, 0);
    const texture = (w, h, inside, type, min, wrap, data = null) => {
      const t = g.createTexture(); g.bindTexture(g.TEXTURE_2D, t); g.texImage2D(g.TEXTURE_2D, 0, inside, w, h, 0, g.RGBA, type, data);
      g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, min); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MAG_FILTER, min === g.NEAREST ? g.NEAREST : g.LINEAR);
      g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_S, wrap); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_T, wrap); return t;
    };
    const target = (...ts) => { const f = g.createFramebuffer(); g.bindFramebuffer(g.FRAMEBUFFER, f); ts.forEach((t, i) => g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0 + i, g.TEXTURE_2D, t, 0)); g.drawBuffers(ts.map((_, i) => g.COLOR_ATTACHMENT0 + i)); return f; };
    const use = (m, w, h, f) => { g.bindFramebuffer(g.FRAMEBUFFER, f); g.viewport(0, 0, w, h); g.useProgram(m.p); if (m.at.uRes) g.uniform2f(m.at.uRes, w, h); return m.at; };
    const bind = (unit, t, at) => { g.activeTexture(g.TEXTURE0 + unit); g.bindTexture(g.TEXTURE_2D, t); if (at) g.uniform1i(at, unit); };
    const fill = () => g.drawArrays(g.TRIANGLES, 0, 3), MIP = g.LINEAR_MIPMAP_LINEAR, EDGE = g.CLAMP_TO_EDGE;

    const view = { ...VIEW, ...(opts.view || {}) }, hang = opts.knocker || 1.52, calm = Boolean(opts.calm);
    let now = 0, struck = -99, passes = 0, w = 0, h = 0, step = 0, fresh = true, room = [1, 0.70, 0.34], pic, picF, glow, glowF, gw, gh, ground = opts.ground || null, edge = opts.edge || [0, 0, 0, 0], asleep = false;

    // ---- the doorway, worked out once: plain, and again for the one door with lettering on it
    const BW = Math.min(opts.detail || 1280, g.getParameter(g.MAX_TEXTURE_SIZE)), BH = Math.round(BW * 3.34 / 1.64);
    async function bake(layout) {
      const out = [0, 1].map(() => texture(BW, BH, g.RGBA8, g.UNSIGNED_BYTE, MIP, EDGE)), f = target(...out);
      for (let i = 0; i < 8; i++) {
        const s = use(made.bake, BW, BH, f); g.uniform2f(s.uCols, layout.cols, hang); g.uniform4fv(s.uRows, layout.rows.flat()); g.uniform1f(s.uBare, layout.bare ? 1 : 0); g.uniform3f(s.uSun, ...SUN);
        g.enable(g.SCISSOR_TEST); g.scissor(0, Math.floor(BH * i / 8), BW, Math.ceil(BH / 8) + 1); fill(); g.disable(g.SCISSOR_TEST);
        if (!opts.now) await later(0);
      }
      g.deleteFramebuffer(f);
      for (const t of out) { g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, t); if (aniso) g.texParameterf(g.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 4); g.generateMipmap(g.TEXTURE_2D); }
      return out;
    }
    const plain = await bake(opts.layout || PLAIN), sign = opts.sign || null, flat = sign ? await bake(sign.layout || FLAT) : plain;
    let gold = texture(1, 1, g.RGBA8, g.UNSIGNED_BYTE, g.NEAREST, EDGE, new Uint8Array(4));
    if (sign) { const l = lettering(sign); g.activeTexture(g.TEXTURE0); gold = texture(l.W, l.H, g.RGBA8, g.UNSIGNED_BYTE, MIP, EDGE, l.px); g.generateMipmap(g.TEXTURE_2D); }

    // ---- noise that joins up with itself at the edges: soft and cloudy, and a fine grain
    const NN = 256, spots = new Uint8Array(NN * NN * 4), lattice = Float32Array.from({ length: 4096 }, (_, i) => { const v = Math.sin(i * 91.7 + 3.1) * 43758.5453; return v - Math.floor(v); });
    const soft = (x, y, n, k) => { const X = x / NN * n, Y = y / NN * n, i = Math.floor(X), j = Math.floor(Y), f = X - i, e = Y - j, u = f * f * (3 - 2 * f), v = e * e * (3 - 2 * e), q = (a, b) => lattice[((a % n) + (b % n) * n + k * 577) & 4095]; return (q(i, j) * (1 - u) + q(i + 1, j) * u) * (1 - v) + (q(i, j + 1) * (1 - u) + q(i + 1, j + 1) * u) * v; };
    for (let y = 0; y < NN; y++) for (let x = 0; x < NN; x++) { const o = (y * NN + x) * 4; spots[o] = 255 * (soft(x, y, 8, 0) * 0.5 + soft(x, y, 16, 1) * 0.27 + soft(x, y, 32, 2) * 0.15 + soft(x, y, 60, 3) * 0.08); spots[o + 1] = 255 * soft(x, y, 63, 4); }
    g.activeTexture(g.TEXTURE0); const noisy = texture(NN, NN, g.RGBA8, g.UNSIGNED_BYTE, MIP, g.REPEAT, spots); g.generateMipmap(g.TEXTURE_2D);

    // ---- the street it reflects: drawn again whenever the light has changed enough to see
    const SW = 1024, SH = 512, sky = texture(SW, SH, g.RGBA16F, g.HALF_FLOAT, MIP, EDGE), skyF = target(sky);
    let skyAt = -1; const mix = (a, b, f) => a.map((v, i) => v + (b[i] - v) * f);
    const light = () => { const n = Math.min(1, Math.max(0, view.night)); return { sun: mix(DAY.sun, DUSK.sun, n), sky: mix(DAY.sky, DUSK.sky, n), ground: ground || mix(DAY.ground, DUSK.ground, n), n }; };
    function street(l) {
      const s = use(made.street, SW, SH, skyF); g.uniform3f(s.uSun, ...SUN); g.uniform3f(s.uSunC, ...l.sun); g.uniform3f(s.uSkyC, ...l.sky); g.uniform1f(s.uNight, l.n);
      fill(); bind(0, sky); g.generateMipmap(g.TEXTURE_2D); skyAt = l.n;
    }
    // ---- every door's own paint and light, and the changes still on their way
    const TW = 64, TH = 32, bytes = new Uint8Array(TW * TH * 4), doors = texture(TW, TH, g.RGBA8, g.UNSIGNED_BYTE, g.NEAREST, g.REPEAT, bytes), turning = new Map();
    const cell = (c, r) => (((r + TH / 2) % TH + TH) % TH * TW + ((c + TW / 2) % TW + TW) % TW) * 4;

    function size() {                                  // as sharp as the screen, up to a 4K picture: past that nobody sees it and every machine feels it
      const dpr = Math.min(window.devicePixelRatio || 1, opts.dpr || 2, Math.sqrt(8.3e6 / Math.max(1, canvas.clientWidth * canvas.clientHeight))), cw = Math.max(1, Math.round(canvas.clientWidth * dpr)), ch = Math.max(1, Math.round(canvas.clientHeight * dpr));
      if (cw === w && ch === h) return;
      canvas.width = w = cw; canvas.height = h = ch; passes = 0; gw = Math.max(1, w >> 2); gh = Math.max(1, h >> 2);
      for (const t of [pic, glow]) if (t) g.deleteTexture(t); for (const f of [picF, glowF]) if (f) g.deleteFramebuffer(f);
      g.activeTexture(g.TEXTURE0); pic = texture(w, h, g.RGBA16F, g.HALF_FLOAT, g.LINEAR, EDGE); picF = target(pic); glow = texture(gw, gh, g.RGBA16F, g.HALF_FLOAT, MIP, EDGE); glowF = target(glow);
    }
    const halton = (i, b) => { let f = 1, r = 0; while (i > 0) { f /= b; r += f * (i % b); i = Math.floor(i / b); } return r; };
    const paints = NAMES.flatMap((n) => linear(PAINTS[n]));
    // `part`: while things move a slow machine draws a smaller picture and stretches it; at rest it is always full size
    function draw(part = 1) {
      size(); const l = light(), v = view, rw = Math.max(1, Math.round(w * part)), rh = Math.max(1, Math.round(h * part));
      if (Math.abs(l.n - skyAt) > 0.03 || (skyAt !== l.n && (l.n === 0 || l.n === 1))) street(l);
      if (fresh) { bind(3, doors); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA8, TW, TH, 0, g.RGBA, g.UNSIGNED_BYTE, bytes); fresh = false; }
      const s = use(made.look, rw, rh, picF);
      g.uniform2f(s.uJit, passes ? halton(passes, 2) - 0.5 : 0, passes ? halton(passes, 3) - 0.5 : 0);
      g.uniform2f(s.uLean, lean.x, lean.y); g.uniform2f(s.uHere, v.hereX, v.hereY); g.uniform4f(s.uEdge, ...edge); g.uniform3f(s.uEye, v.x, v.y, v.far); g.uniform1f(s.uTan, v.tan);
      g.uniform1f(s.uFine, Math.min(1, 6 / v.far)); g.uniform1f(s.uPin, 0.35 + 0.65 * l.n); g.uniform1f(s.uWall, hang); g.uniform1f(s.uWords, opts.words && v.far < 9 ? hang - 0.25 : -9); g.uniform2f(s.uKnob, ...((opts.layout || PLAIN).knob === false ? [9, 9] : [0.392, 1.02])); g.uniform4f(s.uRing, ring.at, now - struck, v.open, v.room);
      g.uniform4f(s.uSign, sign ? sign.y : 0, sign ? sign.half : 1, Math.min(1, Math.max(0, (17 - v.far) / 7)), sign ? sign.doors || 1 : 0); g.uniform3f(s.uRoom, ...room); g.uniform3fv(s.uPaint, paints);
      g.uniform3f(s.uSun, ...SUN); g.uniform3f(s.uSunC, ...l.sun); g.uniform3f(s.uSkyC, ...l.sky); g.uniform3f(s.uGround, ...l.ground);
      bind(0, plain[0], s.uFace); bind(1, plain[1], s.uStuff); bind(2, sky, s.uStreet); bind(3, doors, s.uDoors); bind(4, flat[0], s.uFace2); bind(5, flat[1], s.uStuff2); bind(6, gold, s.uGold); bind(7, noisy, s.uNoise);
      if (passes) { g.enable(g.BLEND); g.blendColor(0, 0, 0, 1 / (passes + 1)); g.blendFunc(g.CONSTANT_ALPHA, g.ONE_MINUS_CONSTANT_ALPHA); }
      fill(); g.disable(g.BLEND); passes++;
      const b = use(made.bright, gw, gh, glowF); bind(0, pic, b.uPic); g.uniform2f(b.uPart, rw / w, rh / h); fill(); bind(0, glow); g.generateMipmap(g.TEXTURE_2D);
      const o = use(made.show, w, h, null); bind(0, pic, o.uPic); bind(1, glow, o.uGlow); g.uniform2f(o.uPart, rw / w, rh / h); g.uniform1f(o.uExp, v.exposure); g.uniform1f(o.uBloom, v.bloom); g.uniform1f(o.uShade, v.shade); fill();
    }

    // ---- what moves
    const lean = { x: 0, y: 0, tx: 0, ty: 0 }, ring = { at: 0, speed: 0, mode: "rest", hold: 0, t: 0, force: 1 }, heard = {}, tweens = new Map(), goals = new Map();
    const say = (what, x) => { for (const f of heard[what] || []) f(x); };
    function strike(v) { struck = now; say("strike", Math.min(1, v / 9)); }
    function swing(dt) {
      const r = ring;
      if (r.mode === "rest") return false;
      if (r.mode === "held") { const d = r.hold - r.at; r.at += d * (1 - Math.exp(-dt * 26)); return Math.abs(d) > 0.002; }
      if (r.mode === "lift") { r.t += dt; const f = Math.min(1, r.t / 0.19); r.at = r.from + (1.02 * r.force - r.from) * EASE.out(f); if (f === 1) { r.mode = "fall"; r.speed = 0; } return true; }
      if (r.mode === "stuck") {                       // it moves a finger's breadth and no more
        r.t += dt; const f = r.t / 0.46; r.at = f < 1 ? 0.085 * Math.abs(Math.sin(f * Math.PI * 2)) * (1 - f * 0.5) : 0;
        if (!r.said && f > 0.5) { r.said = true; say("stuck"); } if (f >= 1) { r.mode = "rest"; } return true;
      }
      for (let i = 0; i < 4; i++) {
        r.speed -= 34 * Math.sin(r.at + 0.42) * dt / 4; r.at += r.speed * dt / 4;
        if (r.at <= 0) { const v = -r.speed; r.at = 0; if (v > 1.3) { strike(v); r.speed = v * 0.20; } else { r.mode = "rest"; r.speed = 0; say("rest"); break; } }
      }
      return true;
    }
    function advance(dt) {
      let moving = swing(dt);
      for (const [k, t] of tweens) { t.t += dt * 1000; const f = Math.min(1, t.t / t.ms); view[k] = t.from + (t.to - t.from) * t.ease(f); if (f === 1) { tweens.delete(k); t.done(); } moving = true; }
      for (const [i, t] of turning) { t.t += dt * 1000; const f = Math.max(0, Math.min(1, t.t / t.ms)); bytes[i] = Math.round(t.from + (t.to - t.from) * f); if (f === 1) turning.delete(i); fresh = moving = true; }
      for (const [k, to] of goals) {                     // distance is felt as a ratio, so it is closed as one
        const f = 1 - Math.exp(-dt * 8), v = view[k], log = k === "far"; view[k] = log ? v * (to / v) ** f : v + (to - v) * f;
        if (Math.abs(view[k] - to) < (log ? to * 0.0008 : 0.0008)) { view[k] = to; goals.delete(k); } moving = true;
      }
      const dx = lean.tx - lean.x, dy = lean.ty - lean.y;
      if (Math.abs(dx) + Math.abs(dy) > 0.0015) { const f = 1 - Math.exp(-dt * 5.5); lean.x += dx * f; lean.y += dy * f; moving = true; }
      if (moving) say("frame");
      return moving || now - struck < 2.6;
    }
    // How large a picture to draw while things move. If it takes too long, one small enough to be smooth. If that is no
    // quicker, the pace is the browser's own (to save power it shows 30 a second, whatever it is given) and they may as
    // well be sharp. After some seconds of smoothness the full size gets another chance, and each time later.
    let slow = 16, pace = 22, was = 0, from = 0, tried = 0, sum = 0, patience = 240;
    function fitting(gone) {
      slow += (Math.min(gone, 80) - slow) * 0.12; tried++;
      if (was) {                                       // a smaller size is on trial: the first two pictures were already on their way
        if (tried > 2) sum += gone; if (tried < 10) return;
        slow = sum / 8; if (slow > was * 0.9) { step = from; pace = slow * 1.35; } was = 0;
      } else if (slow > pace && step < SCALES.length - 1) {
        const want = SCALES[step] * Math.sqrt(15 / slow); from = step; was = slow; tried = sum = 0; do step++; while (step < SCALES.length - 1 && SCALES[step] > want);
      } else if (slow < 20) { pace = 22; if (step && tried > patience) { step = tried = 0; patience *= 2; } }
    }
    let raf = 0, last = 0, seen = true, lost = false;
    function frame(t) {
      raf = 0; if (lost) return;
      const gone = last ? t - last : 16, dt = Math.min(0.05, gone / 1000); last = t; now = t / 1000;
      const moving = advance(dt);
      if (moving) { fitting(gone); passes = 0; draw(SCALES[step]); }
      else if (passes === 1 && step) { passes = 0; draw(); } else if (passes < (step ? 3 : 14)) draw();
      else { last = 0; return; }
      wake();
    }
    function wake() { if (!raf && seen && !lost && !asleep) raf = requestAnimationFrame(frame); }
    const stir = () => { passes = 0; wake(); };
    if ("IntersectionObserver" in window) new IntersectionObserver((e) => { seen = e[e.length - 1].isIntersecting; if (seen) { last = 0; wake(); } }).observe(canvas);
    if ("ResizeObserver" in window) new ResizeObserver(stir).observe(canvas);
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); lost = true; say("lost"); });

    // Where a point of the street is on the page, in the canvas's own pixels, so that words and buttons can sit on the door.
    function where(x, y, z = 0) {
      const W = canvas.clientWidth, H = canvas.clientHeight, L = LEAN * Math.min(view.far, 4);
      const u = (p, eye, l) => ((p - eye - l * L) / (view.far - z) + l * L / view.far) / view.tan;
      return { x: W / 2 + u(x, view.x, lean.x) * H / 2, y: H / 2 - u(y, view.y, lean.y) * H / 2, metre: H / 2 / view.tan / (view.far - z) };
    }
    const api = {
      view, canvas, gl: g, calm, where, wake: stir, draw,
      on(what, f) { (heard[what] = heard[what] || []).push(f); return api; },
      set(o) { for (const k in o) { tweens.delete(k); goals.delete(k); view[k] = o[k]; } say("frame"); stir(); return api; },
      follow(o) { if (calm) return api.set(o); for (const k in o) if (view[k] !== o[k]) { tweens.delete(k); goals.set(k, o[k]); } wake(); return api; },
      to(o, ms = 900, ease = "inout") {
        if (calm || !ms) { api.set(o); return Promise.resolve(); }
        return Promise.all(Object.entries(o).map(([k, to]) => new Promise((done) => { if (tweens.has(k)) tweens.get(k).done(); goals.delete(k); tweens.set(k, { from: view[k], to, t: 0, ms, ease: EASE[ease], done }); wake(); })));
      },
      door(col, row, o, ms = 0, wait = 0) {
        const i = cell(col, row), put = (k, v) => { turning.delete(i + k); if (ms && !calm) turning.set(i + k, { from: bytes[i + k], to: v, t: -wait, ms }); else bytes[i + k] = v; };
        if (o.paint !== undefined) { turning.delete(i); bytes[i] = typeof o.paint === "string" ? NAMES.indexOf(o.paint) : o.paint; }
        if (o.tint !== undefined) bytes[i + 2] = o.tint * 64 + 16;
        if (o.light !== undefined) put(1, Math.round(o.light * 255));
        if (o.dim !== undefined) put(3, Math.round(o.dim * 255));
        fresh = true; stir();
      },
      ground(c) { ground = c; stir(); },
      room(hex) { room = unshown(hex, view.exposure * 1.5); stir(); },
      edge(e) { if (e.some((v, i) => v !== edge[i])) { edge = e; stir(); } },
      sleep(yes) { if (asleep !== yes) { asleep = yes; if (!yes) { last = 0; stir(); } } },       // hidden behind something: stop drawing
      lean(x, y) { if (!calm) { lean.tx = x; lean.ty = y; wake(); } },
      lift(a) { ring.mode = "held"; ring.hold = Math.max(0, Math.min(1.25, a)); wake(); },
      drop() { if (ring.mode === "held") { if (ring.at < 0.12) { ring.mode = "rest"; ring.at = 0; stir(); return false; } ring.mode = "fall"; ring.speed = 0; wake(); } return true; },
      knock(force = 1) { if (calm) { now = performance.now() / 1000; say("strike", force); return; } Object.assign(ring, { mode: "lift", t: 0, from: ring.at, force }); wake(); },
      refuse() { if (calm) { say("stuck"); return; } Object.assign(ring, { mode: "stuck", t: 0, said: false }); wake(); },
      still(n = 16) { passes = 0; for (let i = 0; i < n; i++) draw(); },
      get ringing() { return ring.mode !== "rest"; },
    };
    if (!opts.now) wake();
    return api;
  }
  return { on, sound, PAINTS, NAMES, PLAIN, FLAT, BARE };
})();
