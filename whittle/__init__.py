"""whittle: sculpt game-ready 3D models (LOD GLBs) from a single Python file of signed distance fields. API: MODEL_API.md"""
from .shapes import (Material, Shape, Sphere, Ellipsoid, Box, Cylinder, Capsule, Cone, Torus, HexPrism, Extrusion,
                    Plane, Union, Difference, Intersection, Complement, Membrane, union, subtract, intersect, tube, detail, share)
from .hardsurface import (plate, recess, groove, hole, rivets, line_points, arc_points, grid_points, edge_points, copies)
from .surface import Serration, serrate, Tuft, add_tufts, curve_points, Tone
from .rig import Bone, Animation, wave, mirror_bones
from .model import Model

__all__ = ["Material", "Shape", "Sphere", "Ellipsoid", "Box", "Cylinder", "Capsule", "Cone", "Torus", "HexPrism",
           "Extrusion", "Plane", "Union", "Difference", "Intersection", "Complement", "Membrane", "union", "subtract", "intersect", "tube", "detail", "share",
           "plate", "recess", "groove", "hole", "rivets", "line_points", "arc_points", "grid_points", "edge_points",
           "copies", "Serration", "serrate", "Tuft", "add_tufts", "curve_points", "Tone", "Bone", "Animation", "wave", "mirror_bones", "Model"]
