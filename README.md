# forest-walk

A pseudo-3D walk through a forest, right in your terminal. A hiker walks (or
runs) down a winding path over hills while pines grow out of the haze, the sun crosses the
sky, and night brings out the moon and the stars.

It is made to sit in a pane next to your work. If you run your coding agents in
[Herdr](https://github.com/herdrdev/herdr), they float in as balloons when
they need you or when they finish: double jump to catch one and read what it
says.

![forest-walk running in a Herdr dashboard, next to cswap, btop and lazydocker](docs/dashboard.png)

Single file, pure Python standard library, about 20% of one CPU core (5% with
`--normal`).

## Install

Requires Python 3.12+, macOS or Linux, and a terminal with 24-bit color
(Ghostty, iTerm2, WezTerm, Kitty, Alacritty, Windows Terminal via WSL...). The
default small pixels also need a font that draws Unicode sextant characters; if
you see boxes or odd symbols, run with `--normal`.
macOS Terminal.app does not support 24-bit color.

With Homebrew (macOS or Linux):

```sh
brew install davidivab/tap/forest-walk
```

Or with uv or pipx:

```sh
uv tool install git+https://github.com/davidivab/forest-walk
# or
pipx install git+https://github.com/davidivab/forest-walk
```

Then run `forest-walk`.

Or just grab the file and run it:

```sh
curl -O https://raw.githubusercontent.com/davidivab/forest-walk/main/forest_walk.py
python3 forest_walk.py
```

### As a Herdr plugin

```sh
herdr plugin install davidivab/forest-walk
herdr plugin pane open --plugin davidivab.forest-walk --entrypoint walk
```

The pane opens in a split next to the focused pane. To open it with a key, add
this to Herdr's `config.toml`:

```toml
[[keys.command]]
key = "prefix+w"
type = "plugin_action"
command = "davidivab.forest-walk.open"
description = "open forest walk"
```

The plugin needs Python 3.12 or newer on `PATH` (macOS ships 3.9 as `python3`;
`brew install python` gives you a newer one). It runs on macOS and Linux.

## Keys

| Key | What it does |
| --- | --- |
| `↑` `↓` | Speed, from 3 to 20 km/h in steps of 1 km/h. It starts at 3 km/h. |
| `←` `→` | Bend the path 5% of the screen per press, up to 30%. It straightens back on its own. Keep turning one way to pan the backdrop: a city to the far left, the desert to the far right. |
| `space` | Jump. Press again in the air to double jump. |
| `q` | Quit. Your score is kept for next time. |

Below 8 km/h the hiker walks, from 8 km/h it runs, and from 12 km/h it
sprints, swinging its arms.

## Puddles, rocks and score

From 12 km/h, puddles and rocks show up on the path:

- **Puddle**: jump once.
- **Rock**: double jump.

The number in the top-right corner counts the obstacles you cleared in a row.
Hitting one resets it to 0, and three hits in a row send you back to 3 km/h.

## Agent balloons (Herdr)

When forest-walk runs inside a [Herdr](https://github.com/herdrdev/herdr)
pane, it checks your agents every few seconds:

- **Red balloon**: an agent is blocked, waiting for your approval or answer.
- **Blue balloon**: an agent finished its work.

Balloons appear far down the path and float toward you, while walking or
running. Double jump to catch one: a speech bubble opens with the agent, its
workspace and tab, its task and the last lines of its screen, and the walk
pauses while you read. Press `space` to close it and keep walking at the same
speed.

A missed balloon comes back at the end of the queue, and queued balloons always
keep some distance between them. When you handle the agent in Herdr (answer it
or look at its result), its balloon goes away.

Reading an agent's screen does not mark it as seen in Herdr.

Try it without real agents:

```sh
forest-walk --demo-balloons
```

## Options

| Option | What it does |
| --- | --- |
| `--normal` | Bigger pixels: two per terminal cell instead of six. Use it if your font or terminal does not draw Unicode sextant characters, or to use about a quarter of the CPU. |
| `--demo-balloons` | Two sample agents, to see the balloons in action. |
| `--version` | Show the version. |
| `--help` | Show the help. |

The score is saved in `~/.local/state/forest-walk/state.json`. Set
`FOREST_WALK_STATE` to use another file.

## How it works

Each terminal cell shows six pixels, in a 2 by 3 grid, with the Unicode sextant
characters: the lit pixels take the character color and the rest the background
color, both in 24-bit color. A cell holds only two colors, so each one keeps the
two most different colors of its six pixels. With `--normal`, each cell shows
two pixels with the upper half block character `▀`. The road and trees use the same trick as the
pseudo-3D racing games of the 1980s: every screen row maps to a distance, so
things scale with `1 / distance` as they approach.

## Tests

```sh
python3 -m unittest discover -s tests
```

## License

MIT
