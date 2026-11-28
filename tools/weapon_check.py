"""Optional check for a published page with an attached weapon (`whittle publish ... --weapon`).

Opens <page_dir>/index.html headless at desktop (1280x800) and phone (390x844) size, prints the clip names, the
node the weapon hangs from and the LOD buttons, saves screenshots of the requested poses and reports console
errors. Look at the pose screenshots to confirm the weapon stays in the hand through each clip.

    python tools/weapon_check.py <page_dir> <screenshot_dir> [--prefix p-] [--frame Attack:0.5 --frame Idle:1.0 ...]

Without --frame, every clip is captured at the middle of its duration. Works with both publish targets.
"""
import argparse
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def serve_copy(page_dir, suffix):
    """Copy the page to a scratch folder next to it (with a doctype so a bare artifact page renders correctly)
    and serve it on a free local port. Returns (folder, server process, url)."""
    page_dir = Path(page_dir).resolve()
    test = page_dir.parent / (page_dir.name + suffix)
    shutil.rmtree(test, ignore_errors=True)
    shutil.copytree(page_dir, test, ignore=shutil.ignore_patterns("*.png"))
    index = (page_dir / "index.html").read_text(encoding="utf-8")
    if not index.lstrip().lower().startswith("<!doctype"):
        index = '<!doctype html><meta charset="utf-8">' + index
    (test / "index.html").write_text(index, encoding="utf-8")
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], cwd=test,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    return test, srv, f"http://127.0.0.1:{port}/index.html"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("page", help="published page directory (contains index.html)")
    ap.add_argument("out", help="directory for screenshots")
    ap.add_argument("--prefix", default="", help="screenshot file name prefix")
    ap.add_argument("--frame", action="append", default=[], help="CLIP:SECONDS pose to capture (repeatable)")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    test, srv, url = serve_copy(a.page, "-check")
    errors = 0
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
            for name, vp in [("desktop", {"width": 1280, "height": 800}), ("phone", {"width": 390, "height": 844})]:
                pg = b.new_page(viewport=vp)
                log = []
                # GPU driver performance notes (e.g. "GPU stall due to ReadPixels" from screenshots) are not page problems
                pg.on("console", lambda m: log.append(f"{m.type}: {m.text}")
                      if m.type == "error" or (m.type == "warning" and "GL Driver Message" not in m.text) else None)
                pg.on("pageerror", lambda e: log.append(f"pageerror: {e}"))
                pg.on("requestfailed", lambda r: log.append(f"request failed: {r.url}"))
                pg.goto(url)
                pg.wait_for_function("window.whittleReady === true", timeout=120000)
                pg.wait_for_timeout(1500)
                pg.screenshot(path=str(out / f"{a.prefix}{name}.png"))
                if name == "desktop":
                    clips = pg.evaluate("window.whittleAnim.names()")
                    print("clips:", clips)
                    print("weapon parent:", pg.evaluate("""(() => { const g = window.whittleGroup(); let w = null;
                        g.traverse(o => { if (o.name === 'weapon') w = o; }); return w ? w.parent.name : null; })()"""))
                    frames = [(f.rsplit(":", 1)[0], float(f.rsplit(":", 1)[1])) for f in a.frame]
                    if not frames:
                        frames = [(c, pg.evaluate(f"window.whittleAnim.duration({c!r})") / 2) for c in clips]
                    for clip, t in frames:
                        pg.evaluate(f"window.whittleAnim.frame({clip!r}, {t})")
                        pg.wait_for_timeout(700)
                        pg.screenshot(path=str(out / f"{a.prefix}{clip}-{t:.2f}.png"))
                    print("lod:", pg.evaluate("Array.from(document.querySelectorAll('#lod button')).map(b => [b.textContent, b.disabled])"))
                errors += len(log)
                print(name, "console:", log or "clean")
                pg.close()
            b.close()
    finally:
        srv.terminate()
        shutil.rmtree(test, ignore_errors=True)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
