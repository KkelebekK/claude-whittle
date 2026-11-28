"""SDF nodes: primitive volumes, booleans, transforms, painting.

Every node provides:
  distance(P)        -> (N,) signed distance (negative inside), P: (3,N) float32 (one row per axis:
                        broadcasting over a small inner dimension is slow in numpy, so points are stored
                        "structure of arrays")
  material(P)        -> (d, props (5,N)) props = r,g,b (sRGB 0..1), roughness, metal
  bounds()           -> (lo, hi) conservative bounding box
  prune(lo,hi,band)  -> node simplified for that box, or None (d > band everywhere in the box)

Units are metres. +Y up, +Z front (glTF), X sideways.
"""
from __future__ import annotations

import math
import numpy as np

F = np.float32
FAR = F(1e3)


# ---------------------------------------------------------------- material
def _color(r):
    if isinstance(r, str):
        s = r.lstrip("#")
        if len(s) == 3:
            s = "".join(c * 2 for c in s)
        return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    r = tuple(float(x) for x in r)
    if max(r) > 1.0:
        r = tuple(x / 255.0 for x in r)
    return r


class Material:
    """Surface material. color '#rrggbb' or (r,g,b); roughness 0 (mirror) .. 1 (matte); metal 0/1."""

    def __init__(self, color="#b4b4b4", roughness=0.6, metal=0.0, name=None, pattern=None):
        """pattern: (amplitude, scale) or (amplitude, (sx, sy, sz)) - noise texture on colour and roughness.
        amplitude 0.1-0.3 is typical; scale in metres. Wood grain: long scale along one axis, e.g.
        (0.25, (0.2, 0.004, 0.004))."""
        self.color = _color(color)
        self.roughness = float(roughness)
        self.metal = float(metal)
        self.name = name
        self.pattern = None
        if pattern is not None:
            g, o = pattern
            self.pattern = (float(g), np.asarray(o, F).reshape(-1) * np.ones(3, F))

    def as_array(self):
        return np.array([*self.color, self.roughness, self.metal], dtype=F)

    def evaluate(self, P):
        """(5, N) property array; position dependent when a pattern is set."""
        m = np.broadcast_to(self.as_array()[:, None], (5, P.shape[1])).copy()
        if self.pattern is not None:
            g, o = self.pattern
            q = P / o[:, None]
            n = noise3(q, 3) * F(0.65) + noise3(q * F(2.7), 4) * F(0.35)
            m[0:3] *= (1 + g * n)[None, :]
            m[3] = np.clip(m[3] + g * 0.5 * n, 0, 1)
            np.clip(m[0:3], 0, 1, out=m[0:3])
        return m

    def __repr__(self):
        return f"Material({self.name or ''} {self.color}, roughness={self.roughness}, metal={self.metal})"


DEFAULT = Material("#b4b4b4", 0.6, 0.0, "default")


# ---------------------------------------------------------------- helpers
def _v(x):
    a = np.asarray(x, dtype=F).reshape(-1)
    if a.size == 1:
        a = np.repeat(a, 3)
    if a.size != 3:
        raise ValueError(f"expected a 3-component vector: {x!r}")
    return a


def bounds_distance(a_lo, a_hi, b_lo, b_hi):
    """Shortest distance between two AABBs (0 if they overlap)."""
    g = np.maximum(0.0, np.maximum(b_lo - a_hi, a_lo - b_hi))
    return float(np.sqrt((g * g).sum()))


def _sq(a):
    x, y, z = a[0], a[1], a[2]
    return x * x + y * y + z * z


def _s(v):
    """Turns a (3,) vector into a (3,1) column (for broadcasting against P)."""
    return np.asarray(v, F).reshape(3, 1)


def _dot(P, u):
    return P[0] * u[0] + P[1] * u[1] + P[2] * u[2]


def _length(a):
    return np.sqrt(_sq(a))


def _sat(x):
    return np.clip(x, 0.0, 1.0)


def _rot(x=0.0, y=0.0, z=0.0):
    """Euler angles in degrees; X first, then Y, then Z (R = Rz*Ry*Rx)."""
    ax, ay, az = (math.radians(v) for v in (x, y, z))
    cx, sx, cy, sh, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sh], [0, 1, 0], [-sh, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def _axis_angle(axis, angle):
    e = np.asarray(axis, dtype=float)
    e = e / np.linalg.norm(e)
    a = math.radians(angle)
    K = np.array([[0, -e[2], e[1]], [e[2], 0, -e[0]], [-e[1], e[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * (K @ K)


def _dir_matrix(upward):
    """Rotation that turns local +Y into the given direction."""
    u = np.asarray(upward, dtype=float)
    u = u / np.linalg.norm(u)
    y = np.array([0.0, 1.0, 0.0])
    c = float(np.dot(y, u))
    if c > 0.999999:
        return np.eye(3)
    if c < -0.999999:
        return np.diag([1.0, -1.0, -1.0])
    ax = np.cross(y, u)
    return _axis_angle(ax, math.degrees(math.acos(c)))


# ---------------------------------------------------------------- base class
class Shape:
    mat: Material | None = None
    source = ""  # short name for error messages

    # --- evaluation
    def distance(self, P):
        raise NotImplementedError

    def material(self, P):
        d = self.distance(P)
        return d, (self.mat or DEFAULT).evaluate(P)

    def bounds(self):
        raise NotImplementedError

    def prune(self, lo, hi, band):
        klo, khi = self.bounds()
        if bounds_distance(lo, hi, klo, khi) > band:
            return None
        return self

    def count(self):
        """Primitive count (for reporting)."""
        return 1

    # --- fluent interface
    def translate(self, x=0.0, y=0.0, z=0.0):
        return Transform(self, np.eye(3), _v((x, y, z)), 1.0)

    def rotate(self, x=0.0, y=0.0, z=0.0, center=None):
        """Degrees. About X first, then Y, then Z; around the origin unless center is given."""
        R = _rot(x, y, z)
        if center is None:
            return Transform(self, R, np.zeros(3, F), 1.0)
        c = _v(center)
        return Transform(self, R, c - R @ c, 1.0)

    def rotate_axis(self, axis, angle, center=None):
        R = _axis_angle(axis, angle)
        c = np.zeros(3) if center is None else _v(center)
        return Transform(self, R, c - R @ c, 1.0)

    def scale(self, s, center=None):
        c = np.zeros(3) if center is None else _v(center)
        return Transform(self, np.eye(3), c - s * c, float(s))

    def mirror(self, axis="x"):
        return Mirror(self, axis)

    def inflate(self, r):
        """Offsets the whole surface outward by r (sharp corners become rounded with radius r)."""
        return Inflate(self, r)

    def shrink(self, r):
        """Offsets the whole surface inward by r."""
        return Inflate(self, -r)

    def shell(self, thickness):
        """Hollow shell; the outer surface is kept, wall grows inward by 'thickness'."""
        return Shell(self, thickness)

    def paint(self, material, region=None, soft=0.0):
        """Paints the whole shape, or only the surface inside 'region' when given."""
        return Paint(self, material, region, soft)

    def noise(self, amplitude, scale, octaves=3, seed=0):
        return Noise(self, amplitude, scale, octaves, seed)

    def __or__(self, o):
        return Union([self, o])

    def __sub__(self, o):
        return Difference(self, [o])

    def __and__(self, o):
        return Intersection([self, o])


def _ready_mat(m):
    if m is None or isinstance(m, Material):
        return m
    return Material(m)


# ---------------------------------------------------------------- primitive volumes
class Sphere(Shape):
    def __init__(self, center, r, m=None):
        self.c, self.r, self.mat = _v(center), F(r), _ready_mat(m)

    def distance(self, P):
        return _length(P - _s(self.c)) - self.r

    def bounds(self):
        return self.c - self.r, self.c + self.r


class Ellipsoid(Shape):
    def __init__(self, center, radius, m=None):
        self.c, self.r, self.mat = _v(center), _v(radius), _ready_mat(m)

    def distance(self, P):
        q = P - _s(self.c)
        k0 = _length(q / _s(self.r))
        k1 = _length(q / _s(self.r * self.r))
        return k0 * (k0 - 1.0) / np.maximum(k1, F(1e-9))

    def bounds(self):
        return self.c - self.r, self.c + self.r


class Box(Shape):
    """center, size (full width/height/depth). round: edge radius, chamfer: edge chamfer."""

    def __init__(self, center, size, round=0.0, chamfer=0.0, m=None):
        self.c = _v(center)
        self.b = _v(size) * F(0.5)
        self.rnd, self.chamfer, self.mat = F(round), F(chamfer), _ready_mat(m)
        if self.rnd > 0 and self.rnd >= self.b.min():
            raise ValueError("Box: round must be smaller than half the size")

    def distance(self, P):
        a = np.abs(P - _s(self.c))
        q = a - _s(self.b - self.rnd)
        outer = _length(np.maximum(q, 0.0))
        inner = np.minimum(np.maximum(np.maximum(q[0], q[1]), q[2]), 0.0)
        d = outer + inner - self.rnd
        if self.chamfer > 0:
            b = self.b
            s = F(1 / math.sqrt(2))
            for i, j in ((0, 1), (1, 2), (0, 2)):
                d = np.maximum(d, (a[i] + a[j] - (b[i] + b[j] - self.chamfer)) * s)
        return d

    def bounds(self):
        return self.c - self.b, self.c + self.b


class Cylinder(Shape):
    """Cylinder from a to b with radius r. round: rim radius, chamfer: rim chamfer."""

    def __init__(self, a, b, r, round=0.0, chamfer=0.0, m=None):
        self.a, self.b, self.r = _v(a), _v(b), F(r)
        self.rnd, self.chamfer, self.mat = F(round), F(chamfer), _ready_mat(m)
        ba = self.b - self.a
        self.L = F(np.linalg.norm(ba))
        if self.L <= 0:
            raise ValueError("Cylinder: a and b are the same point")
        self.u = ba / self.L
        self.m = (self.a + self.b) * F(0.5)

    def distance(self, P):
        q = P - _s(self.m)
        y = _dot(q, self.u)
        x = np.sqrt(np.maximum(_sq(q) - y * y, 0.0))
        dx = x - (self.r - self.rnd)
        dy = np.abs(y) - (self.L * F(0.5) - self.rnd)
        d = np.minimum(np.maximum(dx, dy), 0.0) + np.sqrt(np.maximum(dx, 0) ** 2 + np.maximum(dy, 0) ** 2) - self.rnd
        if self.chamfer > 0:
            d = np.maximum(d, (x + np.abs(y) - (self.r + self.L * F(0.5) - self.chamfer)) * F(1 / math.sqrt(2)))
        return d

    def bounds(self):
        e = self.r * np.sqrt(np.maximum(0.0, 1.0 - self.u * self.u))
        lo = np.minimum(self.a, self.b) - e
        hi = np.maximum(self.a, self.b) + e
        return lo.astype(F), hi.astype(F)


class Capsule(Shape):
    """Round-capped cone from a to b (ra -> rb); a plain capsule when rb is omitted. Limbs, tails, bones."""

    def __init__(self, a, b, ra, rb=None, m=None):
        self.a, self.b = _v(a), _v(b)
        self.ra = F(ra)
        self.rb = F(ra if rb is None else rb)
        self.mat = _ready_mat(m)
        self.ba = self.b - self.a
        self.l2 = F(self.ba @ self.ba)
        self.rr = self.ra - self.rb
        self.a2 = self.l2 - self.rr * self.rr
        self.il2 = F(1.0) / max(self.l2, F(1e-12))

    def distance(self, P):
        if self.l2 < 1e-12:
            return _length(P - _s(self.a)) - max(self.ra, self.rb)
        if self.a2 <= 1e-12:  # one sphere contains the other
            return np.minimum(_length(P - _s(self.a)) - self.ra, _length(P - _s(self.b)) - self.rb)
        pa = P - _s(self.a)
        if abs(self.rr) < 1e-7:
            # fast path: plain capsule (on tapered ones the approximate formula left ring marks at the joints)
            t = np.clip(_dot(pa, self.ba) * self.il2, 0.0, 1.0)
            q = pa - t[None, :] * _s(self.ba)
            return np.sqrt(_sq(q)) - (self.ra - self.rr * t)
        y = _dot(pa, self.ba)
        z = y - self.l2
        # |pa·l2 - y·ba|² = l2·(l2·|pa|² - y²)
        x2 = np.maximum(self.l2 * (self.l2 * _sq(pa) - y * y), 0.0)
        y2 = y * y * self.l2
        z2 = z * z * self.l2
        k = np.sign(self.rr) * self.rr * self.rr * x2
        out = np.sqrt(x2 * self.a2 * self.il2) + y * self.rr
        out = out * self.il2 - self.ra
        c1 = np.sign(z) * self.a2 * z2 > k
        c2 = np.sign(y) * self.a2 * y2 < k
        out = np.where(c1, np.sqrt(x2 + z2) * self.il2 - self.rb, out)
        out = np.where(c2 & ~c1, np.sqrt(x2 + y2) * self.il2 - self.ra, out)
        return out.astype(F)

    def bounds(self):
        lo = np.minimum(self.a - self.ra, self.b - self.rb)
        hi = np.maximum(self.a + self.ra, self.b + self.rb)
        return lo, hi


class Cone(Shape):
    """Truncated cone from a to b (ra -> rb) with flat caps. round: edge radius."""

    def __init__(self, a, b, ra, rb, round=0.0, m=None):
        self.a, self.b, self.ra, self.rb = _v(a), _v(b), F(ra), F(rb)
        self.rnd, self.mat = F(round), _ready_mat(m)
        ba = self.b - self.a
        self.L = F(np.linalg.norm(ba))
        self.u = ba / self.L

    def distance(self, P):
        rnd = self.rnd
        ra, rb, h = self.ra - rnd, self.rb - rnd, self.L * F(0.5) - rnd
        q = P - _s((self.a + self.b) * F(0.5))
        y = _dot(q, self.u)
        x = np.sqrt(np.maximum(_sq(q) - y * y, 0.0))
        k1x, k1y = rb, h
        k2x, k2y = rb - ra, F(2) * h
        cax = x - np.minimum(x, np.where(y < 0, ra, rb))
        cay = np.abs(y) - h
        k2d = k2x * k2x + k2y * k2y
        t = _sat(((k1x - x) * k2x + (k1y - y) * k2y) / k2d)
        cbx = x - k1x + k2x * t
        cby = y - k1y + k2y * t
        s = np.where((cbx < 0) & (cay < 0), -1.0, 1.0)
        d = s * np.sqrt(np.minimum(cax * cax + cay * cay, cbx * cbx + cby * cby))
        return (d - rnd).astype(F)

    def bounds(self):
        r = max(self.ra, self.rb)
        e = r * np.sqrt(np.maximum(0.0, 1.0 - self.u * self.u))
        return (np.minimum(self.a, self.b) - e).astype(F), (np.maximum(self.a, self.b) + e).astype(F)


class Torus(Shape):
    """center, R (ring radius), r (tube radius); axis is the ring's normal."""

    def __init__(self, center, R, r, axis=(0, 1, 0), m=None):
        self.c, self.R, self.r = _v(center), F(R), F(r)
        self.M = _dir_matrix(axis).astype(F)
        self.mat = _ready_mat(m)

    def distance(self, P):
        q = self.M.T @ (P - _s(self.c))  # local (M^T p)
        xz = np.sqrt(q[0] ** 2 + q[2] ** 2) - self.R
        return np.sqrt(xz * xz + q[1] ** 2) - self.r

    def bounds(self):
        e = self.R + self.r
        return self.c - e, self.c + e


class HexPrism(Shape):
    """Hex nut / bolt head from a to b; r: inner radius (distance to a flat side)."""

    def __init__(self, a, b, r, m=None):
        self.a, self.b, self.r = _v(a), _v(b), F(r)
        ba = self.b - self.a
        self.L = F(np.linalg.norm(ba))
        self.M = _dir_matrix(ba).astype(F)
        self.m = (self.a + self.b) * F(0.5)
        self.mat = _ready_mat(m)

    def distance(self, P):
        q = self.M.T @ (P - _s(self.m))
        kx, ky, kz = F(-0.8660254), F(0.5), F(0.57735)
        px, pz, py = np.abs(q[0]), np.abs(q[2]), np.abs(q[1])
        t = np.minimum(kx * px + ky * pz, 0.0) * 2
        px = px - t * kx
        pz = pz - t * ky
        cx = np.clip(px, -kz * self.r, kz * self.r)
        dx = np.sqrt((px - cx) ** 2 + (pz - self.r) ** 2) * np.sign(pz - self.r)
        dy = py - self.L * F(0.5)
        return (np.minimum(np.maximum(dx, dy), 0.0) + np.sqrt(np.maximum(dx, 0) ** 2 + np.maximum(dy, 0) ** 2)).astype(F)

    def bounds(self):
        e = self.r * F(1.16) + self.L * 0.5
        return self.m - e, self.m + e


class Extrusion(Shape):
    """Extrudes a 2D polygon (point list in the local XY plane) along Z by 'thickness'.

    center: placement in the world; can be turned with rotate. round/chamfer: outer edges.
    """

    def __init__(self, points, thickness, center=(0, 0, 0), round=0.0, chamfer=0.0, m=None):
        self.v = np.asarray(points, dtype=F).reshape(-1, 2)
        if len(self.v) < 3:
            raise ValueError("Extrusion: needs at least 3 points")
        self.h = F(thickness) * F(0.5)
        self.c = _v(center)
        self.rnd, self.chamfer, self.mat = F(round), F(chamfer), _ready_mat(m)

    def _polygon(self, x, y):
        v = self.v
        n = len(v)
        d = (x - v[0, 0]) ** 2 + (y - v[0, 1]) ** 2
        s = np.ones_like(x)
        for i in range(n):
            j = i - 1
            ex, ey = v[j, 0] - v[i, 0], v[j, 1] - v[i, 1]
            wx, wy = x - v[i, 0], y - v[i, 1]
            t = _sat((wx * ex + wy * ey) / (ex * ex + ey * ey))
            bx, by = wx - ex * t, wy - ey * t
            d = np.minimum(d, bx * bx + by * by)
            c1 = y >= v[i, 1]
            c2 = y < v[j, 1]
            c3 = ex * wy > ey * wx
            flip = (c1 & c2 & c3) | (~c1 & ~c2 & ~c3)
            s = np.where(flip, -s, s)
        return s * np.sqrt(d)

    def distance(self, P):
        q = P - _s(self.c)
        rnd = self.rnd
        d2 = self._polygon(q[0], q[1]) + rnd
        dz = np.abs(q[2]) - (self.h - rnd)
        d = np.minimum(np.maximum(d2, dz), 0.0) + np.sqrt(np.maximum(d2, 0) ** 2 + np.maximum(dz, 0) ** 2) - rnd
        if self.chamfer > 0:
            d = np.maximum(d, (d2 + np.abs(q[2]) - self.h + self.chamfer) * F(1 / math.sqrt(2)))
        return d.astype(F)

    def bounds(self):
        lo = np.array([self.v[:, 0].min(), self.v[:, 1].min(), -self.h], F) + self.c
        hi = np.array([self.v[:, 0].max(), self.v[:, 1].max(), self.h], F) + self.c
        return lo, hi


# ---------------------------------------------------------------- booleans
def _smin(a, b, k):
    h = np.maximum(k - np.abs(a - b), 0.0) / k
    return np.minimum(a, b) - h * h * k * F(0.25)


def _smin_mix(a, b, k):
    """smin plus the blend weight of b (0..1)."""
    h = _sat(F(0.5) + F(0.5) * (b - a) / k)
    d = b + (a - b) * h - k * h * (1 - h)
    return d, 1.0 - h


class Union(Shape):
    """Union. k>0: smooth (organic), chamfer>0: chamfered seam, round>0: rounded fillet."""

    def __init__(self, parts, k=0.0, chamfer=0.0, round=0.0):
        p = []
        for s in parts:
            if s is None:
                continue
            if not isinstance(s, Shape):
                raise TypeError(f"union: expected a Shape, got {type(s).__name__}")
            p.append(s)
        if not p:
            raise ValueError("union: empty part list")
        self.p = p
        self.k, self.chamfer, self.rnd = F(k), F(chamfer), F(round)
        self.share_ = float(max(self.k, self.chamfer, self.rnd))
        boxes = [s.bounds() for s in p]
        self._lo = np.array([k[0] for k in boxes], F)
        self._hi = np.array([k[1] for k in boxes], F)

    def _union(self, a, b):
        if self.k > 0:
            return _smin(a, b, self.k)
        if self.chamfer > 0:
            return np.minimum(np.minimum(a, b), (a - self.chamfer + b) * F(math.sqrt(0.5)))
        if self.rnd > 0:
            r = self.rnd
            ux, uy = np.maximum(r - a, 0), np.maximum(r - b, 0)
            return np.maximum(r, np.minimum(a, b)) - np.sqrt(ux * ux + uy * uy)
        return np.minimum(a, b)

    def distance(self, P):
        d = self.p[0].distance(P)
        for s in self.p[1:]:
            d = self._union(d, s.distance(P))
        return d

    def material(self, P):
        d, m = self.p[0].material(P)
        for s in self.p[1:]:
            d2, m2 = s.material(P)
            if self.k > 0:
                d, w = _smin_mix(d, d2, self.k)
                m = m + (m2 - m) * w[None, :]
            else:
                pick = d2 < d
                m = np.where(pick[None, :], m2, m)
                d = self._union(d, d2)
        return d, m

    def bounds(self):
        return self._lo.min(axis=0) - self.share_, self._hi.max(axis=0) + self.share_

    def prune(self, lo, hi, band):
        b = band + 2 * self.share_
        g = np.maximum(0.0, np.maximum(self._lo - hi, lo - self._hi))
        dist = np.sqrt((g * g).sum(axis=1))
        idx = np.nonzero(dist <= b)[0]
        if len(idx) == 0:
            return None
        remaining = []
        for i in idx:
            s = self.p[i].prune(lo, hi, b)
            if s is not None:
                remaining.append(s)
        if not remaining:
            return None
        if len(remaining) == 1:
            return remaining[0]
        if len(remaining) == len(self.p) and all(a is b for a, b in zip(remaining, self.p)):
            return self
        return Union(remaining, self.k, self.chamfer, self.rnd)

    def count(self):
        return sum(s.count() for s in self.p)


class Difference(Shape):
    """Subtracts the cutters from a. k: smooth, chamfer: chamfered cut edge, round: rounded cut edge.
    inner: material of the cut face (defaults to a's)."""

    def __init__(self, a, cutters, k=0.0, chamfer=0.0, round=0.0, inner=None):
        if not isinstance(a, Shape):
            raise TypeError("subtract: the first argument must be a Shape")
        self.a = a
        ks = [s for s in cutters if s is not None]
        for s in ks:
            if not isinstance(s, Shape):
                raise TypeError(f"subtract: expected a Shape, got {type(s).__name__}")
        self.b = ks[0] if len(ks) == 1 else Union(ks)
        self.k, self.chamfer, self.rnd = F(k), F(chamfer), F(round)
        self.inner = _ready_mat(inner)
        self.share_ = float(max(self.k, self.chamfer, self.rnd))

    def _cut(self, a, nb):
        if self.k > 0:
            return -_smin(-a, -nb, self.k)
        if self.chamfer > 0:
            return np.maximum(np.maximum(a, nb), (a + self.chamfer + nb) * F(math.sqrt(0.5)))
        if self.rnd > 0:
            r = self.rnd
            ux, uy = np.maximum(r + a, 0), np.maximum(r + nb, 0)
            return np.minimum(-r, np.maximum(a, nb)) + np.sqrt(ux * ux + uy * uy)
        return np.maximum(a, nb)

    def distance(self, P):
        return self._cut(self.a.distance(P), -self.b.distance(P))

    def material(self, P):
        d, m = self.a.material(P)
        nb = -self.b.distance(P)
        if self.inner is not None:
            pick = nb > d
            m = np.where(pick[None, :], self.inner.evaluate(P), m)
        return self._cut(d, nb), m

    def bounds(self):
        lo, hi = self.a.bounds()
        return lo - self.share_, hi + self.share_

    def prune(self, lo, hi, band):
        b = band + 2 * self.share_
        a = self.a.prune(lo, hi, b)
        if a is None:
            return None
        kb = self.b.prune(lo, hi, b)
        if kb is None:
            return a
        if a is self.a and kb is self.b:
            return self
        f = Difference(a, [kb], self.k, self.chamfer, self.rnd)
        f.inner = self.inner
        return f

    def count(self):
        return self.a.count() + self.b.count()


class Intersection(Shape):
    def __init__(self, parts, k=0.0, chamfer=0.0, round=0.0):
        self.p = [s for s in parts if s is not None]
        if not self.p:
            raise ValueError("intersect: empty list")
        self.k, self.chamfer, self.rnd = F(k), F(chamfer), F(round)
        self.share_ = float(max(self.k, self.chamfer, self.rnd))

    def _cut(self, a, b):
        if self.k > 0:
            return -_smin(-a, -b, self.k)
        if self.chamfer > 0:
            return np.maximum(np.maximum(a, b), (a + self.chamfer + b) * F(math.sqrt(0.5)))
        if self.rnd > 0:
            r = self.rnd
            ux, uy = np.maximum(r + a, 0), np.maximum(r + b, 0)
            return np.minimum(-r, np.maximum(a, b)) + np.sqrt(ux * ux + uy * uy)
        return np.maximum(a, b)

    def distance(self, P):
        d = self.p[0].distance(P)
        for s in self.p[1:]:
            d = self._cut(d, s.distance(P))
        return d

    def material(self, P):
        d, m = self.p[0].material(P)
        for s in self.p[1:]:
            d2, m2 = s.material(P)
            pick = d2 > d
            m = np.where(pick[None, :], m2, m)
            d = self._cut(d, d2)
        return d, m

    def bounds(self):
        ks = [s.bounds() for s in self.p]
        lo = np.max([k[0] for k in ks], axis=0)
        hi = np.min([k[1] for k in ks], axis=0)
        return lo - self.share_, np.maximum(hi, lo) + self.share_

    def prune(self, lo, hi, band):
        b = band + 2 * self.share_
        remaining = []
        for s in self.p:
            r = s.prune(lo, hi, b)
            if r is None:
                return None
            remaining.append(r)
        if all(a is b for a, b in zip(remaining, self.p)):
            return self
        return Intersection(remaining, self.k, self.chamfer, self.rnd)

    def count(self):
        return sum(s.count() for s in self.p)


# ---------------------------------------------------------------- transforms and modifiers
class Transform(Shape):
    """p_world = s * R p_local + t."""

    def __init__(self, c, R, t, s):
        if isinstance(c, Transform):  # collapse a chain into a single transform
            R2 = np.asarray(R, float) @ c.R
            t2 = float(s) * (np.asarray(R, float) @ c.t) + np.asarray(t, float)
            s2 = float(s) * c.s
            c, R, t, s = c.c, R2, t2, s2
        self.c = c
        self.R = np.asarray(R, float)
        self.t = np.asarray(t, float)
        self.s = float(s)
        self._RT = (self.R.T / self.s).astype(F)  # P_local = (P - t) @ (R / s)
        self._Rs = (self.R / self.s).astype(F)
        self._RsT = np.ascontiguousarray(self._Rs.T)
        self._t = self.t.astype(F)

    def _local(self, P):
        return self._RsT @ (P - self._t[:, None])

    def distance(self, P):
        return self.c.distance(self._local(P)) * F(self.s)

    def material(self, P):
        d, m = self.c.material(self._local(P))
        return d * F(self.s), m

    def _corners(self, lo, hi):
        return np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], float)

    def bounds(self):
        lo, hi = self.c.bounds()
        k = self._corners(lo, hi) @ (self.R.T * self.s) + self.t
        return k.min(0).astype(F), k.max(0).astype(F)

    def prune(self, lo, hi, band):
        klo, khi = self.bounds()
        if bounds_distance(lo, hi, klo, khi) > band:
            return None
        k = self._local(np.ascontiguousarray(self._corners(lo, hi).T.astype(F)))
        c = self.c.prune(k.min(1), k.max(1), band / self.s)
        if c is None:
            return None
        if c is self.c:
            return self
        return Transform(c, self.R, self.t, self.s)

    def count(self):
        return self.c.count()


_AXIS = {"x": 0, "y": 1, "z": 2}


class Mirror(Shape):
    """Mirrors the shape across an axis plane: geometry on the + half is copied to the - half.
    (Whatever lies on the - half is ignored; build the part on the + side.)"""

    def __init__(self, c, axis="x"):
        self.c = c
        self.e = _AXIS[axis] if isinstance(axis, str) else int(axis)

    def _local(self, P):
        Q = P.copy()
        Q[self.e] = np.abs(Q[self.e])
        return Q

    def distance(self, P):
        return self.c.distance(self._local(P))

    def material(self, P):
        return self.c.material(self._local(P))

    def bounds(self):
        lo, hi = self.c.bounds()
        lo, hi = lo.copy(), hi.copy()
        m = max(abs(lo[self.e]), abs(hi[self.e]))
        lo[self.e], hi[self.e] = -m, m
        return lo, hi

    def prune(self, lo, hi, band):
        l2, h2 = lo.copy(), hi.copy()
        a, b = lo[self.e], hi[self.e]
        if a <= 0 <= b:
            l2[self.e], h2[self.e] = 0, max(-a, b)
        else:
            l2[self.e], h2[self.e] = min(abs(a), abs(b)), max(abs(a), abs(b))
        c = self.c.prune(l2, h2, band)
        if c is None:
            return None
        return self if c is self.c else Mirror(c, self.e)

    def count(self):
        return self.c.count()


class _Single(Shape):
    """Shared pruning for single-child modifiers."""
    share_ = 0.0

    def bounds(self):
        lo, hi = self.c.bounds()
        return lo - self.share_, hi + self.share_

    def prune(self, lo, hi, band):
        c = self.c.prune(lo, hi, band + self.share_)
        if c is None:
            return None
        if c is self.c:
            return self
        return self._copy(c)

    def count(self):
        return self.c.count()


class Inflate(_Single):
    def __init__(self, c, r):
        self.c, self.r = c, F(r)
        self.share_ = float(max(self.r, 0))

    def _copy(self, c):
        return Inflate(c, self.r)

    def distance(self, P):
        return self.c.distance(P) - self.r

    def material(self, P):
        d, m = self.c.material(P)
        return d - self.r, m


class Shell(_Single):
    def __init__(self, c, t):
        self.c, self.t = c, F(t)
        self.share_ = 0.0

    def _copy(self, c):
        return Shell(c, self.t)

    def distance(self, P):
        d = self.c.distance(P)
        return np.maximum(d, -(d + self.t))

    def material(self, P):
        d, m = self.c.material(P)
        return np.maximum(d, -(d + self.t)), m


class Paint(_Single):
    def __init__(self, c, mat, region=None, soft=0.0):
        self.c = c
        self.m = _ready_mat(mat)
        if self.m is None:
            raise ValueError("paint: a material is required")
        self.region = region
        self.soft = F(soft)
        self.share_ = 0.0

    def _copy(self, c):
        return Paint(c, self.m, self.region, self.soft)

    def distance(self, P):
        return self.c.distance(P)

    def material(self, P):
        if self.region is None:  # whole-shape paint: no need to evaluate the subtree's material
            return self.c.distance(P), self.m.evaluate(P)
        d, m = self.c.material(P)
        new = self.m.evaluate(P)
        db = self.region.distance(P)
        if self.soft > 0:
            w = _sat(F(0.5) - db / self.soft)
            w = w * w * (3 - 2 * w)
        else:
            w = (db < 0).astype(F)
        return d, m + (new - m) * w[None, :]

    def prune(self, lo, hi, band):
        c = self.c.prune(lo, hi, band)
        if c is None:
            return None
        if self.region is None:
            return self if c is self.c else Paint(c, self.m, None, 0)
        b = self.region.prune(lo, hi, band + float(self.soft))
        if b is None:
            return c  # the paint region does not reach this box
        if c is self.c and b is self.region:
            return self
        return Paint(c, self.m, b, self.soft)


# ---------------------------------------------------------------- noise
_PERM = None


def _table():
    global _PERM
    if _PERM is None:
        rng = np.random.default_rng(1234)
        _PERM = rng.random(4096).astype(F) * 2 - 1
    return _PERM


def noise3(P, seed=0):
    """Value noise in -1..1 with quintic smoothing."""
    T = _table()
    i = np.floor(P).astype(np.int64)
    f = (P - i).astype(F)
    u = f * f * f * (f * (f * 6 - 15) + 10)
    i = i + seed * 101

    def h(dx, dy, dz):
        x = (i[0] + dx) * 73856093 ^ (i[1] + dy) * 19349663 ^ (i[2] + dz) * 83492791
        return T[x & 4095]

    out = 0
    for dz in (0, 1):
        wz = u[2] if dz else 1 - u[2]
        for dy in (0, 1):
            wy = u[1] if dy else 1 - u[1]
            a = h(0, dy, dz) * (1 - u[0]) + h(1, dy, dz) * u[0]
            out = out + a * wy * wz
    return out


class Noise(_Single):
    def __init__(self, c, amplitude, scale, octaves=3, seed=0):
        self.c, self.A, self.s = c, F(amplitude), F(scale)
        self.octs, self.seed = int(octaves), int(seed)
        self.share_ = float(abs(self.A))

    def _copy(self, c):
        return Noise(c, self.A, self.s, self.octs, self.seed)

    def _g(self, P):
        g = 0
        a, f, tot = 1.0, 1.0 / float(self.s), 0.0
        for o in range(self.octs):
            g = g + a * noise3(P * F(f), self.seed + o)
            tot += a
            a *= 0.5
            f *= 2.0
        return (g / tot).astype(F)

    def distance(self, P):
        return self.c.distance(P) + self.A * self._g(P)

    def material(self, P):
        d, m = self.c.material(P)
        return d + self.A * self._g(P), m


# ---------------------------------------------------------------- helper constructors
def union(*parts, k=0.0, chamfer=0.0, round=0.0):
    p = []
    for s in parts:
        if isinstance(s, (list, tuple)):
            p.extend(s)
        else:
            p.append(s)
    return p[0] if len(p) == 1 and not (k or chamfer or round) else Union(p, k, chamfer, round)


def subtract(a, *cutters, k=0.0, chamfer=0.0, round=0.0, inner=None):
    ks = []
    for s in cutters:
        if isinstance(s, (list, tuple)):
            ks.extend(s)
        else:
            ks.append(s)
    if not ks:
        return a
    return Difference(a, ks, k, chamfer, round, inner)


def intersect(*parts, k=0.0, chamfer=0.0, round=0.0):
    return Intersection(list(parts), k, chamfer, round)


# --- tube along a curve (tail, hair strand, cable, limb)
def _catmull(points, n):
    P = np.asarray(points, float)
    if len(P) == 2:
        t = np.linspace(0, 1, n)[:, None]
        return P[0] * (1 - t) + P[1] * t, np.linspace(0, 1, n)
    G = np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]])
    seg = len(P) - 1
    out, par = [], []
    for i in range(seg):
        p0, p1, p2, p3 = G[i], G[i + 1], G[i + 2], G[i + 3]
        m = max(2, int(round(n / seg)))
        ts = np.linspace(0, 1, m, endpoint=(i == seg - 1))
        for t in ts:
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
            par.append((i + t) / seg)
    return np.array(out), np.array(par)


def tube(points, radius, m=None, section=None):
    """Tube along a smooth curve through the points. radius: a number or one value per point
    (linearly interpolated in between). Tails, hair locks, whiskers, cables, fingers."""
    points = np.asarray(points, float)
    if points.ndim != 2 or points.shape[1] != 3 or len(points) < 2:
        raise ValueError("tube: needs at least 2 (x,y,z) points")
    L = float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())
    r = np.atleast_1d(np.asarray(radius, float))
    rmin = float(r.min())
    if section is None:
        # bends between polyline segments leave ring marks at the joints: derive the section count
        # from the total turning angle so each joint turns by ~2.5 degrees
        C0, _ = _catmull(points, 400)
        t0 = np.diff(C0, axis=0)
        t0 /= np.maximum(np.linalg.norm(t0, axis=1, keepdims=True), 1e-12)
        turn = float(np.degrees(np.arccos(np.clip((t0[1:] * t0[:-1]).sum(1), -1, 1))).sum())
        section = int(np.clip(max(turn / 2.5, L / max(rmin * 4, 1e-4)), 12, 160))
    C, t = _catmull(points, section)
    if r.size == 1:
        R = np.full(len(C), r[0])
    else:
        R = np.interp(t, np.linspace(0, 1, r.size), r)
    pieces = [Capsule(C[i], C[i + 1], R[i], R[i + 1], m=m) for i in range(len(C) - 1)]
    return Union(pieces)


# ---------------------------------------------------------------- extra nodes for hard surface work
class Const(Shape):
    def __init__(self, value):
        self.d = F(value)

    def distance(self, P):
        return np.full(P.shape[1], self.d, F)

    def bounds(self):
        return np.full(3, -FAR, F), np.full(3, FAR, F)

    def prune(self, lo, hi, band):
        return None if self.d > band else self


class Plane(Shape):
    """Infinite half-space; the side opposite the normal is inside. Use only inside intersect/subtract/groove."""

    def __init__(self, point, normal, m=None):
        n = np.asarray(normal, float)
        self.n = (n / np.linalg.norm(n)).astype(F)
        self.p = _v(point)
        self.mat = _ready_mat(m)

    def distance(self, P):
        return _dot(P - _s(self.p), self.n)

    def bounds(self):
        return np.full(3, -FAR, F), np.full(3, FAR, F)

    def prune(self, lo, hi, band):
        k = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], F)
        if ((k - self.p) @ self.n).min() > band:
            return None
        return self


class Complement(Shape):
    """Swaps inside and outside (-d)."""

    def __init__(self, c):
        self.c = c

    def distance(self, P):
        return -self.c.distance(P)

    def material(self, P):
        d, m = self.c.material(P)
        return -d, m

    def bounds(self):
        return np.full(3, -FAR, F), np.full(3, FAR, F)

    def prune(self, lo, hi, band):
        c = self.c.prune(lo, hi, band)
        if c is None:  # c is far outside in this box -> the complement is solid everywhere
            return Const(-FAR)
        return self if c is self.c else Complement(c)

    def count(self):
        return self.c.count()


class Membrane(_Single):
    """Thin membrane reaching t/2 to both sides of the surface: |d| - t/2."""

    def __init__(self, c, t):
        self.c, self.t = c, F(t)
        self.share_ = float(self.t) * 0.5

    def _copy(self, c):
        return Membrane(c, self.t)

    def distance(self, P):
        return np.abs(self.c.distance(P)) - self.t * F(0.5)

    def material(self, P):
        d, m = self.c.material(P)
        return np.abs(d) - self.t * F(0.5), m


# ---------------------------------------------------------------- detail baked into textures only
TEXTURE_MODE = [False]  # set by the compiler: False while extracting the mesh, True while baking textures


class Detail(Shape):
    """Detail that stays out of the mesh and is baked only into the normal/AO/colour textures (rivets,
    grooves, engraving, stitching). Treated as empty (outside everywhere) during mesh extraction; it is the
    real shape in draft builds and while baking."""

    def __init__(self, c):
        self.c = c

    def distance(self, P):
        if not TEXTURE_MODE[0]:
            return np.full(P.shape[1], FAR, F)
        return self.c.distance(P)

    def material(self, P):
        if not TEXTURE_MODE[0]:
            d = np.full(P.shape[1], FAR, F)
            return d, np.broadcast_to(DEFAULT.as_array()[:, None], (5, P.shape[1])).copy()
        return self.c.material(P)

    def bounds(self):
        return self.c.bounds()

    def prune(self, lo, hi, band):
        if not TEXTURE_MODE[0]:
            return None
        c = self.c.prune(lo, hi, band)
        if c is None:
            return None
        return self if c is self.c else Detail(c)

    def count(self):
        return self.c.count()


def detail(shape):
    return Detail(shape)


Shape.detail = lambda self: Detail(self)


# ---------------------------------------------------------------- shared subtree


_MEMO = {}


def clear_memo():
    """Clears the Shared cache; the compiler calls it after every top-level evaluation
    (the cache only exists to share a common subtree within a single evaluation)."""
    _MEMO.clear()


class Shared(Shape):
    """When the same shape appears several times in the tree (plate, groove and recess use the body both
    as-is and inflated/shrunk), evaluates it only once. Keeps the cost of chained plates from growing
    exponentially."""

    def __init__(self, c):
        self.c = c.c if isinstance(c, Shared) else c
        self._prune = {}

    def distance(self, P):
        k = (id(self), id(P), 0)
        r = _MEMO.get(k)
        if r is not None and r[0] is P:
            return r[1]
        d = self.c.distance(P)
        _MEMO[k] = (P, d)
        return d

    def material(self, P):
        k = (id(self), id(P), 1)
        r = _MEMO.get(k)
        if r is not None and r[0] is P:
            return r[1]
        z = self.c.material(P)
        _MEMO[k] = (P, z)
        return z

    def bounds(self):
        return self.c.bounds()

    def prune(self, lo, hi, band):
        k = (np.asarray(lo, F).tobytes(), np.asarray(hi, F).tobytes(), TEXTURE_MODE[0])
        r = self._prune.get(k)
        if r is not None and r[0] >= band:
            return r[1]
        b = float(band) + 0.25 * float(np.max(np.asarray(hi) - np.asarray(lo)))
        c = self.c.prune(lo, hi, b)
        pruned = None if c is None else (self if c is self.c else Shared(c))
        if len(self._prune) > 4096:
            self._prune.clear()
        self._prune[k] = (b, pruned)
        return pruned

    def count(self):
        return self.c.count()


def share(shape):
    return shape if isinstance(shape, Shared) else Shared(shape)
