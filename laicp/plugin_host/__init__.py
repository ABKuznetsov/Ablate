"""Host-defined Plugin Control Center. This module never imports or runs plugins.

The host registers installed package metadata after every scan. Only preferences,
resource limits and recent messages are durable. The host enforces the decisions
returned by allowed() and selected() when starting a task or building its UI.
"""
import json
import os
import re
import tempfile
from copy import deepcopy
from functools import wraps
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from threading import RLock

__all__ = ["Center"]
_WRITES = RLock()


def _serialized(change):
    """Keep simultaneous CLI diagnostics from rewriting a revoked permission."""
    @wraps(change)
    def update(self, *args, **kwargs):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # A separate file retains its identity when the JSON is replaced.
        with _WRITES, self.path.with_name(self.path.name + ".lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            return change(self, *args, **kwargs)
    return update


def _code(value):
    if not isinstance(value, str) or not value.strip() or value != value.strip() or not value.isprintable():
        raise ValueError("Ожидается непустая строка без крайних пробелов.")
    return value


def _codes(values):
    if not isinstance(values, list) or len({_code(v) for v in values}) != len(values):
        raise ValueError("Ожидается список без повторов.")
    return values.copy()


def _mapping(data):
    if not isinstance(data, dict):
        raise ValueError("Ожидается словарь параметров.")
    for key in data:
        _code(key)
    return data


def _version(version):
    """Compare one to three numeric components, treating missing components as zero."""
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,2}", version):
        raise ValueError("Проверьте версию плагина (например, 1.2.0).")
    return tuple(map(int, version.split("."))) + (0,) * (2 - version.count("."))


def _api(value):
    if type(value) is not int or value < 1:
        raise ValueError("Номер API должен быть положительным целым числом.")
    return value


def _validate_schema(schema):
    _code(_mapping(schema).get("id"))
    _api(schema.get("api"))
    for group in ("features", "methods", "resources"):
        for item in _mapping(schema.get(group)).values():
            _code(_mapping(item).get("label"))
            if group == "features":
                _code(item.get("group"))
            elif group == "methods":
                if set(_codes(item.get("requires"))) - schema["features"].keys():
                    raise ValueError("Метод требует неизвестную функцию оболочки.")
            elif (any(type(item.get(k)) is not int for k in ("min", "default", "max"))
                  or not item["min"] <= item["default"] <= item["max"]):
                raise ValueError("Проверьте границы и значение ресурса по умолчанию.")


class Center:
    """One runtime registry and one application-specific JSON preferences file."""

    def __init__(self, schema: dict, path: Path):
        _validate_schema(schema)
        self._schema = deepcopy(schema)
        self.path = Path(path)
        self._registry = {}
        self._defaults = {}
        self._load()

    @property
    def schema(self) -> dict:
        return deepcopy(self._schema)

    def register(self, id: str, version: str, api: int, features: list[str],
                 dependencies: dict[str, str] | None = None, fingerprint: str = "",
                 default_grants: list[str] | None = None):
        """Register or replace a declaration. Resolve dependencies after the scan."""
        _code(id)
        _version(version)
        deps = {} if dependencies is None else _mapping(dependencies).copy()
        for minimum in deps.values():
            _version(minimum)
        defaults = _codes(default_grants) if default_grants is not None else []
        if set(defaults) - (self._schema["features"].keys() & features):
            raise ValueError("Недопустимые разрешения по умолчанию.")
        self._registry[id] = dict(version=version, api=_api(api), features=_codes(features), dependencies=deps,
                                  fingerprint=_code(fingerprint) if fingerprint else "")
        self._defaults[id] = defaults

    def inventory(self) -> dict:
        return deepcopy(self._registry)

    def dependencies(self, id: str) -> dict[str, str]:
        return self._registry.get(_code(id), {}).get("dependencies", {}).copy()

    def _issues(self, id, state):
        problems, graph, queue = [], {}, [id]
        while queue:
            key = queue.pop()
            if key in graph:
                continue
            plugin = self._registry.get(key)
            if not plugin:
                problems.append(f"Плагин {key} не установлен.")
                graph[key] = {}
                continue
            if plugin["api"] != self._schema["api"]:
                problems.append(f"Плагин {key} требует API {plugin['api']}, доступен API {self._schema['api']}.")
            for feature in plugin["features"]:
                if feature not in self._schema["features"]:
                    problems.append(f"Оболочка не поддерживает функцию {feature} плагина {key}.")
            if key != id and not self._current(key, state).get("active"):
                problems.append(f"Зависимость {key} отключена.")
            graph[key] = plugin["dependencies"]
            for dep, minimum in graph[key].items():
                if dep in self._registry and _version(self._registry[dep]["version"]) < _version(minimum):
                    problems.append(f"Для {key} требуется {dep} версии {minimum} или новее.")
                queue.append(dep)
        try:
            TopologicalSorter(graph).prepare()
        except CycleError as exc:
            problems.append("Циклическая зависимость " + " → ".join(exc.args[1]) + ".")
        return problems

    def issues(self, id: str) -> list[str]:
        """Report activation blockers, including transitive dependencies."""
        return self._issues(_code(id), self._load())

    def _policy(self, active, grants, settings):
        if type(active) is not bool:
            raise ValueError("Укажите, активен ли плагин.")
        resources = self._schema["resources"]
        if _mapping(settings).keys() - resources.keys():
            raise ValueError("Неизвестный параметр ресурсов.")
        limits = {}
        for key, spec in resources.items():
            value = settings.get(key, spec["default"])
            if type(value) is not int or not spec["min"] <= value <= spec["max"]:
                raise ValueError(f"{spec['label']} — целое число от {spec['min']} до {spec['max']}.")
            limits[key] = value
        return dict(active=active, grants=_codes(grants), settings=limits)

    @_serialized
    def configure(self, id: str, active: bool, grants: list[str], settings: dict):
        policy = self._policy(active, grants, settings)
        plugin = self._registry.get(_code(id))
        if not plugin:
            raise ValueError(f"Плагин {id} не установлен.")
        if set(grants) - (self._schema["features"].keys() & plugin["features"]):
            raise ValueError("Плагин или оболочка не поддерживает запрошенную функцию.")
        state = self._load()
        if active and (problems := self._issues(id, state)):
            raise ValueError(" ".join(problems))
        state["policies"][id] = dict(version=plugin["version"], fingerprint=plugin["fingerprint"], **policy)
        self._save(state)

    def _current(self, id, state):
        plugin = self._registry.get(id)
        stored = state["policies"].get(id)
        if plugin and stored is None and self._defaults.get(id):
            return self._policy(True, self._defaults[id], {})
        if (plugin and stored and stored["version"] == plugin["version"]
                and stored.get("fingerprint", "") == plugin["fingerprint"]):
            return stored
        return {}

    def policy(self, id: str) -> dict:
        """Return the requested policy. Use allowed() for an execution decision."""
        stored = self._current(_code(id), self._load())
        if not stored:
            return self._policy(False, [], {})
        return {key: stored[key] for key in ("active", "grants", "settings")}

    def _permits(self, id, required, state):
        policy = self._current(id, state)
        return bool(policy and policy["active"]
                    and all(f in policy["grants"] and f in self._registry[id]["features"] for f in required)
                    and not self._issues(id, state))

    def allowed(self, id: str, feature: str) -> bool:
        return self._permits(_code(id), [_code(feature)], self._load())

    def authorize(self, id: str, *features: str) -> dict:
        """Check activation and grants against the same snapshot as the resource limits."""
        state = self._load()
        if not self._permits(_code(id), (), state):
            raise ValueError(f"Плагин {id} отключён или недоступен.")
        stored = self._current(id, state)
        for feature in features:
            if feature not in stored["grants"] or feature not in self._registry[id]["features"]:
                title = self._schema["features"].get(feature, {}).get("label", feature)
                raise ValueError("Нет разрешения на действие «" + title + "».")
        return {key: stored[key] for key in ("active", "grants", "settings")}

    def _requires(self, method):
        if _code(method) not in self._schema["methods"]:
            raise ValueError("Неизвестный метод оболочки.")
        return self._schema["methods"][method]["requires"]

    @_serialized
    def select(self, method: str, id: str):
        required = self._requires(method)
        state = self._load()
        if id == "":
            state["selection"].pop(method, None)
        elif self._permits(_code(id), required, state):
            state["selection"][method] = id
        else:
            raise ValueError("Для этого метода нужен активный совместимый плагин со всеми разрешениями.")
        self._save(state)

    def selected(self, method: str) -> str:
        required = self._requires(method)
        state = self._load()
        id = state["selection"].get(method, "")
        return id if self._permits(id, required, state) else ""

    @_serialized
    def forget(self, id: str):
        state = self._load()
        state["policies"].pop(_code(id), None)
        state["diagnostics"].pop(id, None)
        state["selection"] = {m: p for m, p in state["selection"].items() if p != id}
        self._save(state)

    @_serialized
    def record(self, id: str, text: str):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Сообщение журнала не должно быть пустым.")
        state = self._load()
        messages = state["diagnostics"].setdefault(_code(id), [])
        messages.append(text[:4096])
        del messages[:-100]
        self._save(state)

    def diagnostics(self, id: str) -> list[str]:
        return self._load()["diagnostics"].get(_code(id), [])

    def _load(self):
        # Fresh snapshots also let different dialogs observe revocations immediately.
        header = dict(format=1, id=self._schema["id"], api=self._schema["api"])
        try:
            state = _mapping(json.loads(self.path.read_text(encoding="utf-8-sig")))
        except FileNotFoundError:
            return dict(**header, policies={}, selection={}, diagnostics={})
        except (ValueError, RecursionError) as exc:
            raise ValueError("Повреждён файл настроек плагинов.") from exc
        if any(type(state.get(k)) is not type(v) or state[k] != v for k, v in header.items()):
            raise ValueError("Файл настроек предназначен для другой оболочки или версии API.")
        for key, entry in _mapping(state.get("policies")).items():
            _version(_mapping(entry).get("version"))
            policy = self._policy(entry.get("active"), entry.get("grants"), entry.get("settings"))
            state["policies"][key] = dict(version=entry["version"], fingerprint=entry.get("fingerprint", ""), **policy)
        for provider in _mapping(state.get("selection")).values():
            _code(provider)
        for messages in _mapping(state.get("diagnostics")).values():
            if not isinstance(messages, list) or any(not isinstance(m, str) for m in messages):
                raise ValueError("Повреждён журнал плагинов.")
        return state

    def _save(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False)
        temp = Path(stream.name)
        try:
            with stream:
                json.dump(state, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)
