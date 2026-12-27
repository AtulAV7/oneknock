"""Draws Doorstep, OneKnock's own typeface, and writes it as the web font the pages load.

    python3 design/doorstep.py src/oneknock/web/doorstep.woff2

Every letter is a doorway: a tall slab with an arch cut in it. One set of letters serves for capitals and small letters.
It is drawn here from rectangles, circles and wedges, and no other font is used. This is only for changing the letters:
it needs fonttools, brotli and shapely, and OneKnock itself needs none of them, because the font file is in the
repository. The same drawing always gives the same file.
"""
import os
import sys

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from shapely.affinity import rotate, scale, translate
from shapely.geometry import MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

H, W, S, G = 800, 408, 152, 104            # height, width, stem, and the gap between stems
R, T = W / 2, 150                          # the arch of a full round letter, and how thick it is at the top
SB = 17                                    # the space each side

def P(*pts): return Polygon(pts)
def disc(x, y, r): return Point(x, y).buffer(r, quad_segs=22)
def slab(x0, y0, x1, y1, tl=0, tr=0, bl=0, br=0):
    s = box(x0, y0, x1, y1)
    for r, cx, cy, bx in ((tl, x0 + tl, y1 - tl, (x0, y1 - tl, x0 + tl, y1)), (tr, x1 - tr, y1 - tr, (x1 - tr, y1 - tr, x1, y1)),
                          (bl, x0 + bl, y0 + bl, (x0, y0, x0 + bl, y0 + bl)), (br, x1 - br, y0 + br, (x1 - br, y0, x1, y0 + br))):
        if r: s = s.difference(box(*bx)).union(disc(cx, cy, r).intersection(box(*bx)))
    return s
def slot(x0, y0, x1, y1, top=True, bottom=True):         # an upright opening with arched ends
    r = (x1 - x0) / 2
    return slab(x0, y0, x1, y1, tl=r if top else 0, tr=r if top else 0, bl=r if bottom else 0, br=r if bottom else 0)
def gap(x0, y0, x1, y1, left=False, right=False):        # a level opening, arched where it ends inside the letter
    r = (y1 - y0) / 2
    return slab(x0, y0, x1, y1, tl=r if left else 0, bl=r if left else 0, tr=r if right else 0, br=r if right else 0)
def cut(a, *bs):
    for b in bs: a = a.difference(b)
    return a
def join(*xs): return unary_union(xs)
def flip(s, w=W): return scale(s, 1, -1, origin=(w / 2, H / 2))
def mirror(s, w=W): return scale(s, -1, 1, origin=(w / 2, H / 2))

IN = (S, S + G)                            # where the opening stands
B, C2 = 178, 126                           # a level bar, and the gap between two of them
LO, HI = (B, B + C2), (H - B - C2, H - B)  # the lower and upper level gaps
g = {}
pill = slab(0, 0, W, H, R, R, R, R)
hole = slot(IN[0], T, IN[1], H - T)
g["O"] = cut(pill, hole)
g["C"] = cut(g["O"], box(S + G / 2, 318, W + 1, 482))
g["G"] = cut(g["O"], box(S + G / 2, 440, W + 1, 560)).union(box(S + G / 2, 316, W - 40, 440))
g["Q"] = join(g["O"], P((236, 148), (356, 148), (W + 40, -56), (W - 92, -56)))
arch = slab(0, 0, W, H, R, R)
g["N"] = cut(arch, slot(IN[0], -1, IN[1], H - T, bottom=False))
g["U"] = flip(g["N"])
g["A"] = cut(arch, slot(IN[0], -1, IN[1], 236, bottom=False), slot(IN[0], 352, IN[1], H - T))
WM = 3 * S + 2 * G
two = join(slab(0, 0, 2 * S + G, H, R, R), slab(S + G, 0, WM, H, R, R))
g["M"] = cut(two, slot(S, -1, S + G, H - T, bottom=False), slot(2 * S + G, -1, 2 * S + 2 * G, H - T, bottom=False))
g["W"] = flip(g["M"], WM)
g["H"] = cut(box(0, 0, W, H), slot(IN[0], -1, IN[1], 326, bottom=False), slot(IN[0], 474, IN[1], H + 1, top=False))
g["I"] = box(0, 0, S, H)
EW = 368
g["E"] = cut(box(0, 0, EW, H), gap(S, *([LO[0], EW + 1, LO[1]]), left=True), gap(S, HI[0], EW + 1, HI[1], left=True))
g["F"] = cut(box(0, 0, EW - 10, H), gap(S, HI[0], EW + 1, HI[1], left=True), box(S, -1, EW + 1, H - 2 * B - C2 + 18))
g["L"] = cut(box(0, 0, EW - 14, H), box(S, B, EW + 1, H + 1))
g["T"] = join(box(0, H - B, W - 16, H), box((W - 16 - S) / 2, 0, (W - 16 + S) / 2, H))
g["D"] = cut(slab(0, 0, W, H, tr=R, br=R), slab(IN[0], T, IN[1], H - T, tr=G / 2, br=G / 2))
r8 = 146
g["P"] = cut(join(box(0, 0, S, H), slab(0, 290, W, H, tr=R, br=R)), slab(IN[0], 290 + 146, IN[1], H - T, tr=G / 2, br=G / 2))
g["R"] = cut(join(slab(0, 384, W, H, tr=R, br=70), slab(0, 0, W, 402, tr=74)), slab(IN[0], 458, IN[1], H - T, tr=G / 2, br=G / 2),
             slot(IN[0], -1, IN[1], 312, bottom=False))
g["B"] = cut(join(slab(0, 384, W, H, tr=r8, br=70), slab(0, 0, W, 416, br=r8, tr=70)), slab(IN[0], 470, IN[1], H - 138, tr=G / 2, br=G / 2),
             slab(IN[0], 138, IN[1], 330, tr=G / 2, br=G / 2))
g["S"] = cut(pill, gap(S, HI[0], W + 1, HI[1], left=True), gap(-1, LO[0], W - S, LO[1], right=True))
g["J"] = join(cut(slab(0, 0, W - 20, H, bl=R - 10, br=R - 10), slot(IN[0] - 10, T, IN[1] - 10, H + 1, top=False), box(-1, 268, IN[0] + 20, H + 1)))
g["K"] = cut(box(0, 0, W + 22, H), P((S, H + 1), (S, 438), (W - S + 14, H + 1)), P((S, -1), (S, 336), (W - S + 20, -1)),
             P((W + 23, 734), (W + 23, 700), (300, 392), (W + 23, 66), (W + 23, 30), (W + 60, 30), (W + 60, 734)))
VW = W + 26
g["V"] = P((0, H), (S + 4, H), (VW / 2, 176), (VW - S - 4, H), (VW, H), (VW / 2 + 92, 0), (VW / 2 - 92, 0))
bar = P((0, 0), (S + 18, 0), (VW, H), (VW - S - 18, H))
g["X"] = join(bar, mirror(bar, VW))
g["Y"] = join(cut(slab(0, 300, W, H, bl=R, br=R), slot(IN[0], 470, IN[1], H + 1, top=False)), box((W - S) / 2, 0, (W + S) / 2, 400))
ZW = W - 22
g["Z"] = join(box(0, 0, ZW, B), box(0, H - B, ZW, H), P((0, B - 6), (S + 34, B - 6), (ZW, H - B + 6), (ZW - S - 34, H - B + 6)))
# figures
g["zero"] = g["O"]
g["one"] = join(box(112, 0, 112 + S, H), P((0, H - 214), (0, H - 60), (112, H), (180, H), (180, H - 150), (112, H - 156)))
g["two"] = join(cut(slab(0, 0, W, H, tl=R, tr=R), gap(-1, HI[0], W - S, HI[1], right=True), gap(S, LO[0], W + 1, LO[1], left=True)))
g["three"] = cut(join(slab(0, 384, W, H, tl=R, tr=R, br=70), slab(0, 0, W, 416, bl=R, br=R, tr=70)), gap(-1, HI[0], W - S, HI[1], right=True),
                 gap(-1, LO[0], W - S, LO[1], right=True), box(-1, LO[1] - 1, 96, HI[0] + 1))
g["four"] = join(box(W - S - 26, 0, W - 26, H), box(0, 150, W + 6, 150 + 140), slab(0, 150, S, H))
g["five"] = cut(slab(0, 0, W, H, bl=R, br=R), gap(S, HI[0], W + 1, HI[1], left=True), gap(-1, LO[0], W - S, LO[1], right=True)).difference(
    cut(box(W - 120, 376, W + 1, HI[0] + 1), disc(W - 120, 376, 120)))
g["six"] = cut(pill, gap(S, HI[0], W + 1, HI[1], left=True), slot(IN[0], 146, IN[1], 350)).difference(cut(box(W - 120, 376, W + 1, HI[0] + 1), disc(W - 120, 376, 120)))
g["nine"] = rotate(g["six"], 180, origin=(W / 2, H / 2))
g["seven"] = join(box(0, H - B, W - 8, H), P((W - 8 - S - 16, H - B + 1), (W - 8, H - B + 1), (232, 0), (72, 0)))
g["eight"] = cut(join(slab(0, 384, W, H, R, R, 80, 80), slab(0, 0, W, 416, 80, 80, R, R)), slot(IN[0], 474, IN[1], H - 140), slot(IN[0], 140, IN[1], 326))
# points
dot, D = disc(80, 80, 80), 160
g["period"] = dot
tail = P((44, 80), (160, 80), (96, -92), (6, -92))
g["comma"] = join(dot, tail)
g["colon"] = join(dot, translate(dot, 0, 380))
g["semicolon"] = join(g["comma"], translate(dot, 0, 380))
g["exclam"] = join(dot, P((0, H), (160, H), (134, 214), (26, 214)))
top = cut(slab(0, 330, W, H, tl=R, tr=R, br=R), gap(-1, HI[0], W - S, HI[1], right=True), box(-1, 329, 128, HI[0] + 1))
g["question"] = join(top, box(128, 214, 128 + S, 420), translate(dot, 124, 0))
q = P((0, H), (130, H), (100, H - 250), (30, H - 250))
g["quotesingle"] = q
g["quoteright"] = translate(join(disc(72, 0, 72), P((38, 0), (144, 0), (86, -156), (4, -156))), 0, H - 72)
g["quoteleft"] = rotate(g["quoteright"], 180)
g["quotedbl"] = join(q, translate(q, 160, 0))
g["quotedblright"] = join(g["quoteright"], translate(g["quoteright"], 172, 0)); g["quotedblleft"] = join(g["quoteleft"], translate(g["quoteleft"], 172, 0))
g["hyphen"] = box(0, 330, 214, 470); g["endash"] = box(0, 330, 340, 470); g["emdash"] = box(0, 330, 560, 470)
g["ellipsis"] = join(dot, translate(dot, 200, 0), translate(dot, 400, 0))
g["slash"] = P((0, -60), (140, -60), (330, H + 40), (190, H + 40))
g["plus"] = join(box(0, 330, 380, 470), box(120, 210, 260, 590))
g["numbersign"] = join(*[box(0, y, 470, y + 118) for y in (190, 492)], *[box(x, 40, x + 118, H - 40) for x in (86, 266)])
g["dollar"] = join(g["S"], box((W - 86) / 2, -86, (W + 86) / 2, 40), box((W - 86) / 2, H - 40, (W + 86) / 2, H + 86))
g["ampersand"] = join(cut(join(slab(0, 384, W - 40, H, R - 20, R - 20, 80, 80), slab(0, 0, W, 416, 80, 0, R, 90)), slot(IN[0] - 16, 474, IN[1] - 16, H - 140), slot(IN[0], 140, IN[1], 326)), box(W - S, 0, W + 96, 150), box(W - S, 150, W + 4, 330))
g["percent"] = join(cut(slab(0, 420, 220, H, 110, 110, 110, 110), slot(80, 520, 140, H - 100)), translate(cut(slab(0, 420, 220, H, 110, 110, 110, 110), slot(80, 520, 140, H - 100)), 330, -420), P((90, 0), (200, 0), (460, H), (350, H)))
g["parenleft"] = cut(slab(0, -60, 250, H + 60, tl=200, bl=200), slab(S, 90, 251, H - 90, tl=70, bl=70)); g["parenright"] = scale(g["parenleft"], -1, 1, origin=(125, 0))
g["multiply"] = rotate(join(box(0, 330, 380, 470), box(120, 210, 260, 590)), 45, origin=(190, 400))
g["bullet"] = disc(90, 400, 90)

names = {**{c: c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}}
cmap = {}
for c in names: cmap[ord(c)] = c; cmap[ord(c.lower())] = c
for i, n in enumerate("zero one two three four five six seven eight nine".split()): cmap[48 + i] = n
cmap.update({0x2e: "period", 0x2c: "comma", 0x3a: "colon", 0x3b: "semicolon", 0x21: "exclam", 0x3f: "question", 0x27: "quoteright", 0x2019: "quoteright", 0x2018: "quoteleft",
             0x22: "quotedbl", 0x201c: "quotedblleft", 0x201d: "quotedblright", 0x2d: "hyphen", 0x2013: "endash", 0x2014: "emdash", 0x2026: "ellipsis", 0x2f: "slash", 0x2b: "plus",
             0x23: "numbersign", 0x24: "dollar", 0x26: "ampersand", 0x25: "percent", 0x28: "parenleft", 0x29: "parenright", 0xd7: "multiply", 0x2022: "bullet", 0x20: "space", 0xa0: "space"})

def draw(shape):
    pen = TTGlyphPen(None)
    if shape is None: return pen.glyph()
    shape = shape.buffer(0).simplify(0.32)
    for poly in (shape.geoms if isinstance(shape, MultiPolygon) else [shape]):
        for ring, out in [(poly.exterior, True)] + [(r, False) for r in poly.interiors]:
            pts = [(round(x), round(y)) for x, y in ring.coords[:-1]]
            pts = [p for i, p in enumerate(pts) if p != pts[i - 1]]
            area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))
            if (area > 0) == out: pts.reverse()          # outsides clockwise, openings the other way
            pen.moveTo(pts[0]); [pen.lineTo(p) for p in pts[1:]]; pen.closePath()
    return pen.glyph()

order = [".notdef", "space"] + sorted(g)
glyphs, metrics = {".notdef": draw(cut(box(0, 0, W, H), box(60, 60, W - 60, H - 60))), "space": draw(None)}, {".notdef": (W + 40, 20), "space": (190, 0)}
for n, s in g.items():
    x0 = s.bounds[0]; s = translate(s, SB - x0, 0); glyphs[n] = draw(s)
    metrics[n] = (round(s.bounds[2] + SB), SB)
fb = FontBuilder(1000, isTTF=True)
fb.setupGlyphOrder(order); fb.setupCharacterMap(cmap); fb.setupGlyf(glyphs)
fb.setupHorizontalMetrics({n: (a, l) for n, (a, l) in metrics.items()})
fb.setupHorizontalHeader(ascent=860, descent=-140)
fb.setupNameTable({"familyName": "Doorstep", "styleName": "Regular", "uniqueFontIdentifier": "OneKnock Doorstep 1", "fullName": "Doorstep", "psName": "Doorstep-Regular", "version": "Version 1.000",
                   "copyright": "Copyright 2026 Anukriti AI Private Limited. Drawn for OneKnock."})
fb.setupOS2(sTypoAscender=860, sTypoDescender=-140, sTypoLineGap=0, usWinAscent=960, usWinDescent=180, sCapHeight=H, sxHeight=H, usWeightClass=900, achVendID="OKNK")
fb.setupPost()
kern = {("L", "T"): -60, ("L", "Y"): -56, ("L", "V"): -44, ("T", "A"): -34, ("A", "T"): -28, ("T", "J"): -50, ("P", "A"): -20, ("P", "J"): -60, ("F", "A"): -20, ("F", "J"): -46, ("Y", "A"): -26, ("A", "Y"): -26,
        ("K", "O"): -18, ("K", "C"): -18, ("C", "K"): -4, ("O", "K"): 0, ("L", "quoteright"): -60, ("T", "period"): -70, ("Y", "period"): -70, ("P", "period"): -70, ("F", "period"): -60, ("V", "period"): -60, ("seven", "period"): -60, ("V", "A"): -40, ("A", "V"): -40, ("T", "O"): -8, ("O", "T"): -8, ("R", "T"): -10, ("Y", "O"): -14, ("O", "Y"): -14, ("L", "O"): -16, ("L", "one"): -30}
fea = "feature kern {\n" + "\n".join(f"  pos {a} {b} {v};" for (a, b), v in kern.items()) + "\n} kern;"
fb.addOpenTypeFeatures(fea)
fb.font["head"].created = fb.font["head"].modified = 3_880_000_000      # a fixed date, so the file changes only when a letter does
out = sys.argv[1]
fb.font.flavor = "woff2"
fb.save(out)
print(len(order), "glyphs,", os.path.getsize(out), "bytes")
