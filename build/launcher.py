"""Finds an Android app's launcher icon in its repo and redraws it as an SVG.

It goes the way Android does: the manifest names the icon, the icon names its layers,
and each layer is a vector, a shape, a colour or a picture. Anything it can't draw
properly raises, so that the page keeps the last good icon rather than a wrong one.
"""
import base64
import io
import re
import xml.etree.ElementTree as ET

from PIL import Image

A = "{http://schemas.android.com/apk/res/android}"
AAPT = "{http://schemas.android.com/aapt}attr"
DENSITY = ["ldpi", "mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi", "anydpi"]
BUILT_IN = {"white": "#ffffffff", "black": "#ff000000", "transparent": "#00000000"}
# what each element may have on it without the drawing coming out wrong
KNOWN = {
    "vector": "name width height viewportWidth viewportHeight autoMirrored",
    "group": "name translateX translateY scaleX scaleY rotation pivotX pivotY",
    "clip-path": "name pathData",
    "path": "name pathData fillColor fillAlpha fillType strokeColor strokeAlpha strokeWidth strokeLineCap strokeLineJoin strokeMiterLimit",
}


class Launcher:
    def __init__(self, paths, read):
        """paths: every file in the repo. read: a path in, its bytes out."""
        self.paths, self.read, self.defs, self.ids, self.values = paths, read, "", 0, None

    def draw(self):
        manifests = [p for p in self.paths if p.endswith("src/main/AndroidManifest.xml")]
        for path in sorted(manifests, key=lambda p: (p.count("/"), p != "app/src/main/AndroidManifest.xml", p)):
            root = ET.fromstring(self.read(path))
            app = root.find("application")
            starts = any(c.get(A + "name") == "android.intent.category.LAUNCHER" for c in root.iter("category"))
            if app is not None and starts and app.get(A + "icon"):
                self.res = path.removesuffix("AndroidManifest.xml") + "res/"
                body = self.drawable(app.get(A + "icon"))
                # a launcher shows the middle 72 of an adaptive icon's 108 units
                return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="18 18 72 72"><defs>{self.defs}</defs>{body}</svg>\n'
        raise ValueError("no app with a launcher icon")

    # ------------------------------------------------------------ resources

    def find(self, kind, name):
        """The version of a resource that a new, sharp phone in its light theme would use."""
        best = None
        for path in self.paths:
            m = re.fullmatch(re.escape(self.res) + kind + r"((?:-[^/]+)?)/" + re.escape(name) + r"(?:\.9)?\.(xml|png|webp|jpg)", path)
            if not m:
                continue
            rank = [0, 0]
            for q in m[1].split("-")[1:]:
                if q in DENSITY:
                    rank[0] = DENSITY.index(q) + 1
                elif re.fullmatch(r"v\d+", q):
                    rank[1] = int(q[1:])
                else:  # for some languages, night mode, landscape...
                    break
            else:
                best = max(best or ([-1], ""), (rank, path))
        if not best:
            raise ValueError(f"no {kind}/{name}")
        return best[1]

    def color(self, value):
        """An Android colour as an SVG colour and its opacity."""
        while value.startswith("@"):
            name = value.split("/")[-1]
            if value.startswith("@android:color/"):
                value = BUILT_IN[name]
                continue
            if self.values is None:
                self.values = {}
                for path in self.paths:
                    if re.fullmatch(re.escape(self.res) + r"values/[^/]+\.xml", path):
                        for c in ET.fromstring(self.read(path)).iter("color"):
                            self.values[c.get("name")] = (c.text or "").strip()
            value = self.values[name]
        h = value.removeprefix("#")
        if not value.startswith("#") or not re.fullmatch(r"[0-9a-fA-F]+", h) or len(h) not in (3, 4, 6, 8):
            raise ValueError(f"colour {value}")
        if len(h) < 5:
            h = "".join(c * 2 for c in h)
        return ("#" + h[2:], int(h[:2], 16) / 255) if len(h) == 8 else ("#" + h, 1)

    def drawable(self, ref):
        """Anything that fills the 108 by 108 square."""
        if ref.startswith("#") or ref.startswith(("@color/", "@android:color/")):
            color, alpha = self.color(ref)
            return f'<rect width="108" height="108" fill="{color}" fill-opacity="{alpha:.3g}"/>'
        m = re.fullmatch(r"@(drawable|mipmap)/(\w+)", ref)
        if not m:
            raise ValueError(f"drawable {ref}")
        path = self.find(*m.groups())
        data = self.read(path)
        if path.endswith(".xml"):
            return self.element(ET.fromstring(data))
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        im.thumbnail((432, 432))
        out = io.BytesIO()
        im.save(out, "WEBP", quality=92)
        return ('<image width="108" height="108" preserveAspectRatio="none" '
                f'href="data:image/webp;base64,{base64.b64encode(out.getvalue()).decode()}"/>')

    def inside(self, e):
        """What an element shows: a reference, or a drawing written out within it."""
        if e.get(A + "drawable"):
            return self.drawable(e.get(A + "drawable"))
        inner = [c for attr in e if attr.tag == AAPT for c in attr] or list(e)
        if len(inner) != 1:
            raise ValueError(f"<{e.tag}> with {len(inner)} drawings")
        return self.element(inner[0])

    def element(self, e):
        if e.tag == "adaptive-icon":
            return "".join(self.inside(e.find(layer)) for layer in ("background", "foreground"))
        if e.tag == "layer-list":
            if any(set(i.attrib) - {A + "drawable", A + "id"} for i in e):
                raise ValueError("layer-list with positions")
            return "".join(map(self.inside, e))
        if e.tag == "inset":
            sides = []
            for side in ("Left", "Top", "Right", "Bottom"):
                v = e.get(A + "inset" + side) or e.get(A + "inset") or "0"
                number = float(re.match(r"-?[\d.]+", v)[0])
                sides.append(number * 1.08 if v.endswith("%") else number)
            left, top, right, bottom = sides
            return (f'<g transform="translate({left:g} {top:g}) scale({(108 - left - right) / 108:.5g} {(108 - top - bottom) / 108:.5g})">'
                    f"{self.inside(e)}</g>")
        if e.tag == "color":
            return self.drawable(e.get(A + "color"))
        if e.tag == "shape":
            if e.get(A + "shape", "rectangle") != "rectangle" or {c.tag for c in e} - {"solid", "gradient"}:
                raise ValueError("shape with more than a fill")
            if e.find("gradient") is not None:
                return f'<rect width="108" height="108" fill="url(#{self.shape_gradient(e.find("gradient"))})"/>'
            return self.drawable(e.find("solid").get(A + "color"))
        if e.tag == "vector":
            self.check(e)
            w, h = float(e.get(A + "viewportWidth")), float(e.get(A + "viewportHeight"))
            return f'<g transform="scale({108 / w:.6g} {108 / h:.6g})">{self.shapes(e)}</g>'
        raise ValueError(f"<{e.tag}>")

    # -------------------------------------------------------------- vectors

    def check(self, e):
        odd = {k for k in e.attrib if k.removeprefix(A) not in KNOWN.get(e.tag, "").split() and k.startswith(A)}
        if e.tag not in KNOWN or odd:
            raise ValueError(f"<{e.tag}> {' '.join(k.removeprefix(A) for k in odd)}")

    def new_id(self):
        self.ids += 1
        return f"i{self.ids}"

    def shapes(self, parent):
        out, close = "", ""
        for e in parent:
            if e.tag == AAPT:
                continue
            self.check(e)
            get = lambda k, d=0: float(e.get(A + k, d))
            if e.tag == "clip-path":  # covers everything after it in its group
                i = self.new_id()
                self.defs += f'<clipPath id="{i}"><path d="{e.get(A + "pathData")}"/></clipPath>'
                out, close = out + f'<g clip-path="url(#{i})">', close + "</g>"
            elif e.tag == "group":
                px, py = get("pivotX"), get("pivotY")
                out += (f'<g transform="translate({get("translateX") + px:g} {get("translateY") + py:g}) rotate({get("rotation"):g}) '
                        f'scale({get("scaleX", 1):g} {get("scaleY", 1):g}) translate({-px:g} {-py:g})">{self.shapes(e)}</g>')
            elif e.tag == "path":
                out += self.path(e)
            else:
                raise ValueError(f"<{e.tag}> in a vector")
        return out + close

    def path(self, e):
        s = f'<path d="{e.get(A + "pathData")}"'
        for what in ("fill", "stroke"):
            value, alpha = e.get(A + what + "Color"), float(e.get(A + what + "Alpha", 1))
            inner = next((a[0] for a in e if a.tag == AAPT and a.get("name") == f"android:{what}Color"), None)
            if inner is not None:
                paint = f"url(#{self.gradient(inner)})"
            elif value:
                paint, own = self.color(value)
                alpha *= own
            else:
                paint = "none"
            s += f' {what}="{paint}"' + (f' {what}-opacity="{alpha:.3g}"' if alpha < 1 else "")
        if e.get(A + "fillType") == "evenOdd":
            s += ' fill-rule="evenodd"'
        s += f' stroke-width="{e.get(A + "strokeWidth", 0)}"'
        for k, v in (("strokeLineCap", "stroke-linecap"), ("strokeLineJoin", "stroke-linejoin"), ("strokeMiterLimit", "stroke-miterlimit")):
            if e.get(A + k):
                s += f' {v}="{e.get(A + k)}"'
        return s + "/>"

    def stops(self, e):
        given = [(float(i.get(A + "offset")), i.get(A + "color")) for i in e.findall("item")]
        if not given:
            three = [e.get(A + k) for k in ("startColor", "centerColor", "endColor")]
            given = [(o, c) for o, c in zip((0, .5, 1), three) if c]
        return "".join('<stop offset="{:g}" stop-color="{}" stop-opacity="{:.3g}"/>'.format(o, *self.color(c)) for o, c in given)

    def gradient(self, e):
        if e.tag != "gradient" or e.get(A + "type", "linear") not in ("linear", "radial"):
            raise ValueError(f"<{e.tag}> {e.get(A + 'type')} as a colour")
        i, kind = self.new_id(), e.get(A + "type", "linear")
        names = {"linear": {"startX": "x1", "startY": "y1", "endX": "x2", "endY": "y2"},
                 "radial": {"centerX": "cx", "centerY": "cy", "gradientRadius": "r"}}[kind]
        at = "".join(f' {v}="{e.get(A + k, 0)}"' for k, v in names.items())
        spread = {"mirror": "reflect", "repeat": "repeat"}.get(e.get(A + "tileMode"), "pad")
        self.defs += f'<{kind}Gradient id="{i}" gradientUnits="userSpaceOnUse" spreadMethod="{spread}"{at}>{self.stops(e)}</{kind}Gradient>'
        return i

    def shape_gradient(self, e):
        if e.get(A + "type", "linear") != "linear":
            raise ValueError("round gradient in a shape")
        # Android's angles turn anticlockwise from left-to-right, in steps of 45
        ends = {0: (0, 0, 1, 0), 45: (0, 1, 1, 0), 90: (0, 1, 0, 0), 135: (1, 1, 0, 0),
                180: (1, 0, 0, 0), 225: (1, 0, 0, 1), 270: (0, 0, 0, 1), 315: (0, 0, 1, 1)}[int(float(e.get(A + "angle", 0))) % 360]
        i = self.new_id()
        self.defs += '<linearGradient id="{}" x1="{}" y1="{}" x2="{}" y2="{}">{}</linearGradient>'.format(i, *ends, self.stops(e))
        return i
