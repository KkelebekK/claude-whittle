"""Sitting stylized fox, PAINTED surface version: same form as a tuned fox run; only the surface was pushed
further with the stylized-paint tools (serrated paint borders, add_tufts fur tufts, Tone painted shading).
About 30 cm tall."""
from whittle import *

orange = Material("#d9622b", roughness=0.75)
cream = Material("#ffffff", roughness=0.78)   # mane/cheeks pure white: a dirty cream fell to grey-lavender in the toon shadow band
brown = Material("#2a1d1a", roughness=0.7)
light_brown = Material("#573c33", roughness=0.72)   # toe ridges: grooves did not read on a flat black block (#45302a was still too dark)
nose = Material("#151012", roughness=0.35)
eye = Material("#120d0c", roughness=0.25)
glint = Material("#ffffff", roughness=0.2)
ear_inner = Material("#f0dcc6", roughness=0.85)
ear_inner_paint = Material("#e8c9ae", roughness=0.85)

# --- body: hip mass + chest pushed forward and up
# The body was narrowed a little (big head / small body cuteness ratio) and the thigh pulled in:
# at x 0.057+0.032=0.089 it stuck out 17 mm past the hip (0.072), making a bolt-on bulge with a
# seam line above it in the side silhouette. Now 0.080, only 11 mm proud of the hip.
hip = Ellipsoid((0, 0.070, -0.035), (0.069, 0.067, 0.078))
# rx 51 -> 47 mm: the chest/mane area looked massive and weakened the big-head contrast
chest = Ellipsoid((0, 0.145, 0.02), (0.047, 0.077, 0.050)).rotate(x=-14, center=(0, 0.145, 0.02))
thigh = Ellipsoid((0.050, 0.061, -0.02), (0.030, 0.052, 0.062)).rotate(x=-12, center=(0.050, 0.061, -0.02)).mirror("x")
hind_leg = Capsule((0.06, 0.014, 0.0), (0.058, 0.014, 0.072), 0.017, 0.015).mirror("x")
front_leg = Capsule((0.034, 0.15, 0.04), (0.03, 0.03, 0.07), 0.02, 0.0145).mirror("x")
front_paw = Ellipsoid((0.03, 0.013, 0.082), (0.019, 0.013, 0.026)).mirror("x")
neck = Capsule((0, 0.175, 0.018), (0, 0.228, 0.03), 0.042, 0.036)
# toes: three bumps at the paw tip that read separately
# three toes spaced one diameter apart: overlapping, they read like messy teeth
front_toes = union([Capsule((x, 0.0125, 0.078), (x, 0.0100, 0.110), 0.0072, 0.0062)
                    for x in (0.017, 0.030, 0.043)], k=0.003).mirror("x")
hind_toes = union([Capsule((x, 0.0135, 0.052), (x, 0.0110, 0.088), 0.0072, 0.0062)
                   for x in (0.046, 0.059, 0.072)], k=0.003).mirror("x")

# shoulder/back filler: turns the angular chest-to-hip transition into one continuous curve.
# rx narrower than the hip -> the silhouette from behind does not widen, only the vertical back line rounds.
# rx must sit between chest (51) and hip (69): at 50 a waist formed between cheek and hip that first
# narrowed then widened, leaving a flat seam line on the flank.
# Still narrower than the hip -> the silhouette from behind does not widen.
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

# --- ears: rounded triangular plates, hollowed inside
# y rotation: the ear faces forward-OUTWARD; facing straight forward, only its thickness shows from the side (a stiff spike)
# small z rotation: seen from the front the ears stand almost upright (no wide "M" notch)
def place_ear(s):
    return s.rotate(x=-8, y=20, z=-13).translate(0.030, 0.258, 0.018).mirror("x")


ear_outline = [(-0.034, 0.0), (0.034, 0.0), (0.0012, 0.080), (-0.0012, 0.080)]   # ~1 mm at the tip: a real point
# a wedge, NOT a plate: thick outline + swollen root + rounded ridge thinning from root to tip.
# Thickness 26 mm (~32 mm after head_group()): reads as a solid wedge from the side, not a thin flag.
# round 9 -> 5 mm and ridge capsule 0.062/12 mm -> 0.048/9 mm: these were what made the round cap at the tip
# (a 12 mm ball left a 24 mm blunt dome at the tip).
ear = union(Extrusion(ear_outline, 0.026, round=0.005),
            Ellipsoid((0, 0.012, -0.008), (0.036, 0.032, 0.030)),
            Capsule((0, 0.002, -0.006), (0, 0.048, -0.002), 0.030, 0.009), k=0.014)
# THICKNESS WEDGE. The extrusion thickness is CONSTANT from base to tip (26 mm), so narrowing the triangle
# only sharpens the FRONT silhouette; from the side/back the tip stays a blunt 26 mm edge. This wedge lies in
# the ZY plane: +-50 mm at the base (cuts nothing, all thickness stays at the base), narrows after y=0.053 down
# to +-2.5 mm at the tip -> the tip is a sharp point in ALL THREE of the front, side and back silhouettes.
# rotate(y=90): local X -> world -Z, thickness -> X.
wedge = Extrusion([(-0.050, -0.040), (0.050, -0.040), (0.050, 0.000),
                   (0.0025, 0.082), (-0.0025, 0.082), (-0.050, 0.000)],
                  0.200, center=(0, 0, 0)).rotate(y=90)
ear = intersect(ear, wedge)
# shallow cup: carves only 5 mm of the 26 mm thickness -> opens no slit or gap in the silhouette
ear_hollow = Extrusion([(-0.019, 0.020), (0.019, 0.020), (0.0, 0.052)], 0.030, center=(0, 0, 0.023), round=0.006)
ear = subtract(ear, ear_hollow, k=0.008, inner=ear_inner)
ear = place_ear(ear)
# paint region of the cup: starts well above the base so it does not spill onto the skull.
# As the ear grew (head scale 1.26) the old 23x34 mm patch was a thin sliver inside the ear;
# 27x43 mm also reaches the rim of the cup -> a light inner surface reads from the front.
ear_inner_region = place_ear(
    Extrusion([(-0.027, 0.021), (0.027, 0.021), (0.0, 0.064)], 0.048, center=(0, 0, 0.023), round=0.004))


# --- stylized proportion: scale the whole head group (head, ears, face paint, whiskers) in one go
def head_group(s):
    return s.scale(1.26, center=(0, 0.19, 0.03)).translate(0, -0.024, 0)   # 1.22 -> 1.26: big-head contrast


def head_group_point(p):
    x, y, z = p
    return (x * 1.26, 0.19 + (y - 0.19) * 1.26 - 0.024, 0.03 + (z - 0.03) * 1.26)


head = head_group(head)
ear = head_group(ear)

# --- chest mane: a wide fluffy mass with short pointed tufts along its lower edge
# base: a wide collar mass wrapping under the neck; tufts are short, pointed and open outward
# The base collar is wide enough to wrap the shoulders too (rx 64 mm): on a narrow base the outer lobes
# looked like white bumps detached from the shoulders; now they all grow out of one continuous collar.
mane = union(
    Ellipsoid((0, 0.159, 0.050), (0.060, 0.044, 0.037)),
    # the middle tuft goes DOWN, not forward: the old version reaching z 0.086 left a pointed spur
    # sticking out forward under the chin in the side silhouette (it broke the profile).
    Capsule((0, 0.158, 0.070), (0, 0.122, 0.076), 0.022, 0.011),
    Capsule((0.030, 0.158, 0.066), (0.048, 0.128, 0.074), 0.021, 0.010).mirror("x"),
    Capsule((0.046, 0.160, 0.050), (0.062, 0.132, 0.052), 0.020, 0.011).mirror("x"),
    Capsule((0.044, 0.166, 0.030), (0.058, 0.144, 0.024), 0.019, 0.011).mirror("x"),
    k=0.018)   # long lobes with distinct pointed tips: neither blunt bumps nor saw teeth
mane = share(mane)

# --- tail: a bushy tail that leaves the hip and wraps around LEANING on the side of the body
# (its inner surface is buried in the hip/thigh, so it does not sit beside the body like a separate sausage)
# the tip does not pass IN FRONT of the body, it rests on the right side: both front paws stay visible
tail_points = [(0.000, 0.090, -0.085), (0.062, 0.072, -0.112), (0.104, 0.052, -0.040),
               (0.104, 0.040, 0.040), (0.086, 0.032, 0.092), (0.068, 0.028, 0.120)]
tail_radii = [0.030, 0.044, 0.047, 0.042, 0.030, 0.016]
tail = tube(tail_points, tail_radii)


# NO SEPARATE TUFTS on the tail, on purpose. Three attempts (blunt lobes / upright pointed tips / pointed
# tips lying along the flow) always read as bubbles or hedgehog spines: a round-section cone growing out of
# the surface looks like a spine, not fur, however flat it lies. The director's note prefers a smooth tail.
# noise(0.0035, 0.030) was tried too: it adds almost nothing to the silhouette but turns the tail into a
# pitted, strawberry-like surface in clay - it takes the bump risk without paying for it. What breaks the
# silhouette is the serrated white paint border at the tail TIP (tail_tip_region).

fox = union(body, head, k=0.03)
fox = union(fox, ear, k=0.018)   # blend the ear root into the head (no flag glued on from the side)
# k=0.005 was a hard seam: where the tail tube leans on the body it left a line crossing the body in the side
# and 3/4 views that read like a wireframe trace. A 0.016 fillet turns it into form; the tail now separates
# from the body from behind thanks to the fur tufts.
fox = union(fox, tail, k=0.016)
# k=0.007 was a hard seam: it left a visible notch between the front paw and the collar in the side silhouette.
# 0.013 closes it; since the white border comes from the paint region (mane.inflate(0.007), soft=0.002) and
# NOT from geometry, the color border stays sharp.
fox = union(fox, mane, k=0.013)

# --- paint: orange base, cream chest/chin/tail tip, dark socks/ear tips
# PAINTED VERSION: the borders of the cream regions are zigzagged with serrate() like fur tufts; teeth lie along the fur flow.
fox = fox.paint(orange)
# chest mane: teeth point DOWN (fur flows down from the chest), long and irregular -> a serrated bib edge
fox = fox.paint(cream, region=mane.inflate(0.007).serrate(0.016, 0.010, irregular=0.7, direction=(0, -1, 0.25)), soft=0.0015)
# middle of the chest, the bib's tongue reaching down. Direction-less serrate: this ellipse's side edges run
# parallel to the flow (down); with direction=(0,-1,..) those edges grew orange splinters inside the white
# instead of teeth
fox = fox.paint(cream, region=Ellipsoid((0, 0.150, 0.062), (0.030, 0.062, 0.036)).serrate(0.012, 0.009, irregular=0.7, seed=3), soft=0.0015)
fox = fox.paint(cream, region=head_group(Capsule((0, 0.206, 0.062), (0, 0.212, 0.104), 0.026)), soft=0.004)  # chin / under the mouth
# cheeks: teeth point outward-backward (cheek fur flows out of the face)
fox = fox.paint(cream, region=head_group(Capsule((0.05, 0.198, 0.044), (0.076, 0.204, 0.016), 0.023)
                                         .serrate(0.010, 0.007, irregular=0.6, direction=(0.4, 0.5, -1), seed=5).mirror("x")), soft=0.0015)
# tail tip: a flat section with a brush-stroke border (tongues of white reach toward the tail root)
tail_tip_dir = (0.45, 0.10, -0.89)    # from tip toward root
tail_tip_region = intersect(Plane((0.084, 0.034, 0.090), tail_tip_dir), Sphere((0.07, 0.03, 0.115), 0.075))
fox = fox.paint(cream, region=tail_tip_region.serrate(0.026, 0.011, irregular=0.8, direction=tail_tip_dir, style="brush"), soft=0.0015)
# dark socks: narrow regions wrapping the legs (must not spill onto the tail)
# socks reach the wrist: the regions follow the bend of the leg axis and cover the lower leg, not just the paw
# the lower end must also pass the toe TIPS, or orange toe tips grin out from under the black sock
# sock top y 0.078 -> 0.058: covering more than half the leg, the two front socks and the hind-paw sock
# merged into one big black mass in the 3/4 view and the toes did not read. Lower socks leave orange leg between.
fox = fox.paint(brown, region=Capsule((0.031, 0.058, 0.064), (0.030, 0.009, 0.100), 0.021).mirror("x"), soft=0.003)
fox = fox.paint(brown, region=Capsule((0.059, 0.034, 0.010), (0.059, 0.010, 0.094), 0.021).mirror("x"), soft=0.003)
# toe RIDGES (not the grooves) one step lighter: radius 5.5 mm < toe 7.2 mm, so it does not spill into the groove.
# Three separate toes read in the toon shadow instead of one flat black block.
fox = fox.paint(light_brown, soft=0.002, region=union(
    [Capsule((x, 0.0125, 0.082), (x, 0.0100, 0.108), 0.0055) for x in (0.017, 0.030, 0.043)]).mirror("x"))
fox = fox.paint(light_brown, soft=0.002, region=union(
    [Capsule((x, 0.0135, 0.060), (x, 0.0110, 0.086), 0.0055) for x in (0.046, 0.059, 0.072)]).mirror("x"))
fox = fox.paint(ear_inner_paint, region=head_group(ear_inner_region.serrate(0.006, 0.005, irregular=0.5)), soft=0.0015)                              # inner ear
fox = fox.paint(brown, region=head_group(Sphere((0.043, 0.320, 0.009), 0.025).serrate(0.008, 0.006, irregular=0.6, direction=(0, -1, 0), style="brush").mirror("x")), soft=0.002)   # ear tips
fox = fox.paint(nose, region=head_group(Sphere((0, 0.2275, 0.106), 0.0135)))
# eyes: the whole protruding dome dark + two glints
fox = fox.paint(eye, region=head_group(Sphere((0.031, 0.2515, 0.069), 0.0172).mirror("x")), soft=0.002)
# glints big enough to stick out of the dome: the blend inflates the surface and they would vanish inside.
# At 6.0/4.0 mm the two together covered more than half the eye and the eye read WHITE
# (the dark iris disappeared: a scared look, not a cute one). 4.7/2.6 mm: still 3+ voxels wide, so voxel
# quantization does not make the two eyes differ, but the iris stays dominant.
fox = fox.paint(glint, region=head_group(Sphere((0.0248, 0.2588, 0.0800), 0.0047).mirror("x")))
fox = fox.paint(glint, region=head_group(Sphere((0.0398, 0.2462, 0.0756), 0.0026).mirror("x")))

# --- fur tufts (AFTER the paint: they bring their own material and blend into the body paint at the root)
# cheek ruff: pointed tufts fanning outward-down from under the face, breaking the silhouette
fox = add_tufts(fox, [head_group_point(p) for p in [(0.046, 0.198, 0.062), (0.066, 0.200, 0.040), (0.080, 0.207, 0.016)]],
                length=0.024, width=0.022, thickness=0.007, fullness=0.9, from_center=head_group_point((0, 0.225, 0.040)), lift=30, curl=0.3, irregular=0.5,
                mirror="x", m=cream, seed=1)
# lower edge of the chest mane: tufts flowing down, lying on the surface (a serrated bib edge seen from the side)
fox = add_tufts(fox, [(0.0, 0.118, 0.080)] + [(0.022, 0.124, 0.078), (0.045, 0.134, 0.066), (0.058, 0.146, 0.048)],
                length=0.020, width=0.015, direction=(0, -1, 0.3), lift=18, curl=0.2, irregular=0.5, mirror="x", m=cream, seed=2)
# tail tip: a brush tip sticking out past the end along the tail direction
tip_dir = (-0.45, -0.10, 0.89)
fox = add_tufts(fox, [(0.074, 0.044, 0.110), (0.088, 0.032, 0.108), (0.076, 0.018, 0.114)],
                length=0.018, width=0.016, thickness=0.006, direction=tip_dir, lift=20, curl=0.2, irregular=0.5, m=cream, seed=3)
# (a forelock on top was tried: it read like a knot/crown between the ears, removed)

# sit it on the floor: everything below y=0 is cut, the base is flat
fox = intersect(fox, Box((0, 0.25, 0), (0.6, 0.5, 0.6)))

# brief said "roughly 30 cm": with the big ears it came out at 34.1 cm. Shrink with one uniform scale
# without touching the proportions; the center is the origin, so the base stays at y=0.
# (the whiskers and the texture_weight region must be scaled by the same factor)
SHRINK = 0.88
fox = fox.scale(SHRINK, center=(0, 0, 0))

# whiskers: separate thin parts sampled on their own, finer grid
whiskers = []
for s in (1, -1):
    for i, (dy, dz) in enumerate(((0.004, 0.0), (-0.003, -0.004), (-0.01, -0.008))):
        # the root starts thick INSIDE the muzzle mass and thins quickly at the surface:
        # an organic exit from the cheek instead of a flat thin card sticking out
        # The root moved next to the nose (z 0.080 -> 0.092) and the sweep turned FORWARD
        # (tip z 0.090 -> 0.118): they used to be almost purely lateral, so in the side view the tips fell
        # right in front of the chest and made a tangle of lines across the body. Now they stay IN FRONT of
        # the face when seen from the side.
        whiskers.append(head_group(tube([(0.010 * s, 0.230 + dy, 0.092 + dz), (0.030 * s, 0.232 + dy * 1.2, 0.100 + dz),
                                         (0.060 * s, 0.234 + dy * 1.6, 0.110 + dz), (0.092 * s, 0.226 + dy * 2.4, 0.118 + dz)],
                                        [0.0032, 0.0014, 0.0009, 0.0006], m=cream)).scale(SHRINK, center=(0, 0, 0)))

# hard_angle=85 (default 50): a fully organic model with no hard edges. At 50 the normals split in the
# sparsely triangulated wide areas of the body and gave flat faceted shading.
# lod: the default (1, .35, .12) brought LOD2 down to 1,440 triangles and the panel reported large silhouette
# deviation (red/blue halo) in LOD1-2 every round. (1, .45, .22) gives LOD2 2,640 triangles - places that
# carry the silhouette (ear tips, paws, tail arch) survive.
MODEL = Model(fox, name="fox_painted", thin=[union(whiskers)], toon=True, triangles=12000, texture=2048, hard_angle=85,
              lod=(1, 0.45, 0.22),
              texture_weight=[(head_group(Sphere((0, 0.24, 0.06), 0.08)).scale(SHRINK, center=(0, 0, 0)), 2.0)],
              # painted shading: cool violet shadow in cavities (white -> lavender, orange -> brick), warm light on
              # the tips, brush marks along the fur flow (down). Eyes and glints excluded.
              tone=Tone(shadow="#a097cc", light="#fff0cf", band=3, brush=0.4, brush_dir=(0, 1, 0.3),
                        exclude=head_group(Sphere((0.031, 0.2515, 0.069), 0.019).mirror("x")).scale(SHRINK, center=(0, 0, 0))),
              closeups=[((0.0, 0.185, 0.050), 0.105, -35), ((0.060, 0.040, 0.080), 0.080, 55), ((0.0, 0.130, -0.010), 0.13, 135)])
