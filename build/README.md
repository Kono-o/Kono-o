# How the page works

`main.py` asks GitHub which repos are public, what they're written in, where their websites are and what their latest releases are. It takes each app's icon out of its repo and asks Discord how many people are on Amelix, then writes the README and draws every picture. A [workflow](../.github/workflows/redraw.yml) runs it every hour and on every push to this folder.

- **Change words:** edit [`profile.toml`](profile.toml) and push.
- **Change a link:** set the repo's website on GitHub.
- **Change an icon:** change it in the app. [`launcher.py`](launcher.py) reads the Android project the way a phone would. If it can't draw something, the last good icon stays and the workflow run shows a warning.
- **New public repos** join the row at the bottom, with their GitHub description. Renamed ones are followed.
- **Repos that aren't public** have no link until the day they're published. An app's Android button appears with its first release.
- **Pictures** are drawn by [`art.py`](art.py), seeded by the date. They go on the [`art`](../../../tree/art) branch, which only ever has one commit.

```sh
pip install -r build/requirements.txt
python build/main.py               # today
python build/main.py 2027-01-01    # any other day
```

| Picture | Where it comes from |
| --- | --- |
| Name | My current profile picture, and the word in pixels of its main colour. The letters are drawn in [`profile.toml`](profile.toml) |
| Apps | Their launcher icons, from their repos |
| Amelix | The logo in [amelix-assets](https://github.com/Kono-o/amelix-assets), and the member count from Discord |
| loopfetch, kava | Recordings of the real programs, in [`data`](data) |
| Crates | Small marks, each a little different every day |
| Languages | Bytes of code in public repos, in GitHub's own colors |

Every row is a line of images whose widths add up to 100%, with the gaps drawn into the images. That's what keeps the buttons under their tiles on any screen.

The [fonts](fonts) are Instrument Sans and JetBrains Mono, cut down to Latin. All are under the SIL Open Font License.
