"""System surfaces with Ablate's amethyst accent, independent of plot colors."""
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from .notation import isotope
from .presentation import PALETTE
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

_PATHS = {
  'compare':'M3 4v16h18M5 14l4-7 5 7 6-10M5 18l5-4 4 3 6-6',
  'settings':'M9 4 10 2h4l1 2 2 1 2-.4 2 3.5-1.6 1.8v4.2l1.6 1.8-2 3.5-2-.4-2 1-1 2h-4l-1-2-2-1-2 .4-2-3.5 1.6-1.8V9.9L3 8.1l2-3.5L7 5ZM16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z',
  'panels':'M2 4h20v16H2ZM8 4v16M16 4v16M10 12h4m-3-2-2 2 2 2m2-4 2 2-2 2',
  'periodic':'M2 4h4v6h12V4h4v15H2zM2 14h20M6 10v9M10 10v9M14 10v9M18 10v9M7 22h12',
  'plugins':'M4 5h5a3 3 0 1 1 6 0h4v5a3 3 0 1 1 0 6v5h-5a3 3 0 1 0-6 0H4v-5a3 3 0 1 0 0-6Z',
  'hide_left':'M3 4h18v16H3ZM9 4v16m7-11-3 3 3 3',
  'show_left':'M3 4h18v16H3ZM9 4v16m4-11 3 3-3 3',
  'undo':'M9 5 3 11l6 6M3 11h11a6 6 0 0 1 6 6v2',
  'redo':'m15 5 6 6-6 6m6-6H10a6 6 0 0 0-6 6v2',
  'save':'M5 3h12l4 4v13a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5q0-2 2-2ZM8 3v6h8V3M7 21v-8h10v8',
  'upload':'M4 15v4q0 2 2 2h12q2 0 2-2v-4M12 16V3m-5 5 5-5 5 5',
  'download':'M4 16v3q0 2 2 2h12q2 0 2-2v-3M12 3v13m-5-5 5 5 5-5',
  'image':'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 17l5-5 4 4 4-5 5 5M11 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 0 1 3 0Z',
  'folder':'M4 5h6l2 3h8q2 0 2 2v8q0 2-2 2H4q-2 0-2-2V7q0-2 2-2ZM2 10h20',
  'down':'m6 9 6 6 6-6', 'right':'m9 6 6 6-6 6', 'left':'m15 6-6 6 6 6',
  'plus':'M5 12h14M12 5v14', 'minus':'M5 12h14', 'close':'M6 6l12 12M6 18 18 6',
  'keyboard':'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2ZM5 9h.4M9.5 9h.4M14 9h.4M18.5 9h.4M5 12h.4M9.5 12h.4M14 12h.4M18.5 12h.4M8 15.5h8',
  'search':'M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  'edit':'m4 15-1 6 6-1L21 8q1-1 0-2l-3-3q-1-1-2 0ZM14 5l5 5',
  'help':'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 5 2.2Q12 12 12 14M12 17v.2',
  'cal':'M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0ZM18 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z',
  'spot':'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM12 2v5M12 17v5M2 12h5m10 0h5M12 12v.1',
  'profile':'M3 4v16h18M6 14l4-5 4 3 6-7',
  'signal':'M2 13h4l3-10 5 18 3-12 2 4h3',
  'timeline':'M2 19h20M2 15h1V6h4v9h3V3h4v12h3V8h4v7h1',
  'fft':'M3 18v-3m4 3V9m5 9V3m5 15V8m4 10v-4',
  'ref':'m12 2 9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5M12 12v10',
  'fit':'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  'reset':'M3 11a9 9 0 1 1 2 7M3 5v6h6',
  'check':'m4 12 5 5L20 6',
  'pending':'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  'warning':'M12 3 2 20h20ZM12 9v5M12 17v.2',
  'error':'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9l6 6m0-6-6 6',
  'laser':'M12 2v5m0 10v5M2 12h5m10 0h5M5 5l3 3m8 8 3 3M5 19l3-3m8-8 3-3M12 12v.1',
  'speed':'M3 18a10 10 0 1 1 18 0ZM12 14l4-6M13 14a1 1 0 1 1-2 0 1 1 0 1 1 2 0Z',
  'table':'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 9h18M3 15h18M10 9v12',
  'auto':'m4 20 12-12 2 2L6 22ZM7 3v6M4 6h6m9-4v4m-2-2h4m-3 11v6m-3-3h6',
  'trash':'M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3m-5 4v7m4-7v7',
  'copy':'M8 8h13v13H8ZM4 16H3V3h13v1'
}

# The workstation's accent may be any hue. Keep this pair separate from
# PALETTE so switching themes never changes the meaning of an isotope color.
_VIOLET_LIGHT = "#7435b1"
_VIOLET_DARK = "#bc8af4"



def icon(name, color=None):
    if color is None:
        color = colors()["accent_text"]
    data = f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24">
    <path d="{_PATHS[name]}" stroke="{color}" stroke-width="1.85" fill="none"
    stroke-linejoin="round" stroke-linecap="round"/></svg>"""
    image = QPixmap(48, 48)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(data.encode()).render(painter)
    painter.end()
    return QIcon(image)


def _mix(a, b, weight):
    a, b = QColor(a), QColor(b)
    return QColor.fromRgbF(*(x*(1-weight)+y*weight for x, y in zip(a.getRgbF()[:3], b.getRgbF()[:3]))).name()


def _luminance(color):
    def linear(c):
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055)**2.4
    r, g, b = map(linear, QColor(color).getRgbF()[:3])
    return .2126*r + .7152*g + .0722*b


def _contrast(color, surface):
    a, b = sorted((_luminance(color), _luminance(surface)))
    return (b + .05)/(a + .05)


def _ink(color, base, fallback):
    for weight in (0, .25, .50, .75):
        ink = _mix(color, fallback, weight)
        if _contrast(ink, base) >= 4.5:
            return ink
    return fallback


def _on_color(bg, preferred=None):
    if preferred and _contrast(preferred, bg) >= 4.5:
        return preferred
    return "#ffffff" if _luminance(bg) < .179 else "#000000"


def channel_style(color, on):
    # The chip encodes a scientific series, with the same hue as the white plot.
    fill = (f"color:{_on_color(color)};background:{color};border:1px solid {color};"
            if on else "background:transparent;")
    return "QPushButton {padding:0 7px;min-height:0;border-radius:4px;font-weight:600;" + fill + "}"


def colors():
    """Always read the application palette, never our own styled widget palette."""
    p = QGuiApplication.palette()
    base = p.base().color().name()
    text = p.text().color().name()
    dark = _luminance(base) < _luminance(text)
    accent = _VIOLET_DARK if dark else _VIOLET_LIGHT
    strong = _on_color(accent, "#241039" if dark else "#ffffff")
    selected = _mix(accent, base, .12)
    accent_text = _ink("#cca5f5" if dark else "#632a9f", base, text)
    # Windows can leave AlternateBase white on a dark desktop. Derive a
    # subtle second surface from the actual application colours in both themes.
    alt = _mix(base, text, .055)
    if _contrast(text, alt) < 4.5:
        alt = base
    return dict(bg=p.window().color().name(), window_text=p.windowText().color().name(),
                panel=base, alt=alt, text=text,
                button=p.button().color().name(), button_text=p.buttonText().color().name(),
                selected=selected, selection_text=_on_color(selected, strong),
                accent=accent, strong=strong, accent_text=accent_text,
                muted=_ink(_mix(text, base, .30), alt, text),
                border=_mix(base, text, .23), hover=_mix(base, accent, .13),
                disabled=p.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText).name(),
                tip=p.toolTipBase().color().name(), tip_text=p.toolTipText().color().name())


def set_symbol(widget, symbol, palette=None):
    palette = palette or colors()
    widget.setProperty("actionSymbol", symbol)
    role = "strong" if widget.objectName() in ("primary", "blue") else "accent_text"
    widget.setIcon(icon(symbol, palette[role]))


@lru_cache(maxsize=1)
def _arrow_folder():
    # QSS image URLs need actual files, including when running from a zip.
    return TemporaryDirectory(prefix="ablate-icons-")


@lru_cache(maxsize=12)
def _arrows(color, width):
    paths = {"down": "M2 4l5 5 5-5", "up": "M2 10l5-5 5 5", "right": "M4 2l5 5-5 5"}
    images = {}
    try:
        for name, path in paths.items():
            dest = Path(_arrow_folder().name) / f"{name}-{color[1:]}.svg"
            if not dest.exists():
                dest.write_text(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 14 14">'
                    f'<path fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" '
                    f'stroke-linejoin="round" d="{path}"/></svg>', encoding="ascii")
            images[name] = f'image:url("{dest.as_posix()}")'
    except OSError:
        return ""
    spin = min(width, 10)
    space = width + 8
    return f"""
    QComboBox, QSpinBox, QDoubleSpinBox {{padding-right:{space}px}}
    QComboBox::drop-down {{subcontrol-origin:border;subcontrol-position:top right;border:none;width:{space}px}}
    QComboBox::down-arrow, QPushButton::menu-indicator, QToolButton::menu-indicator,
    QHeaderView::down-arrow {{ {images["down"]};width:{width}px;height:{width}px }}
    QHeaderView::up-arrow {{ {images["up"]};width:{width}px;height:{width}px }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin:border;subcontrol-position:top right;width:{space}px;border:none}}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin:border;subcontrol-position:bottom right;width:{space}px;border:none}}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ {images["up"]};width:{spin}px;height:{spin}px }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ {images["down"]};width:{spin}px;height:{spin}px }}
    QTreeView::branch:has-children:open {{ {images["down"]} }}
    QTreeView::branch:has-children:closed, QMenu::right-arrow {{ {images["right"]} }}
    """


def theme(text_scale=100, button_scale=100, palette=None, table_scale=100):
    c = palette or colors()
    def f(px):
        return round(px*text_scale/100)
    def b(px):
        return round(px*button_scale/100)
    bg, base, text = c["bg"], c["panel"], c["text"]
    border, selection, accent = c["border"], c["selected"], c["accent"]
    accent_text, muted = c["accent_text"], c["muted"]
    hover, alt = c["hover"], c["alt"]
    bg_ink, sig_ink = (_ink(hue, alt, text) for hue in ("#58669c", "#047d70"))
    warning = _mix(base, "#df9717", .18)
    mask_red = "#ff929d" if _luminance(base) < _luminance(text) else "#b12136"
    mask_hover = _mix(base, mask_red, .17)
    mask_ink = _ink(mask_red, mask_hover, text)
    mask_label = _on_color(mask_ink, "#310810")
    return f"""
    QMainWindow, QDialog, QWidget#body, QScrollArea > QWidget > QWidget {{background:{bg}}}
    QWidget {{color:{c['window_text']};font-size:{f(13)}px;
        selection-background-color:{selection};selection-color:{c['selection_text']}}}
    QLabel {{background:transparent}}
    QFrame#panel, QWidget#rightBody {{background:{base};border:1px solid {border};border-radius:8px}}
    QFrame#plotFrame QScrollArea, QFrame#plotFrame QScrollArea > QWidget {{
        background:white;color:#243446;border:none}}
    QFrame#plotFrame {{background:{base};border:none}}
    QFrame#barGroup {{background:{base};border:1px solid {_mix(base,accent,.74)};border-radius:7px}}
    QFrame#barGroup:hover {{border-color:{accent}}}
    QFrame#calibrationPane {{background:{bg};border:1px solid {_mix(border,accent,.54)};border-radius:7px}}
    QFrame#calibrationPane QTableWidget, QFrame#calibrationPane QListWidget {{
        background:{base};border:1px solid {border};border-radius:4px}}
    QFrame#comparePane {{background:{base};border:1px solid {border};border-radius:7px}}
    QFrame#comparePane[active="true"] {{border:1px solid {accent}}}
    QPushButton#compare {{color:{accent_text};border:1px solid {_mix(border,accent,.65)};background:{hover}}}
    QPushButton#compare:hover {{border-color:{accent};background:{_mix(base,accent,.19)}}}
    QFrame#guideStep {{background:{base};border:1px solid {border};border-radius:6px}}
    QPushButton#guideTitle {{color:{accent_text};text-align:left;background:transparent;
        border:none;padding:1px 0px;font-weight:600}}
    QPushButton#guideTitle:hover {{background:{hover}}}
    QPushButton#issueLink {{color:{accent_text};text-decoration:underline;border:none;
        padding:1px 3px;background:transparent;font-weight:600}}
    QPushButton#issueLink:hover,QPushButton#issueLink:focus {{background:{hover}}}
    QTabBar#inspectorTabs::tab {{padding:{b(8)}px {b(7)}px}}
    QFrame#rule {{background:{border};max-height:1px;border:none}}
    QFrame#formula,QFrame#interval {{background:{alt};border:1px solid {border};border-radius:6px}}
    QLabel#bgWindow {{color:{bg_ink};font-size:{f(14)}px;font-weight:600}}
    QLabel#signalWindow {{color:{sig_ink};font-size:{f(14)}px;font-weight:600}}
    QLabel#heading {{font-size:{f(15)}px;font-weight:600}}
    QLabel#sampleTitle {{font-size:{f(18)}px;font-weight:650}}
    QLabel#settingsHeading {{font-size:{f(22)}px;font-weight:650}}
    QLabel#sub, QStatusBar, QStatusBar QLabel {{font-size:{f(12)}px;color:{muted}}}
    QLabel#teal {{color:{accent_text};font-weight:600}}
    QLabel#flag {{background:{warning};color:{_ink("#915200", warning, text)};padding:3px 8px;
        border-radius:4px;font-size:{f(12)}px}}
    QStatusBar::item {{border:none}}
    QStatusBar QLabel#projectState {{background:{hover}; color:{accent_text}; font-weight:600;
        border-radius:4px; padding:2px 7px; margin-right:4px}}
    QPushButton, QToolButton {{
        background:{c['button']};color:{c['button_text']};border:1px solid {border};border-radius:5px;
        padding:{b(5)}px {b(9)}px;min-height:{b(18)}px;font-weight:500;
        qproperty-iconSize:{b(17)}px {b(17)}px;
    }}
    QPushButton:hover, QToolButton:hover {{background:{hover};border-color:{accent}}}
    QPushButton#sidebarEdge {{background:{hover}; border:1px solid {border}; border-radius:{b(6)}px;
        padding:0; min-height:0; qproperty-iconSize:{b(16)}px {b(16)}px}}
    QPushButton#sidebarEdge:hover, QPushButton#sidebarEdge:focus {{border-color:{accent}; background:{_mix(base,accent,.22)}}}
    QPushButton#flat, QPushButton#bar, QToolButton#bar {{border:1px solid transparent;background:transparent;color:{text}}}
    QPushButton#bar, QToolButton#bar {{padding:{b(5)}px {b(8)}px;font-weight:600}}
    QPushButton#bar:checked {{color:{accent_text};background:{hover};border:1px solid {accent}}}
    QPushButton#flat:hover, QPushButton#bar:hover, QToolButton#bar:hover {{background:{hover}}}
    QPushButton#primary, QPushButton#blue, QPushButton:checked, QToolButton:checked {{
        background:{accent};color:{c['strong']};border:1px solid {accent};font-weight:600}}
    QPushButton#primary:hover,QPushButton#blue:hover {{background:{_mix(accent,accent_text,.35)}}}
    QPushButton#tiny {{padding:{b(2)}px {b(6)}px;min-height:{b(18)}px;border:0;background:transparent;color:{muted}}}
    QPushButton#tiny:hover {{background:{hover};color:{text}}}
    QPushButton:focus,QToolButton:focus,QPushButton#bar:focus,QPushButton#flat:focus,QToolButton#bar:focus {{
        border-color:{accent}}}
    QPushButton#primary:focus,QPushButton#blue:focus {{border-color:{_mix(accent,c['strong'],.68)}}}
    QPushButton:disabled,QPushButton#bar:disabled,QToolButton:disabled,QMenu::item:disabled,
    QMenuBar::item:disabled,QCheckBox:disabled,QLabel:disabled {{color:{c['disabled']}}}
    QPushButton#primary:disabled,QPushButton#blue:disabled {{color:{muted};background:{alt};border-color:{border}}}
    QPushButton#excludeRange {{
        color:{mask_ink};background:{_mix(base,mask_red,.07)};font-weight:600;
        border:1px solid {mask_ink};border-left-width:{b(3)}px;padding:{b(4)}px {b(5)}px}}
    QPushButton#excludeRange:hover {{background:{mask_hover}}}
    QPushButton#excludeRange:checked,QPushButton#excludeRange:pressed {{
        color:{mask_label};background:{mask_ink}}}
    QPushButton#excludeRange:focus {{border-style:dashed}}
    QPushButton#excludeRange:checked:focus {{border-color:{mask_label}}}
    QPushButton#excludeRange:disabled {{color:{muted};background:{alt};border-color:{border}}}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QTextBrowser, QPlainTextEdit {{
        background:{base};color:{text};border:1px solid {border};border-radius:4px;padding:{b(4)}px {b(6)}px;min-height:{b(19)}px}}
    QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus,
    QTextEdit:focus,QTextBrowser:focus,QPlainTextEdit:focus {{border-color:{accent}}}
    {_arrows(accent_text, b(12))}
    QComboBox QAbstractItemView, QMenu {{background:{base};color:{text};border:1px solid {border};padding:4px}}
    QMenu::item {{padding:{b(6)}px 25px {b(6)}px 10px}}
    QMenu::item:selected {{background:{selection};color:{c['selection_text']}}}
    QMenuBar {{background:{base};color:{text};border-bottom:1px solid {border};padding:2px}}
    QMenuBar::item {{padding:{b(4)}px {b(11)}px;background:transparent}}
    QMenuBar::item:selected {{background:{hover};color:{accent_text};border-radius:3px}}
    QTreeWidget,QTableView,QTableWidget,QListWidget {{border:none;background:{base};color:{text};alternate-background-color:{alt};
        gridline-color:{border};outline:none;selection-background-color:{selection};selection-color:{c['selection_text']}}}
    QTableView, QTableView QHeaderView {{font-size:{round(f(13)*table_scale/100)}px}}
    QTableView QHeaderView::section {{font-size:{round(f(12)*table_scale/100)}px}}
    QTreeWidget::item {{height:{max(f(26),b(30))}px;border-radius:4px}}
    QTreeWidget::item:selected,QTableView::item:selected,QTableWidget::item:selected,QListWidget::item:selected {{
        background:{selection};color:{c['selection_text']}}}
    QTreeWidget::item:hover:!selected {{background:{hover}}}
    QHeaderView::section {{background:{bg};color:{c['window_text']};font-weight:600;font-size:{f(12)}px;
        border:0;border-bottom:1px solid {border};padding:6px 3px}}
    QHeaderView::section:horizontal {{border-right:1px solid {_mix(border,accent,.36)}}}
    QHeaderView::section:horizontal:hover {{background:{hover};border-right-color:{accent}}}
    QSplitter::handle {{background:transparent}}
    QSplitter::handle:hover {{background:{border}}}
    QTabWidget::pane {{background:{base};border:1px solid {border};border-radius:5px}}
    QTabBar::tab {{background:{bg};padding:{b(8)}px {b(12)}px;color:{muted};font-weight:600;border-bottom:2px solid transparent}}
    QTabBar::tab:selected {{color:{accent_text};background:{base};border-bottom:2px solid {accent}}}
    QTabBar::tab:hover:!selected {{background:{hover};color:{accent_text}}}
    QProgressBar::chunk {{background:{accent}}}
    QScrollArea {{border:none;background:{base}}}
    QToolTip {{background:{c['tip']};color:{c['tip_text']};border:0;padding:5px}}
    """
