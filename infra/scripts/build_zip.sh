#!/usr/bin/env bash
# Gera infra/build/agent.zip para Lambda python3.13 arm64 (só pacote agent/ + deps; sem ui/, tests/, docs/).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
OUT="$ROOT/infra/build"
rm -rf "$OUT/pkg" "$OUT/agent.zip" && mkdir -p "$OUT/pkg"
if [ -f "$ROOT/.venv/bin/activate" ]; then
  # shellcheck disable=SC1091
  . "$ROOT/.venv/bin/activate"
fi
pip install -q --target "$OUT/pkg" \
  --platform manylinux2014_aarch64 --platform manylinux_2_28_aarch64 \
  --python-version 3.13 --implementation cp --only-binary=:all: \
  pydantic-ai-harness[aws-lambda]==0.78.0 \
  pydantic-ai-slim[bedrock,anthropic,openai]==2.78.0 \
  aws-durable-execution-sdk-python==3.1.0 \
  PyYAML
rm -rf "$OUT/pkg"/boto3* "$OUT/pkg"/botocore* "$OUT/pkg"/s3transfer* "$OUT/pkg"/jmespath* "$OUT/pkg"/*.dist-info/RECORD 2>/dev/null || true
find "$OUT/pkg" -name '__pycache__' -type d -prune -exec rm -rf {} +
cp -r agent "$OUT/pkg/agent"
# Fallback sem S3: bundles embutidos (BUNDLE_ROOT padrão = /var/task/bundles).
mkdir -p "$OUT/pkg/bundles"
for name in demo-analyst databricks-analyst taxi-analyst web-researcher; do
  mkdir -p "$OUT/pkg/bundles/$name"
  cp -aL "$ROOT/bundles/$name/." "$OUT/pkg/bundles/$name/"
done
find "$OUT/pkg/bundles" -name "__pycache__" -type d -prune -exec rm -rf {} +
python3 -c "import shutil; shutil.make_archive('${OUT}/agent', 'zip', '${OUT}/pkg')"
ls -la "$OUT/agent.zip"
du -sh "$OUT/pkg" "$OUT/agent.zip"
echo "Lambda handler: agent.handlers.lambda_handler.handler"