#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
    echo "Usage: $0 SPACE (e.g. me/redline)" >&2
    exit 1
fi

SPACE="$1"
REF="${2:-main}"   # deploy the public branch, never the private working branch
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LEAN_STORE="$ROOT/data/packs/redline-federal-lean"

if [ ! -d "$LEAN_STORE" ]; then
    echo "Missing lean store at $LEAN_STORE. Build it first: python -m ingest.build_store --pack federal-lean" >&2
    exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

git -C "$ROOT" archive "$REF" | tar -x -C "$tmp"
# Backstop: private planning material never goes to a public Space.
rm -rf "$tmp/AGENTS.md" "$tmp/docs/handoff" "$tmp/docs/SCALING.md" "$tmp/bench/equivalence.py"
mkdir -p "$tmp/data/packs"
cp -r "$LEAN_STORE" "$tmp/data/packs/redline-federal-lean"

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
