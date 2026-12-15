#!/usr/bin/env bash
# BacklinkPilot image import (Linux server).
# Usage: bash scripts/import-images.sh /tmp/backlinkpilot-images-1.0.0-<ts>.tar
set -euo pipefail
if [ "$#" -lt 1 ]; then echo "Usage: $0 <images.tar> [tag]" >&2; exit 2; fi
TAR="$1"
TAG="${2:-1.0.0}"
case "$TAG" in ""|*[!A-Za-z0-9_.-]*) echo "Invalid tag: $TAG" >&2; exit 2 ;; esac
if [ ! -f "$TAR" ]; then echo "Image tar not found: $TAR" >&2; exit 2; fi
echo "Loading images from $TAR ..."
docker load -i "$TAR"
for svc in api worker web; do
  docker image inspect "backlinkpilot-$svc:$TAG" >/dev/null 2>&1 || { echo "Missing image backlinkpilot-$svc:$TAG after load" >&2; exit 1; }
done
echo "IMAGES_LOADED"
