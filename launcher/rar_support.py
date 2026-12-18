"""Windows archive support for Sci. Checking never downloads or changes files."""
from functools import lru_cache
import gzip
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


# A self-contained RAR5 with one uncompressed file, test.pxp containing b"ok".
_PROBE = bytes.fromhex("526172211a070100c51a333203010000a924d47815020202040220"
                       "47dddc79000008746573742e7078706f6b19b23a3503050000")

# Pinned upstream MSYS2 UCRT64 packages and the individual binaries used by Sci.
# https://packages.msys2.org/packages/mingw-w64-ucrt-x86_64-unrar
_PACKAGES = (
    ("unrar-7.3.2-1", "6749cd92c63bdc73148a1f90e0a0b053db1e892dde1070d5f1e4cea21b5fe797",
     "unrar.exe", "36ec51ec749628570f5ed73554bcc8e9c1b7c093a09e2f33741a0f4dcc59c06c"),
    ("libgcc-16.2.0-7", "bc0ae31c582e0847964b4c8c4b55bb2404a9b7ddce7ebf0b176b6693b76e0c62",
     "libgcc_s_seh-1.dll", "44f6318f96eb2aaf6e90400bb1178ab6d55b01ae2cf24846d6b30d96e87e89dd"),
    ("libstdc++-16.2.0-7", "4dd4b216b0e92ffa160127dd50620372609e98cb219ff1c5dcb9b3fbfe153253",
     "libstdc++-6.dll", "098e4964e3c8179847f7a1c313d2e8020ca12df3f1d18878a417a8f54d41505a"),
    ("libwinpthread-14.0.0.r777.g38da246f8-2", "521ff237e112e56378d0a29457e88dabdccc1d8d1718d26cd813ab22e25ea875",
     "libwinpthread-1.dll", "8aea76a1541fa76faf73b2c44eeb718dacd988d05c5c6970761a5c4ef94b776c"),
)
# The builder verifies the vendor .zst archives and additionally pins their
# uncompressed tar streams so Python 3.11–3.13 need no third-party Zstandard module.
_TAR = {
    "unrar-7.3.2-1": "fa472f2cf847302f252f2f96737bcb792641b373bb2ae94f8dd0ee228299e796",
    "libgcc-16.2.0-7": "f8069452b4b2a71f4d66784f321bc88f54af19171f7771ffe9f8b9e21f55451b",
    "libstdc++-16.2.0-7": "1fd750fff57566028017bd9b5a9a5352bc24c342632308e25293ef2af93f5f9a",
    "libwinpthread-14.0.0.r777.g38da246f8-2": "05c877b54c7fd69515cf0954f5445970c6f29970c5109f5d33d4991b1f5e4230",
}
_LIMIT = 12 << 20
_RELEASE = "unrar-7.3.2-ucrt64-" + sha256(repr(_PACKAGES).encode()).hexdigest()[:10]
_HERE = Path(__file__).resolve().parent
ROOT = _HERE if (_HERE / "app.json").is_file() else _HERE.parent


def offline_packages():
    """Names and original MSYS2 SHA-256 hashes for the installer's offline directory."""
    return {package + ".tar.zst": checksum for package, checksum, _, _ in _PACKAGES}


@lru_cache(maxsize=4)
def _supports_rar5(exe, mtime_ns):
    # Windows releases ship different libarchive builds. Test the actual decoder
    # rather than inferring capabilities from the OS version. Wrap the fixture
    # in gzip because the Windows build cannot rewind a bare RAR5 on stdin.
    try:
        result = subprocess.run([exe, "-xOf", "-", "--", "test.pxp"],
                                input=gzip.compress(_PROBE), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=2,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and result.stdout == b"ok"


def system_tar():
    root = Path(os.environ.get("SystemRoot", ""))
    exe = root / "System32" / "tar.exe"
    try:
        if exe.is_absolute() and exe.is_file() and _supports_rar5(exe, exe.stat().st_mtime_ns):
            return exe
    except OSError:
        pass
    return None


@lru_cache(maxsize=8)
def _unrar_probe(exe, mtime_ns):
    try:
        with TemporaryDirectory() as temp:
            sample = Path(temp) / "test.rar"
            sample.write_bytes(_PROBE)
            probe = subprocess.run([exe, "p", "-cfg-", "-inul", "-p-", "--", sample, "test.pxp"],
                                   cwd=exe.parent, capture_output=True, timeout=5,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return probe.returncode == 0 and probe.stdout == b"ok"
    except (OSError, subprocess.SubprocessError):
        return False


def _working(exe):
    try:
        return exe.is_absolute() and exe.is_file() and _unrar_probe(exe, exe.stat().st_mtime_ns)
    except OSError:
        return False


def winrar():
    for var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        root = Path(os.environ.get(var, ""))
        exe = root / "WinRAR" / "UnRAR.exe"
        if _working(exe):
            return exe
    return None


def _verified(folder):
    try:
        for _, _, name, digest in _PACKAGES:
            path = folder / name
            if (not path.is_file() or path.is_symlink() or path.stat().st_size > _LIMIT
                    or sha256(path.read_bytes()).hexdigest() != digest):
                return False
    except OSError:
        return False
    return True


def installed(root):
    tools = root / "tools"
    if not tools.is_absolute() or not tools.is_dir():
        return None
    for folder in (tools / _RELEASE, *tools.glob(_RELEASE + "-repair-*")):
        if _verified(folder) and _working(folder / "unrar.exe"):
            return folder / "unrar.exe"
    return None


def available(root):
    return os.name != "nt" or bool(winrar() or installed(root) or system_tar())


def _download(package):
    from urllib.request import urlopen
    name = "mingw-w64-ucrt-x86_64-" + package + "-any.pkg.tar.zst"
    for host in ("repo.msys2.org", "mirror.msys2.org"):
        try:
            with urlopen(f"https://{host}/mingw/ucrt64/{name}", timeout=25) as response:
                return response.read(_LIMIT + 1)
        except OSError:
            if host == "mirror.msys2.org":
                raise


def _read_package(package, checksum):
    # Never mix local and remote packages. Standalone Sci repair still has its
    # existing download path when no installer payload is present.
    folder = ROOT / "offline"
    if not os.path.lexists(folder):
        if os.environ.get("ABLATE_OFFLINE_SETUP") == "1":
            raise ValueError("Отсутствуют локальные компоненты UnRAR.")
        return _download(package), checksum, "r:zst"
    path = folder / (package + ".tar")
    if os.path.lexists(path):
        checksum, mode = _TAR[package], "r:"
    else:
        path = folder / (package + ".tar.zst")
        mode = "r:zst"
    if path.is_symlink() or not path.is_file() or path.resolve() != path:
        raise ValueError(f"Восстановите файл установщика offline/{path.name}.")
    with path.open("rb") as stream:
        return stream.read(_LIMIT + 1), checksum, mode


def _stage(dest):
    from io import BytesIO
    import tarfile
    for package, checksum, binary, digest in _PACKAGES:
        blob, checksum, mode = _read_package(package, checksum)
        if len(blob) > _LIMIT or sha256(blob).hexdigest() != checksum:
            raise ValueError(f"{package}: SHA-256")
        with tarfile.open(fileobj=BytesIO(blob), mode=mode) as archive:
            for entry in archive:
                if not entry.isreg() or not 0 <= entry.size <= _LIMIT:
                    continue
                if entry.name == "ucrt64/bin/" + binary:
                    out = dest / binary
                elif entry.name.startswith("ucrt64/share/licenses/"):
                    out = dest / "licenses" / package / Path(entry.name).name
                    out.parent.mkdir(parents=True, exist_ok=True)
                else:
                    continue
                with archive.extractfile(entry) as stream:
                    out.write_bytes(stream.read(_LIMIT + 1))
    if not _verified(dest):
        raise ValueError("UnRAR: SHA-256")


def install(root):
    """Publish a verified, working reader without writing to Python or the global PATH."""
    if available(root):
        return
    tools = root / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    if tools.resolve() != root.resolve() / "tools":
        raise ValueError("Sci/tools")
    target = tools / _RELEASE
    with TemporaryDirectory(dir=tools) as temp:
        dest = Path(temp) / "reader"
        dest.mkdir()
        _stage(dest)
        if not _working(dest / "unrar.exe"):
            raise ValueError("UnRAR: RAR5")
        if installed(root):
            return
        # Never overwrite an existing damaged installation or unrelated files.
        if os.path.lexists(target):
            target = tools / (_RELEASE + "-repair-" + Path(temp).name)
        # Windows can briefly retain the executable handle after the test exits.
        for delay in (0.05, 0.1, 0.2, 0.4, 0.8, None):
            try:
                dest.rename(target)
                return
            except PermissionError:
                if delay is None:
                    raise
                time.sleep(delay)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--install" or not Path(sys.argv[2]).is_absolute():
        raise SystemExit(2)
    install(Path(sys.argv[2]))
