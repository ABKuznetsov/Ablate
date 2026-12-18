"""Ablate chart composition shared by the desktop and portable viewer."""
from scientific_display.series import Chart
from .notation import isotope


PALETTE = ("#773bb1", "#dd7618", "#2481c2", "#d34f76", "#008d79", "#749430",
           "#4456a9", "#bd552f", "#009fc2", "#ac3a95", "#4d617a", "#c18a00")


def compose_chart(data, title, colors=None):
    """Select display data without mutating the session or copying numeric rows."""
    keys = data["series"]
    if colors is None:
        colors = {k: PALETTE[i % len(PALETTE)] for i, k in enumerate(keys)}
    return Chart(title, data["x"], keys, colors, {k: isotope(k) for k in keys},
                 data["xlabel"], data["ylabel"], data.get("log", False), bool(data.get("segments")))


def raw_chart(session, index, *, timeline=False, log=False, lang="ru", channel=None):
    from .shell import Shell, View
    analysis = session.analysis
    keys = tuple(analysis.trace(index)["channels"]) if channel is None else (channel,)
    view = View(index, keys[0], keys, mode="timeline" if timeline else "raw",
                log=log, full_record=True)
    data = Shell(session).chart(view)
    if data.get("error"):
        raise ValueError(data["error"])
    name = analysis.settings.get("name", "") if timeline else analysis.items[index]["name"]
    if lang == "en":
        data["xlabel"] = {"Время, с": "Time, s",
                          "Условное время серии, с": "Relative series time, s",
                          "Время от первого отсчёта серии, с": "Time from first reading, s"}[data["xlabel"]]
        data["ylabel"] = "Intensity, CPS"
    return compose_chart(data, name or "Ablate", None)
