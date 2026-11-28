"""Check sheet: a 5x3 render in headless Chromium + three.js (GPU ANGLE first, SwiftShader as fallback),
labelled with Pillow."""
from __future__ import annotations

import base64
import io
import json
import mimetypes
import os
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

WEB = Path(__file__).parent / "web"
VENDOR = Path(__file__).parent / "vendor"
COLUMNS = ["front", "3/4 left", "3/4 right", "side (right)", "back"]
ROWS = ["painted", "clay", "silhouette"]
# pages are served through a request route, so the origin is a made-up host that never hits the network
ROOT = "http://whittle.local/"


def copy_web(output: Path):
    target = output / "_web"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(VENDOR, target)
    for f in ("scene.js", "sheet.html"):
        shutil.copy(WEB / f, target / f)
    shutil.copy(WEB / "viewer.html", output / "viewer.html")


_FONTS = [
    # macOS
    "/System/Library/Fonts/SFNS.ttf", "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
    # Linux (Debian/Ubuntu, Fedora, Arch)
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf", "/usr/share/fonts/TTF/LiberationSans-Regular.ttf",
]
_BOLD_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def _font(length, thick=False):
    """A TrueType font of the given pixel size; system fonts on macOS/Linux, else Pillow's bundled default."""
    candidates = (_BOLD_FONTS + _FONTS) if thick else _FONTS
    for a in candidates:
        if os.path.exists(a):
            try:
                return ImageFont.truetype(a, length)
            except OSError:
                pass
    return ImageFont.load_default(size=length)


def chromium_attempts():
    """Chromium flag sets to try in order: a GPU-backed ANGLE first, software SwiftShader as the fallback."""
    gpu = ["--use-angle=metal"] if sys.platform == "darwin" else ["--use-gl=angle"]
    return [gpu + ["--enable-gpu", "--ignore-gpu-blocklist"],
            ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]]


def _durl(u):
    return Image.open(io.BytesIO(base64.b64decode(u.split(",", 1)[1]))).convert("RGB")


def render(output: Path, glb="model.glb", compare=None, extra=None, cell=520, closeups=None, anim=None):
    from playwright.sync_api import sync_playwright

    def serve(route):
        path = route.request.url[len(ROOT):].split("?")[0]
        p = (output / path).resolve()
        if not str(p).startswith(str(output.resolve())) or not p.is_file():
            return route.fulfill(status=404, body="not found")
        mime = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        if p.suffix == ".js":
            mime = "text/javascript"
        route.fulfill(status=200, body=p.read_bytes(), headers={"Content-Type": mime})

    errors = []
    for args in chromium_attempts():
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True, args=args)
            try:
                pg = b.new_page(viewport={"width": 800, "height": 600})
                console = []
                pg.on("console", lambda m: console.append(f"{m.type}: {m.text}") if m.type == "error" else None)
                pg.on("pageerror", lambda e: console.append(f"pageerror: {e}"))
                pg.route(ROOT + "**", serve)
                pg.goto(ROOT + "_web/sheet.html")
                pg.wait_for_function("window.sheetReady === true", timeout=20000)
                r = pg.evaluate("(o) => window.drawSheet(o)", {
                    "glb": ROOT + glb, "glbCompare": (ROOT + compare) if compare else None, "extra": extra, "cell": cell,
                    "closeups": closeups, "anim": anim})
                close = _durl(r["closeups"]) if r.get("closeups") else None
                an = _durl(r["anim"]) if r.get("anim") else None
                return _durl(r["primary"]), (_durl(r["compare"]) if r["compare"] else None), close, console, an
            except Exception as e:  # noqa: BLE001
                errors.append(f"{args[0]}: {e}")
            finally:
                b.close()
    raise RuntimeError("check sheet could not be rendered: " + " / ".join(errors))


def merge(primary: Image.Image, compare, H, title, bottom_rows, legend, closeup_img=None, closeup_names=(),
              anim_img=None, anim_rows=()):
    W = H * 5
    if compare is not None:
        # LOD2 silhouette diff: present in LOD0 but missing in LOD2 -> red, extra in LOD2 -> blue
        a = np.asarray(primary.crop((0, 2 * H, W, 3 * H))).mean(axis=2) < 128
        k = np.asarray(compare.crop((0, 2 * H, W, 3 * H))).mean(axis=2) < 128
        row = np.asarray(primary.crop((0, 2 * H, W, 3 * H))).copy()
        row[a & ~k] = (225, 40, 40)
        row[~a & k] = (40, 90, 230)
        primary = primary.copy()
        primary.paste(Image.fromarray(row), (0, 2 * H))
    left, top, footer = 170, 56, 76 + 30 * len(bottom_rows)
    Hy = (closeup_img.size[1] + 44) if closeup_img is not None else 0
    Ha = (anim_img.size[1] + 44) if anim_img is not None else 0
    out = Image.new("RGB", (left + W, top + 3 * H + Hy + Ha + footer), (250, 250, 248))
    out.paste(primary, (left, top))
    dr = ImageDraw.Draw(out)
    f1, f2, f3 = _font(30, True), _font(26), _font(22)
    if closeup_img is not None:
        y0 = top + 3 * H + 44
        out.paste(closeup_img, (left, y0))
        dr.text((14, y0 + closeup_img.size[1] / 2 - 16), "closeup", fill=(30, 30, 30), font=f1)
        n = max(1, len(closeup_names))
        Wp = W // n
        for i, a in enumerate(closeup_names):
            tw = dr.textlength(a, font=f1)
            dr.text((left + i * Wp + (Wp - tw) / 2, y0 - 38), a, fill=(30, 30, 30), font=f1)
            if i:
                dr.line([(left + i * Wp, y0), (left + i * Wp, y0 + closeup_img.size[1])], fill=(170, 170, 170), width=2)
    if anim_img is not None:
        # animation band: one row per clip, columns are evenly spaced frames across the clip
        y0 = top + 3 * H + Hy + 44
        out.paste(anim_img, (left, y0))
        n = max(1, len(anim_rows))
        Ha1 = anim_img.size[1] / n
        dr.text((14, y0 - 38), "animation", fill=(30, 30, 30), font=f1)
        for i, (name, times) in enumerate(anim_rows):
            yy = y0 + i * Ha1
            dr.text((14, yy + Ha1 / 2 - 14), name[:11], fill=(30, 30, 30), font=f2)
            Wc = W / max(1, len(times))
            for j, t in enumerate(times):
                dr.text((left + j * Wc + 8, yy + 6), f"t={t:.2f}", fill=(60, 60, 60), font=f3)
                if j:
                    dr.line([(left + j * Wc, yy), (left + j * Wc, yy + Ha1)], fill=(190, 190, 190), width=1)
            if i:
                dr.line([(left, yy), (left + W, yy)], fill=(170, 170, 170), width=2)
    for i, s in enumerate(COLUMNS):
        tw = dr.textlength(s, font=f1)
        dr.text((left + i * H + (H - tw) / 2, 12), s, fill=(30, 30, 30), font=f1)
    for j, s in enumerate(ROWS):
        dr.text((14, top + j * H + H / 2 - 16), s, fill=(30, 30, 30), font=f1)
    for i in range(1, 5):
        dr.line([(left + i * H, top), (left + i * H, top + 3 * H)], fill=(170, 170, 170), width=2)
    for j in range(1, 3):
        dr.line([(left, top + j * H), (left + W, top + j * H)], fill=(170, 170, 170), width=2)
    y = top + 3 * H + Hy + Ha + 10
    dr.text((14, y), title, fill=(20, 20, 20), font=f2)
    x = 14 + dr.textlength(title, font=f2) + 30
    for color, name in legend:
        dr.rectangle([x, y + 4, x + 22, y + 26], fill=color, outline=(60, 60, 60))
        dr.text((x + 30, y), name, fill=(40, 40, 40), font=f3)
        x += 30 + dr.textlength(name, font=f3) + 28
    for i, s in enumerate(bottom_rows):
        dr.text((14, y + 34 + i * 30), s, fill=(150, 40, 20) if s.startswith("!") else (60, 60, 60), font=f3)
    return out


def _angle_name(az):
    az = (az + 180) % 360 - 180
    names = [(0, "front"), (-45, "3/4 left"), (45, "3/4 right"), (90, "right side"), (-90, "left side"), (180, "back"),
             (-180, "back"), (135, "back right"), (-135, "back left")]
    return min(names, key=lambda a: abs(a[0] - az))[1]


ANIM_FRAMES = 6


def _anim_times(a):
    n = ANIM_FRAMES
    if a["loop"]:
        return [a["duration"] * j / n for j in range(n)]
    return [a["duration"] * j / (n - 1) for j in range(n)]


def make_sheet(output: Path, metrics: dict, extra=None, compare=None, closeups=None, anim=None):
    anim = list(anim or [])[:4] or None
    request = [{"name": a["name"], "times": _anim_times(a)} for a in anim] if anim else None
    primary, k, close, console, an = render(output, "model.glb", compare, extra, closeups=closeups, anim=request)
    H = primary.size[0] // 5
    o = metrics
    length = o.get("size_m", [0, 0, 0])
    title = (f"{o.get('name')} · {o.get('quality')} · LOD0 {o.get('triangles'):,} triangles · "
             f"{length[0]*100:.1f}×{length[1]*100:.1f}×{length[2]*100:.1f} cm · voxel {o.get('voxel_mm')} mm")
    legend = [((255, 115, 13), f"thin < {o.get('thin_threshold_mm')} mm"), ((242, 26, 217), "loose part")]
    if k is not None:
        legend += [((225, 40, 40), "lost in LOD2"), ((40, 90, 230), "LOD2 overshoot")]
    notes = ["! " + u for u in o.get("warnings", [])][:4]
    names = [f"closeup: {_angle_name(e['azimuth'])}" for e in (closeups or [])]
    img = merge(primary, k, H, title, notes, legend, close, names, an,
                    [(a["name"], a["times"]) for a in request] if an is not None else ())
    img.save(output / "sheet.png", optimize=False, compress_level=6)
    return console
