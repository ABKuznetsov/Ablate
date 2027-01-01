"""Batch entry point for the same application contract as the desktop clients."""

import argparse
import json
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from .typography import FONT, REPORT_FONTS


_PANELS = ("raw", "net", "ratio", "ppm", "spots", "spots_ppm", "fft", "timeline", "trend")


def _panels(value):
    names = [s.strip() for s in value.split(",")]
    if not 1 <= len(names) + names.count("trend") <= 3 or any(s not in _PANELS for s in names):
        raise argparse.ArgumentTypeError("Выберите от одной до трёх панелей из " + ", ".join(_PANELS))
    return names


def _parser():
    p = argparse.ArgumentParser(
        prog="python -m laicp.cli", allow_abbrev=False,
        description="Обработка LA-ICP-MS без графического интерфейса. Без --out выводится только сводка JSON.")
    p.add_argument("inputs", nargs="*", type=Path,
                   help="Один проект .acf, эксперимент Iolite (.pxp, .rar, .zip), файлы CSV или каталог с CSV.")
    p.add_argument("--out", type=Path, help="Каталог для article.zip, файлов пакета и исходных таблиц iolite.xlsx при наличии.")
    p.add_argument("--plotbook", type=Path, metavar="PROJECT.pbf",
                   help="Отчёт по серии в PlotBook. При совпадении имени создаётся следующая версия.")
    p.add_argument("--plotbook-template", choices=("full","brief","profiles","geochemistry"),
                   help="Отчёт PlotBook. По умолчанию подробный (full).")
    p.add_argument("--plotbook-font", choices=tuple(REPORT_FONTS),
                   help=f"Шрифт графиков отчёта PlotBook. По умолчанию {FONT}.")
    p.add_argument("--force", action="store_true", help="Заменять одноимённые файлы результата.")
    p.add_argument("--view", type=Path, help="Сохранить исходные сигналы в новый автономный HTML или SVG.")
    p.add_argument("--view-scope", choices=("signal", "series"), default="signal",
                   help="Для --view показать одно измерение или всю серию. По умолчанию одно измерение.")
    p.add_argument("--kind", choices=("auto", "spot", "profile"), default="auto", help="Тип измерений при импорте.")
    p.add_argument("--laser", type=float, help="Частота лазера для серии в Гц.")
    p.add_argument("--speed", type=float, help="Скорость сканирования в мкм/с.")
    p.add_argument("--index", type=int, help="Номер с 1 в порядке серии. По умолчанию первый образец.")
    p.add_argument("--channel", help="Канал рисунка и БПФ, например Cr52. По умолчанию первый канал.")
    p.add_argument("--panels", type=_panels, default="raw", help="До трёх панелей через запятую из " + ", ".join(_PANELS))
    p.add_argument("--width", type=int, choices=(85, 120, 180), default=180, help="Ширина SVG в мм.")
    p.add_argument("--lang", choices=("en", "ru"), default="en", help="Язык подписей рисунка.")
    p.add_argument("--log", action="store_true", help="Логарифмическая ось Y. Значения ≤ 0 скрываются.")
    p.add_argument("--background", choices=("mean", "median", "off"), help="Метод расчёта фона для серии.")
    p.add_argument("--despike", action=argparse.BooleanOptionalAction, help="Фильтр Хампеля для серии.")
    p.add_argument("--periods", type=int, choices=(0, 1, 3, 5, 10), help="Окно выбранного профиля в периодах лазера.")
    p.add_argument("--describe", action="store_true", help="Описание команд приложения в JSON.")
    p.add_argument("--check-examples", type=Path, metavar="SDK",
                   help="Выполнить примеры команд из распакованного SDK на демосерии и сравнить ответы.")
    p.add_argument("--example", metavar="COMMAND", help="С --check-examples выполнить сценарий до указанной команды.")
    p.add_argument("--demo", action="store_true", help="Работать с синтетической серией.")
    p.add_argument("--group-by", choices=("kind", "sample", "time"),
                   help="Добавить в сводку группы измерений по типу, образцу или времени.")
    p.add_argument("--workflow", type=Path, help="Выполнить команды JSON по порядку. Дефис означает stdin.")
    p.add_argument("--save-project", type=Path, help="Записать результат сценария в новый файл .acf.")
    p.add_argument("--read-only", action="store_true", help="Запретить команды редактирования в сценарии.")
    p.add_argument("--no-plots", action="store_true", help="Получать таблицы вместо графиков.")
    return p


def _load(args):
    from .session import Session
    from .project_io import project_input
    view_only = args.view and not args.out and not args.plotbook
    if args.demo:
        if args.inputs:
            raise ValueError("Выберите демосерию или входные файлы.")
        session = Session.demo()
    else:
        command = project_input(args.inputs)
        if command.kind == "project" and args.kind != "auto":
            raise ValueError("--kind задаёт тип при импорте. В проекте типы уже сохранены.")
        session = command.load(kind=args.kind, laser=args.laser, speed=args.speed, auto_mark=not view_only)
    a = session.analysis
    if not a.items:
        if any(value is not None for value in (args.out, args.view, args.plotbook, args.channel, args.index, args.laser,
                                               args.speed, args.background, args.despike, args.periods)):
            raise ValueError("В проекте нет измерений. Для расчёта или экспорта импортируйте данные.")
        return session, None, None
    index = (args.index - 1 if args.index is not None else
             next((i for i, s in enumerate(a.items)
                   if i not in a.references and s.get("role", "sample") == "sample"), 0))
    if not 0 <= index < len(a.items):
        raise ValueError(f"--index должен быть от 1 до {len(a.items)}.")
    channels = a.trace(index)["channels"]
    channel = args.channel if args.channel is not None else next(iter(channels))
    if channel not in channels:
        raise ValueError(f"Нет канала {channel}. Доступны " + ", ".join(channels))
    if view_only:
        return session, index, channel
    settings = session.history.settings
    for i, item in enumerate(settings["items"]):
        if args.laser is not None and args.laser != item["laser"]:
            item.update(laser=args.laser, periods=0)
        if args.speed is not None and item["kind"] == "profile":
            item["speed"] = args.speed
        if item.get("role") != "blank":
            if args.background is not None:
                from .analysis import set_background
                set_background(item, args.background)
            if args.despike is not None:
                item["despike"] = args.despike
            if i == index and args.periods is not None:
                item["periods"] = args.periods
        elif i == index and args.periods:
            raise ValueError("Усреднение профиля недоступно для холостой пробы.")
    if settings != a.settings:
        session.edit(settings)
    if args.periods:
        session.analysis.profile(index, args.periods)
    return session, index, channel


def _summary(session, index, channel, group_by=None):
    from .application import Application
    app = Application(session=session)
    a = session.analysis
    counts = dict(spot=0, profile=0, reference=0, blank=0)
    items = []
    report = dict(project=a.settings["name"], revision=session.history.revision, demo=a.raw["demo"],
                  count=len(a.items), counts=counts, selected=None, items=items)
    if group_by:
        from .groups import group_rows
        report["groups"] = [dict(key=key, title=title, indices=[i+1 for i in members])
                            for key, title, members in group_rows(a, group_by, {}, ())]
    if not a.items:
        return report
    for j, s in enumerate(a.items):
        role = "reference" if j in a.references else s.get("role", "sample")
        counts[s["kind"] if role == "sample" else role] += 1
        items.append(dict(index=j + 1, name=s["name"], file=a.trace(j)["source"], role=role, kind=s["kind"]))
    app.dispatch("select_measurement", index=index)
    item = a.items[index]
    fft = a.fft(index, channel)
    selected = dict(items[index], channel=channel, channels=list(a.trace(index)["channels"]),
                    laser_hz=item["laser"], speed_um_s=item["speed"] if item["kind"] == "profile" else None,
                    background=item.get("background", "mean") if item.get("role") != "blank" else None,
                    despike=item.get("despike", False), periods=item.get("periods", 0),
                    results=app.dispatch("results").get(channel) if app.enabled("results") else None,
                    fft={k: fft.get(k) for k in ("fs", "nyquist", "peak", "alias", "error")})
    if item.get("unmarked"):
        selected["status"] = "unmarked"
    report["selected"] = selected
    if "iolite" in a.raw:
        report["iolite"] = {name: dict(rows=len(rows) - 1, columns=len(rows[0]))
                            for name, rows in a.raw["iolite"].items()}
    return report


def _write(directory, package, force, iolite=None):
    with ZipFile(BytesIO(package)) as archive:
        extra = {"article.zip": package}
        if iolite is not None:
            extra["iolite.xlsx"] = iolite
        names = [*archive.namelist(), *extra]
        for name in names:
            if not name or Path(name).name != name or name in (".", ".."):
                raise ValueError("Недопустимое имя файла в пакете.")
            path = directory / name
            if path.is_dir() or (not force and (path.exists() or path.is_symlink())):
                raise ValueError(f"Уже существует {path}. Выберите новый каталог или укажите --force.")
        directory.mkdir(parents=True, exist_ok=True)
        # Finish and verify the whole package before replacing existing outputs.
        with TemporaryDirectory(dir=directory) as temp:
            for name in names:
                data = extra[name] if name in extra else archive.read(name)
                (Path(temp) / name).write_bytes(data)
            for name in names:
                target = directory / name
                staged = Path(temp) / name
                if force:
                    staged.replace(target)
                else:
                    with target.open("xb") as file:
                        file.write(staged.read_bytes())
        return names


def _portable_view(session, index, args):
    from laicp.display.web.svg import SvgRenderer
    from laicp.display.web.view import HtmlView
    from .presentation import raw_chart

    path = args.view
    if path.suffix.lower() not in (".html", ".svg"):
        raise ValueError("Для просмотра укажите имя нового файла .html или .svg.")
    model = raw_chart(session, index, timeline=args.view_scope == "series", log=args.log,
                      lang=args.lang, channel=args.channel)
    renderer = SvgRenderer()
    if path.suffix.lower() == ".html":
        body = HtmlView(renderer).present(model, lang=args.lang)
    else:
        body = renderer.render(model.plan(1160, 520, full=True), model, lang=args.lang)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        file.write(body)


def _workflow(args):
    from .session import Session
    from dataclasses import asdict
    from . import extensions, ui_schema
    from .application import Application
    from .frontend import ActionRequest, FrontendCapabilities
    if args.view or args.out or args.plotbook:
        raise ValueError("Выполняйте экспорт публикации отдельной командой.")
    if args.read_only and any(x is not None for x in (args.background, args.despike, args.periods, args.laser, args.speed)):
        raise ValueError("Изменения обработки запрещены в режиме чтения.")
    if args.describe and (args.workflow or args.save_project):
        raise ValueError("Вызовите --describe отдельно от сценария.")
    if args.save_project and (args.save_project.suffix.lower() != ".acf" or args.save_project.exists()):
        raise ValueError("Укажите новый файл .acf. Исходный проект останется без изменений.")
    session, index, _ = _load(args) if args.inputs or args.demo else (Session(), None, None)
    with ui_schema.use_layouts(ui_schema.enabled_layouts(extensions.controller())):
        app = Application(language=args.lang, session=session, read_only=args.read_only,
                          capabilities=FrontendCapabilities(plots=not args.no_plots))
    if index is not None:
        app.dispatch("select_measurement", index=index)
    if args.describe:
        return app.describe()
    initial = asdict(app.snapshot())
    raw = sys.stdin.read() if str(args.workflow) == "-" else args.workflow.read_bytes()
    steps = json.loads(raw)
    if type(steps) is not list:
        raise ValueError("Сценарий должен содержать список команд.")
    events, responses = [], []
    app.subscribe(lambda change: events.append(asdict(change)), initial=False)
    for number, step in enumerate(steps, 1):
        if (type(step) is not dict or "command" not in step or
                set(step) - {"command", "params", "expected_version"}):
            raise ValueError(f"Проверьте формат команды №{number}.")
        try:
            result = app.dispatch(ActionRequest(**step))
        except ValueError as exc:
            raise ValueError(f"Команда №{number} · {exc}") from exc
        responses.append(dict(command=step["command"], version=app.version, result=result))
    if args.save_project:
        with args.save_project.open("xb") as stream:
            session.write_project(stream)
    return dict(api=app.api, initial=initial, events=events, responses=responses)


def _check_examples(directory, command):
    from .application_contract import documents
    from .application_examples import MEMBER, replay
    from .frontend import API_VERSION
    from .sdk_check import _Check

    kit = _Check(directory)
    try:
        ui = kit.json("interface.json")["children"][0]["ui"]
        kit.registry(ui)
        contract = kit.json("application-contract.json")
        expected, _ = documents(ui, API_VERSION, contract["application_version"])
        if contract != expected:
            raise ValueError("Контракт команд в SDK не соответствует описанию интерфейса.")
        return replay(ui, contract, kit.json(MEMBER), command=command)
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"Повреждено описание примеров SDK · {exc}") from exc


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--record"]:
        from .acquisition import capture
        parser = argparse.ArgumentParser(description="Сохранить поток JSON Lines из stdin в новый проект.")
        parser.add_argument("--record", type=Path, required=True, help="Каталог журнала измерения.")
        parser.add_argument("--step", type=float, required=True, help="Шаг времени в секундах.")
        parser.add_argument("--name", required=True, help="Имя измерения.")
        parser.add_argument("--resume", action="store_true", help="Продолжить открытую ранее запись.")
        parser.add_argument("--project", type=Path, required=True, help="Путь к новому файлу .acf.")
        args = parser.parse_args(argv)
        try:
            capture(sys.stdin, args.record, args.project, step=args.step, name=args.name, resume=args.resume)
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            parser.error(str(error))
        return 0
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.group_by and (args.workflow or args.describe or args.check_examples or (args.view and not args.out)):
            parser.error("--group-by доступен для сводки проекта.")
        if args.plotbook_template and not args.plotbook:
            parser.error("Для --plotbook-template укажите --plotbook.")
        if args.plotbook_font and not args.plotbook:
            parser.error("Для --plotbook-font укажите --plotbook.")
        if args.check_examples:
            if (args.inputs or args.demo or args.describe or args.workflow or args.save_project
                    or args.out or args.view or args.plotbook or args.read_only or args.no_plots):
                raise ValueError("Запустите проверку примеров SDK отдельно от обработки проекта.")
            result = _check_examples(args.check_examples, args.example)
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
            return 0
        if args.example:
            raise ValueError("Для --example укажите --check-examples SDK.")
        if args.workflow or args.describe:
            print(json.dumps(_workflow(args), ensure_ascii=False, allow_nan=False))
            return 0
        if args.save_project or args.read_only or args.no_plots:
            parser.error("Для этих параметров укажите --workflow.")
        if not args.inputs and not args.demo:
            parser.error("Укажите входные файлы или --demo.")
        session, index, channel = _load(args)
        if args.out and session.analysis.items[index].get("unmarked"):
            raise ValueError("Для экспорта результатов задайте интервалы фона и сигнала.")
        report = (dict(count=len(session.analysis.items), revision=session.history.revision)
                  if (args.view or args.plotbook) and not args.out and not args.group_by
                  else _summary(session, index, channel, args.group_by))
        if args.plotbook:
            from . import plotbook_export as pb
            path = pb.destination(args.plotbook)
            a = session.analysis
            label = "Демонстрационные данные" if a.raw.get("demo") else "Ablate CLI"
            header = pb.metadata(session.history, path, a.settings["name"], label)
            pb.save(path, pb.stage(path, a, index, header, template=args.plotbook_template or "full",
                                   font=args.plotbook_font or FONT))
            report["plotbook"] = str(path)
        if args.view:
            _portable_view(session, index, args)
            report["view"] = str(args.view)
        if args.out:
            spec = dict(channels=[channel], panels=args.panels, width=args.width, lang=args.lang,
                        title="", log=args.log, distance=True, colors={})
            from .adapter import article_package
            package = article_package(session, index, channel, spec)
            iolite = session.export("iolite_xlsx", index, channel) if session.raw.get("iolite") else None
            report["files"] = _write(args.out, package, args.force, iolite)
            report["out"] = str(args.out)
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
