"""Large table imports, natural order, failure and cancellation."""
import os
import sys
import tempfile
from concurrent.futures import CancelledError
from pathlib import Path

sys.path.insert(0, os.getcwd())
with tempfile.TemporaryDirectory() as tmp:
    os.environ["ABLATE_SCI_ROOT"] = os.environ["ABLATE_LOCAL_DATA_DIR"] = tmp
    from laicp.application import Application
    from laicp.project_io import project_input, TableImport

    folder = Path(tmp) / "tables"
    folder.mkdir()
    csv = "Time [Sec],Ca43,Sr88\n" + "".join(f"{i},{i+1},{i+2}\n" for i in range(48))
    total = int(sys.argv[1]) if len(sys.argv) > 1 else 501
    for i in range(total):
        (folder / f"s{i}.csv").write_text(csv)
    source = project_input([folder])
    app = Application()
    old = app.shell.session
    job = TableImport(app, source)
    try:
        session = job.future.result(timeout=90)
        assert job.completed == len(session.analysis.items) == total
        assert session.analysis.trace(10)["source"] == "s10.csv"
    finally:
        job.close()
    counts = []
    def cancel():
        if counts:
            raise CancelledError()
    try:
        source.load(progress=counts.append, checkpoint=cancel)
    except CancelledError:
        assert counts == [32]
    else:
        raise AssertionError("Cancellation ignored")
    (folder / "s40.csv").write_text("bad")
    job = TableImport(app, source)
    try:
        job.future.result(timeout=30)
    except ValueError as exc:
        assert "s40.csv" in str(exc)
    else:
        raise AssertionError("Invalid input accepted")
    finally:
        job.close()
    assert app.shell.session is old
    print(total, "files OK")
