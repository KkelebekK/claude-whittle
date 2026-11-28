"""Concept round: sculpts several clearly different directions of one brief and puts them side by side
(no judges, no referee)."""
import re
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .records import read_json, write_json

GREY = (170, 170, 170)


def read_directions(path):
    """directions.md -> [(number, text)] from its `## 1`, `## 2` ... sections."""
    text = Path(path).read_text(encoding="utf-8")
    parts = re.split(r"(?m)^##[ \t]*(\d+)[^\n]*\n", text)
    # parts: [preamble, number, body, number, body, ...]
    return [(int(parts[i]), parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]


def cell_geometry(img):
    """(left, top, H) of the cell grid in a sheet.png: the sheet renderer separates the 5x3 grid with
    (170,170,170) lines; without lines (fake sheet) 5 equal unlabelled columns are assumed."""
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    h, w = a.shape[:2]
    grey = (np.abs(a - np.array(GREY)).sum(axis=2) < 12)
    cols = np.where(grey.sum(axis=0) > h * 0.4)[0]
    rows = np.where(grey.sum(axis=1) > w * 0.4)[0]

    def group_by(idx):
        g = []
        for i in idx:
            if not g or i - g[-1][-1] > 3:
                g.append([i])
            else:
                g[-1].append(i)
        return [int(sum(x) / len(x)) for x in g]
    k, s = group_by(cols), group_by(rows)
    if len(k) >= 4 and len(s) >= 2:
        H = int(round((k[-1] - k[0]) / (len(k) - 1)))
        return k[0] - H, s[0] - H, H
    H = w // 5
    return 0, 0, H


def side_by_side(concepts_dir, nums, out_path):
    from PIL import Image, ImageDraw
    from whittle.sheet import _font
    cells = []
    for num in nums:
        p = Path(concepts_dir) / str(num) / "out" / "sheet.png"
        if not p.exists():
            continue
        im = Image.open(p).convert("RGB")
        left, top, H = cell_geometry(im)
        cells.append((num, [im.crop((left + i * H, top, left + (i + 1) * H, top + H)) for i in (0, 1)]))
    if not cells:
        return False
    H = max(c.size[1] for _, cs in cells for c in cs)
    W = max(c.size[0] for _, cs in cells for c in cs)
    top, gap = 56, 8
    out = Image.new("RGB", (len(cells) * (W + gap) + gap, top + 2 * (H + gap)), (250, 250, 248))
    d = ImageDraw.Draw(out)
    f = _font(30, True)
    for i, (num, cs) in enumerate(cells):
        x = gap + i * (W + gap)
        name = f"Concept {num}"
        d.text((x + (W - d.textlength(name, font=f)) / 2, 12), name, fill=(30, 30, 30), font=f)
        for j, c in enumerate(cs):
            out.paste(c, (x, top + j * (H + gap)))
    out.save(out_path)
    return True


class Journal:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def __call__(self, message):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(f"- {time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")


def _done(d):
    return (read_json(d / "state.json", {}).get("done") is True) and (d / "out" / "sheet.png").exists()


def _one_concept(run, num, direction, brief, builder, compiler, journal):
    d = run / "concepts" / str(num)
    if _done(d):
        journal(f"concept {num}: already done, skipped")
        return num, "skipped"
    (d / "work").mkdir(parents=True, exist_ok=True)
    (d / "brief.md").write_text(brief.rstrip("\n") + "\n\n## Direction for this concept\n" + direction + "\n", encoding="utf-8")
    model = d / "work" / "model.py"
    if not model.exists():
        model.write_text("# model.py (created by the concept round; see MODEL_API.md)\n", encoding="utf-8")
    state = {"done": False, "ok": False, "error": None}
    try:
        journal(f"concept {num}: builder started")
        s = builder.run(run=d, n=1, session=None, handoff_summary=None, issues=[], reverted=False,
                            journal=journal)
        write_json(d / "builder.json", s)
        ok, error = compiler.build(model.resolve(), (d / "out").resolve(), "draft")
        state.update(ok=bool(ok), error=(error or None))
        journal(f"concept {num}: build {'ok' if ok else 'ERROR ' + str(error)[:200]}, cost {s.get('cost')}")
    except Exception as e:  # noqa: BLE001
        state.update(ok=False, error=f"{type(e).__name__}: {e}")
        journal(f"concept {num}: ERROR {state['error']}\n{traceback.format_exc()[-800:]}")
    state["done"] = state["ok"]
    write_json(d / "state.json", state)
    return num, ("ok" if state["ok"] else "error")


def run_concepts(run, builder, compiler, parallel=2, emit=print):
    run = Path(run).resolve()
    brief = (run / "brief.md").read_text(encoding="utf-8")
    directions = read_directions(run / "concepts" / "directions.md")
    if not directions:
        raise SystemExit("concepts/directions.md has no `## 1`, `## 2` ... sections")
    journal = Journal(run / "concepts" / "log.md")
    journal(f"concept round: {len(directions)} directions, parallel {parallel}")
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as ex:
        results = list(ex.map(lambda nd: _one_concept(run, nd[0], nd[1], brief, builder, compiler, journal),
                              directions))
    nums = [n for n, _ in directions]
    try:
        made = side_by_side(run / "concepts", nums, run / "concepts" / "side-by-side.png")
    except Exception as e:  # noqa: BLE001
        made = False
        journal(f"side-by-side ERROR: {e}")
    total = 0.0
    for n, state in results:
        d = run / "concepts" / str(n)
        m = (read_json(d / "builder.json", {}) or {}).get("cost") or 0
        total += m
        error = read_json(d / "state.json", {}).get("error")
        emit(f"concept {n}: {state}  cost ${m:.2f}" + (f"  ({str(error)[:120]})" if error else ""))
    emit(f"total cost ${total:.2f}" + (f"  side by side: {run / 'concepts' / 'side-by-side.png'}" if made else ""))
    journal(f"done, total ${total:.2f}")
    return 0 if all(st != "error" for _, st in results) else 1
