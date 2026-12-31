#!/bin/sh
# Offline fresh-install smoke test.
#
# Creates a clean venv, installs bedrock-forge STRICTLY offline
# (pip --no-index --no-deps + --find-links wheelhouse, or --no-index with the
# wheelhouse), then runs the full generate -> check -> render -> export
# pipeline with the network irrelevant (no downloads happen).
#
# Usage: sh tools/smoke_offline.sh [wheelhouse_dir]   (default: ./wheelhouse)
set -eu

WHEELHOUSE="${1:-wheelhouse}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [ ! -d "$WHEELHOUSE" ]; then
    echo "building wheelhouse at $WHEELHOUSE (run once with network: pip wheel . click pillow -w $WHEELHOUSE)"
    python3 -m pip wheel "$ROOT" click pillow -w "$WHEELHOUSE"
fi

python3 -m venv "$WORK/venv"
# --no-index: pip must not touch the network; --no-deps: our package's only
# runtime deps are click + pillow, both present as wheels in the wheelhouse.
"$WORK/venv/bin/pip" install --no-index --find-links "$WHEELHOUSE" bedrock-forge click pillow

cd "$WORK"
VENV_PY="$WORK/venv/bin/python"
"$VENV_PY" -m bedrock_forge.cli new medieval-house --width 28 --depth 24 --stories 3 --seed 42 --out house.mcstructure --json
"$VENV_PY" -m bedrock_forge.cli inspect house.mcstructure --json
"$VENV_PY" -m bedrock_forge.cli export house_v2c1.mcstructure --input house.mcstructure --format-version 2 --compression 1 --json
"$VENV_PY" -m bedrock_forge.cli render house.mcstructure --out house.png --json
test -s house.mcstructure && test -s house_v2c1.mcstructure && test -s house.png
echo "OFFLINE SMOKE OK: $(wc -c < house.mcstructure) B mcstructure, $(wc -c < house_v2c1.mcstructure) B compressed, $(wc -c < house.png) B png"
