# How the page works

`main.py` asks GitHub which repos are public, what they're written in and what their latest releases are, asks Discord how many people are on Amelix, then writes the README and draws every picture. A [workflow](../.github/workflows/redraw.yml) runs it each night and on every push to this folder.

- **Change words or links:** edit [`profile.toml`](profile.toml) and push.
- **Repos that aren't public** have no link until the day they're published. An app's Android button appears with its first release.
- **Pictures** are drawn by [`art.py`](art.py), seeded by the date. They go on the [`art`](../../../tree/art) branch, which only ever has one commit.

```sh
pip install -r build/requirements.txt
python build/main.py               # today
python build/main.py 2027-01-01    # any other day
```

| Picture | Where it comes from |
| --- | --- |
| Name | My current profile picture, and the word cut out of stripes that drift with a looping noise field |
| Apps | Their launcher icons, copied into [`data/icons`](data/icons) |
| loopfetch, kava | Recordings of the real programs, in [`data`](data) |
| Crates | Small marks, each a little different every day |
| Languages | Bytes of code in public repos, in GitHub's own colors |

Every row is a line of images whose widths add up to 100%, with the gaps drawn into the images. That's what keeps the buttons under their tiles on any screen.

The [fonts](fonts) are Sora, Instrument Sans and JetBrains Mono, cut down to Latin. All are under the SIL Open Font License.
