import argparse
import sys
from pathlib import Path

from . import compiler as cmp
from .run import Run
from .report import write_report
from .records import read_json


def main(argv=None):
    ap = argparse.ArgumentParser(prog="whittle.studio",
                                 description="builder + sliding judge panel loop for one whittle model")
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("run", help="start a run, or resume it where it stopped")
    b.add_argument("run", help="run directory (contains brief.md)")
    b.add_argument("--rounds", type=int, default=10, help="builder inner rounds per checkpoint")
    b.add_argument("--max-checkpoints", type=int, default=30)
    b.add_argument("--window", type=int, default=3, help="judge panel size (sliding window)")
    b.add_argument("--fake", action="store_true", help="end to end without calling claude or the compiler")
    b.add_argument("--fake-compiler", action="store_true", help="fake compiler only (testing)")
    b.add_argument("--builder-model", default="opus", help="testing option: builder model")
    b.add_argument("--judge-model", default="sonnet", help="testing option: judge model")
    b.add_argument("--referee-model", default="opus", help="testing option: tie-break referee model")
    b.add_argument("--seed", type=int, default=None, help="random seed for fake mode")
    r = sub.add_parser("report", help="regenerate report.html")
    r.add_argument("run")
    k = sub.add_parser("concepts", help="concept models for several distinct directions of one brief (no judges)")
    k.add_argument("run")
    k.add_argument("--rounds", type=int, default=3)
    k.add_argument("--parallel", type=int, default=2)
    k.add_argument("--fake", action="store_true", help="without calling claude or the compiler")
    s = sub.add_parser("fake-build", help="fake compiler (testing)")
    s.add_argument("model")
    s.add_argument("--output", required=True)
    s.add_argument("--quality", default="draft")
    a = ap.parse_args(argv)

    if a.command == "fake-build":
        return cmp.fake_build(a.model, a.output, a.quality)
    if a.command == "report":
        write_report(a.run, read_json(Path(a.run) / "state.json", {}))
        return 0

    if a.command == "concepts":
        from .concepts import run_concepts
        comp = cmp.FakeCompiler() if a.fake else cmp.RealCompiler()
        if a.fake:
            from .fake import FakeBuilder
            builder = FakeBuilder()
        else:
            from .builder import ClaudeBuilder
            builder = ClaudeBuilder(comp, model="opus", rounds=a.rounds)
        return run_concepts(a.run, builder, comp, parallel=a.parallel)

    import random
    fake_compiler = a.fake or a.fake_compiler
    compiler = cmp.FakeCompiler() if fake_compiler else cmp.RealCompiler()
    rng = random.Random(a.seed) if a.seed is not None else None
    if a.fake:
        from .fake import FakeReferee, FakeBuilder, FakeJudge
        builder, judge, referee = FakeBuilder(), FakeJudge(seed=a.seed or 0), FakeReferee()
    else:
        from .builder import ClaudeBuilder
        from .judge import ClaudeJudge
        from .referee import ClaudeReferee
        builder = ClaudeBuilder(compiler, model=a.builder_model, rounds=a.rounds)
        judge = ClaudeJudge(model=a.judge_model)
        referee = ClaudeReferee(model=a.referee_model)
    run = Run(a.run, builder=builder, judge=judge, compiler=compiler, rounds=a.rounds,
              max_checkpoints=a.max_checkpoints, window=a.window, rng=rng, referee=referee)
    code = run.run()
    print(f"finished: {run.d['phase']} - {run.d['stop_reason']} "
          f"(checkpoint {run.d['checkpoint']}, best {run.d['best']})")
    return code


if __name__ == "__main__":
    sys.exit(main())
