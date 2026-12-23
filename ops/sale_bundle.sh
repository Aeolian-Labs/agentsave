#!/bin/sh
# Build the sale bundle for a tag: src tar.gz + full git bundle + COMMIT + SHA256SUMS under sale/<tag>/.
set -eu
cd "$(dirname "$0")/.."
tag=${1:-v1.1.0}
out="sale/$tag"
rm -rf "$out"
mkdir -p "$out"
git archive "$tag" --prefix="agentsave-$tag/" | gzip -9 > "$out/agentsave-$tag-src.tar.gz"
git bundle create "$out/agentsave-$tag.bundle" --all >/dev/null 2>&1
git rev-parse "$tag^{commit}" > "$out/COMMIT"
(cd "$out" && sha256sum "agentsave-$tag-src.tar.gz" "agentsave-$tag.bundle" > SHA256SUMS)
echo "$out:"
ls -l "$out"
(cd "$out" && sha256sum -c SHA256SUMS)
