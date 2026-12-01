"""Minimal rigged example: a simple mimic chest (hinged lid, body, long curling tongue, teeth) + 3 animations.
46 x 30 x ~37 cm, front +Z, floor at y=0. At rest the mouth is open 15 degrees: the lid touches the body only at
the hinge (if the lid were fused to the body everywhere, the seam would stretch when it opens)."""
import math
from whittle import *

wood = Material("#4a3427", roughness=0.85, pattern=(0.25, (0.25, 0.0035, 0.006)))
iron = Material("#4c4e54", roughness=0.55, metal=1, pattern=(0.15, 0.01))
flesh = Material("#3a1216", roughness=0.7)              # inside of the mouth
tooth_m = Material("#d9cdb0", roughness=0.45)
tongue_m = Material("#a3263c", roughness=0.35)

G, D, H = 0.46, 0.30, 0.20          # width (x), depth (z), body height
R = D / 2                            # lid radius
WALL = 0.024
HINGE = (0, H, -D / 2)             # the lid rotates about this axis (x)
OPEN = -15                           # mouth opening at rest (degrees; negative = opens)

# --- body: solid box + bands, then the mouth cavity (lower jaw)
body = Box((0, H / 2, 0), (G, H, D), chamfer=0.006, m=wood)
for x in (-0.15, 0.15):
    body = plate(body, Box((x, (H - 0.008) / 2, 0), (0.044, H - 0.008, 0.4)), 0.005, chamfer=0.0016, m=iron)
for sx in (-1, 1):
    for sz in (-1, 1):
        body = plate(body, Box((sx * G / 2, 0.0, sz * D / 2), (0.11, 0.11, 0.11)), 0.004, chamfer=0.0015, m=iron)
mouth_cavity = Box((0, H / 2 + 0.07, 0), (G - 2 * WALL, H, D - 2 * WALL), round=0.02)
body = subtract(body, mouth_cavity, round=0.004, inner=flesh)
# 8 degree bevel on top of the back wall: at the hinge, lid and body touch only on the outer edge
# (so the inner edge does not stretch when the lid opens)
back_bevel = intersect(Plane(HINGE, (0, -1, -math.tan(math.radians(8)))), Box((0, H, -D / 2 + 0.03), (G + 0.02, 0.04, 0.06)))
body = subtract(body, back_bevel, inner=wood)

# lower teeth: upward-pointing cones along the front and side inner edges (gap where the tongue comes out)
lower_teeth = []
for x in [-0.17, -0.12, -0.075, -0.03, 0.105, 0.15, 0.19]:
    z = D / 2 - WALL * 0.6
    lower_teeth.append(Capsule((x, H - 0.012, z), (x, H + 0.024, z - 0.006), 0.010, 0.0015, m=tooth_m))
for sx in (-1, 1):
    for z in (-0.05, 0.0, 0.06):
        xx = sx * (G / 2 - WALL * 0.6)
        lower_teeth.append(Capsule((xx, H - 0.012, z), (xx - sx * 0.005, H + 0.016, z), 0.009, 0.0015, m=tooth_m))
body = union(body, *lower_teeth).bone("body")

# --- lid: built closed, hollowed, then opened OPEN degrees about the hinge
lid = intersect(Cylinder((-G / 2, H, 0), (G / 2, H, 0), R, chamfer=0.006, m=wood),
                Box((0, H + R / 2 + 0.001, 0), (G + 0.02, R + 0.002, D + 0.02), m=wood))   # lower edge face is wood too
for x in (-0.15, 0.15):
    lid = plate(lid, Box((x, H + 0.008 + 0.1, 0), (0.044, 0.2, 0.4)), 0.005, chamfer=0.0016, m=iron)
lid = plate(lid, Box((0, H + 0.02, D / 2), (0.085, 0.07, 0.06)), 0.006, chamfer=0.002, m=iron)   # lock
lid_hollow = intersect(Cylinder((-G / 2 + WALL, H, 0), (G / 2 - WALL, H, 0), R - WALL),
                       Box((0, H + R / 2 - 0.02, 0), (G, R + 0.04, D)))
lid = subtract(lid, lid_hollow, round=0.004, inner=flesh)
upper_teeth = []
for x in [-0.15, -0.095, -0.045, 0.125, 0.175]:
    z = D / 2 - WALL * 0.8
    upper_teeth.append(Capsule((x, H + 0.012, z), (x, H - 0.02, z - 0.004), 0.009, 0.0015, m=tooth_m))
for sx in (-1, 1):
    for z in (0.03, 0.09):
        xx = sx * (G / 2 - WALL * 0.7)
        upper_teeth.append(Capsule((xx, H + 0.012, z), (xx - sx * 0.004, H - 0.016, z), 0.008, 0.0015, m=tooth_m))
lid = union(lid, *upper_teeth).rotate(x=OPEN, center=HINGE).bone("lid", soft=0.004)   # narrow seam: only the hinge line blends

# --- hinge knuckles: tie body and lid together on the hinge axis (weights come from the nearest part)
hinge = union(*[Cylinder((x - 0.03, HINGE[1], HINGE[2] - 0.004), (x + 0.03, HINGE[1], HINGE[2] - 0.004),
                         0.013, chamfer=0.002, m=iron) for x in (-0.15, 0.15)]).bone("body")

# --- tongue: comes out of the mouth floor, hangs over the front edge, the tip curls (5-bone chain)
tongue_path = [(0.05, 0.085, -0.05), (0.055, 0.15, 0.03), (0.06, 0.238, 0.13), (0.065, 0.215, 0.205),
               (0.06, 0.12, 0.225), (0.045, 0.075, 0.195)]
tongue_joints = curve_points(tongue_path, 6)
tongue = tube(tongue_path, [0.022, 0.019, 0.014, 0.013, 0.011, 0.008], m=tongue_m)
tongue = tongue.bone("tongue_1", "tongue_2", "tongue_3", "tongue_4", "tongue_5")

mimic = union(union(body, lid, hinge), tongue, k=0.012)

bones = [
    Bone("root", (0, 0, 0), weight=False),               # ground control: hops, lunges
    Bone("body", (0, 0.0, 0), tip=(0, H, 0), parent="root"),
    Bone("lid", HINGE, tip=(0, H + R, 0.05), parent="body"),
    Bone("tongue_1", tongue_joints[0], parent="body"),
    Bone("tongue_2", tongue_joints[1], parent="tongue_1"),
    Bone("tongue_3", tongue_joints[2], parent="tongue_2"),
    Bone("tongue_4", tongue_joints[3], parent="tongue_3"),
    Bone("tongue_5", tongue_joints[4], tip=tongue_joints[5], parent="tongue_4"),
]


def tongue_wave(amplitude, period, delay, sideways=0.0):
    """Delayed wave along the chain: the phase shifts and the amplitude grows toward the tip (a whip)."""
    return {f"tongue_{i}": {"rotate": wave((amplitude * (0.5 + 0.25 * i), sideways * i, 0), period, phase=-delay * i)}
            for i in range(1, 6)}


idle = Animation("Idle", 2.4, {
    "body": {"scale": lambda t: (1 + 0.012 * math.sin(2 * math.pi * t / 2.4), 1 - 0.018 * math.sin(2 * math.pi * t / 2.4),
                                 1 + 0.012 * math.sin(2 * math.pi * t / 2.4))},
    "lid": {"rotate": wave((-5, 0, 0), 2.4, phase=0.1)},              # breathing: the mouth opens a little and closes
    **tongue_wave(4, 2.4, 0.08, sideways=1.5),
})

walk = Animation("Walk", 0.8, {
    # hopping in place: two hops, squash on landing
    "root": {"translate": lambda t: (0, 0.045 * abs(math.sin(2 * math.pi * t / 0.8)), 0)},
    "body": {"rotate": wave((5, 0, 3), 0.8, phase=0.15),
             "scale": lambda t: (1, 1 - 0.05 * max(0.0, math.cos(2 * math.pi * t / 0.4)) ** 6, 1)},
    "lid": {"rotate": lambda t: (-8 * abs(math.sin(2 * math.pi * t / 0.8 + 0.6)), 0, 0)},
    **tongue_wave(9, 0.4, 0.1),
})

bite = Animation("Bite", 1.2, {
    "root": {"translate": [(0, (0, 0, 0)), (0.3, (0, 0, -0.03), "ease_out"), (0.45, (0, 0.05, 0.14), "ease_in"),
                           (0.62, (0, 0, 0.16)), (1.2, (0, 0, 0), "ease_in_out")]},
    "body": {"rotate": [(0, (0, 0, 0)), (0.3, (-10, 0, 0)), (0.45, (14, 0, 0)), (0.7, (4, 0, 0)), (1.2, (0, 0, 0))]},
    # wind-up: closes the mouth; lunging: opens it all the way; slams shut accelerating; then back to rest
    # (the 3rd item of a key is the curve used to ARRIVE at that key)
    "lid": {"rotate": [(0, (0, 0, 0)), (0.28, (12, 0, 0)), (0.45, (-55, 0, 0), "ease_out"), (0.56, (14, 0, 0), "ease_in"),
                       (0.75, (10, 0, 0)), (1.2, (0, 0, 0), "ease_in_out")]},
    # tongue: the tip curls outward during the wind-up, shoots forward out of the mouth on the lunge,
    # and comes back before the lid closes
    "tongue_2": {"rotate": [(0, (0, 0, 0)), (0.28, (6, 0, 0)), (0.45, (-16, 0, 0)), (0.56, (8, 0, 0)), (1.2, (0, 0, 0))]},
    "tongue_3": {"rotate": [(0, (0, 0, 0)), (0.28, (4, 0, 0)), (0.45, (-18, 0, 0)), (0.58, (3, 0, 0)), (1.2, (0, 0, 0))]},
    "tongue_4": {"rotate": [(0, (0, 0, 0)), (0.28, (-14, 0, 0)), (0.47, (-28, 0, 0)), (0.62, (6, 0, 0)), (1.2, (0, 0, 0))]},
    "tongue_5": {"rotate": [(0, (0, 0, 0)), (0.28, (-22, 0, 0)), (0.5, (-30, 0, 0)), (0.66, (10, 0, 0)), (1.2, (0, 0, 0))]},
}, loop=False)

MODEL = Model(mimic, name="mimic_simple", triangles=15000, texture=2048, hard_angle=40, voxel=0.0013,   # hollow inside: lots of surface, memory < 4 GB
              bones=bones, animations=[idle, walk, bite])
