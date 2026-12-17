"""Ablate, local LA-ICP-MS processing."""
import sys
from .core_loader import ROOT, VENDOR, select

# A source checkout can bootstrap the SDK or use the standalone numerics
# without a wheel. Installed copies always require a verified private SDK.
CORE_VERSION = ""
CORE_WARNING = ""
if (ROOT / "launcher" / "programdata.flag").is_file() or any(VENDOR.glob("scientific_core-*.whl")):
    _selection = select()
    _wheel = _selection.selected.path(VENDOR)
    if "scientific_core" not in sys.modules:
        sys.path.insert(0, str(_wheel))
    CORE_VERSION = _selection.selected.version
    CORE_WARNING = _selection.warning

if (ROOT / "launcher/programdata.flag").is_file():
    from . import components
    components.mount("shell")
