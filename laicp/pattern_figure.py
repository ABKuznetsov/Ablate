"""Publication artwork, shared coordinates for SVG and the dependency-free Tk canvas."""
from dataclasses import dataclass, field
import math
import re
from xml.sax.saxutils import escape

from .element_patterns import labels, y_title
from .pattern_style import bounds
from .typography import FONT
from .figure import _label, _measure, _wrap, _linear
from .display.axis import number
from .navigation import axis as plot_axis

INK = "#141414"


@dataclass
class Figure:
    width: float
    height: float
    width_mm: int
    csv: bytes
    count: int
    missing: int
    hidden: int
    empty: int
    parts: list = field(default_factory=list)

    plot_box: tuple = ()
    legend_box: tuple = ()
    fit_note: str = ""
    font: str = FONT
    outside: int = 0
    worksheet: dict | None = None

    def write(self, path, kind):
        from .file_io import write_file
        if kind not in ("csv", "svg"):
            raise ValueError("Неизвестный формат рисунка.")
        write_file(path, self.csv if kind == "csv" else self.svg())

    def origin(self):
        return dict(sheets=[self.worksheet], svg=self.svg())

    def project(self, w, h, pad=12):
        k = max(.01, min((w-2*pad)/self.width, (h-2*pad)/self.height))
        return k, (w-self.width*k)/2, (h-self.height*k)/2

    def grab(self, x, y, viewport):
        if not self.legend_box:
            return None
        k, dx, dy = viewport
        l, t, w, h = self.legend_box
        u, v = (x-dx)/k-l, (y-dy)/k-t
        if 0 <= u <= w and 0 <= v <= h:
            return u, v

    def drag(self, x, y, viewport, grab):
        k, dx, dy = viewport
        left, top, width, height = self.plot_box
        _, _, w, h = self.legend_box
        # The offset is relative to free plot space, so it survives resizing.
        u = min(1., max(0., ((x-dx)/k-grab[0]-left-1)/max(1., width-w-2)))
        v = min(1., max(0., ((y-dy)/k-grab[1]-top-1)/max(1., height-h-2)))
        return (u, v), (dx+k*(left+1+u*(width-w-2)), dy+k*(top+1+v*(height-h-2)), k*w, k*h)

    def text(self, x, y, label, size=10, anchor="middle", vertical=False, *, color=INK):
        self.parts.append(("text", (x, y), color, size, (label, anchor, vertical)))

    def path(self, points, color=INK, size=.8, fill="", kind="path"):
        self.parts.append((kind, tuple(points), color, size, fill))

    def rect(self, x, y, w, h, fill="", size=.8):
        self.path([x, y, x+w, y, x+w, y+h, x, y+h, x, y], size=size, fill=fill)

    def marker(self, x, y, line, scale=1):
        color, shape = line.color, line.shape
        r = 2.85*scale
        if shape == 1:
            self.parts.append(("circle", (x, y), color, r, ""))
        elif shape == 5:
            self.path([x-r, y, x+r, y], color, 1.8*scale)
            self.path([x, y-r, x, y+r], color, 1.8*scale)
        else:
            if shape == 0:
                points = [x-r, y-r, x+r, y-r, x+r, y+r, x-r, y+r]
            elif shape == 3:
                points = [x, y-r*1.3, x+r*1.3, y, x, y+r*1.3, x-r*1.3, y]
            else:
                r *= 1.2 if shape == 2 else -1.2
                points = [x, y-r, x+r, y+r*.82, x-r, y+r*.82]
            self.path(points + points[:2], color, .4*scale, color)

    def svg(self):
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width_mm}mm" '
               f'height="{self.width_mm*self.height/self.width:.3f}mm" '
               f'viewBox="0 0 {self.width:.3f} {self.height:.3f}" font-family="{escape(self.font)}">',
               '<rect width="100%" height="100%" fill="white"/>']
        for kind, coords, color, size, data in self.parts:
            if kind == "text":
                x, y = coords
                text, anchor, vertical = data
                rotation = f' transform="rotate(-90 {x:.3f} {y:.3f})"' if vertical else ""
                out.append(f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size}" text-anchor="{anchor}"'
                           f' fill="{color}"{rotation}>{escape(text)}</text>')
            elif kind == "circle":
                out.append(f'<circle cx="{coords[0]:.3f}" cy="{coords[1]:.3f}" r="{size}" fill="{color}"/>')
            else:
                xy = " ".join(f"{n:.3f}" for n in coords)
                dash = {"dash":"5 3", "dot":"1 2"}.get(kind)
                attr = f' stroke-dasharray="{dash}"' if dash else ""
                out.append(f'<polyline points="{xy}" stroke="{color}"{attr} fill="{data or "none"}" '
                           f'stroke-width="{size}" stroke-linejoin="round"/>')
        return ("".join(out) + "</svg>").encode("utf-8")

    def status(self, lang):
        if lang == "ru":
            info = [f"Точек  {self.count}", f"Пропусков  {self.missing}", f"Скрыто на лог. шкале  {self.hidden}",
                    f"Линий без точек  {self.empty}"]
        else:
            info = [f"Points  {self.count}", f"Missing  {self.missing}", f"Hidden on log scale  {self.hidden}",
                    f"Empty traces  {self.empty}"]
        details = [v for v, n in zip(info, (self.count, self.missing, self.hidden, self.empty)) if n]
        if self.outside:
            details.append(("Вне границ Y  " if lang == "ru" else "Outside Y range  ") + str(self.outside))
        if self.fit_note:
            details.append(self.fit_note)
        elif self.legend_box:
            details.append("Легенду можно перетащить" if lang == "ru" else "Drag the legend to reposition it")
        return "    ·    ".join(details)


def _scale(lo, hi, log, limits, count, t, notation):
    minimum, maximum = limits
    if log:
        low = math.floor(math.log10(lo)-.08) if minimum is None else math.log10(minimum)
        high = math.ceil(math.log10(hi)+.08) if maximum is None else math.log10(maximum)
    else:
        span = max(hi, 0) - min(lo, 0) or 1
        low = min(lo, 0)-.038*span if minimum is None else minimum
        high = max(hi, 0)+.075*span if maximum is None else maximum
    if not low < high or high-low <= max(abs(low),abs(high))*1e-10:
        raise ValueError(t("Проверьте диапазон Y или очистите границы для автомасштаба.",
                           "Check the Y range or clear both limits to use autoscaling."))
    if log and high-low >= 1.8:
        step = max(1, math.ceil((high-low)/count))
        ticks = list(range(math.ceil(low), math.floor(high)+1, step))
        minor = [k+math.log10(n) for k in range(math.floor(low),math.ceil(high))
                 for n in range(2,10) if low < k+math.log10(n) < high] if step == 1 else []
    else:
        ticks = _linear(low, high, count)
        minor = [(x+y)/2 for x, y in zip(ticks,ticks[1:])]
    major = [(v, number(10.**v if log else v, notation, scientific=log and v == round(v)))
             for v in ticks if low <= v <= high]
    return low, high, major, minor


def _draw_series(f, xs, pts, line, style, lo, hi):
    # Clip each line segment in transformed coordinates. Missing readings break the curve.
    _, top, _, height = f.plot_box
    vertical = plot_axis(lo, hi, height)
    def y(v):
        return top + height - vertical.x(v)
    def segment(a, b):
        x1, v1 = a
        x2, v2 = b
        if max(v1,v2) < lo or min(v1,v2) > hi:
            return
        a1, a2 = (min(hi, max(lo, v)) for v in (v1, v2))
        if v1 != v2:
            dx = x2-x1
            x1, x2 = x1+dx*((a1-v1)/(v2-v1)), x2+dx*((a2-v2)/(v2-v1))
        f.path([x1, y(a1), x2, y(a2)], line.color, style.stroke, kind=style.connect)
    previous = None
    for x, v in zip(xs, pts, strict=True):
        if v is None:
            previous = None
            continue
        if previous and style.connect != "none":
            segment(previous, (x,v))
        previous = x,v
    for j, (x,v) in enumerate(zip(xs, pts, strict=True)):
        if v is None:
            continue
        if not lo <= v <= hi:
            f.outside += 1
            continue
        if style.marker:
            f.marker(x, y(v), line, style.marker/5.7)
        elif (not j or pts[j-1] is None) and (j+1 == len(pts) or pts[j+1] is None):
            f.parts.append(("circle", (x,y(v)), line.color, max(1., style.stroke), ""))


def draw(spec, keys, values, csv, demo, *, errors=(), rsd=()):
    from .element_patterns import SHAPES
    def t(ru, en):
        return ru if spec.lang == "ru" else en
    st = spec.style
    limits = bounds(st, spec.log, t)
    if st.connect == "none" and not st.marker:
        raise ValueError(t("Укажите размер маркеров больше нуля или включите линию.",
                           "Use a positive marker size or enable lines."))
    names = labels(keys, spec.isotopes, st.x_format)
    masked, missing, lines = 0, 0, []
    for line, vals in zip(spec.lines, values, strict=True):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", line.color) or not 0 <= line.shape < len(SHAPES):
            raise ValueError(t("Проверьте оформление линии.", "Check the line style."))
        missing += vals.count(None)
        masked += sum(spec.log and v is not None and v <= 0 for v in vals)
        points = [None if v is None or spec.log and v <= 0 else math.log10(v) if spec.log else v for v in vals]
        if any(v is not None for v in points):
            lines.append((line, points))
    if not lines:
        if masked:
            raise ValueError(t("Нет положительных значений. Отключите логарифмическую шкалу.",
                               "No positive values. Turn off the log scale."))
        raise ValueError(t("Нет значений. Проверьте каналы, нормирование и привязки.",
                           "No values. Check the channels, denominator and assignments."))
    actual = [v for vals in values for v in vals if v is not None and (not spec.log or v > 0)]
    if st.error_bars:
        for vals, spread in zip(values, errors, strict=True):
            for v, u in zip(vals, spread, strict=True):
                if v is not None and u is not None and (not spec.log or v > 0):
                    actual.extend(w for w in (v-u, v+u) if math.isfinite(w) and (not spec.log or w > 0))
    # SVG user units are physical points for every print preset, irrespective of channel count.
    pw, ph = spec.width*72/25.4, st.height*72/25.4
    f = Figure(pw, ph, spec.width, csv, sum(v is not None for _, pts in lines for v in pts),
               missing, masked, len(spec.lines)-len(lines), font=st.font)
    size, axis = st.size, st.axis_size
    # Figure language affects generated artwork only. UI warnings, input text,
    # specimen names and exported numeric data keep their original meaning.
    lang = st.language if st.language in ("ru", "en") else spec.lang
    ru = lang == "ru"
    xtext = _label(st.x_label)
    if not xtext and st.x_format == "mass":
        xtext = "Массовое число" if ru else "Mass number"
    ytext = _label(st.y_label)
    if not ytext:
        if spec.mode == "net":
            prefix = "Чистый сигнал, " if ru else "Net signal, "
        elif spec.mode == "ppm":
            prefix = "Концентрация, " if ru else "Concentration, "
        else:
            prefix = "Отношение " if ru else "Ratio "
        ytext = prefix + y_title(spec, lang)
    pad = max(7, size*.9, st.marker*.8)
    demo_mark = "ДЕМО   ·   " if ru else "DEMO   ·   "
    titles = _wrap(_label((demo_mark if demo else "") + spec.title), pw-2*pad, st.heading)
    top = pad + len(titles)*st.heading*1.3
    count = max(3, min(10, int((ph-top-3*size)/(size*2.7))))
    lo, hi, major, minor = _scale(min(actual), max(actual), spec.log, limits, count, t, st.y_notation)
    if ru:
        major = [(v, text.replace(".", ",")) for v, text in major]
    left = pad+axis*1.45+8+max((_measure(s,size) for _,s in major),default=size)
    width = pw-left-pad
    legend = [(line, _wrap(_label(line.name), min(145, max(46, width*.4)), size)) for line,_ in lines]
    box_w = 4*size + max((_measure(s,size) for _,body in legend for s in body),default=0)
    pitch = max(1.42*size, st.marker*1.3+2)
    box_h = .8*size + sum(pitch*len(body) for _,body in legend)
    placement = spec.placement
    z = spec.legend_size/100
    notes = []
    if placement == "outside":
        factor = min((width*.37-6)/box_w, (ph-top-pad)/box_h)
        if factor < .4:
            placement = "top"
        else:
            z = min(z, factor)
            width -= box_w*z+7
    span = width/len(names)
    widest = max(_measure(text, size) for text in names)
    rotate = st.rotation == "vertical" or (st.rotation == "auto" and widest > span-2)
    label_size = min(size, max(4., span/(1.18 if rotate else widest/size+.2)))
    if label_size < size-.1:
        notes.append(t(f"Подписи X уменьшены до {label_size:.1f} пт", f"X labels reduced to {label_size:.1f} pt"))
    stride = max(st.x_stride, math.ceil((label_size*(1.15 if rotate else widest/size+.15))/max(.01,span)))
    if stride > 1:
        notes.append(t(f"Шаг подписей X  {stride}", f"X label interval  {stride}"))
    bottom = pad+9+(widest*label_size/size if rotate else label_size*1.2)+(axis*1.45 if xtext else 0)
    height = ph-top-bottom
    if width < 50 or height < 42 or height < len(major)*size*1.05:
        raise ValueError(t("Увеличьте размер рисунка или уменьшите шрифт.", "Enlarge the figure or reduce the text size."))
    if placement not in ("outside", "none"):
        z = min(z,(height-12)/box_h,(width-12)/box_w)
        if z < .4:
            placement = "none"
            notes.append(t("Легенда не помещается. Сократите число линий или увеличьте рисунок.",
                           "Legend does not fit. Select fewer lines or increase the figure size."))
    if placement != "none" and z < spec.legend_size/100-.005:
        notes.append(t(f"Легенда уменьшена до {z:.0%}", f"Legend scaled to {z:.0%}"))
    box_w, box_h = box_w*z, box_h*z
    f.plot_box = left, top, width, height
    end = top + height
    categories = plot_axis(0, len(keys), width)
    xs = [left + categories.x(j + .5) for j in range(len(keys))]
    vertical = plot_axis(lo, hi, height)
    def ypos(v):
        return end - vertical.x(v)
    for j,text in enumerate(titles):
        f.text(pw/2,pad+st.heading*(.95+1.3*j),text,st.heading)
    if st.grid_x:
        for x in xs:
            f.path([x,top,x,end], "#c8cbd3", .5, kind=st.grid_style)
    for ticks, enabled, ink, pen in ((minor,st.minor_y,"#e1e3e9",.4),([v for v,_ in major],st.grid_y,"#c8cbd3",.55)):
        if enabled:
            for v in ticks:
                y = ypos(v)
                f.path([left,y,left+width,y],ink,pen,kind=st.grid_style)
    if st.frame:
        f.rect(left,top,width,height,size=st.axis_width)
    else:
        f.path([left,top,left,end,left+width,end], size=st.axis_width)
    if not st.y_label.strip() and _measure(ytext, axis) > height:
        ytext = y_title(spec, lang)
    if _measure(ytext,axis) > height or _measure(xtext,axis) > width:
        raise ValueError(t("Сократите подпись оси или увеличьте размер рисунка.",
                           "Shorten the axis title or increase the figure dimensions."))
    f.text(pad+axis*.8,top+height/2,ytext,axis,vertical=True)
    if xtext:
        f.text(left+width/2,ph-pad,xtext,axis)
    for v in minor:
        y = ypos(v)
        f.path([left-2.5,y,left,y],size=.65*st.axis_width)
    for v,label in major:
        y = ypos(v)
        f.path([left-5,y,left,y],size=st.axis_width)
        f.text(left-8,y+size*.34,label,size,"end")
    for j,(x,label) in enumerate(zip(xs,names)):
        if j % stride:
            f.path([x,end,x,end+2],size=.65*st.axis_width)
            continue
        f.path([x,end,x,end+5],size=st.axis_width)
        if rotate:
            f.text(x+label_size*.35,end+9,label,label_size,"end",True)
        else:
            f.text(x,end+8+label_size*.9,label,label_size)
    plotted = {line.index: points for line, points in lines}
    if st.error_bars:
        notes.append("±2u" if spec.mode == "ppm" else "±2SE")
        for line, vals, spread in zip(spec.lines, values, errors, strict=True):
            for x, v, u in zip(xs, vals, spread, strict=True):
                if v is None or u is None or spec.log and v <= 0:
                    continue
                low, high = v-u, v+u
                if spec.log:
                    low, high = math.log10(low) if low > 0 else lo-1, math.log10(high)
                if high < lo or low > hi:
                    continue
                f.path([x, ypos(max(lo, low)), x, ypos(min(hi, high))], line.color, .8)
                for value in (low, high):
                    if lo <= value <= hi:
                        y = ypos(value)
                        f.path([x-2.5, y, x+2.5, y], line.color, .8)
    for line,points in lines:
        _draw_series(f,xs,points,line,st,lo,hi)
    if st.show_rsd:
        notes.append("RSD, %")
        caption_size = max(5., min(size*.7, span/4))
        for line, deviations in zip(spec.lines, rsd, strict=True):
            points = plotted.get(line.index)
            if points is None:
                continue
            for x, v, deviation in zip(xs, points, deviations, strict=True):
                if v is None or deviation is None or not lo <= v <= hi:
                    continue
                text = f"{deviation:.3g}%"
                if ru:
                    text = text.replace(".", ",")
                y = ypos(v) - max(3., st.marker*.6)
                if y < top + caption_size:
                    y = min(end-1, ypos(v)+caption_size+st.marker*.5)
                f.text(x, y, text, caption_size, color=line.color)
    if placement != "none":
        x = left+width+7 if placement == "outside" else left+6 if placement == "bottom" else left+width-box_w-6
        y = top if placement == "outside" else end-box_h-6 if placement == "bottom" else top+6
        if placement == "manual":
            u,v = spec.legend_position
            x,y = left+1+u*(width-box_w-2), top+1+v*(height-box_h-2)
        f.legend_box = x,y,box_w,box_h
        f.rect(x,y,box_w,box_h,"#ffffff",.5*z if st.legend_frame else 0)
        em = size*z
        y += .4*em + pitch*z*.5
        for line,body in legend:
            if st.connect != "none":
                f.path([x+.5*em,y,x+2.9*em,y],line.color,st.stroke*z,kind=st.connect)
            if st.marker:
                f.marker(x+1.7*em,y,line,st.marker*z/5.7)
            for label in body:
                f.text(x+3.4*em,y+.34*em,label,em,"start")
                y += pitch*z
    f.fit_note = "    ·    ".join(notes)
    return f
