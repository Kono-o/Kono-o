"""Everything on the profile page is drawn here, as plain SVG.

Text is converted to outlines, because GitHub shows SVGs as images and images
can't load web fonts. Each drawing takes a seeded random.Random, so the same day
always gives the same picture.
"""
import base64
import colorsys
import io
import json
import math
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from PIL import Image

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


def bounds(s, font, size):
    """The box around the drawn letters, with y measured down from the baseline."""
    glyphs, _ = _layout(s, font, size)
    _, gs, _, upm, _ = _font(font)
    k, pen = size / upm, BoundsPen(gs)
    for g, dx in glyphs:
        gs[g].draw(TransformPen(pen, (k, 0, 0, -k, dx, 0)))
    return pen.bounds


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


def gradient(id, stops, **at):
    pos = " ".join(f'{k}="{v}"' for k, v in at.items())
    s = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
    return f'<linearGradient id="{id}" gradientUnits="userSpaceOnUse" {pos}>{s}</linearGradient>'


# ------------------------------------------------------------------- the grid
# A row on the page is a line of images whose widths add up to 100%. The gaps
# between them are part of the images, so rows line up at any screen size.

FULL, GAP = 1692, 16  # units across the page (GitHub shows it 846px wide), and between tiles


def tile(pct, h, at, label, draw, defs="", bg="#000", r=20, stroke=None, below=GAP, glass=False):
    """at: where the tile sits in its row, e.g. "first", "middle", "last" or "only"."""
    w = FULL * pct / 100
    left = 0 if at in ("first", "only") else GAP / 2
    vw = w - left - (0 if at in ("last", "only") else GAP / 2)
    body, more = draw(vw, h)
    edge = f'<rect x="1" y="1" width="{n(vw - 2)}" height="{h - 2}" rx="{n(r - 1)}" fill="none" stroke="{stroke}" stroke-width="2"/>' if stroke else ""
    fill = f'<rect width="{n(vw)}" height="{h}" fill="{bg}"/>' if bg else ""
    shade = ""
    if glass:  # a window: a bright rim, and a shadow that stays inside the image
        edge = edge.replace('stroke="#fff"', 'stroke="#fff" stroke-opacity=".16"')
        shade = f'<rect x="16" y="{h - 70}" width="{n(vw - 32)}" height="76" rx="{r}" filter="url(#shade)" opacity=".5"/>'
        defs += '<filter id="shade" x="-10%" y="-60%" width="120%" height="220%"><feGaussianBlur stdDeviation="8"/></filter>'
    clip = f'<clipPath id="tile"><rect width="{n(vw)}" height="{h}" rx="{r}"/></clipPath>'
    return svg(n(w), h + below, label, f'<g transform="translate({n(left)})">{shade}<g clip-path="url(#tile)">{fill}{body}</g>{edge}</g>',
               defs + more + clip)


INK = {"dark": "#f0ece8", "light": "#1d1a1c"}
SOFT = {"dark": "#9a9298", "light": "#6b6369"}
LINE = {"dark": "#38343a", "light": "#d8d2d4"}
STRONG, SMALL = "instrument-650", "instrument-500"


def embed(im, x, y, w, h):
    """A PIL image, as WebP inside the SVG."""
    out = io.BytesIO()
    im.save(out, "WEBP", quality=90)
    data = base64.b64encode(out.getvalue()).decode()
    return f'<image x="{n(x)}" y="{n(y)}" width="{n(w)}" height="{n(h)}" href="data:image/webp;base64,{data}"/>'


ICONS = json.loads((DATA / "icons.json").read_text())


def icon(name, x, y, size, color):
    lines = {"web": '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2c6 6 6 14 0 20c-6-6-6-14 0-20z"/>',
             "guide": '<path d="M12 6c-3-2-6-2-10-2v15c4 0 7 0 10 2c3-2 6-2 10-2V4c-4 0-7 0-10 2zM12 6v15"/>'}
    at = f'transform="translate({n(x)} {n(y)}) scale({size / 24:.3f})"'
    if name in lines:
        return f'<g {at} fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round">{lines[name]}</g>'
    return f'<path {at} fill="{color}" d="{ICONS[name]}"/>'


def button(pct, at, sign, labels, mode, h=48):
    """A badge that lines up under a tile. Uses the first of its labels that fits."""
    def draw(w, h):
        for label in labels:
            tw = width(label, SMALL, 23)
            if 20 + 9 + tw <= w - 18:
                break
        x = (w - 29 - tw) / 2
        return icon(sign, x, h / 2 - 10, 20, SOFT[mode]) + text(label, x + 29, h / 2 + 8, 23, SMALL, INK[mode]), ""
    return tile(pct, h, at, labels[0], draw, bg=None, r=h / 2, stroke=LINE[mode], below=0)


# ----------------------------------------------------------------------- name

def palette(face, size=8):
    """The main colour of a picture, in all its shades, lightest first. The shades that
    cover more of the picture come up more often."""
    pixels = np.asarray(face.resize((115, 115), Image.NEAREST)).reshape(-1, 4)
    found = []
    for r, g, b, a in pixels.tolist():
        hue, light, sat = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if a > 250 and sat > .45 and .2 < light < .75:
            found.append((hue, (r, g, b)))
    if len(found) < 200:
        return ["#e8807e", "#ea5a63", "#e64957", "#da4156", "#d3344e", "#c51a3d", "#97153c"]
    common = np.bincount([int(h * 24) % 24 for h, _ in found]).argmax() / 24 + 1 / 48
    found = [c for h, c in found if abs((h - common + .5) % 1 - .5) < .09]
    strip = Image.fromarray(np.array([found], "uint8")).quantize(size, method=Image.Quantize.MEDIANCUT)
    rgb = np.array(strip.getpalette()[:size * 3]).reshape(-1, 3)
    shades = sorted(((rgb[i] @ [.3, .6, .1], "#%02x%02x%02x" % tuple(rgb[i]), many) for many, i in strip.getcolors()), reverse=True)
    return [c for _, c, many in shades for _ in range(max(1, round(many / len(found) * 24)))]


def hero(rng, word, face, pct, at, mode, moving=True, h=272):
    """The profile picture, and the word in pixels of the same colours."""
    pic, space, cell, size = 190, 50, 15, 190
    head = Image.open(face).convert("RGBA")
    shades = palette(head)
    head = head.crop(head.getchannel("A").point(lambda v: 255 * (v > 40)).getbbox())  # centre what can be seen

    def draw(w, h):
        bx0, by0, bx1, by1 = bounds(word, "rubik-800", size)
        pw = pic * head.width / head.height
        left = (w - pw - space - bx1 + bx0) / 2
        x0, y0 = left + pw + space, (h - by1 + by0) / 2
        cols, rows = math.ceil((bx1 - bx0) / cell), math.ceil((by1 - by0) / cell)

        def shade(t):
            return shades[min(len(shades) - 1, max(0, int(t * len(shades))))]
        cells = ""
        for r in range(rows):
            for c in range(cols):
                t = r / rows * .7 + rng.random() * .45 - .05
                glint = rng.random() < .22, rng.uniform(-.3, .3), rng.uniform(7, 15), rng.random()
                anim = ""
                if moving and glint[0]:
                    a, b = shade(t), shade(t + glint[1])
                    anim = (f'<animate attributeName="fill" dur="{glint[2]:.1f}s" begin="-{glint[2] * glint[3]:.1f}s" '
                            f'repeatCount="indefinite" values="{a};{b};{a}"/>')
                cells += f'<rect x="{n(x0 + c * cell)}" y="{n(y0 + r * cell)}" width="{cell}" height="{cell}" fill="{shade(t)}">{anim}</rect>'
        letters = text(word, x0 - bx0, y0 - by0, size, "rubik-800")
        body = embed(head, left, (h - pic) / 2, pw, pic)
        return body + f'<g clip-path="url(#word)" shape-rendering="crispEdges">{cells}</g>', f'<clipPath id="word">{letters}</clipPath>'
    return tile(pct, h, at, word, draw, bg=None, r=14, stroke=LINE[mode], below=0)


def amelix(members, pct, at, mode, h=272):
    logo = Image.open(DATA / "amelix.webp").convert("RGBA")
    flat = Image.new("RGBA", logo.size, INK[mode])
    flat.putalpha(logo.getchannel("A"))

    def draw(w, h):
        lh = 164
        lw = lh * logo.width / logo.height
        line = f"{members:,} members" if members else "On Discord"
        tw, bw = width(line, STRONG, 30), width("Join", STRONG, 24) + 82
        left = (w - lw - 40 - max(tw, bw)) / 2
        x = left + lw + 40
        body = embed(flat, left, (h - lh) / 2, lw, lh) + text(line, x, 126, 30, STRONG, INK[mode])
        body += f'<rect x="{n(x)}" y="148" width="{n(bw)}" height="48" rx="24" fill="none" stroke="{SOFT[mode]}" stroke-width="2"/>'
        return body + icon("discord", x + 21, 160, 24, INK[mode]) + text("Join", x + 55, 180, 24, STRONG, INK[mode]), ""
    return tile(pct, h, at, "Amelix Foundation", draw, bg=None, r=14, stroke=LINE[mode], below=0)


# ----------------------------------------------------------------------- apps

def app_icon(repo, x, y, size, mode):
    """The app's own launcher icon, with the corners a phone would give it."""
    path = next((DATA / "icons").glob(f"{repo}.*"))
    kind = {"svg": "svg+xml"}.get(path.suffix[1:], path.suffix[1:])
    data = base64.b64encode(path.read_bytes()).decode()
    r = size * .225
    return (f'<clipPath id="icon"><rect x="{n(x)}" y="{n(y)}" width="{size}" height="{size}" rx="{n(r)}"/></clipPath>'
            f'<image x="{n(x)}" y="{n(y)}" width="{size}" height="{size}" clip-path="url(#icon)" href="data:image/{kind};base64,{data}"/>'
            f'<rect x="{n(x)}" y="{n(y)}" width="{size}" height="{size}" rx="{n(r)}" fill="none" stroke="{LINE[mode]}" stroke-width="2"/>')


def app(repo, name, about, pct, at, mode, h=226, size=112):
    def draw(w, h):
        return (app_icon(repo, (w - size) / 2, 4, size, mode) + text(name, w / 2, size + 54, 31, STRONG, INK[mode], "middle")
                + text(about, w / 2, size + 90, 23, SMALL, SOFT[mode], "middle")), ""
    return tile(pct, h, at, f"{name}. {about}", draw, bg=None, r=0)


# ------------------------------------------------------------- terminal tools

TERM, TEXT = "#1e1e2e", "#cdd6f4"
CW, LH, BAR = 9.6, 20, 56


def window(pct, at, name, about, draw, h=444):
    """A macOS window with a drawing in it."""
    def both(w, h):
        body, defs = draw(w, h)
        a, b = width(name, "instrument-650", 25), width(about, "instrument-500", 24)
        x = max((w - a - b - 14) / 2, 134)
        lights = "".join(f'<circle cx="{32 + i * 40}" cy="{BAR // 2}" r="11.5" fill="{c}" stroke="{e}"/>' for i, (c, e) in enumerate(
            [("#ff5f57", "#e0443e"), ("#febc2e", "#dea123"), ("#28c840", "#1aab29")]))
        body += (f'<rect width="{n(w)}" height="{BAR}" fill="url(#bar)"/><path d="M0 {BAR}h{n(w)}" stroke="#11111b" stroke-width="2"/>{lights}'
                 + text(name, x, 37, 25, "instrument-650", "#e4e6f1") + text(about, x + a + 14, 37, 24, "instrument-500", "#9399b2"))
        return body, defs + '<linearGradient id="bar" x2="0" y2="1"><stop stop-color="#3b3b52"/><stop offset="1" stop-color="#2f2f43"/></linearGradient>'
    return tile(pct, h, at, f"{name}, {about}", both, bg=TERM, r=20, stroke="#fff", glass=True, below=28)


def loopfetch(w, h):
    """A real `loopfetch --once`, redrawn cell by cell."""
    rows = json.loads((DATA / "loopfetch.json").read_text())
    k = min((w - 40) / (71 * CW), (h - BAR - 24) / (len(rows) * LH))
    ox, oy = 0, 0
    body = ""
    for r, row in enumerate(rows):
        y = oy + r * LH
        for x, chars, fg, bg, bold in row:
            fill, px = TEXT if fg == "default" else f"#{fg}", ox + x * CW
            if bg != "default":
                body += f'<rect x="{n(px)}" y="{n(y + 1)}" width="{n(len(chars) * CW + .3)}" height="{LH - 2}" fill="#{bg}"/>'
            plain = ""
            for i, ch in enumerate(chars):
                gx, my, mx = px + i * CW, y + LH / 2, px + i * CW + CW / 2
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
    x, y = (w - 71 * CW * k) / 2 - CW * k / 2, BAR + (h - BAR - len(rows) * LH * k) / 2
    return f'<g transform="translate({n(x)} {n(y)}) scale({k:.3f})">{body}</g>', ""

def kava(w, h, moving=True):
    """Six seconds of `kava --demo`, bar for bar."""
    k = json.loads((DATA / "kava.json").read_text())
    f, blend = np.array(k["bars"], float), 12
    for i in range(blend):  # ease the end back into the start so the loop has no seam
        a = (i + 1) / (blend + 1)
        f[-blend + i] = f[-blend + i] * (1 - a) + f[0] * a
    f = np.roll(f / f.max(), -int(f.sum(axis=1).argmax()), axis=0)  # open on the loudest moment
    count, left, base, tall = f.shape[1], 28, h - 28, h - BAR - 56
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
        body += f'<rect x="{n(left + c * step + 3)}" width="{n(step - 6)}" y="{ys[0]}" height="{hs[0]}">{anim}</rect>'
    ramp = [(0, "#2d1b69"), (.25, "#6a2c91"), (.5, "#c13584"), (.75, "#ff6b9d"), (1, "#ffd56b")]
    return (f'<g fill="url(#k)">{body}</g>',
            gradient("k", ramp, x1=0, y1=base, x2=0, y2=base - tall))


# --------------------------------------------------------------------- crates

def panes(rng, c):
    a, b = rng.randrange(24, 46), rng.randrange(16, 34)
    return f'<g fill="none" stroke="{c}" stroke-width="3"><rect x="2" y="2" width="68" height="48" rx="5"/><path d="M{a} 2v48M{a} {b}h{70 - a}"/></g>'


def knobs(rng, c):
    out = ""
    for y in (8, 26, 44):
        x = rng.randrange(10, 62)
        out += f'<path d="M2 {y}h68" stroke="{c}" stroke-width="3" opacity=".5"/><circle cx="{x}" cy="{y}" r="7" fill="{c}"/>'
    return out


def swatches(rng, c):
    hue = rng.random() * 360
    return "".join(f'<rect x="{k * 14 + 1}" y="2" width="14.5" height="48" fill="hsl({(hue + k * 32) % 360:.0f} 78% {66 - k * 5}%)"/>' for k in range(5))


def link(rng, c):
    y = [rng.randrange(8, 44) for _ in range(3)]
    return (f'<path d="M9 {y[0]}L37 {y[1]}" stroke="{c}" stroke-width="3"/><path d="M37 {y[1]}L63 {y[2]}" stroke="{c}" stroke-width="3" stroke-dasharray="5 6"/>'
            f'<circle cx="9" cy="{y[0]}" r="7" fill="{c}"/><circle cx="37" cy="{y[1]}" r="7" fill="{c}"/><circle cx="63" cy="{y[2]}" r="6" fill="none" stroke="{c}" stroke-width="3"/>')


def cube(rng, c):
    yaw, pitch = rng.uniform(.2, 1.3), rng.uniform(.4, .8)
    pts = []
    for i in range(8):
        x, y, z = ((i >> b & 1) * 2 - 1 for b in range(3))
        x, z = x * math.cos(yaw) - z * math.sin(yaw), x * math.sin(yaw) + z * math.cos(yaw)
        y, z = y * math.cos(pitch) - z * math.sin(pitch), y * math.sin(pitch) + z * math.cos(pitch)
        s = 62 / (z + 4.2)
        pts.append((36 + x * s, 26 + y * s))
    edges = "".join(f"M{n(pts[i][0])} {n(pts[i][1])}L{n(pts[i | b][0])} {n(pts[i | b][1])}" for i in range(8) for b in (1, 2, 4) if not i & b)
    return f'<path d="{edges}" fill="none" stroke="{c}" stroke-width="2.6" stroke-linecap="round"/>'


MARKS = {"panes": panes, "knobs": knobs, "swatches": swatches, "link": link, "cube": cube}


def crate(rng, name, lines, mark, pct, at, mode, h=158):
    ink, soft, line = {"dark": ("#e6ebf0", "#9198a1", "#30363d"), "light": ("#1f2328", "#59636e", "#d1d9e0")}[mode]

    def draw(w, h):
        body = f'<g transform="translate({n(w - 88)} 20) scale(.95)">{MARKS[mark](rng, soft)}</g>'
        body += text(name, 20, 52, 28, "jetbrains-700", ink)
        for k, s in enumerate(lines):
            body += text(s, 20, 104 + k * 31, 24, fill=soft)
        return body, ""
    return tile(pct, h, at, name, draw, bg=None, r=14, stroke=line)


def chip(sign, label, mode):
    """A badge that keeps its own size, for the bottom of the page."""
    ink, line = {"dark": ("#c4ccd4", "#30363d"), "light": ("#3b434b", "#d1d9e0")}[mode]
    w = round(width(label, "instrument-500", 13.5) + 44)
    body = (f'<rect x=".5" y=".5" width="{w - 1}" height="27" rx="13.5" fill="none" stroke="{line}"/>'
            + icon(sign, 11, 7, 14, ink) + text(label, 31, 18.8, 13.5, "instrument-500", ink))
    return svg(w, 28, label, body)


# ------------------------------------------------------------------ languages

# from GitHub's own list, github-linguist/linguist
LANGUAGES = {
    "Astro": "#ff5a03", "C": "#555555", "C#": "#7355dd", "C++": "#f34b7d", "CSS": "#663399", "Dart": "#00B4AB",
    "GLSL": "#5686a5", "Go": "#00ADD8", "HTML": "#e34c26", "Java": "#b07219", "JavaScript": "#f1e05a",
    "Kotlin": "#A97BFF", "Lua": "#000080", "Nix": "#7e7eff", "PL/pgSQL": "#336790", "Python": "#3572A5",
    "Rust": "#dea584", "SCSS": "#c6538c", "Shell": "#89e051", "Svelte": "#ff3e00", "Swift": "#F05138",
    "TypeScript": "#3178c6", "Typst": "#239dad", "Vue": "#41b883", "Zig": "#ec915c"}


def languages(rows, mode, w=FULL):
    """rows: (name, share, colour), drawn the way GitHub draws a repo's languages."""
    ink, soft = {"dark": ("#f0f3f6", "#9198a1"), "light": ("#1f2328", "#59636e")}[mode]
    x, body, gap = 0, "", 4
    for name, share, color in rows:
        size = share * w
        body += f'<rect x="{n(x)}" width="{n(max(size - gap, 2))}" height="20" fill="{color}"/>'
        x += size
    body = f'<g clip-path="url(#bar)">{body}</g>'
    items = [(name, f"{share * 100:.1f}%", color) for name, share, color in rows]
    sizes = [(width(a, "instrument-650", 25), width(b, "instrument-500", 25)) for a, b, _ in items]
    room = (w - sum(a + b + 33 for a, b in sizes)) / max(len(items) - 1, 1)
    space = min(40, room) if room >= 14 else 32  # one line if it can be, two if not
    x, y = 0, 66
    for (name, pct, color), (a, b) in zip(items, sizes):
        if x + a + b + 33 > w + 1:
            x, y = 0, y + 42
        body += f'<circle cx="{n(x + 8)}" cy="{y - 9}" r="8" fill="{color}"/>'
        body += text(name, x + 24, y, 25, "instrument-650", ink) + text(pct, x + 33 + a, y, 25, fill=soft)
        x += a + b + 33 + space
    label = "Languages: " + ", ".join(f"{a} {b * 100:.1f}%" for a, b, _ in rows)
    return svg(w, y + 12, label, body, f'<clipPath id="bar"><rect width="{w - gap}" height="20" rx="10"/></clipPath>')
