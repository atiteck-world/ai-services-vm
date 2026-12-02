#!/bin/bash
# Last step of the build process. Removes the marker file to prevent re-running the build scripts in the same VM.
set -euo pipefail

MARKER=/etc/ai-base-build
BASE=/opt/ai-services

if [ ! -f "$MARKER" ]; then
    echo "ERROR: $MARKER not found. The script only runs inside the AI Services base build VM." >&2
    exit 1
fi

echo "Removing containers and volumes created during the build process..."
mapfile -t containers < <(docker ps -aq)
if (( ${#containers[@]} > 0 )); then
    docker rm -f "${containers[@]}" >/dev/null
fi
docker volume prune -a -f >/dev/null

echo "Removing the offline check's working folder..."
rm -rf /opt/offline-check

echo "Removing Ollama key pairs..."
find "$BASE" -type f -name 'id_ed25519*' -print -delete

echo "Cleaning the apt cache..."
apt-get clean

echo "Filling the disk with zeros to reduce the image size..."
dd if=/dev/zero of=/zero.fill bs=1M status=none 2>/dev/null || true
sync
rm -f /zero.fill
sync

echo "Base build complete. Removing marker file to prevent re-running the build scripts in the same VM..."
rm -f "$MARKER"