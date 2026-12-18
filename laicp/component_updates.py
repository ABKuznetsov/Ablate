"""Read Ablate release catalogues and download installers or application wheels."""
import hashlib
import json
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .components import MAX_BYTES as _WHEEL_LIMIT, filename, module_name
from .core_loader import ROOT, version_key


_REPO = "ABKuznetsov/Ablate"
_DOWNLOAD = f"https://github.com/{_REPO}/releases/download/"
_CDN = {"release-assets.githubusercontent.com", "objects.githubusercontent.com",
        "github-releases.githubusercontent.com"}
_SUFFIX = {"windows": ".exe", "macos": ".pkg", "linux": ".deb"}
_INDEX_LIMIT = 2 * 1024**2


@dataclass(frozen=True)
class Asset:
    component: str
    id: str
    version: str
    name: str
    url: str
    sha256: str
    size_bytes: int
    summary: str = ""


class ManifestUnavailable(ValueError):
    """Both the GitHub contents API and its raw mirror returned 404."""


def platform_name():
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform in ("win32", "darwin"):
        return "windows" if sys.platform == "win32" else "macos"
    raise ValueError("Для этой платформы нет канала обновлений.")


def _key(version):
    if isinstance(version, str) and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6})?", version):
        version += ".0" * (2 - version.count("."))
    try:
        return version_key(version)
    except ValueError as exc:
        raise ValueError("Проверьте номер версии компонента.") from exc


def app_version():
    try:
        doc = json.loads((ROOT / "app.json").read_text(encoding="utf-8-sig"))
        if doc["id"] != "ablate":
            raise ValueError
        _key(doc["version"])
        return doc["version"]
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("Не удалось определить версию Ablate в app.json.") from exc


def _cdn(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc in _CDN


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not (req.full_url.startswith(_DOWNLOAD) or _cdn(req.full_url)) or not _cdn(newurl):
            raise ValueError("GitHub перенаправил запрос на недопустимый адрес.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url, timeout):
    accept = "application/vnd.github.raw+json" if url.startswith("https://api.github.com/") else "*/*"
    request = Request(url, headers={"Accept": accept,
                                   "User-Agent": "Ablate", "Accept-Encoding": "identity",
                                   "Cache-Control": "no-cache"})
    return build_opener(_Redirects()).open(request, timeout=timeout)


def _manifest(filename):
    path = f"launcher/updates/{filename}"
    stamp = time.time_ns()
    urls = (f"https://api.github.com/repos/{_REPO}/contents/{path}?ref=main&check={stamp}",
            f"https://raw.githubusercontent.com/{_REPO}/main/{path}?check={stamp}")
    missing = 0
    for url in urls:
        try:
            with _open(url, 4) as response:
                body = response.read(_INDEX_LIMIT + 1)
            if len(body) > _INDEX_LIMIT:
                raise ValueError("Манифест обновлений больше 2 МиБ.")
            try:
                data = json.loads(body.decode("utf-8-sig"))
            except (ValueError, RecursionError) as exc:
                raise ValueError("Некорректный JSON манифеста обновлений.") from exc
            if not isinstance(data, dict) or data.get("app_id") != "ablate":
                raise ValueError("Манифест обновлений не относится к Ablate.")
            return data
        except HTTPError as exc:
            missing += exc.code == 404
            exc.close()
        except (URLError, OSError):
            pass
    if missing == 2:
        raise ManifestUnavailable(f"Манифест {filename} пока не опубликован на GitHub (HTTP 404).")
    raise ValueError(f"Не удалось получить {filename} с GitHub. Проверьте подключение.")


def _validate(asset):
    if not isinstance(asset, Asset) or not isinstance(asset.component, str):
        raise ValueError("Неизвестный компонент обновления.")
    _key(asset.version)
    if asset.component == "app":
        identifier, suffix = "ablate", _SUFFIX[platform_name()]
    else:
        identifier = asset.component.removeprefix("plugin:")
        if asset.name != filename(asset.component, asset.version):
            raise ValueError("Имя файла wheel не соответствует выбранному компоненту и версии.")
        suffix = ".whl"
    if (asset.id != identifier
            or not isinstance(asset.name, str) or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,188}", asset.name)
            or not asset.name.lower().endswith(suffix)
            or not isinstance(asset.url, str) or not asset.url.startswith(_DOWNLOAD)
            or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.+-]*/" + re.escape(asset.name),
                                asset.url[len(_DOWNLOAD):])
            or not isinstance(asset.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", asset.sha256)
            or type(asset.size_bytes) is not int
            or not 0 < asset.size_bytes <= (256 * 1024**2 if asset.component == "app" else _WHEEL_LIMIT)):
        raise ValueError("Проверьте имя, адрес GitHub Releases, размер и SHA-256 обновления.")


def _asset(component, provider, version, entry, summary):
    if isinstance(summary, list):
        summary = "\n".join(s for s in summary if isinstance(s, str))
    digest = entry.get("sha256")
    asset = Asset(component, provider, version, entry.get("name"), entry.get("url"),
                  digest.lower() if isinstance(digest, str) else "", entry.get("size_bytes"),
                  summary if isinstance(summary, str) else "")
    _validate(asset)
    return asset


def check_app() -> Asset | None:
    platform = platform_name()
    data = _manifest(f"ablate_{platform}.json")
    versions = data.get("platform_versions", {})
    if not isinstance(versions, dict) or not isinstance(data.get("assets"), list):
        raise ValueError("Некорректный манифест приложения.")
    version = versions.get(platform) or data.get("version")
    if _key(version) <= _key(app_version()):
        return None
    for entry in data["assets"]:
        if isinstance(entry, dict) and entry.get("platform") == platform and entry.get("type") == "installer":
            return _asset("app", "ablate", version, entry, data.get("summary"))
    raise ValueError("Для этой платформы в выпуске нет установщика.")


def _layers(data):
    # Hosts through 0.7.5 only accept wheels pinned to CPython 3.15.
    # Their original mapping stays separate so Windows offers the full
    # installer first. A new host also understands previous catalogues.
    layers = data.get("layers_v2", data.get("layers"))
    if type(data.get("manifest_version")) is not int or data["manifest_version"] != 1 or not isinstance(layers, dict):
        raise ValueError("Неизвестный формат каталога компонентов Ablate.")
    return layers


def _layer_asset(key, entry, current=None):
    if not isinstance(entry, dict):
        raise ValueError("Неверная запись в каталоге компонентов Ablate.")
    version = entry.get("version")
    if current is not None and _key(version) <= current:
        return None
    api = "sdk_api" if key == "shell" else "plugin_api"
    if any(type(entry.get(k)) is not int or entry[k] != 1 for k in ("host_api", api)):
        raise ValueError("Версия API компонента несовместима с установленной оболочкой.")
    return _asset(key, key.removeprefix("plugin:"), version, entry, entry.get("summary"))


def check_layer(key: str, current_version: str, *, _catalog=None) -> Asset | None:
    """Look up one installed layer. Inspection and installation belong to the host."""
    if not isinstance(key, str):
        raise ValueError("Выберите оболочку или плагин Ablate.")
    module_name(key)  # Apply the same identifier rules as the installer before contacting GitHub.
    current = _key(current_version)
    layers = _layers(_manifest("layers.json") if _catalog is None else _catalog)
    return _layer_asset(key, layers[key], current) if key in layers else None


def plugin_catalog() -> dict[str, Asset]:
    """All compatible releases, independent of which versions are installed locally."""
    layers = _layers(_manifest("layers.json"))
    result = {}
    for key in sorted(layers):
        if not key.startswith("plugin:"):
            continue
        try:
            asset = _layer_asset(key, layers[key])
        except ValueError:
            continue
        result[asset.id] = asset
    return result


def available_plugins(installed):
    """Return only plugins that are available for the first time."""
    return [asset for key, asset in plugin_catalog().items() if key not in installed]


@contextmanager
def _staged(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as stream:
        path = Path(stream.name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def download(asset: Asset, folder: Path) -> Path:
    _validate(asset)
    folder = Path(folder)
    target = folder / asset.name
    with _staged(folder) as tmp:
        digest, size = hashlib.sha256(), 0
        with _open(asset.url, 30) as response, tmp.open("wb") as stream:
            if response.status != 200 or not (response.geturl() == asset.url or _cdn(response.geturl())):
                raise ValueError("Сервер не вернул файл обновления с GitHub Releases.")
            while chunk := response.read(64 * 1024):
                size += len(chunk)
                if size > asset.size_bytes:
                    raise ValueError("Файл обновления больше указанного в манифесте.")
                stream.write(chunk)
                digest.update(chunk)
        if size != asset.size_bytes or digest.hexdigest() != asset.sha256:
            raise ValueError("Размер или SHA-256 обновления не совпадает с манифестом.")
        if target.is_symlink() or target.exists():
            if not target.is_symlink() and target.is_file() and target.stat().st_size == size:
                with target.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() == asset.sha256:
                        return target
            raise ValueError("В папке уже есть другой файл с таким именем.")
        tmp.replace(target)
    return target
