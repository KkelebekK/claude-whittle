# whittle

Claude whittles game-ready 3D models out of code.

A model is one Python file that describes a shape as a signed distance field: primitives, smooth blends, chamfers,
hard-surface plates and rivets, paint regions with serrated borders, fur tufts, a painted tone, and optionally bones and
animation clips. The whittle compiler turns that file into a GLB you can drop into a game engine (LOD0-2, UVs, baked
color / normal / ORM textures, glTF skin and clips) plus a **check sheet** that shows the model from five angles.

On top of the compiler sits an optional long loop: an Opus **builder** improves the model checkpoint after checkpoint,
a sliding panel of Sonnet **judges** compares each candidate blind against the best so far, and a fresh Opus
**referee** breaks ties. A **concept round** sculpts several distinct directions first so a person can pick one, and
**publish** exports the result as an interactive web page.

It ships as a Claude Code plugin: the skill teaches Claude when and how to use it, so "make me a low-poly mimic chest
with a bite animation" is enough to get going.

## Images

The painted row of each example's check sheet, built at `final` quality straight from `examples/`:

![fox](docs/images/fox.png)
`examples/fox.py`: organic, toon outline, thin whiskers; the best checkpoint of a 14-checkpoint loop.
`examples/fox_painted.py` adds serrated paint borders, fur tufts and a painted tone to it.

![chest](docs/images/chest.png)
`examples/chest.py`: hard surface, plates, rivets, wood grain

![mimic](docs/images/mimic.png)
`examples/mimic.py`: rigged, idle / walk / bite clips; the result of a 15-checkpoint loop from a short brief (a `final`
build takes 5-6 minutes and about 4 GB). `examples/mimic_simple.py` is a short rigged mimic to learn from.

## Requirements

- Python 3.10+ (macOS or Linux).
- Playwright's headless Chromium, used to render the check sheet and test the viewer
  (`python -m playwright install chromium`).
- For the builder/judge loop and the concept round: the [`claude`](https://docs.claude.com/en/docs/claude-code) CLI on
  `PATH`, logged in (set `WHITTLE_CLAUDE` to point at another binary). The compiler alone needs no Claude access.

## Install

As a Claude Code plugin: the repository is its own plugin marketplace, so add it with
`/plugin marketplace add KkelebekK/claude-whittle` (or a local path to a clone), then `/plugin install whittle@whittle`. The skill calls the bundled launcher `bin/whittle`, which creates a virtual environment in
`~/.whittle/venv` on first use (override with `WHITTLE_HOME`, or set `WHITTLE_PYTHON` to use your own interpreter),
installs whittle into it and downloads Chromium once.

As a plain Python package:

```bash
git clone https://github.com/KkelebekK/claude-whittle.git whittle && cd whittle
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
python -m playwright install chromium
```

## Quickstart

```bash
# compile an example: draft is fast (seconds), final bakes textures and LODs (about a minute)
python -m whittle build examples/fox.py --output out/fox --quality draft
python -m whittle build examples/fox.py --output out/fox --quality final

# look at out/fox/sheet.png, or open the interactive viewer
python -m http.server -d out/fox 8000        # then http://127.0.0.1:8000/viewer.html
python -m whittle verify out/fox --png out/fox/look.png   # headless: console errors -> exit code 1
```

Write your own model by following [whittle/MODEL_API.md](whittle/MODEL_API.md) (it is also what the builder agent reads):

```python
from whittle import *

red = Material("#c0392b", roughness=0.5)
body = Sphere((0, 0.1, 0), 0.1, m=red)
handle = Torus((0, 0.2, 0), 0.04, 0.01, axis=(0, 0, 1))
MODEL = Model(union(body, handle, k=0.01), name="ball", triangles=4000)
```

Start a loop on a brief:

```bash
mkdir -p runs/mimic && cat > runs/mimic/brief.md <<'EOF'
A mimic treasure chest for a dark-fantasy dungeon crawler: lid as upper jaw, teeth, a long tongue.
Stylized, hand-painted, near-black wood with one saturated accent color. LOD0 <= 15k triangles,
silhouette must survive LOD2. Rigged: idle, hop, bite; the design is yours.
EOF
cp -r runs/mimic runs/mimic-dry && python -m whittle run runs/mimic-dry --fake   # dry run: no claude calls
python -m whittle run runs/mimic --rounds 8 --max-checkpoints 30 > runs/mimic/console.log 2>&1
python -m whittle report runs/mimic                             # regenerate runs/mimic/report.html
```

A concept round before the full run (`runs/<name>/concepts/directions.md` holds `## 1`, `## 2`, ... sections):

```bash
python -m whittle concepts runs/mimic --rounds 3 --parallel 2   # -> runs/mimic/concepts/side-by-side.png
```

Publish a result as a web page:

```bash
python -m whittle publish runs/mimic/best/out site/mimic --title "Mimic" --subtitle "idle / walk / bite"
python -m whittle publish runs/mimic/best/out site/mimic-artifact --target artifact   # for claude.ai Artifacts
```

`static` (the default) writes a self-contained folder with vendored three.js that works offline on any static host.
`artifact` writes GLBs as base64 text and loads three.js r160 from jsDelivr, because claude.ai Artifacts don't serve
`.glb` files; publish `index.html` as the page and the other files as its supporting files. A separately built weapon
can be attached to a bone with `--weapon <out> --bone <name> --direction x,y,z` (see `whittle publish -h`).

## The compiler

```
python -m whittle build <model.py> --output <dir> [--quality draft|final] [--quiet]
```

| Output | What it is |
|---|---|
| `model.glb` | LOD0; at `final` also `model_lod1.glb`, `model_lod2.glb`. One PBR material (color + normal + ORM textures; vertex colors in draft), toon models get an inverted-hull `outline` node, rigged models a skin and one animation per clip. |
| `sheet.png` | The check sheet: columns front, 3/4 left, 3/4 right, side (right), back; rows painted, clay, silhouette; then a closeup band and, for rigged models, an animation band. Clay marks thin areas orange and loose parts purple; at `final` the silhouette marks what LOD2 loses (red) or adds (blue). |
| `metrics.json` | `triangles`, `vertices`, `seconds`, `quality`, `errors`, `warnings`, size, voxel, part counts, LOD deviation, rig stretch per clip. |
| `viewer.html` | Interactive viewer (LOD0-2, Painted / Clay / Wire / Silhouette, turntable, clip buttons). |

`draft` aims at the inner loop (seconds); `final` is the checkpoint quality (normal/AO baking, LOD chain). A broken
model.py exits non-zero with the traceback on stderr and `errors` filled in `metrics.json`. Rendering is headless.

## How the loop works

1. **Builder.** `claude -p --model opus` edits `work/model.py`, compiles it at draft, looks at `sheet.png` and fixes the
   worst visible problem, up to `--rounds` times per checkpoint. It re-reads `brief.md` and `notes.md` each checkpoint
   and gets a fresh session every 5 checkpoints.
2. **Checkpoint.** The candidate is compiled at `final` and stored in `checkpoints/NN/`.
3. **Panel.** A sliding window of `--window` judges (default 3): checkpoint 1 is judged by A, 2 by A and B, 3 by A, B,
   C, 4 by B, C, D, and so on, so every judge keeps its session for a few checkpoints and fresh eyes keep arriving.
   Each judge's lens follows its letter: silhouette and proportion, surface and detail, fidelity to the brief. A judge
   sees the candidate and the best sheet in random A/B order and votes for one of them or `tie`, with a list of issues.
4. **Decision.** The candidate wins on a strict majority of valid votes. If it got at least one vote but no majority,
   a fresh Opus referee compares the two blind and decides. A win promotes the candidate to `best/`; a loss reverts the
   builder to the best model, with the panel's issues as its next to-do list.
5. **Stop.** After 3 losses in a row or at `--max-checkpoints`. Every step is recorded in `state.json`, so running the
   same command again resumes where it stopped.

Write corrections into `notes.md` at any time (the builder reads them before the panel's issues); change `brief.md` only
when the goal changes, since the judges read it too. An optional `quality-bar.png` is shown to the judges as a quality
bar, not as a target to copy.

### Run folder

```
runs/<name>/
  brief.md            what to make (short brief; the judges read it too)
  quality-bar.png     optional, judges only
  notes.md            director's notes for the builder
  work/model.py       the model the builder works on (work/out/ is its latest draft build)
  best/               best so far: model.py + out/
  checkpoints/NN/     model.py, out/, judge-<Letter>.json, decision.json, referee.json, builder.json
  state.json  log.md  report.html  console.log
  concepts/           concept round: directions.md, N/ (one mini run per direction), side-by-side.png, log.md
```

## Cost and time

Rough guidance from testing, not a promise: a draft build takes seconds, a final build about a minute, and one loop
checkpoint 15-20 minutes. Runs of 14-15 checkpoints cost roughly $80-130 in API-equivalent usage as reported by the
`claude` CLI and took several hours. A concept round of 3-4 directions at 3 rounds each is a small fraction of that.
The machine must stay awake for the whole run; peak memory for a final build is usually 1-3 GB.

## Repository layout

```
whittle/            library + compiler (shapes, hard surface, surface paint, rig, meshing, baking, GLB, check sheet)
whittle/studio/     the builder / judge panel / referee loop and the concept round
whittle/web/        viewer and sheet renderer pages; whittle/vendor/ holds three.js r160 (MIT, see LICENSE-three.md)
examples/           fox, painted fox, chest, mimic, simple mimic
skills/whittle/     the Claude Code skill; .claude-plugin/ the plugin manifest; bin/whittle the launcher
tests/              python tests/test_rig.py, python tests/test_studio.py
```

## License

MIT, see [LICENSE](LICENSE). Vendored three.js files are MIT licensed by the three.js authors
(`whittle/vendor/LICENSE-three.md`).

## Acknowledgements

The core method comes from [@Gabonith](https://github.com/Gabonith), who shared the workflow and showed what it can do.
