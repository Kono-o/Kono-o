"""Everything on the profile page is drawn here, as plain SVG.

Text is converted to outlines, because GitHub shows SVGs as images and images
can't load web fonts. Each drawing takes a seeded random.Random, so the same day
always gives the same picture.
"""
import base64
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).parent
DATA = HERE / "data"
TAU = math.tau


# ---------------------------------------------------------------- text and svg

def n(x):
    """Shortest decimal form of a coordinate."""
    s = f"{x:.1f}"
    return s[:-2] if s.endswith(".0") else s


@lru_cache
def _font(name):
    f = TTFont(HERE / "fonts" / f"{name}.ttf")
    kern = {}
    if "GPOS" in f:
        for lookup in f["GPOS"].table.LookupList.Lookup:
            for st in lookup.SubTable:
                st = getattr(st, "ExtSubTable", st)
                if st.LookupType == 2:
                    kern.setdefault("tables", []).append(st)
    return f, f.getGlyphSet(), f.getBestCmap(), f["head"].unitsPerEm, kern.get("tables", [])


def _kern(tables, a, b):
    for st in tables:
        if a not in st.Coverage.glyphs:
            continue
        if st.Format == 1:
            for rec in st.PairSet[st.Coverage.glyphs.index(a)].PairValueRecord:
                if rec.SecondGlyph == b:
                    return getattr(rec.Value1, "XAdvance", 0) or 0
        else:
            c1, c2 = st.ClassDef1.classDefs.get(a, 0), st.ClassDef2.classDefs.get(b, 0)
            v = st.Class1Record[c1].Class2Record[c2].Value1
            if v is not None and getattr(v, "XAdvance", 0):
                return v.XAdvance
    return 0


def _layout(s, font, size, track=0):
    _, gs, cmap, upm, tables = _font(font)
    k, x, prev, out = size / upm, 0, None, []
    for ch in s:
        g = cmap.get(ord(ch), ".notdef")
        if prev:
            x += _kern(tables, prev, g) * k
        out.append((g, x))
        x += gs[g].width * k + track
        prev = g
    return out, x - track


def width(s, font, size, track=0):
    return _layout(s, font, size, track)[1]


def text(s, x, y, size, font="instrument-500", fill="#fff", anchor="start", track=0, extra=""):
    glyphs, w = _layout(s, font, size, track)
    x -= {"start": 0, "middle": w / 2, "end": w}[anchor]
    _, gs, _, upm, _ = _font(font)
    k, pen = size / upm, SVGPathPen(gs, ntos=n)
    for g, dx in glyphs:
        gs[g].draw(TransformPen(pen, (k, 0, 0, -k, x + dx, y)))
    return f'<path fill="{fill}" d="{pen.getCommands()}"{extra}/>'


def svg(w, h, label, body, defs=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'role="img" aria-label="{escape(label, {chr(34): "&quot;"})}">'
            f"<defs>{defs}</defs>{body}</svg>\n")


def card(w, h, label, body, defs="", bg="#000", r=28):
    defs += f'<clipPath id="card"><rect width="{w}" height="{h}" rx="{r}"/></clipPath>'
    return svg(w, h, label, f'<g clip-path="url(#card)"><rect width="{w}" height="{h}" fill="{bg}"/>{body}</g>', defs)


def gradient(id, stops, **at):
    pos = " ".join(f'{k}="{v}"' for k, v in at.items())
    s = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
    return f'<linearGradient id="{id}" gradientUnits="userSpaceOnUse" {pos}>{s}</linearGradient>'


# ------------------------------------------------------------- amelix stripes

SUNSET = {
    "dark": [(0, "#ffbe8f"), (.28, "#ff8450"), (.52, "#f2608f"), (.76, "#a65cf0"), (1, "#5b4df0")],
    "light": [(0, "#f08a3c"), (.28, "#e8562a"), (.52, "#d63a72"), (.76, "#8436d1"), (1, "#3f2fc9")],
}


class Flow:
    """A smooth random field that comes back to where it started after one loop."""

    def __init__(self, rng, waves=7, amp=1.0):
        self.w = [(rng.uniform(.8, 4.2) * TAU / 1280, rng.uniform(1.5, 5) * TAU / 1280, rng.uniform(0, TAU),
                   rng.choice([-1, 1]), rng.uniform(.5, 1)) for _ in range(waves)]
        self.amp = amp / sum(a for *_, a in self.w) * 1.7

    def __call__(self, x, y, t):
        return self.amp * sum(a * np.sin(kx * x + ky * y + p + d * TAU * t) for kx, ky, p, d, a in self.w)


def band(xs, top, bottom, thinnest=0):
    """A closed ribbon between two edges, written with relative coordinates."""
    px = np.concatenate([xs, xs[::-1]])
    py = np.concatenate([top, bottom[::-1]])
    qx, qy = np.rint(px * 2).astype(int), np.rint(py * 2).astype(int)
    k = len(xs)  # rounding must not close a thin ribbon, or it turns into dashes
    qy[k:] = np.maximum(qy[k:], qy[:k][::-1] + thinnest)
    out = [f"M{qx[0]} {qy[0]}l"]
    prev = False
    for dx, dy in zip(np.diff(qx).tolist(), np.diff(qy).tolist()):
        out.append(f"{' ' if prev and dx >= 0 else ''}{dx}{'' if dy < 0 else ' '}{dy}")
        prev = True
    return "".join(out) + "z"


def header(rng, word, mode, moving=True, w=1280, h=400):
    """A field of stripes that swells wherever the word is."""
    bands, step, frames = 34, 5, 4
    font = ImageFont.truetype(str(HERE / "fonts/unbounded-800.ttf"), 330)
    box = font.getbbox(word)
    im = Image.new("L", (w, h))
    ImageDraw.Draw(im).text(((w - box[2] - box[0]) / 2, (h - box[3] - box[1]) / 2), word, 255, font)
    mask = np.asarray(im.filter(ImageFilter.GaussianBlur(3.2)), float) / 255

    xs = np.arange(0, w + 1, step, float)
    gap = h / bands
    flow, swell = Flow(rng, amp=17), Flow(rng, amp=.9)
    edge = np.clip(np.minimum(xs, w - xs) / 150, 0, 1) ** .8
    shapes = []
    for i in range(-3, bands + 3):
        y0 = (i + .5) * gap
        keys = []
        for f in range(frames if moving else 1):
            y = y0 + flow(xs, y0, f / frames)
            inside = mask[np.clip(y, 0, h - 1).astype(int), np.clip(xs, 0, w - 1).astype(int)]
            fade = np.clip(np.minimum(y, h - y) / 45, 0, 1)
            thin = (1.5 + .7 * swell(xs, y0, f / frames)).clip(.7) * edge * fade
            half = (thin * (1 - inside) + gap * .84 * inside) / 2
            keys.append(band(xs, y - half, y + half, 1))
        anim = ""
        if moving:
            ease = ";".join([".4 0 .6 1"] * frames)
            anim = (f'<animate attributeName="d" dur="26s" repeatCount="indefinite" calcMode="spline" '
                    f'keySplines="{ease}" values="{";".join(keys + keys[:1])}"/>')
        shapes.append(f'<path d="{keys[0]}">{anim}</path>')
    return svg(w, h, word, f'<g transform="scale(.5)" fill="url(#s)">{"".join(shapes)}</g>',
               gradient("s", SUNSET[mode], x1=0, y1=120, x2=30, y2=2 * h - 120))


def planet(rng, cx, cy, r):
    """The striped Amelix planet, redrawn with a new surface every time."""
    flow, out, y = Flow(rng, amp=r * .1), [], -r * 1.25
    while y < r * 1.25:
        xs = np.linspace(-r, r, 90)
        mid = y + flow(xs * 3.2, y * 2, 0)
        t = r * .036 * (1 + .5 * flow(xs * 2, y * 3 + 400, .3) / (r * .1))
        lim = np.sqrt(np.clip(r * r - xs * xs, 0, None))
        a, b = np.clip(mid - t, -lim, lim), np.clip(mid + t, -lim, lim)
        if (b - a).max() > .5:
            out.append(f'<path d="{band(xs + cx, a + cy, b + cy)}"/>')
        y += r * .118
    return f'<g transform="scale(.5)" fill="url(#p)">{"".join(out)}</g>', gradient(
        "p", SUNSET["dark"], x1=2 * cx, y1=2 * (cy - r), x2=2 * cx, y2=2 * (cy + r))


def amelix(rng, members, w=1280, h=360):
    logo = base64.b64encode((DATA / "amelix.webp").read_bytes()).decode()
    ball, defs = planet(rng, 1150, 300, 260)
    body = ball + f'<image x="6" y="-20" width="400" height="400" href="data:image/webp;base64,{logo}"/>'
    if members:
        body += text(f"{members:,}", 420, 190, 104, "unbounded-800")
        body += text("people on the Discord", 426, 246, 34, "instrument-500", "#cfc6d8")
    else:
        body += text("Join the Discord", 420, 205, 64, "unbounded-800")
    return card(w, h, "Amelix Foundation on Discord", body, defs)


# ------------------------------------------------------------------ tractatus

BOOKS = ["Ethics", "Being and Time", "Critique of Pure Reason", "Tractatus Logico-Philosophicus",
         "Thus Spoke Zarathustra", "The World as Will and Representation", "Fear and Trembling",
         "Beyond Good and Evil", "The Foundations of Arithmetic", "Meditations", "The Republic", "Leviathan",
         "Monadology", "Pensées", "Philosophical Investigations", "On Certainty"]
CLOTH = [("#2f8ff0", "#04122b"), ("#cfcbf7", "#1b1a4a"), ("#0f6b45", "#c9f5dc"), ("#133a8f", "#cfe0ff"),
         ("#3bc6d8", "#052a33"), ("#7a5cf0", "#f0eaff"), ("#38c964", "#04260f"), ("#0b1a3f", "#8fb8ff"),
         ("#4a1fb8", "#dccfff"), ("#0d4a5e", "#a9ecf7")]


def tractatus(rng, w=1280, h=420):
    defs = '<filter id="b" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="70"/></filter>'
    glow = "".join(
        f'<ellipse cx="{n(x)}" cy="{n(y)}" rx="{rx}" ry="{ry}" fill="{c}" transform="rotate({n(rng.uniform(8, 24))} {n(x)} {n(y)})"/>'
        for x, y, rx, ry, c in [
            (rng.uniform(250, 420), -40, 520, 120, "#2333d8"), (rng.uniform(700, 860), 10, 520, 170, "#4a12ff"),
            (rng.uniform(980, 1160), -20, 380, 150, "#8a16ff"), (rng.uniform(1050, 1250), 260, 260, 130, "#2a2cf0")])
    body = f'<g filter="url(#b)">{glow}</g>'
    # The shelf: a day's pick of books, until it is full.
    x, end, base, titles, cloth, last = 640, 1226, 372, BOOKS[:], CLOTH[:], None
    rng.shuffle(titles)
    while x < end - 34 and titles:
        t = titles.pop()
        size = rng.uniform(21, 25)
        tall = max(width(t, "newsreader-title", size) + 78, rng.uniform(226, 300))
        if tall > 318:
            size *= (318 - 78) / (tall - 78)
            tall = 318
        thick = min(rng.uniform(40, 62), end - x)
        color, ink = last, None
        while color == last:
            color, ink = rng.choice(cloth)
        last, top, mid = color, base - tall, x + thick / 2
        body += f'<rect x="{n(x)}" y="{n(top)}" width="{n(thick - 2)}" height="{n(tall)}" rx="4" fill="{color}"/>'
        body += f'<rect x="{n(x + 2)}" y="{n(top)}" width="5" height="{n(tall)}" fill="#fff" opacity=".16"/>'
        body += f'<rect x="{n(x + thick - 10)}" y="{n(top)}" width="8" height="{n(tall)}" fill="#000" opacity=".2"/>'
        style = rng.randrange(3)
        for yy in (top + 18, base - 24):
            if style == 0:
                body += f'<path d="M{n(x)} {n(yy)}h{n(thick - 2)}M{n(x)} {n(yy + 6)}h{n(thick - 2)}" stroke="{ink}" stroke-width="2" opacity=".75"/>'
            elif style == 1:
                body += f'<circle cx="{n(mid - 1)}" cy="{n(yy + 3)}" r="5" fill="{ink}" opacity=".8"/>'
            else:
                body += f'<path d="M{n(mid - 1)} {n(yy - 5)}l8 8-8 8-8-8z" fill="none" stroke="{ink}" stroke-width="2" opacity=".8"/>'
        body += f'<g transform="translate({n(mid - 1)} {n((top + base) / 2)}) rotate(90)">' + text(
            t, 0, size * .3, size, "newsreader-title", ink, "middle") + "</g>"
        x += thick
    body += f'<rect x="616" y="{base}" width="634" height="3" rx="1.5" fill="#fff" opacity=".5"/>'
    eye = ("M2.1 12C2.1 11.7 2.2 11.38 2.35 11.1C4.28 7.57 7.98 5.38 12 5.38C16.02 5.38 19.72 7.57 21.65 11.1C21.8 11.38 "
           "21.9 11.7 21.9 12C21.9 12.3 21.8 12.62 21.65 12.9C19.72 16.43 16.02 18.62 12 18.62C7.98 18.62 4.28 16.43 2.35 12.9"
           "C2.2 12.62 2.1 12.3 2.1 12z")
    look = rng.choice([-2.4, 0, 2.5])
    body += (f'<g transform="translate(52 148) scale(5.1)" fill="none" stroke="#fff" stroke-width="1.9" stroke-linejoin="round">'
             f'<path d="{eye}"/><circle cx="{12 + look}" cy="12" r="3"/></g>')
    body += text("Tractatus", 188, 250, 104, "newsreader-title", track=-2)
    return card(w, h, "Tractatus", body, defs)


# --------------------------------------------------------------- lift tracker

PLATES = [(25, "#62e6a7", 300, 34), (20, "#1f8f63", 300, 30), (15, "#fbbf24", 262, 28), (10, "#9a6a08", 214, 25),
          (5, "#e6f2ec", 160, 20), (2.5, "#8f9a95", 122, 15), (1.25, "#59625e", 96, 12)]


def load(weight, bar=20):
    """Which plates go on each side of the bar."""
    side, out = (weight - bar) / 2, []
    for p in PLATES:
        while side >= p[0] - 1e-9:
            out.append(p)
            side -= p[0]
    return out


def lift(rng, w=1280, h=420):
    weight = rng.randrange(36, 73) * 2.5
    body = ""
    # 21 days of training, as on the app's dashboard
    for i in range(21):
        on = i % 7 in (0, 2, 4) and rng.random() < .9
        body += f'<rect x="{64 + i % 7 * 34}" y="{282 + i // 7 * 28}" width="16" height="16" rx="4" fill="{"#62e6a7" if on else "#232725"}"/>'
    logo = ("M10 16l1.5 1.5M14 8l-1.5-1.5M15 2c-1.798 1.998-2.518 3.995-2.807 5.993M16.5 10.5l1 1M17 6l-2.891-2.891"
            "M2 15c6.667-6 13.333 0 20-6M20 9l.891.891M3.109 14.109L4 15M6.5 12.5l1 1M7 18l2.891 2.891M9 22c1.798-1.998 2.518-3.995 2.807-5.993")
    body += f'<g transform="translate(56 78) scale(2.7)" fill="none" stroke="#62e6a7" stroke-width="2" stroke-linecap="round"><path d="{logo}"/></g>'
    body += text("Lift Tracker", 142, 132, 72, "oxanium-600")
    # what's on the bar
    num = f"{weight:.1f}"
    ghost = re.sub(r"\d", "8", num)
    wn = width(ghost, "dseg7-700", 62)
    body += text(ghost, 64, 236, 62, "dseg7-700", "#1c1a10") + text(num, 64, 236, 62, "dseg7-700", "#fbbf24")
    body += text("kg", 64 + wn + 16, 236, 32, "oxanium-600", "#b98a1a")
    # the bar itself, loaded to match
    cy, x = 210, 700
    body += f'<rect x="610" y="{cy - 7}" width="{x - 610}" height="14" fill="url(#steel)"/><rect x="{x}" y="{cy - 34}" width="18" height="68" rx="4" fill="url(#steel)"/>'
    body += f'<rect x="{x + 18}" y="{cy - 15}" width="{1216 - x - 18}" height="30" rx="4" fill="url(#steel)"/>'
    x += 24
    for kg, color, tall, thick in load(weight):
        thick *= 1.62
        body += f'<rect x="{n(x)}" y="{n(cy - tall / 2)}" width="{n(thick)}" height="{tall}" rx="8" fill="{color}"/>'
        body += f'<rect x="{n(x)}" y="{n(cy - tall / 2)}" width="{n(thick)}" height="{tall}" rx="8" fill="url(#round)"/>'
        ink = "#06140d" if kg in (25, 15, 5, 2.5) else "#fff"
        body += f'<g transform="translate({n(x + thick / 2)} {cy}) rotate(-90)">' + text(
            f"{kg:g}", 0, min(thick * .23, 9), min(thick * .66, 27), "oxanium-600", ink, "middle") + "</g>"
        x += thick + 3
    body += f'<rect x="{n(x + 3)}" y="{cy - 28}" width="32" height="56" rx="6" fill="#30353a"/><rect x="{n(x + 13)}" y="{cy - 40}" width="12" height="20" rx="4" fill="#fbbf24"/>'
    defs = (f'<linearGradient id="steel" x2="0" y2="1"><stop stop-color="#5d6763"/><stop offset=".35" stop-color="#d7dfdb"/><stop offset="1" stop-color="#3a413e"/></linearGradient>'
            '<linearGradient id="round" x2="0" y2="1"><stop stop-color="#fff" stop-opacity=".22"/><stop offset=".3" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-opacity=".45"/></linearGradient>')
    return card(w, h, f"Lift Tracker, with {weight:g} kg on the bar", body, defs, "#0a0b0b")


# -------------------------------------------------------------------- glypher

LETTERS = {
    "G": [".###.", "#....", "#.###", "#...#", ".###."], "L": ["#...", "#...", "#...", "#...", "####"],
    "Y": ["#...#", ".#.#.", "..#..", "..#..", "..#.."], "P": ["####", "#..#", "####", "#...", "#..."],
    "H": ["#..#", "#..#", "####", "#..#", "#..#"], "E": ["####", "#...", "###.", "#...", "####"],
    "R": ["####", "#..#", "####", "#.#.", "#..#"]}


def glypher(rng, moving=True, w=1280, h=420):
    pitch, size = 20, 16
    lit, cx = {}, 3
    for ch in "GLYPHER":
        for r, row in enumerate(LETTERS[ch]):
            for c, v in enumerate(row):
                if v == "#":
                    lit[cx + c, 8 + r] = "#f4f4f4"
        if ch == "G":
            lit[cx + 2, 10] = "#ff3a35"
        cx += len(LETTERS[ch][0]) + 1
    body = f'<rect width="{w}" height="{h}" fill="url(#led)"/><rect width="{w}" height="{h}" fill="url(#dim)"/>'
    # a comet of light sweeping the unlit LEDs, somewhere new each day
    a, b = rng.uniform(4, 34), rng.uniform(-.5, .5)
    for c in range(w // pitch):
        for r in range(h // pitch):
            v = math.exp(-((c - a - b * (r - 10)) / 2.6) ** 2) * (.05 + .2 * abs(r - 10) / 10)
            if v > .03 and (c, r) not in lit:
                body += f'<rect x="{c * pitch + 2}" y="{r * pitch + 2}" width="{size}" height="{size}" rx="3" fill="#fff" opacity="{v:.2f}"/>'
    for (c, r), color in lit.items():
        body += f'<rect x="{c * pitch + 2}" y="{r * pitch + 2}" width="{size}" height="{size}" rx="3" fill="{color}"/>'
    # the 137 LEDs of the phone, playing glyphs recorded from the app
    g = json.loads((DATA / "glyphs.json").read_text())
    frames, i, p, s = g["frames"], 0, 28, 23
    ox, oy = 1046 - 6 * p, 210 - 6 * p
    body += '<circle cx="1046" cy="210" r="198" fill="#000"/>'
    # start on a finished glyph, not halfway through a transition
    sharp = [i for i, f in enumerate(frames) if sum(c in "019" for c in f) > 134 and 30 < f.count("9") < 80]
    shift = rng.choice(sharp)
    frames = frames[shift:] + frames[:shift]
    level = lambda c: f"{.13 + .87 * int(c) / 9:.2f}".lstrip("0")
    for r, count in enumerate(g["rows"]):
        for k in range(count):
            vals = [level(f[i]) for f in frames]
            anim = ""
            if moving and len(set(vals)) > 1:
                anim = (f'<animate attributeName="opacity" dur="{len(frames) * g["step_ms"] / 1000:g}s" calcMode="discrete" '
                        f'repeatCount="indefinite" values="{";".join(vals)}"/>')
            body += (f'<rect x="{ox + (6 - count // 2 + k) * p - s / 2}" y="{oy + r * p - s / 2}" width="{s}" height="{s}" '
                     f'rx="4" fill="#fff" opacity="{vals[0]}">{anim}</rect>')
            i += 1
    defs = (f'<pattern id="led" width="{pitch}" height="{pitch}" patternUnits="userSpaceOnUse"><rect x="2" y="2" width="{size}" height="{size}" rx="3" fill="#181818"/></pattern>'
            '<radialGradient id="dim" cx=".5" cy=".5" r=".62"><stop offset=".45" stop-opacity="0"/><stop offset="1" stop-opacity=".95"/></radialGradient>')
    return card(w, h, "Glypher", body, defs)


# ------------------------------------------------------------- terminal tools

BASE, INK = "#181825", "#cdd6f4"
CW, LH = 9.6, 20


def loopfetch(w=730, h=400):
    """A real `loopfetch --once`, redrawn cell by cell."""
    rows = json.loads((DATA / "loopfetch.json").read_text())
    ox, oy = (w - 71 * CW) / 2, (h - len(rows) * LH) / 2 - 2
    body = ""
    for r, row in enumerate(rows):
        y = oy + r * LH
        for x, chars, fg, bg, bold in row:
            fill, px = INK if fg == "default" else f"#{fg}", ox + x * CW
            if bg != "default":
                body += f'<rect x="{n(px)}" y="{n(y + 1)}" width="{n(len(chars) * CW + .3)}" height="{LH - 2}" fill="#{bg}"/>'
            plain = ""
            for k, ch in enumerate(chars):
                gx, my, mx = px + k * CW, y + LH / 2, px + k * CW + CW / 2
                corner = {"╭": (1, 1), "╮": (-1, 1), "╰": (1, -1), "╯": (-1, -1)}.get(ch)
                line = None
                if ch == "─":
                    line = f"M{n(gx)} {n(my)}h{CW + .3:.1f}"
                elif ch == "│":
                    line = f"M{n(mx)} {n(y)}v{LH}"
                elif corner:
                    sx, sy = corner
                    line = f"M{n(mx)} {n(my + sy * LH / 2)}V{n(my + sy * 5)}Q{n(mx)} {n(my)} {n(mx + sx * 5)} {n(my)}"
                elif ch == "⠋":
                    body += "".join(f'<circle cx="{n(gx + a)}" cy="{n(y + b)}" r="1.2" fill="{fill}"/>' for a, b in ((3, 5), (3, 9), (3, 13), (7, 5), (7, 9)))
                elif ch == "♪":
                    body += f'<path d="M{n(gx + 7)} {n(y + 3)}v10M{n(gx + 7)} {n(y + 3)}q1 3 4 4" fill="none" stroke="{fill}" stroke-width="1.6"/><ellipse cx="{n(gx + 4.6)}" cy="{n(y + 13.5)}" rx="3" ry="2.3" fill="{fill}"/>'
                if line:
                    body += f'<path d="{line}" fill="none" stroke="{fill}" stroke-width="1.5"/>'
                plain += " " if line or ch in "⠋♪" else ch
            if plain.strip():
                # keep to the cell grid: 0.6em is JetBrains Mono's advance
                body += text(plain, px, y + 14.8, CW / .6, f"jetbrains-{700 if bold else 400}", fill)
    return card(w, h, "loopfetch showing system information in a terminal", body, "", BASE, 18)


def kava(moving=True, w=474, h=400):
    """Six seconds of `kava --demo`, bar for bar."""
    k = json.loads((DATA / "kava.json").read_text())
    f, blend = np.array(k["bars"], float), 12
    for i in range(blend):  # ease the end back into the start so the loop has no seam
        a = (i + 1) / (blend + 1)
        f[-blend + i] = f[-blend + i] * (1 - a) + f[0] * a
    f = np.roll(f / f.max(), -int(f.sum(axis=1).argmax()), axis=0)  # open on the loudest moment
    count, left, base, tall = f.shape[1], 30, h - 34, h - 72
    step = (w - 2 * left) / count
    body = ""
    for c in range(count):
        hs = [n(max(4, v * tall)) for v in f[:, c]]
        ys = [n(base - max(4, v * tall)) for v in f[:, c]]
        anim = ""
        if moving:
            t = f'dur="{len(f) / k["fps"]:g}s" repeatCount="indefinite"'
            anim = (f'<animate attributeName="height" {t} values="{";".join(hs)}"/>'
                    f'<animate attributeName="y" {t} values="{";".join(ys)}"/>')
        body += f'<rect x="{n(left + c * step + 2)}" width="{n(step - 4)}" y="{ys[0]}" height="{hs[0]}">{anim}</rect>'
    ramp = [(0, "#2d1b69"), (.25, "#6a2c91"), (.5, "#c13584"), (.75, "#ff6b9d"), (1, "#ffd56b")]
    return card(w, h, "kava drawing an audio spectrum in a terminal", f'<g fill="url(#k)">{body}</g>',
                gradient("k", ramp, x1=0, y1=base, x2=0, y2=base - tall * .85), BASE, 18)


# ------------------------------------------------------------------ languages

def languages(rows, mode, w=1280):
    """rows: (name, share, [repos]). One measure, so one colour."""
    ink, soft, track, bar = {
        "dark": ("#f0f3f6", "#9198a1", "#21262d", "#e05c94"), "light": ("#1f2328", "#59636e", "#eaeef2", "#cf3f7c")}[mode]
    rh, x0, x1 = 62, 236, 744
    top, body = rows[0][1], ""
    for i, (name, share, repos) in enumerate(rows):
        y = i * rh + rh / 2
        body += text(name, 4, y + 9, 27, "instrument-650", ink)
        body += f'<rect x="{x0}" y="{n(y - 10)}" width="{x1 - x0}" height="20" rx="4" fill="{track}"/>'
        body += f'<path d="M{x0} {n(y - 10)}h{n(max(share * (x1 - x0) - 4, 1))}q4 0 4 4v12q0 4-4 4H{x0}z" fill="{bar}"/>'
        body += text(f"{share * 100:.1f}%", x1 + 112, y + 9, 27, "instrument-650", ink, "end")
        label, shown = "", repos[:]
        while shown:
            more = len(repos) - len(shown)
            label = ", ".join(shown) + (f" +{more}" if more else "")
            if width(label, "instrument-500", 24) <= w - x1 - 150:
                break
            shown.pop()
        body += text(label, x1 + 146, y + 8, 24, "instrument-500", soft)
    label = "Languages: " + ", ".join(f"{a} {b * 100:.1f}%" for a, b, _ in rows)
    return svg(w, len(rows) * rh, label, body)
