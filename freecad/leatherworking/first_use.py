"""Contextual first-use guidance for the Leatherworking workbench."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

from .commands import _selected_pattern_source


class FirstUseGuideController:
    """Wait for a document before opening FreeCAD's document-bound task UI."""

    def __init__(self):
        self._guide = None
        App.addDocumentObserver(self)
        self._show_if_document_is_open()

    def slotCreatedDocument(self, *args):
        self._show_if_document_is_open()

    def slotActivateDocument(self, *args):
        self._show_if_document_is_open()

    def _show_if_document_is_open(self):
        if self._guide is not None or App.ActiveDocument is None:
            return
        self._guide = FirstPatternGuide()
        Gui.Control.showDialog(self._guide)


class FirstPatternGuide:
    """Keep the native Tasks panel focused on the current document state."""

    def __init__(self):
        self.form = QtGui.QWidget()
        layout = QtGui.QVBoxLayout(self.form)
        self.heading = QtGui.QLabel("Create your first pattern")
        self.message = QtGui.QLabel()
        self.message.setWordWrap(True)
        self.create_button = QtGui.QPushButton("Create Pattern")
        self.create_button.clicked.connect(self._create_pattern)
        layout.addWidget(self.heading)
        layout.addWidget(self.message)
        layout.addWidget(self.create_button)
        layout.addStretch(1)
        self._closed = False
        Gui.Selection.addObserver(self)
        App.addDocumentObserver(self)
        self.refresh()

    def getStandardButtons(self):
        return QtGui.QDialogButtonBox.NoButton

    def refresh(self, *args):
        if self._closed:
            return
        if App.ActiveDocument is None:
            self.message.setText("Open or create a document, then create a sketch or select planar geometry.")
            self.create_button.setEnabled(False)
        elif _selected_pattern_source(Gui) is None:
            self.message.setText(
                "Create a sketch in Sketcher, or select one sketch or planar face in the model."
            )
            self.create_button.setEnabled(False)
        else:
            self.message.setText("A pattern source is selected in the active document.")
            self.create_button.setEnabled(True)

    def addSelection(self, *args):
        self.refresh()

    def removeSelection(self, *args):
        self.refresh()

    def clearSelection(self, *args):
        self.refresh()

    def setSelection(self, *args):
        self.refresh()

    def slotActivateDocument(self, *args):
        self.refresh()

    def slotCreatedDocument(self, *args):
        self.refresh()

    def slotDeletedDocument(self, *args):
        self.refresh()

    def _create_pattern(self):
        if not self.create_button.isEnabled() or _selected_pattern_source(Gui) is None:
            self.refresh()
            return
        self._detach()
        Gui.Control.closeDialog()
        Gui.runCommand("Leatherworking_CreatePattern")

    def clicked(self, button):
        if button == QtGui.QDialogButtonBox.Close:
            self._detach()

    def accept(self):
        self._detach()

    def reject(self):
        self._detach()

    def _detach(self):
        if self._closed:
            return
        self._closed = True
        try:
            Gui.Selection.removeObserver(self)
        except Exception:
            pass
        try:
            App.removeDocumentObserver(self)
        except Exception:
            pass
