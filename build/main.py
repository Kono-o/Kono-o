"""Rebuilds README.md and assets/ from profile.toml and what's on GitHub today.

    pip install -r build/requirements.txt
    python build/main.py               # today's page
    python build/main.py 2027-01-01    # any other day's
"""
import base64
import io
import json
import os
import random
import re
import sys
import tomllib
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path

from PIL import Image, ImageDraw

import art
from launcher import Launcher

ROOT = Path(__file__).parent.parent
ASSETS = ROOT / "assets"
ICONS = ASSETS / "icons"       # the last good icons
CACHE = ASSETS / "cache.json"  # the last answers from GitHub and Discord
conf = tomllib.loads((ROOT / "build/profile.toml").read_text())
user = conf["user"]
# The pictures live on their own branch, as a single commit that is replaced every
# time. That keeps a megabyte of new SVG a day out of the history of main.
PICTURES = f"https://raw.githubusercontent.com/{user}/{user}/art"

old = json.loads(CACHE.read_text()) if CACHE.exists() else {}
new = {}


def warn(what, e):
    print(f"::warning::{what}: {e}", file=sys.stderr)  # shows up on the workflow's page


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "profile-readme"})
    if "api.github.com" in url and os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def fetch(url, optional=False):
    """Some JSON, None if it's optional and isn't there, or ... if the site is down."""
    try:
        return json.loads(get(url))
    except (OSError, ValueError) as e:
        if optional and getattr(e, "code", None) == 404:
            return None
        warn(url, e)
    return ...


def cached(key, value):
    new[key] = old.get(key) if value is ... else value
    return new[key]


# ------------------------------------------------------------- what's on GitHub

repos = fetch(f"https://api.github.com/users/{user}/repos?type=owner&per_page=100")
if repos is not ...:  # keep only what's needed, and only what anyone can see
    keep = ("name", "fork", "archived", "description", "homepage")
    repos = [{k: r[k] for k in keep} for r in repos if not r["private"]]
repos = cached("repos", repos)
if repos is None:
    sys.exit("GitHub didn't answer and there is no earlier answer to use")
public = {r["name"]: r for r in repos}

# Follow renames. GitHub sends the old name on to the new one.
listed = conf["app"] + conf["terminal"] + conf["crate"] + conf["other"]
for p in listed:
    p["was"] = p["repo"]
    if p["repo"] not in public:
        now = fetch(f"https://api.github.com/repos/{user}/{p['repo']}", optional=True)
        name = cached(f"renamed/{p['repo']}", now if now in (None, ...) else now["name"])
        p["repo"] = name if name in public else p["repo"]

# A repo that isn't on the page yet joins the row at the bottom.
known = {p["repo"] for p in listed} | {user, *conf["hide"]}
conf["other"] += [{"repo": name, "was": name} for name, r in sorted(public.items())
                  if name not in known and not r["fork"] and not r.get("archived")]

counted = sorted(r["name"] for r in repos if not r["fork"] and r["name"] not in conf["skip_languages"])
total, where = Counter(), defaultdict(Counter)
with ThreadPoolExecutor(8) as pool:
    answers = list(pool.map(lambda r: fetch(f"https://api.github.com/repos/{user}/{r}/languages"), counted))
for name, answer in zip(counted, answers):
    for lang, size in (cached(f"languages/{name}", answer) or {}).items():
        lang = {"PLpgSQL": "PL/pgSQL"}.get(lang, lang)
        total[lang] += size
        where[lang][name] += size

ranked = total.most_common()
shown, rest = ranked[: conf["languages_shown"]], ranked[conf["languages_shown"]:]
everything = sum(total.values())
langs = [(lang, size / everything, art.LANGUAGES.get(lang, "#8b949e")) for lang, size in shown]
if rest:
    langs.append(("Other", sum(s for _, s in rest) / everything, "#8b949e"))

with ThreadPoolExecutor(8) as pool:
    answers = list(pool.map(
        lambda p: fetch(f"https://api.github.com/repos/{user}/{p['repo']}/releases/latest", optional=True), conf["app"]))
version = {p["repo"]: cached(f"version/{p['repo']}", r["tag_name"] if r not in (None, ...) else r)
           for p, r in zip(conf["app"], answers)}

invite = fetch(f"https://discord.com/api/v10/invites/{conf['discord']}?with_counts=true")
members = cached("members", invite if invite is ... else invite.get("approximate_member_count"))
discord = f"https://discord.gg/{conf['discord']}"


def profile_picture():
    """The avatar as it is now, or the last one if GitHub won't give it up."""
    try:
        im = Image.open(io.BytesIO(get(f"https://github.com/{user}.png?size=460"))).convert("RGBA").resize((460, 460))
    except OSError as e:
        warn("avatar", e)
        last = ASSETS / "face.webp"
        return last if last.exists() else ROOT / "build/data/face.webp"
    if im.getextrema()[3][0] == 255:  # no see-through parts, so make it round
        mask = Image.new("L", im.size)
        ImageDraw.Draw(mask).ellipse((8, 8, 452, 452), fill=255)
        im.putalpha(mask)
    im.save(ASSETS / "face.webp", quality=88)
    return ASSETS / "face.webp"


def newest(name, make):
    """Draw an icon from what's in its repo now. If that fails, keep the last good one."""
    path = ICONS / name
    try:
        path.write_bytes(make())
    except Exception as e:  # whatever is wrong with one icon, the page still goes out
        warn(f"icon {name}", repr(e))
    return path if path.exists() else None


def raw(repo, path):
    return get(f"https://raw.githubusercontent.com/{user}/{repo}/HEAD/{path}")


def app_icon(p):
    """The file named in the profile, or else the launcher icon in the app's Android project."""
    repo = p["repo"]
    if "icon" not in p:
        tree = json.loads(get(f"https://api.github.com/repos/{user}/{repo}/git/trees/HEAD?recursive=1"))
        return Launcher([f["path"] for f in tree["tree"]], lambda path: raw(repo, path)).draw().encode()
    data, kind = raw(repo, p["icon"]), "svg+xml"
    if not p["icon"].endswith(".svg"):
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        im.thumbnail((288, 288))
        out = io.BytesIO()
        im.save(out, "WEBP", quality=92)
        data, kind = out.getvalue(), "webp"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><image width="1" height="1" '
            f'href="data:image/{kind};base64,{base64.b64encode(data).decode()}"/></svg>\n').encode()


def server_logo():
    im = Image.open(io.BytesIO(raw(*conf["logo"].split("/", 1)))).convert("RGBA")
    im = im.crop(im.getchannel("A").getbbox())
    im.thumbnail((560, 560))
    out = io.BytesIO()
    im.save(out, "WEBP", quality=90)
    return out.getvalue()


# --------------------------------------------------------------------- pictures

today = sys.argv[1] if len(sys.argv) > 1 else datetime.now(timezone.utc).date().isoformat()
date.fromisoformat(today)
files = {}


def seeded(name):
    return random.Random(f"{today}/{name}")


def place(i, row):
    return "only" if len(row) == 1 else "first" if i == 0 else "last" if i == len(row) - 1 else "middle"


def picture(name, alt, width=None):
    """An <img>, plus whichever dark, light and reduced-motion versions were drawn."""
    themed, still = f"{name}-dark" in files, f"{name}-still" in files or f"{name}-dark-still" in files
    sources = []
    if themed and still:
        sources.append(("(prefers-reduced-motion: reduce) and (prefers-color-scheme: light)", f"{name}-light-still"))
        sources.append(("(prefers-reduced-motion: reduce)", f"{name}-dark-still"))
    elif still:
        sources.append(("(prefers-reduced-motion: reduce)", f"{name}-still"))
    if themed:
        sources.append(("(prefers-color-scheme: light)", f"{name}-light"))
    size = f' width="{width}%"' if width else ""
    img = f'<img src="{PICTURES}/{name}{"-dark" if themed else ""}.svg"{size} align="top" alt="{alt}">'
    if not sources:
        return img
    return "<picture>" + "".join(f'<source media="{m}" srcset="{PICTURES}/{s}.svg">' for m, s in sources) + img + "</picture>"


def a(href, inner):
    return f'<a href="{escape(href)}">{inner}</a>' if href else inner


def repo_url(repo):
    return f"https://github.com/{user}/{repo}" if repo in public else None


def themed(name, draw):
    for mode in ("dark", "light"):
        files[f"{name}-{mode}"] = draw(mode)


ICONS.mkdir(parents=True, exist_ok=True)
face = profile_picture()
with ThreadPoolExecutor(8) as pool:
    logo = pool.submit(newest, "amelix.webp", server_logo)
    icons = list(pool.map(lambda p: newest(f"{p['was']}.svg", lambda: app_icon(p)), conf["app"]))
logo = logo.result()

# the name, with Amelix beside it
for mode in ("dark", "light"):
    for still in ("", "-still"):
        files[f"hero-{mode}{still}"] = art.hero(seeded("hero"), conf["word"], conf["pixels"], face, 66, "first", mode, moving=not still)
themed("amelix", lambda mode: art.amelix(logo, members, 34, "last", mode))
top = picture("hero", conf["word"], 66) + a(discord, picture("amelix", "Join the Amelix Foundation on Discord", 34))

# apps, then a row of badges that lines up under them
tiles = badges = ""
for i, p in enumerate(conf["app"]):
    repo, at = p["repo"], place(i, conf["app"])
    themed(repo, lambda mode: art.app(icons[i], p["name"], p["line"], p["width"], at, mode))
    tiles += a(repo_url(repo), picture(repo, f"{p['name']}. {p['line']}", p["width"]))

    p["go"] = []
    site = (public.get(repo, {}).get("homepage") or "").strip()
    if re.match(r"https?://", site):
        p["go"].append(("guide", ["Guide"], site, "developer guide") if p.get("site") == "guide" else ("web", ["Web"], site, "website"))
    if version[repo]:
        page = site.rstrip("/") + p["android"] if site and "android" in p else f"{repo_url(repo)}/releases/latest"
        p["go"].append(("android", [version[repo], "APK"], page, "Android app"))
    if not p["go"]:
        p["go"].append(("github", ["Source"], repo_url(repo), "source code"))
    for k, (sign, labels, href, what) in enumerate(p["go"]):
        spot = "first" if at == "first" and k == 0 else "last" if at == "last" and k == len(p["go"]) - 1 else "middle"
        part = p["width"] / len(p["go"])
        themed(f"{repo}-{sign}", lambda mode: art.button(part, spot, sign, labels, mode))
        badges += a(href, picture(f"{repo}-{sign}", f"{p['name']} {what}", f"{part:g}"))

# terminal tools
terminals = ""
for i, p in enumerate(conf["terminal"]):
    repo, at = p["repo"], place(i, conf["terminal"])
    line = p["line"] + ("" if repo in public else ", not public yet")
    files[repo] = art.window(p["width"], at, repo, line, getattr(art, p["was"]))
    if p["was"] == "kava":
        files[f"{repo}-still"] = art.window(p["width"], at, repo, line, lambda w, h: art.kava(w, h, moving=False))
    terminals += a(repo_url(repo), picture(repo, f"{repo}, {line}", p["width"]))

# crates, and the rest
crates = others = ""
for i, p in enumerate(conf["crate"]):
    themed(p["repo"], lambda mode: art.crate(seeded(p["repo"]), p["repo"], p["lines"], p["mark"], p["width"], place(i, conf["crate"]), mode))
    crates += a(repo_url(p["repo"]), picture(p["repo"], p["repo"], p["width"]))
for p in conf["other"]:
    if p["repo"] in public:
        themed(p["repo"], lambda mode: art.chip("github", p["repo"], mode))
        others += a(repo_url(p["repo"]), picture(p["repo"], p["repo"])) + " "

themed("languages", lambda mode: art.languages(langs, mode))

for old_file in ASSETS.glob("*.svg"):
    old_file.unlink()
for name, content in files.items():
    (ASSETS / f"{name}.svg").write_text(content)

# ----------------------------------------------------------------------- README


def described(p, name):
    href = repo_url(p["repo"])
    name = f"**[{name}]({href})**" if href else f"**{name}** (not public yet)"
    go = "".join(f" [{what[0].upper() + what[1:]}]({href})." for _, _, href, what in p.get("go", []) if what != "source code")
    about = p.get("about") or " ".join(p.get("lines", []))
    if not about:  # not in the profile, so take GitHub's word for it
        about = re.sub(r"([\\`*_\[\]<>|~])", r"\\\1", " ".join((public[p["repo"]].get("description") or "").split()))
    return f"- {name}" + (f": {about.rstrip('.')}." if about else "") + go


share = ", ".join(f"{lang} {size * 100:.1f}%" for lang, size, _ in langs)
out = [
    "<!-- Generated. Edit build/profile.toml instead. -->", "",
    f'<p>{top}</p>', "",
    conf["intro"], "",
    f"<p>{tiles}{badges}</p>", "",
    f"<p>{terminals}</p>", "",
    f"<p>{crates}</p>", "",
    f"<p>{picture('languages', 'Languages: ' + share, 100)}</p>", "",
    f'<p align="center">{others.strip()}</p>', "",
    "<details>", "<summary>All of it in words</summary>", "<br>", "",
    *[described(p, p["name"]) for p in conf["app"]],
    *[described(p, p["repo"]) for p in conf["terminal"] + conf["crate"] + conf["other"]],
    f"- **[Amelix Foundation]({discord})**: the Discord server.",
    "", f"The language bar goes by size of code, across {len(counted)} public repos. A script redraws the page every hour from what's in the repos: [see how it works](build).",
    "", "</details>", "",
]
(ROOT / "README.md").write_text("\n".join(out))
CACHE.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n")
print(f"{today}: {len(files)} pictures, {sum(map(len, files.values())) // 1024} KB, {len(public)} repos, {members} members")
