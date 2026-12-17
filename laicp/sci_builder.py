"""Build and inspect signed .sciplugin files without executing plugin code."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

if __package__:
    from . import sci_package as pkg, sci_trust as trust
else:
    # The standalone SDK also works under python -I -S.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import sci_package as pkg
    import sci_trust as trust


def _write(path, payload):
    with path.open("xb") as stream:
        stream.write(payload)


def _report(obj):
    return dict(id=obj.manifest["id"], version=obj.version, algorithm_version=obj.manifest["passport"]["algorithm_version"],
                fingerprint=obj.fingerprint, package_sha256=obj.sha256, runtime_sha256=pkg.digest(obj.runtime))


def _run(args):
    if args.command == "keygen":
        public = trust.generate(args.path)
        return dict(public=public, fingerprint=trust.fingerprint(public))
    if args.command == "pack":
        pkg.require(args.out.suffix.lower() == ".sciplugin", "Укажите файл .sciplugin.")
        data = pkg.build(args.folder, args.key)
        obj = pkg.parse(data)
        _write(args.out, data)
        return _report(obj)
    if args.command == "machine":
        return trust.machine_id()
    obj = pkg.parse(pkg.read(args.package))
    m = obj.manifest
    if args.command == "inspect":
        if args.fingerprint is not None:
            pkg.require(args.fingerprint.lower() == obj.fingerprint, "Отпечаток ключа автора не совпадает.")
        return dict(**_report(obj), fingerprint_checked=args.fingerprint is not None,
                    manifest=m, parameters=obj.parameters, ui=obj.ui, endpoint=obj.url,
                    examples=[case["name"] for case in obj.examples])
    pkg.require(m["requires_license"], "Для этого пакета лицензия не требуется.")
    pkg.require(args.out.suffix.lower() == ".license", "Укажите файл .license.")
    blob = trust.issue_license(args.key, m["id"], m["license"], args.holder, args.expires, args.machine)
    # A node-locked license is typically issued on a different computer.
    pkg.require(pkg.decode(blob)["signature"]["public"] == obj.public, "Нужен ключ, которым подписан пакет.")
    pkg.require(not args.expires or args.expires >= datetime.now(timezone.utc).date().isoformat(),
                "Срок действия лицензии уже истёк.")
    _write(args.out, blob)
    return dict(id=m["id"], license=m["license"], fingerprint=obj.fingerprint, expires=args.expires)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("keygen", help="Create an unencrypted private key outside the plugin folder")
    generate.add_argument("path", type=Path)
    pack = commands.add_parser("pack", help="Check the contract, package the declared runtime and sign")
    pack.add_argument("folder", type=Path)
    inspect = commands.add_parser("inspect", help="Verify signature and show the public contract offline")
    inspect.add_argument("package", type=Path)
    inspect.add_argument("--fingerprint", metavar="SHA256", help="Compare against an independently known signer")
    issue = commands.add_parser("license", help="Issue a signed entitlement for the given package")
    issue.add_argument("package", type=Path)
    issue.add_argument("--holder", required=True, help="Name of the license holder or laboratory")
    issue.add_argument("--expires", default="", metavar="YYYY-MM-DD", help="Last valid UTC day")
    issue.add_argument("--machine", default="", metavar="ID", help="Target computer's 64-character ID")
    commands.add_parser("machine", help="Show the local fingerprint for a node-locked license")
    for sub in (pack, issue):
        sub.add_argument("--key", type=Path, required=True, help="Author's private key")
        sub.add_argument("--out", type=Path, required=True, help="New output file, never overwritten")
    args = parser.parse_args(argv)
    try:
        result = _run(args)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(result if isinstance(result, str) else json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
