"""Developer tool: end a test run at once with its exit code.

The test files used os._exit (Qt's normal shutdown after offscreen tests can hang). On Windows os._exit still runs
every library's own shutdown code, and Qt's offscreen platform sometimes crashes there (an access violation AFTER
every test has passed and the result is printed; seen on the development PC, also on the code before the 2026-11-05 runs),
which turned a passing run into a failing exit code. TerminateProcess skips that shutdown code. The app itself does
not use this: it exits normally."""

import os
import sys


def hard_exit(code: int) -> None:
    sys.stdout.flush()
    sys.stderr.flush()
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k32.TerminateProcess(k32.GetCurrentProcess(), int(code))
    os._exit(code)
