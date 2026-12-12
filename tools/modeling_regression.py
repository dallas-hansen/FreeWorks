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
from PySide import QtCore, QtGui, QtWidgets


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


def constraint_mutation(doc):
    sketch = doc.addObject("Sketcher::SketchObject", "ConstraintMutation")
    sketch.addGeometry(Part.LineSegment(App.Vector(), App.Vector(10, 0, 0)), False)
    sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
    dimension = sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
    doc.recompute()
    sketch.setDatum(dimension, App.Units.Quantity("18 mm"))
    doc.recompute()
    assert math.isclose(sketch.Geometry[0].length(), 18)
    sketch.delConstraint(dimension)
    assert sketch.ConstraintCount == 1
    sketch.delGeometry(0)
    doc.recompute()
    assert sketch.GeometryCount == 0 and sketch.ConstraintCount == 0


def settle(ms=120):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()
    QtWidgets.QApplication.processEvents()


def pad_task_panel(pad):
    from swstyle import propertymanager

    gui = Gui.activeDocument()
    doc = pad.Document
    doc.UndoMode = 1
    initial = pad.Length.Value
    for accept, amount in ((False, 9), (True, 12), (True, int(initial))):
        assert gui.setEdit(pad.Name)
        # The macro enters edit mode directly, so open the transaction normally started by Edit.
        doc.openTransaction("Edit Pad")
        settle(500)
        task = next(w for w in Gui.getMainWindow().findChildren(QtWidgets.QWidget)
                    if propertymanager._class(w) == "Gui::TaskView::TaskView")
        assert propertymanager.style(task)
        settle(250)
        box = propertymanager._scope(task).findChild(QtWidgets.QAbstractSpinBox, "lengthEdit")
        assert box is not None and box.isVisible() and box.property("swstyle_values")
        edit = box.lineEdit()
        symbols = box.buttonSymbols()
        edit.setFocus()

        def key(code, text="", modifiers=QtCore.Qt.NoModifier):
            for kind in (QtCore.QEvent.KeyPress, QtCore.QEvent.KeyRelease):
                QtWidgets.QApplication.sendEvent(edit, QtGui.QKeyEvent(kind, code, modifiers, text))

        key(QtCore.Qt.Key_A, modifiers=QtCore.Qt.ControlModifier)
        for digit in str(amount):
            key(ord(digit), digit)
        settle(350)
        key(QtCore.Qt.Key_A, modifiers=QtCore.Qt.ControlModifier)
        assert edit.selectedText().strip().startswith(str(amount))
        assert box.buttonSymbols() == symbols
        header = propertymanager._header(task)
        role = QtWidgets.QDialogButtonBox.AcceptRole if accept else QtWidgets.QDialogButtonBox.RejectRole
        button = next(mirror for native, mirror in header.buttons if header.box.buttonRole(native) == role)
        button.setFocus(QtCore.Qt.MouseFocusReason)
        button.click()
        settle(550)
        assert gui.getInEdit() is None
        expected = amount if accept else initial
        assert math.isclose(pad.Length.Value, expected), (accept, amount, pad.Length.Value, expected)


def quantity_editor():
    doc = App.newDocument("FWRegressionQuantity")
    try:
        _, pad, _, _ = bracket(doc)
        pad_task_panel(pad)
    finally:
        App.closeDocument(doc.Name)


def solid_body_visibility():
    from swstyle import multibody

    doc = App.newDocument("FWRegressionSolidVisibility")
    try:
        body = doc.addObject("PartDesign::Body", "Body")
        tip = body.newObject("PartDesign::Feature", "TwoSolids")
        tip.Shape = Part.makeCompound([Part.makeBox(10, 10, 10),
                                       Part.makeBox(10, 10, 10, App.Vector(20, 0, 0))])
        body.Tip = tip
        doc.recompute()
        Gui.activeDocument().activeView().fitAll()
        settle(350)
        before = multibody._face_triangles(tip.ViewObject)
        assert before and any(before)
        multibody.apply_hidden(body, [])
        assert multibody._face_triangles(tip.ViewObject) == before
        multibody.apply_hidden(body, [1])
        assert multibody._face_triangles(tip.ViewObject) != before
        multibody.apply_hidden(body, [])
        assert multibody._face_triangles(tip.ViewObject) == before
    finally:
        App.closeDocument(doc.Name)


def transformed_features(doc):
    from swstyle import patterns, simplefeature

    for name, spec, differences in (("Linear", patterns.LINEAR, 3), ("Circular", patterns.CIRCULAR, 4),
                                     ("Mirror", patterns.MIRROR, 2)):
        body = doc.addObject("PartDesign::Body", name + "Body")
        profile = body.newObject("Sketcher::SketchObject", name + "BlankProfile")
        rectangle(profile, -20, -20, 20, 20)
        pad = body.newObject("PartDesign::Pad", name + "Blank")
        pad.Profile = profile
        pad.Length = 8
        cut = body.newObject("Sketcher::SketchObject", name + "HoleProfile")
        cut.Placement.Base = App.Vector(0, 0, 8)
        cut.addGeometry(Part.Circle(App.Vector(9, 7, 0), App.Vector(0, 0, 1), 1.5), False)
        pocket = body.newObject("PartDesign::Pocket", name + "Pocket")
        pocket.Profile = cut
        pocket.Length = 8
        doc.recompute()
        axes = {obj.Role: obj for obj in body.Origin.OriginFeatures}
        Gui.activeDocument().activeView().setActiveObject("pdbody", body)
        if name == "Linear":
            picks = {"Direction1": [(axes["X_Axis"], "")]}
            values = {"Spacing1": 4, "Count1": differences}
        elif name == "Circular":
            picks = {"Axis": [(axes["Z_Axis"], "")]}
            values = {"Count1": differences}
        else:
            picks = {"Plane": [(axes["YZ_Plane"], "")]}
            values = {"GeometryPattern": True}
        feature = simplefeature.make(spec, doc, picks, edit=False, Features=[pocket], **values)
        assert feature is not None
        doc.recompute()
        require_volume(feature, 40 * 40 * 8 - differences * math.pi * 1.5**2 * 8)


def incremental_updates(doc):
    from swstyle import optionsextras2, picksgeo, rebuildretry, shell

    watch = optionsextras2.install()["watch"]
    references = rebuildretry._watch[0]
    edge = doc.addObject("Part::Feature", "SurfaceCandidate")
    edge.Shape = Part.makeBox(10, 10, 1)
    holder = doc.addObject("App::FeaturePython", "DynamicReference")
    doc.recompute()
    settle()
    assert edge.Name not in watch._surfaces[doc.Name]
    assert holder.Name not in {obj.Name for obj in references._reference_objects(doc)}
    holder.addProperty("App::PropertyLinkSub", "SelectedFace", "Regression")
    holder.SelectedFace = (edge, ["Face1"])
    edge.Shape = Part.makePlane(10, 10)
    edge.Label = "Renamed Surface"
    doc.recompute()
    settle()
    assert edge.Name in watch._surfaces[doc.Name]
    key = (doc.Name, holder.Name)
    before = picksgeo._links_good[key]
    rebuildretry._remember(doc.Objects)
    assert picksgeo._links_good[key] == before
    before_colors = tuple(edge.ViewObject.LineColorArray)
    optionsextras2.apply_open_edges(doc)
    assert tuple(edge.ViewObject.LineColorArray) == before_colors

    view = shell.shell().feature_manager.view
    assert view is not None and view.fm.doc is doc
    model = view.fm
    node = next(model._nodes_of(edge))
    index = model.index_of(node)
    assert "Renamed Surface" in index.data()
    view.expand(model.index_of(model.part))
    view.setCurrentIndex(index)
    edge.ViewObject.Visibility = False
    doc.recompute()
    settle()
    assert view.currentIndex() == model.index_of(next(model._nodes_of(edge)))
    assert view.isExpanded(model.index_of(model.part))

    edge.Shape = Part.makeBox(10, 10, 1)
    doc.recompute()
    settle()
    assert edge.Name not in watch._surfaces[doc.Name]
    doc.removeObject(holder.Name)
    doc.recompute()
    settle()
    assert key not in picksgeo._links_good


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
        constraint_mutation(other)
        transformed_features(other)
        incremental_updates(other)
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
        quantity_editor()
        solid_body_visibility()
        return {"pad": True, "pocket": True, "revolve": True, "arc": True,
                "fillet": True, "chamfer": True, "hole": True,
                "sketch_reopen": True, "constraints": True, "undo_redo": True,
                "document_switch": True, "save_reopen": True,
                "constraint_modification_removal": True, "geometry_deletion": True,
                "linear_pattern": True, "circular_pattern": True, "mirror": True,
                "incremental_reference_and_edges": True, "tree_selection_and_expansion": True,
                "pad_quantity_edit_accept_cancel": True, "solid_body_hide_restore": True}
    finally:
        for name in (plate_name, other.Name if other else None, reopened.Name if reopened else None):
            if name and name in App.listDocuments():
                App.closeDocument(name)


if __name__ == "__main__":
    print(main())
