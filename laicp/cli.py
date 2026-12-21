"""Batch entry point for the same session and publication adapter as the Qt app."""

import argparse
import json
import re
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .adapter import article_package
from .session import Session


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
    p.add_argument("inputs", nargs="+", type=Path,
                   help="Один проект .acf, эксперимент Iolite (.pxp, .rar, .zip), файлы CSV или каталог с CSV.")
    p.add_argument("--out", type=Path, help="Каталог для article.zip, файлов пакета и исходных таблиц iolite.xlsx при наличии.")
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
    return p


def _load(args):
    paths = args.inputs
    session = Session()
    view_only = args.view and not args.out
    if len(paths) == 1 and paths[0].is_dir():
        paths = [p for p in paths[0].iterdir() if p.is_file() and p.suffix.lower() == ".csv"]
    if len(paths) == 1 and paths[0].suffix.lower() in (".acf", ".ablate"):
        if args.kind != "auto":
            raise ValueError("--kind задаёт тип при импорте. В проекте типы уже сохранены.")
        session.load_path(paths[0])
    elif len(paths) == 1 and paths[0].suffix.lower() in (".pxp", ".rar", ".zip"):
        session.import_iolite(paths[0], args.kind, args.laser, args.speed, auto_mark=not view_only)
    else:
        if not paths or any(p.suffix.lower() not in (".csv", ".tsv", ".txt") for p in paths):
            raise ValueError("Укажите один проект .acf, эксперимент Iolite, файлы CSV или каталог с CSV.")
        # Preserve acquisition order when e.g. run_10 follows run_9.
        paths = sorted(paths, key=lambda p: [int(x) if x.isdigit() else x
                                             for x in re.split(r"(\d+)", p.name.casefold())])
        session.import_files([(p.name, p.read_bytes()) for p in paths], args.kind, args.laser, args.speed,
                             auto_mark=not view_only)
    a = session.analysis
    if not a.items:
        if any(value is not None for value in (args.out, args.view, args.channel, args.index, args.laser,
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


def _summary(session, index, channel):
    a = session.analysis
    counts = dict(spot=0, profile=0, reference=0, blank=0)
    items = []
    report = dict(project=a.settings["name"], revision=session.history.revision, demo=a.raw["demo"],
                  count=len(a.items), counts=counts, selected=None, items=items)
    if not a.items:
        return report
    for j, s in enumerate(a.items):
        role = "reference" if j in a.references else s.get("role", "sample")
        counts[s["kind"] if role == "sample" else role] += 1
        items.append(dict(index=j + 1, name=s["name"], file=a.trace(j)["source"], role=role, kind=s["kind"]))
    item = a.items[index]
    fft = a.fft(index, channel)
    selected = dict(items[index], channel=channel, channels=list(a.trace(index)["channels"]),
                    laser_hz=item["laser"], speed_um_s=item["speed"] if item["kind"] == "profile" else None,
                    background=item.get("background", "mean") if item.get("role") != "blank" else None,
                    despike=item.get("despike", False), periods=item.get("periods", 0),
                    results=a.results(index)[channel],
                    fft={k: fft.get(k) for k in ("fs", "nyquist", "peak", "alias", "error")})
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
    from scientific_web_adapter.svg import SvgRenderer
    from scientific_web_adapter.view import HtmlView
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
        session, index, channel = _load(args)
        report = (dict(count=len(session.analysis.items), revision=session.history.revision)
                  if args.view and not args.out else _summary(session, index, channel))
        if args.view:
            _portable_view(session, index, args)
            report["view"] = str(args.view)
        if args.out:
            spec = dict(channels=[channel], panels=args.panels, width=args.width, lang=args.lang,
                        title="", log=args.log, distance=True, colors={})
            package = article_package(session, index, channel, spec)
            iolite = session.export("iolite_xlsx", index, channel) if session.raw.get("iolite") else None
            report["files"] = _write(args.out, package, args.force, iolite)
            report["out"] = str(args.out)
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
