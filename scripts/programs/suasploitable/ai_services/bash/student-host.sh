#!/bin/bash
# Host weaknesses and joker, same as cms.sh does it on the course VMs.
# It runs after the reboot: the sshd changes only apply at the next boot, so packer can still log in.
set -euo pipefail

MARKER=/etc/ai-student-build
HOST=/opt/ai-services/host
SCRIPT=$HOST/install_script.sh

die() { echo "ERROR: $*" >&2; exit 1; }

[ -f "$MARKER" ] || die "$MARKER not found, only run this in the student build VM"
for f in install_script.sh joker.sh; do
    [ -f "$HOST/$f" ] || die "$HOST/$f missing"
done

install -m 0777 "$HOST/joker.sh" /opt/joker.sh
(crontab -l 2>/dev/null | grep -v /opt/joker.sh || true; echo "0 6 * * * sudo /opt/joker.sh") | crontab -

# apt-get update and the docker download fail behind the block, that's fine.
# docker is in the base image and the other packages are in the apt cache.
export DEBIAN_FRONTEND=noninteractive
set +e
bash "$SCRIPT"
echo "[host] install_script.sh exit code $?"
set -
systemctl daemon-reload

sshd -t || die "sshd_config broken after install_script.sh"

users=$(grep -oP '^useradd .* \K\S+$' "$SCRIPT" || true)
for u in $users; do
    id "$u" > /dev/null 2>&1 || die "user $u missing"
done
echo "[host] $(echo $users | wc -w) users"

for p in unattended-upgrades fail2ban; do
    if grep -Eq "^apt-get install -y $p\s*$" "$SCRIPT"; then
        dpkg -s "$p" > /dev/null 2>&1 || die "$p not installed"
        echo "[host] $p installed"
    fi
done

if grep -q 'tcp://0.0.0.0:2375' "$SCRIPT"; then
    python3 -c 'import json; json.load(open("/etc/docker/daemon.json"))' || die "daemon.json is not valid json"
    echo "[host] docker tcp socket on after the docker restart"
fi

grep -Eq 'USERNAME|PASSWORD|FLAG' /opt/joker.sh && echo "WARNING: joker.sh still has placeholders"

# install_script.sh has all passwords and flags in it
rm -rf "$HOST"