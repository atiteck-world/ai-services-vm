#!/bin/bash
# This installs the internet block in the studemnt VM and checks it.
set -euo pipefail

MARKER=/etc/ai-student-build
FILES=/tmp/ai-student

if [ ! -f "$MARKER" ]; then
    echo "ERROR: $MARKER not found. This script only runs inside the AI Services student build VM." >&2
    exit 1
fi

python3 "$FILES/egress_check.py" before

echo "Installing the internet block..."
install -m 0755 "$FILES/ai-egress.sh" /usr/local/sbin/ai-egress.sh
install -m 0644 "$FILES/ai-egress.service" /etc/systemd/system/ai-egress.service
cat > /etc/default/ai-egress <<'CONF'

AI_EGRESS_ALLOWED="10.0.0.0/8 172.16.0.0/12 192.168.0.0/16"
CONF
chmod 0644 /etc/default/ai-egress
systemctl daemon-reload
systemctl enable --now ai-egress.service

echo "Checking the internet block..."
python3 "$FILES/egress_check.py" after
python3 "$FILES/egress_check.py" containers