"""Mimic: a monster disguised as a treasure chest, mouth wide open. Front +Z, floor at y=0, chest ~52 cm wide.

The result of a 15-checkpoint whittle loop started from a short brief (dark fantasy, near-black low-saturation
materials plus one saturated color, hand-painted feel, ~15k triangles, rigged with idle / walk / attack).
Visual language: near-black wood and iron + ONE saturated color (poison green: eyes, depth of the throat, keyhole).
Teeth and claws contrast by value, never by hue."""
import math
from whittle import *

# Near-black but not dead: darker than this the grain disappears in close-ups, lighter turns it into a caramel
# pirate chest. Long thick fibers (26 cm along x) read as hand-painted boards instead of photographic noise.
wood = Material("#3f2e1e", roughness=0.88, pattern=(0.46, (0.26, 0.010, 0.018)))   # thick grain along x
wood_dark = Material("#1d140d", roughness=0.92)
iron = Material("#3b3f46", roughness=0.55, metal=1, pattern=(0.16, 0.01))
iron_dark = Material("#26292d", roughness=0.62, metal=1)
flesh = Material("#251117", roughness=0.6)
flesh_dark = Material("#120809", roughness=0.65)
# mouth-interior accents, so the palate is not a flat plane next to the worn outside
mouth_light = Material("#40212a", roughness=0.74)
mouth_wet = Material("#4d2932", roughness=0.5)   # wet sheen on top of the palate ridges
# Tongue: dark and fully matte. A pink tongue would be a second saturated color competing with the poison green, and
# a glossy one turns into one big white highlight. The fine pattern bakes into albedo + roughness as pores.
tongue_m = Material("#6b2831", roughness=0.96, pattern=(0.54, 0.0045))
tongue_fleck_a = Material("#6e2f33", roughness=0.95, pattern=(0.3, 0.008))   # one step lighter than the base
tongue_fleck_b = Material("#581f29", roughness=0.95, pattern=(0.3, 0.008))   # one step darker than the base
tongue_dark = Material("#3b1620", roughness=0.95, pattern=(0.2, 0.013))   # groove along the middle of the tongue
# wet accent: almost the base value; anything lighter reads as a glued-on pink patch
tongue_light = Material("#763840", roughness=0.92)
# Bone, not plastic: yellowed values and a porous pattern. Three tones so the teeth look painted one by one.
tooth_m = Material("#9c8f73", roughness=0.6, pattern=(0.22, 0.0045))   # porous, yellowing bone
tooth_old = Material("#847355", roughness=0.68, pattern=(0.26, 0.005))   # yellowed, stained bone
tooth_stain = Material("#554b3a", roughness=0.78, pattern=(0.3, 0.004))   # crack / dirt shadow
tooth_cold = Material("#8b8a7c", roughness=0.64, pattern=(0.2, 0.005))   # cold grey bone
grime = Material("#130d08", roughness=0.95)   # contact shadow where teeth sink into the wood
# desaturated rust, light enough not to swallow the value of the iron
rust = Material("#6d4a33", roughness=0.95, pattern=(0.3, 0.007))
flesh_light = Material("#32201f", roughness=0.72)   # painted light on top of legs and tail
poison = Material("#3ef07c", roughness=0.25)   # the single saturated color
poison_dark = Material("#25ad57", roughness=0.3)   # outer ring of the iris: the darker rim makes it read as a sphere
dark = Material("#0a0808", roughness=0.95)

W, D, H = 0.52, 0.36, 0.22   # body: width (x), depth (z), height
R = D / 2   # lid radius
# Much wider and the lid stands upright: the model gets tall and reads as a wheel from the side.
OPEN = 50.0   # opening angle of the lid (degrees)
# Sideways tilt. A level lid is the same width as the body, so front and back silhouettes were one rectangle on top of
# another; the tilt makes the top edge diagonal and counterweights the tongue that spills out on the right.
TILT = -8.0
# The hinge is on the top back EDGE of the body. With the axis inside the box the open lid sinks into the body and
# they fuse over a wide volume that tears when rigged. The 6 mm inset is the overlap that keeps the parts connected.
HINGE = (0, H, -D / 2 + 0.006)   # hinge: x axis


def on_lid(s):
    """Moves a shape built in the closed-chest frame onto the opened lid."""
    return s.rotate(x=-OPEN, z=TILT, center=HINGE)


def on_lid_point(p):
    """Same transform as on_lid(), for a single point (tooth roots are needed in world space)."""
    t, u = math.radians(-OPEN), math.radians(TILT)
    dy, dz = p[1] - HINGE[1], p[2] - HINGE[2]
    y1 = dy * math.cos(t) - dz * math.sin(t)
    z1 = HINGE[2] + dy * math.sin(t) + dz * math.cos(t)
    dx = p[0] - HINGE[0]
    return (HINGE[0] + dx * math.cos(u) - y1 * math.sin(u),
            HINGE[1] + dx * math.sin(u) + y1 * math.cos(u), z1)


def tooth_row(points, direction, length, root_r, jitter=0.35, seed=0, m=None, floor_y=None):
    """Pointed teeth of irregular length / thickness growing from the points along 'direction'.

    floor_y: no tooth tip goes below this y. The lid is tilted sideways, so the upper teeth on the low side would
    stab into the body wall: that weld sits far from the hinge and tears the skin when the lid bone rotates.
    """
    n = math.sqrt(sum(c * c for c in direction))
    u = [c / n for c in direction]
    teeth = []
    for i, p in enumerate(points):
        f = 1.0 + jitter * math.sin(1.73 * i + 2.1 * seed)
        b = length * f
        if floor_y is not None and u[1] < -0.1:
            b = max(0.012, min(b, (p[1] - floor_y) / -u[1]))
        tip = (p[0] + u[0] * b, p[1] + u[1] * b, p[2] + u[2] * b)
        r = root_r * (0.92 + 0.16 * math.cos(2.37 * i + 1.3 * seed))
        teeth.append(Capsule(p, tip, r, root_r * 0.10, m=m or tooth_m))
    return union(teeth, k=0.003)


# --- lower jaw: chest body with a hollowed mouth
body = Box((0, H / 2, 0), (W, H, D), chamfer=0.008, m=wood)
mouth_cavity = Box((0, H - 0.02, 0.005), (W - 0.07, 0.20, D - 0.07), round=0.03)
body = subtract(body, mouth_cavity, chamfer=0.004, inner=flesh)
# Belly arch: negative space under the body so the corner masses read as feet instead of lumps under a box. The cut
# edges stay 9 cm away from the hip centers, outside the influence of the leg seams.
body = subtract(body, Box((0, -0.004, 0), (0.25, 0.120, D + 0.06), round=0.022),
                chamfer=0.004, inner=wood_dark)
# plate() raises EVERY surface inside its region: without subtracting the mouth, the bands would come out as rails on
# the throat too.
mouth_inner = mouth_cavity.inflate(0.006)

# --- upper jaw: half-cylinder lid, hollowed (palate)
lid = intersect(Cylinder((-W / 2, H, 0), (W / 2, H, 0), R, chamfer=0.008, m=wood),
                Box((0, H + R / 2 + 0.01, 0), (W + 0.02, R + 0.02, D + 0.02)))
PALATE_R = R - 0.05   # thick shell: the eye domes must not poke out of the lid's back
palate_cavity = intersect(Cylinder((-W / 2 + 0.05, H - 0.01, 0), (W / 2 - 0.05, H - 0.01, 0), PALATE_R),
                          Box((0, H + R / 2, 0), (W, R, D)))
lid = subtract(lid, palate_cavity, chamfer=0.004, inner=flesh)

# Palate ridges (rugae): with the lid open the palate is the largest surface of the mouth. (angle, x start, x end,
# thickness): uneven lengths and positions, because equal ridges read as a louver grille. They skip the eye area.
PALATE_RIDGES = ((-74, -0.19, 0.20, 1.15), (-56, -0.21, 0.12, 0.85),
                 (-38, -0.13, 0.21, 1.0), (46, -0.20, 0.16, 0.9),
                 (62, -0.15, 0.21, 1.2), (78, -0.21, 0.09, 0.8))


def palate_capsule(t, x0, x1, r, inset=0.0):
    """Capsule at angle t on the palate arc, pushed 'inset' out of the shell surface into the mouth."""
    rr = PALATE_R - inset
    cy = (H - 0.01) + rr * math.cos(math.radians(t))
    cz = rr * math.sin(math.radians(t))
    return Capsule((x0, cy, cz), (x1, cy, cz), r, m=flesh)


palate_ridges = [palate_capsule(_t, _x0, _x1, 0.0056 * _k) for _t, _x0, _x1, _k in PALATE_RIDGES]
lid = union(lid, union(palate_ridges, k=0.004).detail(), k=0.005)

# --- eyes: domes on the palate. With the lid open the palate is a ceiling facing forward-down, so from an
# over-the-shoulder camera the eyes look straight at the player. At 14 degrees (0 = top of the lid) they hang
# below the fence of upper teeth; further forward the teeth cover them like bars.
EYE_ANGLE = 14.0
_eye_n = (math.cos(math.radians(EYE_ANGLE)), math.sin(math.radians(EYE_ANGLE)))   # surface normal (y, z)


def eye_center(inset=0.0):
    """Eye point on the palate surface; inset > 0 shifts the center toward the mouth cavity."""
    rr = PALATE_R - inset
    return (0.098, (H - 0.01) + _eye_n[0] * rr, _eye_n[1] * rr)


def eye_sphere(r, inset=0.0, m=None):
    return Sphere(eye_center(inset), r, m=m).mirror("x")


# Sphere center exactly ON the palate surface: half stays in the shell, half bulges into the mouth. A flat lens
# sunk into the shell neither bulges nor lets paint reach its surface.
lid = union(lid, eye_sphere(0.042, m=flesh_dark), k=0.012)

# lid irons (closed frame: aligned with the bands on the body)
lid = share(lid)
palate_inner = palate_cavity.inflate(0.006)
for x in (-0.15, 0.15):
    lid = plate(lid, subtract(Box((x, H + 0.1, 0), (0.046, 0.6, 0.6)), palate_inner),
                0.005, chamfer=0.0018, m=iron)

# Lid boards: radial grooves like barrel staves, placed on both sides of the eyes. The intersections keep them on the
# cylindrical back only: not on the palate (12 mm margin) and not on the flat end disks, where radial lines would
# read as a wheel.
lid = share(lid)
lid_grooves = []
for a in (20, 50, 75, 105, 130, 160):
    t = math.radians(a)
    lid_grooves.append(Membrane(Plane((0, H, 0), (0, math.cos(t), math.sin(t))), 0.0028))
lid = subtract(lid, intersect(intersect(intersect(union(lid_grooves), Complement(lid.shrink(0.002))),
                                        Complement(palate_cavity.inflate(0.012))),
                              Box((0, H + 0.1, 0), (0.49, 0.62, 0.62))).detail(),
               chamfer=0.001, inner=wood_dark)
lid = on_lid(lid)

# upper teeth, rooted in WORLD space on the rim of the raised lid: built closed and rotated along with it they stick
# forward and form a comb in front of the eyes
upper_front_roots = [on_lid_point(p) for p in
                     line_points((-0.215, H + 0.012, R - 0.030), (0.215, H + 0.012, R - 0.030), 9)]
# 3 thick side teeth: more and thinner ones turn the side silhouette into a messy comb
upper_side_roots = [on_lid_point((sx * (W / 2 - 0.020), H + 0.012, z)) for sx in (-1, 1)
                    for z in (-0.05, 0.03, 0.11)]
# sparse middle row (gaps read as a broken-toothed mouth and keep the eyes visible), long corner fangs
UPPER_FRONT_SHORT = [upper_front_roots[_i] for _i in (2, 4, 6)]
# The teeth get their OWN label (an inner label beats the outer one): the lid's wide 55 mm hinge blend would otherwise
# let tooth tips near the lower jaw pick up body weight. Same bone, narrow band, no new seam.
lid = union(lid,
            union(tooth_row(upper_front_roots[:2] + upper_front_roots[7:], (0, -1, 0.14), 0.058, 0.017,
                            seed=1, floor_y=0.255),
                  tooth_row(UPPER_FRONT_SHORT, (0, -1, 0.14), 0.022, 0.012, seed=6,
                            floor_y=0.255),
                  tooth_row(upper_side_roots, (0, -1, 0.10), 0.048, 0.019, seed=2,
                            floor_y=0.255)).bone("lid", soft=0.002))

# Broken-board splinters sticking up from the lid rim: the only mass that breaks the flat top contour from the front
# and back. Few and wide, so they read as boards and not as a second row of teeth.
_splinter_n = (0.0, 0.85, 0.53)   # surface normal at the lid rim (the flat face looks along it)
splinters = []
for _x, _length, _width, _lean in ((-0.168, 0.052, 0.058, -0.10), (0.022, 0.042, 0.050, 0.05),
                                   (0.188, 0.058, 0.046, 0.12)):
    _root = on_lid_point((_x, H + 0.006, R - 0.014))
    _tip = (_root[0] + _lean * _length, _root[1] + _length * 0.93, _root[2] + _length * 0.36)
    splinters.append(Tuft(_root, _tip, _width, _width * 0.36, normal=_splinter_n, curl=0.12,
                          fullness=0.15, m=wood))
lid = union(lid, union(splinters, k=0.004), k=0.007)

# Wide hinge seam: where body and lid vertices interlock, a narrow blend stretches hair-thin edges many times over.
# 55 mm is the measured best; wider drags vertices far from the hinge along with the lid.
lid = lid.bone("lid", soft=0.055)

# --- iron bands and corner irons of the body
body = share(body)
for x in (-0.15, 0.15):
    body = plate(body, subtract(Box((x, 0.11, 0), (0.046, 0.6, 0.6)), mouth_inner),
                 0.005, chamfer=0.0018, m=iron)
# Corner irons only cover the bottom 2 cm: every corner is at the foot of a hip, and a sharp plate edge inside
# the hip's influence area tears the leg seam.
for sx in (-1, 1):
    for sz in (-1, 1):
        body = plate(body, Box((sx * W / 2, -0.020, sz * D / 2), (0.12, 0.084, 0.12)), 0.0045,
                     chamfer=0.0016, m=iron)
# hinge straps on the back face, under the hinge knuckles: structure for an otherwise blank wall
for x in (-0.15, 0.15):
    body = plate(body, subtract(Box((x, 0.145, -D / 2), (0.052, 0.17, 0.07)), mouth_inner),
                 0.0045, chamfer=0.0016, m=iron)
# iron lip along the rim of the mouth
body = plate(body, subtract(Box((0, H - 0.012, 0), (W + 0.01, 0.026, D + 0.01)), mouth_inner),
             0.0035, chamfer=0.0014, m=iron)

# lock plate + keyhole glowing poison green
lock = Box((0, H - 0.075, D / 2), (0.095, 0.11, 0.06))
body = plate(body, lock, 0.007, chamfer=0.0024, m=iron_dark)
keyhole = union(Cylinder((0, H - 0.062, D / 2 - 0.01), (0, H - 0.062, D / 2 + 0.03), 0.0085),
                Box((0, H - 0.082, D / 2 + 0.008), (0.007, 0.034, 0.04)))
body = subtract(body, keyhole, chamfer=0.0012, inner=dark)

# board lines: thin baked grooves at uneven heights (even spacing looks like tiles; vertical joints would turn the
# chest into a brick wall)
body = share(body)
plank_grooves = union([Membrane(Plane((0, y, 0), (0, 1, 0)), 0.0028) for y in (0.046, 0.099, 0.160)])
body = subtract(body, intersect(plank_grooves, Complement(body.shrink(0.002))).detail(), chamfer=0.001,
                inner=wood_dark)

# rivets (baked into the texture); none at the bottom corners, a dome inside a hip's influence area tears there
rivet_points = []
for x in (-0.15, 0.15):
    rivet_points += list(line_points((x, 0.025, D / 2), (x, H - 0.035, D / 2), 4))
    rivet_points += list(line_points((x, 0.025, -D / 2), (x, H - 0.035, -D / 2), 4))
for sx in (-1, 1):
    for sz in (-1, 1):
        rivet_points += [(sx * 0.082, 0.078, sz * D / 2)]
rivet_points += [(sx * 0.034, H - 0.075 + sy * 0.04, D / 2) for sx in (-1, 1) for sy in (-1, 1)]
body = union(body, rivets(body, rivet_points, 0.006, head="dome", m=iron).detail())

# --- lower teeth, pointing up from the rim
# no teeth where the tongue crosses the lip: it would swallow them
lower_front = [tuple(p) for p in line_points((-0.205, H - 0.02, R - 0.022), (0.205, H - 0.02, R - 0.022), 9)
               if not -0.020 < p[0] < 0.130]
lower_side = [(sx * (W / 2 - 0.022), H - 0.02, z) for sx in (-1, 1) for z in (-0.07, 0.01, 0.095)]
lower_back = list(line_points((-0.14, H - 0.02, -R + 0.022), (0.14, H - 0.02, -R + 0.022), 5))
body = union(body,
             union(tooth_row(lower_front, (0, 1, -0.12), 0.050, 0.016, seed=3),
                   tooth_row(lower_side, (0, 1, 0), 0.044, 0.018, seed=4),
                   tooth_row(lower_back, (0, 1, 0.12), 0.034, 0.012,
                             seed=5)).bone("body", soft=0.002))

# --- corner tusks curving outward and up: the only mass that breaks the sides of the box silhouette (everything in
# the mouth stays inside the outline). Deliberately asymmetric; a mirrored pair looks lifeless. The tips are just
# thick enough to survive in LOD2. The roots keep clear of the front hips: parts of different bones must not touch,
# contact is what tears the skin here.
tusk_right = tube([(0.244, 0.200, 0.082), (0.300, 0.262, 0.112), (0.342, 0.348, 0.120)],
                  [0.034, 0.026, 0.012], m=tooth_m)
tusk_left = tube([(-0.240, 0.198, 0.092), (-0.292, 0.252, 0.128), (-0.322, 0.322, 0.146)],
                 [0.033, 0.025, 0.013], m=tooth_m)
# cracked, bulging wood collar so the tusks do not look glued on
tusk_collar = union(Ellipsoid((0.244, 0.212, 0.084), (0.054, 0.024, 0.048), m=wood),
                    Ellipsoid((-0.240, 0.210, 0.094), (0.052, 0.023, 0.046), m=wood))
body = union(body, tusk_collar, k=0.016)
body = union(body, tusk_right, tusk_left, k=0.013)

# hinge knuckles ON the rotation axis: they tie lid and body together without stretching as the lid moves
hinge_knuckles = union([Cylinder((x - 0.045, HINGE[1], HINGE[2]), (x + 0.045, HINGE[1], HINGE[2]), 0.023,
                                 chamfer=0.004, m=iron) for x in (-0.15, 0.15)])
body = union(body, hinge_knuckles).bone("body")

# --- tongue: comes out of the throat, crosses the front lip near the middle (from a side edge it reads as an arm
# stuck to the body) and spills out at the front right, its tip pulled back to the edge of the chest outline. It ends
# in a J hook that curls vertically, so the tip has its own silhouette. It stays well clear of the right paw: skin
# weight goes to the nearest labelled part, so even closeness without contact tears when tongue and leg move apart.
tongue_path = [(0.010, 0.098, -0.075), (0.022, 0.136, 0.012), (0.038, 0.180, 0.098),
               (0.056, 0.212, 0.164), (0.100, 0.202, 0.214), (0.150, 0.184, 0.244),
               (0.194, 0.164, 0.252), (0.226, 0.150, 0.248), (0.248, 0.154, 0.236),
               (0.254, 0.172, 0.224), (0.244, 0.188, 0.216)]
# wide and blunt up to the last points: a thin tapering tip reads as a tentacle. The lower limit is ~7 mm, below that
# the shrink / inflate pass on tongue_raw would swallow it.
tongue_radii = [0.034, 0.046, 0.053, 0.044, 0.048, 0.045, 0.038, 0.029, 0.021, 0.014, 0.0105]
# A Membrane slab flattens each section (a round tube reads as a hose).
# mouth + lip section: flat face up
TONGUE_A_C, TONGUE_A_N = (0.033, 0.155, 0.0445), (-0.0802, 0.9057, -0.4164)
# hanging section: flat face forward
TONGUE_B_C, TONGUE_B_N = (0.190, 0.168, 0.242), (-0.0465, 0.0403, 0.9981)
tongue_a = intersect(tube(tongue_path[:5], tongue_radii[:5], m=tongue_m),
                     Membrane(Plane(TONGUE_A_C, TONGUE_A_N), 0.082))
tongue_b = intersect(tube(tongue_path[3:], tongue_radii[3:], m=tongue_m),
                     Membrane(Plane(TONGUE_B_C, TONGUE_B_N), 0.080))
# shrink + inflate rounds the cut edges left by the slabs without losing thickness: hard_angle would split the normals
# there and the flat faces would flash as white diamonds.
tongue_raw = union(tongue_a, tongue_b, k=0.022).shrink(0.007).inflate(0.007)
# Flesh folds: the slab leaves a perfectly flat front that reflects one oval highlight; a few oblique folds break
# it up. Thick capsules buried 9 mm deep give soft 2 mm swellings; thin ones turn into shards at the draft voxel size.
# (Pores are too small for geometry: they come from the material pattern and the painted veins.)
TONGUE_FRONT_Z = 0.273   # flat front at z=0.282; capsule centers 9 mm inside
tongue_folds = [Capsule((_cx - _kx, _cy - _h, TONGUE_FRONT_Z), (_cx + _kx, _cy + _h, TONGUE_FRONT_Z), 0.011,
                        m=tongue_m)
                for _cx, _cy, _h, _kx in ((0.118, 0.196, 0.028, 0.014), (0.164, 0.178, 0.025, -0.012),
                                          (0.204, 0.160, 0.019, 0.010))]
tongue_raw = union(tongue_raw, union(tongue_folds, k=0.008).detail(), k=0.012)
# bone joints sampled from the tongue's own curve
tongue_joints = curve_points(tongue_path, 6)
tongue = tongue_raw.bone("tongue_1", "tongue_2", "tongue_3", "tongue_4", "tongue_5", soft=0.030)

# Contact gap at the lip: a tongue welded to the body over the whole rim tears as soon as the chain moves. It stays
# attached only at the throat. 14 mm = ~4 draft voxels; a narrower gap gets bridged by hair-thin triangles.
lip_gap = intersect(tongue_raw.inflate(0.014), Box((0.055, 0.212, 0.176), (0.28, 0.145, 0.125)))
body = subtract(body, lip_gap, chamfer=0.002, inner=flesh)


def _offset(p, n, d):
    return (p[0] + n[0] * d, p[1] + n[1] * d, p[2] + n[2] * d)


# --- claws: short crouched legs from under the chest. Feet point forward / back, not sideways, so the silhouette
# stays as wide as the chest.
def make_leg(hip_z, s, b):
    """One leg on the +x side. hip_z: z of the hip, s: foot direction (+1 forward, -1 back), b: scale."""
    foot_x = 0.226
    foot_z = hip_z + s * 0.090
    # The limb reads from proportion, not volume: the hip is an egg stretched up and back (x, the direction
    # buried in the body, stays small so the seam ring does not grow), the shin narrows to a wrist, the paw is wider.
    hip = Ellipsoid((W / 2 - 0.044, 0.092 * b, hip_z - s * 0.012),
                    (0.062 * b, 0.078 * b, 0.088 * b), m=flesh_dark)
    shin = Capsule((W / 2 - 0.046, 0.086 * b, hip_z), (foot_x, 0.044, hip_z + s * 0.056),
                   0.050 * b, 0.026 * b, m=flesh_dark)
    wrist = Ellipsoid((foot_x, 0.050, foot_z - s * 0.016), (0.034 * b, 0.028 * b, 0.034 * b), m=flesh_dark)
    paw = Ellipsoid((foot_x, 0.028, foot_z), (0.058 * b, 0.027, 0.060 * b), m=flesh_dark)
    claws = []
    # thick claw tips (7 mm) that survive in the LODs
    for dx, dz in ((-0.032, 0.004), (0.0, 0.018), (0.032, 0.002)):
        root = (foot_x + dx, 0.032, foot_z + s * dz)
        tip = (foot_x + dx * 1.4, 0.005, foot_z + s * (dz + 0.042))
        claws.append(Capsule(root, tip, 0.015 * b, 0.007, m=tooth_m))
    foot = union(hip, shin, wrist, paw, k=0.020)
    # grooves between the toes: a three-toed paw, not a disk
    toe_gaps = union([Capsule((foot_x + dx, 0.055, foot_z - s * 0.010),
                              (foot_x + dx * 1.8, 0.014, foot_z + s * 0.058), 0.0075)
                      for dx in (-0.017, 0.017)])
    return union(subtract(foot, toe_gaps, chamfer=0.002), union(claws, k=0.004), k=0.007)


# one bone per leg (built on +x, the mirrored half goes to the _left bone)
# The hip seam is a ring ~6.5 cm around the pivot, so it stretches in proportion to the leg angle: keep the angles
# small.
leg_front = make_leg(0.112, 1.0, 1.0).bone("leg_front_right", mirror=("_right", "_left"),
                                           soft=0.032).mirror("x")
leg_back = make_leg(-0.112, -1.0, 0.92).bone("leg_back_right", mirror=("_right", "_left"),
                                             soft=0.032).mirror("x")

# --- tail: the cue that this is a creature when seen from behind, and the mass that fills the gap under the open lid.
# Sweeps sideways (a straight-back tail is foreshortened to a lump from behind) past the box outline, over the back
# paw, keeping ~5 cm or more from the paw, the hip and the arc swept by the lid.
tail_path = [(0.000, 0.078, -0.168), (0.034, 0.080, -0.214), (0.092, 0.104, -0.250),
             (0.166, 0.144, -0.258), (0.246, 0.166, -0.248)]
# thick all the way to the tip, so it stays a mass in the LODs
tail_radii = [0.062, 0.054, 0.046, 0.037, 0.028]
tail_joints = curve_points(tail_path, 4)
tail = tube(tail_path, tail_radii, m=flesh_dark).bone("tail_1", "tail_2", "tail_3",
                                                      soft=0.022)
# Cracked wood collar where the tail breaks out. Labelled as body EXPLICITLY: unlabelled it would follow the nearest
# labelled part (the tail) and a piece of the chest wall would swing along.
tail_collar = Ellipsoid((0, 0.078, -0.178), (0.086, 0.068, 0.034),
                        m=wood).bone("body", soft=0.002)

mimic = union(body, lid)
mimic = union(mimic, leg_front, leg_back, k=0.012)
mimic = union(mimic, tail_collar, k=0.018)
mimic = union(mimic, tail, k=0.020)
mimic = union(mimic, tongue, k=0.012)

# --- paint: mouth and poison green accents over the dark wood base
# depth of the throat: the one saturated color, at the very bottom of the mouth
mimic = mimic.paint(flesh_dark, region=Box((0, 0.135, -0.01), (W - 0.1, 0.09, D - 0.1), round=0.03),
                    soft=0.02)
mimic = mimic.paint(poison, region=Box((0, 0.112, -0.01), (W - 0.16, 0.040, D - 0.16), round=0.015),
                    soft=0.025)
# gums: a band of dark flesh at the tooth roots
mimic = mimic.paint(flesh, region=Box((0, H - 0.012, 0), (W - 0.04, 0.03, D - 0.04), round=0.01),
                    soft=0.006)
# contact shadow: a narrow grime band around the rims and at the base of the tusks, so teeth do not look glued on
mimic = mimic.paint(grime, region=Box((0, H - 0.003, 0), (W - 0.028, 0.020, D - 0.028), round=0.008),
                    soft=0.009)
mimic = mimic.paint(grime, region=on_lid(Box((0, H + 0.006, 0), (W - 0.018, 0.024, D - 0.018),
                                             round=0.008)), soft=0.009)
for _p, _r in (((0.244, 0.206, 0.082), 0.058), ((-0.240, 0.204, 0.092), 0.056)):
    mimic = mimic.paint(grime, region=Ellipsoid(_p, (_r, _r * 0.42, _r * 0.9)), soft=0.022)
# a contact shadow of its own for every tooth root (no shadow for the roots without a tooth)
UPPER_FRONT_KEPT = upper_front_roots[:2] + UPPER_FRONT_SHORT + upper_front_roots[7:]
tooth_bases = union([Sphere(_p, 0.021) for _p in list(lower_front) + list(lower_side) + list(lower_back)]
                    + [Sphere(_p, 0.019) for _p in list(UPPER_FRONT_KEPT) + list(upper_side_roots)])
mimic = mimic.paint(grime, region=tooth_bases, soft=0.011)
# per-tooth variation: hand-painted teeth are dirtied one by one, so only scattered subsets are touched
# (a) every third tooth: yellowed old bone
_all_teeth = list(lower_front) + list(lower_side) + list(lower_back) + list(UPPER_FRONT_KEPT) + list(upper_side_roots)
mimic = mimic.paint(tooth_old, soft=0.008, region=union(
    [Sphere(_p, 0.030) for _i, _p in enumerate(_all_teeth) if _i % 3 == 1]))
# (b) another subset: dark crack stain at the base, jagged edge
mimic = mimic.paint(tooth_stain, soft=0.005, region=union(
    [Sphere(_p, 0.019).serrate(0.007, 0.005, irregular=0.85, style="brush", seed=_i)
     for _i, _p in enumerate(_all_teeth) if _i % 4 == 2]))
# (c) a third subset shifts to a cold grey bone, so the row is not two tones of the same paint
mimic = mimic.paint(tooth_cold, soft=0.007, region=union(
    [Sphere(_p, 0.026) for _i, _p in enumerate(_all_teeth) if _i % 5 == 3]))
# (d) tusks: two uneven dirt rings from root to tip, old bone at the tip
for _a, _b, _r, _th in (((0.262, 0.218, 0.092), (0.284, 0.246, 0.106), 0.030, 2),
                        ((0.312, 0.286, 0.116), (0.328, 0.316, 0.118), 0.020, 5),
                        ((-0.256, 0.214, 0.102), (-0.276, 0.240, 0.116), 0.029, 8),
                        ((-0.304, 0.280, 0.136), (-0.316, 0.306, 0.142), 0.019, 12)):
    mimic = mimic.paint(tooth_stain, soft=0.006, region=tube([_a, _b], _r).serrate(
        0.009, 0.0065, irregular=0.9, style="brush", seed=_th))
mimic = mimic.paint(tooth_old, soft=0.010, region=union(
    Sphere((0.336, 0.336, 0.120), 0.026), Sphere((-0.316, 0.312, 0.144), 0.026)))
# legs: lighter flesh only on the top of hip and wrist; the paw itself stays dark
leg_light = union([Ellipsoid((_sx * 0.216, _y + 0.030, _z), (0.058, 0.030, 0.062))
                   for _sx in (-1, 1)
                   for _y, _z in ((0.086, 0.112), (0.074, -0.112))]
                  + [Ellipsoid((_sx * 0.226, 0.064, _z), (0.038, 0.016, 0.040))
                     for _sx in (-1, 1) for _z in (0.196, -0.196)])
mimic = mimic.paint(flesh_light, region=leg_light, soft=0.016)
# leg-to-body transition: a wide, very soft in-between tone around the hip, then a narrow grime shadow on the contact
# line, so wood turns into flesh in three steps and the limb seems to break through the boards
leg_transition = union([Ellipsoid((_sx * 0.242, _y, _z), (0.072, 0.070, 0.082))
                        for _sx in (-1, 1) for _y, _z in ((0.082, 0.112), (0.074, -0.112))])
mimic = mimic.paint(Material("#2b1f16", roughness=0.8), region=leg_transition, soft=0.030)
mimic = mimic.paint(grime, soft=0.012, region=union(
    [Ellipsoid((_sx * 0.252, _y, _z), (0.030, 0.060, 0.070))
     for _sx in (-1, 1) for _y, _z in ((0.082, 0.112), (0.074, -0.112))]))
# toe separation: dark sharp lines in the geometric grooves, which are too soft to read on their own
toe_grooves = []
for _sx in (-1, 1):
    for _hip_z, _s in ((0.112, 1.0), (-0.112, -1.0)):
        _foot_z = _hip_z + _s * 0.090
        for _dx in (-0.017, 0.017):
            toe_grooves.append(tube([(_sx * (0.226 + _dx), 0.050, _foot_z - _s * 0.012),
                                     (_sx * (0.226 + _dx * 1.8), 0.016, _foot_z + _s * 0.056)],
                                    [0.0095, 0.0075]))
mimic = mimic.paint(dark, region=union(toe_grooves), soft=0.003)
# hip form: a light crescent along the top back and a dark crease under it (a lump becomes a limb through its fold)
for _hip_z, _s in ((0.112, 1.0), (-0.112, -1.0)):
    mimic = mimic.paint(flesh_light, soft=0.013, region=union(
        [Ellipsoid((_sx * 0.238, 0.128, _hip_z - _s * 0.026), (0.052, 0.026, 0.044))
         for _sx in (-1, 1)]))
    mimic = mimic.paint(dark, soft=0.010, region=union(
        [Ellipsoid((_sx * 0.246, 0.070, _hip_z + _s * 0.030), (0.040, 0.022, 0.030))
         for _sx in (-1, 1)]))
# tail, in the same language: light on the back, shadow below, grime around the wood collar
mimic = mimic.paint(flesh_light, soft=0.014, region=tube(
    [(p[0], p[1] + 0.022, p[2] - 0.006) for p in tail_path[1:]], 0.020))
mimic = mimic.paint(flesh_dark, soft=0.012, region=tube(
    [(p[0], p[1] - 0.024, p[2] + 0.004) for p in tail_path[1:]], 0.018))
mimic = mimic.paint(grime, soft=0.014, region=Ellipsoid((0, 0.086, -0.184), (0.092, 0.072, 0.034)))
# poison light leaking from the board joints on the back face: without it the back is just a chest
for _x, _y, _u in ((-0.112, 0.046, 0.055), (0.096, 0.099, 0.040),
                   (-0.034, 0.160, 0.046), (0.150, 0.046, 0.026)):
    mimic = mimic.paint(poison, soft=0.006, region=Ellipsoid(
        (_x, _y, -D / 2 - 0.003), (_u, 0.0026, 0.018)))
# the same light from the cracks the tail has split
for _a, _b in (((0.052, 0.112, -0.182), (0.086, 0.136, -0.180)),
               ((-0.060, 0.104, -0.182), (-0.092, 0.126, -0.180)),
               ((0.030, 0.040, -0.182), (0.062, 0.022, -0.180))):
    mimic = mimic.paint(poison, soft=0.004, region=tube([_a, _b], [0.006, 0.0022]))
# The tongue must NOT touch the lip (see the contact gap above), so the contact is painted: a dark shadow where it
# crosses the lip
mimic = mimic.paint(grime, soft=0.016, region=Ellipsoid((0.062, 0.206, 0.182),
                                                        (0.105, 0.040, 0.052)))
# Rust where moisture collects: each band has its own sparse set (y, half height, half width), because repeated or
# crowded spots look mechanical and swallow the metal. No light 'worn metal' accents: on metal=1 they flash white.
RUST_SPOTS = (
    ((0.028, 0.030, 0.030), (0.084, 0.019, 0.024), (0.150, 0.026, 0.030), (0.196, 0.014, 0.020)),
    ((0.018, 0.022, 0.026), (0.072, 0.028, 0.031), (0.128, 0.015, 0.019), (0.178, 0.023, 0.028)),
    ((0.036, 0.025, 0.028), (0.098, 0.014, 0.019), (0.144, 0.029, 0.032), (0.190, 0.019, 0.024)),
    ((0.022, 0.017, 0.022), (0.064, 0.026, 0.030), (0.136, 0.021, 0.026), (0.186, 0.013, 0.018)),
)
# rust running from the band edge onto the wood: (x offset, y, half length) per band
RUST_RUNS = (
    ((-0.031, 0.072, 0.034), (0.031, 0.142, 0.026)),
    ((0.030, 0.040, 0.030), (-0.030, 0.168, 0.022), (0.031, 0.104, 0.018)),
    ((-0.030, 0.118, 0.030),),
    ((0.030, 0.062, 0.026), (-0.031, 0.150, 0.020)),
)
_band = 0
for _x in (-0.15, 0.15):
    for _sz in (-1, 1):
        # fine, irregular teeth + a 9 mm transition: the rust seeps instead of looking like a patch
        for _y, _r, _w in RUST_SPOTS[_band]:
            mimic = mimic.paint(rust, soft=0.009, region=Ellipsoid(
                (_x, _y, _sz * (D / 2 + 0.004)), (_w, _r, 0.030)).serrate(
                    0.0065, 0.0045, irregular=0.95, style="brush",
                    seed=int(_y * 100 + 7 * _band)))
        for _dx, _y0, _h in RUST_RUNS[_band]:
            mimic = mimic.paint(rust, soft=0.010, region=Ellipsoid(
                (_x + _dx, _y0, _sz * (D / 2 + 0.003)), (0.010, _h, 0.020)).serrate(
                    0.0065, 0.0045, irregular=0.95, direction=(0, -1, 0), style="brush",
                    seed=int(_y0 * 70 + _dx * 100)))
        _band += 1
for _sx in (-1, 1):
    for _sz in (-1, 1):
        mimic = mimic.paint(rust, soft=0.003, region=Ellipsoid(
            (_sx * (W / 2 + 0.004), 0.020, _sz * (D / 2 + 0.004)), (0.050, 0.030, 0.050)).serrate(
                0.011, 0.008, irregular=0.8, style="brush", seed=int(2 + _sx + 3 * _sz)))

# Boards get their own values: painted wood reads through the value of each board, the groove only sits on the border.
# Bands, lock, lip, corner irons and rivets are cut out of the region so the paint does not cover the metal.
METAL_REGION = union(
    union([Box((_x, 0.11, 0), (0.064, 0.62, 0.62)) for _x in (-0.15, 0.15)]),
    Box((0, H - 0.075, D / 2), (0.118, 0.138, 0.10)),
    Box((0, H - 0.012, 0), (W + 0.05, 0.036, D + 0.05)),
    union([Box((_sx * W / 2, -0.020, _sz * D / 2), (0.142, 0.100, 0.142))
           for _sx in (-1, 1) for _sz in (-1, 1)]),
    union([Sphere((_sx * 0.082, 0.078, _sz * (D / 2 + 0.004)), 0.014)
           for _sx in (-1, 1) for _sz in (-1, 1)]))
# borders match the grooves (0.046 / 0.099 / 0.160); small differences, not a checkerboard
for _y0, _y1, _c in ((0.026, 0.046, "#392919"), (0.046, 0.099, "#48361f"),
                     (0.099, 0.160, "#362617"), (0.160, 0.196, "#453423")):
    _m = Material(_c, roughness=0.88, pattern=(0.40, (0.26, 0.015, 0.026)))
    for _sz in (-1, 1):
        mimic = mimic.paint(_m, soft=0.002, region=subtract(
            Box((0, (_y0 + _y1) / 2, _sz * (D / 2 + 0.014)), (0.50, _y1 - _y0, 0.042)),
            METAL_REGION))


# lid staves: the same per-board values on the lid. Wedge = intersection of two half spaces through the lid axis.
def lid_stave(a, b):
    """Outer-shell slice between a and b degrees around the lid axis, in the closed frame."""
    _ra, _rb = math.radians(a), math.radians(b)
    _wedge = intersect(Plane((0, H, 0), (0, math.sin(_ra), -math.cos(_ra))),
                       Plane((0, H, 0), (0, -math.sin(_rb), math.cos(_rb))))
    # x 0.49: cylindrical back only, not the flat end disks
    return subtract(intersect(_wedge, Box((0, H + R / 2 + 0.01, 0), (0.49, R + 0.02, D + 0.02))),
                    palate_cavity.inflate(0.014),
                    union([Box((_x, H + 0.1, 0), (0.062, 0.62, 0.62)) for _x in (-0.15, 0.15)]),
                    Box((0, H + 0.006, 0), (W - 0.014, 0.034, D - 0.014)))


for _a, _b, _c in ((-86, -70, "#443321"), (-70, -40, "#38281a"), (-40, -15, "#46351f"),
                   (-15, 15, "#3a2a1b"), (15, 40, "#483723"), (40, 70, "#372617"),
                   (70, 86, "#433122")):
    mimic = mimic.paint(Material(_c, roughness=0.88, pattern=(0.40, (0.26, 0.015, 0.026))),
                        soft=0.002, region=on_lid(lid_stave(_a, _b)))
# aging marks along the grain, plus brush strokes that CROSS the board borders: perfectly horizontal bands look too
# regular
_wood_light = Material("#4e3a26", roughness=0.86, pattern=(0.4, (0.26, 0.015, 0.026)))
for _p, _b, _th, _m in (((0.08, 0.072, D / 2 + 0.004), (0.14, 0.016, 0.02), 1, wood_dark),
                        ((-0.20, 0.130, D / 2 + 0.004), (0.09, 0.013, 0.02), 2, wood_dark),
                        ((0.17, 0.034, -D / 2 - 0.004), (0.12, 0.014, 0.02), 3, wood_dark),
                        ((-0.06, 0.168, -D / 2 - 0.004), (0.16, 0.012, 0.02), 4, wood_dark),
                        ((W / 2 + 0.004, 0.118, 0.05), (0.02, 0.014, 0.11), 5, wood_dark),
                        # strokes crossing the board borders (back face)
                        ((-0.215, 0.099, -D / 2 - 0.004), (0.048, 0.030, 0.02), 6, wood_dark),
                        ((0.052, 0.160, -D / 2 - 0.004), (0.064, 0.025, 0.02), 7, _wood_light),
                        ((0.215, 0.046, -D / 2 - 0.004), (0.042, 0.027, 0.02), 8, wood_dark),
                        ((-0.095, 0.046, -D / 2 - 0.004), (0.055, 0.022, 0.02), 9, _wood_light),
                        ((0.112, 0.099, -D / 2 - 0.004), (0.038, 0.024, 0.02), 10, wood_dark),
                        # a few on the front face too
                        ((-0.215, 0.160, D / 2 + 0.004), (0.044, 0.026, 0.02), 11, _wood_light),
                        ((0.205, 0.099, D / 2 + 0.004), (0.050, 0.028, 0.02), 12, wood_dark)):
    mimic = mimic.paint(_m, soft=0.004, region=Ellipsoid(_p, _b).serrate(
        0.009, 0.007, irregular=0.85, style="brush", seed=_th))
# rivet rust: each rivet gets its own stain, and some stay clean (all rusty would be uniform again)
for _sx in (-1, 1):
    for _sz in (-1, 1):
        for _i, _y in enumerate((0.025, 0.0767, 0.1283, 0.185)):
            _t = (_i + 2 * (_sx > 0) + 5 * (_sz > 0)) % 7
            if _t in (1, 4):
                continue
            _rr = 0.012 + 0.005 * math.sin(2.3 * _t + 1.1)
            mimic = mimic.paint(rust, soft=0.004, region=Ellipsoid(
                (_sx * 0.15, _y - 0.002, _sz * (D / 2 + 0.008)),
                (_rr, _rr * 0.85, 0.018)).serrate(0.0055, 0.004, irregular=0.95,
                                                  style="brush", seed=30 + _t))
            # rust running down from this rivet
            if _t in (0, 3, 6):
                mimic = mimic.paint(rust, soft=0.005, region=Ellipsoid(
                    (_sx * 0.15, _y - 0.026, _sz * (D / 2 + 0.006)),
                    (0.006, 0.020, 0.016)).serrate(0.0055, 0.004, irregular=0.95,
                                                   direction=(0, -1, 0), style="brush", seed=40 + _t))
# knots: a dark core and a lighter ring, wood detail for the eye to rest on in close-ups
for _p, _r in (((-0.088, 0.128, -D / 2 - 0.004), 0.020), ((0.168, 0.072, -D / 2 - 0.004), 0.016),
               ((0.112, 0.168, D / 2 + 0.004), 0.017), ((-0.186, 0.078, D / 2 + 0.004), 0.014),
               ((W / 2 + 0.004, 0.160, -0.07), 0.015)):
    _ring = (_r * 1.75, _r * 1.4, _r * 1.75) if abs(_p[0]) < W / 2 else (_r * 1.4, _r * 1.4, _r * 1.75)
    _core = (_r * 0.6, _r * 0.5, _r * 0.6) if abs(_p[0]) < W / 2 else (_r * 0.5, _r * 0.5, _r * 0.6)
    mimic = mimic.paint(Material("#54402a", roughness=0.9), soft=0.005, region=Ellipsoid(_p, _ring))
    mimic = mimic.paint(wood_dark, soft=0.003, region=Ellipsoid(_p, _core))
# mud / soot band along the bottom edge: widens the value range and grounds the chest
_mud = Material("#241a11", roughness=0.93, pattern=(0.3, 0.01))
mimic = mimic.paint(_mud, soft=0.030,
                    region=Box((0, 0.004, 0), (W + 0.10, 0.046, D + 0.10), round=0.02))
# damp climbing up the grain: vertical jagged stains that stitch the mud band to the boards above
for _x, _sz, _h, _w, _th in ((-0.205, -1, 0.052, 0.016, 51), (-0.055, -1, 0.038, 0.013, 52),
                             (0.112, -1, 0.060, 0.018, 53), (0.222, -1, 0.034, 0.012, 54),
                             (-0.168, 1, 0.046, 0.015, 55), (0.038, 1, 0.056, 0.017, 56),
                             (0.196, 1, 0.036, 0.013, 57)):
    mimic = mimic.paint(_mud, soft=0.009, region=Ellipsoid(
        (_x, 0.016 + _h * 0.5, _sz * (D / 2 + 0.004)), (_w, _h, 0.02)).serrate(
            0.010, 0.0075, irregular=0.9, direction=(0, 1, 0), style="brush", seed=_th))

eye_region = on_lid(eye_sphere(0.046, inset=0.018))   # iris: the cap of the sphere facing the mouth
# eye glint: a small cap off the iris center, sideways and up the tangent; its center is 6 mm inside the sphere
# surface (outside it, it would paint nothing)
_eye_c = eye_center(0.0)
eye_glint = Sphere((_eye_c[0] + 0.0151, _eye_c[1] - 0.0312, _eye_c[2] + 0.0093), 0.013).mirror("x")

# --- tongue paint
# center line of the tongue as paint (a carved groove only multiplied the highlights): a wide soft band + a narrow one
tongue_ridge = ([_offset(p, TONGUE_A_N, 0.033) for p in tongue_path[:4]]
                + [_offset(p, TONGUE_B_N, 0.031) for p in tongue_path[4:]])
mimic = mimic.paint(tongue_dark, region=tube(tongue_ridge, 0.026), soft=0.016)
mimic = mimic.paint(tongue_dark, region=tube(tongue_ridge, 0.013), soft=0.008)
# painted shadow along the underside: a matte tongue needs its volume painted
mimic = mimic.paint(tongue_dark, soft=0.016, region=tube(
    [(p[0] - 0.006, p[1] - 0.034, p[2] - 0.016) for p in tongue_path[3:]], 0.028))
# wet traces: three broken brush strokes of different length with jagged, soft edges. One long sharp strip reads as a
# decal, a blurred one as a stain.
_light_path = [tuple(p) for p in curve_points([_offset(p, TONGUE_B_N, 0.030) for p in tongue_path[4:9]], 25)]
_light_dir = (0.80, -0.18, 0.12)   # strokes flow along the tongue
for _i0, _i1, _r, _th in ((2, 8, 0.0085, 0), (12, 16, 0.0070, 3), (19, 22, 0.0048, 7)):
    _seg = _light_path[_i0:_i1 + 1]
    _n = len(_seg)
    _radii = [_r * (0.45 + 0.55 * math.sin(math.pi * (i + 0.6) / (_n + 0.2))) for i in range(_n)]
    mimic = mimic.paint(tongue_light, soft=0.006, region=tube(_seg, _radii).serrate(
        0.009, 0.0065, irregular=0.75, direction=_light_dir, style="brush", seed=_th))
# flesh texture: small flecks one step lighter / darker than the base; none stands out enough to be a patch
for _i, _p in enumerate(curve_points([_offset(p, TONGUE_B_N, 0.024) for p in tongue_path[4:]], 7)):
    _m = tongue_fleck_a if _i % 2 else tongue_fleck_b
    _r = 0.013 + 0.005 * math.sin(2.1 * _i)
    mimic = mimic.paint(_m, soft=0.007, region=Sphere(tuple(_p), _r).serrate(
        0.006, 0.0042, irregular=0.95, style="brush", seed=20 + _i))
for _i, _p in enumerate(curve_points([_offset(p, TONGUE_A_N, 0.028) for p in tongue_path[1:5]], 4)):
    _m = tongue_fleck_b if _i % 2 else tongue_fleck_a
    mimic = mimic.paint(_m, soft=0.007, region=Sphere(tuple(_p), 0.014).serrate(
        0.006, 0.0042, irregular=0.95, style="brush", seed=30 + _i))
# veins running along the tongue, thinning toward the tip, + a few short branches
_vein = [_offset(p, TONGUE_B_N, 0.030) for p in tongue_path[4:9]]
_vein_n = len(_vein) - 1
for _dy0, _dy1, _r0, _r1 in ((0.027, 0.009, 0.0032, 0.0016),
                             (-0.024, -0.007, 0.0030, 0.0015),
                             (0.006, -0.018, 0.0026, 0.0013)):
    _pts = [(p[0], p[1] + _dy0 + (_dy1 - _dy0) * (_i / _vein_n), p[2])
            for _i, p in enumerate(_vein)]
    _rs = [_r0 + (_r1 - _r0) * (_i / _vein_n) for _i in range(len(_vein))]
    mimic = mimic.paint(tongue_dark, soft=0.0022, region=tube(_pts, _rs))
# short side branches
for _i0, _dy, _len in ((1, 0.020, 0.030), (2, -0.019, 0.026), (3, 0.015, 0.022)):
    _a = _vein[_i0]
    mimic = mimic.paint(tongue_dark, soft=0.002, region=tube(
        [(_a[0], _a[1] + _dy * 0.3, _a[2]),
         (_a[0] + _len * 0.7, _a[1] + _dy, _a[2] - 0.004)], [0.0022, 0.0010]))

# --- mouth paint: dark contact shadow between the palate ridges, a wet accent on top of them, irregular flesh stains
# on the palate and the side walls
for _t, _x0, _x1, _k in PALATE_RIDGES:
    mimic = mimic.paint(flesh_dark, soft=0.004, region=on_lid(
        palate_capsule(_t, _x0 - 0.012, _x1 + 0.012, 0.0056 * _k + 0.0075)))
for _t, _x0, _x1, _k in PALATE_RIDGES:
    mimic = mimic.paint(mouth_wet, soft=0.002, region=on_lid(
        palate_capsule(_t, _x0 + 0.010, _x1 - 0.010, 0.0056 * _k + 0.0022, inset=0.0062)))
for _t, _x0, _x1, _m, _th in ((-24, -0.07, 0.02, mouth_light, 1), (-84, 0.02, 0.13, flesh_dark, 2),
                              (36, 0.09, 0.18, mouth_light, 3), (92, -0.18, -0.07, mouth_light, 4),
                              (-46, 0.06, 0.15, flesh_dark, 5)):
    mimic = mimic.paint(_m, soft=0.007, region=on_lid(
        palate_capsule(_t, _x0, _x1, 0.019).serrate(0.010, 0.0075, irregular=0.9,
                                                    style="brush", seed=_th)))
# side walls of the mouth (inner face of the lower jaw)
for _p, _b, _th in (((0.205, 0.168, 0.040), (0.020, 0.030, 0.050), 6),
                    ((-0.205, 0.150, -0.030), (0.020, 0.026, 0.044), 7),
                    ((0.100, 0.192, -0.130), (0.055, 0.024, 0.020), 8)):
    mimic = mimic.paint(mouth_light, soft=0.008, region=Ellipsoid(_p, _b).serrate(
        0.009, 0.007, irregular=0.9, style="brush", seed=_th))
# depth: the back of the palate and of the cavity go black. The boxes are narrow so that they, plus the soft border,
# do not reach the OUTER back face (z=-0.18).
mimic = mimic.paint(dark, region=Box((0, 0.355, -0.1125), (0.40, 0.11, 0.125)), soft=0.02)
mimic = mimic.paint(dark, region=Box((0, 0.170, -0.075), (0.40, 0.16, 0.10)), soft=0.02)

# --- eyes LAST: the depth darkening above covers the right eye (the lid is tilted)
# two steps of green: a dark iris with a smaller, brighter cap in the middle reads as a sphere, not a flat disk
mimic = mimic.paint(dark, region=on_lid(eye_sphere(0.062, inset=0.010)), soft=0.010)   # eye socket
mimic = mimic.paint(poison_dark, region=eye_region, soft=0.003)
mimic = mimic.paint(poison, region=on_lid(eye_sphere(0.033, inset=0.026)), soft=0.006)
# slit pupil: an ellipsoid thin in x
mimic = mimic.paint(dark, soft=0.0015, region=on_lid(
    Ellipsoid(eye_center(0.050), (0.011, 0.034, 0.034)).mirror("x")))
# one glint: large and bright, but soft-edged and tinted green so it sits on the curve of the iris
mimic = mimic.paint(Material("#cdfadd", roughness=0.18), soft=0.0035, region=on_lid(eye_glint))
# light leaking from the keyhole
mimic = mimic.paint(poison, region=Sphere((0, H - 0.068, D / 2 + 0.012), 0.022), soft=0.006)

# sit on the floor
mimic = intersect(mimic, Box((0, 0.4, 0), (1.0, 0.8, 1.0)))

# --- rig: body (chest) + hinged lid (upper jaw) + 5-bone tongue + 4 legs + 3-bone tail
bones = [
    Bone("root", (0, 0, 0), weight=False),   # ground control: hops, lunges
    Bone("body", (0, 0, 0), tip=(0, H, 0), parent="root"),
    Bone("lid", HINGE, tip=on_lid_point((0, H + R, 0)), parent="body"),
    Bone("tongue_1", tongue_joints[0], parent="body"),
    Bone("tongue_2", tongue_joints[1], parent="tongue_1"),
    Bone("tongue_3", tongue_joints[2], parent="tongue_2"),
    Bone("tongue_4", tongue_joints[3], parent="tongue_3"),
    Bone("tongue_5", tongue_joints[4], tip=tongue_joints[5], parent="tongue_4"),
    Bone("leg_front_right", (0.208, 0.086, 0.112), tip=(0.226, 0.018, 0.206), parent="body"),
    Bone("leg_back_right", (0.208, 0.078, -0.112), tip=(0.226, 0.018, -0.206), parent="body"),
    Bone("tail_1", tail_joints[0], parent="body"),
    Bone("tail_2", tail_joints[1], parent="tail_1"),
    Bone("tail_3", tail_joints[2], tip=tail_joints[3], parent="tail_2"),
]
bones += mirror_bones(bones, ("_right", "_left"))


def tail_wave(amplitude, period, delay, sideways=0.0, phase=0.0):
    """Delayed swing along the tail chain; the amplitude grows toward the tip.

    tail_1 is deliberately not animated: the skin seam sits right around it on the back wall. With the root bone
    still, the seam stays rigid with the body and the swing starts at the second joint.
    """
    return {f"tail_{i}": {"rotate": wave((amplitude * (0.6 + 0.3 * i), sideways * (0.6 + 0.35 * i), 0),
                                         period, phase=phase - delay * i)} for i in range(2, 4)}


def tongue_wave(amplitude, period, delay, sideways=0.0, phase=0.0):
    """Delayed wave along the chain: the phase shifts and the amplitude grows toward the tip (a whip)."""
    return {f"tongue_{i}": {"rotate": wave((amplitude * (0.45 + 0.28 * i), sideways * i, 0), period,
                                           phase=phase - delay * i)} for i in range(1, 6)}


# --- animations. root and body carry the whole skin rigidly, so they stretch nothing: the big motion goes there, and
# the hips, tongue root and lid seam keep small angles.
#
# Idle: heavy breathing. The lid rises and falls slightly, the tongue swings lazily, the body squashes a little.
idle = Animation("Idle", 2.8, {
    "body": {"scale": lambda t: (1 + 0.005 * math.sin(2 * math.pi * t / 2.8),
                                 1 - 0.008 * math.sin(2 * math.pi * t / 2.8),
                                 1 + 0.005 * math.sin(2 * math.pi * t / 2.8))},
    "lid": {"rotate": wave((3.2, 0, 0), 2.8, phase=0.12)},   # positive = closing direction: the mouth gap breathes
    **tongue_wave(2.4, 2.8, 0.07, sideways=1.0),
    **tail_wave(1.8, 2.8, 0.09, sideways=2.2),   # lazy, mostly sideways
})

# Walk: a crouched chest hopping in place. Diagonal gait: front right and back left in phase.
walk = Animation("Walk", 0.72, {
    "root": {"translate": lambda t: (0, 0.046 * abs(math.sin(2 * math.pi * t / 0.72)), 0)},
    "body": {"rotate": wave((5.4, 0, 3.6), 0.72, phase=0.12),
             "scale": lambda t: (1, 1 - 0.018 * max(0.0, math.cos(2 * math.pi * t / 0.36)) ** 6, 1)},
    "lid": {"rotate": lambda t: (5.5 * abs(math.sin(2 * math.pi * t / 0.72 + 0.6)), 0, 0)},
    # small hip angles: the step reads from the hop of the root and the sway of the body
    "leg_front_right": {"rotate": wave((3.5, 0, 0), 0.72)},
    "leg_back_left": {"rotate": wave((3.5, 0, 0), 0.72)},
    "leg_front_left": {"rotate": wave((3.5, 0, 0), 0.72, phase=0.5)},
    "leg_back_right": {"rotate": wave((3.5, 0, 0), 0.72, phase=0.5)},
    **tongue_wave(2.6, 0.72, 0.09, sideways=0.9),
    **tail_wave(2.0, 0.72, 0.11, sideways=3.2),   # fast wag on the step rhythm
})

# Bite: crouches and leans back opening the mouth wider, lunges, snaps it shut accelerating, recoils and settles.
# The lid closes only to +22: further, the chest collapses into a plain box and the teeth cross the tongue.
bite = Animation("Bite", 1.25, {
    "root": {"translate": [(0, (0, 0, 0)), (0.30, (0, -0.032, -0.062), "ease_out"),
                           (0.46, (0, 0.062, 0.21), "ease_in"), (0.64, (0, 0, 0.23)),
                           (1.25, (0, 0, 0), "ease_in_out")]},
    "body": {"rotate": [(0, (0, 0, 0)), (0.30, (-12, 0, 0)), (0.46, (16, 0, 0), "ease_in"),
                        (0.70, (4, 0, 0)), (1.25, (0, 0, 0))]},
    "lid": {"rotate": [(0, (0, 0, 0)), (0.28, (-15, 0, 0), "ease_out"), (0.46, (22, 0, 0), "ease_in"),
                       (0.60, (12, 0, 0)), (0.80, (17, 0, 0)), (1.25, (0, 0, 0), "ease_in_out")]},
    # tongue: gathers back in the wind-up, is thrown FORWARD on the bite and stays out next to the closing jaw.
    # Angles ADD UP along the chain, so each one is small.
    "tongue_2": {"rotate": [(0, (0, 0, 0)), (0.28, (6, 0, 0)), (0.46, (-7, 0, 0), "ease_in"),
                            (0.70, (-4, 0, 0)), (1.25, (0, 0, 0))]},
    "tongue_3": {"rotate": [(0, (0, 0, 0)), (0.28, (7, 0, 0)), (0.48, (-10, 0, 0)), (0.72, (-6, 0, 0)),
                            (1.25, (0, 0, 0))]},
    "tongue_4": {"rotate": [(0, (0, 0, 0)), (0.28, (9, 0, 0)), (0.50, (-13, 0, 0)), (0.74, (-7, 0, 0)),
                            (1.25, (0, 0, 0))]},
    "tongue_5": {"rotate": [(0, (0, 0, 0)), (0.28, (11, 0, 0)), (0.52, (-15, 0, 0)), (0.76, (-9, 0, 0)),
                            (1.25, (0, 0, 0))]},
    # the crouch reads from the root going down, not from the legs
    "leg_front_right": {"rotate": [(0, (0, 0, 0)), (0.30, (4, 0, 0)), (0.46, (-4, 0, 0), "ease_in"),
                                   (0.70, (1.5, 0, 0)), (1.25, (0, 0, 0))]},
    "leg_front_left": {"rotate": [(0, (0, 0, 0)), (0.30, (4, 0, 0)), (0.46, (-4, 0, 0), "ease_in"),
                                  (0.70, (1.5, 0, 0)), (1.25, (0, 0, 0))]},
    "leg_back_right": {"rotate": [(0, (0, 0, 0)), (0.30, (-3, 0, 0)), (0.46, (4, 0, 0), "ease_in"),
                                  (0.70, (-1.5, 0, 0)), (1.25, (0, 0, 0))]},
    "leg_back_left": {"rotate": [(0, (0, 0, 0)), (0.30, (-3, 0, 0)), (0.46, (4, 0, 0), "ease_in"),
                                 (0.70, (-1.5, 0, 0)), (1.25, (0, 0, 0))]},
    # tail whip: cocked back in the wind-up, thrown forward on the lunge, then a tremor
    **{f"tail_{i}": {"rotate": [(0, (0, 0, 0)), (0.30, (-2.0 * i, 1.5 * i, 0)),
                                (0.46, (2.5 * i, -1.5 * i, 0), "ease_in"),
                                (0.72, (-1.2 * i, 0.8 * i, 0)), (1.25, (0, 0, 0), "ease_in_out")]}
       for i in range(2, 4)},   # tail_1 fixed: its seam on the back wall must not move
}, loop=False)

# hard_angle 40: higher rounds off the board edges and kills the hard-surface feel
MODEL = Model(mimic, name="mimic", triangles=15000, texture=2048, hard_angle=40,
              lod=(1, 0.45, 0.22), voxel=0.0013,   # hollow model: memory limit at final quality
              bones=bones, animations=[idle, walk, bite],
              # more texels for the face (eyes, teeth) and for the back wall, which a close-up looks at directly
              texture_weight=[(Box((0, H + 0.06, 0.06), (0.5, 0.3, 0.3)), 2.0),
                              (Box((0, 0.11, -D / 2), (0.56, 0.24, 0.10)), 1.6)],
              # low tip light: it adds cream to narrow convex tips, and the narrowest tips here are the teeth
              tone=Tone(shadow="#6d7da8", light="#f0dcb4", band=0, brush=0.2, cavity=1.1, tip=0.22,
                        top=0.20,
                        exclude=union(eye_region.inflate(0.004),
                                      on_lid(eye_glint).inflate(0.003))),
              # face camera 8 degrees from below: the teeth hang in front of the dark palate, the eyes stay clear
              closeups=[((0, 0.36, 0.04), 0.17, -40, -8), ((0.22, 0.165, 0.265), 0.085, 20),
                        ((0, H + 0.05, -0.05), 0.20, 170)])
