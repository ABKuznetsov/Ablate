"""Windows COM automation of OrgLab (OPJ) or an isolated Origin instance (OPJU).

No interface to an active application is used.
https://docs.originlab.com/orglab/orglab/
https://docs.originlab.com/com/classes/application/
"""
from array import array
import ctypes as C
from math import isfinite
import os
from pathlib import Path
import re
import sys
from uuid import UUID


_MISSING = -1.23456789e-300  # https://docs.originlab.com/origin-help/number-in-origin/
_AXIS = {"X": 3, "Y": 0, "": 1, "ED": 1}
_P = C.c_void_p
_I = C.c_int32
_IID_NULL = bytes(16)
_IDISPATCH = UUID("00020400-0000-0000-C000-000000000046").bytes_le


def _orglabs():
    """Only registered pre-2023 writers with a DLL still present on disk."""
    import winreg
    root = winreg.HKEY_CLASSES_ROOT
    candidates = []
    with winreg.OpenKey(root, "") as keys:
        for i in range(winreg.QueryInfoKey(keys)[0]):
            try:
                name = winreg.EnumKey(keys, i)
            except OSError:
                continue
            m = re.fullmatch(r"OrgLab(8|9|9\d{2})\.Application", name, re.I)
            if not m:
                continue
            try:
                clsid = winreg.QueryValue(root, name + r"\CLSID")
                path = winreg.QueryValue(root, rf"CLSID\{clsid}\InProcServer32")
            except OSError:
                continue
            dll = Path(os.path.expandvars(path.strip('"')))
            if dll.is_absolute() and dll.is_file():
                # Prefer the standalone library over a bundled viewer component.
                candidates.append((1000 if m[1] == "9" else int(m[1]), name))
    return [name for _, name in sorted(candidates, reverse=True)]


def _format(values):
    if any(isinstance(v, str) for v in values):
        return 1 if all(v is None or isinstance(v, str) for v in values) else 9
    return 0


def _check(sheets, legacy):
    maximum = 255 if legacy else 1024
    if not 1 <= len(sheets) <= maximum:
        raise ValueError(f"Origin requires 1–{maximum} worksheets.")
    names = set()
    for sheet in sheets:
        name, columns, plot = sheet["name"], sheet["columns"], sheet["plot"]
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}", name) or name.lower() in names:
            raise ValueError("Invalid or duplicate Origin worksheet name.")
        names.add(name.lower())
        if not 1 <= len(columns) <= 65500:
            raise ValueError("Invalid number of Origin columns.")
        axes = [col["axis"] for col in columns]
        if plot and ("X" not in axes or "Y" not in axes):
            raise ValueError("A line plot needs X and Y columns.")
        for col in columns:
            if any(not isinstance(col[k], str) or "\0" in col[k] for k in ("name", "unit", "comment")):
                raise ValueError("Invalid Origin label.")
            if col["axis"] not in _AXIS:
                raise ValueError("Invalid Origin column designation.")
            for v in col["values"]:
                if v is None:
                    continue
                if isinstance(v, str):
                    if "\0" in v or (plot and col["axis"]):
                        raise ValueError("Invalid Origin text or plotted data.")
                elif (type(v) not in (int, float) or (type(v) is int and abs(v) > 2**53)
                      or not isfinite(v) or v == _MISSING):
                    raise ValueError("Invalid numeric value for Origin.")


def legacy_available():
    """Inspect registration only. No DLL loads or COM calls while opening a dialog."""
    try:
        return sys.platform == "win32" and bool(_orglabs())
    except OSError:
        return False


class _Value(C.Union):
    # VARIANT's two-pointer record member controls its layout on 64-bit Windows.
    _fields_ = [("pointer", _P), ("integer", _I), ("real", C.c_double),
                ("boolean", C.c_short), ("pair", _P * 2)]


class _Variant(C.Structure):
    _fields_ = [("vt", C.c_ushort), ("reserved", C.c_ushort * 3), ("data", _Value)]


class _Parameters(C.Structure):
    _fields_ = [("args", C.POINTER(_Variant)), ("named", C.POINTER(_I)),
                ("size", _I), ("named_count", _I)]


def _invoke(pointer, index, types, *args):
    vtable = C.cast(pointer, C.POINTER(C.POINTER(_P))).contents
    call = C.WINFUNCTYPE(_I, _P, *types)(vtable[index])
    result = call(pointer, *args)
    if result < 0:
        raise OSError(f"HRESULT 0x{result & 0xffffffff:08x}")


class _Dispatch:
    """Minimal IDispatch for a single apartment, without pywin32 or a generated typelib."""
    def __init__(self, pointer, session):
        self.ptr = pointer
        self.session = session
        session.objects.append(pointer)

    def _invoke(self, name, flags, values):
        key = _I()
        names = (C.c_wchar_p * 1)(name)
        args = (_Variant * len(values))()
        params = _Parameters(args, C.pointer(_I(-3)) if flags == 4 else None, len(values), int(flags == 4))
        out = _Variant()
        try:
            # IDispatch::GetIDsOfNames and Invoke. COM expects arguments right to left.
            _invoke(self.ptr, 5, (_P, _P, _I, _I, _P), _IID_NULL, names, 1, 0, C.byref(key))
            for arg, value in zip(args, reversed(values)):
                self.session.pack(arg, value)
            _invoke(self.ptr, 6, (_I, _P, _I, C.c_ushort, _P, _P, _P, _P),
                    key, _IID_NULL, 0, flags, C.byref(params), C.byref(out), None, None)
            if out.vt == 0x2005:
                return self.session._unpack(out)
            if out.vt == 9 and not out.data.pointer:
                raise RuntimeError(f"Origin.{name} returned no object.")
            if out.vt == 9 and out.data.pointer:
                out.vt = 0  # released with the session
                return _Dispatch(out.data.pointer, self.session)
            if out.vt == 8:
                return C.wstring_at(out.data.pointer) if out.data.pointer else ""
            if out.vt == 11:
                return bool(out.data.boolean)
            if out.vt in (2, 3):
                return out.data.integer
            if out.vt == 5:
                return out.data.real
            if out.vt:
                raise RuntimeError(f"Unknown return type {out.vt} for {name}")
        except OSError as exc:
            raise RuntimeError(f"Origin.{name}: {exc}") from exc
        finally:
            self.session.automation.VariantClear(C.byref(out))
            for arg in args:
                if arg.vt != 9:  # dispatch arguments are borrowed from this session
                    self.session.automation.VariantClear(C.byref(arg))

    def call(self, name, *values):
        return self._invoke(name, 1, values)

    def get(self, name, *values):
        return self._invoke(name, 2, values)

    def set(self, name, value):
        self._invoke(name, 4, (value,))


class _Session:
    def __init__(self, legacy):
        self.legacy = legacy
        self.ole = C.OleDLL("ole32")
        self.automation = C.WinDLL("oleaut32")
        self.automation.SysAllocString.restype = _P
        self.automation.SafeArrayCreateVector.restype = _P
        self.objects = []

    def pack(self, arg, value):
        if isinstance(value, str):
            arg.vt, arg.data.pointer = 8, self.automation.SysAllocString(value)
        elif isinstance(value, int):
            arg.vt, arg.data.integer = 3, value
        elif isinstance(value, float):
            arg.vt, arg.data.real = 5, value
        elif isinstance(value, _Dispatch):
            arg.vt, arg.data.pointer = 9, value.ptr
        else:
            self._array(arg, value)


    def _array(self, arg, values):
        kind = _format(values)
        vt = {0: 5, 1: 8, 9: 12}[kind]  # R8 / BSTR / VARIANT
        count = len(values)
        ptr = self.automation.SafeArrayCreateVector(vt, 0, count)
        if not ptr:
            raise MemoryError("Origin SAFEARRAY")
        arg.vt, arg.data.pointer = 0x2000 | vt, ptr
        data = _P()
        if self.automation.SafeArrayAccessData(_P(ptr), C.byref(data)):
            raise RuntimeError("Origin SAFEARRAY access failed")
        try:
            if kind == 0:
                column = array("d", (_MISSING if v is None else v for v in values))
                C.memmove(data, column.buffer_info()[0], len(column) * 8)
            elif kind == 1:
                strings = C.cast(data, C.POINTER(_P))
                for i, v in enumerate(values):
                    strings[i] = self.automation.SysAllocString(v or "")
            else:
                cells = C.cast(data, C.POINTER(_Variant))
                for i, v in enumerate(values):
                    self.pack(cells[i], v if isinstance(v, str) else float(_MISSING if v is None else v))
        finally:
            self.automation.SafeArrayUnaccessData(_P(ptr))

    def _unpack(self, out):
        data = _P()
        ptr = _P(out.data.pointer)
        count = _I()
        start = _I()
        if (self.automation.SafeArrayGetDim(ptr) != 1
                or self.automation.SafeArrayGetLBound(ptr, 1, C.byref(start))
                or self.automation.SafeArrayGetUBound(ptr, 1, C.byref(count))
                or self.automation.SafeArrayAccessData(ptr, C.byref(data))):
            raise RuntimeError("Expected one Origin column.")
        try:
            return C.cast(data, C.POINTER(C.c_double))[:count.value - start.value + 1]
        finally:
            self.automation.SafeArrayUnaccessData(ptr)

    def __enter__(self):
        self.ole.CoInitialize(None)
        try:
            choices = _orglabs() if self.legacy else ["Origin.Application"]
            if not choices:
                raise RuntimeError("Для OPJ нужен OrgLab9. Origin 2023 и новее сохраняет только OPJU.")
            for progid in choices:
                clsid, obj = C.create_string_buffer(16), _P()
                try:
                    self.ole.CLSIDFromProgID(progid, clsid)
                    self.ole.CoCreateInstance(clsid, None, 1 if self.legacy else 4, _IDISPATCH, C.byref(obj))
                except OSError:
                    if progid == choices[-1]:
                        raise
                    continue
                return _Dispatch(obj, self)
        except BaseException:
            self.ole.CoUninitialize()
            raise

    def __exit__(self, *exc):
        try:
            for ptr in reversed(self.objects):
                _invoke(ptr, 2, ())  # IUnknown::Release
        finally:
            self.objects.clear()
            self.ole.CoUninitialize()


def _plot(app, ws, sheet):
    name = app.call("CreatePage", 3, "", "Origin", 2)
    if not name:
        raise RuntimeError("Origin could not create a graph.")
    layer = app.call("FindGraphLayer", name)
    layer.get("Parent").set("LongName", sheet["name"])
    columns = sheet["columns"]
    x = next(i for i, c in enumerate(columns) if c["axis"] == "X")
    ys = [i for i, c in enumerate(columns) if c["axis"] == "Y"]
    plots = layer.get("DataPlots")
    for y in ys:
        data = ws.call("NewDataRange")
        data.call("Add", "X", ws, 0, x, -1, x)
        data.call("Add", "Y", ws, 0, y, -1, y)
        if y+1 < len(columns) and columns[y+1]["axis"] == "ED" and any(v is not None for v in columns[y+1]["values"]):
            data.call("Add", "ED", ws, 0, y+1, -1, y+1)
        plots.call("Add", data, 200)  # IDM_PLOT_LINE
    if plots.get("Count") < len(ys):
        raise RuntimeError("Origin did not plot all Y columns.")
    if len(ys) > 1:
        layer.call("Execute", "layer -g;")
    if sheet.get("log") is True:
        layer.call("Execute", "layer.y.type=2;")
    layer.call("Execute", "layer -a; legend -r;")
    label_column = sheet.get("x_tick_labels")
    if type(label_column) is int and 0 <= label_column < len(columns):
        book = ws.get("Parent").get("Name")
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", book):
            stride = sheet.get("x_stride", 1)
            if type(stride) is int and stride >= 1:
                layer.call("Execute", f"layer.x.inc={stride};")
            layer.call("Execute", f"range ablateTicks=[{book}]{sheet['name']}!col({label_column+1}); axis -ps X T ablateTicks;")
    step = sheet.get("x_step")
    if type(step) in (float, int) and isfinite(step) and step > 0:
        layer.call("Execute", f"layer.x.inc={step:.12g};")


def _write(app, path, sheets, orglab):
    if not app.call("NewProject"):
        raise RuntimeError("Origin could not create a project.")
    name = app.call("CreatePage", 2, "Ablate", "" if orglab else "Origin", 2)
    if not name:
        raise RuntimeError("Origin could not create a workbook.")
    ws = app.call("FindWorksheet", name if orglab else f"[{name}]1")
    layers = ws.get("Parent").get("Layers")
    for i, sheet in enumerate(sheets):
        if i:
            ws = layers.call("Add", sheet["name"])
        ws.set("Name", sheet["name"])
        ws.set("Cols", len(sheet["columns"]))
        columns = ws.get("Columns")
        for idx, col in enumerate(sheet["columns"]):
            column = columns.get("Item", idx)
            column.set("LongName", col["name"])
            column.set("Units", col["unit"])
            column.set("Comments", col["comment"])
            column.set("Type", _AXIS[col["axis"]])
            values = col["values"]
            column.set("DataFormat", _format(values))
            if values and not column.call("SetData", values, 0):
                raise RuntimeError(f"Could not write {sheet['name']} column {idx+1}.")
        if sheet["plot"] and not orglab:
            _plot(app, ws, sheet)
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    if not app.call("Save", str(path)):
        raise RuntimeError("Origin.Save failed.")


def build(path: Path, sheets: list[dict], *, workbook_only=False) -> None:
    """Write a new private staging file. OPJ and workbook-only OPJU use OrgLab."""
    path = Path(path).absolute()
    if path.suffix.lower() not in (".opj", ".opju"):
        raise ValueError("Expected an .opj or .opju path.")
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    if not path.parent.is_dir():
        raise FileNotFoundError(path.parent)
    legacy = path.suffix.lower() == ".opj"
    _check(sheets, legacy)
    if sys.platform != "win32":
        raise RuntimeError("Origin COM requires Windows.")
    orglab = legacy or workbook_only
    with _Session(orglab) as app:
        try:
            _write(app, path, sheets, orglab)
            # Release Origin's open project before its asynchronous shutdown.
            if not orglab:
                app.call("NewProject")
        finally:
            app.call("Exit")
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError("Origin did not create an " + path.suffix + " file.")
    if legacy:
        with path.open("rb") as stream:
            if stream.read(5) == b"CPYUA":
                raise RuntimeError("Origin created OPJU instead of legacy OPJ.")
