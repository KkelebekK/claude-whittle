"""Iron-banded, riveted wooden chest (hard surface). 42 x 34 x 28 cm, front +Z, floor at y=0."""
import math
from whittle import *

wood = Material("#8b5a34", roughness=0.82, pattern=(0.28, (0.25, 0.0035, 0.006)))   # long grain along x
wood_dark = Material("#5e3a20", roughness=0.9)
iron = Material("#6b6e74", roughness=0.5, metal=1, pattern=(0.15, 0.01))
brass = Material("#c0913f", roughness=0.35, metal=1)
dark = Material("#0d0b0a", roughness=0.9)

G, D, H = 0.42, 0.28, 0.20          # width (x), depth (z), body height
R = D / 2                            # lid radius (half cylinder)

# --- wooden body and half-cylinder lid
body = Box((0, H / 2, 0), (G, H, D), chamfer=0.006, m=wood)
# the lid is sunk 3 cm into the body: two solids that merely touch leave SDF ~0 at the interface,
# and a groove would leak into that crack
lid = intersect(Cylinder((-G / 2, H, 0), (G / 2, H, 0), R, chamfer=0.006, m=wood),
                Box((0, H + R / 2 - 0.013, 0), (G + 0.02, R + 0.03, D + 0.02)))
chest = union(body, lid)

# parting line between lid and body (a real groove that goes into the mesh)
chest = groove(chest, Plane((0, H, 0), (0, 1, 0)), 0.004, 0.006, inner=dark)

# plank lines: thin grooves baked into the textures only (horizontal on the body, along the axis on the lid)
slots = [Membrane(Plane((0, y, 0), (0, 1, 0)), 0.0025) for y in (0.05, 0.1, 0.15)]
lid_slots = []
for a in (35, 70, 110, 145):
    t = math.radians(a)
    lid_slots.append(Membrane(Plane((0, H, 0), (0, math.cos(t), math.sin(t))), 0.0025))
slots.append(intersect(union(lid_slots), Box((0, H + R / 2 + 0.005, 0), (G + 0.02, R + 0.01, D + 0.02))))
chest = share(chest)   # used twice below: evaluate it once
plank_groove = intersect(union(slots), Complement(chest.shrink(0.0018)))
chest = subtract(chest, plank_groove.detail(), chamfer=0.0008, inner=wood_dark)

# --- iron bands: plates that follow the surface (wrap body and lid)
for x in (-0.13, 0.13):
    chest = plate(chest, Box((x, 0.2, 0), (0.042, 0.6, 0.6)), 0.0045, chamfer=0.0016, m=iron)
# corner brackets (bottom corners)
for sx in (-1, 1):
    for sz in (-1, 1):
        corner = Box((sx * G / 2, 0.0, sz * D / 2), (0.11, 0.11, 0.11))
        chest = plate(chest, corner, 0.004, chamfer=0.0015, m=iron)
# lid rim strip (front and back lower edge)
chest = plate(chest, Box((0, H + 0.016, 0), (G - 0.02, 0.022, 0.6)), 0.003, chamfer=0.0012, m=iron)

# --- lock plate + keyhole (brass)
lock = Box((0, H - 0.018, D / 2), (0.08, 0.095, 0.05))
chest = plate(chest, lock, 0.006, chamfer=0.0022, m=brass)
keyhole = union(Cylinder((0, H - 0.01, D / 2 - 0.01), (0, H - 0.01, D / 2 + 0.02), 0.0065),
                Box((0, H - 0.024, D / 2 + 0.005), (0.0055, 0.026, 0.03)))
chest = subtract(chest, keyhole, chamfer=0.001, inner=dark)

# --- rivets: on the bands, corners and lock (baked into the textures)
points = []
for x in (-0.13, 0.13):
    points += list(line_points((x, 0.02, D / 2), (x, H - 0.03, D / 2), 4))          # front
    points += list(line_points((x, 0.02, -D / 2), (x, H - 0.03, -D / 2), 4))        # back
    points += list(arc_points((x, H, 0), (-1, 0, 0), R, 7, start=15, angle=150,
                              zero_dir=(0, 0, 1)))                                 # lid arc
for sx in (-1, 1):
    for sz in (-1, 1):
        points += [(sx * (G / 2 - 0.035), 0.018, sz * D / 2), (sx * G / 2, 0.018, sz * (D / 2 - 0.035)),
                   (sx * (G / 2 - 0.012), 0.04, sz * D / 2)]
points += [(sx * 0.028, H - 0.018 + sy * 0.034, D / 2) for sx in (-1, 1) for sy in (-1, 1)]
chest = union(chest, rivets(chest, points, 0.0055, head="dome", m=iron).detail())

# --- side handles: ring + bolted mounting plate
for sx in (-1, 1):
    x = sx * (G / 2 + 0.004)
    chest = plate(chest, Box((sx * G / 2, 0.135, 0), (0.05, 0.05, 0.07)), 0.005, chamfer=0.002, m=iron)
    ring = Torus((x + sx * 0.008, 0.12, 0), 0.032, 0.0055, axis=(1, 0, 0), m=iron)
    ring = intersect(ring, Box((x, 0.08, 0), (0.08, 0.08, 0.1)))   # only the lower half hangs out
    pins = union([Cylinder((x, 0.122, sz * 0.032), (x + sx * 0.014, 0.122, sz * 0.032), 0.007, chamfer=0.002, m=iron)
                  for sz in (-1, 1)])
    chest = union(chest, ring, pins)
    chest = union(chest, rivets(chest, [(sx * G / 2, 0.15, sz * 0.022) for sz in (-1, 1)],
                                0.005, head="hex", m=iron))

MODEL = Model(chest, name="chest", triangles=16000, texture=2048, hard_angle=40)
