"""What differs between Windows and macOS, behind one set of functions (the interface is in base.py).

    from studio.platform import current as os_layer
    os_layer.open_path(folder)

`current` is studio.platform.windows on Windows and studio.platform.mac on macOS. Everything else in the app calls
these functions and never asks which system it runs on. The macOS module loads its system libraries only when a
function is called, so it can be imported (and checked by the tests) on Windows too.
"""

import sys

if sys.platform == "darwin":
    from . import mac as current
else:
    from . import windows as current

__all__ = ["current"]
