"""Build the offline periodic table as a data-only, independently replaceable wheel."""
from hashlib import sha256
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.0"


def main():
    sys.path.insert(0, str(ROOT))
    from examples.median_background.build import build
    with tempfile.TemporaryDirectory() as tmp:
        wheel = build(Path(tmp), identifier="periodic-table", version=VERSION, folder=ROOT / "examples/periodic_table")
        data = wheel.read_bytes()
        dest = ROOT / "Plugins/periodic-table"
        for path in (dest, ROOT / "installer/output"):
            path.mkdir(exist_ok=True, parents=True)
            (path / wheel.name).write_bytes(data)
        digest = sha256(data).hexdigest()
        (dest / "bundled.txt").write_bytes(f"{VERSION} {digest}\n".encode("ascii"))
        print(wheel.name, digest)


if __name__ == "__main__":
    main()
