"""Ablate application contract shared by desktop, scripts and batch clients."""
from copy import deepcopy
from dataclasses import asdict
import json

from . import project_actions, review, ui_schema, ui_shortcuts
from .composition import layout_plan
from .frontend import API_VERSION, ActionError, ActionRequest, FrontendCapabilities, StatePatch, present, validate_parameters
from .language import tr
from .shell import Shell, View, compose

class Application:
    """One session, one selection and a synchronous stream of versioned changes."""
    api = API_VERSION
    view = View

    def __init__(self, paths=(), language="ru", *, session=None, capabilities=None, read_only=False,
                 extension_manager=None):
        self.paths = tuple(paths)
        self.language = language
        self.read_only = read_only
        self._extension_manager = extension_manager
        self.shell = Shell(session)
        self.review = review.Review()
        self.index = 0
        self.version = 0
        self._raw = None
        self._project = 0
        self._copy = None
        self._listeners = []
        self._state = {}
        self._actions = {}
        self._publishing = False
        self._plan = layout_plan()
        self.negotiate(capabilities or FrontendCapabilities())

    def negotiate(self, capabilities):
        if not isinstance(capabilities, FrontendCapabilities):
            raise ValueError("Проверьте описание возможностей оболочки.")
        self.capabilities = capabilities
        self.layout = capabilities.adapt(self._plan)
        self.ui = self.layout["children"][0]["ui"]
        self.ui["commands"] = capabilities.adapt_commands(self.ui["commands"])
        self.sync()
        return self.layout

    def render(self, interpreter):
        return compose(interpreter, plan=self.layout)

    def describe(self):
        """Return the public protocol and current state for this frontend."""
        from . import components
        from .application_contract import documents

        release = components.RUNNING.get("shell") or components.APP["version"]
        contract, state = documents(self.ui, self.api, release)
        return dict(api=self.api, commands=deepcopy(self.ui["commands"]), types=deepcopy(self.ui["types"]),
                    help=deepcopy(self.ui["help"]), layouts=list(self.ui["layouts"]), state=asdict(self.snapshot()),
                    application_contract=contract, state_schema=state)

    def bind(self, session, index, tracker, language):
        """Synchronize an existing view when it opens another project or changes selection."""
        if self.shell.session is not session:
            self.shell = Shell(session)
        self.index = index
        self.review = tracker
        self.language = language
        self.sync()

    def _local_edit(self, operation, *args, **params):
        if self._publishing:
            raise ActionError("publishing_state", "Дождитесь завершения обновления интерфейса.")
        if self.read_only:
            raise ActionError("command_unavailable", tr("Команда недоступна в текущем состоянии."))
        result = operation(*args, **params)
        self.sync()
        return result

    def stage_project(self, source, *, draft=False, **options):
        """Read an explicitly selected input before replacing the open project."""
        incoming = source.load(**options)
        if draft:
            incoming.history.start_draft()
        return incoming

    def use_project(self, session, *, index=0):
        """Adopt a validated project staged by a local client."""
        def activate():
            self.shell = Shell(session)
            self.index = index
            self.review = review.Review()
        self._local_edit(activate)
        return session

    def save_project(self, path, writer):
        """The client selects the path and supplies the platform's atomic writer."""
        self._local_edit(self.shell.session.save_project, path, writer)

    def optimize_project(self):
        return self._local_edit(self.shell.session.optimize_project)

    def discard_project_draft(self):
        history = self.shell.session.history
        path = history.draft.path if history.draft else None
        if not history.discard_draft():
            raise OSError("Не удалось удалить временный проект.\n" + str(path))

    def processing_draft(self, index, background, despike, periods, **options):
        return self.shell.processing_draft(index, background, despike, periods, **options)

    def background_draft(self, index, background, model, **options):
        return self.shell.background_draft(index, background, model, **options)

    def local_background_draft(self, index, channels, method):
        return self.shell.local_background_draft(index, channels, method)

    def commit_processing(self, draft):
        self._local_edit(self.shell.commit_processing, draft)

    def calibration_editor_state(self, original):
        """Return a detached settings draft for the current calibration editor."""
        self._check_revision(original)
        return self.shell.session.history.settings

    def commit_calibration(self, original, draft, *, bindings_only=False):
        """Commit calibration fields from a native editor against its original revision."""
        session = self.shell.session
        settings = self.calibration_editor_state(original)
        fields = {"reference_ids", "internal_ids", "element_references", "internal_ppm", "internal_values"}
        if not bindings_only:
            settings["cal"] = deepcopy(draft["cal"])
            fields.update(("role", "comparison", "pending_standard"))
        for item, edited in zip(settings["items"], draft["items"], strict=True):
            for key in fields:
                if key in edited:
                    item[key] = deepcopy(edited[key])
                else:
                    item.pop(key, None)
        if settings == original.settings:
            return False
        self._local_edit(session.edit, settings)
        return True

    def commit_uncertainty(self, original, index, values):
        from .uncertainty import set_inputs
        self._check_revision(original)
        settings = set_inputs(original, index, values)
        if settings == original.settings:
            return False
        self._local_edit(self.shell.session.edit, settings)
        return True

    def _check_revision(self, original):
        if self.shell.session.analysis is not original:
            raise ActionError("version_conflict", tr("Данные изменились. Обновите состояние перед выполнением команды."))

    def preview_protocol(self, original, doc, indices=None, manager=None, *, confirmed=False):
        from . import protocol
        from .project_io import BatchJob
        self._check_revision(original)
        indices = None if indices is None else tuple(indices)
        chosen = protocol.targets(original, indices)
        total = sum(len(original.trace(i)["channels"]) for i in chosen)
        if not total:
            raise ValueError("Выберите включённые образцы или стандарты.")
        snapshot = deepcopy(doc)

        def calculate(*, progress, checkpoint):
            return protocol.preview(original, snapshot, indices, manager, confirmed=confirmed,
                                    progress=lambda n, _: progress(n), checkpoint=checkpoint,
                                    compare=original.graph.compare if original.graph else None)

        job = BatchJob(total, calculate)
        job.title = ("Предпросмотр протокола", "Protocol preview")
        return job

    def apply_protocol(self, result, manager):
        from .protocol import authorize_apply
        self._check_revision(result.original)
        authorize_apply(result, manager)
        self._local_edit(self.shell.session.edit, result.settings)

    def apply_refinement(self, preview, indices):
        from .refinement import proposed_settings
        self._check_revision(preview.original)
        self._local_edit(self.shell.session._commit_owned, proposed_settings(preview, indices))

    def apply_plugin_processing(self, manager, proposal):
        from .pipeline import authorize
        self._check_revision(proposal["original"])
        authorize(manager, proposal, "project.apply")
        session = self.shell.session
        draft = proposal["proposal"]

        def commit():
            if session.analysis.settings != draft.settings:
                session.edit(draft.settings)
                session.adopt_revision(draft)
        self._local_edit(commit)

    def apply_plugin_intervals(self, manager, proposal):
        from .sci_analysis import authorize, interval_settings
        authorize(manager, proposal, self.shell.session.analysis, "ui.menu", "project.apply")
        self._local_edit(self.shell.session._commit_owned, interval_settings(proposal))

    def auto_intervals(self, indices, *, ask_spikes=None, current=False, review=False, run_job=None):
        """Run automatic marking or spike review with a local confirmation callback."""
        if review and ask_spikes is None:
            raise ValueError(tr("Для проверки выбросов нужен выбор пользователя."))
        session = self.shell.session
        history = session.history
        revision = history.revision
        policy = session.lock_intervals, session.limit_spots

        def checked(result):
            if (self.shell.session is not session or session.history is not history or history.revision != revision
                    or policy != (session.lock_intervals, session.limit_spots)):
                raise ActionError("version_conflict", tr("Данные изменились. Обновите состояние перед выполнением команды."))
            return result

        def decide(rows):
            return checked(ask_spikes(rows))

        def run(total, work):
            from .project_io import BatchJob
            return checked(BatchJob(total, work).present(run_job))

        batch = run if run_job is not None else None
        ask = decide if ask_spikes is not None else None
        if review:
            count = self._local_edit(session.review_spikes, indices, ask_spikes=ask, batch=batch)
            if count is None:
                return None
            return dict(candidates=count, exclusions=session.last_auto_exclusions)
        if current:
            index, = indices
            self._local_edit(session.auto, index, ask_spikes=ask)
            return dict(exclusions=session.last_auto_exclusions)
        result = self._local_edit(session.auto_many, indices, ask_spikes=ask, batch=batch)
        if result is None:
            return None
        applied, skipped = result
        return dict(applied=applied, skipped=skipped, exclusions=session.last_auto_exclusions)

    def subscribe(self, callback, *, initial=True):
        if initial:
            callback(self.snapshot())
        self._listeners.append(callback)
        def unsubscribe():
            if callback in self._listeners:
                self._listeners.remove(callback)
        return unsubscribe

    def snapshot(self):
        self.sync()
        return StatePatch(self.version, deepcopy(self._state), deepcopy(self._actions))

    def availability(self):
        return self.snapshot().actions

    def enabled(self, key):
        self.sync()
        return self._actions[key]["enabled"]

    def sync(self):
        session = self.shell.session
        a = session.analysis
        if self._raw is not a.raw:
            self._raw = a.raw
            self._project += 1
            self._copy = None
        self.index = min(max(0, self.index), max(0, len(a.items)-1))
        item = a.items[self.index] if a.items else None
        state = dict(project=self._project, name=a.settings["name"], revision=session.history.revision,
                     count=len(a.items), index=self.index if item else None, copied=bool(self._copy),
                     channels=list(a.trace(self.index)["channels"]) if item else [],
                     windows=self.shell.window_info(self.index) if item else {},
                     measurement=project_actions.measurement(self.shell, self.index) if item else None,
                     interval_policy=dict(protect=session.lock_intervals, limit_spots=session.limit_spots),
                     capabilities=asdict(self.capabilities))
        actions = ui_schema.availability(session, spec=self.ui, index=self.index, copied=bool(self._copy),
                                         read_only=self.read_only)
        changes = {key: value for key, value in state.items() if key not in self._state or self._state[key] != value}
        changed_actions = {key: value for key, value in actions.items() if self._actions.get(key) != value}
        if not changes and not changed_actions:
            return
        self._state, self._actions = state, actions
        self.version += 1
        self._publishing = True
        try:
            for listener in tuple(self._listeners):
                listener(StatePatch(self.version, deepcopy(changes), deepcopy(changed_actions)))
        finally:
            self._publishing = False

    def dispatch(self, request, **params):
        """Execute only registered commands. Validate before changing the session."""
        if self._publishing:
            raise ActionError("publishing_state", "Дождитесь завершения обновления интерфейса.")
        if isinstance(request, str):
            request = ActionRequest(request, params)
        elif params or not isinstance(request, ActionRequest):
            raise ActionError("invalid_request", "Проверьте формат запроса.")
        self.sync()
        key = request.command
        spec = self.ui["commands"].get(key) if type(key) is str else None
        if not spec:
            raise ActionError("unknown_command", "Неизвестная команда приложения.",
                              command=key if type(key) is str else None, path=("command",))
        if request.expected_version is not None and (type(request.expected_version) is not int
                                                      or request.expected_version != self.version):
            raise ActionError("version_conflict", "Данные изменились. Обновите состояние перед выполнением команды.",
                              command=key, path=("expected_version",))
        if not self._actions[key]["enabled"]:
            raise ActionError("command_unavailable", tr("Команда недоступна в текущем состоянии."), command=key)
        validate_parameters(spec, request.params, command=key)
        try:
            result = self._execute(key, request.params)
        except ValueError as exc:
            raise ActionError("operation_failed", str(exc), command=key) from exc
        self.sync()
        return result

    def _execute(self, key, params):
        operation = project_actions.COMMANDS.get(key)
        if operation is not None:
            return operation(self.shell, **params)
        session, i = self.shell.session, self.index
        a = session.analysis
        if key == "list_methods":
            from .plugin_ui import methods
            return list(methods(self._extensions()))
        if key in ("help_catalog", "help_topic"):
            from . import help_model
            if key == "help_catalog":
                return help_model.catalogue(params["query"], self.language, self.ui["actions"])
            return help_model.topic(params["target"], self.language, self.ui["actions"])
        if key in ("explain_result", "result_readings"):
            revision, project = session.history.revision, self._project
            if key == "result_readings":
                source = params["source"]
                if source.get("revision") != revision or source.get("project") != project:
                    raise ValueError(tr("Данные изменились. Откройте объяснение повторно."))
            payload, _ = a.batch(key, i, None, 0, language=self.language, **params)
            report = json.loads(payload)
            if key == "explain_result":
                report.update(revision=revision, project=project)
                for source in report["sources"]:
                    source.update(revision=revision, project=project)
            return report
        if key == "preview_method":
            return self._preview_method(**params)
        if key == "apply_processing":
            self.shell.processing(i, **params, commit=True)
            return deepcopy(session.analysis.results(i))
        if key == "set_downhole":
            config = dict(a.settings.get("drift", {}))
            if params["enabled"]:
                config.update(downhole=True, level_spots=False)
            else:
                config.pop("downhole", None)
            self.shell.drift(config, commit=True)
            return session.history.revision
        if key == "select_measurement":
            session.check_index(params["index"])
            self.index = params["index"]
            return self.index
        if key == "rename_series":
            return self.shell.rename(params["name"])
        if key == "rename_measurement":
            return self.shell.rename(params["name"], index=i)
        if key == "duplicate_region":
            self.index = self.shell.duplicate_region(i)
            return self.index
        if key == "remove_region":
            if self.shell.removal_changes_bindings(i) and not params["confirm_links"]:
                raise ValueError(tr("После удаления изменятся поэлементные привязки эталонов."))
            self.index = self.shell.remove_region(i)
            return self.index
        if key == "results":
            return deepcopy(a.results(i))
        if key == "signal_data":
            return self._signal()
        if key == "copy_intervals":
            self._copy = ui_shortcuts.copy_intervals(a, i)
            return deepcopy(self._copy)
        if key in ("undo", "redo"):
            (session.undo if key == "undo" else session.redo)()
            return session.history.revision
        if key == "paste_intervals":
            self.shell.integrate({"all": self._copy}, selection=[i], commit=True)
        elif key == "set_intervals":
            n = len(a.trace(i)["time"])
            if any(pair and pair[-1] >= n for pair in params.values()):
                raise ValueError("Интервал вне записи.")
            self.shell.intervals(i, list(params["bg"]), list(params["signal"]))
        elif key == "change_interval":
            self.shell.change_interval(i, **params)
        elif key == "create_interval":
            self.shell.create_interval(i, **params)
        elif key != "window_info":
            title, rows = self.report(key)
            return present(self.capabilities, title, rows[0], rows[1:])
        return self.shell.window_info(i)

    def _signal(self):
        a = self.shell.session.analysis
        trace = a.trace(self.index)
        channels = list(trace["channels"])
        title = a.items[self.index]["name"]
        x = list(trace["time"])
        values = {c: list(trace["channels"][c]) for c in channels}
        if self.capabilities.plots:
            return dict(kind="plot", title=title, x=x, series=values, x_unit="s", y_unit="CPS")
        rows = [list(row) for row in zip(x, *values.values())]
        return present(self.capabilities, title, ["Time [s]", *channels], rows)

    def _extensions(self):
        from .extensions import controller
        return controller() if self._extension_manager is None else self._extension_manager

    def report(self, command):
        return report(self.ui["actions"][command], self.shell, self.review, self.language,
                      manager=self._extension_manager)

    def _preview_method(self, plugin, method, channels):
        from . import pipeline, plugin_ui, sci_analysis
        manager = self._extensions()
        target = next((m for m in plugin_ui.methods(manager) if m["plugin"] == plugin and m["method"] == method), None)
        if not target or not target["enabled"]:
            raise ValueError("Метод недоступен. Проверьте плагин и его разрешения.")
        a = self.shell.session.analysis
        manager.require(plugin, *target["requires"])
        proposal = plugin_ui.preview(manager, a, self.index, plugin, method, channels, desktop=False)
        if method in manager.schema["scientific"]:
            sci_analysis.authorize(manager, proposal, a, "export.csv")
            header, *rows = proposal.rows
        else:
            pipeline.authorize(manager, proposal, "export.csv")
            header = ["time_s", "raw_cps", "ablate_net_cps", "plugin_net_cps", "plugin_background_cps"]
            rows = proposal["rows"]
        return dict(present(self.capabilities, target["title"], header, rows),
                    plugin=plugin, method=method, version=target["version"], channels=list(channels))


def report(action, shell, tracker, lang, *, manager=None):
    """Build a local read-only report from the application's measurement metadata."""
    from . import groups, standards_workflow
    spec = action["report"]
    if "plugin" in spec:
        if manager is None:
            from .extensions import controller
            manager = controller()
        identifier = spec["plugin"]
        manager.require(identifier, "ui.layout")
        manager.host.verify(identifier)
        table = manager.host.details[identifier]["layout"].get("reports", {}).get(spec["key"])
        if not table or table["columns"] != spec["columns"] or table["title"] != action["label"]:
            raise ValueError(tr("Описание интерфейса изменилось. Перезапустите Ablate."))
    a = shell.session.analysis
    if not a.items:
        raise ValueError(tr("Нет измерений."))
    if tracker.analysis is not a:
        tracker.update(a, 0, {} if a.items[0].get("unmarked") else a.results(0))
    columns = spec["columns"]
    rows = [[ui_schema.REPORT_FIELDS[key][lang != "ru"] for key in columns]]
    for i, item in enumerate(a.items):
        windows = shell.window_info(i)
        def duration(key):
            return f"{windows[key]['duration']:.6g}" if key in windows else "—"
        values = dict(number=str(i + 1), name=item["name"], source=a.trace(i)["source"],
                      channels=str(len(a.trace(i)["channels"])), state=tr(review.LABELS[tracker.status(i)]),
                      kind=tr(groups.KINDS[standards_workflow.group(a, i)]),
                      bg=duration("bg"), signal=duration("signal"), masks=str(len(item.get("masks", ()))),
                      points=str(windows.get("signal", {}).get("count", "—")))
        rows.append([values[key] for key in columns])
    return ui_schema.label(action, lang), rows
