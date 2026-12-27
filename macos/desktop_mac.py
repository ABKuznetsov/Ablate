import sys, os, subprocess, tempfile, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from launcher import sci, fast_start
from laicp import shell_plugins as shells, qt_plugin, extensions
import app

def install():
    folder=Path(sys.prefix)
    if not (folder/".ablate-created").is_file() or any(folder.glob("lib/python*/site-packages/PySide6")):
        return sci.install_qt()
    with tempfile.TemporaryDirectory() as tmp:
        files=[]
        for row in (ROOT/"qt-mac.txt").read_text().splitlines():
            url,digest=row.split()
            dest=Path(tmp)/url.split("/")[-1]
            subprocess.run(["/usr/bin/curl","-q","-fsS","--retry","2","--retry-all-errors",
                            "--connect-timeout","6","--max-time","600","-o",dest,url],check=True)
            if digest not in (ROOT/"requirements.txt").read_text() or hashlib.sha256(dest.read_bytes()).hexdigest()!=digest:
                raise ValueError("Invalid Qt archive")
            files.append(dest)
        subprocess.run([sys.executable,"-IB","-m","pip","--isolated","install","--no-index","--no-deps",*files],check=True)
    return folder

def setup_qt():
    import tkinter as tk
    from tkinter import ttk
    from concurrent.futures import ThreadPoolExecutor
    win=tk.Tk()
    win.title("Ablate")
    ttk.Label(win,text="Подготовка полного интерфейса и инструментов оформления графиков · 125 МБ",padding=18).pack()
    bar=ttk.Progressbar(win,mode="indeterminate")
    bar.pack(fill="x",padx=18,pady=12)
    bar.start()
    win.protocol("WM_DELETE_WINDOW",win.bell)
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(install)
        def poll():
            if future.done():
                win.destroy()
            else:
                win.after(150,poll)
        poll()
        win.mainloop()
        future.result()

def configure():
    profile=shells._profile()
    marker=profile/"mac-default-v2"
    config=Path("/Library/Application Support/Ablate/default-shell")
    default="tk" if config.exists() and config.read_text().strip()=="tk" else "shell-qt"
    key=shells.preference() if marker.exists() and marker.read_text()==default and (profile/"shell.json").exists() else default
    if key=="shell-qt" and key not in dict(shells.choices()):
        manager=extensions.controller()
        if manager.host.verify(key)!=qt_plugin.bundled_pin():
            raise ValueError("Qt bundle unavailable")
        manager.configure(key,True,["ui.shell"],manager.center.policy(key)["settings"])
    shells.select(key)
    marker.write_text(default)
    return key

def main():
    if "--smoke-test" in sys.argv:
        from laicp import CORE_VERSION
        print("Scientific Core", CORE_VERSION, flush=True)
        manager = extensions.controller()
        print("Verified isotope-overlap", manager.host.verify("isotope-overlap").version, flush=True)
    if sys.argv[1:]==["--setup-qt"]:
        setup_qt()
        return 0
    if sys.argv[1:2]==["--cli"]:
        return app.main()
    if "--safe-tk" in sys.argv:
        return app.main()
    key=configure()
    if key=="shell-qt":
        found=sci.existing_qt(fast_start.sci_root(),current=True)
        if not found and "--smoke-test" not in sys.argv:
            state=subprocess.run(["/usr/sbin/scutil","-r","files.pythonhosted.org"],capture_output=True,text=True)
            if "not reachable" not in state.stdout.lower():
                subprocess.run([sys.executable,"-IB",__file__,"--setup-qt"])
                found=sci.existing_qt(fast_start.sci_root(),current=True)
        if found and found.resolve()!=Path(sys.prefix).resolve():
            python=sci.python_in(found)
            os.execv(python,[python,"-IB",__file__,*sys.argv[1:]])
        if not found:
            key="tk"
    print(sys.executable,key,flush=True)
    if key=="tk":
        if "--smoke-test" in sys.argv:
            import tkinter,laicp.tk_shell
            print(tkinter.Tcl().eval("info patchlevel"))
            return 0
        sys.argv.append("--safe-tk")
    elif key=="shell-qt":
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QEvent,QTimer
        class MacApplication(QApplication):
            def event(self,event):
                if event.type()==QEvent.Type.FileOpen and event.file():
                    path=Path(event.file())
                    QTimer.singleShot(0,lambda:self.open_project(path))
                    return True
                return super().event(event)
            def open_project(self,path):
                for widget in self.topLevelWidgets():
                    if hasattr(widget,"load_paths"):
                        widget.load_paths([path])
                        return
        qt=MacApplication(sys.argv)
        if "--smoke-test" in sys.argv:
            sys.argv.remove("--smoke-test")
            def verify():
                windows=[w for w in qt.topLevelWidgets() if hasattr(w,"load_paths") and w.isVisible()]
                print([w.windowTitle() for w in windows],flush=True)
                qt.exit(0 if windows else 1)
            QTimer.singleShot(400,verify)
    return app.main()

if __name__=="__main__":
    sys.exit(main())
