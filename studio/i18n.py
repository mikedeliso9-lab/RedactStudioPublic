"""Translation-ready text. Every sentence the app shows from Python goes through tr(), the same way QML uses qsTr():
English only for now (no translator is installed, so tr() gives the text back unchanged). Values go in as named
{placeholders}, so a translation can put them in another order."""

from PySide6.QtCore import QCoreApplication

CONTEXT = "RedactStudio"


def tr(text, **values):
    """The text in the user's language (English for now), with {name} placeholders filled in."""
    out = QCoreApplication.translate(CONTEXT, text)
    return out.format(**values) if values else out
