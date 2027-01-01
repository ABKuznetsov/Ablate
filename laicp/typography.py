"""Default typeface for scientific figures, tables and PlotBook reports."""
from functools import lru_cache
from pathlib import Path

FONT = "Carlito"
SERIF = "Liberation Serif"
REPORT_FONTS = {
    FONT: ("Современный · Carlito", "Modern · Carlito"),
    SERIF: ("Академический · Liberation Serif", "Academic · Liberation Serif"),
}
SVG_FAMILY = FONT + ", DejaVu Sans, sans-serif"


@lru_cache(maxsize=1)
def font_files():
    """Resolve real paths only on GUI startup, including for a mounted Windows Shell."""
    from . import components
    if not hasattr(components, "SHELL_FONTS"):
        return ()  # Legacy Windows host with a Python-only Shell.
    from .components import ROOT, SHELL_FONTS
    directory = ROOT / "laicp" / "fonts"
    archive = Path(__file__).parent.parent
    if archive.suffix == ".whl" and archive.is_file():
        from .components import SHELL_FONT_ASSETS
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        import atexit
        with ZipFile(archive) as wheel:
            if SHELL_FONT_ASSETS.issubset(wheel.namelist()):
                # The host verifies the wheel and every RECORD entry before mount.
                private = TemporaryDirectory(prefix="ablate-fonts-", ignore_cleanup_errors=True)
                atexit.register(private.cleanup)
                directory = Path(private.name)
                for member in SHELL_FONT_ASSETS:
                    (directory / Path(member).name).write_bytes(wheel.read(member))
    return tuple(directory / name for name in SHELL_FONTS)


def register_tk_fonts():
    """Make bundled fonts visible only to this Tk process, before Tk loads fonts."""
    import sys
    if sys.platform not in ("darwin", "win32"):
        return
    import ctypes as ct
    try:
        if sys.platform == "win32":
            import atexit
            for path in font_files():
                if ct.windll.gdi32.AddFontResourceExW(str(path), 0x10, None):  # FR_PRIVATE
                    atexit.register(ct.windll.gdi32.RemoveFontResourceExW, str(path), 0x10, None)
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
        for path in font_files():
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
