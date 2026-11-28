"""Hand-rolled GLB writer (glTF 2.0): position, normal, tangent, UV, vertex colour, embedded PNG textures,
toon outline shell, skin and animations."""
from __future__ import annotations

import io
import json
import struct

import numpy as np
from PIL import Image


def png(A):
    b = io.BytesIO()
    Image.fromarray(A).save(b, "PNG", compress_level=6)
    return b.getvalue()


class _Writer:
    def __init__(self):
        self.bin = bytearray()
        self.views, self.acc, self.images, self.textures = [], [], [], []
        self.materials, self.meshes, self.nodes = [], [], []
        self.skins, self.animations, self.scene = [], [], None

    def view(self, data, target=None):
        while len(self.bin) % 4:
            self.bin.append(0)
        off = len(self.bin)
        self.bin.extend(data)
        v = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        if target:
            v["target"] = target
        self.views.append(v)
        return len(self.views) - 1

    def accessor(self, arr, typ, ctype, target, minmax=False, normalized=False):
        vi = self.view(np.ascontiguousarray(arr).tobytes(), target)
        a = {"bufferView": vi, "componentType": ctype, "count": int(len(arr)), "type": typ}
        if minmax:
            a["min"] = [float(x) for x in arr.min(0)]
            a["max"] = [float(x) for x in arr.max(0)]
        if normalized:
            a["normalized"] = True
        self.acc.append(a)
        return len(self.acc) - 1

    def texture(self, png_bytes):
        vi = self.view(png_bytes)
        self.images.append({"bufferView": vi, "mimeType": "image/png"})
        self.textures.append({"source": len(self.images) - 1, "sampler": 0})
        return len(self.textures) - 1

    def mesh(self, name, V, Fc, N=None, T4=None, UV=None, color=None, material=0, J=None, W=None):
        at = {"POSITION": self.accessor(V.astype(np.float32), "VEC3", 5126, 34962, True)}
        if N is not None:
            at["NORMAL"] = self.accessor(N.astype(np.float32), "VEC3", 5126, 34962)
        if T4 is not None:
            at["TANGENT"] = self.accessor(T4.astype(np.float32), "VEC4", 5126, 34962)
        if UV is not None:
            at["TEXCOORD_0"] = self.accessor(UV.astype(np.float32), "VEC2", 5126, 34962)
        if color is not None:
            at["COLOR_0"] = self.accessor((np.clip(color, 0, 1) * 65535 + 0.5).astype(np.uint16), "VEC4", 5123, 34962,
                                          normalized=True)
        if J is not None:
            if int(J.max(initial=0)) < 256:
                at["JOINTS_0"] = self.accessor(J.astype(np.uint8), "VEC4", 5121, 34962)
            else:
                at["JOINTS_0"] = self.accessor(J.astype(np.uint16), "VEC4", 5123, 34962)
            at["WEIGHTS_0"] = self.accessor(W.astype(np.float32), "VEC4", 5126, 34962)
        ind = self.accessor(Fc.astype(np.uint32).reshape(-1), "SCALAR", 5125, 34963)
        self.meshes.append({"name": name, "primitives": [{"attributes": at, "indices": ind, "material": material}]})
        self.nodes.append({"name": name, "mesh": len(self.meshes) - 1})

    def write(self, path, extras=None, unlit=False):
        js = {
            "asset": {"version": "2.0", "generator": "whittle"},
            "scene": 0,
            "scenes": [{"nodes": self.scene if self.scene is not None else list(range(len(self.nodes)))}],
            "nodes": self.nodes,
            "meshes": self.meshes,
            "materials": self.materials,
            "accessors": self.acc,
            "bufferViews": self.views,
            "buffers": [{"byteLength": 0}],
        }
        if self.skins:
            js["skins"] = self.skins
        if self.animations:
            js["animations"] = self.animations
        if self.images:
            js["images"] = self.images
            js["textures"] = self.textures
            js["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}]
        if unlit:
            js["extensionsUsed"] = ["KHR_materials_unlit"]
        if extras:
            js["extras"] = extras
        while len(self.bin) % 4:
            self.bin.append(0)
        js["buffers"][0]["byteLength"] = len(self.bin)
        jb = json.dumps(js, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        while len(jb) % 4:
            jb += b" "
        total = 12 + 8 + len(jb) + 8 + len(self.bin)
        with open(path, "wb") as f:
            f.write(struct.pack("<III", 0x46546C67, 2, total))
            f.write(struct.pack("<II", len(jb), 0x4E4F534A))
            f.write(jb)
            f.write(struct.pack("<II", len(self.bin), 0x004E4942))
            f.write(self.bin)

    def rig(self, skin, nodes):
        """skin: dict(names, parent (n,), local (n,3), head (n,3), animations). nodes: indices of the mesh nodes
        to bind to the skin. Joint nodes are appended at the end; the root joints go into the scene."""
        n0 = len(self.nodes)
        names, par = skin["names"], skin["parent"]
        for i, name in enumerate(names):
            d = {"name": name, "translation": [float(x) for x in skin["local"][i]]}
            c = [n0 + j for j in range(len(names)) if par[j] == i]
            if c:
                d["children"] = c
            self.nodes.append(d)
        ib = np.tile(np.eye(4, dtype=np.float32), (len(names), 1, 1))
        ib[:, :3, 3] = -np.asarray(skin["head"], np.float32)
        ib = np.ascontiguousarray(ib.transpose(0, 2, 1)).reshape(-1, 16)   # glTF is column-major
        roots = [n0 + i for i in range(len(names)) if par[i] < 0]
        self.skins.append({"name": "rig", "inverseBindMatrices": self.accessor(ib, "MAT4", 5126, None),
                           "joints": [n0 + i for i in range(len(names))], "skeleton": roots[0]})
        for d in nodes:
            self.nodes[d]["skin"] = 0
        self.scene = list(range(n0)) + roots
        for a in skin.get("animations", []):
            zt = self.accessor(np.asarray(a["time"], np.float32).reshape(-1, 1), "SCALAR", 5126, None, True)
            channels, samplers = [], []
            for (i, path, v) in a["channels"]:
                typ = "VEC4" if path == "rotation" else "VEC3"
                out_acc = self.accessor(np.asarray(v, np.float32), typ, 5126, None)
                samplers.append({"input": zt, "output": out_acc, "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1, "target": {"node": n0 + i, "path": path}})
            self.animations.append({"name": a["name"], "channels": channels, "samplers": samplers,
                                    "extras": {"duration": a["duration"], "loop": a["loop"]}})


def write(path, mesh, textures=None, outline=None, extras=None, skin=None):
    """mesh: dict(V, F, N, T4?, UV?, color?, J?, W?). textures: dict(color, normal, orm) uint8 arrays.
    outline: dict(V, F, J?, W?) inverted shell (toon outline) or None. skin: rig + animations (glTF skin)."""
    w = _Writer()
    m = {"name": "whittle", "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1], "metallicFactor": 1.0,
                                                    "roughnessFactor": 1.0}, "doubleSided": False}
    if textures:
        m["pbrMetallicRoughness"]["baseColorTexture"] = {"index": w.texture(png(textures["color"]))}
        orm = w.texture(png(textures["orm"]))
        m["pbrMetallicRoughness"]["metallicRoughnessTexture"] = {"index": orm}
        m["occlusionTexture"] = {"index": orm}
        m["normalTexture"] = {"index": w.texture(png(textures["normal"]))}
    else:
        m["pbrMetallicRoughness"]["metallicFactor"] = 0.0
        m["pbrMetallicRoughness"]["roughnessFactor"] = 0.7
    w.materials.append(m)
    w.mesh("model", mesh["V"], mesh["F"], mesh.get("N"), mesh.get("T4"), mesh.get("UV"), mesh.get("color"), 0, mesh.get("J"), mesh.get("W"))
    unlit = False
    if outline is not None:
        w.materials.append({"name": "outline", "pbrMetallicRoughness": {"baseColorFactor": outline.get("color", [0.05, 0.04, 0.04, 1]),
                                                                       "metallicFactor": 0, "roughnessFactor": 1},
                            "extensions": {"KHR_materials_unlit": {}}})
        w.mesh("outline", outline["V"], outline["F"], None, None, None, None, 1, outline.get("J"), outline.get("W"))
        unlit = True
    if skin is not None:
        w.rig(skin, list(range(len(w.nodes))))
    w.write(path, extras, unlit)
