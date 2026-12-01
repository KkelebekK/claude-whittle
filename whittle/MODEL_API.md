# whittle: model authoring guide

A model is a single Python file (`model.py`). The file describes the shape as a signed distance field (SDF) and
ends by defining `MODEL = Model(...)`. The compiler does the rest: meshing, simplification, LODs, UVs, texture
baking, GLB export and the check sheet.

```
python -m whittle build model.py --output out/ --quality draft   # fast (~3-10 s): look, fix
python -m whittle build model.py --output out/ --quality final   # full (~30-90 s): LOD0-2, 2K textures, baking
```
After every round look at `out/sheet.png` (5 views x painted/clay/silhouette) and read `warnings`/`errors` in
`out/metrics.json`. Full examples: `examples/fox.py` (organic, toon, whiskers as `thin`), `examples/fox_painted.py`
(hand-painted look: serrated paint borders, fur tufts, painted tone), `examples/chest.py` (hard surface: plate,
groove, rivets), `examples/mimic_simple.py` (rig + animation: see **Rig and animation** below) and
`examples/mimic.py` (a long loop's result: the same techniques at full detail).

## Coordinates and units
- Units are **meters**. **+Y up, +Z front** (the model faces +Z), X is sideways. The model sits on the **y = 0 floor**.
- Left and right: since the model faces +Z, a character's **own right side is -X** and its left side is +X.
  If a brief says "right hand", build that part at -X.
- Sheet views: `front` from +Z, `3/4 left` from the model's front-left (-X side), `3/4 right` from its front-right (+X),
  `side (right)` from +X, `back` from -Z. (View names describe the camera position, not the character's sides.)
- Sense of scale: on a 30 cm character 1 mm is fine detail; at `final` quality the voxel is about height/448
  (30 cm -> ~0.7 mm); anything finer goes into `thin=[...]` or `detail()`.

## Smallest example
```python
from whittle import *

red = Material("#c0392b", roughness=0.5)
body = Sphere((0, 0.1, 0), 0.1, m=red)
handle = Torus((0, 0.2, 0), 0.04, 0.01, axis=(0, 0, 1))
MODEL = Model(union(body, handle, k=0.01), name="ball", triangles=4000)
```

## Material
`Material(color, roughness=0.6, metal=0.0, pattern=None)` - color is `"#rrggbb"` or `(r,g,b)` (0-1 or 0-255). `roughness`
0 mirror ... 1 matte; `metal` 0 or 1 (a metal surface reflects its color: pick a mid grey like `#6b6e74` for iron, not black).
`pattern=(amplitude, scale)` adds a noise texture to color/roughness; `scale` is one number or `(sx, sy, sz)` in meters.
Wood grain: `pattern=(0.28, (0.25, 0.0035, 0.006))` (long fibers along x). Light texture: `pattern=(0.12, 0.01)`.
Given to primitives with `m=`; without it the surface is grey. Colors are baked into the textures (one PBR material
in the game engine).

## Primitive volumes (all take `m=`)
| Constructor | Note |
|---|---|
| `Sphere(center, r)` | |
| `Ellipsoid(center, (rx, ry, rz))` | body, head, muscle masses |
| `Box(center, (sx, sy, sz), round=0, chamfer=0)` | **full** size; `round` edge radius, `chamfer` 45 degree edge chamfer |
| `Cylinder(a, b, r, round=0, chamfer=0)` | axis from a to b |
| `Capsule(a, b, ra, rb=None)` | round-ended (tapering) tube from a to b: limb, finger, horn |
| `Cone(a, b, ra, rb, round=0)` | flat-capped truncated cone |
| `Torus(center, R, r, axis=(0,1,0))` | ring; `axis` is the ring's normal |
| `HexPrism(a, b, r)` | nut/bolt |
| `Extrusion([(x,y),...], thickness, center=(0,0,0), round=0, chamfer=0)` | polygon in local XY, thickness along Z: ear, plate, emblem, sword |
| `tube(points, radius)` | tube along a smooth curve through the points; `radius` a number or a list per point (tapers). Tail, hair strand, whisker, cable |
| `Plane(point, normal)` | infinite half-space (normal points out). **Only** inside `intersect`/`subtract`/`groove` |

## Combining
```python
union(a, b, c, k=0, chamfer=0, round=0)       # union. k>0 smooth blend (organic), chamfer>0 chamfered seam, round>0 fillet
subtract(a, b, c, k=0, chamfer=0, round=0, inner=None)  # carve b, c out of a. chamfer/round: the cut edge. inner: material of the cut face
intersect(a, b, k=0, chamfer=0, round=0)      # intersection
a | b,  a - b,  a & b                         # shorthand (sharp)
```
- **Organic**: `union(..., k=0.01-0.04)`. k is the width of the blend zone (meters). A large k fuses parts; parts that must
  stay separate (fingers, hair tufts) go into separate `union` groups with a small k.
- **Hard surface**: sharp `union/subtract` + `chamfer`/`round`. Don't leave edges razor sharp: in a game a 1-3 mm chamfer
  catches the light.

## Transforms and modifiers (methods on every shape)
```python
s.translate(x, y, z)
s.rotate(x=0, y=0, z=0, center=None)      # degrees; X first, then Y, then Z
s.rotate_axis((ax,ay,az), angle, center=None)
s.scale(k, center=None)                   # uniform scale only
s.mirror("x")                             # copies the +x half to -x (build the part on the +x side!)
s.inflate(r)    # grows the whole surface by r, rounds the corners      s.shrink(r)  # r inward
s.shell(t)      # hollow, the outer surface is kept, t is the wall thickness (helmet, bucket)
s.noise(amplitude, scale, octaves=3)      # organic surface displacement (stone, bark). amplitude in meters
s.paint(material, region=None, soft=0)    # paint the surface that lies INSIDE the region shape; soft = transition width
s.detail()                                # detail that is only baked into the textures (see below)
```
Paint order matters: a later `paint` overwrites earlier ones. Example: first `body.paint(orange)`, then
`.paint(white, region=Ellipsoid(chest...), soft=0.006)`. Eyes, mouth, patterns, dirt: use a paint region instead of geometry.

## Hard-surface tools
```python
plate(body, region, thickness, chamfer=0, round=0, m=None, groove=0)
    # raised armor plate that FOLLOWS the body surface: the part inside the region shape rises by 'thickness'.
    # chamfer: plate edge. groove>0: a parting line around the plate. Returns body + plate.
recess(body, region, depth, chamfer=0, inner=None)   # a recessed panel parallel to the surface inside region
groove(body, cutter, width, depth, chamfer=None, inner=None)
    # panel line: a groove where the cutter surface (Plane, Sphere, Cylinder...) cuts the body
hole(body, a, b, r, chamfer=0, inner=None)           # cylindrical hole
rivets(body, points, radius, height=None, head="dome", m=None)
    # SNAPS the points onto the body SURFACE and puts a head on each, perpendicular to the surface normal.
    # head: "dome" | "flat" | "hex" | "screw" | "star". Returns only the heads -> add them with union(body, ...).
```
Point arrays (feed them to `rivets`; the points only need to be near the surface):
```python
line_points(a, b, n, ends=True)                       # n points from a to b
arc_points(center, axis, radius, n, start=0, angle=360, zero_dir=None)
    # the angle starts at zero_dir and grows around axis by the right-hand rule:
    # axis=(1,0,0), zero_dir=(0,0,1) -> goes from +z down to -y; for an upward arc use axis=(-1,0,0)
grid_points(corner, u, v, nu, nv)                     # corner + u, v edge vectors
edge_points([c1, c2, c3, ...], n, inset=0)            # along the edges of a closed polygon, inset: shift toward the center
copies(shape, [(x,y,z), ...])                         # translated copies of a shape
```

## Using the same shape twice: `share()`
`plate`, `recess` and `groove` use the body two or three times internally; they handle it themselves. If you use one shape
both as itself and as its `shrink/inflate` version in the same expression, first write `g = share(g)`: it is evaluated
once. If you don't, the result is still correct but the time multiplies as you chain.

## Mesh or texture? `detail()`
In a game model small detail (rivets, screws, panel lines, carving, stitching) lives in the **normal map**, not in the
geometry. A shape marked with `.detail()` does not enter the mesh at `final` quality; it is only baked into the
normal/AO/color textures. In `draft` it shows up in the mesh (so you can see where it is). Rule: bumps/dents smaller than
~2% of the height -> `detail()`.
```python
slot = intersect(Membrane(Plane((0, 0.1, 0), (0, 1, 0)), 0.003), Complement(body.shrink(0.002)))
body = subtract(body, slot.detail(), chamfer=0.001)                  # panel line baked into the textures
body = union(body, rivets(body, points, 0.004).detail())             # rivets baked into the textures
```
(`groove(...)` cuts a groove that goes into the mesh; write it as above if you want it baked. `Membrane(s, t)`: a thin
membrane extending t/2 to both sides of the surface of s; `Complement(s)`: the outside of s.)

## Thin parts: `thin=[...]`
Parts thinner than ~3 voxels of the grid (whiskers, antennae, thin hair strands, rope) break apart on the main grid. Don't
add them to the main shape; put them in the `Model(thin=[...])` list: each is sampled on its own grid, 3 times finer,
simplified separately and goes into the same GLB/textures. They must touch the main body (if not, they are marked purple
on the sheet).

## Model
```python
MODEL = Model(shape, name="fox",
              thin=[],              # parts sampled on a separate fine grid
              triangles=20000,      # LOD0 triangle target (LOD1 35%, LOD2 12%: lod=(1, .35, .12))
              texture=2048,         # LOD0 texture size (LOD1 half, LOD2 a quarter)
              toon=False,           # True: toon shading + outline (in the GLB an 'outline' inverted-hull node)
              outline=None,         # toon outline width (m), default 0.4% of the height
              outline_color="#1a1414",
              hard_angle=50,        # normals are split on edges sharper than this angle
              texture_weight=[(Sphere(face_center, r), 2.0)],  # 2x texels in that region (face, emblem)
              thin_warn=None,       # places thinner than this are orange on the sheet (default 1.2% of the height)
              voxel=None,           # 'final' voxel size (m); default height/448
              tone=None,            # Tone(...) or True: painted tone baked into the albedo (see below)
              closeups=None,        # closeup band views (see below)
              bones=None,           # [Bone(...)] rig -> glTF skin (see Rig and animation below)
              animations=None)      # [Animation(...)] clips defined in code
```

## Stylized, hand-painted surface
Flat color regions + a smooth surface read as a "plastic toy". The stylized hand-painted look comes from three things;
each is a few lines with the tools below. Apply them in order and check the **closeup** band of `sheet.png` after each step.

### 1. Serrated / brush-stroke paint border: `serrate`
```python
region.serrate(length, spacing, irregular=0.5, direction=None, style="zigzag", sharp=1.0, seed=0)   # = serrate(region, ...)
```
Makes the border of a **paint region** toothed; pass it into `paint(..., region=...)`. The original border runs through the
middle of the teeth (on average the region does not grow). `length`: tooth length (tip to base, m), `spacing`: distance
between teeth (m), `irregular` 0..1: jitter of length/position (0.6-0.8 hand-painted; 0 a mechanical saw). `direction`: the
**fur flow** the teeth lie along (a world direction; teeth extend in this direction; the region border should cross it).
`None`: teeth perpendicular to the region border (when the direction is unclear or the border curls: inner ear, round spot).
`style="zigzag"`: pointed triangular tufts (mane, cheeks); `"brush"`: round-tipped brush strokes of varying length
(tail tip, socks, ear tip).
```python
# chest bib: teeth flow down
fox = fox.paint(cream, region=mane.inflate(0.007).serrate(0.016, 0.010, irregular=0.7, direction=(0, -1, 0.25)), soft=0.0015)
# tail tip: a section across the tail, white tongues reach toward the ROOT (direction = from tip to root)
direction = (0.45, 0.10, -0.89)
tip = intersect(Plane((0.084, 0.034, 0.090), direction), Sphere((0.07, 0.03, 0.115), 0.075))
fox = fox.paint(cream, region=tip.serrate(0.026, 0.011, irregular=0.8, direction=direction, style="brush"), soft=0.0015)
# on a mirrored region apply serrate BEFORE mirror (both sides get symmetric teeth)
cheek = Capsule(a, b, 0.023).serrate(0.010, 0.007, direction=(0.4, 0.5, -1)).mirror("x")
```
Sizing: `spacing` ~ 1/8-1/15 of the region's perimeter; `length` ~ 1-2.5 x `spacing`. Keep `soft` small (1-2 mm): a blurry
border swallows the teeth. The tooth direction must match the flow visible on the surface (down on the chest, outward-back
on the cheeks, toward the root on the tail).

### 2. Fur tufts: `add_tufts` (many) and `Tuft` (one)
```python
body = add_tufts(body, points, length, width, thickness=None, direction=None, from_center=None, lift=25, curl=0.25,
                 side=0, fullness=0.6, irregular=0.3, k=None, embed=None, mirror=None, m=None, seed=0)
```
**Snaps** the `points` (they only need to be near the surface) onto the body surface (like `rivets`) and grows a flat,
root-to-tip tapering, curling tuft from each. Returns **body + tufts** (a smooth weld `k` wide at the root, getting sharper
toward the tip). `length`: visible length above the surface, `width`: root width, `thickness`: root thickness (default
`width*0.4`). Direction: `direction=(x,y,z)` (or an `(n,3)` array, one per point) **or** `from_center=point` (tufts fan out
from that point: cheek/neck ruff). `lift`: angle off the surface (15-20 lie on the surface, 30-40 break the silhouette).
`curl`: outward curl of the tip (fraction of length), `side`: sideways curl. `fullness` 0 a flat triangle .. 1 a full
flame/leaf. `mirror="x"`: an x-mirrored copy of every tuft (give the points on +x). `m`: tuft color; `None` -> the body's
paint at that point.
```python
# cheek ruff: white pointed tufts fanning out from the face, breaking the silhouette seen from the front
fox = add_tufts(fox, [(0.058, 0.170, 0.076), (0.083, 0.174, 0.048), (0.101, 0.183, 0.018)],
                length=0.024, width=0.022, thickness=0.007, fullness=0.9, from_center=(0, 0.207, 0.043),
                lift=30, curl=0.3, irregular=0.5, mirror="x", m=cream, seed=1)
# tufts flowing down along the lower edge of the chest mane
lower_edge = curve_points([(0, 0.118, 0.080), (0.03, 0.126, 0.076), (0.058, 0.146, 0.048)], 4)
fox = add_tufts(fox, lower_edge, length=0.020, width=0.015, direction=(0, -1, 0.3), lift=18, mirror="x", m=cream)
```
`curve_points(points, n, ends=True)`: n evenly spaced points along a smooth curve through the points (mane edge, tail ridge).
`line_points`, `arc_points` and `edge_points` work too. To place a single tuft by hand,
`Tuft(root, tip, width, thickness=None, normal=(0,1,0), curl=0.2, side=0, fullness=0.6, m=None)` is a shape:
`union(body, Tuft(...), k=0.004)`. `normal` is the direction the flat face looks toward (the surface normal).

**Tuft traps (fallen into again and again in the loop):**
- **Reads as lumps/bubbles**: the tuft is short and thick, or the weld `k` is large. Keep `length >= 1.2*width`,
  `thickness <= 0.4*width`, `k <= 0.5*width`. Don't make tufts from round-section `Capsule`/`tube`: from the side they read as
  spikes or sausages; `Tuft` is flat.
- **Reads as hedgehog spines**: the lift is steep (> 45 degrees), the tufts are all the same length and evenly spaced, or
  their directions don't follow the surface flow. Tufts must **lie** along the direction the fur flows; they should break the
  silhouette only at the edge (cheek, under the mane, tail tip). Use `irregular` 0.4-0.6. Don't sprinkle tufts all over the
  body: clusters of 3-6, only on the silhouette edge.
- Add tufts **after the paint** and give their color with `m=`: a region-less `paint(orange)` overwrites everything before it.
  `m=` blends its color softly into the body at the root: put a white tuft at the edge of a white region (a white tuft put in
  the middle of orange leaves a pale smudge at its root). For a tuft the same color as the body leave `m=None`.
- Tuft tips are thin: expect them to show orange (**thin**) in the clay row and a `thin_area_pct` warning; that is fine.
  The compiler removes tip crumbs below the voxel size (`metrics.json` -> `crumbs_removed`).
- In `draft` (voxel ~1.5 mm) tufts may look blunt and broken; judge their form at `final`.

### 3. Painted tone: `Model(tone=Tone(...))`
```python
Tone(shadow="#9088c0", light="#fff0cf", cavity=1.0, tip=0.7, top=0.6, light_dir=(-0.25, 1, 0.35),
     band=3, brush=0.4, brush_scale=None, brush_dir=None, exclude=None, curvature_scale=None, strength=1.0)
```
Painted shadow/light baked into the albedo texture (into vertex colors in draft), independent of lighting: it also shows in
the game engine.
- **Cavities dark and cool**: AO + concavity -> color x `shadow`. A cool violet `shadow` turns white to lavender and orange
  to brick (a painter's shadow). `cavity` is its strength.
- **Tips light and warm**: `light` is added on narrow convex tips such as ears, tufts and fingers (not added to dark colors).
  `tip` is its strength. Wide domes like the head or body don't count as tips.
- **Top light**: surfaces facing `light_dir` are lighter, those facing away (under the tail, under the chin) are in shadow.
  `top` is its strength.
- `band=3`: two shadow bands + one light band, hard-edged (cel painting); `band=0`: soft transition.
- `brush`: brush blotches that jitter the band edges and the tone; with `brush_dir` the blotches stretch in that direction
  (fur flow).
- `exclude`: no tone on the surface inside this shape (eyes, glints, emblems). Give it in final model coordinates
  (if you `scale` the model afterwards, apply the same to `exclude`).
```python
MODEL = Model(fox, toon=True, ...,
              tone=Tone(shadow="#a097cc", band=3, brush=0.4, brush_dir=(0, 1, 0.3),
                        exclude=Sphere((0.034, 0.222, 0.069), 0.021).mirror("x")))
```
`tone=True` is the default `Tone()`. Only tried on organic/stylized models; on hard surface (chest, armor) start soft with
`band=0` and look at the sheet.
If the tone looks too blotchy lower `brush` first, then `cavity`; if the shadow is too violet move `shadow` toward grey.

### Closeup band
Below the 3 rows of `sheet.png` there is the **closeup** band: three magnified painted views (surface detail, border teeth,
tufts and tone read here). Default: top-front (3/4 left), middle (3/4 right), bottom-back. Your own choice:
`Model(closeups=[(center, radius, azimuth[, elevation]), ...])` (at most 3; `radius` is half the height of the view (m),
`azimuth` 0 front, -45 3/4 left, 45 3/4 right, 90 side, 180 back). E.g. `closeups=[((0, 0.185, 0.05), 0.105, -35), ...]`.

## Check sheet and metrics
- `sheet.png`: columns front, 3/4 left, 3/4 right, side (right), back; rows **painted** (final texture/toon), **clay** (grey +
  normal + AO; **orange = thin**, **purple = loose part**), **silhouette** (ortho, 0 degree elevation; in `final`
  **red = lost in LOD2**, **blue = LOD2 overshoot**); below them the **closeup** band (three magnified painted views).
- `metrics.json`: `triangles, vertices, seconds, quality, errors, warnings, size_m, voxel_mm, part_count, loose_parts,
  thin_area_pct, lod[...]` (+ `crumbs_removed` when present: number of sub-voxel tip crumbs dropped). On error the exit code is
  non-zero, `errors` is filled and `trace` holds the end of the traceback.
- `viewer.html`: open it from the output folder with `python -m http.server` (LOD0-2, Painted/Clay/Wire/Silhouette, Turntable).
  Headless check: `python -m whittle verify out/ --png look.png` (exit code 1 on console errors).
- GLB: a `model` node (POSITION/NORMAL/TANGENT/TEXCOORD_0, one PBR material: color + normal + ORM textures), with toon an
  extra `outline` node (inverted hull, KHR_materials_unlit). In `draft` there are no textures, only vertex colors.
  A rigged model additionally has JOINTS_0/WEIGHTS_0 (at most 4 bones per vertex), a `rig` skin, bone nodes and one glTF
  animation per clip (30 fps linear keys).

## Pitfalls
- **Sink parts into each other.** When two solids merely touch face to face (body top at y=H, lid bottom at y=H) the distance
  stays ~0 at the interface: an invisible crack forms inside and a `groove`/`recess` leaks into that crack and splits the
  shape in two. Build parts sunk a few mm-cm into each other (e.g. the lid starts 3 cm inside the body).
- `mirror("x")` ignores the -x half of the shape: build the mirrored part entirely on +x.
- `Plane`/`Complement` are unbounded; don't pass them alone to `union` (the compiler raises an "unbounded" error).
- `intersect`/`union` don't take `m=`; give materials to the primitives or apply `.paint(m)` to the result.
- A soft `k` also blends the paint: in the blend zone the colors of the two parts mix.
- A loose part (a floating eye, a detached ear) shows purple on the sheet; a closed hollow shell also counts as two surfaces.
- Long `final` builds: on a large model, if the voxel budget is exceeded the voxel is enlarged automatically (a warning is
  written).

## Rig and animation
Putting a rig on an existing model takes three steps: **label the parts with bones**, **define the bones**, **write the
clips**. The shape does not change; a glTF skin + animations go into the GLB (LOD1-2 bound to the same rig), an
**animation** band is added below `sheet.png` (one row per clip, 6 frames across the clip, 3/4 left), and `viewer.html` gets
clip buttons, speed, Stop/Play and Bones. Full example: `examples/mimic_simple.py` (lid, body, 5-bone tongue, 3 clips).

### 1. Label: `part.bone(...)`
```python
body = union(box, tooth1, tooth2).bone("body")              # rigid part: entirely that bone
lid = lid.rotate(x=-15, center=hinge).bone("lid", soft=0.004)
tongue = tube(path, radii).bone("tongue_1", "tongue_2", "tongue_3", "tongue_4", "tongue_5")   # chain: weight spread along it
arm = Capsule(a, b, r).bone("arm_r", mirror=("_r", "_l")).mirror("x")      # the mirrored half goes to the _l bone
MODEL = Model(union(body, lid, tongue), ...)    # union the labelled parts afterwards
```
- Every surface vertex binds to the **nearest labelled part**; unlabelled additions (a later `plate`, `rivets`, a hinge)
  automatically go to the nearest part. At the seam between two parts, vertices whose distance difference is smaller than
  `soft` (default 1.2% of the height) are blended between the two bones.
- With a multi-bone label, if the bones form a parent-child chain the weight is spread along the chain (arc length), with a
  `transition` wide blend at each joint (default 0.6 x the shortest bone length); if not a chain, by distance to the bone
  segments.
- Nested labels work (teeth attached to the body going to another bone): the inner one wins. With no labels at all the
  weights come from distance to the bone segments (head -> tip) (crude; label instead).

### 2. Bones
```python
bones = [
    Bone("root", (0, 0, 0), weight=False),                  # ground control (hops/lunges); takes no vertices
    Bone("body", (0, 0, 0), tip=(0, 0.2, 0), parent="root"),
    Bone("lid", (0, 0.2, -0.15), parent="body"),            # head = a point on the hinge axis
    Bone("tongue_1", p[0], parent="body"), Bone("tongue_2", p[1], parent="tongue_1"), ...,
    Bone("tongue_5", p[4], tip=p[5], parent="tongue_4"),
]
p = curve_points(tongue_path, 6)          # take the bone points from the part's curve (same path as the tube)
bones += mirror_bones(bones, ("_r", "_l"))   # -x copies of arm/leg bones built on +x
MODEL = Model(shape, ..., bones=bones, animations=[idle, walk, bite])
```
`head` is the joint (pivot), `tip` is only used for weights and display (defaults to the `head` of its only child). At rest
every bone's axes are the world axes; use ASCII names (for game engines and three.js).

**Side naming:** `mirror_bones(bones, names=("_r", "_l"))` copies every bone whose name contains `names[0]`, negates its X and
replaces `names[0]` with `names[1]` (parents too); `part.bone(..., mirror=(a, b))` does the same for the mirrored half of a
part. You build these parts on **+X**, which is the character's own **left** (it faces +Z). If bone names should follow the
character's sides, build on +X with `_l` names and pass `("_l", "_r")` to both; with the defaults, a `_r` bone sits on the
character's left.

### 3. Clips: `Animation(name, duration, tracks, loop=True, fps=30)`
```python
idle = Animation("Idle", 2.4, {
    "lid": {"rotate": wave((-5, 0, 0), 2.4)},                         # procedural: sine
    "body": {"scale": lambda t: (1, 1 - 0.02 * math.sin(2 * math.pi * t / 2.4), 1)},
    **{f"tongue_{i}": {"rotate": wave((3 * i, 2 * i, 0), 2.4, phase=-0.08 * i)} for i in range(1, 6)},  # delayed wave
})
bite = Animation("Bite", 1.2, {
    "root": {"translate": [(0, (0, 0, 0)), (0.3, (0, 0, -0.03)), (0.45, (0, 0.05, 0.14), "ease_in"), (1.2, (0, 0, 0), "ease_in_out")]},
    "lid":  {"rotate":    [(0, (0, 0, 0)), (0.28, (12, 0, 0)), (0.45, (-55, 0, 0), "ease_out"),
                           (0.56, (14, 0, 0), "ease_in"), (1.2, (0, 0, 0), "ease_in_out")]},
}, loop=False)
```
- `tracks = {bone: {"rotate" | "translate" | "scale": track}}`; values are **relative to rest**: `rotate` in degrees (x, y, z)
  around the parent's axes, in `Shape.rotate` order (X first); `translate` is an offset in meters; `scale` a number or
  (sx, sy, sz).
- `track`: a key list `[(t, value), (t, value, easing), ...]` | `lambda t: value` | `wave(amplitude, period, phase=0, base=0)` |
  a constant. `easing` is the curve used to **arrive** at that key: `"smooth"` (default, Catmull-Rom), `"linear"`, `"step"`,
  `"ease_in"` (impact, slamming shut), `"ease_out"` (settling into place, peak), `"ease_in_out"` (slow start, slow arrival).
- In a looping clip the value at `t=0` and `t=duration` must match (pick a `wave` period that divides `duration`). Animate in
  place: a walk does not move the root forward, it hops (the game engine moves it).
- **A negative angle around +X** lifts a part that extends toward +Z (forward) **up** (the lid opens, the tongue rises); it
  swings a part that hangs down **forward**. Y axis: sway left/right, Z: tilt sideways.
- Every bone/channel animated in any clip is written into the other clips with its rest value (no pose leaks between clips).

### Checks
- `metrics.json` -> `rig`: `weighted_bones` and per clip `stretch_max` (ratio of the most stretched edge and its time
  `stretch_t`), `squash_max`. A skinned mesh does not tear; **what looks like a tear is stretching at a seam**: `stretch_max > 3`
  writes a warning. 1-2 is good; if it is large, two parts going to different bones are touching at the seam.
- Parts that must move separately (lid/body, jaw, wings) must be **a few mm apart at rest** and touch only at the joint
  (hinge, shoulder). Every place they touch (a plate band, a tooth tip, the edge the tongue rests on) stretches when it opens.
  The inner edge of the seam must not touch either: on a hinged lid tilt the top of the back wall a few degrees
  (`examples/mimic_simple.py`).
- In the animation band of `sheet.png` check whether a part passes through the body (tongue through the lid, lid through the
  body).
- The viewer works headless: `window.whittleAnim.frame("Bite", 0.45)` freezes a pose; `python -m whittle verify` tries the
  buttons.

## Not in this version
No blend shapes (morph targets), IK or root motion; walks are animated in place.
