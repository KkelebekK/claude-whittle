"""Stylized (hand-painted look) surface tools.

  serrate(region, ...)      makes the boundary of a paint region jagged / brush-stroked (can lean along the fur flow)
  Tuft(root, tip, ...)      a single curled, tapering, flat fur tuft
  add_tufts(body, ...)      snaps tufts onto the surface in a row and welds their roots softly into the body
  curve_points(points, n)   evenly spaced points along a smooth curve through the given points
  Tone(...)                 painted tone baked into albedo: cavity shadow, tip light, colour shift, brush texture
"""
from __future__ import annotations

import math

import numpy as np

from .shapes import (F, FAR, Shape, _Single, _v, _s, _sat, _ready_mat, _color, _table, noise3, _catmull,
                    bounds_distance, share)


# ---------------------------------------------------------------- cell noise (Worley)
def _h01(x, seed, k):
    """x: cell hash (_hash3); k: index of an independent second, third... random number from the same cell."""
    return _table()[(x + (seed * 7919 + k * 1013)) & 4095] * F(0.5) + F(0.5)


def _hash3(ix, iy, iz):
    return (ix * 73856093) ^ (iy * 19349663) ^ (iz * 83492791)


def _cell(u, size, jit, flat, sharp, seed):
    """u: (size, N) coordinates in cell units. Returns: cone (max h*(1-r)^sharp), F1, F2, h of the nearest cell."""
    iu = np.floor(u).astype(np.int64)
    fu = (u - iu).astype(F)
    n = u.shape[1]
    cone = np.zeros(n, F)
    f1 = np.full(n, F(9.0))
    f2 = np.full(n, F(9.0))
    h1 = np.zeros(n, F)
    ofs = (-1, 0, 1)
    neighbor = [(a, b, 0) for a in ofs for b in ofs] if size == 2 else [(a, b, c) for a in ofs for b in ofs for c in ofs]
    for o in neighbor:
        cx = iu[0] + o[0]
        cy = iu[1] + o[1]
        x = _hash3(cx, cy, iu[2] + o[2]) if size == 3 else _hash3(cx, cy, 0)
        r2 = np.zeros(n, F)
        for e in range(size):
            p = F(o[e] + 0.5) + F(jit) * (_h01(x, seed, e) - F(0.5))
            dd = p - fu[e]
            r2 = r2 + dd * dd
        r = np.sqrt(r2)
        h = F(1.0) - F(flat) * _h01(x, seed, 7)
        c = np.maximum(F(1.0) - r, F(0.0))
        if sharp != 1.0:
            c = c ** F(sharp)
        cone = np.maximum(cone, h * c)
        nearer = r < f1
        f2 = np.where(nearer, f1, np.minimum(f2, r))
        h1 = np.where(nearer, h, h1)
        f1 = np.where(nearer, r, f1)
    return cone, f1, f2, h1


def _ortho_basis(f):
    f = np.asarray(f, float)
    f = f / np.linalg.norm(f)
    a = np.array([1.0, 0, 0]) if abs(f[0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(f, a)
    u /= np.linalg.norm(u)
    v = np.cross(f, u)
    return f.astype(F), u.astype(F), v.astype(F)


class Serration(_Single):
    """Makes the boundary of a region jagged (zigzag) or brush-stroked. Meant mainly for paint regions.

    length: tooth length (tip to root, m). spacing: mean distance between teeth (m). irregular 0..1: randomness
    of tooth length and placement. direction: None -> teeth stand perpendicular to the region boundary;
    (x,y,z) -> teeth lean along this direction (fur flow).
    style: 'zigzag' (sharp triangular teeth) | 'brush' (round-tipped strokes of varying length, tongue-like tufts).
    The original boundary runs through the middle of the teeth (on average the region neither grows nor shrinks)."""

    def __init__(self, c, length, spacing, irregular=0.5, direction=None, style="zigzag", sharp=1.0, seed=0):
        if style not in ("zigzag", "brush"):
            raise ValueError("serrate: style must be 'zigzag' or 'brush'")
        if spacing <= 0 or length < 0:
            raise ValueError("serrate: length must be >= 0 and spacing > 0")
        self.c = c
        self.A, self.ar = float(length), float(spacing)
        self.irr = float(np.clip(irregular, 0, 1))
        self.style, self.sharp, self.seed = style, float(sharp), int(seed)
        self.direction = None if direction is None else _ortho_basis(direction)
        slope = (2.0 if style == "zigzag" else 3.5) * max(self.sharp, 1.0)
        self.lip = F(1.0 + slope * self.A / self.ar)
        self.share_ = self.A

    def _copy(self, c):
        t = Serration.__new__(Serration)
        t.__dict__.update(self.__dict__)
        t.c = c
        return t

    def _offset(self, P):
        """How far the boundary is shifted at each point (m), in [-length/2, +length/2]."""
        if self.direction is None:
            u = P / F(self.ar)
            size = 3
        else:
            _, a, b = self.direction
            u = np.stack([(P[0] * a[0] + P[1] * a[1] + P[2] * a[2]), (P[0] * b[0] + P[1] * b[1] + P[2] * b[2])]) / F(self.ar)
            size = 2
        jit = 0.35 + 0.6 * self.irr
        cone, f1, f2, h1 = _cell(u, size, jit, 0.75 * self.irr, self.sharp, self.seed)
        if self.style == "zigzag":
            t = (cone - F(0.75)) * F(2.0)          # tip ~ +0.5, root ~ -0.5
        else:
            # pattern is constant along the flow: cell borders (F2-F1 ~ 0) become notches parallel to the flow -> tongue-like brush strokes
            e = _sat((f2 - f1) / F(0.3))
            t = h1 * e * e * (3 - 2 * e) - F(0.5)
        return F(self.A) * t

    def distance(self, P):
        # farther than one tooth length from the boundary the teeth cannot flip the sign: evaluate the cell noise
        # only inside the boundary band
        d = self.c.distance(P)
        near = np.abs(d) < F(self.A * 0.75 + 1e-4)
        if not near.any():
            return d / self.lip
        i = np.nonzero(near)[0]
        Q = np.ascontiguousarray(P[:, i])
        if self.direction is None:
            d[i] = d[i] - self._offset(self._to_boundary(Q, d[i]))
        else:
            f = self.direction[0]
            # where the boundary runs parallel to the flow (the side edges of the region) the shift slides along the
            # boundary and cuts slivers/holes inside instead of teeth: fade the teeth by how well the boundary normal
            # agrees with the flow
            g = self._grad(Q)
            fit = _sat((np.abs(f @ g) - F(0.25)) / F(0.35))
            k = self._offset(Q) * fit * fit * (3 - 2 * fit)
            d[i] = self.c.distance(Q - f[:, None] * k[None, :])
        return d / self.lip

    def _grad(self, Q):
        e = F(0.15 * self.ar)
        g = np.zeros_like(Q)
        for kk in ((1, -1, -1), (-1, -1, 1), (-1, 1, -1), (1, 1, 1)):
            kv = np.asarray(kk, F)[:, None]
            g = g + kv * self.c.distance(Q + kv * e)[None, :]
        return g / np.maximum(np.sqrt((g * g).sum(0)), F(1e-12))[None, :]

    def _to_boundary(self, Q, dq):
        """In the undirected mode, evaluate the pattern at the point projected onto the region boundary: the pattern
        stays constant along the boundary normal and the teeth run perpendicular to the boundary (using the 3D cell
        directly left islands/speckles in the boundary band)."""
        return Q - self._grad(Q) * dq[None, :]

    def material(self, P):
        if self.direction is None:
            d, m = self.c.material(P)
            return (d - self._offset(self._to_boundary(P, d))) / self.lip, m
        k = self._offset(P)
        d, m = self.c.material(P - self.direction[0][:, None] * k[None, :])
        return d / self.lip, m


def serrate(region, length, spacing, irregular=0.5, direction=None, style="zigzag", sharp=1.0, seed=0):
    return Serration(region, length, spacing, irregular, direction, style, sharp, seed)


Shape.serrate = lambda self, length, spacing, irregular=0.5, direction=None, style="zigzag", sharp=1.0, seed=0: \
    Serration(self, length, spacing, irregular, direction, style, sharp, seed)


# ---------------------------------------------------------------- fur tuft
class Tuft(Shape):
    """Flat fur tuft that tapers from root to tip and curls. Runs from root towards tip.

    width: full width at the root. thickness: full thickness at the root (default width*0.4: a flat leaf, not a cone).
    normal: thickness axis (surface normal); the flat face of the tuft looks along it.
    curl: how far the tip curls along the normal (fraction of length; + outwards/up, - towards the surface).
    side: sideways curl of the tip (fraction of length). fullness: 0 straight triangle .. 1 full leaf/flame."""

    def __init__(self, root, tip, width, thickness=None, normal=(0, 1, 0), curl=0.2, side=0.0, fullness=0.6, m=None):
        a, b = np.asarray(root, float), np.asarray(tip, float)
        L = float(np.linalg.norm(b - a))
        if L <= 1e-6:
            raise ValueError("Tuft: root and tip are the same point")
        x = (b - a) / L
        n = np.asarray(normal, float)
        y = n - x * float(n @ x)
        if np.linalg.norm(y) < 1e-6:
            y = np.cross(x, [1.0, 0, 0] if abs(x[0]) < 0.9 else [0, 1.0, 0])
        y /= np.linalg.norm(y)
        z = np.cross(x, y)
        self.a = a.astype(F)
        self.R = np.stack([x, y, z]).astype(F)     # local = R @ (P - a)
        self.L = F(L)
        self.w = F(width * 0.5)
        self.t = F((thickness if thickness is not None else width * 0.4) * 0.5)
        self.kv, self.side = F(curl), F(side)
        self.bw = F(0.25 + 0.75 * fullness)          # fullness of the width profile
        self.bt = F(0.6 + 0.9 * fullness)            # thickness profile: thickness tapers later than width
        self.x0 = F(-0.3 * L)
        self.lip = F(math.sqrt(1 + (2 * curl) ** 2 + (2 * side) ** 2) * 1.15)
        self.mat = _ready_mat(m)
        # bounding box: move the local box corners to world space
        ys = (-float(self.t), float(self.t) + max(0.0, curl * L)) if curl >= 0 else (min(0.0, curl * L) - float(self.t), float(self.t))
        zs = (-float(self.w) + min(0.0, side * L), float(self.w) + max(0.0, side * L))
        k = np.array([[xx, yy, zz] for xx in (float(self.x0), L) for yy in ys for zz in zs])
        w = k @ self.R.astype(float) + a
        self._lo, self._hi = w.min(0).astype(F), w.max(0).astype(F)

    def ds(self, P):
        """(distance, s): s = position from root to tip in 0..1 (drives the weld softness)."""
        q = self.R @ (P - self.a[:, None])
        x = q[0]
        s = _sat(x / self.L)
        L = self.L
        yy = q[1] - self.kv * L * s * s
        zz = q[2] - self.side * L * s * s
        r = F(1.0) - s
        w = np.maximum(self.w * r * (1 + self.bw * s), F(1e-5))
        # towards the tip the cross-section becomes round (thickness approaches width): the tip is a sharp cone,
        # not a thin blade; a blade tip thinner than a voxel left loose crumbs in the mesh
        s2 = s * s
        t = np.maximum((self.t + (self.w - self.t) * s2) * r * (1 + self.bt * s * (1 - s2)), F(1e-5))
        a2, b2 = zz / w, yy / t
        k0 = np.sqrt(a2 * a2 + b2 * b2)
        k1 = np.sqrt((zz / (w * w)) ** 2 + (yy / (t * t)) ** 2)
        d = k0 * (k0 - 1) / np.maximum(k1, F(1e-9))
        d = np.maximum(d, np.maximum(x - L, self.x0 - x))
        return d / self.lip, s

    def distance(self, P):
        return self.ds(P)[0]

    def bounds(self):
        return self._lo, self._hi


def _smin_v(a, b, k):
    h = np.maximum(k - np.abs(a - b), 0.0) / k
    return np.minimum(a, b) - h * h * k * F(0.25)


class TuftWeld(Shape):
    """Body + tufts: soft weld of width k at the root; k falls to zero towards the tip (the tip stays sharp)."""

    def __init__(self, body, tuft_list, k):
        self.g = body
        self.t = list(tuft_list)
        self.k = F(k)
        self._lo = np.array([t._lo for t in self.t], F).reshape(-1, 3)
        self._hi = np.array([t._hi for t in self.t], F).reshape(-1, 3)

    def _tuft(self, P):
        d = np.full(P.shape[1], FAR, F)
        s = np.zeros(P.shape[1], F)
        idx = np.full(P.shape[1], -1, np.int64)
        for i, t in enumerate(self.t):
            di, si = t.ds(P)
            y = di < d
            d = np.where(y, di, d)
            s = np.where(y, si, s)
            idx = np.where(y, i, idx)
        u = _sat((s - F(0.1)) / F(0.55))
        k = self.k * (1 - u * u * (3 - 2 * u)) + F(1e-6)
        return d, k, idx

    def distance(self, P):
        if not self.t:
            return self.g.distance(P)
        dt, k, _ = self._tuft(P)
        if self.g is None:
            return dt
        return _smin_v(self.g.distance(P), dt, k)

    def material(self, P):
        if self.g is None:
            dt, _, idx = self._tuft(P)
            from .shapes import DEFAULT
            m = np.broadcast_to(DEFAULT.as_array()[:, None], (5, P.shape[1])).copy()
            for i, t in enumerate(self.t):
                if t.mat is not None:
                    m = np.where((idx == i)[None], t.mat.evaluate(P), m)
            return dt, m
        d, m = self.g.material(P)
        if not self.t:
            return d, m
        dt, k, idx = self._tuft(P)
        h = _sat(F(0.5) + F(0.5) * (dt - d) / k)
        dd = dt + (d - dt) * h - k * h * (1 - h)
        # the tuft colour only applies where the tuft dominates (spreading it over the whole weld zone left a
        # blurry, angular stain on the body around the root)
        w = _sat((F(0.5) - h) / F(0.3) + F(0.5))
        w = w * w * (3 - 2 * w)
        for i, t in enumerate(self.t):
            if t.mat is not None:
                wi = np.where(idx == i, w, F(0))
                if wi.any():
                    m = m + (t.mat.evaluate(P) - m) * wi[None, :]
        return dd, m

    def bounds(self):
        if self.g is None:
            return self._lo.min(0) - self.k, self._hi.max(0) + self.k
        lo, hi = self.g.bounds()
        if self.t:
            lo, hi = np.minimum(lo, self._lo.min(0)), np.maximum(hi, self._hi.max(0))
        return lo - self.k, hi + self.k

    def prune(self, lo, hi, band):
        # smin only acts while |d_g - d_t| < k: band + k margin is enough. Without tufts the body is pruned with its
        # OWN band (so nested add_tufts calls don't accumulate margin and loosen pruning of the whole tree).
        b = band + float(self.k)
        if len(self.t):
            gg = np.maximum(0.0, np.maximum(self._lo - hi, lo - self._hi))
            idx = np.nonzero(np.sqrt((gg * gg).sum(1)) <= b)[0]
        else:
            idx = []
        if len(idx) == 0:
            return self.g.prune(lo, hi, band) if self.g is not None else None
        g = self.g.prune(lo, hi, b) if self.g is not None else None
        if g is None and self.g is not None and any(self.t[i].mat is None for i in idx):
            g = self.g   # an m=None tuft takes its colour from the body: the body's paint is needed even if it is far from this box
        if g is self.g and len(idx) == len(self.t):
            return self
        return TuftWeld(g, [self.t[i] for i in idx], self.k)

    def count(self):
        return (self.g.count() if self.g is not None else 0) + len(self.t)


def _snap_to_surface(body, points):
    from .hardsurface import _to_surface
    return _to_surface(body, points)


def add_tufts(body, points, length, width, thickness=None, direction=None, from_center=None, lift=25.0, curl=0.25,
            side=0.0, fullness=0.6, irregular=0.3, k=None, embed=None, mirror=None, m=None, seed=0):
    """Snaps the points onto the body surface and grows a fur tuft from each; returns body + tufts.

    length: visible length above the surface. width: root width. thickness: root thickness (default width*0.4).
    direction: (x,y,z) or per-point (n,3) flow direction (projected onto the surface). from_center: if (x,y,z) is
    given, the tufts fan outwards from this point (mane, cheeks). One of the two is required.
    lift: angle at which the tuft leaves the surface (degrees; 10-20 lies on the surface, 30-45 sticks out of the
    silhouette). curl: outward curl of the tip (fraction of length). side: sideways curl.
    irregular 0..1: jitter of length/width/angle.
    k: root weld width (default width*0.5). embed: how deep the root is buried under the surface (default thickness).
    mirror: 'x' -> also add a mirrored copy of every tuft across x (give the points on the +x side).
    m: tuft material; None -> the body's paint at that point (later .paint calls paint the tufts too)."""
    P0 = np.asarray(points, float).reshape(-1, 3)
    if len(P0) == 0:
        raise ValueError("add_tufts: the point list is empty")
    if direction is None and from_center is None:
        raise ValueError("add_tufts: give either direction or from_center")
    # NO share(): TuftWeld evaluates the body once anyway; Shared's wide pruning margin, in nested add_tufts
    # calls, loosened pruning of the whole tree and made baking ~2x slower
    P, N = _snap_to_surface(body, P0)
    n_ = len(P)
    if from_center is not None:
        Fy = P - np.asarray(from_center, float)[None]
    else:
        Fy = np.asarray(direction, float)
        Fy = np.broadcast_to(Fy.reshape(-1, 3), (n_, 3)) if Fy.size == 3 else Fy.reshape(n_, 3)
    thk = width * 0.4 if thickness is None else thickness
    embed = thk * 0.6 if embed is None else embed
    k = width * 0.5 if k is None else k
    rng = np.random.default_rng(int(seed) + 17)
    dz = float(np.clip(irregular, 0, 1))
    tufts = []
    for i in range(n_):
        p, nn, f = P[i], N[i], np.array(Fy[i], float)
        f0 = f - nn * float(f @ nn)
        if np.linalg.norm(f0) < 1e-6:
            f0 = np.cross(nn, [1.0, 0, 0] if abs(nn[0]) < 0.9 else [0, 1.0, 0])
        f0 /= np.linalg.norm(f0)
        r = rng.random(5) * 2 - 1
        angle = math.radians(dz * 22 * r[0])            # direction jitter on the surface
        b0 = np.cross(nn, f0)
        f0 = f0 * math.cos(angle) + b0 * math.sin(angle)
        al = math.radians(max(6.0, lift * (1 + 0.35 * dz * r[1])))
        x = f0 * math.cos(al) + nn * math.sin(al)
        bi = length * (1 + 0.45 * dz * r[2])
        ei = width * (1 + 0.25 * dz * r[3])
        ki = thk * ei / width
        e = min(embed / math.sin(al), 0.5 * bi)   # on a low tuft the root must not grow long enough to poke out of the far side of the body
        root = p - x * e
        tip = p + x * bi
        yi = side + 0.3 * dz * r[4]
        curl_i = curl * (1 + 0.4 * dz * r[1])
        tufts.append(Tuft(root, tip, ei, ki, nn, curl_i * bi / (bi + e), yi * bi / (bi + e), fullness, m))
        if mirror:
            ax = {"x": 0, "y": 1, "z": 2}[mirror]
            s = np.ones(3)
            s[ax] = -1
            tufts.append(Tuft(root * s, tip * s, ei, ki, nn * s, curl_i * bi / (bi + e), -yi * bi / (bi + e), fullness, m))
    return TuftWeld(body, tufts, k)


# ---------------------------------------------------------------- points along a curve
def curve_points(points, n, ends=True):
    """n points evenly spaced by arc length along a smooth (Catmull-Rom) curve through the given points."""
    C, _ = _catmull(np.asarray(points, float), 400)
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(C, axis=0), axis=1))])
    t = np.linspace(0, 1, n) if ends else (np.arange(n) + 0.5) / n
    t = t * s[-1]
    return np.stack([np.interp(t, s, C[:, i]) for i in range(3)], 1)


# ---------------------------------------------------------------- painted tone
class Tone:
    """Hand-painted tone baked into the albedo (Model(tone=Tone(...))). Independent of lighting: shows in any engine.

    shadow : shadow colour multiplier (color * shadow). A cool/purple tone turns white into lavender, orange into brick.
    light  : light colour (added to light surfaces with a screen blend; not added to dark colours).
    cavity : strength of the cavity/crevice shadow (AO + concavity).   tip: strength of the light on convex tips/edges.
    top    : strength of the painted top light (surfaces facing up are lighter, facing down darker). light_dir: that 'up'.
    band   : 0 smooth transition; 2-3 painted bands (sharp like cel shading, edges jittered by the brush).
    brush  : brush texture (jitters band edges and tone).  brush_scale: blotch size (m, None: 3% of the model height).
    brush_dir: if (x,y,z) is given, brush marks stretch along this direction (fur flow).
    exclude: surface inside this shape gets no tone (eyes, glints).
    curvature_scale: scale used to detect tips/cavities (m, None: 1.8% of the model height)."""

    def __init__(self, shadow="#9088c0", light="#fff0cf", cavity=1.0, tip=0.7, top=0.6, light_dir=(-0.25, 1.0, 0.35),
                 band=3, brush=0.4, brush_scale=None, brush_dir=None, exclude=None, curvature_scale=None, strength=1.0):
        self.shadow = np.asarray(_color(shadow), F)
        self.light = np.asarray(_color(light), F)
        self.cavity, self.tip, self.top = float(cavity), float(tip), float(top)
        l = np.asarray(light_dir, float)
        self.light_dir = (l / np.linalg.norm(l)).astype(F)
        self.band = int(band)
        self.brush = float(brush)
        self.brush_scale = brush_scale
        self.brush_dir = None if brush_dir is None else (np.asarray(brush_dir, float) / np.linalg.norm(brush_dir)).astype(F)
        if exclude is not None and not isinstance(exclude, Shape):
            raise TypeError("Tone: exclude must be a Shape")
        self.exclude = exclude
        self.curvature_scale = curvature_scale
        self.strength = float(strength)

    def scales(self, L):
        return (self.curvature_scale or 0.018 * L), (self.brush_scale or 0.03 * L)

    def _noise(self, P, scale, seed):
        Q = P.astype(F)
        if self.brush_dir is not None:
            f = self.brush_dir
            par = Q @ f
            Q = Q + par[:, None] * f[None] * F(1 / 4.0 - 1)   # blotches 4x longer along the flow
        Q = np.ascontiguousarray((Q / F(scale)).T)
        return noise3(Q, seed) * F(0.7) + noise3(Q * F(2.3), seed + 1) * F(0.3)

    def apply(self, color, P, N, ao, curv, L, exclude_d=None):
        """color (n,3) sRGB 0..1 -> painted colour. ao 0 occluded .. 1 open; curv: convexity (+ tip, - cavity)."""
        if len(color) == 0:
            return color
        _, fo = self.scales(L)
        g1 = self._noise(P, fo, 11)
        g2 = self._noise(P, fo * 0.45, 23)
        up = N.astype(F) @ self.light_dir
        # dead zone: curv ~ e/(2*radius). Broad domes such as head/body (radius > ~2.5e) don't count as tips; otherwise
        # they sat right at the band threshold and drew a ring around every small dip. Tips = ears, tufts, fingers.
        convex = np.clip(np.sign(curv) * np.maximum(np.abs(curv) - F(0.12), 0) / F(0.15), -1, 1)
        cav = np.clip(F(1) - ao, 0, 1)
        v = (F(0.35 * self.top) * up + F(0.6 * self.tip) * np.maximum(convex, 0)
             - F(self.cavity) * (F(1.6) * cav + F(0.7) * np.maximum(-convex, 0)))
        v = v + F(0.12 * self.brush) * g1
        if self.band >= 2:
            def step(x, e):
                return _sat((x - e) / F(0.035) + F(0.5))
            sig = step(-v, F(0.16)) * F(0.6)
            if self.band >= 3:
                sig = sig + step(-v, F(0.48)) * F(0.5)
            lam = step(v, F(0.30))
        else:
            sig = np.clip(-v / F(0.55), 0, 1.15)
            lam = np.clip(v / F(0.45), 0, 1)
        sig = sig * F(self.strength)
        lam = lam * F(self.strength)
        c = color.astype(F)
        lum = c @ np.array([0.2126, 0.7152, 0.0722], F)
        lam = lam * _sat((lum - F(0.08)) / F(0.3)) * F(0.35)
        out = c * (self.shadow[None, :] ** sig[:, None])
        out = F(1) - (F(1) - out) * (F(1) - lam[:, None] * self.light[None, :])
        out = out * (F(1) + F(0.07 * self.brush) * g2)[:, None]
        if exclude_d is not None:
            out = np.where((exclude_d < 0)[:, None], c, out)
        return np.clip(out, 0, 1).astype(F)


def curvature(root_dist, P, N, e):
    """Convexity: mean SDF of 6 points at distance e (and 2e) in the tangent plane, divided by that distance
    (+ tip, - cavity). root_dist: function mapping (m,3) points -> (m,) distances."""
    from .bake import _basis
    if len(P) == 0:
        return np.zeros(0, F)
    T, B = _basis(N.astype(F))
    dirs = []
    for i in range(6):
        a = 2 * math.pi * i / 6
        dirs.append(T * F(math.cos(a)) + B * F(math.sin(a)))
    # two scales (e, 2e): a real tip (ear, tuft, finger) is convex at both; the thin ridge/crease a soft weld leaves
    # only shows at the small scale -> take the smaller of the two when their signs agree (no rings/stains)
    X = np.concatenate([P + y * F(s * e) for s in (1, 2) for y in dirs], axis=0).astype(F)
    d = root_dist(X).reshape(2, 6, len(P)).mean(1)
    a, b = d[0] / F(e), d[1] / F(2 * e)
    return np.where(np.sign(a) == np.sign(b), np.sign(a) * np.minimum(np.abs(a), np.abs(b)), 0).astype(F)
