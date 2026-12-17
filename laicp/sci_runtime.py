"""Ablate scientific operations. Control data and project state never enter the worker."""
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address
import socket
from statistics import fmean
from urllib.parse import urlsplit

from . import sci_package as pkg
from .sci_package import require


class _PublicConnection(HTTPSConnection):
    """Connect to a single checked public IP with the signed DNS name for TLS."""
    def connect(self):
        addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        require(addresses and all(ip_address(a[4][0]).is_global and not ip_address(a[4][0]).is_multicast
                                  for a in addresses), "Сервер должен иметь публичный адрес.")
        ip = addresses[0][4][0]
        sock = socket.create_connection((ip, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise


def _post(url, data, timeout):
    target = urlsplit(url)
    connection = _PublicConnection(target.hostname, 443, timeout=timeout)
    try:
        connection.request("POST", target.path, body=data, headers={"Content-Type": "application/json",
                                                                   "Accept": "application/json"})
        reply = connection.getresponse()
        require(reply.status == 200 and reply.headers.get_content_type() == "application/json",
                "Сервис должен вернуть JSON с кодом 200. Перенаправления запрещены.")
        return reply.read(pkg.MAX_MESSAGE + 1)
    except (OSError, HTTPException) as exc:
        raise ValueError("Сервис не ответил или проверка HTTPS не пройдена.") from exc
    finally:
        connection.close()


def rights(obj):
    return [s for s in obj.manifest["permissions"] if s.startswith(("data.", "method.", "network."))]


def authorize(manager, name, *extra):
    obj = manager.host.scientific[name]
    policy = manager.require(name, *rights(obj), *extra)
    manager.host.verify(name)
    manager.host.store.license(obj)
    return policy


def _reply(raw, m, inputs):
    require(type(raw) is bytes and 0 < len(raw) <= pkg.MAX_MESSAGE, "Недопустимый размер ответа.")
    response = pkg.decode(raw)
    require(type(response) is dict and {"status", "result", "diagnostics", "algorithm_version"}
            <= response.keys() <= {"status", "result", "diagnostics", "algorithm_version", "corrected_cps"}
            and response["status"] == "ok" and response["algorithm_version"] == m["passport"]["algorithm_version"],
            "Ошибка расчёта или другая версия алгоритма.")
    lines = response["diagnostics"]
    require(type(lines) is list and len(lines) <= 32 and all(pkg.text(t) for t in lines),
            "Проверьте диагностические сообщения плагина.")
    if m["method"] in pkg.contracts.CONTRACTS:
        require("corrected_cps" not in response)
        pkg.contracts.validate_result(m["method"], response["result"], inputs)
        return response
    cps = inputs["cps"]
    model = pkg.result_values(m, response["result"], len(cps))
    if "corrected_cps" in response:
        clean = response["corrected_cps"]
        require(m["method"] == "background" and type(clean) is list and len(clean) == len(cps)
                and all(pkg.number(v) and abs((x-b)-v) <= 1e-9 * max(1, abs(x-b))
                        for x, b, v in zip(cps, model, clean)),
                "Скорректированный сигнал не согласуется с моделью фона.")
    return response


def execute(manager, name, method, inputs, params, consent=None):
    """The consent callback runs once immediately before a single outbound request."""
    from .execution import execute as core_execute

    obj = manager.host.scientific[name]
    m = obj.manifest
    require(method == m["method"], "Этап не заявлен в паспорте.")
    policy = authorize(manager, name)
    timeout = policy["settings"]["timeout_s"]
    n = pkg.validate_input(m, inputs)
    contract = "ablate.analysis/1" if method in pkg.contracts.CONTRACTS else "ablate.signal/1"
    request = pkg.encode(dict(format=contract, method=method, input=inputs,
                              parameters=pkg.parameters(obj.parameters, params),
                              algorithm_version=m["passport"]["algorithm_version"]))
    require(len(request) <= pkg.MAX_MESSAGE, "Для одного запроса допускается до 16 МиБ.")
    meta = dict(runtime_sha256=pkg.digest(obj.runtime), signer_sha256=obj.fingerprint,
                input_sha256=pkg.digest(request), algorithm_version=m["passport"]["algorithm_version"],
                execution=m["execution"], parameters=params)
    if any(type(v) in (str, bool) for v in params.values()):
        meta["parameter_types"] = {k: obj.parameters[k]["type"] for k, v in params.items() if type(v) in (str, bool)}
    if obj.url:
        require(consent is not None and consent(obj, n, len(request), params, meta["input_sha256"]) is True,
                "Отправка данных отменена. Для удалённого метода требуется разовое согласие.")

    def invoke(payload, _):
        require(pkg.digest(payload) == meta["input_sha256"])
        authorize(manager, name)
        if obj.url:
            raw = _post(obj.url, payload, timeout)
        else:
            from .sci_isolation import run
            raw = run(m["execution"], obj.runtime, payload, timeout)
        return pkg.encode(_reply(raw, m, inputs))

    output, checkpoint = core_execute("laicp.plugin." + method, request,
                                      dict(plugin=name, version=obj.version, sha256=obj.sha256, **meta), invoke)
    authorize(manager, name)
    answer = pkg.decode(output)
    meta["diagnostics"] = answer["diagnostics"]
    return answer["result"], meta, checkpoint


def stage(manager, name, method, inputs, signal, consent=None):
    obj = manager.host.scientific[name]
    try:
        values, meta, checkpoint = execute(manager, name, method, inputs, manager.host.store.parameters(obj), consent)
        result = dict(id=name, version=obj.version, sha256=obj.sha256, provenance=meta)
        if method == "despike":
            result["values"] = values
        elif type(values) is list:
            result["model"] = values
            result["value"] = fmean(values[signal[0]:signal[1]+1])
        else:
            result["value"] = values
    except (ValueError, OSError) as exc:
        manager.center.record(name, str(exc)[:512])
        raise
    manager.center.record(name, "Выполнено · " + manager.schema["methods"][method]["label"])
    return result, checkpoint


def validate_examples(manager, name, consent=None):
    obj = manager.host.scientific[name]
    m = obj.manifest
    reports = []
    for case in obj.examples:
        values, meta, _ = execute(manager, name, m["method"], case["input"], case["parameters"], consent)
        if m["method"] in pkg.contracts.CONTRACTS:
            error = pkg.contracts.error(m["method"], values, case["expected"], case["input"])
        else:
            n = len(case["input"]["cps"])
            expected = pkg.result_values(m, case["expected"], n)
            actual = pkg.result_values(m, values, n)
            error = max(abs(a-b) for a, b in zip(expected, actual, strict=True))
        reports.append(dict(name=case["name"], error=error, atol=case["atol"], passed=error <= case["atol"],
                            diagnostics=meta["diagnostics"]))
    passed = sum(r["passed"] for r in reports)
    manager.center.record(name, f"Контрольные примеры · {passed}/{len(reports)}")
    return reports
