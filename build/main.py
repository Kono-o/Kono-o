"""Rebuilds README.md and assets/ from profile.toml and what's on GitHub today.

    pip install -r build/requirements.txt
    python build/main.py               # today's page
    python build/main.py 2027-01-01    # any other day's
"""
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
langs = [(lang, size / everything, [r for r, _ in where[lang].most_common()]) for lang, size in shown]
if rest:
    langs.append(("Other", sum(s for _, s in rest) / everything, [lang for lang, _ in rest]))

versions = {}
for p in conf["flagship"]:
    release = fetch(f"https://api.github.com/repos/{user}/{p['repo']}/releases/latest", optional=True)
    versions[p["repo"]] = cached(f"version/{p['repo']}", release["tag_name"] if release not in (None, ...) else release)

invite = fetch(f"https://discord.com/api/v10/invites/{conf['discord']}?with_counts=true")
members = cached("members", invite if invite is ... else invite.get("approximate_member_count"))
discord = f"https://discord.gg/{conf['discord']}"

# --------------------------------------------------------------------- pictures

today = sys.argv[1] if len(sys.argv) > 1 else datetime.now(timezone.utc).date().isoformat()
date.fromisoformat(today)


def seeded(name):
    return random.Random(f"{today}/{name}")


ASSETS.mkdir(exist_ok=True)
files = {}
for mode in ("dark", "light"):
    files[f"header-{mode}"] = art.header(seeded("header"), conf["word"], mode)
    files[f"header-{mode}-still"] = art.header(seeded("header"), conf["word"], mode, moving=False)
    files[f"languages-{mode}"] = art.languages(langs, mode)
files["tractatus"] = art.tractatus(seeded("tractatus"))
files["lift"] = art.lift(seeded("lift"))
files["glypher"] = art.glypher(seeded("glypher"))
files["glypher-still"] = art.glypher(seeded("glypher"), moving=False)
files["loopfetch"] = art.loopfetch()
files["kava"] = art.kava()
files["kava-still"] = art.kava(moving=False)
files["amelix"] = art.amelix(seeded("amelix"), members)
for name, content in files.items():
    (ASSETS / f"{name}.svg").write_text(content)

# ----------------------------------------------------------------------- README


def picture(name, alt, width=100):
    """An <img>, plus whichever dark, light and reduced-motion versions exist."""
    themed, still = f"{name}-dark" in files, f"{name}-still" in files or f"{name}-dark-still" in files
    sources = []
    if themed and still:
        sources.append(("(prefers-reduced-motion: reduce) and (prefers-color-scheme: light)", f"{name}-light-still"))
        sources.append(("(prefers-reduced-motion: reduce)", f"{name}-dark-still"))
    elif still:
        sources.append(("(prefers-reduced-motion: reduce)", f"{name}-still"))
    if themed:
        sources.append(("(prefers-color-scheme: light)", f"{name}-light"))
    img = f'<img src="{PICTURES}/{name}{"-dark" if themed else ""}.svg" width="{width}%" alt="{alt}">'
    if not sources:
        return img
    return "<picture>" + "".join(f'<source media="{m}" srcset="{PICTURES}/{s}.svg">' for m, s in sources) + img + "</picture>"


def url(repo):
    return f"https://github.com/{user}/{repo}"


def linked(repo, inner):
    return f'<a href="{url(repo)}">{inner}</a>' if repo in public else inner


out = ["<!-- Generated. Edit build/profile.toml instead. -->", ""]
out += [f'<h1 align="center">{picture("header", conf["word"])}</h1>', ""]
out += [conf["intro"], ""]
out += [" · ".join([f"**[Amelix on Discord]({discord})**"] + [f"[{p['name']}]({p['links'][0][1]})" for p in conf["flagship"]]), ""]

for p in conf["flagship"]:
    out += ["<br>", "", linked(p["repo"], picture(p["art"], p["name"])), ""]
    out += [f"### {p['name']}", "", p["about"], ""]
    links = [f"**[{label}]({href})**" for label, href in p["links"]]
    if p["repo"] in public:
        links.append(f"[Source]({url(p['repo'])})")
    if versions[p["repo"]]:
        links.append(f"[{versions[p['repo']]}]({url(p['repo'])}/releases/latest)")
    out += [" · ".join(links), ""]

out += ["<br>", "", "### In the terminal", ""]
out += ["<p>" + "\n".join(linked(p["repo"], picture(p["art"], p["repo"], p["width"])) for p in conf["terminal"]) + "</p>", ""]
for p in conf["terminal"]:
    name = f"**[{p['repo']}]({url(p['repo'])})**" if p["repo"] in public else f"**{p['repo']}** (not public yet)"
    out += [f"{name}  ", p["about"], ""]

for g in conf["group"]:
    out += [f"### {g['title']}", ""]
    if "note" in g:
        out += [g["note"], ""]
    out += [f"- **[{repo}]({url(repo)})**: {about}" for repo, about in g["items"] if repo in public] + [""]

out += ["### Languages", ""]
out += [picture("languages", "Share of code by language: " + ", ".join(f"{a} {b * 100:.1f}%" for a, b, _ in langs)), ""]
out += [f"By size of code, across {len(counted)} public repos.", ""]

out += ["### Amelix", "", f'<a href="{discord}">{picture("amelix", "Amelix Foundation on Discord")}</a>', ""]
out += [f"**[Join the Discord]({discord})** · [Logos, banners and Blender files]({url('amelix-assets')})", ""]
out += ["<br>", "", f"<sub>A script redraws this page every day: new stripes, another shelf of books, a different weight on the bar. <a href=\"build\">See how it works</a>.</sub>", ""]

(ROOT / "README.md").write_text("\n".join(out))
CACHE.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n")
print(f"{today}: {len(files)} pictures, {sum(map(len, files.values())) // 1024} KB, {len(public)} repos, {members} members")
