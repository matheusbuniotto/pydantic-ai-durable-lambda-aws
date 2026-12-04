#!/usr/bin/env bash
# Gera infra/build/layer.zip — dependências Python para Lambda layer (python3.13, arm64).
# Layout AWS: python/... na raiz do zip.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
OUT="$ROOT/infra/build"
LAYER_DIR="$OUT/layer"
rm -rf "$LAYER_DIR" "$OUT/layer.zip"
mkdir -p "$LAYER_DIR/python"
if [ -f "$ROOT/.venv/bin/activate" ]; then
  # shellcheck disable=SC1091
  . "$ROOT/.venv/bin/activate"
fi
pip install -q --target "$LAYER_DIR/python" \
  --platform manylinux2014_aarch64 --platform manylinux_2_28_aarch64 \
  --python-version 3.13 --implementation cp --only-binary=:all: \
  pydantic-ai-harness[aws-lambda]==0.78.0 \
  pydantic-ai-slim[bedrock,anthropic,openai]==2.78.0 \
  aws-durable-execution-sdk-python==3.1.0 \
  PyYAML
# Runtime já inclui boto3/botocore; não empacotar no layer.
rm -rf "$LAYER_DIR/python"/boto3* "$LAYER_DIR/python"/botocore* \
  "$LAYER_DIR/python"/s3transfer* "$LAYER_DIR/python"/jmespath* \
  "$LAYER_DIR/python"/*.dist-info/RECORD 2>/dev/null || true
find "$LAYER_DIR" -name '__pycache__' -type d -prune -exec rm -rf {} +
python3 -c "import shutil; shutil.make_archive('${OUT}/layer', 'zip', '${LAYER_DIR}')"
ls -la "$OUT/layer.zip"
du -sh "$LAYER_DIR" "$OUT/layer.zip"
echo "Layer layout: python/ (compatible runtimes: python3.13, arch: arm64)"