"""Main loop: builder -> checkpoint -> sliding panel -> blind comparison -> decision. Resumable."""
import concurrent.futures as cf
import random
import shutil
import traceback
from pathlib import Path

from . import claude_cli
from .records import Record, read_json, write_json
from .report import write_report
from .judge import lens

BUILDER_SESSION_CHECKPOINTS = 5   # the builder gets a fresh session every 5 checkpoints
LOSS_LIMIT = 3


class Stop(Exception):
    def __init__(self, reason, code):
        super().__init__(reason)
        self.reason, self.code = reason, code


def letter(i):
    return chr(ord("A") + i) if i < 26 else f"A{i - 25}"


def panel(n, window):
    """Judge indices on checkpoint n: [max(0, n-window) .. n-1] (0-based judge order)."""
    return list(range(max(0, n - window), n))


def merge(lists, bound=9):
    counter, order = {}, {}
    for l in lists:
        for s in l:
            k = " ".join(s.lower().split())
            counter[k] = counter.get(k, 0) + 1
            order.setdefault(k, (len(order), s))
    ranked = sorted(counter, key=lambda k: (-counter[k], order[k][0]))
    return [order[k][1] for k in ranked][:bound]


def prepend(before, lst):
    seen, output = set(), []
    for s in list(before) + list(lst):
        k = " ".join(s.lower().split())
        if k not in seen:
            seen.add(k)
            output.append(s)
    return output


def referee_panel(verdicts, blind, referee_blind):
    """Translates the panel's votes into the referee's blind numbering.

    Judge h's numbers map to roles via blind[h] ({"1": role, "2": role}), the referee's via referee_blind; the
    role is the common language, so referee_no = inv(referee_blind)[blind[h][judge_no]]. Both the choice and
    the issues are translated this way."""
    inv = {role: num for num, role in referee_blind.items()}
    output = []
    for h, v in sorted(verdicts.items()):
        if "error" in v or not isinstance(v.get("issues"), dict) or h not in blind:
            continue
        choice = "tie" if v["choice"] == "tie" else inv[blind[h][v["choice"]]]
        issues = {inv[role]: v["issues"].get(num, []) for num, role in blind[h].items()}
        output.append({"letter": h, "lens": lens(h), "choice": choice, "rationale": v.get("rationale", ""),
                      "issues": issues})
    return output


class Run:
    def __init__(self, folder, *, builder, judge, compiler, rounds=10, max_checkpoints=30, window=3,
                 rng=None, referee=None):
        self.referee = referee
        self.root = Path(folder).resolve()
        self.builder, self.judge, self.compiler = builder, judge, compiler
        self.rounds, self.max_checkpoints, self.window = rounds, max_checkpoints, window
        self.rng = rng or random.SystemRandom()
        self.record = Record(self.root, {"rounds": rounds, "max_checkpoints": max_checkpoints, "window": window})
        self.d = self.record.state

    # ---- helpers
    def log(self, m):
        self.record.journal(m)

    def cdir(self, n):
        return self.root / "checkpoints" / f"{n:02d}"

    def report(self):
        try:
            write_report(self.root, self.d)
        except Exception as e:  # a report failure must not stop the loop
            self.log(f"could not write report: {e!r}")

    # ---- main loop
    def run(self):
        (self.root / "work").mkdir(parents=True, exist_ok=True)
        model = self.root / "work" / "model.py"
        if not model.exists():
            model.write_text("# model.py (created by whittle.studio; see MODEL_API.md)\n", encoding="utf-8")
        self.d["phase"], self.d["stop_reason"] = "running", None
        self.log(f"starting/resuming: checkpoint={self.d['checkpoint']} best={self.d['best']} "
                 f"rounds={self.rounds} max={self.max_checkpoints} window={self.window}")
        self.record.save()
        try:
            while True:
                if self.d["losses_in_a_row"] >= LOSS_LIMIT:
                    raise Stop(f"the candidate lost {LOSS_LIMIT} checkpoints in a row", 0)
                n = self.d["checkpoint"] + 1
                if n > self.max_checkpoints:
                    raise Stop(f"--max-checkpoints ({self.max_checkpoints}) reached", 0)
                self.checkpoint(n)
        except Stop as e:
            self.d["phase"], self.d["stop_reason"] = ("done" if e.code == 0 else "error"), e.reason
            self.log(f"STOP: {e.reason}")
            self.record.save()
            self.report()
            return e.code
        except claude_cli.AuthError as e:
            self.d["phase"], self.d["stop_reason"] = "error", f"auth/login error: {e}"
            self.log(f"STOP (auth error): {e}")
            self.record.save()
            self.report()
            return 2
        except claude_cli.CliError as e:
            self.d["phase"], self.d["stop_reason"] = "error", f"CLI error: {e}"
            self.log(f"STOP (CLI error): {e}")
            self.record.save()
            self.report()
            return 3

    # ---- one checkpoint
    def checkpoint(self, n):
        cdir = self.cdir(n)
        cdir.mkdir(parents=True, exist_ok=True)
        self.log(f"--- checkpoint {n} ---")
        self.step_builder(n, cdir)
        ok = self.step_build(n, cdir)
        verdicts = self.step_panel(n, cdir) if ok else {}
        self.step_decision(n, cdir, ok, verdicts)

    def step_builder(self, n, cdir):
        b = self.d["builder"]
        num = (n - 1) // BUILDER_SESSION_CHECKPOINTS
        if b.get("session_no") != num:
            self.log(f"builder: new session (#{num}); handing over the summary")
            b["session"], b["session_no"] = None, num
            self.record.save()
        if (cdir / "builder.json").exists():
            self.log("builder step already done, skipped")
            return
        back = bool(self.d["checkpoints"]) and self.d["checkpoints"][-1].get("result") in ("lost", "build-error")
        s = self.builder.run(self.root, n, b.get("session"), b.get("last_summary", "") if b.get("session") is None and n > 1 else "",
                             self.d["issues"], back, self.log)
        write_json(cdir / "builder.json", s)
        b["session"], b["last_summary"] = s["session"], s["summary"]
        self.log(f"builder done: {s['summary'][:300]!r}")
        self.record.save()

    def step_build(self, n, cdir):
        d = read_json(cdir / "build.json")
        if d is not None:
            return d["ok"]
        shutil.copyfile(self.root / "work" / "model.py", cdir / "model.py")
        ok, error = self.compiler.build(cdir / "model.py", cdir / "out", "final")
        write_json(cdir / "build.json", {"ok": ok, "error": error})
        self.log("checkpoint built (final)" if ok else f"checkpoint build FAILED: {error[-300:]}")
        return ok

    def step_panel(self, n, cdir):
        best = self.d["best"]
        candidate_sheet = cdir / "out" / "sheet.png"
        best_sheet = self.root / "best" / "out" / "sheet.png"
        compare = best is not None and best_sheet.exists()
        brief = (self.root / "brief.md").read_text(encoding="utf-8") if (self.root / "brief.md").exists() else ""
        quality = self.root / "quality-bar.png"
        blind = read_json(cdir / "blind.json", {})
        jobs = []
        for i in panel(n, self.window):
            h = letter(i)
            judge_state = self.d["judges"].setdefault(h, {"session": None, "lens": lens(h), "checkpoints": []})
            if (cdir / f"judge-{h}.json").exists():
                continue
            blind_dir = cdir / f"blind-{h}"
            if h not in blind:   # the order is drawn once and recorded
                order = ["candidate", "best"] if compare else ["candidate"]
                if compare and self.rng.random() < 0.5:
                    order.reverse()
                blind[h] = {str(k + 1): v for k, v in enumerate(order)}
                write_json(cdir / "blind.json", blind)
            blind_dir.mkdir(exist_ok=True)
            for num, role in blind[h].items():
                shutil.copyfile(candidate_sheet if role == "candidate" else best_sheet, blind_dir / f"{num}.png")
            if quality.exists():
                shutil.copyfile(quality, blind_dir / "quality-bar.png")
            ctx = {"letter": h, "n": n, "run": self.root, "blind_dir": blind_dir.resolve(), "comparison": compare,
                   "session": judge_state["session"], "brief": brief, "hidden": dict(blind[h]), "journal": self.log,
                   "quality_bar_path": str((blind_dir / "quality-bar.png").resolve()) if quality.exists() else None}
            jobs.append((h, ctx))
        self.record.save()

        def work(job):
            h, ctx = job
            return h, self.judge.evaluate(ctx)

        if jobs:
            with cf.ThreadPoolExecutor(max_workers=len(jobs)) as ex:
                futs = [ex.submit(work, j) for j in jobs]
                results, error = [], None
                for f in futs:
                    try:
                        results.append(f.result())
                    except Exception as e:
                        error = error or e
            for h, r in results:
                judge_state = self.d["judges"][h]
                if r.get("session"):
                    judge_state["session"] = r["session"]
                if n not in judge_state["checkpoints"] and "error" not in r:
                    judge_state["checkpoints"].append(n)
                if "error" in r:
                    self.log(f"judge {h} failed and does not vote: {r['error']}")
                write_json(cdir / f"judge-{h}.json", {"letter": h, "lens": lens(h), "n": n, **r})
            self.record.save()
            if error:
                raise error
        out = {}
        for i in panel(n, self.window):
            h = letter(i)
            v = read_json(cdir / f"judge-{h}.json")
            if v:
                out[h] = v
        return out

    def step_decision(self, n, cdir, ok, verdicts):
        blind = read_json(cdir / "blind.json", {})
        d = self.d
        first_best = d["best"] is None
        vote = {"candidate": 0, "best": 0, "tie": 0, "invalid": 0}
        issue_lists = []
        detail = []
        referee = None
        for h, v in sorted(verdicts.items()):
            role_choice = None
            if "error" in v:
                vote["invalid"] += 1
            else:
                s = v["issues"]
                if isinstance(s, dict):  # blind comparison: which number was the candidate
                    candidate_no = next(k for k, r in blind[h].items() if r == "candidate")
                    issue_lists.append(s.get(candidate_no, []))
                    role_choice = "tie" if v["choice"] == "tie" else blind[h][v["choice"]]
                    vote[role_choice] += 1
                else:
                    issue_lists.append(s)
            detail.append({"letter": h, "lens": v.get("lens"), "choice": role_choice, "error": v.get("error"),
                            "rationale": v.get("rationale", "")})
        if ok and verdicts and all("error" in v for v in verdicts.values()):
            for h in verdicts:   # delete the records so the judges are called again on restart
                (cdir / f"judge-{h}.json").unlink(missing_ok=True)
            raise Stop("all judges failed (JSON/CLI); the checkpoint will be retried", 3)

        if not ok:
            result = "build-error"
            error = read_json(cdir / "build.json")["error"]
            issues = [f"The model does NOT BUILD, fix this first: {error.strip()[-600:]}"]
        elif first_best:
            result, issues = "first", merge(issue_lists)
        else:
            valid = vote["candidate"] + vote["best"] + vote.get("tie", 0)
            result = "won" if vote["candidate"] * 2 > valid else "lost"
            issues = merge(issue_lists)
            # tie: the candidate got >= 1 vote and neither candidate nor best has a strict majority -> outside referee
            if (self.referee and vote["candidate"] >= 1 and vote["candidate"] * 2 <= valid and vote["best"] * 2 <= valid
                    and (self.root / "best" / "out" / "sheet.png").exists()):
                referee = self.step_referee(n, cdir, blind, verdicts)
                if "error" not in referee:
                    issues = prepend(referee["candidate_issues"], issues)
                    if referee["role"] == "candidate":
                        result = "won"

        if result in ("first", "won"):
            self.make_best(n, cdir)
            d["best"], d["losses_in_a_row"] = n, 0
        else:
            d["losses_in_a_row"] += 1
            if d["best"] is not None:
                shutil.copyfile(self.root / "best" / "model.py", self.root / "work" / "model.py")
                self.log(f"reverted: work/model.py = best (checkpoint {d['best']})")
        decision = {"n": n, "result": result, "vote": vote, "judges": detail, "issues": issues,
                 "best": d["best"], "losses_in_a_row": d["losses_in_a_row"]}
        if referee is not None:
            decision["referee"] = {k: referee.get(k) for k in ("role", "choice", "rationale", "blind", "error") if k in referee}
            decision["referee"]["choice"], decision["referee"]["choice_no"] = referee.get("role"), referee.get("choice")
        write_json(cdir / "decision.json", decision)
        d["issues"] = issues
        d["checkpoints"] = [k for k in d["checkpoints"] if k["n"] != n] + [
            {"n": n, "result": result, "vote": vote, "panel": [a["letter"] for a in detail],
             **({"referee": "error" if "error" in referee else referee["role"]} if referee is not None else {})}]
        d["checkpoint"] = n
        if referee is not None:
            self.log(f"referee {n}: " + (f"ERROR, counted as a loss: {referee['error']}" if "error" in referee else
                                      f"{referee['role']} (blind {referee['choice']}, order {referee['blind']}) -> {result}: {referee['rationale'][:150]!r}"))
        self.log(f"decision {n}: {result} votes={vote} best={d['best']} losses_in_a_row={d['losses_in_a_row']}")
        self.record.save()
        self.report()

    def step_referee(self, n, cdir, blind, verdicts):
        """Tie-break referee. The outcome is written to <checkpoint>/referee.json; if it exists the referee is not
        called again (errors included)."""
        recorded = read_json(cdir / "referee.json")
        if recorded is not None:
            return recorded
        rblind = blind.get("referee")
        if not rblind:   # the order is drawn once and recorded
            order = ["candidate", "best"]
            if self.rng.random() < 0.5:
                order.reverse()
            rblind = blind["referee"] = {str(k + 1): v for k, v in enumerate(order)}
            write_json(cdir / "blind.json", blind)
        blind_dir = cdir / "blind-referee"
        blind_dir.mkdir(exist_ok=True)
        for num, role in rblind.items():
            shutil.copyfile(cdir / "out" / "sheet.png" if role == "candidate" else self.root / "best" / "out" / "sheet.png",
                            blind_dir / f"{num}.png")
        quality = self.root / "quality-bar.png"
        if quality.exists():
            shutil.copyfile(quality, blind_dir / "quality-bar.png")
        brief = (self.root / "brief.md").read_text(encoding="utf-8") if (self.root / "brief.md").exists() else ""
        ctx = {"n": n, "run": self.root, "blind_dir": blind_dir.resolve(), "brief": brief, "hidden": dict(rblind),
               "panel": referee_panel(verdicts, blind, rblind), "journal": self.log,
               "quality_bar_path": str((blind_dir / "quality-bar.png").resolve()) if quality.exists() else None}
        try:
            r = self.referee.evaluate(ctx)
        except claude_cli.CliError as e:
            r = {"error": f"CLI error: {e}"}
        if "error" in r:
            result = {"n": n, "blind": rblind, "error": r["error"]}
        else:
            role = "tie" if r["choice"] == "tie" else rblind[r["choice"]]
            candidate_no = next(k for k, v in rblind.items() if v == "candidate")
            result = {"n": n, "blind": rblind, "choice": r["choice"], "role": role, "rationale": r["rationale"],
                     "issues": r["issues"], "candidate_issues": r["issues"].get(candidate_no, [])}
        write_json(cdir / "referee.json", result)
        return result

    def make_best(self, n, cdir):
        best = self.root / "best"
        if (best / "out").exists():
            shutil.rmtree(best / "out")
        best.mkdir(exist_ok=True)
        shutil.copyfile(cdir / "model.py", best / "model.py")
        shutil.copytree(cdir / "out", best / "out")
        (best / "checkpoint.txt").write_text(str(n))
