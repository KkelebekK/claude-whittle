"""Judges: `claude -p --model sonnet`, Read only. Blind pairwise comparison, strict JSON."""
import json
import re
from pathlib import Path

from . import claude_cli

LENSES = ["silhouette and proportion", "surface, detail and texture", "fidelity to the brief and style"]


def lens(letter):
    return (ord(letter) - ord("A")) % 3


def lens_name(letter):
    return LENSES[lens(letter)]


def parse_json(text):
    """Robustly extracts the first balanced JSON object from text; None if there is none."""
    text = re.sub(r"```(?:json)?", "", text or "")
    for m in re.finditer(r"\{", text):
        depth, i, in_string, escaped = 0, m.start(), False, False
        for j in range(i, len(text)):
            c = text[j]
            if in_string:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == '"':
                    in_string = False
            elif c == '"':
                in_string = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        v = json.loads(text[i:j + 1])
                    except ValueError:
                        break
                    if isinstance(v, dict):
                        return v
                    break
    return None


def _list(x):
    if isinstance(x, str):
        x = [x]
    if not isinstance(x, list):
        return []
    return [str(i).strip() for i in x if str(i).strip()][:3]


def verify(v, comparison):
    """Returns the normalised verdict if valid, otherwise None.

    In a comparison "issues" is a dict {"1": [...], "2": [...]} (the judge is blind: it does not know which
    sheet is the candidate, so it lists issues for both); for a single sheet it is a flat list."""
    if not isinstance(v, dict):
        return None
    raw = v.get("issues")
    if comparison:
        choice = str(v.get("choice")).strip().replace(".png", "").lower()
        if choice in ("tie", "equal", "draw", "same", "0", "no difference", "none", "null"):
            choice = "tie"
        if choice not in ("1", "2", "tie") or not isinstance(raw, dict):
            return None
        issues = {"1": _list(raw.get("1")), "2": _list(raw.get("2"))}
        if not issues["1"] and not issues["2"]:
            return None
    else:
        choice = None
        issues = _list(raw)
        if not issues:
            return None
    return {"choice": choice, "issues": issues, "rationale": str(v.get("rationale", ""))[:500]}


FIRST = """You are a 3D model critic called "Judge {letter}". You will follow one model across several checkpoints; remember the earlier ones.
Your fixed lens is **{lens}**. Look through this lens first and keep everything else secondary.

The brief (brief.md):
---
{brief}
---
At each checkpoint you get a check sheet image: 5 columns (front, 3/4 left, 3/4 right, side (right), back) x 3 rows (painted, clay, silhouette); below them a closeup band with magnified painted views (fine surface detail).
The compiler's warning colours on the sheet (thin geometry, loose parts, LOD loss) are for information only; where they conflict with the brief, the brief wins.
You can only read files, with Read. Your answer must be ONLY a single JSON object, with no other text.
"""

QUALITY = "Also, `{path}` is a quality-bar image: it shows the level of quality to reach, it is NOT a target to copy.\n"

COMPARE = """Checkpoint {n}. There are two sheets: `{d}/1.png` and `{d}/2.png` (in random order; you don't know which one is new).
Look through your lens ({lens}). Which is the better model? If there is no meaningful difference visible through your lens, answer "tie"; do not pick at random or by default. Then, for BOTH sheets, list the 3 worst problems on that sheet: short, actionable, phrased so the builder can fix them.
Format (strict JSON):
{{"choice": "1", "2" or "tie", "rationale": "one sentence", "issues": {{"1": ["...", "...", "..."], "2": ["...", "...", "..."]}}}}
"""

SINGLE = """Checkpoint {n}. There is no earlier version to compare with; look only at the sheet `{d}/1.png`.
Through your lens ({lens}), list the 3 worst problems of this model: short and actionable.
Format (strict JSON):
{{"choice": null, "rationale": "one sentence", "issues": ["...", "...", "..."]}}
"""

RETRY = "Your answer could not be parsed. Reply with a single JSON object in exactly this format and nothing else:\n{schema}"


class ClaudeJudge:
    def __init__(self, model="sonnet", timeout=900):
        self.model = model
        self.timeout = timeout

    def evaluate(self, ctx):
        """ctx: letter, n, run, blind_dir, comparison (bool), session, brief, quality_bar_path, journal.
        Returns {"choice", "issues", "rationale", "session"}; on failure {"error": ..., "session": ...}."""
        letter, n, d = ctx["letter"], ctx["n"], ctx["blind_dir"]
        cwd = Path(ctx["run"]) / "judges" / letter
        cwd.mkdir(parents=True, exist_ok=True)
        compare = ctx["comparison"]
        part = []
        if ctx["session"] is None:
            part.append(FIRST.format(letter=letter, lens=lens_name(letter), brief=ctx["brief"]))
        if ctx.get("quality_bar_path"):
            part.append(QUALITY.format(path=ctx["quality_bar_path"]))
        template = COMPARE if compare else SINGLE
        part.append(template.format(n=n, d=d, lens=lens_name(letter)))
        prompt = "\n".join(part)
        session = ctx["session"]
        try:
            for attempt in range(2):
                s = claude_cli.call(prompt, cwd=cwd, model=self.model, tools="Read", allowed=["Read"],
                                    session=session, extra_dirs=[d], timeout=self.timeout,
                                    journal=ctx["journal"])
                session = s["session"]
                v = verify(parse_json(s["text"]), compare)
                if v:
                    v["session"] = session
                    return v
                ctx["journal"](f"judge {letter}: could not parse JSON (attempt {attempt + 1}): {s['text'][:200]!r}")
                prompt = RETRY.format(schema=('{"choice": "1" or "2" or "tie", "rationale": "...", "issues": {"1": ["..."], "2": ["..."]}}'
                                              if compare else '{"choice": null, "rationale": "...", "issues": ["...", "...", "..."]}'))
            return {"error": "could not parse JSON in two attempts", "session": session}
        except claude_cli.AuthError:
            raise
        except claude_cli.CliError as e:
            return {"error": f"CLI error: {e}", "session": session}
