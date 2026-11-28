"""Model definition: the single object the compiler reads."""
from __future__ import annotations

import numpy as np

from .shapes import Shape, Material


class Model:
    """Defined at the end of model.py as `MODEL = Model(...)`.

    shape          : main SDF shape (required)
    name           : file / sheet title
    thin           : list of thin parts sampled on their own finer grid (whiskers, hair strands, antennae)
    thin_voxel     : voxel size of the thin parts (m); None -> 1/3 of the main voxel
    triangles      : LOD0 triangle target
    lod            : LOD ratios relative to LOD0, e.g. (1, 0.35, 0.12)
    texture        : LOD0 texture resolution (LOD1 half, LOD2 quarter)
    toon           : True -> toon shading + outline in viewer/sheet; an outline shell is added to the GLB
    outline        : toon outline thickness (m); None -> 0.4% of the model height
    hard_angle     : normals are split along edges sharper than this angle (degrees)
    voxel          : main voxel size at 'final' quality (m); None -> automatic (largest dimension / 448)
    thin_warn      : spots thinner than this are marked orange on the sheet (m); None -> 1.2% of the height
    texture_weight : [(region_shape, factor), ...] more texels for a region (e.g. 2.0 for the face)
    tone           : Tone(...) or True -> painted tone baked into albedo (cavity shadow, tip light, brush); None off
    closeups       : closeup band of the check sheet: [(center, radius, azimuth[, elevation]), ...] up to 3;
                     None -> automatic (top-front, middle, bottom-back)
    bones          : [Bone(...), ...] skeleton; when given the GLB gets a glTF skin (all LODs share it)
    animations     : [Animation(...), ...] clips defined in code (requires bones)
    """

    def __init__(self, shape, name="model", thin=None, thin_voxel=None, triangles=20000, lod=(1.0, 0.35, 0.12),
                 texture=2048, toon=False, outline=None, outline_color="#1a1414", hard_angle=50.0, voxel=None,
                 thin_warn=None, texture_weight=None, tone=None, closeups=None, bones=None, animations=None):
        if not isinstance(shape, Shape):
            raise TypeError(f"Model: shape must be a Shape, got {type(shape).__name__}")
        self.shape = shape
        self.name = str(name)
        self.thin = list(thin or [])
        for s in self.thin:
            if not isinstance(s, Shape):
                raise TypeError("Model: the thin list contains an item that is not a Shape")
        self.thin_voxel = thin_voxel
        self.triangles = int(triangles)
        if self.triangles < 200:
            raise ValueError("Model: triangles must be at least 200")
        self.lod = tuple(float(x) for x in lod)
        self.texture = int(texture)
        if self.texture not in (256, 512, 1024, 2048, 4096):
            raise ValueError("Model: texture must be 256/512/1024/2048/4096")
        self.toon = bool(toon)
        self.outline = outline
        self.outline_color = Material(outline_color).color
        self.hard_angle = float(hard_angle)
        self.voxel = voxel
        self.thin_warn = thin_warn
        self.texture_weight = list(texture_weight or [])
        from .surface import Tone
        if tone is True:
            tone = Tone()
        if tone is not None and tone is not False and not isinstance(tone, Tone):
            raise TypeError("Model: tone must be a Tone(...) or True")
        self.tone = tone or None
        self.closeups = None
        if closeups is not None:
            views = []
            for e in list(closeups)[:3]:
                e = list(e)
                if len(e) not in (3, 4):
                    raise ValueError("Model: a closeups item must be (center, radius, azimuth[, elevation])")
                views.append({"center": [float(v) for v in e[0]], "radius": float(e[1]), "azimuth": float(e[2]),
                          "height": float(e[3]) if len(e) == 4 else 12.0})
            self.closeups = views
        self.rig = None
        if animations and not bones:
            raise ValueError("Model: animations need bones=[Bone(...), ...]")
        if bones:
            from .rig import Rig
            self.rig = Rig(bones, animations or ())
