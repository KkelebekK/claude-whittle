"""Sitting stylized fox (organic, toon), about 30 cm tall. The best checkpoint of a 14-checkpoint whittle loop.
Front +Z, up +Y, floor at y=0."""
from whittle import *

orange = Material("#d9622b", roughness=0.75)
cream = Material("#ffffff", roughness=0.78)   # mane/cheeks pure white: a dirty cream fell to grey-lavender in the toon shadow band
brown = Material("#2a1d1a", roughness=0.7)
light_brown = Material("#573c33", roughness=0.72)   # toe ridges: grooves did not read on a flat black block
nose = Material("#151012", roughness=0.35)
eye = Material("#120d0c", roughness=0.25)
glint = Material("#ffffff", roughness=0.2)
ear_inner = Material("#f0dcc6", roughness=0.85)
ear_inner_paint = Material("#e8c9ae", roughness=0.85)

# --- body: hip mass + chest pushed forward and up
# Narrow body for a big-head / small-body cuteness ratio; the thigh sits only 11 mm proud of the hip,
# otherwise it reads as a bolt-on bulge with a seam line above it.
hip = Ellipsoid((0, 0.070, -0.035), (0.069, 0.067, 0.078))
chest = Ellipsoid((0, 0.145, 0.02), (0.047, 0.077, 0.050)).rotate(x=-14, center=(0, 0.145, 0.02))
thigh = Ellipsoid((0.050, 0.061, -0.02), (0.030, 0.052, 0.062)).rotate(x=-12, center=(0.050, 0.061, -0.02)).mirror("x")
hind_leg = Capsule((0.06, 0.014, 0.0), (0.058, 0.014, 0.072), 0.017, 0.015).mirror("x")
front_leg = Capsule((0.034, 0.15, 0.04), (0.03, 0.03, 0.07), 0.02, 0.0145).mirror("x")
front_paw = Ellipsoid((0.03, 0.013, 0.082), (0.019, 0.013, 0.026)).mirror("x")
neck = Capsule((0, 0.175, 0.018), (0, 0.228, 0.03), 0.042, 0.036)
# toes: three bumps at the paw tip that read separately, one diameter apart (overlapping they read like messy teeth)
front_toes = union([Capsule((x, 0.0125, 0.078), (x, 0.0100, 0.110), 0.0072, 0.0062)
                    for x in (0.017, 0.030, 0.043)], k=0.003).mirror("x")
hind_toes = union([Capsule((x, 0.0135, 0.052), (x, 0.0110, 0.088), 0.0072, 0.0062)
                   for x in (0.046, 0.059, 0.072)], k=0.003).mirror("x")

# shoulder/back filler: turns the angular chest-to-hip transition into one continuous curve.
# Narrower than the hip so the rear silhouette does not widen, but wider than the chest: at rx 50 a waist
# formed between cheek and hip and left a flat seam line on the flank.
back = Ellipsoid((0, 0.148, -0.030), (0.058, 0.052, 0.058))
body = union(hip, chest, thigh, neck, back, k=0.046)   # wide blend: erase the shoulder-hip seam
body = union(body, front_leg, hind_leg, front_paw, k=0.014)
body = union(body, front_toes, hind_toes, k=0.0025)   # small k: keep the grooves between toes from going shallow

# --- head
skull = Ellipsoid((0, 0.24, 0.032), (0.056, 0.05, 0.05))
cheek = Capsule((0.034, 0.224, 0.04), (0.064, 0.206, 0.018), 0.026, 0.008).mirror("x")   # cheek fur, pointed tip
# short, blunt, upturned stylized muzzle (no long "beak")
muzzle = Capsule((0, 0.230, 0.048), (0, 0.2235, 0.090), 0.034, 0.023)
brow = Ellipsoid((0, 0.255, 0.05), (0.04, 0.03, 0.035))
head = union(skull, brow, muzzle, k=0.022)   # blunt tip + soft blend: a round profile, not a pointed one
head = union(head, cheek, k=0.012)

# big, bulging toon eye: a spherical dome that protrudes from the head
eyeball = Sphere((0.031, 0.2515, 0.0645), 0.0145).mirror("x")
head = union(head, eyeball, k=0.005)

# --- ears: rounded triangular wedges, hollowed inside
# y rotation: the ear faces forward-OUTWARD (straight forward, only its thickness shows from the side).
# Small z rotation: seen from the front the ears stand almost upright (no wide "M" notch).
def place_ear(s):
    return s.rotate(x=-8, y=20, z=-13).translate(0.030, 0.258, 0.018).mirror("x")


ear_outline = [(-0.034, 0.0), (0.034, 0.0), (0.0012, 0.080), (-0.0012, 0.080)]   # ~1 mm at the tip: a real point
# a wedge, not a plate: thick outline + swollen root + rounded ridge thinning from root to tip.
# Thickness 26 mm (~32 mm after head_group()) reads as a solid wedge from the side, not a thin flag.
# Small round and ridge radius: a bigger ball left a blunt 24 mm dome at the tip.
ear = union(Extrusion(ear_outline, 0.026, round=0.005),
            Ellipsoid((0, 0.012, -0.008), (0.036, 0.032, 0.030)),
            Capsule((0, 0.002, -0.006), (0, 0.048, -0.002), 0.030, 0.009), k=0.014)
# Thickness wedge. The extrusion is a constant 26 mm from base to tip, so narrowing the triangle only
# sharpens the FRONT silhouette. This wedge lies in the ZY plane: +-50 mm at the base (cuts nothing),
# narrowing after y=0.053 to +-2.5 mm at the tip, so the tip is a sharp point in front, side and back views.
# rotate(y=90): local X -> world -Z, thickness -> X.
wedge = Extrusion([(-0.050, -0.040), (0.050, -0.040), (0.050, 0.000),
                   (0.0025, 0.082), (-0.0025, 0.082), (-0.050, 0.000)],
                  0.200, center=(0, 0, 0)).rotate(y=90)
ear = intersect(ear, wedge)
# shallow cup: carves only 5 mm of the 26 mm thickness, so it opens no slit in the silhouette
ear_hollow = Extrusion([(-0.019, 0.020), (0.019, 0.020), (0.0, 0.052)], 0.030, center=(0, 0, 0.023), round=0.006)
ear = subtract(ear, ear_hollow, k=0.008, inner=ear_inner)
ear = place_ear(ear)
# paint region of the cup: starts well above the base so it does not spill onto the skull,
# and reaches the rim so a light inner surface reads from the front
ear_inner_region = place_ear(
    Extrusion([(-0.027, 0.021), (0.027, 0.021), (0.0, 0.064)], 0.048, center=(0, 0, 0.023), round=0.004))


# --- stylized proportion: scale the whole head group (head, ears, face paint, whiskers) in one go
def head_group(s):
    return s.scale(1.26, center=(0, 0.19, 0.03)).translate(0, -0.024, 0)


head = head_group(head)
ear = head_group(ear)

# --- chest mane: a wide collar mass with short pointed tufts along its lower edge
# The collar is wide enough (rx 64 mm) to wrap the shoulders, so the outer lobes grow out of one
# continuous mass instead of looking like white bumps detached from the shoulders.
mane = union(
    Ellipsoid((0, 0.159, 0.050), (0.060, 0.044, 0.037)),
    # the middle tuft goes DOWN, not forward: reaching forward it left a spur under the chin in profile
    Capsule((0, 0.158, 0.070), (0, 0.122, 0.076), 0.022, 0.011),
    Capsule((0.030, 0.158, 0.066), (0.048, 0.128, 0.074), 0.021, 0.010).mirror("x"),
    Capsule((0.046, 0.160, 0.050), (0.062, 0.132, 0.052), 0.020, 0.011).mirror("x"),
    Capsule((0.044, 0.166, 0.030), (0.058, 0.144, 0.024), 0.019, 0.011).mirror("x"),
    k=0.018)   # long lobes with distinct pointed tips: neither blunt bumps nor saw teeth
mane = share(mane)

# --- tail: a bushy tail leaving the hip and wrapping around, LEANING on the side of the body
# (its inner surface is buried in the hip/thigh, so it does not sit beside the body like a sausage)
# the tip rests on the right side and does not cross in front of the body: both front paws stay visible
tail_points = [(0.000, 0.090, -0.085), (0.062, 0.072, -0.112), (0.104, 0.052, -0.040),
               (0.104, 0.040, 0.040), (0.086, 0.032, 0.092), (0.068, 0.028, 0.120)]
tail_radii = [0.030, 0.044, 0.047, 0.042, 0.030, 0.016]
tail = tube(tail_points, tail_radii)

# No separate tufts or noise on the tail, on purpose: round-section cones read as spines, and noise
# pits the clay surface. The silhouette is broken by the white paint border at the tail tip instead.

fox = union(body, head, k=0.03)
fox = union(fox, ear, k=0.018)   # blend the ear root into the head (no flag glued on from the side)
# fillet where the tail leans on the body: a hard seam left a wireframe-like line across the body
fox = union(fox, tail, k=0.016)
# fillet between front paw and collar: a harder seam left a notch in the side silhouette. The white
# border comes from the paint region, not geometry, so the color edge stays sharp.
fox = union(fox, mane, k=0.013)

# --- paint: orange base, cream chest/chin/tail tip, dark socks/ear tips
fox = fox.paint(orange)
fox = fox.paint(cream, region=mane.inflate(0.007), soft=0.002)                                    # chest mane (sharp border: a blurred band read grey)
fox = fox.paint(cream, region=Ellipsoid((0, 0.164, 0.062), (0.036, 0.046, 0.036)), soft=0.006)     # chest
fox = fox.paint(cream, region=head_group(Capsule((0, 0.206, 0.062), (0, 0.212, 0.104), 0.026)), soft=0.004)  # chin / under the mouth
fox = fox.paint(cream, region=head_group(Capsule((0.05, 0.2, 0.042), (0.074, 0.204, 0.016), 0.019).mirror("x")), soft=0.004)  # cheeks
# tail tip: SHARP border, but its shape is made of tufts reaching back toward the root, so the edge is a
# jagged tuft silhouette instead of a plain circle/staircase. The tufts are irregular on purpose (8-14 mm
# thick, uneven length and spacing) so it does not read as mechanical saw teeth.
tail_tip_region = union(
    Sphere((0.070, 0.028, 0.118), 0.030),
    Sphere((0.086, 0.031, 0.098), 0.022),
    Capsule((0.072, 0.042, 0.110), (0.100, 0.050, 0.072), 0.014),
    Capsule((0.074, 0.016, 0.112), (0.090, 0.011, 0.092), 0.009),
    Capsule((0.058, 0.040, 0.108), (0.072, 0.058, 0.084), 0.011),
    Capsule((0.088, 0.026, 0.102), (0.114, 0.030, 0.082), 0.008))
fox = fox.paint(cream, region=tail_tip_region, soft=0.002)                                      # tail tip
# dark socks: narrow regions wrapping the legs (must not spill onto the tail). They follow the bend of the
# leg axis up to the wrist and must pass the toe TIPS, or orange tips show under the sock. The top stays low
# (y 0.058): taller socks merged into one black mass in the 3/4 view and the toes did not read.
fox = fox.paint(brown, region=Capsule((0.031, 0.058, 0.064), (0.030, 0.009, 0.100), 0.021).mirror("x"), soft=0.003)
fox = fox.paint(brown, region=Capsule((0.059, 0.034, 0.010), (0.059, 0.010, 0.094), 0.021).mirror("x"), soft=0.003)
# toe RIDGES (not the grooves) one step lighter: radius 5.5 mm < toe 7.2 mm, so it does not spill into the groove.
# Three separate toes read in the toon shadow instead of one flat black block.
fox = fox.paint(light_brown, soft=0.002, region=union(
    [Capsule((x, 0.0125, 0.082), (x, 0.0100, 0.108), 0.0055) for x in (0.017, 0.030, 0.043)]).mirror("x"))
fox = fox.paint(light_brown, soft=0.002, region=union(
    [Capsule((x, 0.0135, 0.060), (x, 0.0110, 0.086), 0.0055) for x in (0.046, 0.059, 0.072)]).mirror("x"))
fox = fox.paint(ear_inner_paint, region=head_group(ear_inner_region), soft=0.003)                          # inner ear
fox = fox.paint(brown, region=head_group(Sphere((0.043, 0.320, 0.009), 0.025).mirror("x")), soft=0.004)   # ear tips
fox = fox.paint(nose, region=head_group(Sphere((0, 0.2275, 0.106), 0.0135)))
# eyes: the whole protruding dome dark + two glints
fox = fox.paint(eye, region=head_group(Sphere((0.031, 0.2515, 0.069), 0.0172).mirror("x")), soft=0.002)
# glints stick out of the dome (the blend inflates the surface and would swallow them) but stay small:
# any bigger and the eye reads white. Still 3+ voxels wide, so voxel quantization does not make the eyes differ.
fox = fox.paint(glint, region=head_group(Sphere((0.0248, 0.2588, 0.0800), 0.0047).mirror("x")))
fox = fox.paint(glint, region=head_group(Sphere((0.0398, 0.2462, 0.0756), 0.0026).mirror("x")))

# sit it on the floor: everything below y=0 is cut, the base is flat
fox = intersect(fox, Box((0, 0.25, 0), (0.6, 0.5, 0.6)))

# the big ears made it 34.1 cm; one uniform scale brings it to about 30 cm without touching the proportions.
# The center is the origin, so the base stays at y=0 (the whiskers and texture_weight must scale the same).
SHRINK = 0.88
fox = fox.scale(SHRINK, center=(0, 0, 0))

# whiskers: three per side, separate thin parts sampled on their own, finer grid
whiskers = []
for s in (1, -1):
    for i, (dy, dz) in enumerate(((0.004, 0.0), (-0.003, -0.004), (-0.01, -0.008))):
        # the root starts thick INSIDE the muzzle mass and thins quickly at the surface: an organic exit
        # from the cheek, not a flat card. Root next to the nose and swept FORWARD, so from the side the
        # whiskers stay in front of the face instead of cutting across the chest.
        whiskers.append(head_group(tube([(0.010 * s, 0.230 + dy, 0.092 + dz), (0.030 * s, 0.232 + dy * 1.2, 0.100 + dz),
                                         (0.060 * s, 0.234 + dy * 1.6, 0.110 + dz), (0.092 * s, 0.226 + dy * 2.4, 0.118 + dz)],
                                        [0.0032, 0.0014, 0.0009, 0.0006], m=cream)).scale(SHRINK, center=(0, 0, 0)))

# hard_angle=85 (default 50): a fully organic model with no hard edges; at 50 the normals split in the sparsely
# triangulated wide areas of the body and gave flat faceted shading.
# lod=(1, .45, .22): the default gave LOD2 only 1,440 triangles and large silhouette deviation; this gives
# 2,640, so silhouette carriers (ear tips, paws, tail arch) survive.
MODEL = Model(fox, name="fox", thin=[union(whiskers)], toon=True, triangles=12000, texture=2048, hard_angle=85,
              lod=(1, 0.45, 0.22),
              texture_weight=[(head_group(Sphere((0, 0.24, 0.06), 0.08)).scale(SHRINK, center=(0, 0, 0)), 2.0)])
