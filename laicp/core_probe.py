"""Unprivileged SDK preflight. Run with the Sci interpreter in isolated mode."""
import hashlib
from pathlib import Path
import sys


def main():
    wheel = Path(sys.argv[1]).resolve(strict=True)
    if hashlib.sha256(wheel.read_bytes()).hexdigest() != sys.argv[2]:
        raise ValueError("Повреждён проверяемый пакет.")
    sys.path.insert(0, str(wheel))
    import scientific_core
    from scientific_core.sdk import API_VERSION
    if API_VERSION != 1 or not scientific_core.__file__.startswith(str(wheel)):
        raise ValueError("Нужен Scientific Core SDK 1.")
    sys.path.insert(1, str(Path(__file__).resolve().parents[1]))
    from laicp import components
    if len(sys.argv) > 3:
        key, candidate, digest = sys.argv[3:]
        path = Path(candidate)
        components.mount(key, (path, components.inspect(key, path, digest)))
    from app import application
    from laicp.composition import layout_plan
    from laicp.history import History
    from laicp.session import Session
    from laicp.window import Workbench  # Check the GUI import without starting Qt.
    if not application or not Workbench or not layout_plan():
        raise ValueError("Не удалось собрать интерфейс.")
    session = Session()
    session.load(sys.stdin.buffer.read())
    before = session.history.settings
    changed = session.history.settings
    changed["name"] = "Проверка Scientific Core"
    session.edit(changed)
    session.undo()
    if session.history.settings != before:
        raise ValueError("Не удалось отменить изменение.")
    session.redo()
    saved = session.history.dump()
    restored = History.load(saved)
    if restored.settings != changed or restored.raw != session.raw:
        raise ValueError("Не удалось прочитать ACF.")
    if not session.export("xlsx", 1, "Sr88").startswith(b"PK"):
        raise ValueError("Не удалось экспортировать Excel.")
    sys.stdout.buffer.write(saved)


if __name__ == "__main__":
    main()
