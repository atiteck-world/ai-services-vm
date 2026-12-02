#!/bin/bash
# Offline check for AI services base image. blocks all network access to the container.
set -euo pipefail

MARKER=/etc/ai-base-build
BASE=/opt/ai-services

if [ ! -f "$MARKER" ]; then
    echo "ERROR: $MARKER not found. This script is intended to be run in the AI services base image."
    exit 1
fi

EXT_IF=$(ip route show default | awk '{print $5; exit}')
if [ -z "$EXT_IF" ]; then
    echo "ERROR: no default route found" >&2
    exit 1
fi

iptables -I DOCKER-USER -o "$EXT_IF" -j DROP
trap 'iptables -D DOCKER-USER -o "$EXT_IF" -j DROP || true' EXIT
echo "Container traffic to $EXT_IF blocked for the offline check."

python3 /tmp/offline_check.py "$BASE" "$BASE/offline_check.json" || true