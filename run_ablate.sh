#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -n "${SCI_BOOTSTRAP_PYTHON:-}" ]; then
    exec "$SCI_BOOTSTRAP_PYTHON" -I -B "$root/launcher/sci.py" "$@"
fi
case "$(uname -s)" in
    Darwin) default="$HOME/Library/Application Support/Sci" ;;
    *) default="${XDG_DATA_HOME:-$HOME/.local/share}/Sci" ;;
esac
sci="${ABLATE_SCI_ROOT:-$default}"
# Use a local Sci seed even on systems with no python3 on PATH.
for env in "$sci/env" "$sci/env-$(uname -m)" "$sci"/env31[1-5] "$sci"/env[-_]3.1[1-5] "$sci"/env[-_]31[1-5] "$sci"/env3.1[1-5] "$sci"/apps/ablate/env31[1-5]; do
    [ ! -L "$env" ] && [ -f "$env/pyvenv.cfg" ] && [ ! -e "$env/.installing" ] && [ ! -e "$env/.ablate-pending" ] || continue
    if [ -x "$env/bin/python" ] && "$env/bin/python" -I -B "$root/launcher/fast_start.py" --check; then
        exec "$env/bin/python" -I -B "$root/launcher/sci.py" "$@"
    fi
done
for runtime in "$sci/python" "$sci"/runtimes/python-3.1[1-5].*; do
    [ ! -L "$runtime" ] && [ ! -e "$runtime/.installing" ] || continue
    case "${runtime##*/}" in
        python) ;;
        *) printf '%s\n' "${runtime##*/}" | grep -Eq '^python-3\.1[1-5]\.[0-9]+(-[a-zA-Z0-9_]+)?$' || continue ;;
    esac
    if [ -x "$runtime/bin/python3" ] && "$runtime/bin/python3" -I -B "$root/launcher/fast_start.py" --check; then
        exec "$runtime/bin/python3" -I -B "$root/launcher/sci.py" "$@"
    fi
done
exec python3 -I -B "$root/launcher/sci.py" "$@"
