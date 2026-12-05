#!/bin/bash
# Removes the mini lab built by build-mini-lab.sh: both VMs and the network.
#
# Usage: ai-services/lab/destroy-mini-lab.sh <main dir> <running number> [--disks]

set -euo pipefail

if [ $# -lt 2 ]; then
	cat << EOF
Parameters:
1. Main directory
2. Running number (two digits, 00-55)
3. --disks (optional): also delete the VM folders
EOF
	exit 0
fi

die() { echo "ERROR: $*" >&2; exit 1; }

N=$2
DISKS=no
if [ $# -ge 3 ]; then
	[ "$3" = "--disks" ] || die "unknown option: '$3'"
	DISKS=yes
fi
if ! [[ $N =~ ^[0-9]{2}$ ]] || (( 10#$N > 55 )); then
	die "running number must be two digits from 00 to 55: '$N'"
fi

MAIN_DIR=$(realpath -m "$1")
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)

# Check before anything is stopped
if [ "$DISKS" = yes ]; then
	case "$MAIN_DIR" in
		/ | "$HOME" | "$REPO" | "$REPO"/*) die "refusing to delete folders in $MAIN_DIR" ;;
	esac
fi

VIRSH=(virsh -c qemu:///system)
NET=hacking${N}

for vm in "suasploitable${N}-ai" "kali${N}"; do
	if "${VIRSH[@]}" dominfo "$vm" &> /dev/null; then
		if [ "$("${VIRSH[@]}" domstate "$vm")" != "shut off" ]; then
			"${VIRSH[@]}" destroy "$vm"
		fi
		"${VIRSH[@]}" undefine "$vm"
	else
		echo "VM $vm does not exist"
	fi
done

if NET_INFO=$("${VIRSH[@]}" net-info "$NET" 2> /dev/null); then
	if grep -Eq '^Active:\s+yes' <<< "$NET_INFO"; then
		"${VIRSH[@]}" net-destroy "$NET"
	fi
	# Only if someone made it persistent; build-mini-lab.sh creates it transient, as the course script
	if grep -Eq '^Persistent:\s+yes' <<< "$NET_INFO"; then
		"${VIRSH[@]}" net-undefine "$NET"
	fi
else
	echo "Network $NET does not exist"
fi

if [ "$DISKS" = yes ]; then
	rm -rf "$MAIN_DIR/kali" "$MAIN_DIR/ai"
	rm -f "$MAIN_DIR/network.xml"
	echo "Deleted $MAIN_DIR/kali, $MAIN_DIR/ai and $MAIN_DIR/network.xml"
fi

echo "Mini lab $N has been removed"