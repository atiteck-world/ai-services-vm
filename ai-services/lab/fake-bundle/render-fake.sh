#!/bin/bash
# This renders the two fake bundles with the real renderer from its test fixtures,
# so that they always have the same files and shape as a real bundle. 
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
BUILDER=$ROOT/ai-services/builder
FIXTURES=$BUILDER/tests/fixtures
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

for name in all none; do
    python3 "$BUILDER/render.py" "$FIXTURES/$name" --base-manifest "$FIXTURES/base-manifest.json" --out "$TMP/$name"
    # Mark it as fake. student-bundle.sh warns about a fake bundle
    python3 - "$TMP/$name/bundle.json" <<'PY'
import json, sys
path = sys.argv[1]
bundle = {"fake": True, **json.load(open(path, encoding="utf-8"))}
open(path, "w", encoding="utf-8").write(json.dumps(bundle, indent=2) + "\n")
PY
    rm -rf "$ROOT/ai-services/lab/fake-bundle/$name"
    cp -a "$TMP/$name" "$ROOT/ai-services/lab/fake-bundle/$name"
    echo "fake bundle '$name' rendered: ai-services/lab/fake-bundle/$name"
done
