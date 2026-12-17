"""Keep project archives portable, including on non-Windows hosts."""
import ntpath


if hasattr(ntpath, "isreserved"):
    reserved = ntpath.isreserved
else:  # Python 3.11–3.12
    from pathlib import PureWindowsPath

    def reserved(name):
        return PureWindowsPath(name).is_reserved()
