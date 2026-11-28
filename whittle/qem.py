"""Regularised quadric simplification (numpy, batches of independent collapses) + deviation measurement.

Why a separate simplifier: fast_simplification (Fast-Quadric-Mesh-Simplification) finds the collapse
point by solving the 3x3 system whenever `det != 0`. On a flat face (quadric of rank 1) or along a sharp
edge (rank 2) det is very close to, but not exactly, zero, and the solution shoots centimetres away along
the plane/edge. That point is then either rejected every time as "flipped" (the flat region gets stuck,
the target is never reached, and because the threshold grows exponentially each round, large bad
collapses elsewhere get accepted out of order), or it is accepted and slides the vertex along the
surface. Models with large flat faces (a wedge intersection) were losing their LOD1/LOD2 silhouette.

Here: area-weighted quadrics + a small pull towards the edge midpoint (Tikhonov) -> the solve is always
well conditioned; on flat regions it lands on the midpoint, on an edge on the nearest point along the
edge. Each round picks, among the cheapest edges, a set whose neighbourhoods do not overlap; those that
pass the link condition (manifold), valence and face-flip checks are collapsed together."""
from __future__ import annotations

import numpy as np
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree


def _face(V, Fc):
    n = np.cross(V[Fc[:, 1]] - V[Fc[:, 0]], V[Fc[:, 2]] - V[Fc[:, 0]])
    a = np.linalg.norm(n, axis=1)
    return n / np.maximum(a, 1e-300)[:, None], 0.5 * a


def _quadric(V, Fc, nV):
    """Per-vertex area-weighted plane quadric, 10 independent components (symmetric 4x4)."""
    n, a = _face(V, Fc)
    d = -np.einsum("ij,ij->i", n, V[Fc[:, 0]])
    p = np.concatenate([n, d[:, None]], 1)
    iu = np.triu_indices(4)
    K = a[:, None] * p[:, iu[0]] * p[:, iu[1]]  # (m,10)
    Q = np.zeros((nV, 10))
    for c in range(3):
        for k in range(10):
            Q[:, k] += np.bincount(Fc[:, c], weights=K[:, k], minlength=nV)
    return Q


# (0,0)=0 (0,1)=1 (0,2)=2 (0,3)=3 (1,1)=4 (1,2)=5 (1,3)=6 (2,2)=7 (2,3)=8 (3,3)=9
def _solve(Qe, m, eps):
    """Edge quadric Qe (k,10), midpoint m (k,3) -> optimal point x and its quadric cost."""
    A = np.empty((len(Qe), 3, 3))
    A[:, 0, 0], A[:, 0, 1], A[:, 0, 2] = Qe[:, 0], Qe[:, 1], Qe[:, 2]
    A[:, 1, 0], A[:, 1, 1], A[:, 1, 2] = Qe[:, 1], Qe[:, 4], Qe[:, 5]
    A[:, 2, 0], A[:, 2, 1], A[:, 2, 2] = Qe[:, 2], Qe[:, 5], Qe[:, 7]
    b = Qe[:, [3, 6, 8]]
    mu = eps * (Qe[:, 0] + Qe[:, 4] + Qe[:, 7]) / 3.0 + 1e-30
    Ar = A.copy()
    Ar[:, [0, 1, 2], [0, 1, 2]] += mu[:, None]
    x = np.linalg.solve(Ar, (mu[:, None] * m - b)[..., None])[..., 0]
    error = np.einsum("ki,kij,kj->k", x, A, x) + 2 * np.einsum("ki,ki->k", b, x) + Qe[:, 9]
    return x, np.maximum(error, 0.0)


def simplify_qem(V, Fc, target, eps=1e-4, frac=0.25, max_rounds=400):
    """Reduces a closed (or bounded) triangle mesh to ~target triangles. Boundary vertices are left alone."""
    V0 = np.asarray(V, np.float64)
    Fc = np.asarray(Fc, np.int64)
    if len(Fc) <= target:
        return V0.copy(), Fc.copy()
    c = V0.mean(0)
    norm_scale = 1.0 / max(float(np.ptp(V0, axis=0).max()), 1e-12)
    V = (V0 - c) * norm_scale
    nV = len(V)
    Q = _quadric(V, Fc, nV)
    frac0 = frac
    for _ in range(max_rounds):
        nF = len(Fc)
        if nF <= target:
            break
        # edges
        e = np.concatenate([Fc[:, [0, 1]], Fc[:, [1, 2]], Fc[:, [2, 0]]])
        e.sort(1)
        key = e[:, 0] * nV + e[:, 1]
        key, count = np.unique(key, return_counts=True)
        I, J = key // nV, key % nV
        # adjacency from all edges (boundary included) so the link condition and the locks count correctly
        A = csr_matrix((np.ones(2 * len(I), np.int8), (np.concatenate([I, J]), np.concatenate([J, I]))),
                       shape=(nV, nV))
        deg = np.diff(A.indptr)
        boundary = np.zeros(nV, bool)
        boundary[I[count == 1]] = True
        boundary[J[count == 1]] = True
        candidate = ~(boundary[I] | boundary[J]) & (count == 2)
        I, J = I[candidate], J[candidate]
        if len(I) == 0:
            break
        m = 0.5 * (V[I] + V[J])
        x, error = _solve(Q[I] + Q[J], m, eps)
        L2 = np.einsum("ij,ij->i", V[I] - V[J], V[I] - V[J])
        # at equal cost (flat region) shorter edges go first: triangles stay well shaped
        cost = error + 1e-4 * L2 * L2
        order = np.argsort(cost, kind="stable")
        rank = np.empty(len(order), np.int64)
        rank[order] = np.arange(len(order))
        rank_cut = max(1, int(len(order) * frac))
        BIG = np.iinfo(np.int64).max
        need = (nF - target + 1) // 2
        alive = rank < rank_cut
        lock = np.zeros(nV, bool)
        accept, total = [], 0
        # independent set built over several passes: each pass picks the live edges that are the cheapest
        # in their 1-ring; valid ones are accepted and their neighbourhood locked, invalid ones dropped
        # (otherwise the cheapest-but-forbidden edges would block their surroundings forever)
        while total < need:
            r = np.where(alive, rank, BIG)
            m1 = np.full(nV, BIG, np.int64)
            np.minimum.at(m1, I, r)
            np.minimum.at(m1, J, r)
            m2 = m1.copy()
            np.minimum.at(m2, I, m1[J])
            np.minimum.at(m2, J, m1[I])
            S = np.nonzero(alive & (r == m2[I]) & (r == m2[J]))[0]
            if len(S) == 0:
                break
            valid = _valid(V, Fc, A, deg, I[S], J[S], x[S], nV)
            G = S[valid]
            alive[S[~valid]] = False
            if len(G):
                accept.append(G)
                total += len(G)
                kv = np.concatenate([I[G], J[G]])
                lock[kv] = True
                lock[A[kv].indices] = True
                alive &= ~(lock[I] | lock[J])
        if not accept:
            # none of the edges in the cheapest fraction is valid: look at all edges this round
            if frac < 1.0:
                frac = 1.0
                continue
            break
        G = np.concatenate(accept)
        if len(G) > need:
            G = G[np.argsort(rank[G])[:need]]
        gi, gj = I[G], J[G]
        V[gi] = x[G]
        Q[gi] += Q[gj]
        remap = np.arange(nV)
        remap[gj] = gi
        Fc = remap[Fc]
        Fc = Fc[(Fc[:, 0] != Fc[:, 1]) & (Fc[:, 1] != Fc[:, 2]) & (Fc[:, 0] != Fc[:, 2])]
        frac = frac0
    used = np.unique(Fc)
    new = -np.ones(nV, np.int64)
    new[used] = np.arange(len(used))
    return V[used] / norm_scale + c, new[Fc]


def _valid(V, Fc, A, deg, si, sj, sx, nV):
    """Which independent collapse candidates are safe: link condition (exactly 2 shared neighbours), new
    vertex valence >= 3, exactly two faces removed, remaining faces neither flip nor degenerate."""
    shared = np.asarray(A[si].multiply(A[sj]).sum(1)).ravel()
    good = (shared == 2) & (deg[si] + deg[sj] - 4 >= 3)
    owner = np.full(nV, -1, np.int64)
    owner[si] = np.arange(len(si))
    owner[sj] = np.arange(len(si))
    fs = owner[Fc]
    fi = np.nonzero((fs >= 0).any(1))[0]
    fo = fs[fi].max(1)
    Fe = Fc[fi]
    inside = owner[Fe] >= 0
    removed = inside.sum(1) >= 2
    Pn = V[Fe].copy()
    Pn[inside] = sx[np.broadcast_to(fo[:, None], inside.shape)[inside]]
    n_old, a_old = _face(V, Fe)
    n_new, a_new = _face_p(Pn)
    worse = ~removed & ((np.einsum("ij,ij->i", n_old, n_new) < 0.2) | (a_new < 1e-3 * a_old))
    good &= np.bincount(fo[worse], minlength=len(si)) == 0
    good &= np.bincount(fo[removed], minlength=len(si)) == 2
    return good


def _face_p(P):
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    a = np.linalg.norm(n, axis=1)
    return n / np.maximum(a, 1e-300)[:, None], 0.5 * a


# ------------------------------------------------------------------ deviation measurement
def surface_sample(V, Fc, n, seed=0):
    """Deterministic surface samples, proportional to area."""
    rng = np.random.default_rng(seed)
    _, a = _face(V, Fc)
    fi = rng.choice(len(Fc), n, p=a / a.sum())
    r1, r2 = rng.random(n), rng.random(n)
    s = np.sqrt(r1)
    return (V[Fc[fi, 0]] * (1 - s)[:, None] + V[Fc[fi, 1]] * (s * (1 - r2))[:, None]
            + V[Fc[fi, 2]] * (s * r2)[:, None])


def _point_triangle(P, A, B, C):
    """Shortest point-to-triangle distance (Ericson, Real-Time Collision Detection 5.1.5), vectorised."""
    ab, ac, ap = B - A, C - A, P - A
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = P - B
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = P - C
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    den = np.maximum(va + vb + vc, 1e-300)
    v = vb / den
    w = vc / den
    X = A + ab * v[:, None] + ac * w[:, None]  # interior region
    k = (d1 <= 0) & (d2 <= 0)
    X[k] = A[k]
    k = (d3 >= 0) & (d4 <= d3)
    X[k] = B[k]
    k = (d6 >= 0) & (d5 <= d6)
    X[k] = C[k]
    k = (vc <= 0) & (d1 >= 0) & (d3 <= 0) & ~((d1 <= 0) & (d2 <= 0))
    t = d1 / np.maximum(d1 - d3, 1e-300)
    X[k] = (A + ab * t[:, None])[k]
    k = (vb <= 0) & (d2 >= 0) & (d6 <= 0) & ~((d1 <= 0) & (d2 <= 0))
    t = d2 / np.maximum(d2 - d6, 1e-300)
    X[k] = (A + ac * t[:, None])[k]
    k = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0) & ~((d3 >= 0) & (d4 <= d3)) & ~((d6 >= 0) & (d5 <= d6))
    t = (d4 - d3) / np.maximum((d4 - d3) + (d5 - d6), 1e-300)
    X[k] = (B + (C - B) * t[:, None])[k]
    return np.linalg.norm(P - X, axis=1)


def _distance(P, V, Fc, k=12):
    """Approximate shortest distance from points to a mesh: exact distance to the k triangles with the nearest centroids."""
    M = V[Fc].mean(1)
    k = min(k, len(Fc))
    _, idx = cKDTree(M).query(P, k=k, workers=1)
    idx = idx.reshape(len(P), k)
    nearest = np.full(len(P), np.inf)
    for j in range(k):
        f = Fc[idx[:, j]]
        nearest = np.minimum(nearest, _point_triangle(P, V[f[:, 0]], V[f[:, 1]], V[f[:, 2]]))
    return nearest


def deviation(Va, Fa, Vb, Fb, n=40000):
    """Two-sided surface deviation (Hausdorff approximation): (p99, max), in mesh units.
    n area-proportional samples are taken from each mesh and their point-to-triangle distance to the
    other mesh is measured."""
    d1 = _distance(surface_sample(Va, Fa, n, 1), Vb, Fb)
    d2 = _distance(surface_sample(Vb, Fb, n, 2), Va, Fa)
    d = np.concatenate([d1, d2])
    return float(np.percentile(d, 99)), float(d.max())
