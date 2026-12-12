"""Run with runpy.run_path(..., run_name="__main__") in an isolated FreeCAD GUI.

Checks core geometry and document semantics. Pointer-tool regressions require
a separate GUI test because direct geometry APIs bypass selection and tools.
"""
import math
import tempfile
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
import Part
import Sketcher


def require_volume(feature, expected):
    shape = feature.Shape
    assert not shape.isNull() and shape.isValid(), feature.Name
    assert math.isclose(shape.Volume, expected, rel_tol=1e-7), (
        feature.Name, shape.Volume, expected
    )


def rectangle(sketch, x0, y0, x1, y1):
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for start, end in zip(corners, corners[1:] + corners[:1]):
        sketch.addGeometry(
            Part.LineSegment(App.Vector(*start, 0), App.Vector(*end, 0)), False
        )


def bracket(doc):
    body = doc.addObject("PartDesign::Body", "Body")
    profile = body.newObject("Sketcher::SketchObject", "PlateProfile")
    rectangle(profile, 0, 0, 60, 35)
    profile.addConstraint(Sketcher.Constraint("Horizontal", 0))
    profile.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 60.0))
    pad = body.newObject("PartDesign::Pad", "Plate")
    pad.Profile = profile
    pad.Length = 8
    doc.recompute()
    require_volume(pad, 60 * 35 * 8)
    profile.Visibility = False

    holes = body.newObject("Sketcher::SketchObject", "BoltProfile")
    holes.Placement.Base = App.Vector(0, 0, 8)
    for x in (10, 50):
        holes.addGeometry(Part.Circle(App.Vector(x, 17.5, 0), App.Vector(0, 0, 1), 3), False)
    pocket = body.newObject("PartDesign::Pocket", "BoltHoles")
    pocket.Profile = holes
    pocket.Length = 8
    doc.recompute()
    expected = (60 * 35 - 2 * math.pi * 9) * 8
    require_volume(pocket, expected)
    return profile, pad, pocket, expected


def revolved_bushing(doc):
    body = doc.addObject("PartDesign::Body", "Body")
    profile = body.newObject("Sketcher::SketchObject", "BushingProfile")
    rectangle(profile, 10, 0, 15, 12)
    revolve = body.newObject("PartDesign::Revolution", "Bushing")
    revolve.Profile = profile
    revolve.ReferenceAxis = (profile, ["V_Axis"])
    revolve.Angle = 360
    doc.recompute()
    require_volume(revolve, math.pi * (15**2 - 10**2) * 12)

    arc_sketch = doc.addObject("Sketcher::SketchObject", "ArcProfile")
    arc_sketch.addGeometry(
        Part.ArcOfCircle(Part.Circle(App.Vector(), App.Vector(0, 0, 1), 4), 0, math.pi),
        False,
    )
    doc.recompute()
    assert arc_sketch.GeometryCount == 1 and math.isclose(arc_sketch.Geometry[0].Radius, 4)


def secondary_features(doc):
    for feature_type, property_name in (("Fillet", "Radius"), ("Chamfer", "Size"), ("Hole", "Diameter")):
        body = doc.addObject("PartDesign::Body", feature_type + "Body")
        profile = body.newObject("Sketcher::SketchObject", feature_type + "Profile")
        rectangle(profile, 0, 0, 20, 15)
        pad = body.newObject("PartDesign::Pad", feature_type + "Blank")
        pad.Profile = profile
        pad.Length = 8
        doc.recompute()
        require_volume(pad, 2400)
        if feature_type == "Hole":
            center = body.newObject("Sketcher::SketchObject", "HoleCenter")
            center.Placement.Base = App.Vector(0, 0, 8)
            center.addGeometry(Part.Circle(App.Vector(10, 7.5, 0), App.Vector(0, 0, 1), 2), False)
            feature = body.newObject("PartDesign::Hole", "Hole")
            feature.Profile = (center, [])
            feature.DepthType = "ThroughAll"
            feature.Diameter = 4
        else:
            feature = body.newObject("PartDesign::" + feature_type, feature_type)
            feature.Base = (pad, ["Edge1"])
            setattr(feature, property_name, 1)
        doc.recompute()
        assert not feature.Shape.isNull() and feature.Shape.isValid(), feature_type
        assert 0 < feature.Shape.Volume < pad.Shape.Volume, feature_type
        if feature_type == "Hole":
            require_volume(feature, 2400 - math.pi * 4 * 8)


def main():
    plate = App.newDocument("FWRegressionBracket")
    plate_name = plate.Name
    other = None
    reopened = None
    try:
        profile, pad, pocket, expected = bracket(plate)
        App.setActiveDocument(plate.Name)
        gui = Gui.activeDocument()
        assert gui.setEdit(profile.Name)
        assert gui.getInEdit() is not None
        gui.resetEdit()
        assert gui.getInEdit() is None
        assert gui.setEdit(profile.Name)
        gui.resetEdit()
        g = profile.getDatum(1)
        assert math.isclose(g.Value, 60)

        plate.UndoMode = 1
        plate.openTransaction("Reduce plate thickness")
        pad.Length = 7
        plate.recompute()
        plate.commitTransaction()
        require_volume(pad, 60 * 35 * 7)
        plate.undo()
        plate.recompute()
        require_volume(pad, 60 * 35 * 8)
        plate.redo()
        plate.recompute()
        require_volume(pad, 60 * 35 * 7)
        plate.undo()
        plate.recompute()
        require_volume(pocket, expected)

        other = App.newDocument("FWRegressionBushing")
        revolved_bushing(other)
        secondary_features(other)
        App.setActiveDocument(plate.Name)
        assert App.ActiveDocument.Name == plate.Name
        with tempfile.TemporaryDirectory(prefix="fw-modeling-") as folder:
            path = str(Path(folder) / "bracket.FCStd")
            plate.saveAs(path)
            App.closeDocument(plate.Name)
            reopened = App.openDocument(path)
            assert reopened.PlateProfile.GeometryCount == 4
            require_volume(reopened.BoltHoles, expected)
            App.closeDocument(reopened.Name)
            reopened = None
        return {"pad": True, "pocket": True, "revolve": True, "arc": True,
                "fillet": True, "chamfer": True, "hole": True,
                "sketch_reopen": True, "constraints": True, "undo_redo": True,
                "document_switch": True, "save_reopen": True}
    finally:
        for name in (plate_name, other.Name if other else None, reopened.Name if reopened else None):
            if name and name in App.listDocuments():
                App.closeDocument(name)


if __name__ == "__main__":
    print(main())
