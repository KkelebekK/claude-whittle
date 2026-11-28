"""Sitting stylized fox (organic, toon). About 30 cm tall, front +Z, up +Y, floor at y=0."""
from whittle import *

orange = Material("#d9622b", roughness=0.75)
cream = Material("#f4ead9", roughness=0.8)
brown = Material("#2a1d1a", roughness=0.7)
nose = Material("#151012", roughness=0.35)
eye = Material("#120d0c", roughness=0.25)
glint = Material("#ffffff", roughness=0.2)
ear_inner = Material("#3a2622", roughness=0.8)

# --- body: hip mass + chest pushed forward and up
hip = Ellipsoid((0, 0.072, -0.035), (0.078, 0.072, 0.085))
chest = Ellipsoid((0, 0.145, 0.02), (0.058, 0.082, 0.056)).rotate(x=-14, center=(0, 0.145, 0.02))
thigh = Ellipsoid((0.058, 0.062, -0.02), (0.034, 0.056, 0.068)).rotate(x=-12, center=(0.058, 0.062, -0.02)).mirror("x")
hind_leg = Capsule((0.06, 0.014, 0.0), (0.058, 0.014, 0.072), 0.017, 0.015).mirror("x")
front_leg = Capsule((0.034, 0.15, 0.04), (0.03, 0.03, 0.07), 0.02, 0.0145).mirror("x")
front_paw = Ellipsoid((0.03, 0.013, 0.082), (0.019, 0.013, 0.026)).mirror("x")
neck = Capsule((0, 0.175, 0.018), (0, 0.228, 0.03), 0.042, 0.036)

body = union(hip, chest, thigh, neck, k=0.035)
body = union(body, front_leg, hind_leg, front_paw, k=0.014)

# --- head
skull = Ellipsoid((0, 0.24, 0.032), (0.056, 0.05, 0.05))
cheek = Capsule((0.03, 0.222, 0.045), (0.062, 0.208, 0.03), 0.026, 0.008).mirror("x")   # cheek fur, pointed tip
muzzle = Capsule((0, 0.228, 0.06), (0, 0.214, 0.128), 0.031, 0.0105)
brow = Ellipsoid((0, 0.255, 0.05), (0.04, 0.03, 0.035))
head = union(skull, brow, muzzle, k=0.02)
head = union(head, cheek, k=0.012)

# --- ears: rounded triangular plates, hollowed inside
ear_outline = [(-0.026, 0.0), (0.026, 0.0), (0.0, 0.075)]
ear = Extrusion(ear_outline, 0.016, round=0.006)
ear_hollow = Extrusion([(-0.016, 0.006), (0.016, 0.006), (0.0, 0.058)], 0.02, center=(0, 0, 0.012), round=0.003)
ear = subtract(ear, ear_hollow, k=0.004, inner=ear_inner)
ear = ear.rotate(x=-12, z=-24).translate(0.034, 0.268, 0.02).mirror("x")

# --- tail: a bushy tail that wraps around from the back and curls in front of the front paws
tail = tube([(0.0, 0.05, -0.105), (0.07, 0.036, -0.125), (0.125, 0.036, -0.045),
             (0.11, 0.034, 0.055), (0.05, 0.03, 0.115), (-0.005, 0.026, 0.125)],
            [0.024, 0.042, 0.046, 0.04, 0.03, 0.012])

fox = union(body, head, k=0.03)
fox = union(fox, ear, k=0.008)
fox = union(fox, tail, k=0.012)

# --- paint: orange base, cream chest/chin/tail tip, dark socks/ear tips
fox = fox.paint(orange)
fox = fox.paint(cream, region=Ellipsoid((0, 0.16, 0.07), (0.04, 0.085, 0.04)), soft=0.006)        # chest
fox = fox.paint(cream, region=Capsule((0, 0.2, 0.09), (0, 0.205, 0.135), 0.022), soft=0.004)       # under the chin
fox = fox.paint(cream, region=Capsule((0.05, 0.2, 0.05), (0.07, 0.205, 0.03), 0.016).mirror("x"), soft=0.004)  # cheeks
fox = fox.paint(cream, region=Sphere((0.0, 0.028, 0.13), 0.035), soft=0.006)                       # tail tip
fox = fox.paint(brown, region=Box((0, 0.0, 0.075), (0.2, 0.09, 0.05)), soft=0.01)              # front socks
fox = fox.paint(brown, region=Sphere((0.06, 0.0, 0.03), 0.05).mirror("x"), soft=0.01)             # hind paws
fox = fox.paint(brown, region=Sphere((0.052, 0.335, -0.005), 0.03).mirror("x"), soft=0.004)       # ear tips
fox = fox.paint(nose, region=Sphere((0, 0.22, 0.132), 0.013))
# eyes: almond-shaped black paint + glint
fox = fox.paint(eye, region=Ellipsoid((0.026, 0.248, 0.072), (0.011, 0.0075, 0.02)).rotate(z=-16, center=(0.026, 0.248, 0.072)).mirror("x"))
fox = fox.paint(glint, region=Sphere((0.022, 0.251, 0.078), 0.0028).mirror("x"))

# sit it on the floor: everything below y=0 is cut, the base is flat
fox = intersect(fox, Box((0, 0.25, 0), (0.6, 0.5, 0.6)))

# whiskers: separate thin parts sampled on their own, finer grid
whiskers = []
for s in (1, -1):
    for i, (dy, dz) in enumerate(((0.004, 0.0), (-0.003, -0.004), (-0.01, -0.008))):
        whiskers.append(tube([(0.016 * s, 0.218 + dy, 0.108 + dz), (0.05 * s, 0.222 + dy * 1.6, 0.104 + dz),
                              (0.085 * s, 0.214 + dy * 2.4, 0.094 + dz)], [0.0011, 0.0007], m=cream))

MODEL = Model(fox, name="fox", thin=[union(whiskers)], toon=True, triangles=12000, texture=2048,
              texture_weight=[(Sphere((0, 0.24, 0.06), 0.075), 2.0)])
