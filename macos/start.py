import os, sys, tempfile, subprocess, hashlib, fcntl
from pathlib import Path

resources = Path(sys.executable).parent.parent / "Resources"
root = Path(os.environ.get("ABLATE_SCI_ROOT", Path.home() / "Library/Application Support/Sci"))
root.mkdir(parents=True, exist_ok=True)
env = {k:v for k,v in os.environ.items() if not k.startswith(("_PYI_", "DYLD_", "PYTHON")) and k not in ("TCL_LIBRARY","TK_LIBRARY","VIRTUAL_ENV","QT_PLUGIN_PATH")}
with (root / ".ablate-setup.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    for folder in (root/"env",root/"env-arm64"):
        python = folder / "bin/python"
        if python.is_file() and not (folder/".installing").exists() and subprocess.run(
            [python,"-IB",resources/"launcher/fast_start.py","--check"],env=env).returncode == 0:
            break
    else:
        base = root/"runtimes/python-3.13.18-arm64"
        if not base.exists():
            base.parent.mkdir(exist_ok=True)
            archive=resources/"python.tar.gz"
            if hashlib.sha256(archive.read_bytes()).hexdigest() != "d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8":
                raise ValueError("Invalid Python archive")
            with tempfile.TemporaryDirectory(dir=base.parent) as tmp:
                subprocess.run(["/usr/bin/tar","-xzf",archive,"-C",tmp],check=True)
                (Path(tmp)/"python").rename(base)
        python=base/"bin/python3"
        folder=root/"env"
        if not os.path.lexists(folder):
            folder.mkdir()
            (folder/".installing").touch()
            try:
                subprocess.run([python,"-IB","-m","venv",folder],env=env,check=True)
                (folder/".ablate-created").touch()
                (folder/".installing").unlink()
                python=folder/"bin/python"
            except subprocess.CalledProcessError:
                folder.rename(root/("env-recovery."+str(os.getpid())))
os.execve(python,[python,"-IB",resources/"desktop_mac.py",*sys.argv[1:]],env)
