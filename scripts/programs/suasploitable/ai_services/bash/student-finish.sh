#!/bin/bash
# Last step of the student build before the course scripts autostart.sh and permissions.sh.
# It removes what the build left behind and, as the very last step, the marker.
set -euo pipefail

MARKER=/etc/ai-student-build

if [ ! -f "$MARKER" ]; then
    echo "ERROR: $MARKER not found. This script only runs inside the AI Services student build VM." >&2
    exit 1
fi

echo "Removing probe containers and network left by the checks..."
docker rm -f ai-egress-probe-bridge ai-egress-probe-network >/dev/null 2>&1 || true
docker network rm ai-egress-probe >/dev/null 2>&1 || true

echo "Removing the build files..."
rm -rf /tmp/ai-student

echo "Cleaning the apt cache..."
apt-get clean

echo "Student build complete. Removing the marker file..."
rm -f "$MARKER"