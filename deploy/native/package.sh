#!/usr/bin/env bash
set -euo pipefail
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
out=${1:?output directory}
image=$(jq -er '.image + "@" + .digest' image-metadata.json)
revision=$(jq -er .revision image-metadata.json)
test "$revision" = "$GITHUB_SHA"
tree=$(mktemp -d)
container=$(docker create "$image")
trap 'docker rm -v "$container" >/dev/null; sudo rm -rf "$tree"' EXIT
docker export "$container" | sudo tar --numeric-owner -xpf - -C "$tree"
sudo chmod 755 "$tree"
sudo chroot "$tree" /usr/local/bin/node --check /opt/app/sub-store.bundle.js
mkdir -p "$out"
sudo mksquashfs "$tree" "$out/runtime.squashfs" -noappend -comp zstd -no-progress
jq '{image:(.image+"@"+.digest),revision}' image-metadata.json > "$out/image.json"
(cd "$out" && sha256sum runtime.squashfs image.json > SHA256SUMS)
