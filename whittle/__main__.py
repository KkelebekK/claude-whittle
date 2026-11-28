"""whittle command line.

    python -m whittle build <model.py> --output <dir> [--quality draft|final] [--quiet]
    python -m whittle verify <build_output_dir> [--png shot.png]
    python -m whittle publish <build_output_dir> <dest_dir> [--title T] [--subtitle S] [--target static|artifact]
    python -m whittle run|report|concepts|fake-build ...     (the builder/judge loop, see `whittle run -h`)
"""
import argparse
import sys

STUDIO_COMMANDS = ("run", "report", "concepts", "fake-build")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in STUDIO_COMMANDS:
        from .studio.cli import main as studio_main
        return studio_main(argv)
    if argv and argv[0] == "publish":
        from .publish import main as publish_main
        return publish_main(argv[1:])

    ap = argparse.ArgumentParser(prog="whittle", description="Sculpt game-ready 3D models from Python SDF code.")
    sub = ap.add_subparsers(dest="command", required=True, metavar="command")
    d = sub.add_parser("build", help="compile model.py into GLB + sheet.png + metrics.json")
    d.add_argument("model", help="model file that defines MODEL = Model(...)")
    d.add_argument("--output", "-o", required=True, help="output directory")
    d.add_argument("--quality", choices=["draft", "final"], default="draft",
                   help="draft: fast, vertex colours, no LODs; final: LOD0-2, baked textures")
    d.add_argument("--quiet", action="store_true", help="no progress log on stderr")
    g = sub.add_parser("verify", help="open viewer.html headless, click every control, report console errors")
    g.add_argument("folder", help="build output directory")
    g.add_argument("--png", default=None, help="save a screenshot here")
    sub.add_parser("publish", help="export a build as a standalone web page (see `whittle publish -h`)")
    for c in STUDIO_COMMANDS:
        sub.add_parser(c, help="builder/judge loop command (see `whittle %s -h`)" % c)
    a = ap.parse_args(argv)
    if a.command == "verify":
        import json
        from .verify import verify
        r = verify(a.folder, a.png)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 1 if r["console_errors"] else 0
    if a.command == "build":
        import json
        import pathlib
        from .build import build
        log = (lambda *x: None) if a.quiet else (lambda *x: print(*x, file=sys.stderr, flush=True))
        code = build(a.model, a.output, a.quality, log)
        o = json.loads((pathlib.Path(a.output) / "metrics.json").read_text())
        print(json.dumps({k: o.get(k) for k in ("triangles", "vertices", "seconds", "quality", "errors", "warnings")},
                         ensure_ascii=False))
        return code
    return 2


if __name__ == "__main__":
    sys.exit(main())
