#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
    echo "Usage: $0 SPACE (e.g. me/redline)" >&2
    exit 1
fi

SPACE="$1"
REF="${2:-main}"   # deploy the public branch, never the private working branch
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STORE=data/lookup/redline-us-all.sqlite                         # small memory: `make lookup`
[ -f "$ROOT/$STORE" ] || STORE=data/packs/redline-us-all-hybrid   # needs 6 GB of memory

if [ ! -e "$ROOT/$STORE" ]; then
    echo "Missing store at $ROOT/$STORE. Build it first: make all-cases, then make lookup" >&2
    exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

git -C "$ROOT" archive "$REF" | tar -x -C "$tmp"
# Backstop: private planning material never goes to a public Space.
rm -rf "$tmp/AGENTS.md" "$tmp/docs/handoff" "$tmp/docs/SCALING.md" "$tmp/bench/equivalence.py"
mkdir -p "$tmp/$(dirname $STORE)"
cp -rL "$ROOT/$STORE" "$tmp/$STORE"

cat > "$tmp/README.md" <<'EOF'
---
title: Redline
emoji: ⚖️
colorFrom: red
colorTo: gray
sdk: docker
app_port: 7860
pinned: true
short_description: Catch fabricated and overruled case citations before you file.
---
Redline checks every case citation in a brief against a Relate graph of federal cases.
Code and documentation: https://github.com/PrinceJha-Qua/Redline
EOF

hf upload "$SPACE" "$tmp" . --repo-type space
