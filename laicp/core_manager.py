"""Coordinate explicit updates without changing the open workbench or shared Sci."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

from . import CORE_VERSION, CORE_WARNING, core_updates
from .core_loader import Pin, ROOT, VENDOR, select, version_key
from .history import History
from .series import demo_project

_HELPER = ROOT / "CoreUpdater.exe"
_ERRORS = {
    2: "Неверные параметры обновления.",
    3: "Обновление доступно только внутри установленного Ablate в Program Files.",
    4: "Проверьте контрольные суммы или восстановите комплектное ядро.",
    5: "Другое обновление уже запущено.",
    6: "Не удалось получить пакет с PyPI. Проверьте подключение к сети.",
    7: "Данные выпуска на PyPI изменились. Повторите проверку.",
    8: "Не совпадает размер или контрольная сумма пакета.",
    9: "Проверьте доступ к файлам Ablate и свободное место.",
    10: "Внутренняя ошибка обновления Scientific Core.",
    11: "Обновление отменено.",
}


def _installed():
    return os.name == "nt" and (ROOT / "launcher" / "programdata.flag").is_file() and _HELPER.is_file()


def status():
    state = select(VENDOR)
    return dict(running=CORE_VERSION, selected=state.selected.version, bundled=state.bundled.version,
                previous=state.previous.version if state.previous else "",
                path=str(VENDOR / f"scientific_core-{CORE_VERSION}-py3-none-any.whl"),
                warning=state.warning or (CORE_WARNING if CORE_VERSION != state.bundled.version else ""),
                installed=_installed())


def check(include_prereleases):
    return core_updates.latest(select(VENDOR).selected.version, include_prereleases)


def probe(pin, wheel, layer=None):
    """Use only the synthetic project. Check ACF in both directions across SDKs."""
    sample = demo_project()
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    try:
        result = subprocess.run(
            [str(python), "-I", "-B", str(ROOT / "laicp" / "core_probe.py"), str(wheel), pin.sha256,
             *(map(str, layer) if layer else [])],
            cwd=ROOT, input=sample.dump(), capture_output=True, timeout=60, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        restored = History.load(result.stdout)
        if not restored.can_undo or restored.settings != {**sample.settings, "name": "Проверка Scientific Core"}:
            raise ValueError("Ядро не сохранило изменение.")
        restored.undo()
        if restored.raw != sample.raw or restored.settings != sample.settings:
            raise ValueError("Проект изменился при проверке.")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError(f"Scientific Core {pin.version} не прошёл проверку совместимости с Ablate. "
                         "Текущая версия сохранена.") from exc


def _request(*arguments):
    if not _installed():
        raise ValueError(_ERRORS[3])
    # Only the small compiled helper requests UAC. It retrieves and verifies the
    # wheel independently, never importing code from Sci or a user's temp folder.
    try:
        result = subprocess.run([str(_HELPER), "request", *arguments], cwd=ROOT,
                                stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as exc:
        raise ValueError("Не удалось запустить помощник обновления Scientific Core.") from exc
    if result.returncode:
        raise ValueError(_ERRORS.get(result.returncode, "Ошибка помощника обновления Scientific Core."))


def install(release):
    if not _installed():
        raise ValueError(_ERRORS[3])
    pin = Pin(release.version, release.sha256)
    current = select(VENDOR)
    if version_key(pin.version) <= version_key(current.selected.version):
        raise ValueError("Уже выбрана эта или более новая версия ядра.")
    data = core_updates.download(release)
    with tempfile.TemporaryDirectory(prefix="Ablate-Core-") as directory:
        folder = Path(directory)
        pin.path(folder).write_bytes(data)
        probe(pin, pin.verify(folder))
    if select(VENDOR) != current:
        raise ValueError("Выбранное ядро изменилось. Повторите проверку.")
    _request("install", pin.version, pin.sha256)
    if select(VENDOR).selected != pin:
        raise ValueError("Не удалось подтвердить выбор обновлённого ядра.")


def rollback():
    target = select(VENDOR).previous
    if not target:
        raise ValueError("Предыдущая версия ядра недоступна.")
    _request("rollback")
    state = select(VENDOR)
    if state.warning or state.selected != target:
        raise ValueError("Не удалось подтвердить возврат к предыдущему ядру.")


def reset():
    target = select(VENDOR).bundled
    target.verify(VENDOR)
    _request("reset")
    if (VENDOR / "core-active.txt").exists() or select(VENDOR).selected != target:
        raise ValueError("Не удалось подтвердить возврат к комплектному ядру.")
