"""Pictures on screen, in memory only (never written to disk).

FrameSource: one picture channel ("main" = the hidden picture, "reveal" = the original during Hold to reveal).
Python puts a BGR numpy array in with show(); QML shows it with an Image whose source is the channel's url.
Frames: the image provider (image://frames/<channel>/<serial>) that hands QML the newest picture of a channel. Qt
calls it on the interface thread and uploads the texture in C++, so Python never runs on the render thread.

Thumbs: an image provider (image://thumbs/<id>) for small pictures (Recent, Media, the queue).
"""

import threading

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider

from .qtutil import qprop, setp


def qimage_from_bgr(array):
    """A QImage with its own copy of a BGR numpy array's pixels."""
    array = np.ascontiguousarray(array)
    h, w = array.shape[:2]
    image = QImage(w, h, QImage.Format.Format_BGR888)
    target = np.frombuffer(image.bits(), np.uint8).reshape(h, image.bytesPerLine())
    target[:, : w * 3] = array.reshape(h, w * 3)
    return image


class FrameSource(QObject):
    changed = Signal()
    url = qprop(str, "url", "changed", "", readonly=True)
    sourceWidth = qprop(int, "sourceWidth", "changed", 0, readonly=True)
    sourceHeight = qprop(int, "sourceHeight", "changed", 0, readonly=True)

    def __init__(self, name):
        super().__init__()
        self.name = name
        self.image = None
        self.serial = 0
        self._url = ""
        self._sourceWidth = self._sourceHeight = 0
        self.lock = threading.Lock()

    def show(self, picture):
        """Put a picture (a BGR numpy array, or a QImage made already) on screen (interface thread)."""
        image = picture if isinstance(picture, QImage) else qimage_from_bgr(picture)
        with self.lock:
            self.image = image
        self.serial += 1
        self._sourceWidth, self._sourceHeight = image.width(), image.height()
        setp(self, "url", f"image://frames/{self.name}/{self.serial}", self.changed)

    @Slot()
    def clear(self):
        """Remove the picture at once (Hold to reveal: the original goes, never fades)."""
        with self.lock:
            self.image = None
        setp(self, "url", "", self.changed)


class Frames(QQuickImageProvider):
    def __init__(self, *sources):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.sources = {s.name: s for s in sources}

    def requestImage(self, key, size, requested):
        source = self.sources.get(key.split("/")[0])
        image = None
        if source is not None:
            with source.lock:
                image = source.image
        if image is None:
            image = QImage(1, 1, QImage.Format.Format_RGB888)
            image.fill(0)
        return image


class Thumbs(QQuickImageProvider):
    """image://thumbs/<id>: small pictures kept in memory."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._lock = threading.Lock()
        self._images = {}

    def put(self, key, array):
        image = qimage_from_bgr(array)
        with self._lock:
            self._images[key] = image

    def drop(self, key):
        with self._lock:
            self._images.pop(key, None)

    def drop_prefix(self, prefix):
        """Every picture whose key starts with prefix (a closed file's)."""
        with self._lock:
            for key in [k for k in self._images if k.startswith(prefix)]:
                del self._images[key]

    def requestImage(self, key, size, requested):
        with self._lock:
            image = self._images.get(key.split("?")[0])
        if image is None:
            image = QImage(1, 1, QImage.Format.Format_RGB888)
            image.fill(0)
        if requested is not None and requested.isValid() and requested.width() > 0 and requested.height() > 0:
            return image.scaled(
                requested, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
            )
        return image
