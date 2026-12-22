"""A self-contained browser view for a renderer producing inline SVG."""
from html import escape
import re


_CSS = """
:root{color-scheme:light dark;--paper:#f4f3fa;--panel:#fff;--line:#dbd8e6;--ink:#252039;
 --muted:#665f77;--accent:#7032ae;--tint:#eee5fc}
@media(prefers-color-scheme:dark){
 :root{--paper:#16141d;--panel:#211f29;--line:#413a52;--ink:#f7f3ff;
 --muted:#bcb5ce;--accent:#c59afa;--tint:#342444}
}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:var(--paper);font:15px/1.45 system-ui,sans-serif}
main{width:min(96%,1640px);margin:0 auto 2rem}
header,nav,footer,.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header{padding:1.2rem 0}
header strong{font-size:21px;letter-spacing:-.04em}
header span,footer,output{color:var(--muted);font-variant-numeric:tabular-nums}
header span{padding-left:12px;border-left:1px solid var(--line)}
header button{margin-left:auto}
button,label{font:inherit;cursor:pointer;border:1px solid var(--line);border-radius:8px;
 background:var(--panel);color:var(--ink);padding:7px 12px}
button:hover,label:hover{border-color:var(--accent)}
button:focus-visible,label:focus-within{outline:2px solid var(--accent);outline-offset:2px}
button:disabled{opacity:.5;cursor:default}
#save{color:var(--panel);background:var(--accent);border:0;font-weight:600;padding:10px 16px}
.row{justify-content:space-between;margin:0 0 12px}
section{padding:14px 18px;background:var(--panel);border:1px solid var(--line);border-radius:14px}
nav{gap:7px;max-height:26vh;overflow-y:auto;padding:3px}
label{display:flex;align-items:center;gap:7px;padding:5px 10px;overflow-wrap:anywhere}
label:has(:checked){background:var(--tint);border-color:var(--accent)}
input{margin:0;accent-color:var(--accent);width:16px;height:16px}
i{width:12px;height:12px;flex:none;border-radius:4px;background:var(--color);border:1px solid #0002}
figure{margin:15px 0 10px;border:1px solid var(--line);border-radius:14px;
 overflow:auto;background:white;max-height:80vh}
figure svg{display:block;width:100%;height:auto;min-width:780px}
footer{font-size:14px;justify-content:space-between}
footer button{font-weight:600}
@media(max-width:600px){header span{display:none}section{padding:10px}main{width:94%}}
@media print{header,section,footer{display:none}figure{max-height:none;overflow:visible;border:0}
 figure svg{width:100%!important;min-width:0!important}}
"""

_SCRIPT = """
const graph = document.querySelector('figure svg');
const inputs = [...document.querySelectorAll('nav input')];
const save = document.querySelector('#save');
const count = document.querySelector('output');
function sync() {
  const active = inputs.filter(c => c.checked).length;
  count.textContent = active + ' / ' + inputs.length;
  save.disabled = active === 0;
  for (const node of graph.querySelectorAll('[data-trace],[data-legend]')) {
    const index = node.dataset.trace ?? node.dataset.legend;
    node.style.display = inputs[index].checked ? '' : 'none';
  }
}
document.querySelector('nav').addEventListener('change', sync);
for (const btn of document.querySelectorAll('[data-show]')) {
  btn.onclick = () => {
    for (const c of inputs) c.checked = btn.dataset.show === 'all';
    sync();
  };
}
const area = graph.parentElement;
let scale = 1;
for (const btn of document.querySelectorAll('[data-zoom]')) {
  btn.onclick = () => {
    const factor = Number(btn.dataset.zoom);
    scale = factor ? Math.min(4, Math.max(1, scale * factor)) : 1;
    graph.style.width = scale * 100 + '%';
    graph.style.minWidth = factor ? 780 * scale + 'px' : '0';
    if (!factor) area.scrollTo(0,0);
  };
}
save.onclick = () => {
  const copy = graph.cloneNode(true);
  copy.removeAttribute('style');
  for (const node of copy.querySelectorAll('[data-trace],[data-legend]')) {
    if (node.style.display === 'none') node.remove();
  }
  const xml = new XMLSerializer().serializeToString(copy);
  const url = URL.createObjectURL(new Blob([xml], {type:'image/svg+xml;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'chart.svg';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
sync();
"""


class HtmlView:
    """Channel selection changes only visibility, keeping both axes fixed."""
    def __init__(self, renderer):
        self.renderer = renderer

    def present(self, chart, *, lang="ru"):
        ru = lang == "ru"
        lang = "ru" if ru else "en"
        # A standalone document is also the source of the downloaded vector
        # figure. Keep all measurements so browser zoom can expose fine detail.
        plan = chart.plan(1160, 520, full=True)
        svg = self.renderer.render(plan, chart, lang=lang)
        controls = []
        for i, key in enumerate(chart.series):
            name = escape(chart.labels.get(key, key))
            color = chart.colors.get(key, "#743cc4")
            if not re.fullmatch(r"#[\da-fA-F]{6}", color):
                color = "#743cc4"
            controls.append(f'<label><input type="checkbox" checked value="{i}">'
                            f'<i style="--color:{color}"></i>{name}</label>')
        channels = "Каналы" if ru else "Channels"
        axis = ("Логарифмическая шкала Y" if ru else "Logarithmic Y") if chart.log else (
                "Линейная шкала Y" if ru else "Linear Y")
        return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<title>{escape(chart.title)}</title><style>{_CSS}</style></head>
<body><main>
<header><strong>{'Просмотр графика' if ru else 'Chart viewer'}</strong>
<span>{axis}</span>
<button id="save">{'Сохранить SVG' if ru else 'Save SVG'}</button></header>
<section><div class="row"><div><strong>{channels}</strong> <output aria-live="polite"></output></div>
<div><button data-show="all">{'Выбрать все' if ru else 'Select all'}</button>
<button data-show="none">{'Снять выбор' if ru else 'Clear'}</button></div></div>
<nav aria-label="{channels}">{''.join(controls)}</nav></section>
<figure>{svg}</figure>
<footer><span>{'Масштаб осей сохраняется при выборе каналов.' if ru else 'Axis ranges stay fixed when selecting channels.'}</span>
<div><button data-zoom="0.8" aria-label="{'Уменьшить' if ru else 'Zoom out'}">−</button>
<button data-zoom="0">{'Вписать' if ru else 'Fit'}</button>
<button data-zoom="1.25" aria-label="{'Увеличить' if ru else 'Zoom in'}">+</button></div></footer>
</main><script>{_SCRIPT}</script></body></html>"""
