"""Standalone vector rendering of an already prepared series plan."""
from html import escape
import re
from textwrap import wrap

from ..axis import ticks


def _text(value):
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value)))


def _path(plan, points):
    # Round caps make a one-sample run visible without joining across gaps.
    commands = []
    count = 0
    for pt in points:
        if pt is None:
            if count == 1:
                commands.append("l0 0")
            count = 0
            continue
        x, y = pt
        commands.append(f'{"L" if count else "M"}{plan.x(x):.3f} {plan.y(y):.3f}')
        count += 1
    if count == 1:
        commands.append("l0 0")
    return "".join(commands)


class SvgRenderer:
    """Render a complete SVG. Trace and legend indices follow chart.series order."""

    def render(self, plan, chart, *, lang="ru", axes=None):
        w, h = plan.width, plan.height
        left, right, bottom = 121, 34, 72
        width = left + w + right
        title_lines = wrap(chart.title, width=max(10, int(w / 13))) or [""]
        title = "".join(f'<text y="{31 + 26 * i}">{_text(line)}</text>'
                        for i, line in enumerate(title_lines))
        traces, legend = [], []
        x, y = 0, 62 + 26 * (len(title_lines) - 1)
        for i, key in enumerate(chart.series):
            name = chart.labels.get(key, key)
            label = _text(name)
            color = plan.colors.get(key, "#743cc4")
            if not re.fullmatch(r"#[\da-fA-F]{6}", color):
                color = "#743cc4"
            n = max(4, int((w - 40) / 9))
            short = name if len(name) <= n else name[:n - 1] + "…"
            cell = 54 + 9 * len(short)
            if x and x + cell > w:
                x, y = 0, y + 24
            legend.append(
                f'<g data-legend="{i}" transform="translate({x} {y})"><title>{label}</title>'
                f'<path d="M0 -5h19" stroke="{color}" stroke-width="3"/>'
                f'<text x="26">{_text(short)}</text></g>')
            x += cell
            d = _path(plan, plan.curves.get(key, ()))
            traces.append(f'<g data-trace="{i}"><title>{label}</title>'
                          f'<path d="{d}" stroke="{color}"/></g>')

        top = y + 30
        height = top + h + bottom
        axes = axes or {}
        grid, labels = [], []
        for value, label in ticks(plan.xlim, w // 100, step=axes.get("x_step"), ordinary=True):
            pos = plan.x(value)
            grid.append(f"M{pos:.2f} 0v{h}")
            labels.append(f'<text x="{pos:.2f}" y="{h+23}">{label}</text>')
        for value, label in ticks(plan.ylim, h // 58, chart.log, notation=axes.get("y_notation", "power")):
            pos = plan.y(value)
            grid.append(f"M0 {pos:.2f}h{w}")
            labels.append(f'<text text-anchor="end" x="-11" y="{pos+5:.2f}">{label}</text>')
        out = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="graph-title" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="15" fill="#26344b">',
            f'<title id="graph-title">{_text(chart.title)}</title>',
            f'<rect width="{width}" height="{height}" fill="#fff"/>',
            f'<defs><clipPath id="plot-bounds"><rect width="{w}" height="{h}"/></clipPath></defs>',
            f'<g transform="translate({left} 0)">',
            f'<g font-size="21" font-weight="600">{title}</g>', *legend, '</g>',
            f'<g transform="translate({left} {top})" text-anchor="middle">',
            f'<path d="{"".join(grid)}" stroke="#d7dfec" stroke-dasharray="3 5"/>',
            f'<path d="M0 0V{h}H{w}" fill="none" stroke="#8493aa"/>',
            *labels,
            f'<text x="{w/2}" y="{h+54}" font-size="17">{_text(chart.xlabel)}</text>',
            f'<text transform="translate(-99 {h/2}) rotate(-90)" font-size="17">{_text(chart.ylabel)}</text>',
            '<g fill="none" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" '
            'clip-path="url(#plot-bounds)">', *traces, '</g></g></svg>'
        ]
        return "".join(out)
