"""Export an offline kit for Ablate numerical recipes and passive data packs."""
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo


_REQUEST = {"background": [2, 1, 0, 3], "despike": [8, 9, 10, 9, 7, 300, 9, 10, 8, 7, 9]}
_EXAMPLES = None  # installer/layers.py embeds trusted source templates and JSON recipes.
_SCIENTIFIC = None


def _release_templates():
    """Source-only fallback. Read two data literals, never import or unpack the Shell."""
    import ast
    from . import components, component_updates as updates
    from .core_loader import Pin, ROOT
    try:
        catalog = json.loads((ROOT / "launcher/updates/layers.json").read_text(encoding="utf-8-sig"))
        asset = updates._layer_asset("shell", updates._layers(catalog)["shell"])
        pin = Pin(asset.version, asset.sha256)
        body = components._verified_bytes("shell", pin, ROOT / "vendor" / asset.name)
        if catalog.get("app_id") != "ablate" or len(body) != asset.size_bytes:
            raise ValueError
        with ZipFile(BytesIO(body)) as wheel:
            info = wheel.getinfo("laicp/plugin_sdk.py")
            if not 0 < info.file_size <= 1024**2:
                raise ValueError
            source = wheel.read(info)
        values = []
        for line, prefix in zip([s for s in source.splitlines() if s.strip()][-2:],
                                (b"_SCIENTIFIC = ", b"_EXAMPLES = "), strict=True):
            if not line.startswith(prefix):
                raise ValueError
            files = ast.literal_eval(line[len(prefix):].decode("ascii"))
            if not isinstance(files, dict) or not 0 < len(files) <= 512:
                raise ValueError
            for name, content in files.items():
                if (not isinstance(name, str) or not isinstance(content, str)
                        or any(c in name for c in ("\\", ":", "\0"))
                        or any(p in ("", ".", "..") for p in name.split("/"))):
                    raise ValueError
            values.append(files)
        if ("Scientific/README.md" not in values[0] or not all(k.startswith("Scientific/") for k in values[0])
                or not {"recipes.py", "build.py"} <= values[1].keys()):
            raise ValueError
        return values
    except (OSError, KeyError, ValueError, TypeError, RecursionError, SyntaxError) as exc:
        raise ValueError("SDK templates unavailable. Run python -IBS prepare.py in the source directory.") from exc


def scientific_files():
    if _SCIENTIFIC is not None:
        return _SCIENTIFIC.copy()
    root = Path(__file__).resolve().parents[1]
    if not (root / "docs/sciplugin.md").is_file() or not (root / "examples/scientific/manifest.json").is_file():
        return _release_templates()[0]
    paths = {"README.md": "docs/sciplugin.md", "analysis-plugins.md": "docs/analysis-plugins.md",
             "plugin-builder.md": "docs/plugin-builder.md", "isotope-overlap.md": "docs/isotope-overlap.md"}
    for module in ("sci_builder.py", "sci_package.py", "sci_trust.py", "sci_contracts.py"):
        paths[module] = "laicp/" + module
    for name in ("Mean.cs", "build.py"):
        paths["native_background/" + name] = "examples/native_background/" + name
    for name in ("manifest.json", "parameters.json", "ui.json", "validation/examples.json",
                 "LICENSE", "README.md", "runtime/main.py"):
        paths["example/" + name] = "examples/scientific/" + name
        paths["isotope_overlap/" + name] = "examples/isotope_overlap/" + name
    # installer/layers.py also calls this source function outside the package.
    import runpy
    kit = runpy.run_path(str(root / paths["sci_contracts.py"]))["starter_files"]()
    kit.update({name: (root / source).read_text(encoding="utf-8") for name, source in paths.items()})
    return {"Scientific/" + name: source for name, source in kit.items()}


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def mini(schema: dict) -> str:
    """A self-contained prompt suitable for copying as plain text."""
    if schema.get("id") != "ablate" or schema.get("api") != 1:
        raise ValueError("Этот шаблон подходит только для Ablate Plugin API 1.")
    return """Ablate Plugin API 1 · декларативные числовые рецепты
Верни только один объект JSON в UTF-8 до 16 КиБ. Исключи Markdown, Python,
формулы, внешние вызовы и файлы. Схема приложения и разрешений
""" + _json(schema) + """

Ровно три обязательных поля. title — 1–80 символов, description — 1–400.
Обе строки однострочные, печатные, без пробелов по краям и символа «<».
В methods укажи один или оба этапа. Каждый этап пользователь разрешает отдельно.
background получает только отсчёты окна фона и возвращает одно число CPS.
Варианты {"op":"median"}, {"op":"mean"}, {"op":"quantile","p":0.25}, где 0 ≤ p ≤ 1.
despike получает весь выбранный канал одного измерения и возвращает столько же отсчётов.
Варианты {"op":"median","radius":2}, {"op":"hampel","radius":2,"sigma":3}.
radius — целое 1–15, sigma — число 1–10. Не допускаются лишние и повторные
ключи, логические значения вместо чисел, NaN и бесконечность.

Пример двух этапов
{"title":"Фон и фильтр","description":"Медианный фон и фильтр Хампеля","methods":{"background":{"op":"median"},"despike":{"op":"hampel","radius":2,"sigma":3}}}

Упаковка в Full SDK выполняется командой python -IBS build.py --id my-bg --out dist
для файла ablate_plugin_my_bg.json. В wheel только рецепт JSON и dist-info.
Сборщик формирует X-Ablate-Operation в порядке ключей methods, например
background,despike. Допускается отдельное поле для каждой зависимости
X-Ablate-Requires-Plugin: plugin-id>=1.2.3
"""


_CHECK = r'''# Verify an offline Ablate package without importing or extracting any wheel content.
import argparse
from base64 import urlsafe_b64encode
import csv
from email.parser import BytesParser
import hashlib
import io
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile, ZIP_STORED, ZIP_DEFLATED
import zlib


VERSION = r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def valid_id(name):
    return (len(name) <= 48 and re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name)
            and not re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", name))


def verify(path, expected):
    match = re.fullmatch(r"(ablate_plugin_([a-z0-9_]+))-(" + VERSION + r")-py3-none-any\.whl", path.name)
    require(match, "Недопустимое имя файла wheel")
    module, slug, version = match.groups()
    plugin_id = slug.replace("_", "-")
    require(valid_id(plugin_id), "Недопустимый идентификатор плагина")
    require(not path.is_symlink() and path.is_file(), "Выберите обычный файл wheel")
    with path.open("rb") as stream:
        raw = stream.read(8 * 1024**2 + 1)
    require(len(raw) <= 8 * 1024**2, "Нужен файл до 8 МиБ")
    digest = hashlib.sha256(raw).hexdigest()
    require(expected is None or expected.lower() == digest, "Не совпадает SHA-256")
    info = f"{module}-{version}.dist-info/"
    record = info + "RECORD"
    source = module + ".json"
    names = {source, info + "WHEEL", info + "METADATA", record}
    with ZipFile(io.BytesIO(raw)) as wheel:
        require(sorted(wheel.namelist()) == sorted(names), "Неверный состав пакета")
        require(all(e.orig_filename == e.filename and e.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                    and not e.flag_bits & 1 for e in wheel.infolist()), "Недопустимый формат ZIP")
        require(sum(entry.file_size for entry in wheel.infolist()) <= 32 * 1024**2, "Слишком большой пакет")
        require(wheel.getinfo(source).file_size <= MAX_LANGUAGE_BYTES, "Файл JSON превышает 1 МиБ")
        for row in csv.reader(io.StringIO(wheel.read(record).decode()), strict=True):
            require(len(row) == 3 and row[0] in names, "Недопустимая строка RECORD")
            name, checksum, size = row
            names.remove(name)
            if name == record and not checksum and not size:
                continue
            algorithm, _, encoded = checksum.partition("=")
            require(algorithm in ("sha256", "sha384", "sha512"), "Неизвестный алгоритм в RECORD")
            data = wheel.read(name)
            actual = urlsafe_b64encode(hashlib.new(algorithm, data).digest()).decode().rstrip("=")
            require(encoded == actual and size == str(len(data)), "Не совпадает RECORD для " + name)
        require(not names, "Неполный RECORD")
        recipe = parse(wheel.read(source))
        tags = BytesParser().parsebytes(wheel.read(info + "WHEEL"), headersonly=True)
        for key, value in {"Wheel-Version": "1.0", "Root-Is-Purelib": "true", "Tag": "py3-none-any"}.items():
            require(tags.get_all(key) == [value], "Проверьте поле " + key)
        metadata = BytesParser().parsebytes(wheel.read(info + "METADATA"), headersonly=True)
        require(not metadata.defects and not tags.defects, "Недопустимый формат метаданных wheel")
        operation = ("shell" if "shell" in recipe else "guide" if "guide" in recipe else "periodic" if "periodic" in recipe else
                     "language" if "language" in recipe else ",".join(recipe["methods"]))
        fields = {"Name": module.replace("_", "-"), "Version": version, "Requires-Python": ">=3.15,<3.16",
                  "X-Ablate-API": "1", "X-Ablate-Plugin-API": "1",
                  "X-Ablate-Operation": operation}
        for field, value in fields.items():
            require(metadata.get_all(field) == [value], "Проверьте поле " + field)
        require("Requires-Dist" not in metadata, "Сторонние библиотеки не поддерживаются")
        seen = {plugin_id}
        for spec in metadata.get_all("X-Ablate-Requires-Plugin", []):
            dep, _, minimum = spec.partition(">=")
            require(valid_id(dep) and dep not in seen and re.fullmatch(VERSION, minimum),
                    "Проверьте зависимость " + spec)
            seen.add(dep)
    return recipe, digest


def check(path, expected):
    recipe, digest = verify(path, expected)
    if "shell" in recipe:
        results = {"shell": recipe["shell"]["backend"]}
    elif "guide" in recipe:
        results = {"steps": len(recipe["guide"]["steps"]), "scenarios": len(recipe["guide"]["scenarios"])}
    elif "periodic" in recipe:
        results = {"elements": len(recipe["periodic"]), "isotopes": sum(len(r[4]) for r in recipe["periodic"])}
    elif "language" in recipe:
        results = {"language": recipe["language"], "translations": len(recipe["translations"])}
    else:
        with Path(__file__).with_name("request.json").open("rb") as stream:
            samples = json.loads(stream.read(65537).decode())
        require(isinstance(samples, dict), "Проверьте тестовые данные в request.json")
        results = {method: calculate(recipe, method, samples.get(method)) for method in recipe["methods"]}
    print("OK", path.name, "SHA-256", digest)
    print(json.dumps(results, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Проверить пакет данных или числовой рецепт Ablate")
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--sha256", help="Ожидаемая контрольная сумма wheel")
    args = parser.parse_args()
    try:
        check(args.wheel, args.sha256)
    except (OSError, ValueError, RecursionError, BadZipFile, csv.Error, EOFError, zlib.error, NotImplementedError) as exc:
        parser.error(str(exc))
'''


_README = """# Ablate Plugin API 1

В JSON можно описать числовой рецепт, гид, справочник или перевод интерфейса. Числовые
операции выполняет встроенный интерпретатор. Для сборки и проверки достаточно
стандартной библиотеки Python. Инструменты
работают без сети, Qt, Scientific Core и установки Ablate.

## Сборка двух числовых рецептов

Распакуйте SDK из приложения в пустую папку. Выполните в ней команды
с помощью Python 3.11 или новее. Ablate работает с CPython 3.11–3.15.

```
python -IBS build.py --id median-bg --out dist
python -IBS check.py dist/ablate_plugin_median_bg-1.0.0-py3-none-any.whl
python -IBS build.py --id hampel-filter --out dist
python -IBS check.py dist/ablate_plugin_hampel_filter-1.0.0-py3-none-any.whl
```

Сборщик выводит путь и SHA-256. Существующий файл он сохраняет, поэтому
для повторной сборки выберите новую папку или увеличьте версию.
Для проверки контрольной суммы добавьте к команде проверки `--sha256`
и ожидаемую сумму. Авторство этим способом проверить нельзя.

При успехе увидите `OK`, SHA-256 и результаты на данных из `request.json`.
Для окна из 2, 1, 0 и 3 CPS медианный фон равен 1,5 CPS. Во втором примере
фильтр Хампеля заменяет 300 на 9 CPS и сохраняет остальные отсчёты.
Проверьте научную корректность своего рецепта на известных данных отдельно.

## Справочник изотопов

В файле `ablate_plugin_periodic_table.json` 118 элементов в порядке атомных номеров. Для каждого указаны символ, название по-русски и по-английски, сокращённая стандартная атомная масса, словарь массовых чисел и долей. Состав и массы взяты из таблиц [CIAAW](https://www.ciaaw.org/isotopic-abundances.htm) и [сокращённых атомных масс](https://www.ciaaw.org/abridged-atomic-weights.htm). Значения вида `[a,b]` задают диапазон, круглые скобки обозначают неопределённость в последних цифрах. Словарь без изотопов означает отсутствие представительных долей в источнике. Проверяйте версию и происхождение справочника перед установкой.

```console
python -IBS build.py --id periodic-table --version 1.0.0 --out dist
python -IBS check.py dist/ablate_plugin_periodic_table-1.0.0-py3-none-any.whl
```

Разрешение `ui.periodic` подключает автономное окно. Модуль не запрашивает проект, права на вычисления или сетевые операции.

## Гид по обработке

В `ablate_plugin_workflow_guide.json` есть примеры четырёх сценариев для точек,
профилей, проверки стабильности и поиска включений. Сборка и проверка примера
выполняются из папки распакованного SDK.

```console
python -IBS build.py --id workflow-guide --version 1.0.0 --out dist
python -IBS check.py dist/ablate_plugin_workflow_guide-1.0.0-py3-none-any.whl
```

Для штатного примера проверка выводит SHA-256, 14 этапов и 4 сценария.
Данные измерений и `request.json` для гида не нужны. В пакете находятся
только JSON и служебные сведения wheel. Код операции в метаданных — `guide`.

Для своего гида скопируйте пример в `ablate_plugin_lab_guide.json`.
Укажите `title` и `description` длиной до 80 и 400 символов соответственно.
В третьем поле `guide` находятся два раздела.

1. В `steps` оставьте нужные этапы, сохранив их коды из примера. Каждый код
   соответствует инструменту Ablate. Заполните заголовок `title` до 120 символов,
   назначение `why` и инструкцию `how` до 2048 символов каждое, надпись кнопки
   `button` до 96 символов. Для всех четырёх полей обязателен перевод с суффиксом
   `_en`. Используйте обычный текст без разметки. В двух пояснениях разрешён
   перенос строки `\\n`.
2. В `scenarios` задайте от 1 до 32 сценариев. Для каждого нужны уникальный
   `id` из строчных латинских букв, цифр, дефисов и подчёркиваний до 48 знаков
   с буквой в начале, тип `kind` (`spot`, `profile` или `all`), заголовки
   `title` и `title_en` и непустой список `steps` с кодами этапов в нужном
   порядке. Каждый этап в пределах сценария можно использовать один раз.

Сохраните файл в UTF-8 размером до 128 КиБ. Для лабораторного варианта
используйте отдельный идентификатор пакета.

```console
python -IBS build.py --id lab-guide --version 1.0.0 --out dist
python -IBS check.py dist/ablate_plugin_lab_guide-1.0.0-py3-none-any.whl
```

В Центре плагинов установите проверенный файл через «Пакеты и обновления…»
→ «Установить пакет данных (.whl)…». Отметьте «Показывать гид по обработке»
(`ui.guide`) и нажмите «Разрешить выбранное и включить». Приложение само проверяет состояние
проекта и открывает свои инструменты. Гид задаёт только тексты и порядок шагов.
Он не получает доступ к каналам, сети или изменению проекта.

## Языковой пакет

Файл `ablate_plugin_language_demo.json` содержит английские тексты интерфейса
этой версии Ablate. Это образец с условным кодом языка `xx`. Его можно собрать
и проверить теми же инструментами.

```
python -IBS build.py --id language-demo --out dist
python -IBS check.py dist/ablate_plugin_language_demo-1.0.0-py3-none-any.whl
```

Для собственного перевода, например на французский, скопируйте образец в
`ablate_plugin_language_fr.json`. Укажите название и описание пакета в `title`
и `description`. Замените код `xx` в поле `language` на `fr`. Допустимы две строчные
латинские буквы. Код `en` зарезервирован для встроенного английского.

В `translations` переводите только значения. Сохраняйте ключи из 16 знаков
`0–9` и `a–f`, единицы и числовые обозначения. Для частичного перевода удалите
непереведённые строки. Оставьте хотя бы одну пару. Значение — непустой текст
длиной до 4096 символов без разметки. Допустим перенос строки `\\n`.
В пакете только четыре поля, перечисленные выше. Не добавляйте `methods`.
Весь файл JSON в UTF-8 должен занимать не более 1 МиБ.

```
python -IBS build.py --id language-fr --out dist
python -IBS check.py dist/ablate_plugin_language_fr-1.0.0-py3-none-any.whl
```

Сборщик укажет `X-Ablate-Operation: language`. Проверка выводит SHA-256,
код языка и число строк. Для этого не нужны данные из `request.json`.
Проверьте смысл и длину подписей в интерфейсе перед публикацией.

## Собственный рецепт

1. Скопируйте пример JSON под именем `ablate_plugin_my_bg.json`.
   Идентификатор `my-bg` содержит от 1 до 48 знаков. Первый знак — строчная
   латинская буква. Допускаются строчные латинские буквы и цифры, разделённые
   одиночными дефисами. Зарезервированные имена устройств Windows недоступны.
   В имени файла каждый дефис идентификатора заменяется подчёркиванием.
2. Заполните `title`, `description` и `methods`. В `mini.txt` есть все допустимые
   варианты, пределы параметров и пример сразу для двух этапов. Этот текст
   можно передать ИИ как задание на создание JSON.
3. Выполните `python -IBS build.py --id my-bg --version 1.0.1 --out dist`.
   Каждая часть версии содержит от 1 до 6 цифр без лишних нулей в начале.
   Если есть зависимости, добавьте отдельное `--requires-plugin "base-bg>=1.2.3"`
   для каждой. Проверку наличия и версий зависимостей выполняет приложение.
4. Проверьте собранный пакет через `check.py`. Передавайте в приложение только
   файл `.whl`. Не устанавливайте его в Sci через pip. Внутри разрешены только
   JSON и служебные файлы `METADATA`, `WHEEL`, `RECORD` в каталоге dist-info.
   Оба инструмента SDK читают рецепт как данные. Скрипты из чужих комплектов
   запускать не требуется.

## Как работают этапы

- `background` получает только окно фона. Медиана, среднее или квантиль дают
  одно значение CPS. Для квантиля позиция в отсортированном ряду равна
  `p × (n − 1)` с линейной интерполяцией между соседями.
- `despike` получает весь выбранный канал одного измерения. Обе операции используют
  симметричные окна из `2 × radius + 1` исходных отсчётов. Края без полного
  окна остаются неизменными. Медианный фильтр заменяет центр окна медианой.
  Фильтр Хампеля делает такую замену, если отклонение от медианы превышает
  `sigma × 1,4826 × MAD`, где MAD — медиана абсолютных отклонений от медианы.
  При нулевом MAD отсчёт сохраняется.

Разрешения и ресурсы перечислены в `manifest.json`. Для двух этапов одного
рецепта пользователь выдаёт разрешения по отдельности. В `X-Ablate-Operation`
сборщик записывает названия этапов в порядке полей `methods` через запятую.
"""


def _templates():
    if _EXAMPLES is not None:
        return _EXAMPLES.copy()
    root = Path(__file__).resolve().parents[1]
    if not (root / "examples/median_background/build.py").is_file():
        return _release_templates()[1]
    paths = ("laicp/recipes.py", "examples/median_background/build.py",
             "examples/periodic_table/ablate_plugin_periodic_table.json",
             "examples/workflow_guide/ablate_plugin_workflow_guide.json",
             "examples/median_background/ablate_plugin_median_bg.json",
             "examples/hampel_filter/ablate_plugin_hampel_filter.json")
    return {Path(path).name: (root / path).read_text(encoding="utf-8") for path in paths}


def full(schema: dict) -> bytes:
    """Embed the trusted interpreter in each tool, without local imports or plugin code."""
    from .language import catalog

    prompt = mini(schema)
    files = _templates()
    files.update(scientific_files())
    engine, divider, _ = files.pop("recipes.py").partition("\ndef _main():")
    _, marker, builder = files["build.py"].partition("# SDK standalone builder\n")
    if not divider or not marker:
        raise ValueError("Повреждены шаблоны SDK рецептов.")
    # Export only the built-in source strings, independently of the active display language.
    template = {"title": "Language template", "description": "Ablate interface strings for translation",
                "language": "xx", "translations": catalog()}
    shell = {"title": "Ablate Compact · Tk", "description": "Lightweight desktop workspace",
             "shell": {"backend": "tk", "layout": "left", "start": "signal",
                       "log_y": True, "accent": "#7134A5"}}
    files["ablate_plugin_shell_compact.json"] = json.dumps(shell, ensure_ascii=False, indent=2) + "\n"
    files.update({"mini.txt": prompt, "README.md": (
                  "# Scientific Plugin Builder\n\n"
                  "Для подписанных пакетов .sciplugin см. [руководство](Scientific/README.md). "
                  "В папке Scientific находятся сборщик, примеры и контрольные данные. "
                  "См. [сборку из кода и переводов](Scientific/plugin-builder.md). "
                  "См. [многоканальные и серийные методы](Scientific/analysis-plugins.md). "
                  "Для вставки функции из буфера обмена откройте Центр плагинов → Вставить Python.\n\n"
                  "## Установка и права\n\n"
                  "При первой установке из каталога или с диска в окне «Разрешения нового плагина» "
                  "отметьте права и нажмите «Разрешить выбранное и включить». Кнопка «Не разрешать» "
                  "оставит плагин выключенным. Подтверждённое обновление и откат сохраняют состояние "
                  "включения и совместимые права. Новые права выдайте отдельно через «Разрешения». "
                  "Смена URL снимает разрешение на сетевой доступ. Смена метода или способа выполнения "
                  "требует отдельного одобрения.\n\n"
                  "## Основная оболочка\n\n"
                  "Соберите пример командой `python -IBS build.py --id shell-compact --out dist`. "
                  "По умолчанию используется Tk. В Центре плагинов выберите «Установить из файла…». "
                  "Разрешите `ui.shell`, включите плагин и выберите оболочку в настройках. "
                  "Изменение действует со следующего запуска. Флаг `--safe-tk` разово открывает Tk. "
                  "Команда `python -m laicp.jsonui --layout` выводит разметку без данных проекта. "
                  "Поддерживается адаптер `tk`, расположение панели `left` или `right`, "
                  "начальный график `signal` или `series`, логарифмическая шкала и тёмный цвет #RRGGBB. "
                  "Адаптер входит в приложение. Пакет содержит только данные.\n\n" + _README),
                  "ablate_plugin_language_demo.json": json.dumps(template, ensure_ascii=False,
                                                                sort_keys=True, indent=2) + "\n",
                  "manifest.json": json.dumps(schema, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                  "request.json": _json(_REQUEST) + "\n", "check.py": engine + _CHECK,
                  "build.py": engine + builder})
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, text in sorted(files.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, text.encode("utf-8"))
    return buffer.getvalue()
