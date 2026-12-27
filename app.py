"""Ablate. First launch offers Qt through a verified plugin. Tk works offline."""
import sys
import traceback
from pathlib import Path


def main():
    return launch_desktop()


def launch_desktop(check_qt=None):
    args = sys.argv[1:]
    cli = args[:1] == ["--cli"]
    if cli or any(arg.partition("=")[0] == "--view" for arg in args):
        from laicp.cli import main as command
        return command(args[1:] if cli else args)
    from laicp import components, shell_plugins
    if components.INSTALLED and not {"--safe-tk", "--safe-qt"}.intersection(args):
        from laicp.first_run import setup
        status = setup(args)
        if status is not None:
            return status
    paths = [Path(arg) for arg in args if arg not in ("--safe-qt", "--safe-tk")]
    if "--safe-tk" in args:
        return shell_plugins.launch(paths, builtin=True)
    try:
        if "--safe-qt" in args:
            from laicp import qt_plugin
            return qt_plugin.launch(paths, qt_plugin.bundled_pin(), check_qt)
        return shell_plugins.launch(paths, check_qt=check_qt)
    except Exception:
        if sys.stderr:
            traceback.print_exc()
        if shell_plugins.preference() == "tk" and "--safe-qt" not in args:
            if not isinstance(sys.exc_info()[1], (OSError, ValueError, KeyError)):
                raise
        return shell_plugins.launch(paths, builtin=True, fallback=True)


if __name__ == "__main__":
    sys.exit(main())
