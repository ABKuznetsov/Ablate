"""Regression at the former project and plugin boundary."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def rejects(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("Invalid input accepted")


with tempfile.TemporaryDirectory() as tmp:
    os.environ["ABLATE_SCI_ROOT"] = os.environ["ABLATE_LOCAL_DATA_DIR"] = tmp
    from laicp import protocol, sci_contracts
    from laicp.session import Session
    from laicp.file_io import write_file

    saved = dict(template=protocol.template(), scope="series", count=2001)
    protocol.validate_saved(saved)
    for count in (0, -1, True):
        rejects(protocol.validate_saved, dict(saved, count=count))

    data = dict(channels=["Ca44"], records=[
        dict(role="sample", kind="spot", trace=i, time_s=None, ppm={"Ca44": 2.5})
        for i in range(2001)
    ])
    assert sci_contracts.validate_input("quality", data) == 2001
    rejects(sci_contracts.validate_input, "quality", data, 2000)
    data["records"][-1]["trace"] = -1
    rejects(sci_contracts.validate_input, "quality", data)

    session = Session.demo()
    settings = session.analysis.settings
    # Keep the original traces and add separate intervals on a sample.
    items = list(settings["items"])
    items.extend(dict(items[1], name=f"Sample {i}") for i in range(2001 - len(items)))
    session.edit(dict(settings, items=items, protocol=saved))
    path = Path(tmp) / "large.acf"
    session.save_project(path, write_file)
    restored = Session()
    restored.load_path(path)
    assert len(restored.analysis.items) == 2001
    assert restored.analysis.settings["protocol"] == saved
