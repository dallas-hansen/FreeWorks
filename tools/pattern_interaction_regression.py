"""Exercise Linear Pattern in a running FreeWorks shell and save the rendered field states."""
import math
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtGui, QtWidgets

from swstyle import mirrorpm, patterns, patternpm, pmtakeover, pmvalues, propertymanager, style


def settle(ms=120):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def plate_with_hole(doc, centered=False):
    body = doc.addObject("PartDesign::Body", "Body")
    sketch = body.newObject("Sketcher::SketchObject", "PlateSketch")
    x0, x1, y0, y1 = (-50, 50, -30, 30) if centered else (0, 100, 0, 35)
    corners = [App.Vector(x, y, 0) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    for a, b in zip(corners, corners[1:] + corners[:1]):
        sketch.addGeometry(Part.LineSegment(a, b), False)
    pad = body.newObject("PartDesign::Pad", "Plate")
    pad.Profile, pad.Length = sketch, 8
    doc.recompute()
    profile = body.newObject("Sketcher::SketchObject", "HoleSketch")
    profile.Placement.Base = App.Vector(0, 0, 8)
    profile.addGeometry(Part.Circle(App.Vector(10, 17.5, 0), App.Vector(0, 0, 1), 2), False)
    hole = body.newObject("PartDesign::Pocket", "BaseHole")
    hole.Profile, hole.Length = profile, 8
    doc.recompute()
    for feature in (sketch, profile, pad):
        feature.Visibility = False
    return body, hole


def mouse(widget, kind, position):
    button = QtCore.Qt.NoButton if kind == QtCore.QEvent.MouseMove else QtCore.Qt.LeftButton
    buttons = QtCore.Qt.LeftButton if kind == QtCore.QEvent.MouseButtonPress else QtCore.Qt.NoButton
    event = QtGui.QMouseEvent(kind, QtCore.QPointF(position), QtCore.QPointF(widget.mapToGlobal(position)),
                              button, buttons, QtCore.Qt.NoModifier)
    QtWidgets.QApplication.sendEvent(widget, event)


def click(widget, position):
    mouse(widget, QtCore.QEvent.MouseButtonPress, position)
    mouse(widget, QtCore.QEvent.MouseButtonRelease, position)


def viewport_click(view, point):
    viewport = view.graphicsView().viewport()
    ratio = viewport.devicePixelRatioF()
    x, y = view.getPointOnScreen(point)
    pos = QtCore.QPoint(round(x / ratio), viewport.height() - 1 - round(y / ratio))
    assert viewport.rect().contains(pos), (pos, viewport.rect())
    QtGui.QCursor.setPos(viewport.mapToGlobal(pos))
    mouse(viewport, QtCore.QEvent.MouseMove, pos)
    settle(85)
    click(viewport, pos)
    settle(250)


def key(widget, code, text="", modifiers=QtCore.Qt.NoModifier):
    for kind in (QtCore.QEvent.KeyPress, QtCore.QEvent.KeyRelease):
        QtWidgets.QApplication.sendEvent(widget, QtGui.QKeyEvent(kind, code, modifiers, text))


def type_value(box, value):
    box.setFocus()
    edit = box.lineEdit()
    key(edit, QtCore.Qt.Key_A, modifiers=QtCore.Qt.ControlModifier)
    key(edit, QtCore.Qt.Key_Backspace)
    for char in value:
        key(edit, ord(char), char)
    settle()


def capture(box, filename):
    image = box.grab().toImage()
    assert image.save(str(filename))
    ratio = image.devicePixelRatio()
    # Sample away from the outline, check mark and arrows. A covered field has
    # a single flat colour here, even while the QLineEdit still contains text.
    pixels = [image.pixelColor(x, y).rgb()
              for y in range(round(4 * ratio), image.height() - round(4 * ratio))
              for x in range(round(2 * ratio), min(round(37 * ratio), image.width()))]
    return len(set(pixels)), 0xff0078d7 in pixels


def hole_centres(feature):
    assert feature.Shape.isValid() and len(feature.Shape.Solids) == 1
    return sorted({(round(face.Surface.Center.x, 5), round(face.Surface.Center.y, 5))
                   for face in feature.Shape.Faces if isinstance(face.Surface, Part.Cylinder)
                   and math.isclose(face.Surface.Radius, 2.0)})


def task_view():
    task = next(w for w in Gui.getMainWindow().findChildren(QtWidgets.QWidget)
                if propertymanager._class(w) == "Gui::TaskView::TaskView")
    assert propertymanager.style(task)
    settle(250)
    return task


def native_pad_visual(theme, screenshot_dir):
    doc = App.newDocument("FWNativeQuantityVisual")
    try:
        plate_with_hole(doc)
        gui = Gui.activeDocument()
        pad = doc.getObject("Plate")
        doc.UndoMode = 1
        assert gui.setEdit(pad.Name)
        doc.openTransaction("Edit Pad")
        settle(500)
        task = task_view()
        box = propertymanager._scope(task).findChild(QtWidgets.QAbstractSpinBox, "lengthEdit")
        assert box is not None and box.isVisible() and pmvalues._is_quantity(box)
        symbols = box.buttonSymbols()
        type_value(box, "7")
        typed, _ = capture(box, Path(screenshot_dir) / f"{theme}-native-pad-typed.png")
        key(box.lineEdit(), QtCore.Qt.Key_A, modifiers=QtCore.Qt.ControlModifier)
        selected, blue = capture(box, Path(screenshot_dir) / f"{theme}-native-pad-selected.png")
        assert typed >= 4 and selected >= 4 and blue and box.buttonSymbols() == symbols
        field = next(child for child in box.children() if isinstance(child, pmvalues.Field))
        key(box.lineEdit(), QtCore.Qt.Key_Equal, "=")
        assert field.equation and box.lineEdit().text() == "=" and box.buttonSymbols() == symbols
        equation, _ = capture(box, Path(screenshot_dir) / f"{theme}-native-pad-equation.png")
        assert equation >= 4
        header = propertymanager._header(task)
        cancel = next(button for native, button in header.buttons
                      if header.box.buttonRole(native) == QtWidgets.QDialogButtonBox.RejectRole)
        cancel.setFocus(QtCore.Qt.MouseFocusReason)
        cancel.click()
        settle(450)
        assert gui.getInEdit() is None and math.isclose(pad.Length.Value, 8)
        return {"typed_colors": typed, "selected_colors": selected, "equation_colors": equation,
                "cancel_restored_mm": 8}
    finally:
        App.closeDocument(doc.Name)


def secondary_reference_fields():
    doc = App.newDocument("FWReferenceControls")
    try:
        body, seed = plate_with_hole(doc, centered=True)
        Gui.activeDocument().activeView().setActiveObject("pdbody", body)
        origin = {obj.Role: obj for obj in body.Origin.OriginFeatures}

        def pick(obj):
            Gui.Selection.addSelection(doc.Name, obj.Name)
            settle(200)

        circular = patternpm.CircularPanel(doc, body)
        Gui.Control.showDialog(circular)
        settle()
        pick(origin["Z_Axis"])
        pick(seed)
        circular.boxes["dir1"].value.setValue(360)
        circular.boxes["dir1"].count.setValue(2)
        assert circular.ok and circular.dirs["dir1"]["ref"][0] == origin["Z_Axis"], circular.message.text()
        rotated = hole_centres(circular.pattern)
        assert rotated == [(-10, -17.5), (10, 17.5)], rotated
        circular.reject()
        settle()
        assert body.Tip == seed

        mirror = mirrorpm.MirrorPanel(doc, body)
        Gui.Control.showDialog(mirror)
        settle()
        pick(origin["YZ_Plane"])
        pick(seed)
        assert mirror.ok and mirror.plane[0] == origin["YZ_Plane"]
        reflected = hole_centres(mirror.mirror)
        assert reflected == [(-10, 17.5), (10, 17.5)], reflected
        mirror.reject()
        settle()
        assert body.Tip == seed
        return {"circular": rotated, "mirror": reflected}
    finally:
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        App.closeDocument(doc.Name)


def main(theme, screenshot_dir):
    directory = Path(screenshot_dir)
    directory.mkdir(parents=True, exist_ok=True)
    style.set_theme(theme)
    doc = App.newDocument("FWPatternInteraction")
    cursor = QtGui.QCursor.pos()
    try:
        body, seed = plate_with_hole(doc)
        view = Gui.activeDocument().activeView()
        view.setActiveObject("pdbody", body)
        view.viewTop()
        view.fitAll()
        x_axis = next(o for o in body.Origin.OriginFeatures if o.Role == "X_Axis")
        panel = patternpm.LinearPanel(doc, body, ((x_axis, ""), (seed, "")))
        Gui.Control.showDialog(panel)
        settle(650)
        task_view()
        direction = panel.boxes["dir1"]
        direction.count.setValue(2)
        direction.value.setValue(40)
        assert panel.ok, panel.message.text()
        fixed = hole_centres(panel.pattern)
        assert fixed == [(10, 17.5), (50, 17.5)], fixed

        direction.up_to.click()
        settle()
        assert panel.active == "upto1"
        end = App.Vector(100, 17.5, 8)
        viewport_click(view, end)
        assert panel.ok and direction.ref_list.count() == 1, (panel.active, panel.message.text())
        assert panel.pattern.Reference1[0][0] == seed
        assert not Gui.getMainWindow().statusBar().currentMessage().startswith("Select the vertex")
        viewport_click(view, end)  # the same edge now lives on the pattern's visible preview
        assert panel.ok and panel.pattern.Reference1[0][0] == seed

        direction.set_count.click()
        direction.count.setValue(2)
        direction.offset.setFocus()
        capture(direction.offset, directory / f"{theme}-initial.png")
        symbols = direction.offset.buttonSymbols()
        type_value(direction.offset, "6.25")
        field = next(child for child in direction.offset.children() if isinstance(child, pmvalues.Field))
        typed, _ = capture(direction.offset, directory / f"{theme}-typed.png")
        assert typed >= 4 and direction.offset.buttonSymbols() == symbols
        assert field.suggesting and field.shown()
        key(direction.offset.lineEdit(), QtCore.Qt.Key_A, modifiers=QtCore.Qt.ControlModifier)
        selected, blue = capture(direction.offset, directory / f"{theme}-selected.png")
        assert selected >= 4 and blue and direction.offset.lineEdit().selectedText().startswith("6.25")
        direction.count.setFocus()   # moving focus commits the edited offset
        settle(450)
        assert panel.ok and math.isclose(panel.pattern.Offset1.Value, 6.25), panel.message.text()
        reached = hole_centres(panel.pattern)
        assert reached == [(10, 17.5), (93.75, 17.5)], reached

        direction.set_spacing.click()
        direction.value.setValue(40)
        assert panel.ok, panel.message.text()
        spaced = hole_centres(panel.pattern)
        assert spaced == [(10, 17.5), (50, 17.5), (90, 17.5)], spaced
        assert direction.count.value() == 3
        direction.set_count.click()
        direction.count.setValue(2)
        direction.reverse.click()
        assert not panel.ok and "behind the seed" in panel.message.text()
        direction.reverse.click()
        assert panel.ok and hole_centres(panel.pattern) == reached

        # The rim provides either its centre or its seam vertex, depending on
        # native picking. Check the chosen geometry's position against the result.
        direction.ref_selected.click()
        viewport_click(view, App.Vector(12, 17.5, 8))
        assert panel.ok and panel.pattern.SeedReference1, panel.message.text()
        start = patterns._picked_point(panel.pattern, "SeedReference1")
        assert start is not None and 10 <= start.x <= 12
        assert hole_centres(panel.pattern) == [(10, 17.5), (round(103.75 - start.x, 5), 17.5)]
        direction.ref_centroid.click()
        panel.partial_preview.click()
        settle()
        assert panel.ghost.body.getNumChildren() > 2      # subtractive pattern must draw a ghost
        assert seed.Visibility and not panel.pattern.Visibility
        panel.full_preview.click()

        second = panel.boxes["dir2"]
        y_axis = next(o for o in body.Origin.OriginFeatures if o.Role == "Y_Axis")
        panel.set_use("dir2", True)
        Gui.Selection.addSelection(doc.Name, y_axis.Name)
        settle()
        second.count.setValue(2)
        second.value.setValue(8)
        assert panel.ok and hole_centres(panel.pattern) == [
            (10, 17.5), (10, 25.5), (93.75, 17.5), (93.75, 25.5)]
        panel.set_use("dir2", False)

        # A reference inside the plate makes both signs of the offset observable.
        limit = doc.addObject("Part::Feature", "InteriorLimit")
        limit.Shape = Part.makeLine(App.Vector(80, 0, 8), App.Vector(80, 35, 8))
        doc.recompute()
        click(direction.ref_list.viewport(), direction.ref_list.viewport().rect().center())
        Gui.Selection.addSelection(doc.Name, limit.Name, "Edge1")
        settle()
        assert panel.ok and hole_centres(panel.pattern)[-1] == (73.75, 17.5), panel.message.text()
        direction.reverse_offset.click()
        assert panel.ok and hole_centres(panel.pattern)[-1] == (86.25, 17.5), panel.message.text()
        direction.reverse_offset.click()
        viewport_click(view, end)
        assert panel.ok and hole_centres(panel.pattern) == reached
        doc.removeObject(limit.Name)

        direction.offset.setValue(95)
        assert not panel.ok and "offset" in panel.message.text() and "reaches the seed" in panel.message.text()
        direction.offset.setValue(6.25)
        assert panel.ok and hole_centres(panel.pattern) == reached
        feature_name = panel.pattern.Name
        assert panel.accept()
        settle()
        feature = doc.getObject(feature_name)
        assert pmtakeover.open_edit(feature)
        settle(350)
        reopened = patternpm.current()
        assert reopened.dirs["dir1"]["upto_ref"][0] == seed
        reopened.clear_items("upto1")
        assert not reopened.ok and doc.getObject(feature_name) is not None
        assert "Direction 1" in reopened.message.text()
        reopened.reject()
        settle()
        restored = doc.getObject(feature_name)
        assert hole_centres(restored) == reached and restored.Reference1[0][0] == seed
        return {"fixed": fixed, "up_to": reached, "up_to_set_spacing": spaced,
                "spacing_mm": 83.75, "end_clearance_mm": 6.25,
                "direction_2": True, "reverse_direction": True, "selected_seed": True,
                "subtractive_partial_preview": True, "reverse_offset_mm": [73.75, 86.25],
                "reference": seed.Name, "typed_colors": typed, "selected_colors": selected}
    finally:
        panel = patternpm.current()
        if panel is not None and panel.doc == doc:
            panel.reject()
        App.closeDocument(doc.Name)
        QtGui.QCursor.setPos(cursor)
