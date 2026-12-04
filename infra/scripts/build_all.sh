#!/usr/bin/env bash
# Layer + function zip; imprime tamanhos e cota Lambda (250 MB descompactado no total).
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
"$DIR/build_layer.sh"
"$DIR/build_zip.sh"
ROOT="$(cd "$DIR/../.." && pwd)"
OUT="$ROOT/infra/build"
LAYER_UNZ=$(du -sb "$OUT/layer" | awk '{print $1}')
FUNC_UNZ=$(du -sb "$OUT/function" | awk '{print $1}')
TOTAL=$((LAYER_UNZ + FUNC_UNZ))
LIMIT=$((250 * 1024 * 1024))
echo "---"
echo "Unzipped layer:   $(du -sh "$OUT/layer" | awk '{print $1}') (${LAYER_UNZ} bytes)"
echo "Unzipped function: $(du -sh "$OUT/function" | awk '{print $1}') (${FUNC_UNZ} bytes)"
echo "Unzipped total:   $((TOTAL / 1024 / 1024)) MiB (limit 250 MiB)"
if [ "$TOTAL" -gt "$LIMIT" ]; then
  echo "WARNING: unzipped total exceeds Lambda combined limit" >&2
  exit 1
fi