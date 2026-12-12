# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Light / Dark choice on FreeCAD's first-start page picks the FreeWorks theme.

FreeCAD's Start page opens with a Theme row (FreeCAD Light, FreeCAD Dark) on a new profile and
again under "Open First Start Setup". Those buttons only apply FreeCAD's own preference pack, which
the look overrides at the next start. Here they are named after FreeWorks, show the FreeWorks theme
that is on, and a click switches the FreeWorks theme (style.set_theme) right after FreeCAD's pack
is applied, so the panes, the 3D view and the sketch colours follow at once.
"""
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import paths, style

WIDGET = "ThemeSelectorWidget"
HOOKED = "swFreeWorksTheme"
# FreeCAD's button text (in English, or the translation) -> the FreeWorks theme
BUTTONS = (("FreeCAD Light", "Light"), ("FreeCAD Dark", "Dark"))
_timer = None
_fallback = None


def _translated(text):
    return QtWidgets.QApplication.translate("StartGui::ThemeSelectorWidget", text, "Visual theme name")


def _theme_of(button):
    """The FreeWorks theme a Start page button stands for, or None (Classic, or not a theme)."""
    hooked = button.property(HOOKED)
    if hooked:
        return hooked
    text = button.text()
    for label, theme in BUTTONS:
        if text in (label, _translated(label)):
            return theme
    return None


def _picked(theme):
    if theme == "Dark" and style.theme_name() == "AMOLED":
        theme = "AMOLED"        # AMOLED is the dark look too: a Dark pick keeps it
    try:
        from . import themeoptions
        if themeoptions._live_shell() is not None:
            style.set_theme(theme)
        else:
            # the classic interface is up: kept for the next time the look is switched on
            store = paths.params()
            store.SetString(style.THEME_SETTING, theme)
            store.SetInt(style.SCENE_SETTING, -1)
    except Exception as error:
        App.Console.PrintWarning("FreeCAD: theme from the Start page not applied: %s\n" % error)


def _show_current(buttons):
    on = style.theme_name()
    # AMOLED is the dark look too
    on = "Dark" if on == "AMOLED" else on
    for button, theme in buttons:
        if theme == on and not button.isChecked():
            button.setChecked(True)


def _hook(widget):
    buttons = []
    for button in widget.findChildren(QtWidgets.QToolButton):
        theme = _theme_of(button)
        if theme is None:
            continue
        buttons.append((button, theme))
        if button.property(HOOKED):
            continue
        button.setProperty(HOOKED, theme)
        button.clicked.connect(lambda checked=False, t=theme: _picked(t))
    for button, theme in buttons:
        # FreeCAD names them again when the language changes
        name = "FreeCAD " + theme
        if button.text() != name:
            button.setText(name)
    _show_current(buttons)
    return bool(buttons)


def _scan():
    mw = Gui.getMainWindow()
    if mw is None:
        return
    for widget in mw.findChildren(QtWidgets.QWidget, WIDGET):
        try:
            if widget.isVisible() or not widget.property(HOOKED):
                if _hook(widget):
                    widget.setProperty(HOOKED, True)
        except Exception as error:
            App.Console.PrintLog("FreeCAD: Start page theme row: %s\n" % error)


def _schedule_scan(*args):
    if _timer is not None and not _timer.isActive():
        _timer.start(0)


def _theme_row_event(widget, _event):
    if isinstance(widget, QtWidgets.QWidget) and widget.objectName() == WIDGET:
        _schedule_scan()
    return False


def install():
    """Update the Start page when its theme row appears or changes."""
    global _timer, _fallback
    if _timer is not None:
        return
    from . import pmevents
    _timer = QtCore.QTimer(Gui.getMainWindow())
    _timer.setSingleShot(True)
    _timer.timeout.connect(_scan)
    # Some FreeCAD builds do not deliver application filters during startup.
    # Keep a slower discovery pass for a theme row whose events were missed.
    _fallback = QtCore.QTimer(Gui.getMainWindow())
    _fallback.timeout.connect(_schedule_scan)
    _fallback.start(2800)
    pmevents.hook("firststart-theme", (QtCore.QEvent.Show, QtCore.QEvent.LanguageChange,
                                      QtCore.QEvent.ChildAdded), _theme_row_event)
    style.signals.theme_changed.connect(_schedule_scan)
    _schedule_scan()
