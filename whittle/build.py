"""Build pipeline: model.py -> sparse marching cubes -> simplification + snapping back to the surface -> LOD chain
-> UV unwrap + baking -> GLB -> analysis (thin / loose parts) -> sheet.png + viewer.html + metrics.json."""
from __future__ import annotations

import json
import os
import math
import resource
import runpy
import sys
import time
import traceback
from pathlib import Path

import numpy as np

from . import mesh as meshm
from . import glb as glbm
from . import sampling as smp
from . import bake as bk
from . import sheet as sh
from .model import Model
from .shapes import Union, F, Shape, TEXTURE_MODE

QUALITY = {
    # n: voxels along the largest dimension, budget: maximum number of SDF samples
    "draft": dict(n=200, budget=60e6, lod=False, bake=False),
    "final": dict(n=448, budget=400e6, lod=True, bake=True),
}


def _memory_mb():
    """Peak resident memory in MB (ru_maxrss is bytes on macOS, KiB on Linux)."""
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(r / (1024 * 1024) if sys.platform == "darwin" else r / 1024, 1)


def load(path: Path) -> Model:
    sys.path.insert(0, str(path.parent))
    try:
        ns = runpy.run_path(str(path), run_name="__whittle_model__")
    finally:
        sys.path.pop(0)
    m = ns.get("MODEL")
    if m is None and callable(ns.get("model")):
        m = ns["model"]()
    if m is None:
        raise ValueError("model.py does not define MODEL = Model(...)")
    if isinstance(m, Shape):
        m = Model(m, name=path.stem)
    if not isinstance(m, Model):
        raise TypeError(f"MODEL must be a Model, got {type(m).__name__}")
    return m


def _srgb_linear(c):
    c = np.asarray(c, np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


class Compiler:
    """One build of one model file at one quality level; `run()` writes everything into `output`."""

    def __init__(self, model_path, output, quality="draft", log=print):
        self.path = Path(model_path).resolve()
        self.output = Path(output).resolve()
        self.quality = quality
        self.k = QUALITY[quality]
        self.log = log
        self.t0 = time.time()
        self.phases = {}
        self.metrics = {"name": self.path.stem, "quality": quality, "triangles": 0, "vertices": 0, "seconds": 0.0,
                      "errors": [], "warnings": []}

    def _time(self, name, t):
        self.phases[name] = round(time.time() - t, 2)
        self.log(f"  {name}: {self.phases[name]} s")

    # ------------------------------------------------------------------ main flow
    def run(self):
        self.output.mkdir(parents=True, exist_ok=True)
        for old in ("model.glb", "model_lod1.glb", "model_lod2.glb", "sheet.png", "extra.json"):
            p = self.output / old
            if p.exists():
                p.unlink()
        try:
            self._run()
            code = 0 if not self.metrics["errors"] else 1
        except Exception as e:  # noqa: BLE001
            tb = traceback.format_exc()
            sys.stderr.write(tb)
            self.metrics["errors"].append(f"{type(e).__name__}: {e}")
            self.metrics["trace"] = _short_trace(tb, self.path)
            code = 1
        self.metrics["seconds"] = round(time.time() - self.t0, 2)
        self.metrics["phases"] = self.phases
        self.metrics["memory_mb"] = _memory_mb()
        (self.output / "metrics.json").write_text(json.dumps(self.metrics, ensure_ascii=False, indent=1))
        return code

    def _run(self):
        # in draft, detail() shapes go into the mesh too (so the builder can see them); in final they only bake
        TEXTURE_MODE[0] = self.quality == "draft"
        t = time.time()
        M = load(self.path)
        self.M = M
        self.metrics["name"] = M.name
        self.metrics["toon"] = M.toon
        root = M.shape
        whole = Union([root] + M.thin) if M.thin else root
        self.whole = whole
        lo, hi = whole.bounds()
        length = hi - lo
        if not np.all(np.isfinite(length)) or length.max() > 50:
            raise ValueError("Shape bounds are unbounded or huge: bound Plane/Complement with intersect()")
        # the bounding box is conservative; measure the real extent with a coarse sample
        self._time("load", t)

        t = time.time()
        L0 = float(length.max())
        h0 = L0 / 90
        Vk, Fk = smp.extract_surface(root, h0)
        if len(Fk) == 0:
            raise ValueError("No surface found: the shape is empty (outside everywhere) or its bounds are wrong")
        lo, hi = Vk.min(0) - 2 * h0, Vk.max(0) + 2 * h0
        for s in M.thin:
            l2, h2 = s.bounds()
            lo, hi = np.minimum(lo, l2), np.maximum(hi, h2)
        L = float((hi - lo).max())
        self.L = L
        h = M.voxel if (M.voxel and self.quality == "final") else L / self.k["n"]
        # budget: estimate the sample count and grow the voxel if it would be exceeded
        B = 24
        for _ in range(6):
            brk, _nb = smp.bricks(root, h, B, lo - 3 * h, hi + 3 * h)
            sample = len(brk) * (B + 1) ** 3
            if sample <= self.k["budget"]:
                break
            new = h * (sample / self.k["budget"]) ** 0.5 * 1.05
            self.metrics["warnings"].append(f"voxel grown from {h*1000:.2f} to {new*1000:.2f} mm to stay within the sample budget")
            h = new
        self.h = h
        count = {}
        Vh, Fh = smp.extract_surface(root, h, B, lo, hi, counter=count)
        if len(Fh) == 0:
            raise ValueError("No surface found")
        if not np.all(np.isfinite(Vh)):
            raise ValueError("SDF produced NaN/inf")
        Vh, Fh = self._remove_crumbs(Vh, Fh, h)
        t2 = time.time()
        if os.environ.get("WHITTLE_SHARP", "1") != "0":
            Vh = meshm.sharpen(root, Vh, Fh, h)
        self.phases["sharpen"] = round(time.time() - t2, 2)
        parts = []
        hi_thin = M.thin_voxel or h / 3
        self.h_thin = hi_thin
        for i, s in enumerate(M.thin):
            Vi, Fi = smp.extract_surface(s, hi_thin, B, counter=count)
            if len(Fi):
                Vi = meshm.sharpen(s, Vi, Fi, hi_thin)
            if len(Fi) == 0:
                self.metrics["warnings"].append(f"thin[{i}] is empty or too thin to sample")
                continue
            parts.append((s, Vi, Fi))
        self.metrics["voxel_mm"] = round(h * 1000, 3)
        self.metrics["raw_triangles"] = int(len(Fh) + sum(len(p[2]) for p in parts))
        self.metrics["sample_count"] = int(count.get("sample", 0))
        self.metrics["size_m"] = [round(float(x), 4) for x in (Vh.max(0) - Vh.min(0))]
        self.vlo, self.vhi = Vh.min(0), Vh.max(0)
        self.metrics["primitive_count"] = int(whole.count())
        ymin = float(Vh[:, 1].min())
        if abs(ymin) > 0.03 * L:
            self.metrics["warnings"].append(f"model does not sit on the ground (lowest y = {ymin*100:.1f} cm; should be y=0)")
        self._time("sampling", t)

        # ---------------------------------------------------------- LOD chain
        ratios = M.lod if self.k["lod"] else (1.0,)
        area_main = float(meshm.face_normals(Vh, Fh)[1].sum())
        areas = [float(meshm.face_normals(p[1], p[2])[1].sum()) for p in parts]
        lods = []
        extra = None
        t = time.time()
        mid = self._intermediate_mesh(Vh, Fh, parts, area_main, areas)
        del Vh, Fh
        self._time("mid_mesh", t)
        for li, ratio in enumerate(ratios):
            t = time.time()
            target = max(200, int(M.triangles * ratio))
            V, Fc, label = self._simplify_merge(root, mid, parts, target)
            self._time(f"lod{li}_simplify", t)
            res = self._prepare_lod(li, V, Fc, label)
            res.update(self._deviation_record)
            lods.append(res)
            if li == 0:
                extra = res.pop("extra")
        self.metrics["triangles"] = int(lods[0]["triangles"])
        self.metrics["vertices"] = int(lods[0]["vertices"])
        self.metrics["lod"] = [{k: v for k, v in L_.items()
                              if k in ("file", "triangles", "vertices", "texture", "uv_fill", "deviation_mm", "simplify")}
                             for L_ in lods]

        # ---------------------------------------------------------- check sheet + viewer
        t = time.time()
        (self.output / "extra.json").write_text(json.dumps(extra, separators=(",", ":")))
        sh.copy_web(self.output)
        (self.output / "metrics.json").write_text(json.dumps(self.metrics, ensure_ascii=False, indent=1))
        compare = "model_lod2.glb" if len(lods) >= 3 else None
        anim = None
        if M.rig is not None and M.rig.animations:
            anim = [{"name": a.name, "duration": a.duration, "loop": a.loop} for a in M.rig.animations]
        console = sh.make_sheet(self.output, self.metrics, extra, compare, self._closeups(), anim)
        if console:
            self.metrics["warnings"].append("check sheet render console error: " + console[0][:200])
        self._time("sheet", t)

    # ------------------------------------------------------------------ helpers
    def _remove_crumbs(self, V, Fc, h):
        """The last sub-voxel millimetre of a sharp tip (tuft, ear, spike) leaves a one-cell crumb in marching
        cubes that would count as a 'loose part' and show purple on the sheet. Drop components smaller than 3 voxels
        that sit within 2.5 voxels of the main surface (a real loose part, e.g. a floating eye, is bigger)."""
        nb, et = meshm.components(Fc, len(V))
        if nb <= 1:
            return V, Fc
        fe = et[Fc[:, 0]]
        count = np.bincount(fe, minlength=nb)
        primary = int(np.argmax(count))
        small = [b for b in np.nonzero((count > 0) & (count < 24))[0] if b != primary]
        if not small:
            return V, Fc
        from scipy.spatial import cKDTree
        tree = cKDTree(V[np.unique(Fc[~np.isin(fe, small)])])
        drop = []
        for b in small:
            vb = V[np.unique(Fc[fe == b])]
            if np.ptp(vb, axis=0).max() > 3 * h:
                continue
            if tree.query(vb.mean(0))[0] > 2.5 * h:
                continue
            drop.append(b)
        if not drop:
            return V, Fc
        Fc = Fc[~np.isin(fe, drop)]
        used = np.unique(Fc)
        new = np.full(len(V), -1, np.int64)
        new[used] = np.arange(len(used))
        self.metrics["crumbs_removed"] = int(len(drop))
        return V[used], new[Fc]

    def _skin(self):
        """Skeleton + animation data for glb.write (identical for every LOD; computed once)."""
        if getattr(self, "_skin_v", None) is None:
            I = self.M.rig
            self._skin_v = {"names": [k.name for k in I.bones], "parent": I.parent.tolist(), "local": I.local,
                            "head": I.head, "animations": I.gltf_animations()}
        return self._skin_v

    def _measure_rig(self, V, Fc, J, W):
        """Seam stretch of every clip on LOD0; written to metrics.json as 'rig'."""
        I = self.M.rig
        g = I.stretch(V, Fc, J, W)
        weighted = sorted({I.bones[j].name for j in np.unique(J[W > 0])})
        empty = [k.name for k in I.bones if k.weight and k.name not in weighted]
        self.metrics["rig"] = {"bone": len(I.bones), "weighted_bones": weighted, "animations": g}
        if empty:
            self.metrics["warnings"].append(f"bone(s) {empty} drive no vertices (label a part with .bone(...) "
                                            "or declare Bone(..., weight=False))")
        for a in g:
            if a["stretch_max"] > 3.0:
                self.metrics["warnings"].append(
                    f"animation {a['name']}: a seam stretches {a['stretch_max']:.1f}x at t={a['stretch_t']} s "
                    "(the mesh will look torn: separate the parts or widen the seam with soft=...)")

    def _closeups(self):
        """Closeup band views: the model's own, or three automatic ones derived from the bounding box."""
        if self.M.closeups:
            return self.M.closeups
        lo, hi = np.asarray(self.vlo, float), np.asarray(self.vhi, float)
        s = hi - lo
        c = (lo + hi) / 2
        D = float(s.max())

        def g(fy, fz, r, az, el=12.0):
            return {"center": [float(c[0]), float(lo[1] + fy * s[1]), float(c[2] + fz * s[2])],
                    "radius": r * D, "azimuth": az, "height": el}
        return [g(0.72, 0.15, 0.3, -35), g(0.42, 0.1, 0.32, 40), g(0.36, -0.1, 0.34, 150)]

    def _intermediate_mesh(self, Vh, Fh, parts, area_main, areas):
        """Simplify the raw marching-cubes meshes once to an intermediate mesh (4x the LOD0 target); every LOD is
        derived from it (chained simplification stays noticeably more faithful at low LODs than going direct)."""
        tot = area_main + sum(areas)
        self._shares = [float(np.clip(2.5 * a / tot, 0.03, 0.35)) for a in areas]
        mid_target = self.M.triangles * 4
        b = {}
        primary = meshm.simplify(Vh, Fh, int(mid_target * (1 - sum(self._shares))), self.h, info=b)
        self.metrics["mid_deviation_mm"] = round(b["deviation"][1] * 1000, 2)
        thins = [meshm.simplify(Vi, Fi, max(240, int(mid_target * p)), self.h_thin)
                   for (_, Vi, Fi), p in zip(parts, self._shares)]
        return primary, thins

    def _simplify_merge(self, root, mid, parts, target):
        """Simplify the main surface and each thin part separately, snap each to its own SDF, then merge."""
        (Va, Fa), thins = mid
        primary_target = int(target * (1 - sum(self._shares)))
        Vs, Fs, et = [], [], []
        b = {}
        V, Fc = meshm.simplify(Va, Fa, primary_target, info=b)
        # two-way deviation of the main surface from the intermediate mesh (p99, max; mm): LOD silhouette damage as a number
        self._deviation_record = {"deviation_mm": [round(x * 1000, 2) for x in b["deviation"]], "simplify": b["path"]}
        # the warning looks at p99: losing one small detail (a handle, a rivet) at a low LOD is normal;
        # more than 1% of the surface moving by 1% of the model size is silhouette damage
        if b["deviation"][0] > 0.01 * self.L:
            self.metrics["warnings"].append(
                f"LOD (target {target} triangles) surface drifted: p99 deviation {b['deviation'][0]*1000:.1f} mm "
                f"({b['deviation'][0]/self.L*100:.1f}% of model size)")
        V = smp.snap_to_surface(root, V, self.h).astype(np.float64)
        Vs.append(V); Fs.append(Fc); et.append(np.zeros(len(V), np.int64))
        n = len(V)
        for i, ((s, _, _), (Vi, Fi), frac) in enumerate(zip(parts, thins, self._shares)):
            v, f = meshm.simplify(Vi, Fi, max(60, int(target * frac)))
            v = smp.snap_to_surface(s, v, self.h_thin).astype(np.float64)
            Vs.append(v); Fs.append(f + n); et.append(np.full(len(v), i + 1))
            n += len(v)
        return np.concatenate(Vs), np.concatenate(Fs), np.concatenate(et)

    def _analyze(self, V, Fc, label):
        """On the merged LOD0: per-vertex flag 0 normal, 1 thin, 2 loose."""
        _, N = smp.distance_grad(self.M.shape, V.astype(F), 32 * self.h, 4 * self.h, self.h * 0.25)
        N = np.where(np.isfinite(N), N, meshm.vertex_normals(V, Fc)).astype(np.float64)
        flags = np.zeros(len(V), np.int8)
        threshold = self.M.thin_warn or 0.012 * self.L
        self.metrics["thin_threshold_mm"] = round(threshold * 1000, 1)
        primary = label == 0
        th = meshm.thickness(self.M.shape, V[primary], N[primary], threshold, self.h)
        thin = np.zeros(len(V), bool)
        thin[np.nonzero(primary)[0][th < threshold * 0.999]] = True
        flags[thin] = 1
        # loose parts: every component of the main surface except the largest
        fm = primary[Fc[:, 0]]
        nb, et = meshm.components(Fc[fm], len(V))
        verts = np.unique(Fc[fm])
        area = meshm.face_normals(V, Fc[fm])[1]
        part_area = np.bincount(et[Fc[fm][:, 0]], weights=area, minlength=nb)
        real = [b for b in np.unique(et[verts])]
        loose_n = 0
        if len(real) > 1:
            largest = int(np.argmax(part_area))
            for b in real:
                if b == largest:
                    continue
                loose_n += 1
                flags[(et == b) & primary] = 2
        # does each thin part touch the body?
        empty_thin = []
        for i, s in enumerate(self.M.thin):
            m = label == i + 1
            if not m.any():
                continue
            d = smp.distance(self.M.shape, V[m].astype(F), 32 * self.h, 4 * self.h)
            if d.min() > 1.5 * self.h:
                empty_thin.append(i)
                flags[m] = 2
        area_t = meshm.face_normals(V, Fc)[1]
        thin_pct = float(area_t[thin[Fc].all(1)].sum() / max(area_t.sum(), 1e-12) * 100)
        self.metrics["part_count"] = int(len(real))
        self.metrics["loose_parts"] = int(loose_n)
        self.metrics["thin_area_pct"] = round(thin_pct, 2)
        if loose_n:
            self.metrics["warnings"].append(f"{loose_n} loose part(s) (not touching the main body; purple on the sheet). A closed hollow shell counts too.")
        if empty_thin:
            self.metrics["warnings"].append(f"thin part(s) {empty_thin} do not touch the main body (purple)")
        if thin_pct > 0.5:
            self.metrics["warnings"].append(f"{thin_pct:.1f}% of the surface is thinner than {threshold*1000:.1f} mm (orange)")
        return flags

    def _prepare_lod(self, li, V, Fc, label):
        M = self.M
        root = self.whole
        h = self.h
        file = "model.glb" if li == 0 else f"model_lod{li}.glb"
        res = {"file": file}
        flags = self._analyze(V, Fc, label) if li == 0 else None
        skin = J = W = None
        if M.rig is not None:
            t = time.time()
            J, W = M.rig.weights([M.shape] + M.thin, V, self.L)
            skin = self._skin()
            if li == 0:
                self._measure_rig(V, Fc, J, W)
            self._time(f"lod{li}_weights", t)
        outline = None
        if M.toon:
            Nw = meshm.vertex_normals(V, Fc)
            w = M.outline or 0.004 * self.L
            outline = {"V": V + Nw * w, "F": Fc[:, ::-1].copy(), "color": [*_srgb_linear(M.outline_color).tolist(), 1.0]}
            if J is not None:
                outline.update(J=J, W=W)
        t = time.time()
        _, gface = smp.distance_grad(root, V[Fc].mean(1).astype(F), 32 * h, 4 * h, h * 0.25)
        V2, F2, N2, source = meshm.split_hard_edges(V, Fc, M.hard_angle, gface.astype(np.float64))
        # repair vertex normals spoiled by a few flipped triangles using the SDF gradient
        _, g = smp.distance_grad(root, V2.astype(F), 32 * h, 4 * h, h * 0.25)
        inv = (np.einsum("ij,ij->i", N2, g) < -0.2) & (label[source] == 0)
        N2[inv] = g[inv]
        primary_inv = inv[label[source] == 0]
        if primary_inv.mean() > 0.02:
            self.metrics["warnings"].append(f"LOD{li}: {primary_inv.mean()*100:.1f}% of vertex normals pointed against the SDF (fixed)")
        extras = {"toon": M.toon, "whittle": 1, "quality": self.quality}
        if M.tone is not None:
            extras["tone"] = True   # shading is already in the albedo: the viewer must not multiply vertex AO again
        if skin is not None:
            extras["rig"] = {"bones": skin["names"],
                                 "animations": [{"name": a["name"], "duration": a["duration"], "loop": a["loop"]}
                                                  for a in skin["animations"]]}
        if not self.k["bake"]:
            # draft: vertex colour + vertex AO
            Pp, g, Mz, ao = bk.sample_surface(root, V2, N2, h, self.L)
            if M.tone is not None:
                from .surface import curvature
                e, _ = M.tone.scales(self.L)
                curv = curvature(lambda X: smp.distance(root, X, 32 * h, 4 * e), Pp, g, e)
                hd = smp.distance(M.tone.exclude, Pp, 32 * h, 4 * h) if M.tone.exclude is not None else None
                Mz[:, :3] = M.tone.apply(Mz[:, :3], Pp, g, ao, curv, self.L, hd)
            color = np.concatenate([_srgb_linear(Mz[:, :3]), np.ones((len(V2), 1))], 1)
            mesh = {"V": V2, "F": F2, "N": N2, "color": color}
            if J is not None:
                mesh.update(J=J[source], W=W[source])
            glbm.write(self.output / file, mesh, None, outline, extras, skin)
            res.update(triangles=len(F2), vertices=len(V2))
            res["extra"] = {"flags": flags[source].tolist() if flags is not None else None,
                           "ao": np.round(ao, 3).tolist()}
            self._time(f"lod{li}_color", t)
            return res
        R = max(256, M.texture >> li)
        weight = None
        if M.texture_weight:
            weight = np.ones(len(V2))
            for region, factor in M.texture_weight:
                d = smp.distance(region, V2.astype(F), 32 * h, 2 * h)
                weight[d < 0] = float(factor)
        vmap, F3, UV, fill_ratio = bk.unwrap_uv(V2, F2, N2, R, weight)
        V3, N3 = V2[vmap], N2[vmap]
        self._time(f"lod{li}_uv", t)
        t = time.time()
        T4 = meshm.tangents(V3, N3, UV, F3)
        TEXTURE_MODE[0] = True
        try:
            color, nrm, orm, _ = bk.bake(root, V3, N3, T4, UV, F3, R, h, self.L, M.tone)
        finally:
            TEXTURE_MODE[0] = self.quality == "draft"
        self._time(f"lod{li}_bake", t)
        t = time.time()
        mesh = {"V": V3, "F": F3, "N": N3, "T4": T4, "UV": UV}
        if J is not None:
            mesh.update(J=J[source[vmap]], W=W[source[vmap]])
        glbm.write(self.output / file, mesh, {"color": color, "normal": nrm, "orm": orm}, outline, extras, skin)
        self._time(f"lod{li}_glb", t)
        res.update(triangles=len(F3), vertices=len(V3), texture=R, uv_fill=round(fill_ratio, 3))
        if li == 0:
            res["extra"] = {"flags": flags[source[vmap]].tolist(), "ao": None}
        return res


def _short_trace(tb, path):
    """The part of a traceback that helps the model author: model.py frames (file:line + code) and the last line."""
    rows = tb.strip().splitlines()
    out = []
    for i, s in enumerate(rows):
        if str(path) in s and s.strip().startswith("File"):
            out.append(s.strip().replace(f'File "{path}"', "model.py"))
            if i + 1 < len(rows) and not rows[i + 1].strip().startswith("File"):
                out.append("    " + rows[i + 1].strip())
    out.append(rows[-1].strip())
    return out


def build(model_path, output, quality="draft", log=print):
    """Build one model file into `output`; returns the exit code (0 ok, 1 errors in metrics.json)."""
    return Compiler(model_path, output, quality, log).run()
