"""Mesh operations: simplification, surface snapping, hard-edge splitting, components, thickness, tangents."""
from __future__ import annotations

import numpy as np
import fast_simplification
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from . import sampling as smp
from . import qem
from .shapes import F

# max two-sided surface deviation after simplification, relative to mesh size; above it the fallbacks are tried
DEVIATION_LIMIT = 0.02


def simplify(V, Fc, target, h=None, info=None):
    """Quadric simplification: regularised QEM first (qem.simplify_qem), then the two-sided surface
    deviation of the result against the input is measured. If the target was missed or the deviation
    exceeds 2% of the mesh size, fallback strategies (a greedier QEM order, fast_simplification) are tried
    as well; among the results that fit the budget the one with the smallest deviation wins. When info
    (dict) is given, the chosen path and its deviation (m) are written into it."""
    if len(Fc) <= target:
        if info is not None:
            info.update(path="none", deviation=(0.0, 0.0))
        return V, Fc
    L = max(float(np.ptp(V, axis=0).max()), 1e-12)
    candidates = []

    def attempt(name, fn):
        v, f = fn()
        v, f = clean(np.asarray(v, float), np.asarray(f, np.int64))
        s = qem.deviation(V, Fc, v, f) if len(f) else (np.inf, np.inf)
        candidates.append((len(f) > target * 1.05, s[1], name, v, f, s))
        return candidates[-1]

    a = attempt("qem", lambda: qem.simplify_qem(V, Fc, target))
    if a[0] or a[1] > DEVIATION_LIMIT * L:
        attempt("qem-greedy", lambda: qem.simplify_qem(V, Fc, target, frac=0.08))
        attempt("fs", lambda: _simplify_fs(V, Fc, target, h))
    candidates.sort(key=lambda t: (t[0], t[1]))
    _, _, name, v, f, s = candidates[0]
    if info is not None:
        info.update(path=name, deviation=s, tried=[(t[2], round(t[1] / L, 4)) for t in candidates])
    return v, f


def _simplify_fs(V, Fc, target, h=None):
    """The old path, kept as a fallback: fast_simplification. The library finds the collapse point with a
    3x3 solve whenever det != 0, so on flat/edge regions the point shoots far away (see the top of qem.py);
    hence fallback only.
    - The mesh is centred and scaled to ~100 units: the library's error threshold is absolute, so at metre
      scale collapses happened without respecting the error order (1 cm deviations in LOD2).
    - When h is given (raw marching cubes mesh) the vertices are jittered slightly along the surface: on the
      regular MC grid, collapses on flat faces get rejected as 'collinear' and stall (snap_to_surface puts
      the vertices back afterwards)."""
    if len(Fc) <= target:
        return V, Fc
    c = V.mean(0)
    norm_scale = 100.0 / max(float(np.ptp(V, axis=0).max()), 1e-9)
    VV = V - c
    if h:
        N = vertex_normals(V, Fc)
        # jitter is capped at 15% of the vertex's shortest edge (so small MC triangles don't flip)
        e = np.concatenate([Fc[:, [0, 1]], Fc[:, [1, 2]], Fc[:, [2, 0]]])
        el = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
        ev = np.concatenate([e[:, 0], e[:, 1]])
        el2 = np.concatenate([el, el])
        o = np.argsort(ev, kind="stable")
        ev, el2 = ev[o], el2[o]
        mn = np.full(len(V), np.inf)
        used, head = np.unique(ev, return_index=True)
        mn[used] = np.minimum.reduceat(el2, head)
        J = np.random.default_rng(7).uniform(-1, 1, size=V.shape)
        J -= N * np.sum(J * N, 1, keepdims=True)
        J *= (np.minimum(0.25 * h, 0.15 * mn) / np.maximum(np.linalg.norm(J, axis=1), 1e-12))[:, None]
        VV = VV + J
    v, f = (VV * norm_scale).astype(np.float32), Fc.astype(np.int32)
    rng = np.random.default_rng(11)
    for _ in range(5):
        v, f = fast_simplification.simplify(v, f, target_count=int(target), agg=7)
        if len(f) <= target * 1.05:
            break
        # stalled (axis-aligned regular strips count as 'collinear'): jitter along the surface by 5% of the
        # mean edge and retry; snap_to_surface undoes the deviation afterwards
        vv, ff = np.asarray(v, float), np.asarray(f, np.int64)
        N = vertex_normals(vv, ff)
        e = np.linalg.norm(vv[ff[:, 1]] - vv[ff[:, 0]], axis=1).mean()
        J = rng.uniform(-1, 1, vv.shape) * e * 0.05
        J -= N * np.sum(J * N, 1, keepdims=True)
        v, f = (vv + J).astype(np.float32), ff.astype(np.int32)
    v, f = clean(np.asarray(v, float) / norm_scale + c, np.asarray(f, np.int64))
    return v, f


def clean(V, Fc):
    good = (Fc[:, 0] != Fc[:, 1]) & (Fc[:, 1] != Fc[:, 2]) & (Fc[:, 0] != Fc[:, 2])
    Fc = Fc[good]
    used = np.unique(Fc)
    new = -np.ones(len(V), np.int64)
    new[used] = np.arange(len(used))
    return V[used], new[Fc]


def face_normals(V, Fc):
    n = np.cross(V[Fc[:, 1]] - V[Fc[:, 0]], V[Fc[:, 2]] - V[Fc[:, 0]])
    a = np.linalg.norm(n, axis=1)
    return n / np.maximum(a, 1e-20)[:, None], a * 0.5


def vertex_normals(V, Fc):
    fn, a = face_normals(V, Fc)
    n = np.zeros_like(V)
    for i in range(3):
        np.add.at(n, Fc[:, i], fn * a[:, None])
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)


def split_hard_edges(V, Fc, angle, face_dir=None):
    """Splits vertices where neighbouring faces meet at a crease sharper than 'angle' degrees.
    face_dir: per-face true surface normal (SDF gradient) used for grouping; when given, thin or flipped
    triangles in the mesh don't create false creases. Returns V2, F2, N2 (vertex normals), source (V2 -> V index)."""
    fn, area = face_normals(V, Fc)
    gdir = fn if face_dir is None else face_dir
    nV, nF = len(V), len(Fc)
    vert_v = Fc.reshape(-1)
    vert_f = np.repeat(np.arange(nF), 3)
    # vertex -> adjacent faces (CSR)
    order = np.argsort(vert_v, kind="stable")
    sorted_v = vert_v[order]
    sorted_f = vert_f[order]
    head = np.searchsorted(sorted_v, np.arange(nV + 1))
    deg = np.diff(head)
    # pair every (vertex, face) corner with all faces of that vertex
    ci = np.arange(len(vert_v))
    v_of = vert_v
    d = deg[v_of]
    pair_c = np.repeat(ci, d)
    ofs = np.arange(len(pair_c)) - np.repeat(np.cumsum(d) - d, d)
    pair_f = sorted_f[np.repeat(head[v_of], d) + ofs]
    face_c = vert_f[pair_c]
    cosa = np.cos(np.radians(angle))
    near = np.einsum("ij,ij->i", gdir[face_c], gdir[pair_f]) >= cosa
    w = (area[pair_f] * near)[:, None] * fn[pair_f]
    N = np.zeros((len(vert_v), 3))
    np.add.at(N, pair_c, w)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-20)
    # unique (vertex, quantised normal) -> new vertex
    q = np.round(N * 64).astype(np.int64) + 64
    key = ((vert_v * 129 + q[:, 0]) * 129 + q[:, 1]) * 129 + q[:, 2]
    _, first, inv = np.unique(key, return_index=True, return_inverse=True)
    source = vert_v[first]
    V2 = V[source]
    N2 = np.zeros((len(first), 3))
    np.add.at(N2, inv, N)
    N2 /= np.maximum(np.linalg.norm(N2, axis=1, keepdims=True), 1e-20)
    F2 = inv.reshape(-1, 3)
    return V2, F2, N2, source


def components(Fc, nV):
    """Face component labels (connected through shared vertices)."""
    i = np.concatenate([Fc[:, 0], Fc[:, 1], Fc[:, 2]])
    j = np.concatenate([Fc[:, 1], Fc[:, 2], Fc[:, 0]])
    A = coo_matrix((np.ones(len(i), np.int8), (i, j)), shape=(nV, nV))
    n, labels = connected_components(A, directed=False)
    return n, labels


def thickness(root, V, N, threshold, h):
    """Distance from each vertex inward (-N) until the ray leaves the solid; clamped at threshold."""
    V = V.astype(F)
    N = N.astype(F)
    t = np.full(len(V), F(0.75 * h))
    done = np.zeros(len(V), bool)
    depth = np.full(len(V), F(threshold))
    for _ in range(28):
        active = ~done
        if not active.any():
            break
        Q = V[active] - N[active] * t[active, None]
        d = smp.distance(root, Q, max(threshold * 2, 32 * h), threshold + 2 * h)
        exited = d >= 0
        idx = np.nonzero(active)[0]
        depth[idx[exited]] = t[idx[exited]]
        done[idx[exited]] = True
        t[idx[~exited]] += np.maximum(-d[~exited], F(0.3 * h))
        too_far = t > threshold
        done |= too_far
    return depth


def tangents(V, N, UV, Fc):
    p0, p1, p2 = V[Fc[:, 0]], V[Fc[:, 1]], V[Fc[:, 2]]
    w0, w1, w2 = UV[Fc[:, 0]], UV[Fc[:, 1]], UV[Fc[:, 2]]
    e1, e2 = p1 - p0, p2 - p0
    d1, d2 = w1 - w0, w2 - w0
    r = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    r = np.where(np.abs(r) < 1e-14, 1e-14, r)
    sd = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / r[:, None]
    td = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / r[:, None]
    T = np.zeros_like(V)
    Bt = np.zeros_like(V)
    for i in range(3):
        np.add.at(T, Fc[:, i], sd)
        np.add.at(Bt, Fc[:, i], td)
    T = T - N * np.sum(N * T, 1, keepdims=True)
    bad = np.linalg.norm(T, axis=1) < 1e-12
    if bad.any():  # arbitrary perpendicular vector
        a = np.where(np.abs(N[bad, 0:1]) < 0.9, np.array([[1.0, 0, 0]]), np.array([[0, 1.0, 0]]))
        T[bad] = np.cross(N[bad], a)
    T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-20)
    w = np.where(np.sum(np.cross(N, T) * Bt, 1) < 0, -1.0, 1.0)
    return np.concatenate([T, w[:, None]], 1)


def sharpen(root, V, Fc, h, passes=1, lam=0.08):
    """Snaps a marching cubes mesh onto sharp edges (dual-contouring style QEF over 1-ring tangent planes).

    For each vertex, solves for the point closest to the SDF tangent planes of its neighbours; on a single
    smooth face the vertex stays put, near an edge/corner it slides onto the sharp edge/corner. Step <= 0.6h."""
    V = V.astype(np.float64).copy()
    n = len(V)
    # undirected edges (each counted in both directions)
    e = np.concatenate([Fc[:, [0, 1]], Fc[:, [1, 2]], Fc[:, [2, 0]]]).astype(np.int32)
    e = np.unique(np.sort(e, axis=1), axis=0)
    a = np.concatenate([e[:, 0], e[:, 1]])
    b = np.concatenate([e[:, 1], e[:, 0]])
    del e
    for _ in range(passes):
        d, g = smp.distance_grad(root, V.astype(F), 32 * h, 4 * h, h * 0.1)
        P = (V - np.clip(d, -2 * h, 2 * h)[:, None].astype(np.float64) * g).astype(F)
        nd = np.einsum("ij,ij->i", g, P).astype(F)
        # ignore the opposite wall's plane (thin grooves/rivets): only neighbours facing the same way
        w = (np.einsum("ij,ij->i", g[a], g[b]) > 0.1).astype(F)
        nbr_count = np.bincount(a, weights=w, minlength=n) + 1.0
        gb = g[b]
        A = np.empty((n, 3, 3))
        B = np.empty((n, 3))
        for i in range(3):
            B[:, i] = np.bincount(a, weights=w * gb[:, i] * nd[b], minlength=n) + g[:, i] * nd
            for j in range(i, 3):
                A[:, i, j] = np.bincount(a, weights=w * gb[:, i] * gb[:, j], minlength=n) + g[:, i] * g[:, j]
                A[:, j, i] = A[:, i, j]
        del gb, w
        l = lam * nbr_count
        A[:, [0, 1, 2], [0, 1, 2]] += l[:, None]
        B += l[:, None] * P
        X = np.linalg.solve(A, B[..., None])[..., 0]
        del A, B
        step = X - V
        u = np.linalg.norm(step, axis=1)
        s = np.minimum(1.0, 0.6 * h / np.maximum(u, 1e-20))
        V = V + step * s[:, None]
    return V
