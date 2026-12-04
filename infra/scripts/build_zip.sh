#!/usr/bin/env bash
# Gera infra/build/agent.zip — só código (agent/ + bundles embutidos). Deps ficam em build_layer.sh.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
OUT="$ROOT/infra/build"
STAGE="$OUT/function"
rm -rf "$STAGE" "$OUT/agent.zip"
mkdir -p "$STAGE"
cp -r agent "$STAGE/agent"
mkdir -p "$STAGE/bundles"
for name in demo-analyst databricks-analyst taxi-analyst web-researcher; do
  mkdir -p "$STAGE/bundles/$name"
  cp -aL "$ROOT/bundles/$name/." "$STAGE/bundles/$name/"
done
find "$STAGE" -name "__pycache__" -type d -prune -exec rm -rf {} +
python3 -c "import shutil; shutil.make_archive('${OUT}/agent', 'zip', '${STAGE}')"
ls -la "$OUT/agent.zip"
du -sh "$STAGE" "$OUT/agent.zip"
echo "Lambda handler: agent.handlers.lambda_handler.handler"
echo "Attach layer from: infra/build/layer.zip (run ./build_layer.sh first)"