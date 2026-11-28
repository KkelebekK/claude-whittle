"""Publish a build as a standalone web page: the interactive viewer (LOD0-2, Painted/Clay/Wire/Silhouette,
turntable, animation clips) with a title card, laid out for desktop and phone.

    python -m whittle publish <build_output_dir> <dest_dir> [--title T] [--subtitle S] [--target static|artifact]
        [--weapon <weapon_build_dir> --bone NAME --direction x,y,z [--face x,y,z] [--offset m] [--spin deg]]

Targets
  static    (default) <dest>/index.html + model*.glb + metrics.json/extra.json + the vendored three.js files in
            <dest>/three/. Works offline; serve the folder with any static file server
            (e.g. `python -m http.server -d <dest>`) or upload it to any static host.
  artifact  A page for claude.ai Artifacts: the host does not serve .glb files, so every GLB is written as base64
            text (<name>.glb.b64.txt) and decoded in the page; three.js r160 comes from jsDelivr. Publish
            <dest>/index.html as the page and the other files in <dest> as its supporting files. The host wraps
            the page in its own document skeleton, so index.html starts with a bare <meta charset>.

Weapon attachment (--weapon): a separately built weapon (its model.glb) is parented to the bone named --bone on
every LOD, like a BoneAttachment3D in Godot, so it stays in the hand whatever the clip does. Weapon convention:
origin at the grip, blade along +Y, flat face normal along +/-Z, cutting edge towards -X (curve towards +X).
whittle bones have identity rest rotations (rig.py), so the bone's local frame is the character's model frame and
the attachment transform is given in that frame:
  --direction  the weapon's +Y (blade direction) in the character's rest frame, e.g. the blade direction used in
               the character's model.py
  --face       the weapon's +Z (flat face normal); default normalize(direction x +Y)
  --offset     distance of the weapon origin from the bone head along --direction, metres (negative: towards
               the pommel)
  --spin       extra rotation about the blade axis (+Y), degrees (to turn the edge another way)
Negative values must be written with '=' (--direction=-0.44,0.9,0.1, --spin=-80) or argparse takes them for flags.
"""
import argparse
import base64
import html
import json
import math
import re
import shutil
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
VENDOR = Path(__file__).resolve().parent / "vendor"
CDN = "https://cdn.jsdelivr.net/npm/three@0.160.0/"
GLBS = ["model.glb", "model_lod1.glb", "model_lod2.glb"]


def _vec(a):
    v = [float(x) for x in (a.split(",") if isinstance(a, str) else a)]
    if len(v) != 3:
        raise ValueError(f"expected 3 components: {a}")
    L = math.sqrt(sum(x * x for x in v))
    if L <= 1e-9:
        raise ValueError(f"zero vector: {a}")
    return [x / L for x in v]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def weapon_transform(direction, face=None, offset=0.0, spin=0.0):
    """The weapon's transform in the bone's local frame: (position [x,y,z], rotation quaternion [x,y,z,w]).
    Columns: weapon +X -> direction x face, +Y -> direction, +Z -> face (its part orthogonal to direction);
    then a rotation of `spin` degrees about +Y."""
    Y = _vec(direction)
    Z = _vec(face) if face is not None else None
    if Z is None:
        Z = _cross(Y, [0.0, 1.0, 0.0])
        if math.sqrt(sum(x * x for x in Z)) < 1e-6:
            Z = [0.0, 0.0, 1.0]
    d = sum(a * b for a, b in zip(Z, Y))
    Z = _vec([z - d * y for z, y in zip(Z, Y)])
    X = _cross(Y, Z)
    c, sn = math.cos(math.radians(spin)), math.sin(math.radians(spin))
    # right-handed rotation about Y: Z -> Z cos + X sin, X -> X cos - Z sin
    X, Z = [x * c - z * sn for x, z in zip(X, Z)], [z * c + x * sn for x, z in zip(X, Z)]
    m = [[X[i], Y[i], Z[i]] for i in range(3)]
    trace = m[0][0] + m[1][1] + m[2][2]
    if trace > 0:
        k = 0.5 / math.sqrt(trace + 1.0)
        q = [(m[2][1] - m[1][2]) * k, (m[0][2] - m[2][0]) * k, (m[1][0] - m[0][1]) * k, 0.25 / k]
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        k = 2.0 * math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2])
        q = [0.25 * k, (m[0][1] + m[1][0]) / k, (m[0][2] + m[2][0]) / k, (m[2][1] - m[1][2]) / k]
    elif m[1][1] > m[2][2]:
        k = 2.0 * math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2])
        q = [(m[0][1] + m[1][0]) / k, 0.25 * k, (m[1][2] + m[2][1]) / k, (m[0][2] - m[2][0]) / k]
    else:
        k = 2.0 * math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1])
        q = [(m[0][2] + m[2][0]) / k, (m[1][2] + m[2][1]) / k, 0.25 * k, (m[1][0] - m[0][1]) / k]
    return [round(offset * y, 6) for y in Y], [round(x, 6) for x in q]


def _replace_once(text, old, new, what):
    if text.count(old) != 1:
        raise RuntimeError(f"publish: could not find the {what} line in the viewer source")
    return text.replace(old, new)


def _add_weapon(script, weapon):
    """Add weapon loading, bone attachment and mode syncing to the viewer script (only with --weapon)."""
    setting = json.dumps(weapon, ensure_ascii=False)
    old = "try { const q = await fetch('extra.json'); if (q.ok) extra = await q.json(); } catch (e) {}\n"
    script = _replace_once(script, old, old +
        "// separate weapon model, parented to a character bone (like BoneAttachment3D); re-attached on every LOD\n"
        f"const WEAPON = {setting};\n"
        "const weaponGroup = setupModes(await loadGlb('weapon.glb'), null);\n"
        "const weapon = new THREE.Group(); weapon.name = 'weapon';\n"
        "weapon.position.fromArray(WEAPON.position); weapon.quaternion.fromArray(WEAPON.rotation); weapon.add(weaponGroup);\n",
        "extra.json")
    old = "  if (group) group.userData.mode(k);\n"
    script = _replace_once(script, old, old + "  weaponGroup.userData.mode(k);\n", "pickMode")
    old = "  s.scene.add(group);\n"
    script = _replace_once(script, old, old +
        "  const weaponBone = y.root.getObjectByName(WEAPON.bone);\n"
        "  if (!weaponBone) throw new Error(`no bone named ${WEAPON.bone} for the weapon`);\n"
        "  weaponBone.add(weapon);\n", "scene.add")
    old = "  const box = new THREE.Box3().setFromObject(group.userData.modes.silhouette[0]);\n"
    script = _replace_once(script, old, old +
        "  group.updateMatrixWorld(true); box.expandByObject(weaponGroup.userData.modes.silhouette[0]);\n",
        "bounding box")
    return script


def _copy_tree(src, dst):
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def publish(output, dest, title=None, subtitle="", target="static", weapon=None):
    """Write the page and its files into `dest`; returns the path of index.html."""
    output, dest = Path(output), Path(dest)
    if not (output / "model.glb").exists():
        raise FileNotFoundError(f"no model.glb in {output} (build it first)")
    if target not in ("static", "artifact"):
        raise ValueError(f"unknown target {target!r} (static or artifact)")
    dest.mkdir(parents=True, exist_ok=True)
    metrics = {}
    if (output / "metrics.json").exists():
        metrics = json.loads((output / "metrics.json").read_text(encoding="utf-8"))
    title = title or metrics.get("name") or "model"

    files = [(output / n, n) for n in GLBS if (output / n).exists()]
    if weapon is not None:
        glb = Path(weapon["folder"]) / "model.glb"
        if not glb.exists():
            raise FileNotFoundError(f"no weapon model: {glb}")
        files.append((glb, "weapon.glb"))
    for src, name in files:
        if target == "artifact":
            (dest / (name + ".b64.txt")).write_text(base64.b64encode(src.read_bytes()).decode("ascii"))
        else:
            shutil.copyfile(src, dest / name)
    for name in ["metrics.json", "extra.json"]:
        if (output / name).exists():
            shutil.copyfile(output / name, dest / name)
    if target == "static":
        _copy_tree(VENDOR, dest / "three")
        importmap = {"imports": {"three": "./three/three.module.min.js", "three/addons/": "./three/jsm/"}}
    else:
        importmap = {"imports": {"three": f"{CDN}build/three.module.min.js", "three/addons/": f"{CDN}examples/jsm/"}}

    scene = (WEB / "scene.js").read_text(encoding="utf-8")
    scene = scene.replace("import * as THREE from 'three';\n", "")
    scene = scene.replace("from './jsm/", "from 'three/addons/")
    scene = re.sub(r"^export \{ THREE \};\n", "", scene, flags=re.M)
    scene = re.sub(r"^export ", "", scene, flags=re.M)
    if target == "artifact":
        scene = _replace_once(scene, "const g = await new GLTFLoader().loadAsync(url);",
            "const b64 = await (await fetch(url + '.b64.txt')).text(); "
            "const raw = Uint8Array.from(atob(b64.trim()), ch => ch.charCodeAt(0)); "
            "const g = await new GLTFLoader().parseAsync(raw.buffer, '');", "loadGlb")
    imports = "\n".join(l for l in scene.splitlines() if l.startswith("import "))
    scene_body = "\n".join(l for l in scene.splitlines() if not l.startswith("import "))

    viewer = (WEB / "viewer.html").read_text(encoding="utf-8")
    css = re.search(r"<style>(.*?)</style>", viewer, re.S).group(1)
    body = re.search(r"<body>(.*?)<script type=\"module\">", viewer, re.S).group(1)
    script = re.search(r"<script type=\"module\">(.*?)</script>", viewer, re.S).group(1)
    script = _replace_once(script, "import { THREE, loadGlb, setupModes, setupScene, frame } from './_web/scene.js';\n",
                           "", "scene.js import")
    script = script.replace("from './_web/jsm/", "from 'three/addons/")

    # page layout: full-window canvas, controls stacked in one column (no overlap on phones), safe-area insets
    css = css.replace("#c{display:block;width:100vw;height:100vh}", "#c{display:block;width:100%;height:100%}")
    css = css.replace("html,body{margin:0;height:100%;", "html,body{margin:0;height:100%;color-scheme:light;")
    css = re.sub(r"#top\{[^}]*\}", "#top{display:flex;flex-wrap:wrap;gap:6px}", css)
    css = re.sub(r"#animbar\{[^}]*\}", "#animbar{display:flex;flex-wrap:wrap;gap:6px}", css)
    css = re.sub(r"#info\{[^}]*\}",
                 "#info{position:fixed;left:max(12px,env(safe-area-inset-left,0px));bottom:calc(12px + env(safe-area-inset-bottom,0px));"
                 "background:var(--panel);border-radius:8px;padding:8px 10px;max-width:calc(100vw - 48px);white-space:pre-wrap;font-size:12px}", css)
    css += ("\n#controls{position:fixed;left:max(12px,env(safe-area-inset-left,0px));top:calc(12px + env(safe-area-inset-top,0px));"
            "right:max(12px,env(safe-area-inset-right,0px));display:flex;flex-direction:column;gap:6px;pointer-events:none}"
            "\n#controls>*{pointer-events:auto;align-self:flex-start}"
            "\n#title{background:var(--panel);border-radius:8px;padding:6px 10px;box-shadow:0 1px 4px rgba(0,0,0,.12)}"
            "\n#title b{font-size:15px}#title span{display:block;font-size:12px;opacity:.75}"
            "\nbutton:focus-visible{outline:2px solid var(--accent);outline-offset:1px}")
    # on narrow (portrait) screens pull the camera back so the model is not cropped; a showcase page shows no warnings
    script = _replace_once(script, "cam.position.copy(c).add(new THREE.Vector3(R * 1.2, R * 0.6, R * 3.4));",
                           "const back = Math.max(1, 0.85 / cam.aspect); "
                           "cam.position.copy(c).add(new THREE.Vector3(R * 1.2, R * 0.6, R * 3.4).multiplyScalar(back));",
                           "camera")
    script = _replace_once(script, r"((metrics.warnings || []).length ? `\nwarning: ${metrics.warnings.join(' | ')}` : '')",
                           "''", "warning")
    if weapon is not None:
        position, rotation = weapon_transform(weapon["direction"], weapon.get("face"), weapon.get("offset", 0.0),
                                              weapon.get("spin", 0.0))
        script = _add_weapon(script, {"bone": weapon["bone"], "position": position, "rotation": rotation})
    card = f'<div id="title"><b>{html.escape(title)}</b>' + (f"<span>{html.escape(subtitle)}</span>" if subtitle else "") + "</div>"
    body = _replace_once(body, '<div id="top">', f'<div id="controls">\n{card}\n<div id="top">', "#top")
    body = _replace_once(body, '<div id="info">', '</div>\n<div id="info">', "#info")

    head = (f'<meta name="viewport" content="width=device-width,initial-scale=1">\n<title>{html.escape(title)}</title>\n'
            f'<script type="importmap">{json.dumps(importmap)}</script>\n<style>{css}</style>\n')
    if target == "static":
        start = '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n' + head + "</head>\n<body>"
        end = "</body></html>\n"
    else:
        start, end = '<meta charset="utf-8">\n' + head, ""
    page = f"""{start}{body}<script type="module">
import * as THREE from 'three';
{imports}
{scene_body}
{script}
</script>
{end}"""
    (dest / "index.html").write_text(page, encoding="utf-8")
    return dest / "index.html"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="whittle publish", description="Export a whittle build as a standalone web page.",
                                 epilog="Targets: static = self-contained folder (offline, any static host); "
                                        "artifact = claude.ai Artifacts (GLBs as base64 text, three.js from jsDelivr).")
    ap.add_argument("output", help="build output directory (contains model.glb)")
    ap.add_argument("dest", help="directory to write the page into")
    ap.add_argument("--title", default=None, help="title card heading (default: the model name)")
    ap.add_argument("--subtitle", default="", help="title card second line")
    ap.add_argument("--target", choices=["static", "artifact"], default="static")
    ap.add_argument("--weapon", help="build output directory of a weapon (model.glb) to attach to a bone")
    ap.add_argument("--bone", help="bone the weapon is attached to (required with --weapon)")
    ap.add_argument("--direction", help="weapon +Y in the character's rest frame: x,y,z (required with --weapon)")
    ap.add_argument("--face", help="weapon +Z (flat face normal): x,y,z; default direction x +Y")
    ap.add_argument("--offset", type=float, default=0.0, help="weapon origin from the bone head along --direction, metres")
    ap.add_argument("--spin", type=float, default=0.0, help="extra rotation about the blade axis, degrees")
    a = ap.parse_args(argv)
    weapon = None
    if a.weapon:
        if not a.direction or not a.bone:
            ap.error("--weapon needs --bone and --direction (the blade direction in the character's rest frame)")
        weapon = {"folder": a.weapon, "bone": a.bone, "direction": a.direction, "face": a.face,
                  "offset": a.offset, "spin": a.spin}
    print(publish(a.output, a.dest, a.title, a.subtitle, a.target, weapon))
    return 0


if __name__ == "__main__":
    sys.exit(main())
