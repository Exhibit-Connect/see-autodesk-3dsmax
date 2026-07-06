"""Test-suite bootstrap.

The transport client (src/max_client.py) binds Win32 kernel32 through
ctypes.WinDLL at import time, which only exists on Windows. The server itself
is Windows-only (3ds Max), but the pure-Python logic in the tool modules is
unit-tested on any OS: this installs a minimal WinDLL stub on non-Windows
machines so ``src.*`` can be imported. Every test mocks the client, so no
real pipe/TCP call is ever attempted; if one is, the stub raises
ConnectionError (which MaxClient already treats as "bridge unavailable").

Run the suite from the repo root with:  python -m unittest discover -s tests -t .
"""

import ctypes

if not hasattr(ctypes, "WinDLL"):  # non-Windows test environments only

    class _StubWin32Function:
        restype = None
        argtypes = None

        def __call__(self, *args, **kwargs):
            raise ConnectionError("Win32 named pipes are unavailable on this platform")

    class _StubWinDLL:
        def __init__(self, *args, **kwargs):
            pass

        def __getattr__(self, name):
            fn = _StubWin32Function()
            setattr(self, name, fn)
            return fn

    ctypes.WinDLL = _StubWinDLL
