#!/bin/bash
# It checks that the inetrnet block is permanent. 
set -euo pipefail

MARKER=/etc/ai-student-build
FILES=/tmp/ai-student

if [ ! -f "$MARKER" ]; then
    echo "ERROR: $MARKER not found. This script only runs inside the AI Services student build VM." >&2
    exit 1
fi

RULES=(
    "iptables OUTPUT -j AI-EGRESS-HOST"
    "iptables DOCKER-USER -i br-+ -j AI-EGRESS"
    "iptables DOCKER-USER -i docker0 -j AI-EGRESS"
    "ip6tables OUTPUT -j AI-EGRESS6"
)

block_missing() {
    local missing=0 rule
    local -a args
    if ! systemctl is-active --quiet ai-egress.service; then
        echo "ai-egress.service is not active"
        missing=1
    fi
    for rule in "${RULES[@]}"; do
        read -ra args <<< "$rule"
        if ! "${args[0]}" -C "${args[@]:1}" 2>/dev/null; then
            echo "rule missing: $rule"
            missing=1
        fi
    done
    return "$missing"
}

wait_for_block() {
    local i out=""
    for i in $(seq 1 12); do
        if out=$(block_missing); then
            echo "[egress] $1: ai-egress.service active, all ${#RULES[@]} rules present"
            return 0
        fi
        sleep 5
    done
    echo "ERROR ($1): $out" >&2
    exit 1
}

wait_for_block "after the reboot"
python3 "$FILES/egress_check.py" after
python3 "$FILES/egress_check.py" containers

echo "Restarting Docker..."
systemctl restart docker
wait_for_block "after a Docker restart"
python3 "$FILES/egress_check.py" after
python3 "$FILES/egress_check.py" containers