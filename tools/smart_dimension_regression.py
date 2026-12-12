"""Send mouse events through the Sketcher viewport in an isolated FreeCAD GUI."""
import time

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtGui, QtWidgets

from swstyle.fwsketch import dimension, toolbase


def main(missing_preselection=False):
    result = {}
    cursor = QtGui.QCursor.pos()
    doc = tool = None
    try:
        app = QtWidgets.QApplication.instance()
        def wait(ms):
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(ms, loop.quit)
            loop.exec()

        doc = App.newDocument('DimensionPointer')
        sk = doc.addObject('Sketcher::SketchObject','Sketch')
        sk.addGeometry(Part.LineSegment(App.Vector(-20, 0, 0), App.Vector(20, 0, 0)), False)
        sk.addGeometry(Part.Circle(App.Vector(0, 16, 0), App.Vector(0, 0, 1), 5), False)
        doc.recompute()
        gui = Gui.activeDocument()
        gui.activeView().viewTop()
        assert gui.setEdit(sk.Name)
        wait(550)
        gui.activeView().fitAll()
        wait(500)
        tool = dimension.start_dimension()
        wait(140)
        viewport = tool.viewport

        def local(point):
            # Invert the sketch-plane basis, then convert the device pixel to Qt coordinates.
            origin = tool.plane_point(0, 0)
            horizontal = tool.plane_point(100, 0)
            vertical = tool.plane_point(0, 100)
            a, b = (horizontal[0] - origin[0]) / 100, (vertical[0] - origin[0]) / 100
            c, d = (horizontal[1] - origin[1]) / 100, (vertical[1] - origin[1]) / 100
            determinant = a * d - b * c
            dx, dy = point[0] - origin[0], point[1] - origin[1]
            x = (dx * d - dy * b) / determinant
            y = (dy * a - dx * c) / determinant
            return QtCore.QPoint(round(x / tool.ratio), viewport.height() - 1 - round(y / tool.ratio))

        def mouse(target, kind, point, button, buttons):
            event = QtGui.QMouseEvent(
                kind, QtCore.QPointF(point), QtCore.QPointF(target.mapToGlobal(point)),
                button, buttons, QtCore.Qt.NoModifier,
            )
            app.sendEvent(target, event)

        def left_click(target, point):
            mouse(target, QtCore.QEvent.MouseButtonPress, point, QtCore.Qt.LeftButton, QtCore.Qt.LeftButton)
            mouse(target, QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.LeftButton, QtCore.Qt.NoButton)

        def click(point, no_preselection=False):
            pos = local(point)
            assert viewport.rect().contains(pos), (point, pos, viewport.rect())
            QtGui.QCursor.setPos(viewport.mapToGlobal(pos))
            mouse(viewport, QtCore.QEvent.MouseMove, pos, QtCore.Qt.NoButton, QtCore.Qt.NoButton)
            wait(70)
            result.setdefault("clicks", []).append({
                "at": point, "preselected": toolbase.preselected_subs(sk),
            })
            if no_preselection:
                Gui.Selection.clearPreselection()
                assert not toolbase.preselected_subs(sk)
            left_click(viewport, pos)
            wait(100)

        click((11, 0), no_preselection=missing_preselection)
        result['after_pick']=list(tool.events)
        if tool.indexes:
            deadline = time.monotonic() + 2

            def modify():
                for widget in app.topLevelWidgets():
                    if widget.isVisible() and widget.objectName()=='SketcherModifyBox':
                        edit=widget.line_edit()
                        if edit is not None:
                            edit.setText('38 mm')
                            check=widget.check
                            left_click(check, check.rect().center())
                            result['modify_used']=True
                            return
                if time.monotonic() < deadline:
                    QtCore.QTimer.singleShot(50, modify)
            QtCore.QTimer.singleShot(80,modify)
            click((10,-5))
            result['after_place']=list(tool.events)
            app.sendEvent(viewport, QtGui.QKeyEvent(
                QtCore.QEvent.KeyPress, QtCore.Qt.Key_Escape, QtCore.Qt.NoModifier
            ))
            wait(100)
        result['constraint_count']=sk.ConstraintCount
        result['length']=sk.Geometry[0].length()
        result['placed']=tool.placed
        result['active']=toolbase.active() is tool
        assert result["constraint_count"] == 1 and abs(result["length"] - 38) < 1e-7, result
        assert result["modify_used"] and not result["active"], result
        return result
    finally:
        try:
            if tool is not None and toolbase.active() is tool:
                tool.end()
            if doc is not None and doc.Name in App.listDocuments():
                App.closeDocument(doc.Name)
        finally:
            QtGui.QCursor.setPos(cursor)


if __name__ == "__main__":
    print(main())
    print(main(missing_preselection=True))
