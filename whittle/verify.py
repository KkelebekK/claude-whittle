"""Headless check of a build's viewer.html: serves the output folder over local HTTP, opens it in headless
Chromium, clicks every LOD / mode / animation control, collects console errors and optionally saves a screenshot.

Usage: python -m whittle verify <build_output_dir> [--png shot.png]   (exit code 1 when there are console errors)"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path


def verify(folder, png=None):
    from .sheet import chromium_attempts

    folder = Path(folder).resolve()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "-d", str(folder)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from playwright.sync_api import sync_playwright
    result = {"url": f"http://127.0.0.1:{port}/viewer.html", "console_errors": [], "tried": []}
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True, args=chromium_attempts()[0])
            pg = b.new_page(viewport={"width": 1100, "height": 860})
            pg.on("console", lambda m: result["console_errors"].append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: result["console_errors"].append(f"pageerror: {e}"))
            pg.on("requestfailed", lambda r: result["console_errors"].append(f"request failed: {r.url}"))
            pg.goto(result["url"])
            pg.wait_for_function("window.whittleReady === true", timeout=30000)
            for d in pg.query_selector_all("#lod button:not([disabled])"):
                d.click()
                pg.wait_for_timeout(700)
                result["tried"].append(d.inner_text())
            for k in ("clay", "wire", "silhouette", "painted"):
                pg.click(f'button[data-mode="{k}"]')
                pg.wait_for_timeout(250)
                result["tried"].append(k)
            # rigged models: every clip button, speed, pause/play, bones
            for d in pg.query_selector_all("#animbar:not([hidden]) #anim button"):
                d.click()
                pg.wait_for_timeout(400)
                result["tried"].append("anim:" + d.inner_text())
            if pg.query_selector("#animbar:not([hidden])"):
                for pick in ('#speed button[data-speed="0.5"]', '#speed button[data-speed="2"]', "#bones", "#play", "#play",
                             "#bones", '#speed button[data-speed="1"]'):
                    pg.click(pick)
                    pg.wait_for_timeout(150)
                result["tried"] += ["speed", "bones", "pause/play"]
                result["animation"] = pg.evaluate("window.whittleAnim.state()")
            pg.click("#turntable")
            pg.wait_for_timeout(500)
            result["info"] = pg.inner_text("#info")
            if png:
                pg.screenshot(path=str(png))
                result["screen"] = str(png)
            b.close()
    finally:
        srv.terminate()
    return result


if __name__ == "__main__":
    r = verify(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    sys.exit(1 if r["console_errors"] else 0)
