"""An alternative interpreter. Serialize a whole presentation for a non-Qt client."""
import argparse
import json
from pathlib import Path
import sys

from .session import Session
from .ui_schema import availability
from .shell import Shell, View, compose


class JsonInterpreter:
    def __init__(self, shell: Shell, view: View):
        self.shell, self.view = shell, view

    def component(self, node, children):
        a = self.shell.session.analysis
        i = self.view.index if a.items else None
        value = dict(node)
        if children:
            value["children"] = children
        if node["type"] == "commands":
            value["state"] = availability(self.shell.session, spec=node["ui"], index=i or 0)
        if node["type"] == "tree":
            value.update(selected=i, rows=[dict(index=j, name=s["name"], role="reference" if j in a.references else s.get("role","sample"),
                                                kind=s["kind"], comparison=bool(s.get("comparison")), source=a.trace(j)["source"])
                                            for j, s in enumerate(a.items)])
        if node["type"] == "form":
            value.update(item=a.items[i] if a.items else None, calibration=a.cal,
                         windows=self.shell.window_info(i) if a.items else {},
                         drift=a.settings.get("drift", {}))
        if node["type"] == "plot":
            value["data"] = self.shell.chart(self.view) if a.items else None
            if a.items and self.view.mode == "timeline":
                lines = value["data"]["series"]
                value["data"]["series"] = {k: list(row) for k, row in lines.items()}
        if node["type"] == "table":
            value["rows"] = a.results(i) if a.items and not a.items[i].get("unmarked") else {}
            value["regions"] = self.shell.regions()
        if node["type"] == "column":
            value.update(version=1, revision=self.shell.session.history.revision, demo=a.raw["demo"])
        return value


def main():
    parser = argparse.ArgumentParser(description="Снимок интерфейса в JSON без Qt")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("project", type=Path, nargs="?")
    source.add_argument("--demo", action="store_true", help="Открыть синтетическую демосерию")
    parser.add_argument("--index", type=int, help="Номер записи от 1")
    parser.add_argument("--mode", choices=("raw", "net", "ratio", "ppm", "fft", "timeline", "trend"), default="raw")
    parser.add_argument("--separate", action="store_true", help="Показать каждый изотоп отдельно")
    parser.add_argument("--channel")
    source.add_argument("--layout", action="store_true", help="Разметка оболочки без данных и состояний проекта")
    source.add_argument("--active-layout", action="store_true", help="Разметка с разрешёнными плагинами профиля")
    args = parser.parse_args()
    if args.layout or args.active_layout:
        from . import ui_schema
        from .composition import layout_plan
        layouts = ()
        if args.active_layout:
            from . import extensions
            layouts = ui_schema.enabled_layouts(extensions.controller())
        with ui_schema.use_layouts(layouts):
            tree = layout_plan()
        sys.stdout.buffer.write(json.dumps(tree, ensure_ascii=False, indent=2).encode("utf-8"))
        return
    client = Shell(Session.demo()) if args.demo else Shell()
    try:
        if args.project:
            client.session.load_path(args.project)
        i = args.index - 1 if args.index is not None else 0
        a = client.session.analysis
        if not a.items and (args.index is not None or args.channel is not None):
            parser.error("В проекте нет измерений. Откройте проект с данными или укажите --demo.")
        if a.items and not 0 <= i < len(a.items):
            parser.error("Номер за пределами серии.")
        channels = tuple(a.trace(i)["channels"]) if a.items else ()
        if args.channel and args.channel not in channels:
            parser.error("Неизвестный канал.")
        view = View(i, args.channel or next(iter(channels), ""), (args.channel,) if args.channel else channels, args.mode,
                    separate=args.separate)
        doc = compose(JsonInterpreter(client, view))
        sys.stdout.buffer.write(json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
