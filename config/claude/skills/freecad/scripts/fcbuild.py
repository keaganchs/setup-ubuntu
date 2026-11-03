"""
fcbuild - geometry helpers that run INSIDE FreeCAD.

Why this exists:
  FreeCAD has no REST API. It embeds Python, so the fastest, most reliable way
  to drive it is to run real FreeCAD Python against the open document. The MCP
  `execute_python` tool is that channel. This module lives on disk in the skill
  and is imported *by* FreeCAD, so a whole build travels as one short call
  instead of a wall of pasted boilerplate or dozens of round trips.

Load it (the standard preamble for every execute_python call):

    import sys, os, importlib
    p = os.path.expanduser("~/.claude/skills/freecad/scripts")
    if p not in sys.path: sys.path.insert(0, p)
    import fcbuild as fcb; importlib.reload(fcb)

  `reload` matters: FreeCAD caches modules in sys.modules for the life of the
  process, so without it your edits to this file are invisible until restart.

UNITS - millimeters and degrees, everywhere. FreeCAD's native unit is the mm, so
  unlike cloud CAD APIs there is no meters/mm conversion layer to get wrong.
  radius=5 is 5 mm. angle=90 is 90 degrees.

THREADING - everything here runs on FreeCAD's main GUI thread, because that is
  where the MCP dispatcher puts it. Never hand this module's calls to a worker
  thread; mutating a document off-thread aborts FreeCAD (lessons-learned #1).
"""

import json
import math

import FreeCAD
import Part

try:
    import FreeCADGui
    HAS_GUI = bool(getattr(FreeCAD, "GuiUp", False))
except ImportError:          # freecadcmd / headless
    FreeCADGui = None
    HAS_GUI = False

V = FreeCAD.Vector


# --------------------------------------------------------------- documents

def doc(name=None, reuse=True):
    """Return a document to work in, creating one if needed.

    With no name you get the active document (or a new "Unnamed"). Passing a
    name reuses the open document of that name when reuse=True, which keeps
    re-running a build script idempotent instead of piling up Unnamed001,
    Unnamed002, ...
    """
    if name:
        if reuse and name in FreeCAD.listDocuments():
            d = FreeCAD.getDocument(name)
        else:
            d = FreeCAD.newDocument(name)
    else:
        d = FreeCAD.ActiveDocument or FreeCAD.newDocument("Unnamed")
    FreeCAD.setActiveDocument(d.Name)
    return d


def _d(d=None):
    return d or FreeCAD.ActiveDocument or doc()


def clear(d=None):
    """Remove every object from the document - a clean slate for a rebuild.

    Rebuilding from zero is usually better than patching a half-built model:
    it keeps the script the single source of truth for what the part is.
    """
    d = _d(d)
    for o in list(d.Objects):
        try:
            d.removeObject(o.Name)
        except Exception:
            pass          # already removed as a boolean's child
    d.recompute()
    return d


def save(path=None, d=None):
    """Save the document. First save needs a path; later ones reuse it."""
    d = _d(d)
    if path:
        d.saveAs(path)
    else:
        d.save()
    return d.FileName


def open_doc(path):
    d = FreeCAD.openDocument(path)
    FreeCAD.setActiveDocument(d.Name)
    return d


# -------------------------------------------------------------- primitives
# Each returns the created object. `name` becomes the object's Name/Label, so
# later steps can refer to it - keep names meaningful, they show up in the tree.

def _place(obj, x=0, y=0, z=0, rot=None):
    if rot is not None:
        axis, angle = rot
        obj.Placement = FreeCAD.Placement(V(x, y, z), FreeCAD.Rotation(_axis(axis), angle))
    else:
        obj.Placement.Base = V(x, y, z)
    return obj


def _axis(a):
    if isinstance(a, str):
        return {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}[a.lower()]
    return V(*a)


def box(length, width, height, x=0, y=0, z=0, name="Box", d=None):
    d = _d(d)
    o = d.addObject("Part::Box", name)
    o.Length, o.Width, o.Height = length, width, height
    _place(o, x, y, z)
    d.recompute()
    return o


def cylinder(radius=None, height=10, x=0, y=0, z=0, name="Cylinder",
             diameter=None, angle=360, d=None):
    """Cylinder along +Z. Give radius OR diameter - diameter is accepted because
    drawings and users specify holes and shafts that way, and halving it by hand
    is a reliable source of 2x errors."""
    d = _d(d)
    if diameter is not None:
        radius = diameter / 2.0
    o = d.addObject("Part::Cylinder", name)
    o.Radius, o.Height, o.Angle = radius, height, angle
    _place(o, x, y, z)
    d.recompute()
    return o


def sphere(radius=None, x=0, y=0, z=0, name="Sphere", diameter=None, d=None):
    d = _d(d)
    if diameter is not None:
        radius = diameter / 2.0
    o = d.addObject("Part::Sphere", name)
    o.Radius = radius
    _place(o, x, y, z)
    d.recompute()
    return o


def cone(radius1, radius2, height, x=0, y=0, z=0, name="Cone", d=None):
    d = _d(d)
    o = d.addObject("Part::Cone", name)
    o.Radius1, o.Radius2, o.Height = radius1, radius2, height
    _place(o, x, y, z)
    d.recompute()
    return o


def torus(radius1, radius2, x=0, y=0, z=0, name="Torus", d=None):
    d = _d(d)
    o = d.addObject("Part::Torus", name)
    o.Radius1, o.Radius2 = radius1, radius2
    _place(o, x, y, z)
    d.recompute()
    return o


def tube(outer_d, inner_d, height, x=0, y=0, z=0, name="Tube", d=None):
    """Ring / washer / pipe: an annular cylinder, by outer and inner DIAMETER.

    This is the single most common "cylinder minus cylinder" shape, and doing it
    by hand is where the through-cut overshoot gets forgotten (see `hole`), so
    it is packaged here with the overshoot already correct.
    """
    d = _d(d)
    outer = cylinder(diameter=outer_d, height=height, x=x, y=y, z=z,
                     name=name + "_outer", d=d)
    bore = cylinder(diameter=inner_d, height=height + 2, x=x, y=y, z=z - 1,
                    name=name + "_bore", d=d)
    return cut(outer, bore, name=name, d=d)


# ---------------------------------------------------------------- booleans

def cut(base, tools, name="Cut", d=None):
    """base minus tools. Accepts one tool or a list.

    FreeCAD consumes the operands: they become children of the result and are
    hidden, so `base` and `tools` are no longer top-level objects afterwards.
    Refer to the returned object from here on.
    """
    d = _d(d)
    tools = tools if isinstance(tools, (list, tuple)) else [tools]
    if len(tools) == 1:
        o = d.addObject("Part::Cut", name)
        o.Base, o.Tool = base, tools[0]
    else:
        fused = fuse(tools, name=name + "_tools", d=d)
        o = d.addObject("Part::Cut", name)
        o.Base, o.Tool = base, fused
    d.recompute()
    return o


def fuse(objects, name="Fusion", d=None):
    """Union. Two or more objects."""
    d = _d(d)
    objects = list(objects)
    o = d.addObject("Part::MultiFuse", name)
    o.Shapes = objects
    d.recompute()
    return o


def common(objects, name="Common", d=None):
    """Intersection."""
    d = _d(d)
    o = d.addObject("Part::MultiCommon", name)
    o.Shapes = list(objects)
    d.recompute()
    return o


def holes(target, positions, diameter, depth=None, axis="z", name=None, d=None):
    """Drill a whole pattern of holes in ONE boolean.

    Pass every position at once rather than calling hole() in a loop: each cut
    is a separate feature in the tree and a separate recompute, so a 12-hole
    flange becomes 12 nested booleans that are slow to regenerate and miserable
    to edit. One cut against fused tools keeps the tree flat.

    depth=None means THROUGH: tools are auto-sized from the target's bounding
    box and pushed 1 mm past both faces. That overshoot is not cosmetic - a
    cutting cylinder whose end face is exactly coplanar with the target's face
    leaves a zero-thickness sliver that OCC may or may not remove, which is how
    "the hole didn't go through" bugs happen.
    """
    d = _d(d)
    bb = target.Shape.BoundBox
    ax = axis.lower()
    tools = []
    for j, (u, v) in enumerate(positions):
        if ax == "z":
            h = (bb.ZLength + 2) if depth is None else depth + 1
            z0 = (bb.ZMin - 1) if depth is None else bb.ZMax - depth
            t = cylinder(diameter=diameter, height=h, x=u, y=v, z=z0,
                         name="hole_tool%d" % j, d=d)
        else:
            h = ((bb.XLength if ax == "x" else bb.YLength) + 2)
            t = cylinder(diameter=diameter, height=h, name="hole_tool%d" % j, d=d)
            if ax == "x":
                t.Placement = FreeCAD.Placement(V(bb.XMin - 1, u, v),
                                                FreeCAD.Rotation(V(0, 1, 0), 90))
            else:
                t.Placement = FreeCAD.Placement(V(u, bb.YMin - 1, v),
                                                FreeCAD.Rotation(V(1, 0, 0), -90))
        tools.append(t)

    # Keep the label stable across repeated drilling: without this, chained cuts
    # give you Plate_drilled_drilled_drilled and the tree stops being readable.
    label = name or target.Label.split("_drilled")[0] + "_drilled"
    out = cut(target, tools, name=label, d=d)
    out.Label = label
    return out


def hole(target, x, y, diameter, depth=None, axis="z", name=None, d=None):
    """Single hole - see holes() for the pattern case, which is what you want
    whenever there is more than one."""
    return holes(target, [(x, y)], diameter, depth=depth, axis=axis, name=name, d=d)


def bolt_circle(n, radius, start_deg=0.0):
    """(x, y) positions of n points evenly spaced on a circle - hole patterns,
    fastener locations. Pure math, no document side effects."""
    return [(radius * math.cos(math.radians(start_deg + i * 360.0 / n)),
             radius * math.sin(math.radians(start_deg + i * 360.0 / n)))
            for i in range(n)]


# --------------------------------------------------------------- transforms

def move(obj, x=0, y=0, z=0, relative=True):
    b = obj.Placement.Base
    obj.Placement.Base = V(b.x + x, b.y + y, b.z + z) if relative else V(x, y, z)
    _d().recompute()
    return obj


def rotate(obj, angle, axis="z", center=(0, 0, 0)):
    """Rotate `angle` degrees about `axis` through `center`.

    Composed onto the existing placement rather than replacing it, so repeated
    calls accumulate the way you would expect.
    """
    spin = FreeCAD.Placement(V(0, 0, 0), FreeCAD.Rotation(_axis(axis), angle), V(*center))
    obj.Placement = spin.multiply(obj.Placement)
    _d().recompute()
    return obj


def mirror(obj, plane="YZ", name=None, d=None):
    d = _d(d)
    normals = {"YZ": V(1, 0, 0), "XZ": V(0, 1, 0), "XY": V(0, 0, 1)}
    o = d.addObject("Part::Mirroring", name or (obj.Label + "_mirror"))
    o.Source, o.Normal, o.Base = obj, normals[plane.upper()], V(0, 0, 0)
    d.recompute()
    return o


# ------------------------------------------------------- edges: select, dress
# Fillet/chamfer need 1-based edge INDICES. Hardcoding them ("Edge7") breaks the
# moment the model changes, so select edges by geometry instead - the same idea
# as picking them in the GUI, but reproducible.

def edge_table(obj):
    """Every edge with the properties you would filter on: index, curve type,
    radius (circles), length, and z extent. Read this first when you do not yet
    know which edges you want."""
    rows = []
    for i, e in enumerate(obj.Shape.Edges, start=1):
        c = e.Curve
        bb = e.BoundBox
        rows.append({
            "i": i,
            "type": type(c).__name__.replace("Geom", ""),
            "radius": round(getattr(c, "Radius", 0.0), 4),
            "length": round(e.Length, 4),
            "zmin": round(bb.ZMin, 4),
            "zmax": round(bb.ZMax, 4),
        })
    return rows


def circular_edges(obj, radius=None, z=None, tol=0.05):
    """Indices of circular edges, optionally filtered by radius and/or z height.

    Prefer relative references over absolute guesses: `z=obj.Shape.BoundBox.ZMax`
    means "the rim on top" and keeps working when the part gets taller.
    """
    out = []
    for i, e in enumerate(obj.Shape.Edges, start=1):
        c = e.Curve
        if not hasattr(c, "Radius"):
            continue
        if radius is not None and abs(c.Radius - radius) > tol:
            continue
        if z is not None and abs(e.BoundBox.ZMax - z) > max(tol, 0.5):
            continue
        out.append(i)
    return out


def fillet(obj, edges, radius, name=None, d=None):
    """Round the given edge indices. `edges` is a list from circular_edges /
    edge_table, or None for every edge."""
    d = _d(d)
    idx = list(range(1, len(obj.Shape.Edges) + 1)) if edges is None else list(edges)
    o = d.addObject("Part::Fillet", name or (obj.Label + "_fillet"))
    o.Base = obj
    o.Edges = [(i, radius, radius) for i in idx]
    _hide(obj)
    d.recompute()
    return o


def chamfer(obj, edges, size, name=None, d=None):
    d = _d(d)
    idx = list(range(1, len(obj.Shape.Edges) + 1)) if edges is None else list(edges)
    o = d.addObject("Part::Chamfer", name or (obj.Label + "_chamfer"))
    o.Base = obj
    o.Edges = [(i, size, size) for i in idx]
    _hide(obj)
    d.recompute()
    return o


def _hide(obj):
    if HAS_GUI:
        try:
            obj.ViewObject.Visibility = False
        except Exception:
            pass


# ------------------------------------------------- parametric (PartDesign)
# Part booleans above are fast and robust, but they leave a CSG tree. When the
# user will keep editing the part in the GUI, a PartDesign Body with a real
# Sketch is the friendlier deliverable: dimensions stay editable in the sketch.

def body(name="Body", d=None):
    d = _d(d)
    b = d.addObject("PartDesign::Body", name)
    d.recompute()
    return b


def sketch_polygon(points, body_obj=None, plane="XY", name="Sketch", close=True, d=None):
    """A sketch from a list of (x, y) points, on a principal plane.

    Attached to `body_obj` when given, so a following pad() produces proper
    PartDesign history rather than a loose shape.
    """
    import Sketcher                                    # noqa: F401  (registers the type)
    d = _d(d)
    sk = body_obj.newObject("Sketcher::SketchObject", name) if body_obj is not None \
        else d.addObject("Sketcher::SketchObject", name)
    rot = {"XY": FreeCAD.Rotation(0, 0, 0, 1),
           "XZ": FreeCAD.Rotation(V(1, 0, 0), 90),
           "YZ": FreeCAD.Rotation(V(0, 1, 0), -90)}[plane.upper()]
    sk.Placement = FreeCAD.Placement(V(0, 0, 0), rot)
    pts = list(points)
    seq = pts + [pts[0]] if close else pts
    for a, b in zip(seq, seq[1:]):
        sk.addGeometry(Part.LineSegment(V(a[0], a[1], 0), V(b[0], b[1], 0)), False)
    d.recompute()
    return sk


def sketch_circle(radius=None, cx=0, cy=0, body_obj=None, plane="XY",
                  name="Sketch", diameter=None, d=None):
    import Sketcher                                    # noqa: F401
    d = _d(d)
    if diameter is not None:
        radius = diameter / 2.0
    sk = body_obj.newObject("Sketcher::SketchObject", name) if body_obj is not None \
        else d.addObject("Sketcher::SketchObject", name)
    rot = {"XY": FreeCAD.Rotation(0, 0, 0, 1),
           "XZ": FreeCAD.Rotation(V(1, 0, 0), 90),
           "YZ": FreeCAD.Rotation(V(0, 1, 0), -90)}[plane.upper()]
    sk.Placement = FreeCAD.Placement(V(0, 0, 0), rot)
    sk.addGeometry(Part.Circle(V(cx, cy, 0), V(0, 0, 1), radius), False)
    d.recompute()
    return sk


def pad(sketch, length, body_obj=None, name="Pad", reversed_=False, midplane=False, d=None):
    """Extrude a sketch into solid material inside a Body."""
    d = _d(d)
    b = body_obj or _owner_body(sketch, d)
    p = b.newObject("PartDesign::Pad", name)
    p.Profile = sketch
    p.Length = length
    p.Midplane = midplane
    p.Reversed = reversed_
    d.recompute()
    return p


def pocket(sketch, length, body_obj=None, name="Pocket", through=False, d=None):
    """Cut material away using a sketch. through=True ignores `length` and goes
    all the way, which is what "a hole through the plate" almost always means."""
    d = _d(d)
    b = body_obj or _owner_body(sketch, d)
    p = b.newObject("PartDesign::Pocket", name)
    p.Profile = sketch
    if through:
        p.Type = 1                    # "ThroughAll"
    else:
        p.Length = length
    d.recompute()
    return p


def _owner_body(sketch, d):
    for o in d.Objects:
        if o.TypeId == "PartDesign::Body" and sketch in o.Group:
            return o
    return body(d=d)


# ------------------------------------------------------------ verify / report
# Feature "OK" is not proof of correct geometry: a boolean can silently swallow
# a body and a bad profile can extrude to nothing. Check the numbers.

def report_dict(objs=None, d=None):
    """Body count, volume, bbox and validity for the visible top-level solids."""
    d = _d(d)
    if objs is None:
        objs = [o for o in d.Objects
                if hasattr(o, "Shape") and o.Shape.Solids
                and not any(o in getattr(p, "OutList", []) for p in d.Objects if p is not o)]
    elif not isinstance(objs, (list, tuple)):
        objs = [objs]
    items = []
    for o in objs:
        s = o.Shape
        bb = s.BoundBox
        items.append({
            "name": o.Name,
            "label": o.Label,
            "volume_mm3": round(s.Volume, 4),
            "area_mm2": round(s.Area, 4),
            "solids": len(s.Solids),
            "valid": bool(s.isValid()),
            "bbox_mm": [round(bb.XLength, 4), round(bb.YLength, 4), round(bb.ZLength, 4)],
            "bbox_min": [round(bb.XMin, 4), round(bb.YMin, 4), round(bb.ZMin, 4)],
        })
    return {"document": d.Name, "top_level_solids": len(items), "objects": items}


def report(objs=None, d=None):
    """report_dict as JSON - the natural value to hand back from execute_python,
    whose return is stringified anyway."""
    return json.dumps(report_dict(objs, d), indent=1)


def expect_volume(obj, expected_mm3, tol=0.01):
    """Compare against a volume you computed analytically.

    Worth doing on anything load-bearing: it catches the silent failures that
    a green feature tree hides. Note that BoundBox on curved solids comes from
    the tessellation and can sit a few hundredths under nominal (a 10 mm
    cylinder measures ~9.992), so assert on volume, not bbox.
    """
    got = obj.Shape.Volume
    ok = abs(got - expected_mm3) <= tol * max(abs(expected_mm3), 1e-9)
    return {"ok": bool(ok), "expected": round(expected_mm3, 4),
            "got": round(got, 4), "rel_err": round(abs(got - expected_mm3) / max(abs(expected_mm3), 1e-9), 6)}


# ------------------------------------------------------------------- export
# The MCP tool surface has no export operation, so these go through here.

def export_stl(objs, path, ascii_mode=False):
    """Mesh export for 3D printing. Tessellated - fine for printing, lossy for
    downstream CAD (use STEP for that)."""
    import Mesh
    objs = objs if isinstance(objs, (list, tuple)) else [objs]
    Mesh.export(list(objs), path)
    return path


def export_step(objs, path):
    """STEP: exact B-rep, the right choice for handing a part to other CAD or
    to a machine shop."""
    objs = objs if isinstance(objs, (list, tuple)) else [objs]
    Part.export(list(objs), path)
    return path


# --------------------------------------------------------------------- view

def look(view="isometric", fit=True):
    """Point the 3D view at the model so the user sees the result. No-op headless."""
    if not HAS_GUI:
        return "headless"
    try:
        v = FreeCADGui.ActiveDocument.ActiveView
        getattr(v, {"isometric": "viewIsometric", "top": "viewTop", "front": "viewFront",
                    "rear": "viewRear", "left": "viewLeft", "right": "viewRight",
                    "bottom": "viewBottom", "axonometric": "viewAxonometric"}[view])()
        if fit:
            FreeCADGui.SendMsgToActiveView("ViewFit")
        return view
    except Exception as e:
        return "view failed: %s" % e


def shot(path, width=1000, height=750, background="Current"):
    """Save a PNG of the 3D view to `path`.

    Prefer this over the MCP screenshot operation when you only need to look at
    the result: that one base64-encodes the image into the response, which costs
    far more context than a file you can read.
    """
    if not HAS_GUI:
        return "headless"
    FreeCADGui.ActiveDocument.ActiveView.saveImage(path, width, height, background)
    return path
