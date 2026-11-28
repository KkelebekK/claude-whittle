"""End-to-end tests in fake mode (no claude, no real compiler).

Run from the repo root: `python tests/test_studio.py` or `python -m pytest tests/test_studio.py`.
"""
import hashlib
import random
import sys
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from whittle.studio import claude_cli  # noqa: E402
from whittle.studio.compiler import fake_build
from whittle.studio.records import read_json
from whittle.studio.run import Run, letter, panel
from whittle.studio.fake import FakeReferee, FakeBuilder, FakeJudge
from whittle.studio.judge import verify, parse_json, lens_name


class InstantCompiler:
    def build(self, model, output, quality):
        fake_build(model, output, quality)
        return True, ""


class Interrupt(Exception):
    """Simulates the process dying (not Stop/AuthError/CliError, so nothing catches it)."""


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def new_run(name="k"):
    root = Path(tempfile.mkdtemp(prefix="studio-test-")) / name
    root.mkdir(parents=True)
    (root / "brief.md").write_text("A red cube.\n")
    (root / "quality-bar.png").write_bytes(b"quality")
    return root


# n -> {letter: decision}; letters not listed vote "candidate"
DECISION = {
    2: {"A": "candidate", "B": "candidate"},                       # 2/2 -> wins
    3: {"A": "best", "B": "best", "C": "candidate"},      # 1/3 -> loses
    4: {"B": "candidate", "C": "candidate", "D": "best"},        # 2/3 -> wins
    5: {"C": "candidate", "D": "best", "E": "best"},      # 1/3 -> loses
    6: {"D": "candidate", "E": "candidate", "F": "candidate"},          # wins
    7: {"E": "best", "F": "best", "G": "candidate"},      # loses
}
EXPECTED = {1: "first", 2: "won", 3: "lost", 4: "won", 5: "lost", 6: "won", 7: "lost"}


def decision_fn(n, h):
    return DECISION.get(n, {}).get(h, "candidate")


def run_test(root, builder=None, judge=None, **kw):
    kw.setdefault("max_checkpoints", 7)
    builder = builder or FakeBuilder()
    judge = judge or FakeJudge(decision_fn=decision_fn)
    k = Run(root, builder=builder, judge=judge, compiler=InstantCompiler(), rng=random.Random(3), **kw)
    return k, k.run(), builder, judge


def test_full_seven_checkpoints():
    root = new_run()
    k, code, fb, fj = run_test(root)
    assert code == 0 and k.d["stop_reason"].startswith("--max-checkpoints"), k.d["stop_reason"]
    # window order
    groups = defaultdict(list)
    for c in fj.calls:
        groups[c["n"]].append(c["letter"])
    expected = ["A", "AB", "ABC", "BCD", "CDE", "DEF", "EFG"]
    for n, b in enumerate(expected, 1):
        assert "".join(sorted(groups[n])) == b, (n, groups[n])
        assert "".join(letter(i) for i in panel(n, 3)) == b
    # every judge exactly 3 times, continuing its session
    tally = defaultdict(list)
    for c in sorted(fj.calls, key=lambda c: c["n"]):
        tally[c["letter"]].append(c)
    for h in "ABCDE":
        assert len(tally[h]) == 3, (h, len(tally[h]))
        assert tally[h][0]["session_input"] is None
        assert all(c["session_input"] == f"fake-judge-{h}" for c in tally[h][1:]), h
    assert len(tally["F"]) == 2 and len(tally["G"]) == 1          # their terms are not over yet
    assert all(c["quality"] for c in fj.calls)                  # quality-bar.png is visible
    # a judge is never called again after its term
    assert [c["n"] for c in tally["A"]] == [1, 2, 3]
    # lens rotation
    for h, m in zip("ABCDEFG", [0, 1, 2, 0, 1, 2, 0]):
        j = read_json(root / "checkpoints" / ("%02d" % (ord(h) - 64)) / f"judge-{h}.json")
        assert j["lens"] == m, (h, j["lens"])
    assert lens_name("A") == lens_name("D") == "silhouette and proportion"
    assert lens_name("B") == "surface, detail and texture" and lens_name("C") == "fidelity to the brief and style"
    # blind order record: the stored mapping matches the images on disk and the votes
    for n in range(1, 8):
        cdir = root / "checkpoints" / f"{n:02d}"
        blind = read_json(cdir / "blind.json")
        decision = read_json(cdir / "decision.json")
        assert decision["result"] == EXPECTED[n], (n, decision["result"])
        for h, mapping in blind.items():
            if n == 1:
                assert mapping == {"1": "candidate"}
                continue
            assert sorted(mapping.values()) == ["best", "candidate"]
            candidate_no = next(a for a, r in mapping.items() if r == "candidate")
            assert sha(cdir / f"blind-{h}" / f"{candidate_no}.png") == sha(cdir / "out" / "sheet.png")
            other = "2" if candidate_no == "1" else "1"
            assert sha(cdir / f"blind-{h}" / f"{other}.png") != sha(cdir / "out" / "sheet.png")
            assert sorted(p.name for p in (cdir / f"blind-{h}").iterdir()) == ["1.png", "2.png", "quality-bar.png"]
            y = next(a for a in decision["judges"] if a["letter"] == h)
            assert y["choice"] == decision_fn(n, h), (n, h)
    pick = {0: set(), 1: set()}
    for n in range(2, 8):
        for h, e in read_json(root / "checkpoints" / f"{n:02d}" / "blind.json").items():
            pick[0 if e["1"] == "candidate" else 1].add((n, h))
    assert pick[0] and pick[1], "the random order should be seen both ways"
    # revert on loss + best tracking
    assert k.d["best"] == 6
    assert (root / "work" / "model.py").read_text() == (root / "best" / "model.py").read_text()
    assert (root / "best" / "checkpoint.txt").read_text() == "6"
    inner = (root / "checkpoints" / "06" / "model.py").read_text()
    assert (root / "best" / "model.py").read_text() == inner
    assert sha(root / "best" / "out" / "sheet.png") == sha(root / "checkpoints" / "06" / "out" / "sheet.png")
    # after losing checkpoint 3, model.py must be back to checkpoint 2's model; the builder wrote on top of it at 4
    m4 = (root / "checkpoints" / "04" / "model.py").read_text()
    m2 = (root / "checkpoints" / "02" / "model.py").read_text()
    assert m4.startswith(m2) and "n=3" not in m4 and "n=4" in m4
    assert [c["reverted"] for c in fb.calls] == [False, False, False, True, False, True, False]
    # builder session: renewed every 5 checkpoints, the summary is handed over
    assert [c["session_input"] is None for c in fb.calls] == [True, False, False, False, False, True, False]
    assert fb.calls[5]["handoff"] and fb.calls[0]["handoff"] == ""
    # issues reach the builder
    assert fb.calls[1]["issues"] and fb.calls[3]["issues"]
    # records
    assert (root / "state.json").exists() and "decision 7" in (root / "log.md").read_text()
    html = (root / "report.html").read_text()
    assert all(f"Checkpoint {n:02d}" in html for n in range(1, 8)) and "checkpoints/07/out/sheet.png" in html


def test_consecutive_losses_stop():
    root = new_run()
    k, code, fb, fj = run_test(root, judge=FakeJudge(decision_fn=lambda n, h: "best"), max_checkpoints=20)
    assert k.d["checkpoint"] == 4 and k.d["losses_in_a_row"] == 3, k.d
    assert "in a row" in k.d["stop_reason"] and k.d["best"] == 1


def test_win_resets_counter():
    root = new_run()
    pattern_ = {2: "best", 3: "best", 4: "candidate", 5: "best", 6: "best", 7: "candidate"}
    k, code, *_ = run_test(root, judge=FakeJudge(decision_fn=lambda n, h: pattern_[n]), max_checkpoints=7)
    assert k.d["checkpoint"] == 7 and k.d["losses_in_a_row"] == 0 and k.d["best"] == 7


def test_max_checkpoints():
    root = new_run()
    k, code, fb, fj = run_test(root, max_checkpoints=2)
    assert k.d["checkpoint"] == 2 and "max-checkpoints" in k.d["stop_reason"] and len(fb.calls) == 2


def test_auth_error_stops_then_resumes():
    root = new_run()

    def error(n, h):
        if n == 3:
            raise claude_cli.AuthError("Failed to authenticate")
    k, code, fb, fj = run_test(root, judge=FakeJudge(decision_fn=decision_fn, error_fn=error))
    assert code == 2 and k.d["phase"] == "error" and "auth" in k.d["stop_reason"] and k.d["checkpoint"] == 2
    # once fixed, resume where it stopped: the builder does not redo checkpoint 3
    k2, code2, b2b, j2b = run_test(root)
    assert code2 == 0 and k2.d["checkpoint"] == 7
    assert [c["n"] for c in b2b.calls] == [4, 5, 6, 7]


def test_interrupt_and_resume():
    ref = new_run("ref")
    kref, *_ = run_test(ref)

    root = new_run("cut")

    def cut(n, h):
        if n == 4 and h == "C":
            raise Interrupt()
    b1, j1 = FakeBuilder(), FakeJudge(decision_fn=decision_fn, error_fn=cut)
    try:
        run_test(root, builder=b1, judge=j1)
        assert False, "an interrupt was expected"
    except Interrupt:
        pass
    assert (root / "checkpoints" / "04" / "builder.json").exists() and not (root / "checkpoints" / "04" / "decision.json").exists()
    d = read_json(root / "state.json")
    assert d["checkpoint"] == 3
    b2, j2 = FakeBuilder(), FakeJudge(decision_fn=decision_fn)
    k, code, *_ = run_test(root, builder=b2, judge=j2)
    assert [c["n"] for c in b2.calls] == [5, 6, 7], "the builder step of checkpoint 4 must not run again"
    assert k.d["checkpoint"] == 7 and k.d["best"] == kref.d["best"]
    assert [x["result"] for x in k.d["checkpoints"]] == [x["result"] for x in kref.d["checkpoints"]]
    whole = defaultdict(list)
    for c in j1.calls + j2.calls:
        whole[c["letter"]].append(c["n"])
    for h in "ABCDE":
        assert sorted(whole[h]) == sorted(whole[h]) and len(whole[h]) == 3, (h, whole[h])
    # judges that had already voted on the interrupted checkpoint 4 were not called again
    n4_second = [c["letter"] for c in j2.calls if c["n"] == 4]
    n4_first_done = {c["letter"] for c in j1.calls if c["n"] == 4} - {"C"}
    assert not (set(n4_second) & n4_first_done)
    assert (root / "work" / "model.py").read_text() == (ref / "work" / "model.py").read_text()


def test_json_parsing():
    assert parse_json('Sure:\n```json\n{"choice": "2", "issues": {"1": ["a"], "2": ["b {x}"]}}\n```')["choice"] == "2"
    assert parse_json("no json here") is None
    assert parse_json('{bozuk') is None
    v = verify(parse_json('{"choice": 1, "issues": {"1": ["a","b","c","d"], "2": []}}'), True)
    assert v["choice"] == "1" and v["issues"]["1"] == ["a", "b", "c"]
    assert verify({"choice": "3", "issues": {"1": ["a"]}}, True) is None
    assert verify({"choice": None, "issues": ["a"]}, False)["issues"] == ["a"]


# ---- tie-break referee
def run_referee(votes, referee=None, root=None, seed=3, max_checkpoints=3, run_class=Run):
    """n=2 is an easy win; at n=3 judges A, B, C vote `votes` (e.g. "candidate", "best", "tie")."""
    root = root or new_run()
    referee = referee or FakeReferee()
    plan = {3: dict(zip("ABC", votes))}

    def fn(n, h):
        return plan.get(n, {}).get(h, "candidate")
    builder, judge = FakeBuilder(), FakeJudge(decision_fn=fn)
    k = run_class(root, builder=builder, judge=judge, compiler=InstantCompiler(), rng=random.Random(seed),
                    max_checkpoints=max_checkpoints, referee=referee)
    return k, k.run(), referee, root


def test_referee_1_1_1_follows_choice():
    for decision, expected in (("candidate", "won"), ("best", "lost"), ("tie", "lost")):
        k, code, ref, root = run_referee(("candidate", "best", "tie"), FakeReferee(decision_fn=lambda n, s=decision: s))
        assert [c["n"] for c in ref.calls] == [3], decision
        cdir = root / "checkpoints" / "03"
        dec = read_json(cdir / "decision.json")
        assert dec["result"] == expected and dec["vote"] == {"candidate": 1, "best": 1, "tie": 1, "invalid": 0}, dec
        assert k.d["best"] == (3 if expected == "won" else 2)
        h = read_json(cdir / "referee.json")
        blind = read_json(cdir / "blind.json")["referee"]
        assert sorted(blind.values()) == ["best", "candidate"]
        assert dec["referee"]["choice"] == decision and dec["referee"]["blind"] == blind and dec["referee"]["rationale"] == "fake referee"
        candidate_no = next(a for a, r in blind.items() if r == "candidate")
        # the referee's candidate issues lead the combined list
        assert dec["issues"][:3] == [f"referee n3 sheet{candidate_no}-issue{i}" for i in range(3)]
        assert h["role"] == decision
        # blind dir: two sheets + quality bar, order as in blind.json
        d = cdir / "blind-referee"
        assert sorted(p.name for p in d.iterdir()) == ["1.png", "2.png", "quality-bar.png"]
        assert sha(d / f"{candidate_no}.png") == sha(cdir / "out" / "sheet.png")
        assert ref.calls[0]["quality"] and ref.calls[0]["brief"].startswith("A red")
        assert "referee 3:" in (root / "log.md").read_text()
        html = (root / "report.html").read_text()
        assert "Referee (tie-break)" in html
        assert k.d["losses_in_a_row"] == (0 if expected == "won" else 1)


def test_referee_1_0_2():
    k, code, ref, root = run_referee(("candidate", "tie", "tie"), FakeReferee(decision_fn=lambda n: "candidate"))
    assert len(ref.calls) == 1 and k.d["best"] == 3
    k, code, ref, root = run_referee(("candidate", "tie", "tie"), FakeReferee(decision_fn=lambda n: "tie"))
    assert len(ref.calls) == 1 and k.d["best"] == 2


def test_referee_not_called_cases():
    for votes in (("best", "tie", "tie"), ("tie", "tie", "tie"), ("best", "candidate", "best"),
                  ("candidate", "candidate", "best"), ("candidate", "candidate", "candidate"), ("candidate", "candidate", "tie")):
        k, code, ref, root = run_referee(votes)
        assert ref.calls == [], votes
        dec = read_json(root / "checkpoints" / "03" / "decision.json")
        assert "referee" not in dec
        assert "referee" not in read_json(root / "checkpoints" / "03" / "blind.json")
        assert not (root / "checkpoints" / "03" / "referee.json").exists()
    # win/loss outcomes unchanged
    assert read_json(run_referee(("candidate", "candidate", "best"))[3] / "checkpoints" / "03" / "decision.json")["result"] == "won"
    assert read_json(run_referee(("candidate", "best", "best"))[3] / "checkpoints" / "03" / "decision.json")["result"] == "lost"
    # first checkpoint and build error: no referee
    k, code, ref, root = run_referee(("candidate", "best", "tie"), max_checkpoints=1)
    assert ref.calls == [] and k.d["checkpoints"][0]["result"] == "first"


def test_referee_blind_mapping():
    diverged = 0
    for seed in range(8):
        k, code, ref, root = run_referee(("candidate", "best", "tie"), seed=seed)
        cdir = root / "checkpoints" / "03"
        blind = read_json(cdir / "blind.json")
        hblind = blind["referee"]                       # referee number -> role
        panel = ref.calls[0]["panel"]
        assert [p["letter"] for p in panel] == ["A", "B", "C"]
        for p in panel:
            h = p["letter"]
            yj = read_json(cdir / f"judge-{h}.json")
            # judge's choice (its own number) -> role -> referee number
            if yj["choice"] == "tie":
                assert p["choice"] == "tie"
            else:
                role = blind[h][yj["choice"]]
                assert hblind[p["choice"]] == role, (seed, h)
            for hnum in "12":
                # issues for this referee number must come from the number under which the judge saw that role
                jnum = next(a for a, r in blind[h].items() if r == hblind[hnum])
                assert p["issues"][hnum] == yj["issues"][jnum] and p["issues"][hnum][0].startswith(f"{h} n3 sheet{jnum}")
        # is there at least one case where the judge's "1" is the referee's "2"
        if blind["A"]["1"] != hblind["1"]:
            diverged += 1
    assert diverged, "a case where judge and referee numbering differ should be seen"


def test_referee_resume_does_not_recall():
    class Crash(Run):
        def make_best(self, n, cdir):
            if n == 3:
                raise Interrupt()
            super().make_best(n, cdir)
    root = new_run()
    try:
        run_referee(("candidate", "best", "tie"), FakeReferee(decision_fn=lambda n: "candidate"), root=root, run_class=Crash)
        assert False
    except Interrupt:
        pass
    assert (root / "checkpoints" / "03" / "referee.json").exists() and not (root / "checkpoints" / "03" / "decision.json").exists()
    k, code, ref2, _ = run_referee(("candidate", "best", "tie"), FakeReferee(decision_fn=lambda n: "best"), root=root)
    assert ref2.calls == [], "the referee must not be called again"
    dec = read_json(root / "checkpoints" / "03" / "decision.json")
    assert dec["result"] == "won" and dec["referee"]["choice"] == "candidate"   # the recorded decision was kept


def test_referee_error_is_loss():
    k, code, ref, root = run_referee(("candidate", "best", "tie"), FakeReferee(error=True), max_checkpoints=4)
    cdir = root / "checkpoints" / "03"
    dec = read_json(cdir / "decision.json")
    assert dec["result"] == "lost" and dec["referee"]["error"] and dec["referee"]["choice"] is None
    assert k.d["best"] == 4 and k.d["checkpoint"] == 4 and k.d["losses_in_a_row"] == 0   # the run did not stop
    assert "ERROR, counted as a loss" in (root / "log.md").read_text()
    assert read_json(cdir / "referee.json")["error"]
    assert "Referee:" in (root / "report.html").read_text()


def test_claude_referee_plumbing():
    from whittle.studio import referee as hm
    answers = ["broken", '```json\n{"choice": "2", "rationale": "g", "issues": {"1": ["a"], "2": ["b"]}}\n```']
    prompts = []

    def fake_call(prompt, **kw):
        prompts.append((prompt, kw))
        return {"text": answers.pop(0), "session": "x", "cost": 0}
    old = hm.claude_cli.call
    hm.claude_cli.call = fake_call
    try:
        root = new_run()
        ctx = {"n": 3, "run": root, "blind_dir": root / "cdir", "brief": "THE BRIEF", "quality_bar_path": "/k.png",
               "journal": lambda m: None,
               "panel": [{"letter": "B", "lens": 1, "choice": "2", "rationale": "finer", "issues": {"1": ["x"], "2": ["y"]}}]}
        r = hm.ClaudeReferee(model="haiku").evaluate(ctx)
        assert r["choice"] == "2" and r["issues"]["2"] == ["b"]
        assert prompts[0][1]["model"] == "haiku" and prompts[0][1]["tools"] == "Read" and prompts[0][1]["session"] is None
        assert "picked number 2" in prompts[0][0] and "THE BRIEF" in prompts[0][0] and "quality-bar image" in prompts[0][0]
        # two broken answers -> error; CLI error -> error
        answers[:] = ["a", "b"]
        assert "error" in hm.ClaudeReferee().evaluate(ctx)

        def explode(*a, **k):
            raise claude_cli.CliError("x")
        hm.claude_cli.call = explode
        assert "error" in hm.ClaudeReferee().evaluate(ctx)
    finally:
        hm.claude_cli.call = old


def test_concepts_fake():
    from whittle.studio.cli import main
    root = new_run("conc")
    (root / "concepts").mkdir()
    (root / "concepts" / "directions.md").write_text("# directions\n\n## 1\nLong-legged.\n\n## 2\nShort and stocky.\n\n## 3\nWinged.\n")
    assert main(["concepts", str(root), "--fake", "--parallel", "2"]) == 0
    k = root / "concepts"
    for n in "123":
        assert (k / n / "out" / "sheet.png").exists() and (k / n / "builder.json").exists()
        assert read_json(k / n / "state.json")["done"] is True
    assert "Short and stocky." in (k / "2" / "brief.md").read_text() and "A red cube." in (k / "2" / "brief.md").read_text()
    assert (k / "side-by-side.png").exists() and (k / "log.md").exists()
    from PIL import Image
    assert Image.open(k / "side-by-side.png").size[0] > 3 * 100
    before = {n: sha(k / n / "work" / "model.py") for n in "123"}
    assert main(["concepts", str(root), "--fake"]) == 0
    assert before == {n: sha(k / n / "work" / "model.py") for n in "123"}  # skipped: the builder did not write again
    assert (k / "log.md").read_text().count("skipped") == 3


def test_concept_geometry_real_sheet():
    from PIL import Image, ImageDraw
    from whittle.studio.concepts import cell_geometry
    H, left, top = 100, 120, 56
    im = Image.new("RGB", (left + 5 * H, top + 3 * H + 80), (250, 250, 248))
    d = ImageDraw.Draw(im)
    for i in range(1, 5):
        d.line([(left + i * H, top), (left + i * H, top + 3 * H)], fill=(170, 170, 170), width=2)
    for j in range(1, 3):
        d.line([(left, top + j * H), (left + 5 * H, top + j * H)], fill=(170, 170, 170), width=2)
    assert cell_geometry(im) == (left, top, H)


def run_all():
    for name, f in sorted(globals().items()):
        if name.startswith("test_") and callable(f):
            f()
            print("ok:", name)


if __name__ == "__main__":
    run_all()
