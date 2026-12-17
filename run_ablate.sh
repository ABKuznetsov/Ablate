#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "${SCI_BOOTSTRAP_PYTHON:-python3}" -I -B "$root/launcher/sci.py" "$@"
