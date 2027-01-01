"""Default typeface for scientific figures, tables and PlotBook reports."""
from pathlib import Path

FONT = "Carlito"
SERIF = "Liberation Serif"
REPORT_FONTS = {
    FONT: ("Современный · Carlito", "Modern · Carlito"),
    SERIF: ("Академический · Liberation Serif", "Academic · Liberation Serif"),
}
SVG_FAMILY = FONT + ", DejaVu Sans, sans-serif"
FONT_FILES = tuple(Path(__file__).with_name("fonts") / name
                   for name in ("Carlito-Regular.ttf", "Carlito-Bold.ttf",
                                "LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf",
                                "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"))


def register_tk_fonts():
    """Make bundled fonts visible only to this Tk process, before Tk loads fonts."""
    import sys
    if sys.platform not in ("darwin", "win32"):
        return
    import ctypes as ct
    try:
        if sys.platform == "win32":
            for path in FONT_FILES:
                ct.windll.gdi32.AddFontResourceExW(str(path), 0x10, None)  # FR_PRIVATE
            return

        import os
        cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        core = ct.CDLL("/System/Library/Frameworks/CoreText.framework/CoreText")
        url_for_path = cf.CFURLCreateFromFileSystemRepresentation
        url_for_path.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_long, ct.c_ubyte]
        url_for_path.restype = ct.c_void_p
        cf.CFRelease.argtypes = [ct.c_void_p]
        cf.CFRelease.restype = None
        register = core.CTFontManagerRegisterFontsForURL
        register.argtypes = [ct.c_void_p, ct.c_uint32, ct.c_void_p]
        register.restype = ct.c_ubyte
        for path in FONT_FILES:
            data = os.fsencode(path)
            url = url_for_path(None, data, len(data), False)
            if url:
                try:
                    register(url, 1, None)  # kCTFontManagerScopeProcess
                finally:
                    cf.CFRelease(url)
    except (AttributeError, OSError):
        # A platform without the native font API can still use Tk's font matching.
        return
