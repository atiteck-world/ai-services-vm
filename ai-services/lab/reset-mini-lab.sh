#!/bin/bash
# Resets the AI VM of the mini lab the way the lab resets a machine: stop it, replace its disk with a
# new empty copy-on-write disk on the student layer, start it. Everything changed in the VM is gone.
# Kali and the network are not touched.
#
# Usage: ai-services/lab/reset-mini-lab.sh <main dir> <running number>

set -euo pipefail

if [ $# -lt 2 ]; then
	cat << EOF
Parameters:
1. Main directory
2. Running number (two digits, 00-55)
EOF
	exit 0
fi

die() { echo "ERROR: $*" >&2; exit 1; }

N=$2
if ! [[ $N =~ ^[0-9]{2}$ ]] || (( 10#$N > 55 )); then
	die "running number must be two digits from 00 to 55: '$N'"
fi

MAIN_DIR=$(realpath -m "$1")
AI_DIR=$MAIN_DIR/ai
AI_NAME=suasploitable${N}-ai
AI_MAC=52:54:00:a1:1e:${N}
NET=hacking${N}
VIRSH=(virsh -c qemu:///system)

[ -f "$AI_DIR/suasploitable_ai.qcow2" ] || die "student layer missing: $AI_DIR/suasploitable_ai.qcow2"
"${VIRSH[@]}" dominfo "$AI_NAME" &> /dev/null || die "VM $AI_NAME does not exist (build-mini-lab.sh)"
"${VIRSH[@]}" net-info "$NET" &> /dev/null || die "network $NET does not exist (build-mini-lab.sh)"

# Stop hard, as a reset does; the disk is thrown away anyway
if [ "$("${VIRSH[@]}" domstate "$AI_NAME")" != "shut off" ]; then
	"${VIRSH[@]}" destroy "$AI_NAME"
fi

# New disk on the student layer (this is the same command as build-mini-lab.sh)
rm -f "$AI_DIR/suasploitable_ai.disk.qcow2"
(cd "$AI_DIR" && qemu-img create -f qcow2 -F qcow2 -b suasploitable_ai.qcow2 suasploitable_ai.disk.qcow2)

"${VIRSH[@]}" start "$AI_NAME"

# Wait up to 3 minutes for the lease. Leases from before the reset stay in the list until they expire,
# so only a lease that appears or changes after the start counts.
lease() {
	"${VIRSH[@]}" net-dhcp-leases "$NET" --mac "$AI_MAC" | awk -v m="$AI_MAC" '$3 == m { print $1, $2, $5 }'
}
OLD=$(lease)
AI_IP=""
for _ in $(seq 36); do
	sleep 5
	NOW=$(lease)
	if [ -n "$NOW" ] && [ "$NOW" != "$OLD" ]; then
		AI_IP=$(echo "$NOW" | tail -n 1 | awk '{ split($3, a, "/"); print a[1] }')
		break
	fi
done

if [ -z "$AI_IP" ]; then
	echo "WARNING: $AI_NAME got no new DHCP lease after 3 minutes (virsh -c qemu:///system vncdisplay $AI_NAME)" >&2
	exit 1
fi
echo "Reset $AI_NAME: new disk, address $AI_IP"