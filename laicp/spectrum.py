"""Single-channel amplitude spectrum for a selected time interval."""

import cmath
import math


def _fft(data: list[complex]) -> None:
    """In-place radix-2 transform. Length must be a power of two."""
    size = len(data)
    j = 0
    for i in range(1, size):
        bit = size >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            data[i], data[j] = data[j], data[i]

    width = 2
    while width <= size:
        half = width // 2
        step = cmath.exp(-1j * math.tau / width)
        weight = 1.0
        for offset in range(half):
            for i in range(offset, size, width):
                even = data[i]
                odd = data[i + half] * weight
                data[i] = even + odd
                data[i + half] = even - odd
            weight *= step
        width *= 2


def _detrend(time: list[float], values: list[float]) -> list[float]:
    # Fit the line to actual timestamps, centering after subtracting the time origin.
    n = len(time)
    x = [(t - time[0]) / (time[-1] - time[0]) for t in time]
    center = math.fsum(x) / n
    x = [v - center for v in x]
    mean = math.fsum(values) / n
    slope = math.fsum(t * (v - mean) for t, v in zip(x, values)) / math.fsum(t*t for t in x)
    return [(v - mean) - slope * t for t, v in zip(x, values)]


def folded_harmonics(laser: float, fs: float) -> list[float]:
    """Positions of f, 2f and 3f on the one-sided spectrum for a uniform cadence."""
    alias = abs(math.remainder(laser, fs))
    return [abs(math.remainder(k * alias, fs)) for k in (1, 2, 3)]


def spectrum(time: list[float], values: list[float], laser: float | None) -> dict:
    """Time is in s, frequencies in Hz, jitter is a fraction of the mean step.

    Resolution is fs/n before padding. Amplitudes use coherent gain correction
    for a symmetric Hann window. Peak is the strongest non-DC bin.
    """
    n = len(time)
    result = dict(n=n, fs=None, nyquist=None, resolution=None, jitter=None,
                  freq=[], amplitude=[], peak=None, alias=None, harmonics=[], error=None)

    def invalid(message):
        return {**result, "error": message}

    if len(values) != n:
        return invalid("Число значений сигнала и отсчётов времени различается.")
    if n < 2:
        return invalid("Для БПФ нужно хотя бы 16 отсчётов.")
    if not all(math.isfinite(t) for t in time):
        return invalid("Время содержит пропуски или бесконечные значения.")
    dt = (time[-1] - time[0]) / (n - 1)
    if (dt <= 0 or not math.isfinite(dt) or not math.isfinite(1 / dt)
            or any(t <= prev for prev, t in zip(time, time[1:]))):
        return invalid("Время должно строго возрастать с конечным шагом.")

    fs = 1 / dt
    jitter = max(abs((t - prev) / dt - 1) for prev, t in zip(time, time[1:]))
    result.update(fs=fs, nyquist=fs / 2, resolution=fs / n, jitter=jitter)
    if laser is not None:
        if not math.isfinite(laser) or laser <= 0:
            return invalid("Частота лазера должна быть положительным числом в Гц.")
        harmonics = folded_harmonics(laser, fs)
        result.update(alias=harmonics[0], harmonics=harmonics)

    if n < 16:
        return invalid("Для БПФ нужно хотя бы 16 отсчётов.")
    if jitter > 0.02 + 1e-12:
        return invalid("Отклонение шага времени превышает 2 %. Выберите равномерный интервал.")
    if not all(math.isfinite(v) for v in values):
        return invalid("Сигнал содержит пропуски или бесконечные значения.")

    size = 1 << (n - 1).bit_length()
    result["freq"] = [fs * (k / size) for k in range(size // 2 + 1)]
    scale = max(map(abs, values)) or 1.0
    residual = _detrend(time, [v / scale for v in values])
    if max(map(abs, residual)) <= 16 * math.ulp(1.0):
        # A constant or a perfect line has no oscillatory component.
        result["amplitude"] = [0.0] * len(result["freq"])
        return result
    data = [0j] * size
    for i, v in enumerate(residual):
        data[i] = complex(v * (0.5 - 0.5 * math.cos(math.tau * i / (n - 1))))
    _fft(data)
    gain = (n - 1) / 2  # Sum of the n window weights, excluding zero padding.
    amplitude = [
        abs(data[k]) / gain * (1 if k in (0, size // 2) else 2) * scale
        for k in range(size // 2 + 1)
    ]
    if not all(math.isfinite(v) for v in amplitude):
        result["freq"] = []
        return invalid("Амплитуда вне диапазона чисел.")
    peak_bin = max(range(1, len(amplitude)), key=amplitude.__getitem__)
    result.update(amplitude=amplitude, peak=result["freq"][peak_bin] if amplitude[peak_bin] else None)
    return result
