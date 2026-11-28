"""Rig/animation tests. Run from the repo root: `PYTHONPATH=. .venv/bin/python tests/test_rig.py` (or pytest)."""
import json
import math
import struct
import tempfile
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from whittle import Animation, Capsule, Bone, Sphere, Box, Model, union, wave, mirror_bones
from whittle.rig import Rig, _quat
from whittle.shapes import _rot

SMALL = '''
import math
from whittle import *
body = Box((0, 0.05, 0), (0.1, 0.1, 0.1), m=Material("#884422")).bone("body")
arm = Capsule((0.05, 0.08, 0), (0.15, 0.08, 0), 0.015).bone("arm_1", "arm_2")
MODEL = Model(union(body, arm, k=0.01), name="small", triangles=2000,
              bones=[Bone("body", (0, 0, 0)), Bone("arm_1", (0.05, 0.08, 0), parent="body"),
                     Bone("arm_2", (0.10, 0.08, 0), tip=(0.15, 0.08, 0), parent="arm_1")],
              animations=[Animation("Shake", 1.0, {"arm_1": {"rotate": wave((0, 0, 30), 1.0)},
                                                   "arm_2": {"rotate": [(0, (0, 0, 0)), (0.5, (0, 0, 40)), (1, (0, 0, 0))]}}),
                          Animation("Jump", 0.5, {"body": {"translate": lambda t: (0, 0.03 * math.sin(math.pi * t / 0.5), 0)}},
                                    loop=False)])
'''


def _glb(path):
    b = Path(path).read_bytes()
    jl = struct.unpack("<I", b[12:16])[0]
    js = json.loads(b[20:20 + jl])
    bin_ = b[20 + jl + 8:]

    def acc(i):
        a = js["accessors"][i]
        v = js["bufferViews"][a["bufferView"]]
        dt = {5126: np.float32, 5125: np.uint32, 5123: np.uint16, 5121: np.uint8}[a["componentType"]]
        k = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
        return np.frombuffer(bin_, dt, a["count"] * k, v["byteOffset"]).reshape(a["count"], k)
    return js, acc


def test_keyframes_pass_through_keys():
    a = Animation("x", 1.0, {"k": {"rotate": [(0, (0, 0, 0)), (0.4, (30, 0, 0), "ease_in"), (1.0, (0, 10, 0), "ease_in_out")]}},
                  loop=False, fps=10)
    I = Rig([Bone("k", (0, 0, 0))], [a])
    z, d = I.sample_at(a)
    v = d[(0, "rotate")]
    assert np.allclose(v[0], 0) and np.allclose(v[4], (30, 0, 0)) and np.allclose(v[-1], (0, 10, 0))
    assert v[2, 0] < 15   # ease_in: slow at the start


def test_quat_and_rest():
    for e in [(10, 20, 30), (-90, 0, 0), (170, -40, 5)]:
        q = _quat(_rot(*e))
        x, y, z, w = q
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        assert np.allclose(R, _rot(*e), atol=1e-9)
    I = Rig([Bone("a", (0, 1, 0)), Bone("b", (0, 2, 0), parent="a")])
    assert np.allclose(I.skin_matrices({}), np.eye(4))


def test_weights_chain_and_part():
    ns = {}
    exec(SMALL, ns)
    M = ns["MODEL"]
    I = M.rig
    V = np.array([[0, 0.05, 0.05], [0.08, 0.08, 0.015], [0.10, 0.08, 0.015], [0.14, 0.08, 0.015], [0.0, 0.1, 0.0]])
    J, W = I.weights([M.shape], V, 0.2)
    assert np.allclose(W.sum(1), 1, atol=1e-6)
    name = [k.name for k in I.bones]

    def dominant(i):
        return name[J[i, np.argmax(W[i])]]
    assert dominant(0) == "body" and dominant(4) == "body"
    assert dominant(1) == "arm_1" and dominant(3) == "arm_2"
    w2 = {name[J[2, s]]: W[2, s] for s in range(4) if W[2, s] > 0}
    assert abs(w2.get("arm_1", 0) - 0.5) < 0.1 and abs(w2.get("arm_2", 0) - 0.5) < 0.1   # blended at the joint


def test_mirror_label():
    right = Capsule((0.05, 0.1, 0), (0.15, 0.1, 0), 0.02).bone("arm_r", mirror=("_r", "_l")).mirror("x")
    bns = [Bone("root", (0, 0, 0)), Bone("arm_r", (0.05, 0.1, 0), parent="root")]
    bns += mirror_bones(bns)
    M = Model(union(Sphere((0, 0.1, 0), 0.06), right), bones=bns)
    I = M.rig
    J, W = I.weights([M.shape], np.array([[0.12, 0.1, 0.02], [-0.12, 0.1, 0.02]]), 0.3)
    name = [k.name for k in I.bones]
    assert name[J[0, np.argmax(W[0])]] == "arm_r" and name[J[1, np.argmax(W[1])]] == "arm_l"


def test_errors():
    for f, message in [
        (lambda: Model(Sphere((0, 0.1, 0), 0.1), bones=[Bone("a", (0, 0, 0)), Bone("a", (0, 1, 0))]), "unique"),
        (lambda: Model(Sphere((0, 0.1, 0), 0.1), bones=[Bone("a", (0, 0, 0), parent="missing")]), "parent"),
        (lambda: Model(Sphere((0, 0.1, 0), 0.1), bones=[Bone("a", (0, 0, 0))],
                       animations=[Animation("x", 1, {"b": {"rotate": (0, 0, 0)}})]), "not in the rig"),
        (lambda: Animation("x", 1, {"a": {"rotate": [(0.5, (0, 0, 0)), (0.2, (0, 0, 0))]}}), "increasing"),
    ]:
        try:
            f()
        except (ValueError, TypeError) as e:
            assert message in str(e), e
        else:
            raise AssertionError(f"expected an error: {message}")


def test_build_glb_skin_animation():
    from whittle.build import build
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "small.py").write_text(SMALL)
        assert build(d / "small.py", d / "c", "draft", lambda *a: None) == 0
        o = json.loads((d / "c" / "metrics.json").read_text())
        assert o["rig"]["bone"] == 3 and len(o["rig"]["animations"]) == 2
        js, acc = _glb(d / "c" / "model.glb")
        assert len(js["skins"]) == 1 and len(js["skins"][0]["joints"]) == 3
        assert [a["name"] for a in js["animations"]] == ["Shake", "Jump"]
        # every clip writes every channel that any clip animates
        assert all(len(a["channels"]) == 3 for a in js["animations"])
        p = js["meshes"][0]["primitives"][0]["attributes"]
        W = acc(p["WEIGHTS_0"])
        J = acc(p["JOINTS_0"])
        assert np.allclose(W.sum(1), 1, atol=1e-5) and J.max() < 3
        assert js["nodes"][0].get("skin") == 0
        ib = acc(js["skins"][0]["inverseBindMatrices"]).reshape(-1, 4, 4)
        assert np.allclose(ib[2][3, :3], [-0.10, -0.08, 0])   # column-major: translation sits in the last column


def test_rigless_glb_unchanged():
    from whittle.build import build
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "k.py").write_text("from whittle import *\nMODEL = Model(Sphere((0, 0.1, 0), 0.1), triangles=500)\n")
        assert build(d / "k.py", d / "c", "draft", lambda *a: None) == 0
        js, _ = _glb(d / "c" / "model.glb")
        assert "skins" not in js and "animations" not in js and "skin" not in js["nodes"][0]
        assert "JOINTS_0" not in js["meshes"][0]["primitives"][0]["attributes"]
        assert "rig" not in json.loads((d / "c" / "metrics.json").read_text())


if __name__ == "__main__":
    tests = [(k, v) for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("ok:", name)
        except Exception as e:  # noqa: BLE001
            failed += 1
            print("FAIL:", name, type(e).__name__, e)
    sys.exit(1 if failed else 0)
