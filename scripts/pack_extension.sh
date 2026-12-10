#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EXT_DIR="$ROOT/extension"
OUT_DIR="$ROOT/dist"
OUT_ZIP="$OUT_DIR/redline-lens.zip"

mkdir -p "$OUT_DIR"
rm -f "$OUT_ZIP"

python3 - "$EXT_DIR" "$OUT_ZIP" <<'EOF'
import sys, zipfile
from pathlib import Path

ext_dir = Path(sys.argv[1])
out_zip = Path(sys.argv[2])

with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    for p in sorted(ext_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ext_dir)
        if rel.name == "screenshot.png":
            continue
        zf.write(p, rel.as_posix())

print(f"Packaged {out_zip}")
EOF
