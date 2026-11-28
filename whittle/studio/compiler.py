"""Compiler interface: the real one (`python -m whittle build`) and a fake one for tests and dry runs."""
import os
import shlex
import subprocess
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent   # the `whittle` package directory
ROOT = PKG.parent                              # directory that contains the package (goes on PYTHONPATH)
PY = sys.executable


def build_env(extra=None):
    """Current environment with ROOT prepended to PYTHONPATH, so `-m whittle` resolves even when the
    package is not pip-installed. Also handed to the builder's claude subprocess, whose Bash tool runs
    the build command itself."""
    env = dict(os.environ)
    old = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + old if old else "")
    env.update(extra or {})
    return env


class RealCompiler:
    name = "whittle"
    module = "whittle"
    _cmd = ("-m", "whittle", "build")

    def command(self, model, output, quality):
        return [PY, *self._cmd, str(model), "--output", str(output), "--quality", quality]

    def _prefix(self):
        return " ".join([shlex.quote(PY), *self._cmd])

    def command_text(self, quality):
        """The command the builder runs from the run directory (must match permission())."""
        return f"{self._prefix()} work/model.py --output work/out --quality {quality}"

    def permission(self):
        return [f"Bash({self._prefix()}:*)"]

    def build(self, model, output, quality, timeout=3600):
        Path(output).mkdir(parents=True, exist_ok=True)
        try:
            r = subprocess.run(self.command(model, output, quality), cwd=str(ROOT), env=build_env(),
                               capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, f"build timed out ({timeout} s)"
        if r.returncode != 0:
            return False, (r.stderr or r.stdout)[-2000:]
        if not (Path(output) / "sheet.png").exists():
            return False, "build finished but sheet.png is missing"
        return True, ""


class FakeCompiler(RealCompiler):
    """Uses `python -m whittle.studio fake-build`, which claude can call too."""
    name = "fake"
    _cmd = ("-m", "whittle.studio", "fake-build")


def fake_build(model, output, quality):
    """Writes a random but deterministic (hash of model.py) sheet.png plus metrics.json, using PIL only."""
    import hashlib
    import json
    import random
    from PIL import Image, ImageDraw

    model = Path(model)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    rng = random.Random(hashlib.sha256(model.read_bytes()).hexdigest())
    names = ["front", "3/4 left", "3/4 right", "side (right)", "back"]
    h, w = 160, 160
    img = Image.new("RGB", (w * 5, h * 3), (235, 235, 235))
    d = ImageDraw.Draw(img)
    for col, name in enumerate(names):
        for row in range(3):
            x0, y0 = col * w, row * h
            color = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
            if row == 2:
                color = (20, 20, 20)
            d.rectangle([x0 + 30, y0 + 25, x0 + 30 + rng.randrange(40, 100), y0 + 25 + rng.randrange(60, 120)],
                        fill=color)
            if row == 0:
                d.text((x0 + 4, y0 + 2), name, fill=(0, 0, 0))
    img.save(output / "sheet.png")
    (output / "metrics.json").write_text(json.dumps(
        {"triangles": 1000, "vertices": 500, "seconds": 0.1, "quality": quality, "errors": [], "fake": True}))
    return 0
