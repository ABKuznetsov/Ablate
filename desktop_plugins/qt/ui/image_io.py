"""Stream native Qt images directly to an atomic destination."""
from contextlib import contextmanager

from PySide6.QtCore import QIODevice, QSaveFile


@contextmanager
def image_device(path):
    target = QSaveFile(str(path))
    if not target.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(target.errorString())
    try:
        yield target
    except BaseException:
        target.cancelWriting()
        raise
    if not target.commit():
        raise OSError(target.errorString())


def save_png(path, image):
    with image_device(path) as target:
        if not image.save(target, "PNG"):
            raise OSError("Не удалось записать PNG.")
