"""Tint the shared icon masks with the active Tk theme, without loading Qt."""
from base64 import b85decode
import struct
import tkinter as tk
import zlib

from .tk_icon_data import DATA, NAMES

_MASKS = zlib.decompress(b85decode(DATA))


def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def photo(master, name, color):
    start = NAMES.index(name)*256
    alpha = _MASKS[start:start+256]
    rgb = bytes.fromhex(color.lstrip("#"))
    pixels = b"".join(b"\0" + b"".join(rgb + bytes([v]) for v in alpha[i:i+16]) for i in range(0, 256, 16))
    image = (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0))
             + _chunk(b"IDAT", zlib.compress(pixels)) + _chunk(b"IEND", b""))
    return tk.PhotoImage(master=master, data=image, format="png")


def set_icon(d, button, name, primary=False):
    if name not in NAMES:
        return
    button.symbol = (name, primary)
    color = d.palette["strong" if primary else "accent"]
    button.icon = photo(d.root, name, color)
    button.configure(image=button.icon, compound="left")

