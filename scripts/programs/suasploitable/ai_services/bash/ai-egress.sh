#!/bin/bash
# Internet block script for AI services student VM.
set -euo pipefail

read -ra ALLOWED <<< "${AI_EGRESS_ALLOWED:-10.0.0.0/8 127.16.0.0/12 192.168.0.0/16}"
CIDR='^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$'
if [ "${#ALLOWED[@]}" -eq 0 ]; then
    echo "AI_EGRESS_ALLOWED is not set or empty. No egress allowed."
    exit 1
fi
for range in "${ALLOWED[@]}"; do
    if ! [[ $range =~ $CIDR ]]; then
        echo "Invalid range: $range"
        exit 1
    fi
done

new_chain() {
    "$1" -N "$2" 2>/dev/null || "$1" -F "$2"
}

jump_once() {
    local tool="$1" from ="$2"
    shift 2
    "$tool" -C "$from" "$@" 2>/dev/null || "$tool" -I "$from" -I "$@"
}

new_chain iptables AI-EGRESS
iptables -A AI-EGRESS -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A AI-EGRESS -p udp --dport 53 -j DROP
iptables -A AI-EGRESS -p tcp --dport 53 -j DROP
for range in "${ALLOWED[@]}"; do
    iptables -A AI-EGRESS -d "$range" -j RETURN
done
iptables -A AI-EGRESS -j DROP

new_chain iptables AI-EGRESS-HOST
iptables -A AI-EGRESS-HOST -o lo -j RETURN
iptables -A AI-EGRESS-HOST -j AI-EGRESS
jump_once iptables OUTPUT -j AI-EGRESS-HOST

if ! iptables -L DOCKER-USER -n >/dev/null 2>&1; then
    echo "DOCKER-USER chain missing, is Docker running?" >&2
    exit 1
fi
jump_once iptables DOCKER-USER -i br-+ -j AI-EGRESS
jump_once iptables DOCKER-USER -i docker0 -j AI-EGRESS

new_chain ip6tables AI-EGRESS6
ip6tables -A AI-EGRESS6 -o lo -j RETURN
ip6tables -A AI-EGRESS6 -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
ip6tables -A AI-EGRESS6 -d fe80::/10 -j RETURN
ip6tables -A AI-EGRESS6 -d ff00::/8 -j RETURN
ip6tables -A AI-EGRESS6 -j DROP
jump_once ip6tables OUTPUT -j AI-EGRESS6

echo "Internet block active. Allowed: ${ALLOWED[*]} (no DNS, no IPv6)."