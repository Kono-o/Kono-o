# How the page works

`main.py` asks GitHub which repos are public, what they're written in and what their latest releases are, asks Discord how many people are on Amelix, then writes the README and draws every picture. A [workflow](../.github/workflows/redraw.yml) runs it each night and on every push to this folder.

- **Change words or links:** edit [`profile.toml`](profile.toml) and push.
- **Repos that aren't public** lose their link, and get it back the day they're published.
- **Pictures** are drawn by [`art.py`](art.py), seeded by the date. They go on the [`art`](../../../tree/art) branch, which only ever has one commit.

```sh
pip install -r build/requirements.txt
python build/main.py               # today
python build/main.py 2027-01-01    # any other day
```

| Picture | Where it comes from |
| --- | --- |
| Header | Stripes pushed around by a looping noise field, thickened wherever the word is |
| Tractatus | Books picked and bound at random until the shelf is full |
| Lift Tracker | A random weight, and the plates that add up to it |
| Glypher | Glyphs recorded from the app, on the phone's 137 LEDs |
| loopfetch, kava | Recordings of the real programs, in [`data`](data) |
| Amelix | The logo, and a planet striped like the one in the logo |

The [fonts](fonts) are Unbounded, Instrument Sans, Newsreader, Oxanium, JetBrains Mono and DSEG7, cut down to Latin. All are under the SIL Open Font License.
