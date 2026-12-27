"""GitHub sources for Ablate. Never execute code from a catalog or follow package redirects."""
from dataclasses import dataclass
import hashlib
import json
import re
from urllib.parse import urlsplit

from launcher.fast_start import sci_root
from . import component_updates as updates, components, recipe_wheel, recipes, sci_package, sci_store

OFFICIAL = "https://raw.githubusercontent.com/ABKuznetsov/Ablate/main/desktop_plugins/catalog.json"
RETIRED = frozenset({"layout-series"})
BUILTINS = frozenset({"lang-ru", "periodic-table", "workflow-guide", "shell-qt", "isotope-overlap"}) | RETIRED
MAX_SOURCES = 8
MAX_CATALOG = 512 * 1024
MAX_RELEASES = 256
_SUFFIX = "/main/desktop_plugins/catalog.json"
_DIGEST = re.compile("[0-9a-f]{64}")
_INVALID = "Укажите адрес GitHub вида https://github.com/owner/repo или прямую ссылку на desktop_plugins/catalog.json."


def catalog_url(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValueError(_INVALID)
    text = value.strip().rstrip("/")
    if not text.isascii() or not text.isprintable() or "?" in text or "#" in text:
        raise ValueError(_INVALID)
    url = urlsplit(text)
    if url.scheme != "https":
        raise ValueError(_INVALID)
    parts = url.path.split("/")
    if len(parts) < 3:
        raise ValueError(_INVALID)
    owner, repo = parts[1:3]
    tail = "/".join(parts[3:])
    if url.netloc == "github.com" and tail in ("", "tree/main", "tree/main/desktop_plugins",
                                              "blob/main/desktop_plugins/catalog.json"):
        repo = repo.removesuffix(".git")
    elif url.netloc != "raw.githubusercontent.com" or "/" + tail != _SUFFIX:
        raise ValueError(_INVALID)
    if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", owner)
            or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", repo) or repo in (".", "..") or repo.endswith(".git")):
        raise ValueError(_INVALID)
    result = f"https://raw.githubusercontent.com/{owner}/{repo}{_SUFFIX}"
    return OFFICIAL if result.lower() == OFFICIAL.lower() else result


def repository(source):
    return "/".join(urlsplit(source or OFFICIAL).path.split("/")[1:3])


def profile():
    return sci_root() / "apps/ablate/components"


def _urls(lines):
    if not isinstance(lines, (tuple, list)):
        raise ValueError(_INVALID)
    unique = {OFFICIAL.lower(): OFFICIAL}
    for line in lines:
        if isinstance(line, str) and not line.strip():
            continue
        url = catalog_url(line)
        unique.setdefault(url.lower(), url)
        if len(unique) > MAX_SOURCES + 1:
            raise ValueError("Можно подключить до восьми дополнительных репозиториев.")
    return tuple(unique.values())


def sources():
    path = profile() / "repositories.json"
    try:
        if path.is_symlink() or path.stat().st_size > 8192:
            raise ValueError(_INVALID)
        return _urls(json.loads(path.read_bytes()))
    except FileNotFoundError:
        return (OFFICIAL,)


def save_sources(lines):
    urls = _urls(lines.splitlines() if isinstance(lines, str) else lines)
    sci_store._write(profile() / "repositories.json", json.dumps(urls[1:], indent=2).encode())
    return urls


def source_text():
    return "\n".join("https://github.com/" + repository(url) for url in sources()[1:])


def origin_path(identifier):
    if not sci_package.valid_id(identifier):
        raise ValueError("Недопустимый идентификатор плагина.")
    return profile() / "origins" / (identifier + ".json")


def origin(identifier):
    path = origin_path(identifier)
    try:
        if path.is_symlink() or path.stat().st_size > 1024:
            raise ValueError("Повреждена запись об источнике плагина.")
        return catalog_url(json.loads(path.read_bytes()))
    except FileNotFoundError:
        return ""


def external_repository(identifier):
    """Show the recorded owner even when the source is offline or disconnected."""
    try:
        source = origin(identifier)
    except (ValueError, OSError):
        return ""
    return repository(source) if source and source != OFFICIAL else ""


def remember(asset):
    source = getattr(asset, "source", "") or OFFICIAL
    if asset.id not in BUILTINS:
        sci_store._write(origin_path(asset.id), json.dumps(source).encode())


def allowed(asset, installed, configured):
    """Manually installed packages must never be taken over by another publisher."""
    source = getattr(asset, "source", "") or OFFICIAL
    if asset.id in RETIRED or source.lower() not in configured:
        return False
    if asset.id in BUILTINS:
        return source == OFFICIAL
    saved = origin(asset.id)
    if saved:
        return saved.lower() == source.lower()
    return not installed


@dataclass(frozen=True)
class Release(updates.Asset):
    min_shell: str = ""
    signer_sha256: str = ""
    source: str = ""
    recipe_size: int = 0


def validate(asset):
    if not isinstance(asset, Release) or not sci_package.valid_id(asset.id):
        raise ValueError("Некорректный идентификатор пакета.")
    scientific = asset.component == "scientific:" + asset.id
    if not scientific and asset.component != "plugin:" + asset.id:
        raise ValueError("Тип компонента не поддерживается.")
    if not (isinstance(asset.version, str) and sci_package.VERSION.fullmatch(asset.version)
            and isinstance(asset.min_shell, str) and sci_package.VERSION.fullmatch(asset.min_shell)):
        raise ValueError("Проверьте версии плагина и оболочки.")
    if asset.id == "shell-qt":
        from . import qt_plugin
        if (asset.component != qt_plugin.KEY or asset.source != OFFICIAL or asset.name != "plugin.zip"
                or asset.url != OFFICIAL.removesuffix("catalog.json") + "qt/plugin.zip"
                or asset.signer_sha256 != "" or type(asset.recipe_size) is not int or asset.recipe_size != 0
                or type(asset.size_bytes) is not int or not 0 < asset.size_bytes <= qt_plugin.MAX_ARCHIVE
                or not isinstance(asset.sha256, str) or not _DIGEST.fullmatch(asset.sha256)):
            raise ValueError("Допустим только официальный архив интерфейса Qt.")
        return
    name = f"{asset.id}-{asset.version}.sciplugin" if scientific else components.filename(asset.component, asset.version)
    limit = sci_package.MAX_PACKAGE if scientific else components.MAX_BYTES
    source = catalog_url(asset.source)
    if (type(asset.recipe_size) is not int or not 0 <= asset.recipe_size <= recipes.MAX_LANGUAGE_BYTES
            or (asset.recipe_size and scientific)):
        raise ValueError("Проверьте размер файла plugin.json.")
    remote = "plugin.json" if asset.recipe_size else name
    signer_ok = (isinstance(asset.signer_sha256, str) and _DIGEST.fullmatch(asset.signer_sha256)
                 if scientific else asset.signer_sha256 == "")
    if (asset.source != source or asset.name != name
            or asset.url != source.removesuffix("catalog.json") + asset.id + "/" + remote
            or type(asset.size_bytes) is not int or not 0 < asset.size_bytes <= limit
            or not isinstance(asset.sha256, str) or not _DIGEST.fullmatch(asset.sha256)
            or not signer_ok):
        raise ValueError("Проверьте адрес, размер, SHA-256 и ключ автора пакета.")
    if asset.id in BUILTINS and (source != OFFICIAL or scientific != (asset.id == sci_store._OVERLAP)):
        raise ValueError("Идентификатор занят встроенным плагином Ablate.")
    if asset.id == sci_store._OVERLAP:
        if (asset.signer_sha256 != sci_store._OVERLAP_SIGNER
                or components.version_key(asset.version) < components.version_key("1.0.0")
                or (asset.version == "1.0.0" and asset.sha256 != sci_store._OVERLAP_SHA256)):
            raise ValueError("Пакет не соответствует встроенному научному методу.")


def release(row, source):
    if (not isinstance(row, dict) or row.get("format") not in ("whl", "sciplugin", "qt")
            or (row.get("format") == "qt") != (row.get("id") == "shell-qt")
            or row.get("catalog") != source or not sci_package.text(row.get("name"), 120)
            or not sci_package.valid_id(row.get("id"))
            or any(type(row.get(k)) is not int or row[k] != 1 for k in ("host_api", "plugin_api"))):
        raise ValueError("Некорректная запись в каталоге плагинов.")
    ident = row["id"]
    key = ("scientific:" if row["format"] == "sciplugin" else "plugin:") + ident
    summary = row.get("summary", "")
    if summary != "" and not sci_package.text(summary, 2048):
        raise ValueError("Проверьте описание пакета.")
    asset = Release(key, ident, row.get("version"), row.get("file"), row.get("url"),
                    row.get("sha256"), row.get("size"), summary, row.get("host"),
                    row.get("signer_sha256", ""), source, row.get("recipe_size", 0))
    validate(asset)
    return asset, row["name"].strip()


def parse_catalog(data, source, *, include_bundled_qt=False):
    if len(data) > MAX_CATALOG:
        raise ValueError("Каталог превышает 512 КиБ.")
    doc = sci_package.decode(data)
    if (not isinstance(doc, dict) or type(doc.get("schema")) is not int or doc["schema"] != 1
            or doc.get("app_id") != "ablate" or not isinstance(doc.get("catalog"), str)
            or doc["catalog"].lower() != source.lower() or catalog_url(doc["catalog"]) != doc["catalog"]
            or not isinstance(doc.get("releases"), list) or len(doc["releases"]) > MAX_RELEASES):
        raise ValueError("Нужен каталог плагинов Ablate, схема 1.")
    result = [release(row, doc["catalog"]) for row in doc["releases"]]
    if include_bundled_qt and "bundled_qt" in doc:
        asset, title = release(doc["bundled_qt"], doc["catalog"])
        if asset.id != "shell-qt" or len(result) >= MAX_RELEASES:
            raise ValueError("Проверьте запись комплектного интерфейса Qt.")
        result.append((asset, title))
    if len({a.id for a, _ in result}) != len(result):
        raise ValueError("Повтор идентификатора в каталоге плагинов.")
    return result


def _read(url, limit, timeout):
    with updates._open(url, timeout) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("GitHub вернул неожиданный адрес пакета.")
        return response.read(limit + 1)


def fetch(source):
    if catalog_url(source) != source:
        raise ValueError(_INVALID)
    return parse_catalog(_read(source, MAX_CATALOG, 10), source)


def package_bytes(asset, blob):
    if asset.recipe_size:
        if len(blob) != asset.recipe_size:
            raise ValueError("Размер plugin.json отличается от каталога.")
        _, blob, _ = recipe_wheel.build(asset.component, asset.version, blob)
    if len(blob) != asset.size_bytes or hashlib.sha256(blob).hexdigest() != asset.sha256:
        raise ValueError("Размер или SHA-256 пакета отличается от каталога.")
    return blob


def download(asset):
    validate(asset)
    return package_bytes(asset, _read(asset.url, asset.recipe_size or asset.size_bytes, 30))
