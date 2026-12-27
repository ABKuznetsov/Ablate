"""Project queries and edits shared by native desktops and headless clients."""

from copy import deepcopy

from . import blanks, calibration, inspection_data, review, standards_workflow
from .series import require


def measurement(shell, index):
    session = shell.session
    session.check_index(index)
    a = session.analysis
    item, trace = a.items[index], a.trace(index)
    metadata = trace.get("metadata", {})
    return dict(
        index=index, name=item["name"], kind=item["kind"], role=item.get("role", "sample"),
        group=standards_workflow.group(a, index), source=trace["source"],
        instrument=metadata.get("instrument", ""), acquired=metadata.get("acquired", ""),
        gases=dict(a.settings.get("gases", {})),
        marked=not item.get("unmarked"), included=item.get("included", True), automatic=item["auto"],
        locked=session.intervals_locked(index), periods=item.get("periods", 0),
        laser=item["laser"], speed=item["speed"], blank_anchor=item.get("blank_anchor", False),
        background=list(item["bg"]), signal=list(item["signal"]), exclusions=deepcopy(item.get("masks", [])),
    )


def _edit(session, settings):
    if settings != session.analysis.settings:
        session._commit_owned(settings)
    return session.history.revision


def configure(shell, index, kind, role, laser, speed, same_kind, gases):
    shell.session.check_index(index)
    shell.measurement(index, kind, role, laser, speed, same_kind=same_kind, gases=gases)
    return shell.session.history.revision


def move(shell, indices, destination):
    standards_workflow.move(shell.session, indices, destination)
    return shell.session.history.revision


def include(shell, indices, enabled):
    shell.include_regions(indices, enabled)
    return shell.session.history.revision


def confirm(shell, indices):
    session = shell.session
    settings = session.history.settings
    for index in indices:
        session.check_index(index)
        item = settings["items"][index]
        if item.get("included", True) and item.get("role") != "blank" and not item.get("unmarked"):
            item["auto"] = False
    return _edit(session, settings)


def _exclusion_settings(session, index):
    session.check_index(index)
    settings = session.history.settings
    item = settings["items"][index]
    require(item["signal"] and item.get("role") != "blank", "Сначала задайте окно сигнала.")
    return settings, item


def set_exclusions(shell, index, exclusions):
    session = shell.session
    settings, item = _exclusion_settings(session, index)
    if exclusions:
        item["masks"] = deepcopy(exclusions)
    else:
        item.pop("masks", None)
    return _edit(session, settings)


def edit_exclusion(shell, index, position, span):
    session = shell.session
    settings, item = _exclusion_settings(session, index)
    masks = item.get("masks", [])
    require(position < len(masks), "Выберите исключённый участок.")
    if span is None:
        masks.pop(position)
        if not masks:
            del item["masks"]
    else:
        start, end = span
        left, right = item["signal"]
        require(left <= start <= end <= right, "Выделите участок внутри окна сигнала.")
        masks[position].update(start=start, end=end)
    return _edit(session, settings)


def blank_window(shell, index, begin, end, anchor, clear_exclusions):
    session = shell.session
    session.check_index(index)
    settings = blanks.window_settings(session.analysis, index, begin, end, anchor, clear_masks=clear_exclusions)
    return _edit(session, settings)


def averaging(shell, index, periods):
    session = shell.session
    session.check_index(index)
    settings = session.history.settings
    item = settings["items"][index]
    require(item.get("role") != "blank" and item["signal"], "Сначала задайте окно сигнала.")
    if periods == item.get("periods", 0):
        return session.history.revision
    if periods:
        session.analysis.profile(index, periods)
    item["periods"] = periods
    return _edit(session, settings)


def create_window(shell, index, key, begin, end):
    shell.create_interval(index, key, begin, end)
    return shell.window_info(index)


def regions(shell):
    a = shell.session.analysis
    records = shell.regions()
    for row, item in zip(records, a.items, strict=True):
        i = row["index"]
        row["marked"] = not item.get("unmarked")
        row["comparison"] = bool(item.get("comparison"))
        row["blank_range"] = bool(item.get("blank_range"))
        row["bounds"] = {key: list(item[key]) for key in ("bg", "signal")}
        row["internal_values"] = [
            {"channel": channel, "ppm": calibration.internal_value(a, i, channel)}
            for channel in calibration.selected_internals(a, i)
        ] if row["role"] == "sample" else []
    return records


def integration_preview(shell, groups, kind):
    a = shell.session.analysis
    existing = {}
    for i, item in enumerate(a.items):
        if item.get("role") != "blank":
            key = item["trace"], tuple(item["bg"]), tuple(item["signal"])
            existing.setdefault(key, []).append(i)
    rows = shell.integrate(groups, kind)
    for row in rows:
        i = row["index"]
        t = a.trace(i)["time"]
        row["times"] = {key: [t[j] for j in row[key]] if row[key] is not None else None
                        for key in ("bg", "signal")}
        if not row["error"]:
            key = a.items[i]["trace"], tuple(row["bg"]), tuple(row["signal"])
            duplicate = next((j for j in existing.get(key, ()) if j != i), None)
            if duplicate is not None:
                row["error"] = f"Такие границы уже есть у области № {duplicate + 1}."
    return rows


def integrate(shell, groups, kind, indices):
    shell.integrate(groups, kind, selection=indices, commit=True)
    return shell.session.history.revision


def edit_drift(shell, config):
    shell.drift(config, commit=True)
    return shell.session.history.revision


def removal_changes_bindings(shell, index):
    shell.session.check_index(index)
    return shell.removal_changes_bindings(index)


def history(shell):
    h = shell.session.history
    return dict(selected=h.selected_settings, points=[dict(number=n, name=name)
                                                       for n, name in h.processing_points().items()])


def name_revision(shell, name):
    return inspection_data.checkpoint(shell.session, name)


def compare_revisions(shell, previous, unit):
    history = shell.session.history
    result, _ = inspection_data.run(history, "history", history.selected_settings, previous, unit=unit)
    return result


def restore_revision(shell, number):
    session = shell.session
    if number == session.history.selected_settings:
        return session.history.revision
    settings = session.history.settings_at(number)
    settings.pop("inspection_checkpoint", None)
    return _edit(session, settings)


def required_analytes(shell, channels):
    session = shell.session
    settings = session.history.settings
    if channels:
        settings["required_analytes"] = list(channels)
    else:
        settings.pop("required_analytes", None)
    return _edit(session, settings)


def keep_standard_bindings(shell, indices):
    session = shell.session
    a = session.analysis
    settings = session.history.settings
    automatic = set(review.automatic(a))
    for i in indices:
        session.check_index(i)
        if i in automatic:
            settings["items"][i].setdefault("reference_ids", list(calibration.assigned(a, i)))
    return _edit(session, settings)


def interval_policy(shell, protect, limit_spots):
    session = shell.session
    session.lock_intervals = protect
    session.limit_spots = limit_spots
    return dict(protect=protect, limit_spots=limit_spots)


def preview_laser_log(shell, log):
    from . import laser_log
    rows, _ = laser_log.plan(shell.session.analysis, laser_log.parse_log(log.encode("utf-8")))
    return rows


def apply_laser_log(shell, log):
    from . import laser_log
    session = shell.session
    rows, settings = laser_log.plan(session.analysis, laser_log.parse_log(log.encode("utf-8")))
    require(any(row["index"] is not None for row in rows), "В журнале нет изменений для проекта.")
    return _edit(session, settings)


COMMANDS = {
    "measurement_info": measurement,
    "list_regions": regions,
    "removal_changes_bindings": removal_changes_bindings,
    "configure_measurement": configure,
    "move_measurements": move,
    "set_included": include,
    "confirm_intervals": confirm,
    "set_exclusions": set_exclusions,
    "edit_exclusion": edit_exclusion,
    "set_blank_window": blank_window,
    "set_averaging": averaging,
    "create_measurement_window": create_window,
    "preview_integration": integration_preview,
    "integrate_measurements": integrate,
    "preview_drift": lambda shell, config: shell.drift(config),
    "drift_detail": lambda shell, config, index, channel: shell.drift_detail(config, index, channel),
    "drift_configuration": lambda shell: dict(shell.session.analysis.settings.get("drift", {})),
    "apply_drift": edit_drift,
    "processing_history": history,
    "compare_processing_revisions": compare_revisions,
    "name_revision": name_revision,
    "restore_revision": restore_revision,
    "set_required_analytes": required_analytes,
    "keep_standard_bindings": keep_standard_bindings,
    "set_interval_policy": interval_policy,
    "preview_laser_log": preview_laser_log,
    "apply_laser_log": apply_laser_log,
}
