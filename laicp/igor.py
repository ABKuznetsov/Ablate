"""Read Iolite X Series TRA input waves in little-endian Igor packed experiments.

Only the measured channels are returned. The Trace_Elements_IS CPS and linear
baseline waves serve as an independent scale check, never as a data source.
Binary layout: WaveMetrics TN003 (binary wave v5) and PTN003 (packed records).
"""

import math
import re
import struct
from bisect import bisect_right


_INPUT = ("input",)
_META = ("metadata",)
_CPS = ("output", "Trace_Elements_IS")
_BASE = ("integration", "Splines")


def _check(test, message="Повреждён файл PXP или не поддерживается его структура."):
    if not test:
        raise ValueError(message)


def _text(data):
    return data.partition(b"\0")[0].decode("ascii")


def _waves(data):
    """Index data records only. Procedures, scripts and history are opaque bytes."""
    groups = {key: {} for key in (_INPUT, _META, _CPS, _BASE)}
    path = []
    offset = 0
    while offset < len(data):
        kind, version, size = struct.unpack_from("<HHI", data, offset)
        offset += 8
        end = offset + size
        _check(end <= len(data))
        if kind == 9:
            _check(version == 0 and size == 32)
            path.append(_text(data[offset:end]))
        elif kind == 10:
            _check(path and not size)
            path.pop()
        elif kind == 3 and path[:2] == ["Packages", "iolite"] and tuple(path[2:]) in groups:
            group = groups[tuple(path[2:])]
            wave = data[offset:end]
            _check(version == 0 and len(wave) >= 384 and wave[:2] == b"\x05\x00")
            name = _text(wave[92:124])
            _check(name and name not in group)
            _check(sum(struct.unpack_from("<192H", wave)) % 65536 == 0,
                   f"Ошибка контрольной суммы заголовка {name}.")
            group[name] = wave
        offset = end
    _check(not path and all(groups.values()),
           "Нужен PXP Iolite с входными рядами, метаданными, фоном и Trace_Elements_IS.")
    return groups


def _samples(wave):
    # MetadataWave_3D is a text wave stored row-first, with Igor dimension labels.
    size, *extra = struct.unpack_from("<15I", wave, 4)
    count, kind = struct.unpack_from("<IH", wave, 76)
    rows, cols, layers, fourth = struct.unpack_from("<4I", wave, 132)
    _check(kind == 0 and rows > 1 and cols and layers == 2 and not fourth)
    _check(count == rows * cols * layers and size >= 320)
    _check(extra == [0] * 7 + [32 * (d + 1) for d in (rows, cols, layers)] + [0, count * 4, 0, 0])
    _check(64 + size + sum(extra) == len(wave))
    labels = 64 + size + 32 * (rows + 1)
    names = [_text(wave[p:p+32]) for p in range(labels+32, labels+32*(cols+1), 32)]
    labels += 32 * (cols + 1)
    _check(_text(wave[labels+64:labels+96]) == "XSeries" and len(set(names)) == cols,
           "Поддерживается импорт Iolite XSeries.")
    ends = struct.unpack_from(f"<{count}I", wave, len(wave) - 4 * count)
    _check(ends[-1] == size - 320 and all(a <= b for a, b in zip(ends, ends[1:])))
    samples = []
    for row in range(1, rows):
        sample = {}
        for col, field in enumerate(names):
            i = rows * (cols + col) + row
            sample[field] = wave[384+ends[i-1]:384+ends[i]].decode("cp1251")
        _check(sample["File Format"] == "TRA" and int(sample["Source Sample Sequence No."]) == row - 1
               and int(sample["Source File No of Samples"]) == rows - 1,
               "Нарушена последовательность анализов XSeries TRA.")
        samples.append(sample)
    return samples


def _numbers(wave, code):
    n, kind = struct.unpack_from("<IH", wave, 76)
    _check(n > 0 and kind == (4 if code == "d" else 2))
    _check(struct.unpack_from("<4I", wave, 132) == (n, 0, 0, 0))
    _check(len(wave) == 384 + n * struct.calcsize(code))
    _check(struct.unpack_from("<15I", wave, 4) == (len(wave) - 64,) + (0,) * 14)
    return struct.unpack_from(f"<{n}{code}", wave, 384)


def _same_clock(wave, clock):
    _check(_text(wave[212:216]) == "dat" and wave[384:] == clock[384:],
           f"Временная шкала {_text(wave[92:124])} не совпадает с остальными.")
    _numbers(wave, "d")


def _check_cps(group, name, signal, time, knots):
    """For this reduction, raw = *_CPS + interpolated *_Baseline_1 (float32)."""
    cps = _numbers(group[_CPS][name + "_CPS"], "f")
    base = _numbers(group[_BASE][name + "_Baseline_1"], "f")
    _check(len(cps) == len(signal) == len(time) and len(base) == len(knots))
    _check(all(math.isfinite(v) for v in base))
    for t, y, net in zip(time, signal, cps):
        if math.isnan(y) and math.isnan(net):
            continue
        j = min(len(knots) - 2, bisect_right(knots, t) - 1)
        _check(0 <= j and t <= knots[-1] and math.isfinite(y) and math.isfinite(net))
        weight = (t - knots[j]) / (knots[j+1] - knots[j])
        bg = base[j] + weight * (base[j+1] - base[j])
        _check(abs(y - net - bg) <= 1e-6 * max(1, abs(y), abs(net), abs(bg)),
               f"Не удалось подтвердить шкалу CPS входного канала {name}.")


def _read(filename, data):
    group = _waves(data)
    samples = _samples(group[_META]["MetadataWave_3D"])
    inputs = group[_INPUT]
    names = samples[0]["Source File List of Isotopes"].rstrip(";").split(";")
    _check(len(set(names)) == len(names) and all(re.fullmatch(r"[A-Z][a-z]?[0-9]{1,3}", c) for c in names))
    _check(set(inputs) - {"TotalBeam", "TotalBeam_Time"} == set(names) | {c + "_time" for c in names})
    clock = inputs[names[0] + "_time"]
    time = _numbers(clock, "d")
    _same_clock(group[_CPS]["Index_Time"], clock)
    knots = _numbers(group[_BASE]["TimeWave_Baseline_1"], "d")
    _check(len(knots) > 1 and all(math.isfinite(v) for v in knots)
           and all(a < b for a, b in zip(knots, knots[1:])))
    raw = {}
    for name in names:
        _same_clock(inputs[name + "_time"], clock)
        _check(_text(inputs[name][212:216]).lower() in ("", "cps"),
               f"Не поддерживаются единицы входного канала {name}.")
        raw[name] = _numbers(inputs[name], "f")
        _check_cps(group, name, raw[name], time, knots)

    traces = []
    pos = 0
    for sample in samples:
        _check(names == sample["Source File List of Isotopes"].rstrip(";").split(";")
               and len(names) == int(sample["Source File No of Isotopes"]))
        count = int(sample["Datapoints in sample"])
        end = pos + count - 1
        _check(count >= 5 and end < len(time) and int(sample["Source Sample No of Rows"]) == count)
        _check(sample["Source Sample Name"].strip() and time[pos] == float(sample["Start time in seconds"])
               and math.isfinite(time[end]) and time[end] == float(sample["End time in seconds"])
               and all(math.isfinite(time[j]) and time[j] < time[j+1] for j in range(pos, end)),
               "Имя или границы анализа расходятся с метаданными Iolite.")
        # This X Series loader emits one empty terminal row per analysis and
        # one extra NaN separator between analyses. Never drop an internal gap.
        _check(all(math.isnan(y[end]) for y in raw.values()),
               "Ожидается пустая завершающая строка XSeries.")
        channels = {c: list(y[pos:end]) for c, y in raw.items()}
        _check(all(math.isfinite(v) for y in channels.values() for v in y),
               "Внутри анализа есть пропуски.")
        traces.append(dict(name=sample["Source Sample Name"], source=filename,
                           time=[t - time[pos] for t in time[pos:end]], channels=channels,
                           metadata=dict(instrument="XSeries", acquired=sample["Source sample start time"],
                                         source_file=sample["Source File Name"], start_seconds=time[pos],
                                         units="CPS", omitted_empty_tail=1)))
        pos = end + 1
        if pos < len(time):
            _check(math.isnan(time[pos]) and all(math.isnan(y[pos]) for y in raw.values()))
            pos += 1
    _check(pos == len(time))
    return traces


def parse_pxp(filename: str, data: bytes) -> list[dict]:
    """Extract checked X Series TRA analyses from one uncompressed PXP byte stream."""
    try:
        return _read(filename, data)
    except (struct.error, KeyError, UnicodeError) as exc:
        raise ValueError("Не удалось прочитать волны Iolite XSeries в файле PXP.") from exc
