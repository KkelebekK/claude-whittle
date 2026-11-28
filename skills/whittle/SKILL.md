---
name: whittle
description: Makes game-ready 3D models from code with whittle (SDF "sculpting with math" compiled to GLB with LODs, baked textures, optional rig and animation). An Opus builder sculpts the model over checkpoints while a sliding Sonnet judge panel compares blind, with an Opus referee on ties; a concept round offers distinct options first; results can be published as a web page. Use when the user asks to "make a 3D model", "sculpt a model", build a "game-ready model" or "low-poly asset", a "rigged/animated model", a "3D model of a creature/prop/weapon/character", wants "concept options" for a model, wants to "show the model on the web", or names whittle.
---

# whittle: 3D models from code, refined by a blind judge panel

whittle compiles a Python model file (`model.py`, an SDF built from primitives, blends, paint regions and bones)
into a game-ready GLB: LOD0-2, baked color/normal/ORM textures, optional skin + clips, and a **check sheet**
(`sheet.png`) that shows it from five angles. On top of the compiler sits a long loop (`whittle run`) where a
builder agent improves the model and a judge panel decides whether each checkpoint is better than the best so far.

Paths: the plugin root is two directories above this skill's base directory. Run every command through the
launcher `<plugin root>/bin/whittle ...` (it creates its own venv on first use; set `WHITTLE_PYTHON` to use an
existing interpreter), or `python -m whittle ...` where whittle is already installed. Below, `whittle` means either.
The model API that you and the builder write against is `<plugin root>/whittle/MODEL_API.md`: read it before writing
a model.py by hand.

## How it works (one line per part)
- **Builder** (`claude -p --model opus`): writes `work/model.py`, compiles it at `--quality draft`, looks at
  `sheet.png`, and does `--rounds` inner rounds per checkpoint. It re-reads `brief.md` and `notes.md` at every
  checkpoint and starts a fresh session every 5 checkpoints.
- **Checkpoint**: compiled at `final` quality. The sheet has 5 views x painted/clay/silhouette, a closeup band and,
  for rigged models, an animation band.
- **Panel** (Sonnet): a sliding window of 3 judges (1:A, 2:A,B, 3:A,B,C, 4:B,C,D ...). Each judge's lens follows its
  letter (silhouette / surface / brief). Every judge compares candidate and best blind (A/B in random order); `tie` is a
  valid vote.
- **Decision**: the candidate wins on a strict majority. If it got at least one vote but no majority, a fresh **Opus
  referee** looks. On a loss the model reverts to the best. The run stops after 3 losses in a row or at
  `--max-checkpoints`.
- **Output**: `best/` holds `model.py` and `out/` (`model.glb`, `model_lod1.glb`, `model_lod2.glb`, `metrics.json`,
  `viewer.html`, `sheet.png`).

## Recipe

1. **Brief (you write it, short).** Write at most ~80 words to `runs/<name>/brief.md` (any folder works):
   - what it is and what it is for in which game;
   - visual language (from the user's project or references, not copied from an earlier attempt);
   - technical limits (LOD0 triangle count, silhouette held in the LODs, size in meters);
   - if needed: "rigged, at least idle/move/attack clips, design is yours".

   Don't write a part-by-part spec (tooth rows, color codes). Detail takes the builder's room away.
   - If it is unclear what the asset is, ask the user one question (what to make). Don't ask about style or
     technical values; choose them yourself and write them down.
   - Optional `quality-bar.png`: only the judges see it; it is a quality bar, not a target to copy.
   - A starting model can be put in `work/model.py` (e.g. a copy of `examples/fox_painted.py`); otherwise the builder
     starts from scratch.
   - **Model weapons and removable equipment separately.** A character brief has no weapon; hands stay in an empty
     grip pose. The weapon gets its own run and is attached to a bone in the game (e.g. Godot `BoneAttachment3D`).
     Why: weapons get swapped or sheathed, hit boxes and trails come from the blade, a thin blade stays sharp on its own
     grid, and a hand-grip seam does not stretch in animation. A sword fused into the body mesh tore at the seam.

2. **Concept round first (the user picks).** Before a full run, sculpt 3-4 clearly different concepts at draft
   quality on the same brief, then let the user choose.
   - Directions go in `runs/<name>/concepts/directions.md` as `## 1`, `## 2`, ... sections (1-2 sentences each; use the
     user's own words for any concept they asked for, write the rest yourself; the last can be a free "differ from the
     others" direction). Concepts must differ in silhouette, theme or interpretation; a color variant is not a concept.
   - Run (in the background): `whittle concepts runs/<name> --rounds 3 --parallel 2`. Each concept is a mini run in
     `concepts/N/` (short rounds, no panel, no referee). The side-by-side image is `concepts/side-by-side.png`; the cost
     is printed at the end; the log is `concepts/log.md`. Re-running skips finished concepts. `--fake` is a dry run.
     For a small model (a weapon) `--parallel 4` is fine memory-wise (a draft build is ~0.3-0.7 GB).
   - Show the user the sheets (or the side-by-side image). Don't start the full run before they choose.
   - Copy the chosen concept's `model.py` into `work/`; the full run starts from it. Put the user's remarks on the
     concept ("make the head like this") into `notes.md`.

3. **Start** (from the folder that holds `runs/`, in the background):
   ```bash
   whittle run runs/<name> --rounds 8 --max-checkpoints 30 > runs/<name>/console.log 2>&1
   ```
   The run resumes where it stopped: if it is interrupted, the same command continues from `state.json`. Do a dry run
   with `--fake` first if anything changed (no claude calls) in a copy of the folder: a fake run writes `state.json`,
   which the real run would resume. The loop needs the `claude` CLI on PATH, logged in
   (override the binary with `WHITTLE_CLAUDE`).
   - **A sleeping machine stops the run.** Tell the user to keep the laptop awake and plugged in. Optional helpers:
     `caffeinate -i <command>` on macOS (it does not prevent sleep when the lid closes), `systemd-inhibit <command>` on
     Linux.

4. **Watch.**
   - `runs/<name>/log.md`: the `decision N:` and `referee N:` lines.
   - Report: `whittle report runs/<name>` regenerates `report.html`; serve it with
     `python -m http.server 8772 --bind 127.0.0.1` and open `http://127.0.0.1:8772/runs/<name>/report.html`.
   - Wait with a background loop that counts decisions instead of polling by hand, plus a slow fallback check (~30 min).
   - One checkpoint takes ~15-20 min.

5. **Direct.** Corrections go into `runs/<name>/notes.md` (the director's note; the builder reads it before the panel's
   issues).
   - `brief.md` changes only if the goal changes.
   - Look at the check sheet yourself before writing a note. Before saying "a judge listed it", read `judge-*.json`.

6. **Stop.** If it does not stop on its own, stop the background process when you see a plateau (ties/losses in a row,
   the issue lists shrinking to small items) to save quota.
   - The best model is in `best/`.
   - A candidate that was eliminated on a tie but is better can be promoted by hand. If a candidate that does the
     user's concrete request (something not in the judges' criteria) loses, promote it: copy `checkpoints/NN/model.py`
     and its `out/` to `best/` and `work/`, set `best` to NN and `losses_in_a_row` to 0 in `state.json` (with the run
     stopped), then resume with the same command.

7. **Publish** (so the user can see it on the web):
   ```bash
   whittle publish runs/<name>/best/out <dest> --title "<Title>" --subtitle "<one line>"                 # static folder
   whittle publish runs/<name>/best/out <dest> --title "<Title>" --subtitle "<one line>" --target artifact
   ```
   - `static` (default): `<dest>/index.html` + GLBs + vendored three.js; works offline on any static host
     (`python -m http.server -d <dest>`).
   - `artifact`: for claude.ai Artifacts, which don't serve `.glb`: GLBs become `*.glb.b64.txt`, three r160 comes from
     jsDelivr. Publish `<dest>/index.html` as the page and the other files in `<dest>` as its supporting files.
   - Before sharing, open the page headless at desktop and phone size (Playwright) and check the console is clean and
     the clips load (`tools/weapon_check.py <dest> <shots>` does this and saves pose screenshots).
   - **Showing a weapon with its character**: `--weapon <weapon_out> --bone <bone> --direction x,y,z [--offset m]
     [--spin deg]`. Weapon convention: origin at the grip, blade +Y, flat face +/-Z, cutting edge -X. `--direction` is
     the blade direction in the character's rest frame (e.g. the blade direction constant in the character's model.py),
     `--offset` the weapon origin's distance from the bone head, `--spin` turns the edge toward the strike direction.
     Write negative values with `=` (`--direction=-0.44,...`, `--spin=-80`) or argparse takes them for flags. Check with
     `tools/weapon_check.py` that the weapon stays in the hand in the idle and attack frames.

8. **Record.** Leave a dated note where the user keeps project notes (checkpoint count, best, referee calls, cost).

## Invariants
- **Paint never changes geometry.** When the user says "paint/surface", the clay row must stay the same. `add_tufts` /
  `Tuft` add geometry: say so and ask before using them.
- **When a compiler warning contradicts the brief, the brief wins.** A "thin geometry" warning once blunted ear tips;
  the rule is written into the judge prompts.
- **Animated parts touch each other only at the joint at rest.** Otherwise seams stretch. Stretching shows only on the
  `final` sheet and in `metrics.json` -> `rig`, not in draft.
- **Left/right:** the model faces +Z, so the character's own right is **-X**. Parts or bones named for the character's
  right side must sit at -X; if the brief says "right hand", write that into it explicitly.
- **The user's concrete requests also go into brief.md** (the judges never see notes.md), and reach the builder as a
  measurable criterion (an angle, a size in mm): "the wrist looks bad" became a thickness change twice; "arm-hand angle
  <= 25 degrees" held in one checkpoint.
- **Stopping a run**: kill the processes one by one by PID and confirm with `ps` that none are left before restarting;
  afterwards delete the half-written `checkpoints/NN/` and make `work` equal to `best`.
- **Detail scale**: voxel ~ height/448. Anything finer goes into `thin=[...]` or `.detail()` (normal/AO only).
- **Be gentle with the machine** if the user is working on it: headless rendering only, no windows; keep peak memory
  modest (a final build of a hollow model can take a few GB).
- **Cost and time** (rough guidance, API-equivalent cost reported by the CLI in testing): a 14-15 checkpoint run cost
  roughly $80-130 and took several hours. Always tell the user the expected time and cost before a long run.

## Not there yet
- Engine import recipes (GLB -> scene, clip mapping) are not part of whittle.
