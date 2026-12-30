#!/bin/sh
# Выгружает патч serial_bridge из форка Klipper (klipper/, ветка mcu-serial-bridge)
# в klipper-patch/: mcu.patch (изменения src/), serial_bridge.py и BASE.
# Запускать на машине разработчика после правок ветки или rebase.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
FORK="$ROOT/klipper"
BRANCH="${BRANCH:-mcu-serial-bridge}"
OUT="$ROOT/klipper-patch"

# База — родитель самого старого коммита моста в ветке
first=$(git -C "$FORK" rev-list --reverse --grep='^serial_bridge:' "$BRANCH" | head -n 1)
[ -n "$first" ] || { echo "в $BRANCH нет коммитов serial_bridge:" >&2; exit 1; }
base=$(git -C "$FORK" rev-parse "$first^")

mkdir -p "$OUT"
git -C "$FORK" diff --binary "$base" "$BRANCH" -- src > "$OUT/mcu.patch"
git -C "$FORK" show "$BRANCH:klippy/extras/serial_bridge.py" > "$OUT/serial_bridge.py"
printf '%s\n' "$base" > "$OUT/BASE"
echo "база $(git -C "$FORK" log -1 --format='%h %s' "$base")"
echo "выгружено в $OUT"
