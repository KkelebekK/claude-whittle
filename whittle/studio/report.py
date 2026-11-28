"""report.html: a timeline of the run's checkpoints."""
import html
from pathlib import Path

from .records import read_json
from .judge import lens_name

CSS = """
:root{--bg:#fafaf8;--fg:#1c1c1a;--muted:#6b6b66;--card:#fff;--line:#dcdcd5;--good:#1a7f4b;--bad:#b3261e;--first:#2b5fb3}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--fg:#ecece6;--muted:#9a9a92;--card:#1f1f1c;--line:#3a3a35;--good:#4cc38a;--bad:#ff8a80;--first:#7fa8f0}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:1100px;margin:0 auto;padding:16px}
h1{margin:0 0 4px;font-size:22px}.muted{color:var(--muted)}
.summary{display:flex;flex-wrap:wrap;gap:8px 20px;margin:10px 0 20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;margin:0 0 16px}
.card h2{margin:0 0 8px;font-size:17px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.badge{font-size:12px;padding:2px 8px;border-radius:99px;border:1px solid currentColor}
.won{color:var(--good)}.lost,.build-error{color:var(--bad)}.first{color:var(--first)}
.card img{width:100%;height:auto;border:1px solid var(--line);border-radius:6px;background:#fff}
table{border-collapse:collapse;width:100%;margin:8px 0;font-size:14px}
td,th{border-top:1px solid var(--line);padding:5px 6px;text-align:left;vertical-align:top}
ul{margin:4px 0 4px 18px;padding:0}
pre{white-space:pre-wrap;font:13px/1.4 ui-monospace,monospace;margin:4px 0}
"""


def e(x):
    return html.escape(str(x if x is not None else ""))


def write_report(root, state):
    root = Path(root)
    cards = []
    for k in sorted(state.get("checkpoints", []), key=lambda k: -k["n"]):
        n = k["n"]
        cdir = root / "checkpoints" / f"{n:02d}"
        decision = read_json(cdir / "decision.json", {})
        builder = read_json(cdir / "builder.json", {})
        result = decision.get("result", k.get("result", "?"))
        label = {"first": "first candidate, became best", "won": "candidate won, best updated",
                 "lost": "candidate lost, reverted", "build-error": "build failed"}.get(result, result)
        blind = read_json(cdir / "blind.json", {})
        rows = []
        for j in decision.get("judges", []):
            h = j["letter"]
            verdict_file = read_json(cdir / f"judge-{h}.json", {})
            issues = verdict_file.get("issues")
            if isinstance(issues, dict):
                candidate_no = next((a for a, r in blind.get(h, {}).items() if r == "candidate"), "1")
                issues = issues.get(candidate_no, [])
            choice = j.get("choice")
            verdict = {"candidate": "picked the candidate", "best": "picked the best", "tie": "found them equal"}.get(
                choice, "issue list only" if not j.get("error") else "ERROR")
            order = "/".join(f"{a}={r}" for a, r in blind.get(h, {}).items())
            rows.append(f"<tr><td><b>{e(h)}</b><br><span class=muted>{e(lens_name(h))}</span></td>"
                        f"<td>{e(verdict)}<br><span class=muted>blind order: {e(order)}</span></td>"
                        f"<td><ul>{''.join(f'<li>{e(x)}</li>' for x in (issues or []))}</ul>"
                        f"{'<pre>' + e(j.get('error')) + '</pre>' if j.get('error') else ''}</td></tr>")
        img = ""
        if (cdir / "out" / "sheet.png").exists():
            path = f"checkpoints/{n:02d}/out/sheet.png"
            img = f'<a href="{path}"><img src="{path}" alt="checkpoint {n} sheet" loading=lazy></a>'
        vote = decision.get("vote", {})
        ref = decision.get("referee")
        referee_html = ""
        if ref:
            if ref.get("error"):
                referee_html = f'<p><b>Referee:</b> ERROR, counted as a loss: {e(ref["error"])}</p>'
            else:
                verdict = {"candidate": "picked the candidate", "best": "picked the best",
                           "tie": "found them equal"}.get(ref.get("choice"), "?")
                order = "/".join(f"{a}={r}" for a, r in (ref.get("blind") or {}).items())
                referee_html = (f'<p><b>Referee (tie-break):</b> {e(verdict)} <span class=muted>blind order: {e(order)}</span><br>'
                                f'{e(ref.get("rationale"))}</p>')
        cards.append(
            f'<section class=card><h2>Checkpoint {n:02d} <span class="badge {e(result)}">{e(label)}</span>'
            f'<span class=muted>votes: candidate {vote.get("candidate", 0)} / best {vote.get("best", 0)}'
            f' / tie {vote.get("tie", 0)} / invalid {vote.get("invalid", 0)}</span></h2>{img}'
            f'<p><b>Builder:</b> {e(builder.get("summary", "-"))}</p>'
            f'{referee_html}<table><tr><th>Judge</th><th>Verdict</th><th>Candidate\'s worst issues</th></tr>{"".join(rows)}</table>'
            f'<p><b>Combined list sent to the builder:</b></p>'
            f'<ul>{"".join(f"<li>{e(x)}</li>" for x in decision.get("issues", []))}</ul></section>')
    settings = state.get("settings", {})
    body = (f'<h1>{e(state.get("name", root.name))}</h1><div class=muted>updated {e(state.get("updated"))}</div>'
            f'<div class=summary><span><b>Phase:</b> {e(state.get("phase"))}</span>'
            f'<span><b>Checkpoint:</b> {state.get("checkpoint", 0)}/{e(settings.get("max_checkpoints"))}</span>'
            f'<span><b>Best:</b> {e(state.get("best") or "-")}</span>'
            f'<span><b>Losses in a row:</b> {state.get("losses_in_a_row", 0)}</span>'
            f'<span><b>Window:</b> {e(settings.get("window"))}</span>'
            f'<span><b>Stop reason:</b> {e(state.get("stop_reason") or "-")}</span></div>'
            + ("".join(cards) or "<p class=muted>No checkpoints yet.</p>"))
    (root / "report.html").write_text(
        f'<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
        f'<meta http-equiv=refresh content=30><title>whittle run report</title><style>{CSS}</style></head>'
        f'<body><main>{body}</main></body></html>', encoding="utf-8")
