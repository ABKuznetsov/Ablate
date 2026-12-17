"""Linear background demonstration. This executable consumes one ablate.signal/1 request."""
import json
import sys


def calculate(request):
    if (request["format"], request["method"], request["algorithm_version"]) != (
            "ablate.signal/1", "background", "1.0.0"):
        raise ValueError("Unexpected contract")
    data = request["input"]
    times, cps = data["time_s"], data["cps"]
    start, end = data["background"]
    t, y = times[start:end + 1], cps[start:end + 1]
    center, level = sum(t) / len(t), sum(y) / len(y)
    span = sum((x - center) ** 2 for x in t)
    slope = sum((x - center) * (v - level) for x, v in zip(t, y)) / span
    slope *= request["parameters"]["slope_fraction"]
    model = [level + slope * (x - center) for x in times]
    notes = [f"Background samples: {len(t)}", f"Applied slope: {slope:.6g} CPS/s"]
    if min(model) < 0:
        notes.append("Negative background estimate. Check extrapolation.")
    return {"status": "ok", "algorithm_version": "1.0.0", "result": model,
            "corrected_cps": [v - b for v, b in zip(cps, model)], "diagnostics": notes}


if __name__ == "__main__":
    response = calculate(json.loads(sys.stdin.buffer.read()))
    sys.stdout.buffer.write(json.dumps(response, allow_nan=False).encode("utf-8"))
