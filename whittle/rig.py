"""Rig and animation: bones, part labels (Shape.bone), keyframe / procedural tracks, vertex weights,
forward kinematics (FK) and CPU skinning (for measurements). glTF writing lives in glb.py.

Rest-pose rule: every bone's rest rotation is the identity; its axes are the world axes. A bone pivots at its
`head`; `rotate=(x, y, z)` is in degrees about the parent's axes (world axes at rest), in the same order as
`Shape.rotate` (X first, then Y, then Z). A child bone rotates inside its parent's rotated frame (angles
accumulate along a curled chain)."""
from __future__ import annotations

import math

import numpy as np

from .shapes import F, FAR, DEFAULT, Shape, Transform, Mirror, _Single, _rot, _v, clear_memo


# ---------------------------------------------------------------- bone
class Bone:
    """A joint. name: unique name. head: joint point (pivot). tip: end of the bone (only used for weighting and
    display; defaults to the head of its only child). parent: name of the parent bone (None -> root).
    weight=False: this bone gets no vertex weights (control / root bone)."""

    def __init__(self, name, head, tip=None, parent=None, weight=True):
        self.name = str(name)
        self.head = np.asarray(_v(head), float)
        self.tip = None if tip is None else np.asarray(_v(tip), float)
        self.parent = None if parent is None else str(parent)
        self.weight = bool(weight)

    def __repr__(self):
        return f"Bone({self.name!r}, head={self.head.round(4).tolist()}, parent={self.parent!r})"


def mirror_bones(bones, names=("_r", "_l"), axis="x"):
    """Mirrored copies of bones built on the +x side: names[0] in a bone name becomes names[1], x is negated.
    The parent name is translated too (a parent without a mirror copy -- e.g. the spine -- stays as is)."""
    e = {"x": 0, "y": 1, "z": 2}[axis] if isinstance(axis, str) else int(axis)
    a, b = names
    out = []
    for k in bones:
        if a not in k.name:
            continue
        head = k.head.copy(); head[e] *= -1
        tip = None
        if k.tip is not None:
            tip = k.tip.copy(); tip[e] *= -1
        eb = k.parent.replace(a, b) if (k.parent and a in k.parent) else k.parent
        out.append(Bone(k.name.replace(a, b), head, tip, eb, k.weight))
    return out


# ---------------------------------------------------------------- part label
_MASK = set()   # ids of nested labels to leave out while computing weights


class BoneLabel(_Single):
    """Result of `shape.bone(...)`: leaves the SDF unchanged and only binds the part to bone(s).
    The label is dropped by pruning during meshing (zero extra cost)."""

    def __init__(self, c, bones, soft=None, transition=None, mirror=None):
        if not bones:
            raise ValueError("bone(): give at least one bone name")
        self.c = c
        self.bones = tuple(str(k) for k in bones)
        self.soft = None if soft is None else float(soft)
        self.transition = None if transition is None else float(transition)
        if mirror is not None and (len(mirror) != 2 or not all(isinstance(x, str) for x in mirror)):
            raise ValueError("bone(): mirror must be two name fragments, e.g. mirror=('_r', '_l')")
        self.mirror_names = None if mirror is None else (str(mirror[0]), str(mirror[1]))
        self.share_ = 0.0

    def distance(self, P):
        if id(self) in _MASK:
            return np.full(P.shape[1], FAR, F)
        return self.c.distance(P)

    def material(self, P):
        if id(self) in _MASK:
            d = np.full(P.shape[1], FAR, F)
            return d, np.broadcast_to(DEFAULT.as_array()[:, None], (5, P.shape[1])).copy()
        return self.c.material(P)

    def prune(self, lo, hi, band):
        return self.c.prune(lo, hi, band)


def _bone_method(self, *bones, soft=None, transition=None, mirror=None):
    """Binds the part to bone(s). One name: rigid part (entirely that bone). Several names: the weight is spread
    over the bones within the part (chain: tongue, tail, spine). soft: blend width at the seam with another part
    (m). transition: blend width at the chain joints (m). mirror=('_r', '_l'): bone names are translated on the
    half copied by mirror('x')."""
    if len(bones) == 1 and isinstance(bones[0], (list, tuple)):
        bones = tuple(bones[0])
    return BoneLabel(self, bones, soft, transition, mirror)


Shape.bone = _bone_method


def _children(s):
    for name, v in vars(s).items():
        if name in ("region", "exclude") or name.startswith("_"):
            continue
        if isinstance(v, Shape):
            yield v
        elif isinstance(v, (list, tuple)):
            for x in v:
                if isinstance(x, Shape):
                    yield x


def collect_labels(roots):
    """BoneLabel nodes in the tree: [(label, path (transform nodes), ids of nested labels)].
    path: the coordinate-changing nodes (Transform, Mirror) from the root down to the label."""
    found, seen = [], set()

    def traverse(s, path, top, visited):
        if id(s) in visited:
            return
        visited = visited | {id(s)}
        if isinstance(s, BoneLabel):
            record = None
            if id(s) not in seen:
                seen.add(id(s))
                record = (s, list(path), set())
                found.append(record)
            for u in top:
                u[2].add(id(s))
            if record is not None:
                top = top + [record]
        if isinstance(s, (Transform, Mirror)):
            path = path + [s]
        for c in _children(s):
            traverse(c, path, top, visited)

    for k in roots:
        traverse(k, [], [], set())
    return found


def _to_local(path, P):
    """Maps world points (3,N) into the label's coordinates; also returns the scale and the per-point mirror flag."""
    s = 1.0
    mirror = np.zeros(P.shape[1], bool)
    for d in path:
        if isinstance(d, Mirror):
            mirror ^= P[d.e] < 0
        P = d._local(P)
        if isinstance(d, Transform):
            s *= d.s
    return P, s, mirror


# ---------------------------------------------------------------- tracks (keyframe / procedural)
TRANSITIONS = ("smooth", "linear", "step", "ease_in", "ease_out", "ease_in_out")


def _ease(u, g):
    if g == "linear":
        return u
    if g == "step":
        return np.zeros_like(u)
    if g == "ease_in":
        return u ** 3
    if g == "ease_out":
        return 1 - (1 - u) ** 3
    if g == "ease_in_out":
        return u * u * (3 - 2 * u)
    raise ValueError(g)


def wave(amplitude, period, phase=0.0, base=0.0):
    """Procedural track: t -> base + amplitude * sin(2*pi * (t / period + phase)). amplitude/base are numbers or
    vectors (e.g. (12, 0, 4) for rotate). phase is in cycles (0.25 = a quarter period ahead)."""
    g = np.asarray(amplitude, float)
    b = np.asarray(base, float)

    def f(t):
        return b + g * math.sin(2 * math.pi * (t / period + phase))
    return f


class _Track:
    def __init__(self, definition, size, duration, loop, name):
        self.size, self.duration, self.loop, self.name = size, duration, loop, name
        self.fn = None
        self.const = None
        if callable(definition):
            self.fn = definition
            return
        if isinstance(definition, (list,)) and definition and isinstance(definition[0], (list, tuple)) and len(definition[0]) >= 2 \
                and np.ndim(definition[0][0]) == 0:
            ts, vs, gs = [], [], []
            for e in definition:
                if len(e) not in (2, 3):
                    raise ValueError(f"{name}: a key must be (t, value) or (t, value, transition): {e!r}")
                ts.append(float(e[0]))
                vs.append(self._value(e[1]))
                g = e[2] if len(e) == 3 else "smooth"
                if g not in TRANSITIONS:
                    raise ValueError(f"{name}: unknown transition {g!r}; must be one of {TRANSITIONS}")
                gs.append(g)
            ts = np.array(ts)
            if np.any(np.diff(ts) <= 0):
                raise ValueError(f"{name}: key times must be increasing")
            if ts[0] < -1e-9 or ts[-1] > duration + 1e-9:
                raise ValueError(f"{name}: key times must lie in 0..{duration}")
            self.ts, self.vs, self.gs = ts, np.array(vs), gs
            return
        self.const = self._value(definition)

    def _value(self, v):
        a = np.asarray(v, float).reshape(-1)
        if a.size == 1 and self.size == 3:
            a = np.repeat(a, 3)
        if a.size != self.size:
            raise ValueError(f"{self.name}: expected a value with {self.size} components: {v!r}")
        return a

    def sample_at(self, times):
        n = len(times)
        if self.const is not None:
            return np.tile(self.const, (n, 1))
        if self.fn is not None:
            return np.array([self._value(self.fn(float(t))) for t in times])
        ts, vs, gs = self.ts, self.vs, self.gs
        out = np.empty((n, self.size))
        k = len(ts)
        looping = self.loop and k >= 2 and abs(ts[0]) < 1e-9 and abs(ts[-1] - self.duration) < 1e-9
        # Hermite tangents (Catmull-Rom, uneven spacing)
        m = np.zeros_like(vs)
        for i in range(k):
            if 0 < i < k - 1:
                m[i] = (vs[i + 1] - vs[i - 1]) / (ts[i + 1] - ts[i - 1])
            elif looping and k >= 3:
                # loop: the first and last key are the same point; neighbours wrap around
                a, ta = vs[-2], ts[-2] - self.duration
                b, tb = vs[1], ts[1] + self.duration
                m[i] = (b - a) / (tb - ta)
        for j, t in enumerate(times):
            if t <= ts[0]:
                out[j] = vs[0]
                continue
            if t >= ts[-1]:
                out[j] = vs[-1]
                continue
            i = int(np.searchsorted(ts, t, side="right") - 1)
            t0, t1 = ts[i], ts[i + 1]
            h = t1 - t0
            u = (t - t0) / h
            g = gs[i + 1]          # the transition says HOW this key is reached (from the previous key to this one)
            if g == "smooth":
                u2, u3 = u * u, u * u * u
                out[j] = ((2 * u3 - 3 * u2 + 1) * vs[i] + (u3 - 2 * u2 + u) * h * m[i]
                          + (-2 * u3 + 3 * u2) * vs[i + 1] + (u3 - u2) * h * m[i + 1])
            else:
                e = float(_ease(np.array(u), g))
                out[j] = vs[i] + (vs[i + 1] - vs[i]) * e
        return out


class Animation:
    """An animation clip defined in code.

    name     : clip name (a button in the viewer, the clip name in the game engine)
    duration : seconds
    tracks   : {bone_name: {"rotate": track, "translate": track, "scale": track}}
               track = [(t, value), (t, value, transition), ...]  keyframes (t in seconds); transition is the
                                                    arrival curve into that key:
                                                    smooth|linear|step|ease_in|ease_out|ease_in_out
                     | lambda t: value              procedural (wave(...) works too)
                     | value                        constant
               rotate: (x, y, z) degrees (relative to rest), translate: (x, y, z) m offset (relative to rest),
               scale: number or (sx, sy, sz)
    loop     : True -> repeating clip (walk, idle); False -> one-shot (bite, death)
    fps      : sampling rate (written to glTF as linear keys at this rate)
    """

    def __init__(self, name, duration, tracks, loop=True, fps=30):
        self.name = str(name)
        self.duration = float(duration)
        if self.duration <= 0:
            raise ValueError(f"Animation {name}: duration must be > 0")
        self.loop = bool(loop)
        self.fps = int(fps)
        if not isinstance(tracks, dict) or not tracks:
            raise TypeError(f"Animation {name}: tracks must be a dict {{bone: {{'rotate': ...}}}}")
        self.tracks = {}
        for bone, paths in tracks.items():
            if not isinstance(paths, dict):
                raise TypeError(f"Animation {name}: tracks[{bone!r}] must be a dict {{'rotate'/'translate'/'scale': track}}")
            for path, definition in paths.items():
                if path not in ("rotate", "translate", "scale"):
                    raise ValueError(f"Animation {name}: {bone}.{path}: only rotate/translate/scale")
                self.tracks[(str(bone), path)] = _Track(definition, 3, self.duration, self.loop, f"{name}/{bone}.{path}")

    def times(self):
        n = max(2, int(round(self.duration * self.fps)) + 1)
        return np.linspace(0.0, self.duration, n)


# ---------------------------------------------------------------- math
def _quat(R):
    """3x3 rotation -> (x, y, z, w)."""
    m = R
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = 0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        w, x, y, z = (m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        w, x, y, z = (m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        w, x, y, z = (m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s
    q = np.array([x, y, z, w])
    return q / np.linalg.norm(q)


def _smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _part_distance(P, a, b):
    """Distance from points P (n,3) to the segment a->b, and the segment parameter t (0..1)."""
    ab = b - a
    L2 = float(ab @ ab)
    if L2 < 1e-16:
        return np.linalg.norm(P - a, axis=1), np.zeros(len(P))
    t = np.clip((P - a) @ ab / L2, 0.0, 1.0)
    return np.linalg.norm(P - (a + t[:, None] * ab), axis=1), t


# ---------------------------------------------------------------- rig
class Rig:
    """Validates Model(bones=..., animations=...) and hands it to the compiler."""

    def __init__(self, bones, animations=()):
        bones = list(bones)
        for k in bones:
            if not isinstance(k, Bone):
                raise TypeError(f"bones list contains a non-Bone item: {k!r}")
        names = [k.name for k in bones]
        if len(set(names)) != len(names):
            dupes = sorted({a for a in names if names.count(a) > 1})
            raise ValueError(f"bone names must be unique: {dupes}")
        lookup = {k.name: k for k in bones}
        for k in bones:
            if k.parent is not None and k.parent not in lookup:
                raise ValueError(f"bone {k.name!r}: parent {k.parent!r} is not defined")
        # parents first (topological order); cycle check
        order, state = [], {}

        def visit(k, path=()):
            if state.get(k.name) == 2:
                return
            if k.name in path:
                raise ValueError(f"cycle in the bone hierarchy: {' -> '.join(path + (k.name,))}")
            if k.parent is not None:
                visit(lookup[k.parent], path + (k.name,))
            state[k.name] = 2
            order.append(k)
        for k in bones:
            visit(k)
        self.bones = order
        self.index = {k.name: i for i, k in enumerate(order)}
        self.parent = np.array([-1 if k.parent is None else self.index[k.parent] for k in order])
        self.head = np.array([k.head for k in order])
        # local rest translation (just the world offset, since the rest rotation is the identity)
        self.local = np.array([k.head - (self.head[p] if p >= 0 else 0) for k, p in zip(order, self.parent)])
        child = {i: [] for i in range(len(order))}
        for i, p in enumerate(self.parent):
            if p >= 0:
                child[int(p)].append(i)
        self.child = child
        tip = []
        for i, k in enumerate(order):
            if k.tip is not None:
                tip.append(k.tip)
            elif len(child[i]) == 1:
                tip.append(self.head[child[i][0]])
            else:
                tip.append(k.head.copy())
        self.tip = np.array(tip)
        self.animations = list(animations)
        a_names = []
        for a in self.animations:
            if not isinstance(a, Animation):
                raise TypeError(f"animations list contains a non-Animation item: {a!r}")
            for (bone, _path) in a.tracks:
                if bone not in self.index:
                    raise ValueError(f"Animation {a.name!r}: bone {bone!r} is not in the rig (have: {list(self.index)})")
            a_names.append(a.name)
        if len(set(a_names)) != len(a_names):
            raise ValueError("animation names must be unique")

    # ------------------------------------------------------------ pose
    def local_matrices(self, value):
        """value: {(bone_i, path): (3,)} -> (n,4,4) local matrices."""
        n = len(self.bones)
        M = np.tile(np.eye(4), (n, 1, 1))
        for i in range(n):
            r = value.get((i, "rotate"))
            t = value.get((i, "translate"))
            s = value.get((i, "scale"))
            R = _rot(*r) if r is not None else np.eye(3)
            S = np.diag(s) if s is not None else np.eye(3)
            M[i, :3, :3] = R @ S
            M[i, :3, 3] = self.local[i] + (t if t is not None else 0)
        return M

    def world(self, local):
        W = np.empty_like(local)
        for i, p in enumerate(self.parent):
            W[i] = local[i] if p < 0 else W[p] @ local[i]
        return W

    def skin_matrices(self, value):
        W = self.world(self.local_matrices(value))
        IB = np.tile(np.eye(4), (len(W), 1, 1))
        IB[:, :3, 3] = -self.head
        return W @ IB

    # ------------------------------------------------------------ animation sampling
    def channels(self):
        """(bone, path) pairs animated by any clip: every clip writes all of them (so poses don't leak across clip
        switches; game engines may leave a bone that a clip doesn't animate in its last pose)."""
        k = set()
        for a in self.animations:
            for (bone, path) in a.tracks:
                k.add((self.index[bone], path))
        return sorted(k)

    def sample_at(self, a):
        """Samples a clip: times (N,), {(i, path): (N,3)} values relative to rest."""
        z = a.times()
        out = {}
        for (i, path) in self.channels():
            track = a.tracks.get((self.bones[i].name, path))
            if track is None:
                out[(i, path)] = np.tile(np.ones(3) if path == "scale" else np.zeros(3), (len(z), 1))
            else:
                out[(i, path)] = track.sample_at(z)
        return z, out

    def gltf_animations(self):
        """For glb.write: [{name, duration, loop, time, channels: [(joint, 'rotation'|'translation'|'scale', (N,k))]}]"""
        clips = []
        for a in self.animations:
            z, d = self.sample_at(a)
            chans = []
            for (i, path), v in d.items():
                if path == "rotate":
                    q = np.array([_quat(_rot(*e)) for e in v])
                    for j in range(1, len(q)):       # shortest path: keep the quaternion sign continuous
                        if q[j] @ q[j - 1] < 0:
                            q[j] = -q[j]
                    chans.append((i, "rotation", q))
                elif path == "translate":
                    chans.append((i, "translation", self.local[i] + v))
                else:
                    chans.append((i, "scale", v))
            clips.append({"name": a.name, "duration": a.duration, "loop": a.loop, "time": z, "channels": chans})
        return clips

    def pose(self, a, t):
        """Skin matrices of the clip at time t (for CPU measurements)."""
        z, d = self.sample_at(a)
        j = int(np.argmin(np.abs(z - t)))
        return self.skin_matrices({k: v[j] for k, v in d.items()})

    # ------------------------------------------------------------ weights
    def weights(self, roots, V, L, log=None):
        """V (n,3) world vertices -> (joints (n,4) uint16, weights (n,4) float32).

        With labelled parts: every vertex binds to the nearest labelled part (SDF); where the distance difference
        between two parts is below 'soft' the weights are blended (seam). In a multi-bone part the weight is
        spread along the bone chain (arc length) with a 'transition'-wide blend at each joint. Without labels:
        distance to the bone segments."""
        n, nb = len(V), len(self.bones)
        labels = collect_labels(roots)
        A = np.zeros((n, nb))
        for e, _, _ in labels:
            for name in e.bones:
                if name not in self.index:
                    raise ValueError(f"bone({name!r}): no bone with this name (have: {list(self.index)})")
                if e.mirror_names and e.mirror_names[0] in name and name.replace(*e.mirror_names) not in self.index:
                    raise ValueError(f"bone({name!r}, mirror={e.mirror_names}): mirror bone {name.replace(*e.mirror_names)!r} is missing "
                                     "(add it with mirror_bones)")
        if not labels:
            candidates = [i for i, k in enumerate(self.bones) if k.weight] or list(range(nb))
            A[:, candidates] = self._euclid(V, candidates, 0.04 * L)
        else:
            P = len(labels)
            D = np.empty((n, P))
            mirror = np.zeros((n, P), bool)
            Vt = np.ascontiguousarray(V.T.astype(F))
            for j, (e, path, inner) in enumerate(labels):
                _MASK.clear()
                _MASK.update(inner)
                try:
                    for b in range(0, n, 32768):
                        Q, s, flip = _to_local(path, Vt[:, b:b + 32768])
                        D[b:b + 32768, j] = e.c.distance(np.ascontiguousarray(Q)) * s
                        mirror[b:b + 32768, j] = flip
                        clear_memo()
                finally:
                    _MASK.clear()
            D = np.where(np.isfinite(D), D, FAR)
            dmin = D.min(1, keepdims=True)
            soft = np.array([e.soft if e.soft is not None else 0.012 * L for e, _, _ in labels])
            pa = _smooth(1.0 - (D - dmin) / np.maximum(soft, 1e-9)[None, :])
            pa /= np.maximum(pa.sum(1, keepdims=True), 1e-12)
            for j, (e, _, _) in enumerate(labels):
                m = pa[:, j] > 1e-4
                if not m.any():
                    continue
                for mirrored in (False, True):
                    mm = m & (mirror[:, j] == mirrored)
                    if not mm.any():
                        continue
                    names = e.bones
                    if mirrored and e.mirror_names:
                        names = tuple(a.replace(*e.mirror_names) if e.mirror_names[0] in a else a for a in names)
                    idx = [self.index[a] for a in names]
                    if len(idx) == 1:
                        A[mm, idx[0]] += pa[mm, j]
                    else:
                        A[np.ix_(mm, idx)] += pa[mm, j][:, None] * self._chain(V[mm], idx, e.transition)
        return self._first_four(A)

    def _euclid(self, V, idx, transition):
        d = np.stack([_part_distance(V, self.head[i], self.tip[i])[0] for i in idx], 1)
        a = _smooth(1.0 - (d - d.min(1, keepdims=True)) / max(transition, 1e-9))
        return a / np.maximum(a.sum(1, keepdims=True), 1e-12)

    def _chain(self, V, idx, transition):
        """Along the arc length if the bones form a parent-child chain, otherwise by distance to the bone segments."""
        chain = all(self.parent[idx[i]] == idx[i - 1] for i in range(1, len(idx)))
        if not chain:
            lens = [np.linalg.norm(self.tip[i] - self.head[i]) for i in idx]
            g = transition if transition is not None else 0.5 * max(min([u for u in lens if u > 0] or [0.02]), 1e-4)
            return self._euclid(V, idx, g)
        pts = [self.head[i] for i in idx]
        last_tip = self.tip[idx[-1]]
        if np.linalg.norm(last_tip - pts[-1]) > 1e-9:
            pts.append(last_tip)
        pts = np.array(pts)
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        cum = np.concatenate([[0], np.cumsum(seg)])
        best = np.full(len(V), np.inf)
        s = np.zeros(len(V))
        for j in range(len(pts) - 1):
            d, t = _part_distance(V, pts[j], pts[j + 1])
            m = d < best
            best[m] = d[m]
            s[m] = cum[j] + t[m] * seg[j]
        joint = cum[1:len(idx)]            # heads of the 2nd, 3rd, ... bone
        lens = np.diff(np.concatenate([[0], joint, [cum[-1] if len(pts) > len(idx) else np.inf]]))
        g = transition if transition is not None else 0.6 * float(np.min(lens[np.isfinite(lens) & (lens > 0)], initial=0.05))
        g = max(g, 1e-4)
        # partition: differences of the step functions S(s - joint) (they sum to 1)
        S = np.ones((len(V), len(idx) + 1))
        S[:, len(idx)] = 0.0
        for k, sj in enumerate(joint):
            S[:, k + 1] = _smooth((s - sj) / g + 0.5)
        return S[:, :-1] - S[:, 1:]

    @staticmethod
    def _first_four(A):
        n, nb = A.shape
        k = min(4, nb)
        if nb > 4:
            idx = np.argpartition(-A, 3, axis=1)[:, :4]
        else:
            idx = np.tile(np.arange(nb), (n, 1))
        w = np.take_along_axis(A, idx, 1)
        w[w < 2e-3] = 0.0
        tot = w.sum(1, keepdims=True)
        empty = tot[:, 0] <= 0
        if empty.any():   # a vertex that fell into no part (shouldn't happen): give it to the first bone
            w[empty] = 0.0
            w[empty, 0] = 1.0
            idx[empty, 0] = 0
            tot = w.sum(1, keepdims=True)
        w = w / tot
        J = np.zeros((n, 4), np.uint16)
        W = np.zeros((n, 4), np.float32)
        J[:, :k] = idx
        W[:, :k] = w
        # zero-weight slots point at joint 0 (glTF: unused slots carry weight 0)
        J[W == 0] = 0
        # make the float32 sum exactly 1: add the residual to the largest weight
        diff = 1.0 - W.sum(1, dtype=np.float64)
        top_w = np.argmax(W, 1)
        W[np.arange(n), top_w] += diff.astype(np.float32)
        return J, W

    # ------------------------------------------------------------ measurement
    def stretch(self, V, Fc, J, W, frame=24):
        """Per clip, the edge length ratio (posed / rest): the largest stretch and the strongest squash.
        A connected mesh cannot tear under LBS; what looks like a tear is extreme stretching at a seam."""
        e = np.concatenate([Fc[:, [0, 1]], Fc[:, [1, 2]], Fc[:, [2, 0]]])
        e = np.unique(np.sort(e, 1), axis=0)
        L0 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
        keep = L0 > 1e-7
        e, L0 = e[keep], L0[keep]
        Vh = np.concatenate([V, np.ones((len(V), 1))], 1)
        clips = []
        for a in self.animations:
            z, d = self.sample_at(a)
            choice = np.unique(np.linspace(0, len(z) - 1, min(frame, len(z))).round().astype(int))
            max_s, min_s, t_g = 1.0, 1.0, 0.0
            stretched = 0.0
            for j in choice:
                M = self.skin_matrices({k: v[j] for k, v in d.items()})
                Vp = np.zeros((len(V), 3))
                for s in range(4):
                    Vp += W[:, s, None] * np.einsum("nij,nj->ni", M[J[:, s]][:, :3, :], Vh)
                r = np.linalg.norm(Vp[e[:, 0]] - Vp[e[:, 1]], axis=1) / L0
                if r.max() > max_s:
                    max_s, t_g = float(r.max()), float(z[j])
                min_s = min(min_s, float(r.min()))
                stretched = max(stretched, float((r > 2.0).mean() * 100))
            clips.append({"name": a.name, "duration": a.duration, "loop": a.loop, "stretch_max": round(max_s, 2),
                          "stretch_t": round(t_g, 3), "squash_max": round(min_s, 2),
                          "stretched_edge_pct": round(stretched, 2)})
        return clips
