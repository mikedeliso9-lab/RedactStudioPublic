"""Small helpers for exposing Python values to QML."""

import sys

from PySide6.QtCore import Property


def qprop(kind, name, notify, default=None, readonly=False):
    """A Qt property stored in self._<name>, announced by the class's signal called `notify` (a name: the signal
    must be defined earlier in the same class body). Setting it from QML emits the signal when it changes."""
    attr = "_" + name
    signal = sys._getframe(1).f_locals[notify]

    def get(self):
        return getattr(self, attr, default)

    def set_(self, value):
        if getattr(self, attr, default) == value:
            return
        setattr(self, attr, value)
        getattr(self, notify).emit()

    if readonly:
        return Property(kind, get, notify=signal)
    return Property(kind, get, set_, notify=signal)


def setp(obj, name, value, signal):
    """Set obj._<name> and emit signal if it changed (for read-only properties)."""
    if getattr(obj, "_" + name, None) != value:
        setattr(obj, "_" + name, value)
        signal.emit()
