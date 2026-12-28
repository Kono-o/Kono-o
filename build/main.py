"""Rebuilds README.md and assets/ from profile.toml and what's on GitHub today.

    pip install -r build/requirements.txt
    python build/main.py               # today's page
    python build/main.py 2027-01-01    # any other day's
"""
import io
import json
import os
import random
import sys
import tomllib
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw

import art

ROOT = Path(__file__).parent.parent
ASSETS = ROOT / "assets"
CACHE = ASSETS / "cache.json"  # the last answers from GitHub and Discord
conf = tomllib.loads((ROOT / "build/profile.toml").read_text())
user = conf["user"]
# The pictures live on their own branch, as a single commit that is replaced every
# day. That keeps a megabyte of new SVG a day out of the history of main.
PICTURES = f"https://raw.githubusercontent.com/{user}/{user}/art"

old = json.loads(CACHE.read_text()) if CACHE.exists() else {}
new = {}


def fetch(url, optional=False):
    """GET some JSON. If the site is down, use the last answer it gave."""
    req = urllib.request.Request(url, headers={"User-Agent": "profile-readme"})
    if "api.github.com" in url and os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if optional and e.code == 404:
            return None
        print(f"{url}: {e}", file=sys.stderr)
    except (OSError, ValueError) as e:
        print(f"{url}: {e}", file=sys.stderr)
    return ...


def cached(key, value):
    new[key] = old.get(key) if value is ... else value
    return new[key]


# ------------------------------------------------------------- what's on GitHub

repos = fetch(f"https://api.github.com/users/{user}/repos?type=owner&per_page=100")
if repos is not ...:  # keep only what's needed, and only what anyone can see
    repos = [{"name": r["name"], "fork": r["fork"]} for r in repos if not r["private"]]
repos = cached("repos", repos)
if repos is None:
    sys.exit("GitHub didn't answer and there is no earlier answer to use")
public = {r["name"] for r in repos}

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
    """Today's avatar, or the one saved in build/data if GitHub won't give it up."""
    try:
        with urllib.request.urlopen(f"https://github.com/{user}.png?size=460", timeout=20) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGBA").resize((460, 460))
    except OSError as e:
        print(f"avatar: {e}", file=sys.stderr)
        return ROOT / "build/data/face.webp"
    if im.getextrema()[3][0] == 255:  # no see-through parts, so make it round
        mask = Image.new("L", im.size)
        ImageDraw.Draw(mask).ellipse((8, 8, 452, 452), fill=255)
        im.putalpha(mask)
    im.save(ASSETS / "face.webp", quality=88)
    return ASSETS / "face.webp"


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
    return f'<a href="{href}">{inner}</a>' if href else inner


def repo_url(repo):
    return f"https://github.com/{user}/{repo}" if repo in public else None


def themed(name, draw):
    for mode in ("dark", "light"):
        files[f"{name}-{mode}"] = draw(mode)


ASSETS.mkdir(exist_ok=True)
face = profile_picture()

# the name, with Amelix beside it
for mode in ("dark", "light"):
    for still in ("", "-still"):
        files[f"hero-{mode}{still}"] = art.hero(seeded("hero"), conf["word"], face, 66, "first", mode, moving=not still)
themed("amelix", lambda mode: art.amelix(members, 34, "last", mode))
top = picture("hero", conf["word"], 66) + a(discord, picture("amelix", "Join the Amelix Foundation on Discord", 34))

# apps, then a row of badges that lines up under them
tiles = badges = ""
for i, p in enumerate(conf["app"]):
    repo, at = p["repo"], place(i, conf["app"])
    themed(repo, lambda mode: art.app(repo, p["name"], p["line"], p["width"], at, mode))
    tiles += a(repo_url(repo), picture(repo, f"{p['name']}. {p['line']}", p["width"]))

    p["go"] = []
    if "web" in p:
        p["go"].append(("web", ["Web"], p["web"], "website"))
    if "guide" in p:
        p["go"].append(("guide", ["Guide"], p["guide"], "developer guide"))
    if version[repo]:
        p["go"].append(("android", [version[repo], "APK"], p.get("android") or f"{repo_url(repo)}/releases/latest", "Android app"))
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
    files[repo] = art.window(p["width"], at, repo, line, getattr(art, repo))
    if repo == "kava":
        files["kava-still"] = art.window(p["width"], at, repo, line, lambda w, h: art.kava(w, h, moving=False))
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
    return f"- {name}: {p.get('about') or ' '.join(p['lines']) + '.'}{go}"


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
    "", f"The language bar goes by size of code, across {len(counted)} public repos. A script redraws the page every night: [see how it works](build).",
    "", "</details>", "",
]
(ROOT / "README.md").write_text("\n".join(out))
CACHE.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n")
print(f"{today}: {len(files)} pictures, {sum(map(len, files.values())) // 1024} KB, {len(public)} repos, {members} members")
