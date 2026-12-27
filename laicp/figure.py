"""Publication SVG. All internal distances, including font sizes, are points."""

import math
import re
from xml.sax.saxutils import escape

from .notation import channels as _isotope


_PT = 72 / 25.4
# Some Arial versions lack superscript signs and subscript digits.
_FONT_FAMILY = "Arial, Segoe UI, DejaVu Sans, Helvetica, sans-serif"
_LIMIT = {85: 12, 120: 18, 180: 30}
_PALETTE = ("#0072b2", "#d55e00", "#009e73", "#aa4499", "#c18a00", "#56b4e9",
            "#332288", "#882255", "#117733", "#aa6644", "#446677", "#292929")
_SUPER = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
_INK = "#17232d"
_GUIDE = "#b55c16"


def _label(s):
    if not isinstance(s, str) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", s):
        raise ValueError("Недопустимый текст подписи рисунка.")
    if len(s) > 512:
        raise ValueError("Длина подписи не должна превышать 512 символов.")
    return " ".join(s.split())


def _measure(s, size=8):
    # Conservative advances for Arial and its common substitutes.
    return size * sum(0.35 if ch in " .,:;!|ilIj'()"
                      else 0.6 if ch.isdigit() or ch in "⁻−-"
                      else 0.64 if ch.islower() and ch not in "mwжшщюыф"
                      else 0.8 if ch.isupper() and ch not in "MWЖШЩЮЫФ"
                      else 1.0 for ch in s)


def _wrap(s, width, size):
    lines = []
    while s:
        used = 0
        for i, ch in enumerate(s):
            used += _measure(ch, size)
            if used > width:
                space = s.rfind(" ", 0, i + 1)
                cut = space if space > 0 else max(1, i)
                lines.append(s[:cut])
                s = s[cut:].lstrip()
                break
        else:
            lines.append(s)
            break
    return lines


def _text(x, y, label, size=8, anchor="middle", *, rotate=False, bold=False):
    transform = f' transform="rotate(-90 {x:.2f} {y:.2f})"' if rotate else ""
    weight = ' font-weight="bold"' if bold else ""
    return (f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}" font-size="{size}"'
            f'{transform}{weight}>{escape(label)}</text>')


def _number(v):
    if type(v) not in (int, float) or not math.isfinite(v):
        raise ValueError("Координаты рисунка должны быть конечными числами.")
    return v


def _tick(v):
    if not v:
        return "0"
    if 0.001 <= abs(v) < 10000:
        return f"{v:.9g}".replace("-", "−")
    mantissa, exponent = f"{v:.8e}".split("e")
    mantissa = mantissa.rstrip("0").rstrip(".").replace("-", "−")
    prefix = "" if mantissa == "1" else mantissa + "×"
    return prefix + "10" + str(int(exponent)).translate(_SUPER)


def _linear(lo, hi, count):
    rough = (hi - lo) / count
    if rough <= 0 or not math.isfinite(rough):
        raise ValueError("Невозможно разметить шкалу для этого диапазона значений.")
    scale = 10 ** math.floor(math.log10(rough))
    step = next(s * scale for s in (1, 2, 2.5, 5, 10) if s * scale >= rough)
    return [i * step for i in range(math.ceil(lo / step - 1e-8), math.floor(hi / step + 1e-8) + 1)]


def _axis(lo, hi, length, *, horizontal=False, log=False, margin=0):
    """Return a map and the labelled ticks, with spacing verified after projection."""
    project = math.log10 if log else float
    a, b = project(lo), project(hi)
    if a == b:
        delta = 0.5 if log else abs(a) * 0.1 or 1
        a, b = a - delta, b + delta
    pad = (b - a) * (max(0.008, margin / length) if horizontal else 0.055)
    a, b = a - pad, b + pad

    from .navigation import axis
    viewport = axis(a, b, length)

    def pos(v):
        return viewport.x(project(v))

    if log and b - a > 0.8:
        stride = max(1, math.ceil((b - a) / 7))
        factors = (1, 2, 5) if b - a <= 2.3 else (1,)
        values = [m * 10.0**k for k in range(math.floor(a), math.ceil(b) + 1, stride)
                  for m in factors if a <= k + math.log10(m) <= b]
    else:
        values = _linear(10**a if log else a, 10**b if log else b, 7 if not horizontal else 9)
    ticks = []
    edge = -math.inf
    for v in values:
        label = ("10" + str(round(math.log10(v))).translate(_SUPER)
                 if log and b - a > 2.3 else _tick(v))
        half = _measure(label) / 2 + 5 if horizontal else 6
        if pos(v) - half >= edge:
            ticks.append((pos(v), label))
            edge = pos(v) + half
    if len(ticks) < 2 or len(set(t for _, t in ticks)) != len(ticks):
        raise ValueError("Слишком близкие значения для разметки оси рисунка.")
    return pos, ticks


def _line(x, y, x2, y2, stroke=_INK, weight=0.6, dash=False):
    dotted = ' stroke-dasharray="3 2"' if dash else ""
    return (f'<path d="M{x:.2f} {y:.2f}L{x2:.2f} {y2:.2f}" stroke="{stroke}"'
            f' stroke-width="{weight}"{dotted}/>')


def _dot(x, y, color, radius=2):
    return f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius:.2f}" fill="{color}"/>'


def _symbol(x, y, color, shape, size=1):
    if shape == "circle":
        return (f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{2.25*size:.2f}" fill="white" '
                f'stroke="{color}" stroke-width="{0.8*size:.2f}"/>')
    return (f'<rect x="{x-1.2*size:.2f}" y="{y-1.2*size:.2f}" width="{2.4*size:.2f}" '
            f'height="{2.4*size:.2f}" fill="{color}"/>')


def _legend(out, series, left, right, letter, scatter, traces, guides):
    x, y = left, 10
    if letter:
        out.append(_text(6, y, letter, 9, "start", bold=True))
    entries = [(name, color, traces.get(name)) for name, color, _, _ in series]
    if guides:
        entries.append((guides[0], _GUIDE, None))
    for name, color, trace in entries:
        lines = _wrap(_isotope(name), right - left - 18, 8)
        w = max(_measure(line) for line in lines) + 15
        if x + w > right:
            y += 12
            x = left
        if trace:
            if trace["line"] != "none":
                out.append(_line(x, y - 2.5, x + 11, y - 2.5, color, 0.9, trace["line"] == "dashed"))
            if trace["symbol"] != "none":
                out.append(_symbol(x + 5.5, y - 2.5, color, trace["symbol"]))
        elif guides and name == guides[0]:
            out.append(_line(x, y - 2.5, x + 11, y - 2.5, color, 0.7, True))
        else:
            out.append(_dot(x + 5, y - 2.5, color) if scatter
                       else _line(x, y - 2.5, x + 11, y - 2.5, color, 1.25))
        for i, line in enumerate(lines):
            out.append(_text(x + 14, y + i * 11, line, anchor="start"))
        y += (len(lines) - 1) * 11
        x += w + 9
    return y + 9


def _segment_labels(out, segments, xpos, left, right, top):
    """Keep the spans on the time scale, moving only their labels if needed."""
    spans = [(left + xpos(a), left + xpos(b), name) for a, b, name in segments]
    vertical = any(_measure(name) + 3 > b - a for a, b, name in spans)
    centers = [(a + b) / 2 for a, b, _ in spans]
    anchors = centers.copy()
    size = 8
    if vertical:
        pitch = (right - left) / len(spans)
        if pitch < 8:
            raise ValueError(f"Недостаточно места для {len(spans)} подписей измерений. "
                             "Выберите более широкое полотно или сократите серию.")
        if pitch < 9 or any(b - a < 9 for a, b in zip(centers, centers[1:])):
            size = 7
        # Reserve a slot for each remaining label. The ordered anchors ensure
        # that leader lines cannot cross even for densely clustered runs.
        gap = size + 1
        low = left + gap / 2
        for i, center in enumerate(centers):
            high = right - (len(spans) - i - 0.5) * gap
            anchors[i] = min(max(low, center), high)
            low = anchors[i] + gap
        top += max(_measure(name, size) for _, _, name in spans)
    else:
        top += size
    shift = max(abs(x - c) for x, c in zip(anchors, centers))
    line_y = top + 4 + (min(24, 5 + shift / 2) if shift else 0)
    out.append('<g class="timeline-labels">')
    for (a, b, name), x, center in zip(spans, anchors, centers):
        out.append(_text(x + size * 0.34, top, name, size, "start", rotate=True)
                   if vertical else _text(x, top, name))
        if shift or a == b:
            out.append(_line(x, top + 2, center, line_y, "#94a4ae", 0.4))
        inset = min(0.65, (b - a) / 4)
        out.append(_line(a + inset, line_y, b - inset, line_y, "#687e8b", 0.7))
    out.append("</g>")
    return line_y + 3


class _Panel:
    def __init__(self, p, width, palette):
        self.x = [_number(v) for v in p["x"]]
        self.categories = [_label(s) for s in p.get("categories", [])]
        self.log = p.get("log", False)
        if not self.x or type(self.log) is not bool:
            raise ValueError("Укажите координаты X и тип шкалы.")
        if "categories" in p:
            if len(self.categories) != len(self.x) or not all(self.categories):
                raise ValueError("Каждой точке нужна подпись образца.")
            if len(self.categories) > _LIMIT[width]:
                raise ValueError(f"При ширине {width} мм можно показать до {_LIMIT[width]} образцов.")
        elif any(a >= b for a, b in zip(self.x, self.x[1:])):
            raise ValueError("Координаты X должны строго возрастать.")
        self.segments = []
        self.sparse_labels = p.get("sparse_labels", False)
        for segment in p.get("segments", []):
            start, end = _number(segment["start"]), _number(segment["end"])
            name = _label(segment["name"])
            if (self.categories or not name or not self.x[0] <= start <= end <= self.x[-1]
                    or self.segments and self.segments[-1][1] > start):
                raise ValueError("Проверьте названия и границы измерений на оси времени.")
            self.segments.append((start, end, name))
        self.xlabel = _isotope(_label(p.get("xlabel", "")))
        # A combined title can also contain a literal user-defined material name.
        self.ylabel = (_label(p["ylabel_display"]) if "ylabel_display" in p
                       else _isotope(_label(p.get("ylabel", ""))))
        self.markers = []
        for marker in p.get("markers", []):
            if not isinstance(marker, (list, tuple)) or len(marker) != 2:
                raise ValueError("Для маркера нужны координата и подпись.")
            v, s = marker
            if self.x[0] <= _number(v) <= self.x[-1]:
                self.markers.append((v, _label(s)))
        if self.categories and self.markers:
            raise ValueError("Маркеры частот применимы только к числовой оси.")
        if not 1 <= len(p["series"]) <= 12:
            raise ValueError("На одной панели можно показать от 1 до 12 каналов.")
        self.guides = None
        if p.get("guides"):
            label, ticks = p["guides"]
            if self.categories or not _label(label):
                raise ValueError("Проверьте подпись и шкалу опорных линий.")
            self.guides = _label(label), [_number(t) for t in ticks if self.x[0] <= t <= self.x[-1]]
        self.traces = {}
        self.series = []
        lo, hi = math.inf, -math.inf
        for key, values in p["series"].items():
            name = _label(key)
            default = palette.setdefault(key, _PALETTE[len(palette) % len(_PALETTE)])
            color = p.get("colors", {}).get(key, default)
            if not re.fullmatch(r"#[a-fA-F0-9]{3}(?:[a-fA-F0-9]{3})?", color):
                raise ValueError("Укажите цвет канала в формате #RRGGBB.")
            palette[key] = color
            xs = self.x
            if key in p.get("traces", {}):
                trace = p["traces"][key]
                xs = [_number(v) for v in trace["x"]]
                if (self.categories or not xs or xs[0] < self.x[0] or xs[-1] > self.x[-1]
                        or any(a > b for a, b in zip(xs, xs[1:]))
                        or trace["symbol"] not in ("circle", "square", "none")
                        or trace["symbol"] == trace["line"] == "none"
                        or trace["line"] not in ("solid", "dashed", "none")):
                    raise ValueError("Проверьте координаты и стиль ряда рисунка.")
                self.traces[name] = dict(trace, x=xs)
            errors = p.get("errors", {}).get(key, [None] * len(xs))
            if not name or len(values) != len(xs) or len(errors) != len(values):
                raise ValueError("Проверьте имя канала и длины рядов данных и погрешностей.")
            visible = []
            for v, e in zip(values, errors):
                if e is not None and _number(e) < 0:
                    raise ValueError("Стандартное отклонение не может быть отрицательным.")
                v = None if v is None or (_number(v) <= 0 and self.log) else v
                visible.append(v)
                if v is not None:
                    sd = e if e and self.categories else 0
                    low = v - sd
                    lo = min(lo, v if self.log and low <= 0 else low)
                    hi = max(hi, v + sd)
            if any(v is not None for v in visible):
                self.series.append((name, color, visible, errors))
        if not self.series:
            raise ValueError("Нет значений для выбранной шкалы. Для логарифма нужны положительные значения.")
        self.height = {85: 124, 120: 149, 180: 181}[width]
        self.ypos, self.yticks = _axis(lo, hi, self.height, log=self.log)
        self.ytitle = _wrap(self.ylabel, self.height - 2, 9)
        self.left = max(24, 10 + 11 * len(self.ytitle) + max(_measure(s) for _, s in self.yticks))

    def draw(self, left, right, letter):
        out = []
        plot = right - left
        if plot < max(100, 10 * len(self.categories)):
            raise ValueError("Увеличьте ширину рисунка или сократите подпись оси Y.")
        top = _legend(out, self.series, left, right, letter, bool(self.categories), self.traces, self.guides)
        if self.categories:
            step = plot / len(self.categories)
            xticks = [((i + 0.5) * step, name) for i, name in enumerate(self.categories)]
        else:
            xpos, xticks = _axis(self.x[0], self.x[-1], plot, horizontal=True, margin=4 if self.traces else 0)
            # Place marker labels outside the data rectangle.
            edge = -math.inf
            for v, s in sorted(self.markers):
                x = left + xpos(v)
                lines = _wrap(s, plot, 8)
                w = max((_measure(line) for line in lines), default=0)
                tx = min(max(x, left + w / 2), right - w / 2)
                if tx - w / 2 < edge:
                    top += 11
                for i, line in enumerate(lines):
                    if i:
                        top += 11
                    out.append(_text(tx, top + 6, line))
                edge = tx + w / 2 + 6
            if self.markers:
                top += 13
            if self.segments:
                step = math.ceil(len(self.segments) / (plot // 8)) if self.sparse_labels else 1
                top = _segment_labels(out, self.segments[::step], xpos, left, right, top)
        bottom = top + self.height
        for offset, label in self.yticks:
            y = bottom - offset
            out.append(_line(left, y, right, y, "#dce2e6", 0.35))
            out.append(_line(left - 3, y, left, y))
            out.append(_text(left - 5, y + 2.7, label, anchor="end"))
        for i, line in enumerate(self.ytitle):
            out.append(_text(12 + i * 11, (top + bottom) / 2, line, 9, rotate=True))
        out.extend((_line(left, top, left, bottom), _line(left, bottom, right, bottom)))
        longest = max(_measure(s) for _, s in xticks)
        vertical = bool(self.categories and longest + 5 > step)
        for offset, label in xticks:
            x = left + offset
            out.append(_line(x, bottom, x, bottom + 3))
            tx = min(max(x, _measure(label) / 2 + 2), right + 22 - _measure(label) / 2)
            out.append(_text(x + 2.7, bottom + 6, label, anchor="end", rotate=True)
                       if vertical else _text(tx, bottom + 12, label))
        end = bottom + (longest + 7 if vertical else 15)
        for line in _wrap(self.xlabel, plot, 9):
            end += 11
            out.append(_text(left + plot / 2, end, line, 9))
        for v, _ in self.markers:
            x = left + xpos(v)
            out.append(_line(x, top, x, bottom, "#6a727b", 0.75, True))
        if self.guides:
            for v in self.guides[1]:
                x = left + xpos(v)
                out.append(_line(x, top, x, bottom, _GUIDE, 0.55, True))
        symbols, dashed = [], []
        count = max((len(t["x"]) for t in self.traces.values()), default=1)
        size = min(1., max(.45, plot / (count * 5.8)))
        for j, (name, color, values, errors) in enumerate(self.series):
            if self.categories:
                gap = min(7, 0.8 * step / len(self.series))
                dx = (j - (len(self.series) - 1) / 2) * gap
                for (offset, _), v, sd in zip(xticks, values, errors):
                    if v is None:
                        continue
                    x = left + offset + dx
                    if sd:
                        cut = self.log and v - sd <= 0
                        a = bottom if cut else bottom - self.ypos(v - sd)
                        b = bottom - self.ypos(v + sd)
                        cap = min(2, 0.35 * gap)
                        out.append(_line(x, a, x, b, color))
                        out.append(_line(x - cap, b, x + cap, b, color))
                        if not cut:
                            out.append(_line(x - cap, a, x + cap, a, color))
                    out.append(_dot(x, bottom - self.ypos(v), color, min(2.15, gap * 0.4)))
            else:
                path = []
                trace = self.traces.get(name)
                xs = trace["x"] if trace else self.x
                for i, v in enumerate(values):
                    if v is None:
                        continue
                    x, y = left + xpos(xs[i]), bottom - self.ypos(v)
                    if trace:
                        if trace["symbol"] != "none":
                            symbols.append(_symbol(x, y, color, trace["symbol"], size))
                        if trace["line"] == "none":
                            continue
                    start = i == 0 or values[i - 1] is None
                    if not trace and start and (i + 1 == len(values) or values[i + 1] is None):
                        out.append(_dot(x, y, color, 1.2))
                    else:
                        path.append(f'{"M" if start else "L"}{x:.2f} {y:.2f}')
                if path:
                    dash = ' stroke-dasharray="3 2"' if trace and trace["line"] == "dashed" else ""
                    target = dashed if dash else out
                    target.append(f'<path d="{"".join(path)}" fill="none" stroke="{color}" stroke-width="0.9"{dash}/>')
        out.extend(dashed)
        out.extend(symbols)
        return "".join(out), end + 5


def figure(panels: list[dict], width: int = 180, title: str = "") -> str:
    """Draw 1–3 panels in a standalone SVG with the given physical width in mm."""
    try:
        if width not in _LIMIT or not 1 <= len(panels) <= 3:
            raise ValueError("Нужно от 1 до 3 панелей и ширина 85, 120 или 180 мм.")
        palette = {}
        items = [_Panel(p, width, palette) for p in panels]
        w = width * _PT
        left, right = max(item.left for item in items), w - 24
        out, top = [], 4
        for line in _wrap(_label(title), w - 20, 10):
            out.append(_text(w / 2, top + 9, line, 10, bold=True))
            top += 14
        for index, panel in enumerate(items):
            label = f'({"abc"[index]})' if len(items) > 1 else ""
            drawing, height = panel.draw(left, right, label)
            out.append(f'<g transform="translate(0 {top:.2f})">{drawing}</g>')
            top += height + 5
    except (TypeError, KeyError, AttributeError, IndexError, ArithmeticError, StopIteration) as exc:
        raise ValueError("Проверьте поля и диапазон значений рисунка.") from exc
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}mm" height="{top / _PT:.3f}mm"'
            f' viewBox="0 0 {w:.2f} {top:.2f}" font-family="{_FONT_FAMILY}"'
            f' fill="{_INK}" stroke-linejoin="round" stroke-linecap="round">'
            f'<rect width="100%" height="100%" fill="white"/>{"".join(out)}</svg>')
