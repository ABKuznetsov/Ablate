"""Public entry point for third-party desktop interpreters."""
from .application import API_VERSION, Application, report
from .frontend import ActionError, ActionRequest, FrontendCapabilities, StatePatch

Desktop = Application
__all__ = ["API_VERSION", "Desktop", "ActionError", "ActionRequest", "FrontendCapabilities", "StatePatch",
           "report", "bind_reports"]


def bind_reports(spec, commands, show):
    for key, action in spec["actions"].items():
        if "report" in action:
            commands[key] = lambda item=action: show(item)

