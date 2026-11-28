"""Sparse sampling: per-cell pruned SDF evaluation and brick-by-brick marching cubes.

No dense 3D grid is kept. The bricks (B^3 voxels) that may touch the surface are found, each brick is sampled
with its own pruned SDF tree and run through marching cubes on its own; vertices are welded by grid-edge id.
Memory scales with surface area, not volume.
"""
from __future__ import annotations

import math
import os

import numpy as np
from skimage.measure import marching_cubes

from .shapes import F, FAR, clear_memo

def _T(Q):
    """From (n,3+) row layout to the (3,n) column layout the SDF expects."""
    return np.ascontiguousarray(Q[:, :3].T)


_TETRA = np.array([[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]], F)


class _OrderedPool:
    """A thread pool was measured and lost (GIL contention on small numpy ops, 20x sys time with 4 threads).
    Runs sequentially; the interface is kept so a process pool can be dropped in later."""

    @staticmethod
    def map(fn, it):
        return map(fn, it)


def pool():
    return _OrderedPool


def pruned(root, i, j, k, cell, pad, band):
    """Pruned node for cell (i,j,k); cached on the root (the same grid is never pruned twice)."""
    from .shapes import TEXTURE_MODE
    ob = root.__dict__.setdefault("_pruning", {})
    ck = (cell, pad, band, TEXTURE_MODE[0], i, j, k)
    try:
        return ob[ck]
    except KeyError:
        lo = np.array([i, j, k], np.float64) * cell - pad
        hi = (np.array([i, j, k], np.float64) + 1) * cell + pad
        d = root.prune(lo.astype(F), hi.astype(F), band)
        if len(ob) > 200_000:
            ob.clear()
        ob[ck] = d
        return d


def in_cells(root, P, cell, pad, band, fn, part=65536):
    """Splits the points P into cubes of size 'cell' on a global grid and calls fn(node_or_None, P_sub) with the
    pruned tree of each cube. fn returns an (n, ...) array."""
    P = np.ascontiguousarray(P, dtype=F)
    n = len(P)
    if n == 0:
        return fn(None, P)
    cell = float(cell)
    ijk = np.floor(P[:, :3] / cell).astype(np.int64)  # first 3 columns are the position; extra columns are passed to fn
    o = ijk.min(axis=0)
    q = ijk - o
    m = q.max(axis=0) + 1
    key = (q[:, 0] * m[1] + q[:, 1]) * m[2] + q[:, 2]
    order = np.argsort(key, kind="stable")
    ks = key[order]
    bound = np.nonzero(np.diff(ks))[0] + 1
    starts = np.concatenate([[0], bound])
    stops = np.concatenate([bound, [n]])
    # split large cells into slices of 'part' points (memory and load balancing)
    sizes = stops - starts
    if sizes.max() > part:
        bb, ee = [], []
        for b, e in zip(starts, stops):
            for i in range(b, e, part):
                bb.append(i)
                ee.append(min(i + part, e))
        starts, stops = np.array(bb), np.array(ee)
    pad, band = float(pad), float(band)

    def one(b, e):
        idx = order[b:e]
        c = ijk[idx[0]]
        node = pruned(root, int(c[0]), int(c[1]), int(c[2]), cell, pad, band)
        if len(idx) <= part:
            r = fn(node, P[idx])
            clear_memo()
            return idx, r
        # split a large cell: keeps memory per worker bounded
        rs = []
        for i in range(0, len(idx), part):
            rs.append(fn(node, P[idx[i:i + part]]))
            clear_memo()
        return idx, np.concatenate(rs)

    idx0, r0 = one(starts[0], stops[0])
    out = np.empty((n,) + r0.shape[1:], r0.dtype)
    out[idx0] = r0
    groups = list(zip(starts[1:], stops[1:]))
    if not groups:
        return out
    # split the work into ~32 chunks
    step = max(1, len(groups) // 32)
    parts = [groups[i:i + step] for i in range(0, len(groups), step)]

    def job(pc):
        for b, e in pc:
            idx, r = one(b, e)
            out[idx] = r

    list(pool().map(job, parts))
    return out


def distance(root, P, cell, band):
    def fn(d, Q):
        if d is None:
            return np.full(len(Q), FAR, F)
        return d.distance(_T(Q)).astype(F)
    return in_cells(root, P, cell, 0.0, band, fn)


def distance_grad(root, P, cell, band, eps):
    """(d, unit normal). Four-point tetrahedral difference."""
    eps = F(eps)

    def fn(node, Q):
        n = len(Q)
        if node is None:
            out = np.zeros((n, 4), F)
            out[:, 0] = FAR
            out[:, 2] = 1
            return out
        X = np.concatenate([Q[None, :, :]] + [(Q + k * eps)[None] for k in _TETRA], axis=0).reshape(-1, 3)
        v = node.distance(_T(X)).reshape(5, n)
        g = (_TETRA[:, None, :] * v[1:, :, None]).sum(axis=0)
        g /= np.maximum(np.linalg.norm(g, axis=1, keepdims=True), F(1e-12))
        return np.concatenate([v[0][:, None], g], axis=1).astype(F)

    r = in_cells(root, P, cell, 2 * eps, band, fn)
    return r[:, 0], r[:, 1:]


def material(root, P, cell, band):
    from .shapes import DEFAULT

    def fn(d, Q):
        if d is None:
            return np.broadcast_to(DEFAULT.as_array(), (len(Q), 5)).astype(F)
        return np.ascontiguousarray(d.material(_T(Q))[1].T).astype(F)
    return in_cells(root, P, cell, 0.0, band, fn)


def snap_to_surface(root, P, h, step=3):
    """Moves the points onto the zero surface with Newton steps (step length capped at 2h)."""
    P = P.astype(F).copy()
    cell = 32 * h
    for _ in range(step):
        d, g = distance_grad(root, P, cell, 4 * h, h * 0.25)
        d = np.clip(d, -2 * h, 2 * h)
        P -= d[:, None] * g
    return P


# ---------------------------------------------------------------- brick marching cubes
def bricks(root, h, B, lo, hi):
    """Returns the bricks that may touch the surface: (brick indices (K,3), bricks per axis)."""
    nb = np.maximum(1, np.ceil((hi - lo) / (h * B)).astype(np.int64))
    ii = np.stack(np.meshgrid(*[np.arange(k) for k in nb], indexing="ij"), -1).reshape(-1, 3)
    center = (lo + (ii + 0.5) * (B * h)).astype(F)
    half = math.sqrt(3) * B * h * 0.5
    threshold = 1.5 * half + 2 * h
    d = distance(root, center, 4 * B * h, threshold)
    active = np.abs(d) < threshold
    return ii[active], nb


def extract_surface(root, h, B=24, lo=None, hi=None, counter=None):
    """Sparse brick MC. Returns V (n,3) float64 world coordinates and Fc (m,3) int64."""
    klo, khi = root.bounds()
    # offset the grid by irrational fractions so axis/45-degree aligned planes never pass exactly through grid points
    lo = np.asarray(klo if lo is None else lo, float) - 3 * h + np.array([0.3719, 0.2113, 0.4471]) * h
    hi = np.asarray(khi if hi is None else hi, float) + 3 * h
    if np.any(hi - lo > 50) or not np.all(np.isfinite(hi - lo)):
        raise ValueError("Model is unbounded or too large (>50 m). Bound Plane/Complement with intersect().")
    brk, nb = bricks(root, h, B, lo, hi)
    local = np.stack(np.meshgrid(*[np.arange(B + 1)] * 3, indexing="ij"), -1).reshape(-1, 3).astype(np.float64)
    band = F(3 * h)
    epsv = F(h * 1e-3)
    # sub-blocks inside a brick: points of sub-blocks far from the surface are not evaluated but filled with the
    # sub-block centre value (the sign is right)
    S = B // 4 if B % 4 == 0 else B
    nS = B // S
    ix = np.arange(B + 1)
    a0 = np.clip(ix // S, 0, nS - 1)
    a1 = np.clip((ix - 1) // S, 0, nS - 1)
    gi = local.astype(np.int64)
    combo = [(A[gi[:, 0]], Bx[gi[:, 1]], C[gi[:, 2]]) for A in (a0, a1) for Bx in (a0, a1) for C in (a0, a1)]
    combo_flat = np.stack([(a * nS + b) * nS + c for a, b, c in combo])  # (8, n) sub-block indices
    # combinations away from block borders repeat; reduce to unique columns
    combo_flat = np.unique(combo_flat, axis=0)
    scenter = (np.stack(np.meshgrid(*[np.arange(nS)] * 3, indexing="ij"), -1).reshape(-1, 3) * S + S / 2.0)
    near_thresh = F(math.sqrt(3) * S * h * 0.5 * 1.5 + 2 * h)

    def brick(t):
        o = (lo + t * B * h).astype(F)
        b_lo, b_hi = o, o + F(B * h)
        node = root.prune(b_lo - band, b_hi + band, band)
        if node is None:
            return None, 0
        # coordinates from the global index: points shared by neighbouring bricks are bit-identical
        Pt = np.ascontiguousarray(((lo + (local + t * B) * h).astype(F)).T)
        if nS > 1:
            dc = node.distance(_T((lo + (scenter + t * B) * h).astype(F))).reshape(nS, nS, nS)
            near = np.abs(dc) < near_thresh
            if not near.any():
                return None, len(dc.reshape(-1))
            mask = near.reshape(-1)[combo_flat].any(axis=0)
            a, b, c = combo[0]
            val = dc[a, b, c].astype(F)
            val[mask] = node.distance(np.ascontiguousarray(Pt[:, mask]))
            clear_memo()
            n = int(mask.sum()) + nS ** 3
        else:
            val = node.distance(Pt)
            n = len(val)
            clear_memo()
        if val.min() >= 0 or val.max() <= 0:
            return None, n
        # no exact zeros at grid points, so welding by edge id stays robust
        val = np.where(np.abs(val) < epsv, np.where(val > 0, epsv, -epsv), val)  # exact 0 counts as inside
        try:
            v, f, _, _ = marching_cubes(val.reshape(B + 1, B + 1, B + 1), 0.0, allow_degenerate=False)
        except (ValueError, RuntimeError):
            return None, n
        if len(f) == 0:
            return None, n
        return (v.astype(np.float64) + t * B, f.astype(np.int64)), n

    def group(ts):
        return [brick(t) for t in ts]

    step = max(1, len(brk) // 48)
    results = []
    for r in pool().map(group, [brk[i:i + step] for i in range(0, len(brk), step)]):
        results.extend(r)
    Vs, Fs = [], []
    nv = 0
    sample = 0
    for r, n in results:
        sample += n
        if r is None:
            continue
        Vs.append(r[0])
        Fs.append(r[1] + nv)
        nv += len(r[0])
    if counter is not None:
        counter["sample"] = counter.get("sample", 0) + sample
        counter["brick"] = counter.get("brick", 0) + len(brk)
    if not Vs:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    Vg = np.concatenate(Vs)
    Fc = np.concatenate(Fs)
    # weld by grid-edge id
    r = np.round(Vg)
    on_grid = np.abs(Vg - r) < 1e-4
    code = np.where(on_grid, 2 * r, 2 * np.floor(Vg) + 1).astype(np.int64)
    code -= code.min(axis=0)
    m = code.max(axis=0) + 1
    key = (code[:, 0] * m[1] + code[:, 1]) * m[2] + code[:, 2]
    _, first, inv = np.unique(key, return_index=True, return_inverse=True)
    V = lo + Vg[first] * h
    Fc = inv[Fc]
    # drop triangles that became degenerate after welding
    good = (Fc[:, 0] != Fc[:, 1]) & (Fc[:, 1] != Fc[:, 2]) & (Fc[:, 0] != Fc[:, 2])
    Fc = Fc[good]
    # orientation: outward-facing normals
    a, b, c = V[Fc[:, 0]], V[Fc[:, 1]], V[Fc[:, 2]]
    volume = np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0
    if volume < 0:
        Fc = Fc[:, ::-1].copy()
    return V, Fc
