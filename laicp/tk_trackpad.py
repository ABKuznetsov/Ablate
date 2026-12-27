"""Forward local AppKit gestures over the active Tk plot in the macOS bundle."""
import ctypes as ct
from tkinter import TclError

from .core_loader import ROOT


_LIBRARY = ROOT.parent / "Frameworks" / "AblateTrackpad.dylib"
_Callback = ct.CFUNCTYPE(ct.c_int, *(ct.c_double,) * 5, ct.c_int)


def attach(canvas, trackpad, library=None):
    if library is None:
        if ROOT.name != "Resources" or ROOT.parent.name != "Contents":
            return False
        library = _LIBRARY
    try:
        bridge = ct.CDLL(str(library))
    except OSError:
        return False
    bridge.AblateWatchZoom.argtypes = [_Callback]
    bridge.AblateWatchZoom.restype = ct.c_void_p
    bridge.AblateStopZoom.argtypes = [ct.c_void_p]
    bridge.AblateStopZoom.restype = None

    @_Callback
    def receive(x, y, dx, dy, zoom, smart):
        try:
            if canvas.winfo_containing(round(x), round(y)) is not canvas:
                return False
            return trackpad(x-canvas.winfo_rootx(), y-canvas.winfo_rooty(),
                            dx=dx, dy=dy, magnify=zoom, smart=bool(smart))
        except (TclError, KeyError):
            return False

    token = bridge.AblateWatchZoom(receive)
    if not token:
        return False

    # The Tk binding keeps the callback alive until the monitor is removed.
    def detach(event, callback=receive):
        bridge.AblateStopZoom(token)

    canvas.bind("<Destroy>", detach, add="+")
    return True
