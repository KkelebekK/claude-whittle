"""UV unwrapping (xatlas) and texture baking from the high-resolution SDF onto the low-poly mesh.

For every texel: low-poly position -> Newton projection onto the SDF surface -> at that point
  * normal: SDF gradient (sharp edges included, independent of grid resolution) -> tangent space
  * color/roughness/metal: SDF material field, 2x2 supersampled on paint edges (no staircase)
  * AO: 5-direction cone sampling of the SDF
"""
from __future__ import annotations

import numpy as np
import xatlas
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt

from . import sampling as smp
from .shapes import F


def unwrap_uv(V, Fc, N, resolution, weight=None):
    """weight: per-vertex texel density multiplier (2 for a face = twice the detail) or None."""
    Vx = V
    if weight is not None and np.any(weight != 1):
        # scale the region about its own centre: xatlas sees a larger area, the real geometry is unchanged
        Vx = V.copy()
        for w in np.unique(weight):
            if w == 1:
                continue
            m = weight == w
            c = V[m].mean(axis=0)
            Vx[m] = c + (V[m] - c) * np.sqrt(w)
    at = xatlas.Atlas()
    at.add_mesh(Vx.astype(np.float32), Fc.astype(np.uint32), N.astype(np.float32))
    co = xatlas.ChartOptions()
    po = xatlas.PackOptions()
    po.resolution = int(resolution)
    po.padding = 3 if resolution >= 1024 else 2
    po.bilinear = True
    po.blockAlign = True
    po.rotate_charts = True
    at.generate(co, po)
    vmap, idx, uv = at[0]
    return vmap.astype(np.int64), idx.astype(np.int64).reshape(-1, 3), uv.astype(np.float64), float(at.get_utilization(0))


def _basis(Nr):
    a = np.where(np.abs(Nr[:, 0:1]) < 0.9, np.array([[1.0, 0, 0]], F), np.array([[0, 1.0, 0]], F))
    T = np.cross(Nr, a)
    T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), F(1e-12))
    B = np.cross(Nr, T)
    return T.astype(F), B.astype(F)


def compute_ao(root, P, Nr, L, h, strength=1.0):
    """SDF ambient occlusion. 0 = fully occluded, 1 = open."""
    s = (np.array([0.006, 0.016, 0.034, 0.065], F) * F(L))
    s = np.maximum(s, F(2.5 * h))
    w = np.array([1.0, 0.7, 0.45, 0.3], F)
    w = w / w.sum()
    T, B = _basis(Nr)
    c, sn = F(0.6), F(0.8)
    smax = float(s[-1])

    def fn(node, idx_P):
        # idx_P: [P, N, T, B] concatenated (n,12)
        Q = idx_P[:, 0:3]
        n = len(Q)
        if node is None:
            return np.ones(n, F)
        Nn, Tt, Bb = idx_P[:, 3:6], idx_P[:, 6:9], idx_P[:, 9:12]
        ys = [Nn, Nn * c + Tt * sn, Nn * c - Tt * sn, Nn * c + Bb * sn, Nn * c - Bb * sn]
        X = np.concatenate([(Q + y * si) for y in ys for si in s], axis=0)
        d = node.distance(np.ascontiguousarray(X.T.astype(F))).reshape(len(ys), len(s), n)
        # expected distance on an open flat surface: s*cos(direction, normal)
        se = s[None, :, None] * np.array([1, c, c, c, c], F)[:, None, None]
        occ = np.clip((se - d) / se, 0, 1)
        occ = (occ * w[None, :, None]).sum(axis=1)  # (direction, n)
        wts = np.array([1.6, 1, 1, 1, 1], F)[:, None]
        o = (occ * wts).sum(0) / wts.sum()
        return np.clip(1.0 - 1.35 * o, 0, 1).astype(F)

    packed = np.concatenate([P, Nr, T, B], axis=1).astype(F)
    # in_cells groups by P; the first 3 columns of the pack are the position
    return smp.in_cells(root, packed, max(4 * smax, 32 * h), smax * 1.2, smax * 1.2, fn, part=4096) ** F(strength)


def cast(root, P, N, h, maxd, step=40):
    """Cage ray: sphere tracing from every point along the low-poly normal towards the surface (-N when outside,
    +N when inside). The bakers' 'cage ray': it also reaches the floor of grooves/hollows. Returns (Q, hit)."""
    cell = 32 * h
    d0 = smp.distance(root, P, cell, maxd + 2 * h)
    direction = np.where((d0 > 0)[:, None], -N, N).astype(F)
    t = np.zeros(len(P), F)
    active = np.abs(d0) > 0.02 * h
    hit = ~active
    d = d0.copy()
    for _ in range(step):
        if not active.any():
            break
        i = np.nonzero(active)[0]
        t[i] += np.abs(d[i]) * F(0.95) + F(0.002 * h)
        Q = P[i] + direction[i] * t[i, None]
        di = smp.distance(root, Q, cell, maxd + 2 * h)
        # a sign change (an approximate SDF overshot) also counts as a hit
        crossed = np.sign(di) != np.sign(d0[i])
        d[i] = di
        done = (np.abs(di) < 0.02 * h) | crossed
        hit[i[done]] = True
        active[i[done]] = False
        active[i[t[i] > maxd]] = False
    Q = P + direction * t[:, None]
    Q = np.where(hit[:, None], Q, P)
    return Q.astype(F), hit


def sample_surface(root, P, Nlow, h, L, tsz=None, Tt=None, Bb=None, subsample=False, ao=True):
    """Snaps low-poly points onto the surface; returns (P_high, normal, material (n,5), ao).
    subsample: optional (n,) bool mask; the material is 2x2 supersampled only at those points."""
    Nlow = Nlow.astype(F)
    cell = 32 * h
    Pp, hit = cast(root, P.astype(F), Nlow, h, max(6 * h, 0.01 * L))
    # Newton projection for points the ray missed
    k = np.nonzero(~hit)[0]
    for _ in range(3):
        if len(k) == 0:
            break
        d, g = smp.distance_grad(root, Pp[k], cell, 6 * h, h * 0.2)
        Pp[k] -= np.clip(d, -1.5 * h, 1.5 * h)[:, None] * g
    d, g = smp.distance_grad(root, Pp, cell, 6 * h, max(h * 0.12, L * 1e-4))
    far = np.abs(d) > 1.5 * h
    flipped = np.einsum("ij,ij->i", g, Nlow) < 0.2
    bad = far | flipped
    g = np.where(bad[:, None], Nlow, g)
    Pp = np.where(far[:, None], P.astype(F), Pp)
    M = smp.material(root, Pp, cell, 2 * h)
    if subsample is not False and subsample is not None and tsz is not None and subsample.any():
        # 2x2 supersampling on paint-edge texels (no staircase)
        j = np.nonzero(subsample)[0]
        tot = M[j].copy()
        for a, b in ((-0.25, -0.25), (0.25, -0.25), (-0.25, 0.25), (0.25, 0.25)):
            Q = Pp[j] + (Tt[j] * (a * tsz[j])[:, None] + Bb[j] * (b * tsz[j])[:, None]).astype(F)
            tot += smp.material(root, Q, cell, 2 * h)
        M[j] = tot / F(5)
    a = compute_ao(root, Pp + g * F(0.5 * h), g, L, h) if ao else None
    return Pp, g, M, a


def _fill(A, mask):
    if mask.all():
        return A
    _, (iy, ix) = distance_transform_edt(~mask, return_indices=True)
    return A[iy, ix]


def triangle_id(uvp, Fc, R):
    img = Image.new("I", (R, R), 0)
    dr = ImageDraw.Draw(img)
    for i, tri in enumerate(Fc):
        pts = [tuple(uvp[j]) for j in tri]
        dr.polygon(pts, fill=i + 1, outline=i + 1)
    return np.asarray(img, dtype=np.int64) - 1


def bake(root, V, N, T4, UV, Fc, R, h, L, tone=None):
    """Returns color (R,R,3) uint8 sRGB, normal (R,R,3) uint8, orm (R,R,3) uint8, fill ratio."""
    uvp = UV * R - 0.5  # PIL pixel centres sit on integers
    tid = triangle_id(uvp, Fc, R)
    mask = tid >= 0
    ys, xs = np.nonzero(mask)
    tri = tid[ys, xs]
    q = np.stack([xs, ys], 1).astype(np.float64)
    a, b, c = uvp[Fc[tri, 0]], uvp[Fc[tri, 1]], uvp[Fc[tri, 2]]
    v0, v1, v2 = b - a, c - a, q - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    den = np.where(np.abs(den) < 1e-12, 1e-12, den)
    l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
    l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
    l1 = np.clip(l1, 0, 1)
    l2 = np.clip(l2, 0, 1)
    s = l1 + l2
    s = np.maximum(s, 1.0)
    l1 = l1 / s
    l2 = l2 / s
    l0 = 1 - l1 - l2
    l0, l1, l2 = l0.astype(F), l1.astype(F), l2.astype(F)
    del a, b, c, v0, v1, v2, den, q

    # world size of a texel (for the supersample offsets)
    A3 = 0.5 * np.linalg.norm(np.cross(V[Fc[:, 1]] - V[Fc[:, 0]], V[Fc[:, 2]] - V[Fc[:, 0]]), axis=1)
    du1, du2 = uvp[Fc[:, 1]] - uvp[Fc[:, 0]], uvp[Fc[:, 2]] - uvp[Fc[:, 0]]
    Auv = 0.5 * np.abs(du1[:, 0] * du2[:, 1] - du1[:, 1] * du2[:, 0]) + 1e-9
    tsz_tri = np.sqrt(A3 / Auv).astype(F)

    n = len(xs)
    color = np.zeros((n, 3), F)
    nt = np.zeros((n, 3), F)
    orm = np.zeros((n, 3), F)
    Ph = np.zeros((n, 3), F)
    G = np.zeros((n, 3), F)
    basis = []
    part = 400_000
    for s0 in range(0, n, part):
        sl = slice(s0, s0 + part)
        t_ = tri[sl]
        w0, w1, w2 = l0[sl, None], l1[sl, None], l2[sl, None]

        def interp(A):
            return w0 * A[Fc[t_, 0]] + w1 * A[Fc[t_, 1]] + w2 * A[Fc[t_, 2]]

        P = interp(V).astype(F)
        Nn = interp(N)
        Nn /= np.linalg.norm(Nn, axis=1, keepdims=True) + 1e-12
        Tt = interp(T4[:, :3])
        Tt = Tt - Nn * np.sum(Nn * Tt, 1, keepdims=True)
        Tt /= np.linalg.norm(Tt, axis=1, keepdims=True) + 1e-12
        Bb = np.cross(Nn, Tt) * T4[Fc[t_, 0], 3][:, None]
        Nn, Tt, Bb = Nn.astype(F), Tt.astype(F), Bb.astype(F)
        Pp, g, M, _ = sample_surface(root, P, Nn, h, L, ao=False)
        Ph[sl], G[sl] = Pp, g
        color[sl] = M[:, 0:3]
        orm[sl, 1:] = M[:, 3:5]
        t = np.stack([np.sum(g * Tt, 1), np.sum(g * Bb, 1), np.sum(g * Nn, 1)], 1)
        t[:, 2] = np.maximum(t[:, 2], 0.05)
        nt[sl] = t / np.linalg.norm(t, axis=1, keepdims=True)
        basis.append((sl, Tt, Bb))
    # paint edge: a texel whose colour clearly differs from a 4-neighbour -> 2x2 supersample
    Rimg = np.full((R, R, 3), -1.0, F)
    Rimg[ys, xs] = color
    diff = np.zeros(n, bool)
    for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        yy, xx = np.clip(ys + dy, 0, R - 1), np.clip(xs + dx, 0, R - 1)
        nbr = Rimg[yy, xx]
        valid = nbr[:, 0] >= 0
        diff |= valid & (np.abs(nbr - color).max(axis=1) > 0.04)
    for sl, Tt, Bb in basis:
        j = np.nonzero(diff[sl])[0]
        if len(j) == 0:
            continue
        gi = j + sl.start
        cell = 32 * h
        tot = np.concatenate([color[gi], orm[gi, 1:]], 1)
        for a_, b_ in ((-0.25, -0.25), (0.25, -0.25), (-0.25, 0.25), (0.25, 0.25)):
            ts = tsz_tri[tri[gi]]
            Q = Ph[gi] + (Tt[j] * (a_ * ts)[:, None] + Bb[j] * (b_ * ts)[:, None]).astype(F)
            tot += smp.material(root, Q, cell, 2 * h)
        tot /= F(5)
        color[gi] = tot[:, :3]
        orm[gi, 1:] = tot[:, 3:]
    # AO is low-frequency: compute it on a 2x2-texel grid and spread it to the nearest computed texel
    sub = ((xs % 2) == 0) & ((ys % 2) == 0)
    A = np.zeros((R, R), F)
    have = np.zeros((R, R), bool)
    A[ys[sub], xs[sub]] = compute_ao(root, Ph[sub] + G[sub] * F(0.5 * h), G[sub], L, h)
    have[ys[sub], xs[sub]] = True
    _, (iy, ix) = distance_transform_edt(~have, return_indices=True)
    orm[:, 0] = A[iy[ys, xs], ix[ys, xs]]
    if tone is not None:
        # painted tone: convexity on the same 2x2 grid as AO (low-frequency), then into the albedo
        from .surface import curvature
        e, _ = tone.scales(L)
        E = np.zeros((R, R), F)
        E[ys[sub], xs[sub]] = curvature(lambda X: smp.distance(root, X, 32 * h, 4 * e), Ph[sub], G[sub], e)
        curv = E[iy[ys, xs], ix[ys, xs]]
        ex_d = smp.distance(tone.exclude, Ph, 32 * h, 4 * h) if tone.exclude is not None else None
        color = tone.apply(color, Ph, G, orm[:, 0], curv, L, ex_d)

    def canvas(vals, empty):
        A = np.empty((R, R, 3), F)
        A[...] = empty
        A[ys, xs] = vals
        A = _fill(A, mask)
        return (np.clip(A, 0, 1) * 255 + 0.5).astype(np.uint8)

    return (canvas(color, 0.5), canvas(nt * 0.5 + 0.5, (0.5, 0.5, 1.0)), canvas(orm, (1, 0.6, 0)),
            float(mask.mean()))
