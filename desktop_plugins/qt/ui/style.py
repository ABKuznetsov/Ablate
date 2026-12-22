"""System surfaces with Ablate's amethyst accent, independent of plot colors."""
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from laicp.notation import isotope
from laicp.presentation import PALETTE
from laicp.ui_icons import svg as icon_svg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

# The workstation's accent may be any hue. Keep this pair separate from
# PALETTE so switching themes never changes the meaning of an isotope color.
_VIOLET_LIGHT = "#7435b1"
_VIOLET_DARK = "#bc8af4"



def icon(name, color=None):
    if color is None:
        color = colors()["accent_text"]
    data = icon_svg(name, color)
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
