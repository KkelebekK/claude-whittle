"""Optional check that an attached blade leads with its cutting edge during a swing.

For each pair of consecutive sample times it prints `velocity . edge`: the cosine between the direction a point
on the blade moves and the blade's edge direction (weapon -X by the publish convention). Positive values mean the
edge goes first; negative values mean the flat or the back of the blade does (fix with `whittle publish --spin`).

    python tools/edge_direction.py <page_dir> [<page_dir> ...] --clip Attack [--times 0.40,0.45,0.50,0.55,0.60]
        [--blade-y 0.75]

--blade-y is the sample point's distance along the blade (+Y, metres from the grip).
"""
import argparse
import shutil
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from weapon_check import serve_copy  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="+", help="published page directories (contain index.html)")
    ap.add_argument("--clip", required=True, help="clip to sample, e.g. Attack")
    ap.add_argument("--times", default="0.40,0.45,0.50,0.55,0.60", help="comma-separated sample times, seconds")
    ap.add_argument("--blade-y", type=float, default=0.75, help="sample point along the blade (+Y), metres")
    a = ap.parse_args(argv)
    ts = [float(x) for x in a.times.split(",")]
    js = """([clip, t, by]) => { window.whittleAnim.frame(clip, t); const g = window.whittleGroup(); g.updateMatrixWorld(true);
      let w = null; g.traverse(o => { if (o.name === 'weapon') w = o; });
      const V = w.position.constructor; const m = w.matrixWorld;
      const p = new V(0, by, 0).applyMatrix4(m); const edge = new V(-1, 0, 0).transformDirection(m);
      return [p.toArray(), edge.toArray()]; }"""
    for page in map(Path, a.pages):
        test, srv, url = serve_copy(page, "-edge")
        try:
            with sync_playwright() as p:
                b = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
                pg = b.new_page(viewport={"width": 800, "height": 600})
                pg.goto(url)
                pg.wait_for_function("window.whittleReady === true", timeout=120000)
                r = [pg.evaluate(js, [a.clip, t, a.blade_y]) for t in ts]
                for i in range(len(ts) - 1):
                    p0, p1 = r[i][0], r[i + 1][0]
                    v = [p1[k] - p0[k] for k in range(3)]
                    n = sum(x * x for x in v) ** 0.5 or 1
                    e = r[i][1]
                    print(page.name, ts[i], "velocity.edge =", round(sum(v[k] / n * e[k] for k in range(3)), 2),
                          "speed", round(n, 3))
                b.close()
        finally:
            srv.terminate()
            shutil.rmtree(test, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
