"""Fake builder, judges and referee (never call claude). Tests inspect their `calls` lists."""
import random
import threading


class FakeBuilder:
    def __init__(self, cut_n=None):
        self.calls = []
        self.cut_n = cut_n

    def run(self, run, n, session, handoff_summary, issues, reverted, journal):
        self.calls.append({"n": n, "session_input": session, "issues": list(issues),
                              "reverted": reverted, "handoff": handoff_summary})
        model = run / "work" / "model.py"
        with open(model, "a", encoding="utf-8") as f:
            f.write(f"# fake builder n={n}\n")
        new = session or f"fake-builder-n{n}"
        return {"summary": f"fake builder n={n} handled {len(issues)} issues", "session": new, "cost": 0}


class FakeJudge:
    """decision_fn(n, letter) -> "candidate" | "best" | "tie". Without it: seeded random."""

    def __init__(self, decision_fn=None, seed=0, error_fn=None):
        self.decision_fn = decision_fn
        self.rng = random.Random(seed)
        self.calls = []
        self.error_fn = error_fn
        self._lock = threading.Lock()

    def evaluate(self, ctx):
        letter, n = ctx["letter"], ctx["n"]
        if self.error_fn:
            self.error_fn(n, letter)
        with self._lock:
            self.calls.append({"n": n, "letter": letter, "session_input": ctx["session"],
                                  "quality": bool(ctx.get("quality_bar_path"))})
            r = self.rng.random()
        session = ctx["session"] or f"fake-judge-{letter}"
        if not ctx["comparison"]:
            return {"choice": None, "rationale": "first", "session": session,
                    "issues": [f"{letter} n{n} issue-{i}" for i in range(3)]}
        hidden = ctx["hidden"]  # {"1": "candidate"|"best", "2": ...}: only the fake judge gets to see this
        requested = self.decision_fn(n, letter) if self.decision_fn else ("candidate" if r < 0.5 else "best")
        choice = "tie" if requested == "tie" else next(k for k, v in hidden.items() if v == requested)
        return {"choice": choice, "rationale": "fake", "session": session,
                "issues": {"1": [f"{letter} n{n} sheet1-issue{i}" for i in range(3)],
                           "2": [f"{letter} n{n} sheet2-issue{i}" for i in range(3)]}}


class FakeReferee:
    """decision_fn(n) -> "candidate" | "best" | "tie". With error=True it returns {"error": ...}."""

    def __init__(self, decision_fn=None, error=False):
        self.decision_fn = decision_fn or (lambda n: "candidate")
        self.error = error
        self.calls = []

    def evaluate(self, ctx):
        n = ctx["n"]
        self.calls.append({"n": n, "hidden": dict(ctx["hidden"]), "panel": ctx["panel"],
                              "quality": bool(ctx.get("quality_bar_path")), "brief": ctx["brief"],
                              "blind_dir": ctx["blind_dir"]})
        if self.error:
            return {"error": "fake referee error"}
        requested = self.decision_fn(n)
        choice = "tie" if requested == "tie" else next(k for k, v in ctx["hidden"].items() if v == requested)
        return {"choice": choice, "rationale": "fake referee",
                "issues": {"1": [f"referee n{n} sheet1-issue{i}" for i in range(3)],
                           "2": [f"referee n{n} sheet2-issue{i}" for i in range(3)]}}
