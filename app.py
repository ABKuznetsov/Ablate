"""Ablate. First launch offers Qt through a verified plugin. Tk works offline."""
import sys
import traceback
from pathlib import Path


def main():
    return launch_desktop()


def launch_desktop(check_qt=None):
    if sys.argv[1:2] == ["--cli"]:
        from laicp.cli import main as command
        return command(sys.argv[2:])
    if "--view" in sys.argv[1:] or any(v.startswith("--view=") for v in sys.argv[1:]):
        from laicp.cli import main as portable
        return portable()
    from laicp import components, shell_plugins
    if components.INSTALLED and not {"--safe-tk", "--safe-qt"}.intersection(sys.argv[1:]):
        from laicp.first_run import setup
        status = setup(sys.argv[1:])
        if status is not None:
            return status
    paths = [Path(arg) for arg in sys.argv[1:] if arg not in ("--safe-qt", "--safe-tk")]
    if "--safe-tk" in sys.argv[1:]:
        return shell_plugins.launch(paths, builtin=True)
    try:
        if "--safe-qt" in sys.argv[1:]:
            from laicp import qt_plugin
            return qt_plugin.launch(paths, qt_plugin.bundled_pin(), check_qt)
        return shell_plugins.launch(paths, check_qt=check_qt)
    except Exception:
        if sys.stderr:
            traceback.print_exc()
        if shell_plugins.preference() == "tk" and "--safe-qt" not in sys.argv[1:]:
            if not isinstance(sys.exc_info()[1], (OSError, ValueError, KeyError)):
                raise
        return shell_plugins.launch(paths, builtin=True, fallback=True)


if __name__ == "__main__":
    sys.exit(main())
