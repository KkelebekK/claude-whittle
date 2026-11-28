"""Hard-surface helpers: surface-following plates, recesses, panel grooves, holes, rivet/screw arrays."""
from __future__ import annotations

import math
import numpy as np

from .shapes import (F, share, clear_memo, Union, Transform, Intersection, Sphere, Box, Cylinder, HexPrism, Shape, Complement, Membrane,
                    Difference, _ready_mat, _v)


def plate(body, region, thickness, chamfer=0.0, round=0.0, m=None, groove=0.0):
    """Adds a raised armour plate that follows the body surface, limited to the inside of 'region'.

    thickness: how far it rises from the surface. chamfer/round: plate edge. groove: width of a thin parting
    line cut around the plate (0 = none). Returns body + plate (one shape)."""
    body = share(body)
    top = body.inflate(thickness)
    p = Intersection([top, region], chamfer=chamfer, round=round)
    if m is not None:
        p = p.paint(m)
    out = Union([body, p])
    if groove > 0:
        deep = max(thickness, groove) * 1.5
        slot = Intersection([Membrane(region, groove), Complement(body.shrink(deep)), body.inflate(thickness * 2 + groove)])
        out = Difference(out, [slot])
    return out


def recess(body, region, depth, chamfer=0.0, round=0.0, inner=None):
    """Pushes the body surface inward by 'depth' inside 'region' (the floor stays parallel to the surface)."""
    body = share(body)
    cut = Intersection([region, Complement(body.shrink(depth))])
    return Difference(body, [cut], chamfer=chamfer, round=round, inner=inner)


def groove(body, cutter, width, depth, chamfer=None, inner=None):
    """Panel line: cuts a groove where the 'cutter' surface (e.g. Plane, Sphere) crosses the body.
    chamfer defaults to 35% of the width (an unchamfered groove bakes poorly into the normal map)."""
    if chamfer is None:
        chamfer = width * 0.35
    body = share(body)
    slot = Intersection([Membrane(cutter, width), Complement(body.shrink(depth)), body.inflate(width * 2)])
    return Difference(body, [slot], chamfer=chamfer, inner=inner)


def hole(body, a, b, r, chamfer=0.0, inner=None):
    """Cylindrical hole from a to b (a and b should lie on either side of the surface)."""
    return Difference(body, [Cylinder(a, b, r)], chamfer=chamfer, inner=inner)


# ---------------------------------------------------------------- snapping to the surface
def _to_surface(body, points, step=6):
    P = np.asarray(points, float).reshape(-1, 3).astype(F)
    eps = F(1e-4)
    k = np.array([[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]], F)
    for _ in range(step):
        X = np.concatenate([P] + [P + kk * eps for kk in k])
        v = body.distance(np.ascontiguousarray(X.T)).reshape(5, len(P))
        g = (k[:, None, :] * v[1:, :, None]).sum(0)
        g /= np.maximum(np.linalg.norm(g, axis=1, keepdims=True), F(1e-12))
        P = P - v[0][:, None] * g
    X = np.concatenate([P] + [P + kk * eps for kk in k])
    v = body.distance(np.ascontiguousarray(X.T)).reshape(5, len(P))
    g = (k[:, None, :] * v[1:, :, None]).sum(0)
    g /= np.maximum(np.linalg.norm(g, axis=1, keepdims=True), F(1e-12))
    clear_memo()
    return P.astype(float), g.astype(float)


def _basis(n, angle):
    n = n / np.linalg.norm(n)
    a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 0, 1.0])
    t = np.cross(n, a)
    t /= np.linalg.norm(t)
    b = np.cross(t, n)
    ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    t, b = t * ca + b * sa, -t * sa + b * ca
    return np.stack([t, n, b], axis=1)  # local x,y,z -> world; local +Y = normal


def rivets(body, points, radius, height=None, head="dome", m=None, angle=None, snap=True):
    """Snaps the points onto the body surface and places a head on each, aligned with the surface normal.

    head: 'dome' (round rivet), 'flat' (chamfered flat head), 'hex' (bolt), 'screw' (slotted),
          'star' (cross-slotted). Returns the union of the heads only (not the body) -> add with union(body, ...).
    angle: screw slot angle (degrees); None varies it per screw."""
    m = _ready_mat(m)
    r = float(radius)
    hy = float(height if height is not None else (0.45 * r if head == "dome" else 0.35 * r))
    P = np.asarray(points, float).reshape(-1, 3)
    if len(P) == 0:
        raise ValueError("rivets: empty point list")
    if snap:
        P, N = _to_surface(body, P)
    else:
        N = np.tile([0, 1.0, 0], (len(P), 1))
    local = _head_shape(head, r, hy, m)
    heads = []
    for i, (p, n) in enumerate(zip(P, N)):
        a = (angle if angle is not None else (37.0 * i) % 180)
        R = _basis(n, a)
        heads.append(Transform(local, R, p, 1.0))
    return Union(heads)


def _head_shape(head, r, hy, m):
    embed = r * 0.6  # part sunk below the surface (no gap on curved surfaces)
    if head == "dome":
        R = (r * r + hy * hy) / (2 * hy)
        return Intersection([Sphere((0, hy - R, 0), R, m=m), Cylinder((0, -embed, 0), (0, hy * 1.01, 0), r * 1.001)])
    if head == "flat":
        return Cylinder((0, -embed, 0), (0, hy, 0), r, chamfer=min(hy, r) * 0.45, m=m)
    if head == "hex":
        return Intersection([HexPrism((0, -embed, 0), (0, hy, 0), r * 0.866, m=m),
                        Cylinder((0, -embed, 0), (0, hy, 0), r * 0.99, chamfer=hy * 0.3)])
    if head in ("screw", "star"):
        shank = Cylinder((0, -embed, 0), (0, hy, 0), r, round=min(hy, r) * 0.35, m=m)
        yw, yd = r * 0.22, hy * 0.55
        slit = [Box((0, hy, 0), (r * 2.4, yd * 2, yw))]
        if head == "star":
            slit.append(Box((0, hy, 0), (yw, yd * 2, r * 2.4)))
        return Difference(shank, slit)
    raise ValueError(f"rivets: unknown head '{head}' (dome, flat, hex, screw, star)")


# ---------------------------------------------------------------- point arrays
def line_points(a, b, n, ends=True):
    """n points from a to b. ends=False: evenly spaced, excluding the end points."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if ends:
        t = np.linspace(0, 1, n)
    else:
        t = (np.arange(n) + 0.5) / n
    return a[None] * (1 - t[:, None]) + b[None] * t[:, None]


def arc_points(center, axis, radius, n, start=0.0, angle=360.0, zero_dir=None):
    """n points on a ring/arc around the axis (degrees). The angle starts at zero_dir and grows by the
    right-hand rule around the axis (axis=(1,0,0), zero_dir=(0,0,1) -> from +z towards -y; for an upward arc
    use axis=(-1,0,0))."""
    c = np.asarray(center, float)
    e = np.asarray(axis, float)
    e /= np.linalg.norm(e)
    if zero_dir is None:
        a = np.array([1.0, 0, 0]) if abs(e[0]) < 0.9 else np.array([0, 0, 1.0])
        u = np.cross(e, a)
        u = np.cross(u, e)
    else:
        u = np.asarray(zero_dir, float)
        u = u - e * np.dot(u, e)
    u /= np.linalg.norm(u)
    v = np.cross(e, u)
    full = abs(angle) >= 359.999
    t = np.radians(start + angle * (np.arange(n) / (n if full else max(n - 1, 1))))
    return c[None] + radius * (np.cos(t)[:, None] * u[None] + np.sin(t)[:, None] * v[None])


def grid_points(corner, u, v, nu, nv):
    """Grid corner + i*u/(nu-1) + j*v/(nv-1) (u, v are edge vectors)."""
    k, u, v = (np.asarray(x, float) for x in (corner, u, v))
    i = np.linspace(0, 1, nu)
    j = np.linspace(0, 1, nv)
    return (k[None, None] + i[:, None, None] * u[None, None] + j[None, :, None] * v[None, None]).reshape(-1, 3)


def edge_points(edge_pts, n, inset=0.0, center=None):
    """n evenly spaced points along a closed polygon outline (list of corners). inset>0: pull towards the centre."""
    K = np.asarray(edge_pts, float)
    K2 = np.vstack([K, K[:1]])
    seg = np.linalg.norm(np.diff(K2, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    t = np.arange(n) / n * s[-1]
    out = np.stack([np.interp(t, s, K2[:, i]) for i in range(3)], 1)
    if inset:
        c = K.mean(0) if center is None else np.asarray(center, float)
        d = c[None] - out
        out = out + d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9) * inset
    return out


def copies(shape, offsets):
    """Places copies of the shape at the given offsets."""
    return Union([shape.translate(*p) for p in np.asarray(offsets, float).reshape(-1, 3)])
