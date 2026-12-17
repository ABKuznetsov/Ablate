"""Use the same trusted builder for both recipe examples."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from examples.median_background import build as shared
finally:
    sys.path.pop(0)


def build(out: Path) -> Path:
    return shared.build(out, "hampel-filter", folder=Path(__file__).parent)


if __name__ == "__main__":
    shared.main("hampel-filter", Path(__file__).parent)
