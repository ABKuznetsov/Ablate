set -eu
for n in 100 1000 2000 10000; do
 for c in 2 6; do
  "$HOME/Library/Application Support/Sci/env/bin/python" -B tests/load.py "$n" "$c" "${2:-cpu}" >> "docs/load/$1.jsonl"
 done
done
