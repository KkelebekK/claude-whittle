"""Tie-break referee: outside the panel, a fresh `claude -p --model opus` session every time, Read only."""
from pathlib import Path

from . import claude_cli
from .judge import QUALITY, LENSES, verify, parse_json

PROMPT = """You are an independent referee. The judge panel for a 3D model ended in a tie; you make the final call.
You are not part of the panel and know nothing about earlier checkpoints. Look with fresh eyes.

The brief (brief.md, current version):
---
{brief}
---
There are two check sheets: `{d}/1.png` and `{d}/2.png` (in random order; you don't know which one is new).
Each sheet has 5 columns (front, 3/4 left, 3/4 right, side (right), back) x 3 rows (painted, clay, silhouette); below them a closeup band with magnified painted views (fine surface detail).
The compiler's warning colours on the sheet (thin geometry, loose parts, LOD loss) are for information only; where they conflict with the brief, the brief wins.
Look through all three lenses: {lenses}.
{quality}
The panel's votes and reasons are below, with the sheet numbers translated to yours. They are information, not binding; decide with your own eyes.
{panel}

If there is no meaningful difference between the two, answer "tie"; do not pick at random or by default. Which is the better model? Then, for BOTH sheets, list the 3 worst problems: short, actionable, phrased so the builder can fix them.
You can only read files, with Read. Your answer must be ONLY a single JSON object, with no other text.
Format (strict JSON):
{{"choice": "1", "2" or "tie", "rationale": "one sentence", "issues": {{"1": ["...", "...", "..."], "2": ["...", "...", "..."]}}}}
"""

RETRY = ("Your answer could not be parsed. Reply with a single JSON object in exactly this format and nothing else:\n"
         '{"choice": "1" or "2" or "tie", "rationale": "...", "issues": {"1": ["..."], "2": ["..."]}}')


def panel_text(panel):
    """Turns run.referee_panel output (in the referee's blind numbering) into readable text."""
    if not panel:
        return "(no valid votes from the panel)"
    rows = []
    for p in panel:
        s = p["choice"]
        verdict = "found them equal" if s == "tie" else f"picked number {s}"
        row = f"- Judge {p['letter']} ({LENSES[p['lens']]}): {verdict}. {p['rationale']}".rstrip()
        for num in ("1", "2"):
            if p["issues"].get(num):
                row += f"\n    issues of number {num}: " + "; ".join(p["issues"][num])
        rows.append(row)
    return "\n".join(rows)


class ClaudeReferee:
    def __init__(self, model="opus", timeout=900):
        self.model = model
        self.timeout = timeout

    def evaluate(self, ctx):
        """ctx: n, run, blind_dir, brief, quality_bar_path, panel, journal.
        Returns {"choice", "issues", "rationale"} or {"error": ...}. AuthError propagates."""
        d = ctx["blind_dir"]
        cwd = Path(ctx["run"]) / "referee"
        cwd.mkdir(parents=True, exist_ok=True)
        quality = QUALITY.format(path=ctx["quality_bar_path"]) if ctx.get("quality_bar_path") else ""
        prompt = PROMPT.format(brief=ctx["brief"], d=d, lenses=" / ".join(LENSES), quality=quality,
                               panel=panel_text(ctx["panel"]))
        session = None
        try:
            for attempt in range(2):
                s = claude_cli.call(prompt, cwd=cwd, model=self.model, tools="Read", allowed=["Read"],
                                    session=session, extra_dirs=[d], timeout=self.timeout,
                                    journal=ctx["journal"])
                session = s["session"]
                v = verify(parse_json(s["text"]), True)
                if v:
                    return {"choice": v["choice"], "issues": v["issues"], "rationale": v["rationale"]}
                ctx["journal"](f"referee: could not parse JSON (attempt {attempt + 1}): {s['text'][:200]!r}")
                prompt = RETRY
            return {"error": "could not parse JSON in two attempts"}
        except claude_cli.AuthError:
            raise
        except claude_cli.CliError as e:
            return {"error": f"CLI error: {e}"}
