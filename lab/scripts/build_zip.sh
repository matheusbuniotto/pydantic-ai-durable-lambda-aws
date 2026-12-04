#!/usr/bin/env bash
# Gera lab/build/agent.zip para Lambda python3.13 arm64. Só local, nenhuma chamada AWS.
# O Lambda já traz boto3/botocore, então não vão no zip (menos tamanho). O SDK durable vai no zip (a AWS recomenda travar a versão).
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf build/pkg build/agent.zip && mkdir -p build/pkg
. .venv/bin/activate
pip install -q --target build/pkg \
  --platform manylinux2014_aarch64 --platform manylinux_2_28_aarch64 \
  --python-version 3.13 --implementation cp --only-binary=:all: \
  -r lambda/requirements.txt
rm -rf build/pkg/boto3* build/pkg/botocore* build/pkg/s3transfer* build/pkg/jmespath* build/pkg/*.dist-info/RECORD 2>/dev/null || true
find build/pkg -name '__pycache__' -type d -prune -exec rm -rf {} +
cp lambda/handler.py build/pkg/
cp -r lambda/agentpaths build/pkg/
# opcional: embute o bundle no zip (fallback sem S3). O handler usa BUNDLE_BUCKET quando definido.
mkdir -p build/pkg/bundle
for agent in demo-analyst databricks-analyst taxi-analyst web-researcher; do
  mkdir -p "build/pkg/bundle/$agent"
  cp -aL "bundle/$agent/." "build/pkg/bundle/$agent/"
done
find build/pkg/bundle -name "__pycache__" -type d -prune -exec rm -rf {} +
python3 -c "import shutil;shutil.make_archive('build/agent','zip','build/pkg')"
ls -la build/agent.zip
du -sh build/pkg
