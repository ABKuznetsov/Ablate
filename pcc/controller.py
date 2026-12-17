"""Application-neutral package lifecycle. The host supplies its own catalog and policy."""
from pathlib import Path
from . import Center


class Controller:
    def __init__(self, schema, path, host):
        self.schema, self.path, self.host = schema, Path(path), host
        self.reload()

    def reload(self):
        self.center = Center(self.schema, self.path)
        self.errors = {}
        for identifier in self.host.ids():
            try:
                info = self.host.describe(identifier)
                self.center.register(identifier, **info)
            except Exception as exc:
                self.errors[identifier] = str(exc)

    def packages(self):
        return sorted(set(self.errors) | set(self.center.inventory()))

    def require(self, identifier, *features):
        if identifier in self.errors:
            raise ValueError(self.errors[identifier])
        return self.center.authorize(identifier, *features)

    def configure(self, identifier, enabled, grants, settings):
        self.center.configure(identifier, enabled, grants, settings)
        self.center.record(identifier, "Включён" if enabled else "Отключён")

    def change(self, identifier, action, path=None, digest=None):
        """Delegate verification, file operations and OS permissions to the host."""
        if action == "remove":
            dependants = [other for other in self.center.inventory()
                          if identifier in self.center.dependencies(other)]
            if dependants:
                raise ValueError("Зависят другие расширения: " + ", ".join(dependants))
        self.host.change(identifier, action, path, digest)
        if identifier in self.center.inventory():
            self.center.forget(identifier)
        self.reload()
        if action != "remove" and identifier in self.center.inventory():
            self.center.record(identifier, "Версия изменена. Перед запуском проверьте разрешения.")

    def invoke(self, identifier, method, *args):
        spec = self.schema["methods"][method]
        policy = self.require(identifier, *spec["requires"])
        try:
            result = self.host.invoke(identifier, method, policy["settings"], *args)
            self.require(identifier, *spec["requires"])
        except Exception as exc:
            self.center.record(identifier, str(exc))
            raise
        self.center.record(identifier, "Выполнено · " + spec["label"])
        return result
