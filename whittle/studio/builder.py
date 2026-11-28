"""Builder: `claude -p --model opus`, works inside the run directory, continues its session with --resume."""
import shutil
from pathlib import Path

from . import claude_cli
from .compiler import PKG, build_env

FIRST = """You are a 3D modelling agent. You are in the run directory: {run}
Your job is to improve the model in `work/model.py` (a 3D model sculpted in code as a signed distance field).

First read `brief.md` (what to make) and `MODEL_API.md` (the API of the model file).
Rules:
- Edit only `work/model.py`. Do not write any other file.
- The only command you may run is the compiler: `{build}`
  Then look at `work/out/sheet.png` (Read can show you the image): 5 columns (front, 3/4 left, 3/4 right, side (right), back) x 3 rows (painted, clay, silhouette); below them a closeup band with magnified painted views (fine surface detail). Warnings and errors are in `work/out/metrics.json`.
- If the build fails, fix that first.
- Do at most {rounds} inner rounds. Each round: build, look at sheet.png, fix the WORST visible problem. Then stop.
- When you are done, write a short summary of 3-6 sentences: what you changed and what is still bad.
- Keep the context small: edit large files instead of rewriting them from scratch.
{handoff}
{issues}"""

CONTINUE = """New checkpoint ({n}). {state}
Re-read `brief.md` first: it may have been updated, and the current version is what counts.
Do at most {rounds} inner rounds (build: `{build}`, look at `work/out/sheet.png`, fix the worst problem), then stop with a 3-6 sentence summary.
{issues}"""


def issues_text(issues):
    if not issues:
        return ""
    return "Combined issue list from the last judge panel (most important first):\n" + "\n".join(
        f"- {s}" for s in issues)


class ClaudeBuilder:
    def __init__(self, compiler, model="opus", rounds=10, timeout=3600):
        self.compiler = compiler
        self.model = model
        self.rounds = rounds
        self.timeout = timeout

    def run(self, run, n, session, handoff_summary, issues, reverted, journal):
        run = Path(run)
        api = PKG / "MODEL_API.md"
        if api.exists():
            shutil.copyfile(api, run / "MODEL_API.md")
        build = self.compiler.command_text("draft")
        notes = run / "notes.md"
        notes_text = ""
        if notes.exists() and notes.read_text(encoding="utf-8").strip():
            notes_text = ("DIRECTOR'S NOTE (comes BEFORE the panel's list; solve this first in these rounds):\n"
                          + notes.read_text(encoding="utf-8").strip() + "\n\n")
        if session is None:
            handoff = (f"\nSummary of the previous session (the context was reset):\n{handoff_summary}\n"
                       if handoff_summary else "")
            if not (run / "brief.md").exists():
                handoff += "\n(Warning: brief.md is missing.)"
            prompt = FIRST.format(run=run, build=build, rounds=self.rounds, handoff=handoff,
                                  issues=notes_text + issues_text(issues))
        else:
            state = ("The judges did not rate the previous candidate above the best version; work/model.py has "
                     "been reverted to the best version, so re-read the file." if reverted
                     else "The previous candidate was accepted as the new best.")
            prompt = CONTINUE.format(n=n, state=state, build=build, rounds=self.rounds,
                                     issues=notes_text + issues_text(issues))
        allowed = ["Read", "Edit", "Write", "Glob", "Grep"] + self.compiler.permission()
        s = claude_cli.call(prompt, cwd=run, model=self.model, tools="Read,Edit,Write,Glob,Grep,Bash",
                            allowed=allowed, session=session, timeout=self.timeout, journal=journal,
                            env=build_env())
        return {"summary": s["text"].strip(), "session": s["session"], "cost": s["cost"]}
