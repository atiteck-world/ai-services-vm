#!/bin/bash
# Mini lab: the setup of build-individual-hacking-machines.sh with only two machines,
# Kali (reached over VNC) and the AI services VM (reached from Kali over the lab network).
#
# Copied unchanged from the course script: the network XML, the Kali vm.xml, the disk handling.
# Differences (see README.md): VNC of Kali listens on 127.0.0.1, the AI VM is new.
#
# Usage: ai-services/lab/build-mini-lab.sh <main dir> <running number> <VNC port kali> <VNC password> <shared dir kali>
# Remove: ai-services/lab/destroy-mini-lab.sh <main dir> <running number> [--disks]

set -euo pipefail

if [ $# -lt 5 ]; then
	cat << EOF
Parameters:
1. Main directory
2. Running number (two digits, 00-55)
3. VNC port (kali)
4. VNC password (1-8 characters: letters, digits, . _ -)
5. Shared directory (kali)
6. Bundle directory (defualt: ai-services/lab/fake-bundle/none)
A real bundle (output/bundles/<id>) also uses output/vms/<id> for its flags and password.
EOF
	exit 0
fi

die() { echo "ERROR: $*" >&2; exit 1; }

N=$2
VNC_KALI=$3
VNC_PASS=$4

# Check the parameters before anything is changed
if ! [[ $N =~ ^[0-9]{2}$ ]] || (( 10#$N > 55 )); then
	die "running number must be two digits from 00 to 55: '$N'"
fi
if ! [[ $VNC_KALI =~ ^[0-9]+$ ]] || (( VNC_KALI < 5900 || VNC_KALI > 65535 )); then
	die "VNC port must be a number from 5900 to 65535: '$VNC_KALI'"
fi
[[ $VNC_PASS =~ ^[A-Za-z0-9._-]{1,8}$ ]] || die "VNC password must be 1-8 characters (VNC uses only 8): letters, digits, . _ -"
[ -d "$5" ] || die "shared directory does not exist: '$5'"

MAIN_DIR=$(realpath -m "$1")
SHARE_DIR=$(realpath "$5")
for p in "$MAIN_DIR" "$SHARE_DIR"; do
	# The paths go into XML files
	[[ $p =~ ^[A-Za-z0-9/._-]+$ ]] || die "path may only contain letters, digits, / . _ -: '$p'"
done

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
BUNDLE_DIR=$(realpath -m "${6:-$REPO/ai-services/lab/fake-bundle/none}")
[ -f "$BUNDLE_DIR/docker-compose.yml" ] || die "not a bundle folder (no docker-compose.yml): $BUNDLE_DIR"
cd "$REPO"

VIRSH=(virsh -c qemu:///system)
NET=hacking${N}
KALI_NAME=kali${N}
AI_NAME=suasploitable${N}-ai
KALI_DIR=$MAIN_DIR/kali
AI_DIR=$MAIN_DIR/ai
BASE_IMAGE=$REPO/build-suasploitable-ai-base/ai_base.qcow2
KALI_MAC=52:54:00:f8:1d:${N}
AI_MAC=52:54:00:a1:1e:${N}

# Never overwrite a running lab
for cmd in packer qemu-img virsh python3; do
	command -v "$cmd" > /dev/null || die "$cmd is not installed"
done
[ -f "$BASE_IMAGE" ] || die "base image missing: $BASE_IMAGE (packer build suasploitable-ai-base.pkr.hcl)"
"${VIRSH[@]}" net-info "$NET" &> /dev/null && die "network $NET exists already (destroy-mini-lab.sh $MAIN_DIR $N)"
for vm in "$KALI_NAME" "$AI_NAME"; do
	"${VIRSH[@]}" dominfo "$vm" &> /dev/null && die "VM $vm exists already (destroy-mini-lab.sh $MAIN_DIR $N)"
done
for d in "$KALI_DIR" "$AI_DIR"; do
	[ -e "$d" ] && die "$d exists already (destroy-mini-lab.sh $MAIN_DIR $N --disks)"
done
ip -4 -o addr | grep " 192\.168\.2${N}\." && die "the host already has an address in 192.168.2${N}.0/24"
ip link show "virbr${N}" &> /dev/null && die "bridge virbr${N} exists already"
ss -Hltn "sport = :$VNC_KALI" | grep . && die "port $VNC_KALI is already in use"

# QEMU runs as libvirt-qemu and must be able to enter every folder above the disks and the share
blocked_dir() {
	local d=$1
	while [ "$d" != / ]; do
		d=$(dirname "$d")
		[ -d "$d" ] || continue # created later by this script
		if (( (0$(stat -c %a "$d") & 1) == 0 )) &&
			! getfacl -cp "$d" 2> /dev/null | grep '^user:libvirt-qemu:..x'; then
			echo "$d"
			return 0
		fi
	done
	return 1
}
for p in "$MAIN_DIR/kali" "$BASE_IMAGE" "$SHARE_DIR/x"; do
	if d=$(blocked_dir "$p"); then
		die "libvirt-qemu cannot enter $d. Allow entering (not listing) with: setfacl -m u:libvirt-qemu:x $d"
	fi
done

trap 'echo "ERROR: stopped at line $LINENO. Clean up with: ai-services/lab/destroy-mini-lab.sh $MAIN_DIR $N --disks" >&2' ERR

mkdir -p "$MAIN_DIR"

# Build kali if not existant (same as the course script)
if [ ! -f build-kali/kali_base.qcow2 ]; then
	echo "Building Kali VM"
	packer build kali.pkr.hcl
fi
echo "Copying Kali VM"
mkdir -p "$KALI_DIR"
cp build-kali/* "$KALI_DIR" -r

FAKE=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("fake", False))' "$BUNDLE_DIR/bundle.json")
VM_ARG=()
VM_DIR=""
if [ "$FAKE" != "True" ]; then
	ID=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["identifier"])' "$BUNDLE_DIR/bundle.json")
	VM_DIR=$REPO/output/vms/$ID
	[ -f "$VM_DIR/manifest.json" ] || die "real bundle $ID needs $VM_DIR/manifest.json (generate the VM first)"
fi
# Build the AI student layer into the mini lab folder.
# -var instead of sed, so the template is not rewritten. Packer creates the folder itself.
echo "Building AI VM"
[ -n "$VM_DIR" ] && VM_ARG=(-var "vm_dir=$VM_DIR")
packer build -var "output_directory=$AI_DIR" -var "base_image=$BASE_IMAGE" -var "bundle_dir=$BUNDLE_DIR" "${VM_ARG[@]}" suasploitable-ai.pkr.hcl

# The student layer must point at the base image by its absolute path
backing=$(qemu-img info --output=json "$AI_DIR/suasploitable_ai.qcow2" |
	python3 -c 'import json, sys; print(json.load(sys.stdin).get("backing-filename", ""))')
if [ "$backing" != "$BASE_IMAGE" ]; then
	echo "Backing file was '$backing', setting it to $BASE_IMAGE"
	qemu-img rebase -u -F qcow2 -b "$BASE_IMAGE" "$AI_DIR/suasploitable_ai.qcow2"
fi

echo "Built machines"

# Create network (unchanged from the course script)
cat > "$MAIN_DIR/network.xml" << EOF
<network>
  <name>hacking${N}</name>
  <uuid>eec6f237-d105-4833-a72b-7ae82bf180${N}</uuid>
  <bridge name="virbr${N}" stp="on" delay="0"/>
  <mac address="52:54:00:9c:b3:${N}"/>
  <domain name="hacking${N}"/>
  <ip address="192.168.2${N}.1" netmask="255.255.255.0">
    <dhcp>
      <range start="192.168.2${N}.128" end="192.168.2${N}.254"/>
    </dhcp>
  </ip>
</network>
EOF

"${VIRSH[@]}" net-create "$MAIN_DIR/network.xml"
echo "Created network"

# Create disk images. Chain of the AI VM: disk -> student layer -> base image
(cd "$KALI_DIR" && qemu-img create -f qcow2 -F qcow2 -b kali_base.qcow2 kali_base.disk.qcow2)
(cd "$AI_DIR" && qemu-img create -f qcow2 -F qcow2 -b suasploitable_ai.qcow2 suasploitable_ai.disk.qcow2)
qemu-img info --backing-chain "$AI_DIR/suasploitable_ai.disk.qcow2" | grep -E '^(image|backing file):'

# Create AI machine: the cms block of the course script with
# name, UUID, MAC, disk, 4 GiB and 2 vCPUs; VNC like basic (automatic port, host only, no password)
cat > "$AI_DIR/vm.xml" << EOF
<domain type="kvm">
  <name>suasploitable${N}-ai</name>
  <uuid>d59e6e2b-86ed-42b5-9556-7614286273${N}</uuid>
  <memory unit="KiB">4194304</memory>
  <currentMemory unit="KiB">4194304</currentMemory>
  <vcpu placement="static">2</vcpu>
  <os>
    <type arch="x86_64" machine="pc-q35-9.1">hvm</type>
    <boot dev="hd"/>
    <bootmenu enable="no"/>
  </os>
  <features>
    <acpi/>
    <apic/>
    <pae/>
  </features>
  <cpu mode="host-passthrough" check="none" migratable="on"/>
  <clock offset="utc"/>
  <on_poweroff>destroy</on_poweroff>
  <on_reboot>restart</on_reboot>
  <on_crash>destroy</on_crash>
  <devices>
    <emulator>/usr/bin/qemu-system-x86_64</emulator>
    <disk type="file" device="disk">
      <driver name="qemu" type="qcow2"/>
      <source file="$AI_DIR/suasploitable_ai.disk.qcow2"/>
      <target dev="vda" bus="virtio"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x05" function="0x0"/>
    </disk>
    <controller type="pci" index="0" model="pcie-root"/>
    <controller type="pci" index="1" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="1" port="0x10"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x0" multifunction="on"/>
    </controller>
    <controller type="pci" index="2" model="pcie-to-pci-bridge">
      <model name="pcie-pci-bridge"/>
      <address type="pci" domain="0x0000" bus="0x01" slot="0x00" function="0x0"/>
    </controller>
    <controller type="pci" index="3" model="pci-bridge">
      <model name="pci-bridge"/>
      <target chassisNr="3"/>
      <address type="pci" domain="0x0000" bus="0x02" slot="0x01" function="0x0"/>
    </controller>
    <controller type="pci" index="4" model="pci-bridge">
      <model name="pci-bridge"/>
      <target chassisNr="4"/>
      <address type="pci" domain="0x0000" bus="0x02" slot="0x02" function="0x0"/>
    </controller>
    <controller type="pci" index="5" model="pci-bridge">
      <model name="pci-bridge"/>
      <target chassisNr="5"/>
      <address type="pci" domain="0x0000" bus="0x02" slot="0x03" function="0x0"/>
    </controller>
    <controller type="pci" index="6" model="pci-bridge">
      <model name="pci-bridge"/>
      <target chassisNr="6"/>
      <address type="pci" domain="0x0000" bus="0x02" slot="0x04" function="0x0"/>
    </controller>
    <controller type="pci" index="7" model="pci-bridge">
      <model name="pci-bridge"/>
      <target chassisNr="7"/>
      <address type="pci" domain="0x0000" bus="0x02" slot="0x05" function="0x0"/>
    </controller>
    <controller type="pci" index="8" model="pci-bridge">
      <model name="pci-bridge"/>
      <target chassisNr="8"/>
      <address type="pci" domain="0x0000" bus="0x02" slot="0x06" function="0x0"/>
    </controller>
    <controller type="pci" index="9" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="9" port="0x11"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x1"/>
    </controller>
    <controller type="pci" index="10" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="10" port="0x12"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x2"/>
    </controller>
    <controller type="usb" index="0" model="qemu-xhci" ports="15">
      <address type="pci" domain="0x0000" bus="0x09" slot="0x00" function="0x0"/>
    </controller>
    <controller type="sata" index="0">
      <address type="pci" domain="0x0000" bus="0x00" slot="0x1f" function="0x2"/>
    </controller>
    <interface type="network">
      <mac address="${AI_MAC}"/>
      <source network="hacking${N}"/>
      <model type="virtio"/>
      <driver iommu="off"/>
      <link state="up"/>
      <alias name="ua-net-0"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x04" function="0x0"/>
    </interface>
    <serial type="pty">
      <target type="isa-serial" port="0">
        <model name="isa-serial"/>
      </target>
    </serial>
    <console type="pty">
      <target type="serial" port="0"/>
    </console>
    <input type="mouse" bus="ps2"/>
    <input type="keyboard" bus="ps2"/>
    <graphics type="vnc" port="-1" autoport="yes">
      <listen type="address"/>
    </graphics>
    <video>
      <model type="cirrus" vram="16384" heads="1" primary="yes"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x01" function="0x0"/>
    </video>
    <memballoon model="virtio">
      <address type="pci" domain="0x0000" bus="0x00" slot="0x03" function="0x0"/>
    </memballoon>
  </devices>
</domain>
EOF

# Create Kali machine (unchanged from the course script, except VNC listens on 127.0.0.1)
cat > "$KALI_DIR/vm.xml" << EOF
<domain type="kvm">
  <name>kali${N}</name>
  <uuid>54f8f013-67ea-4ebe-92bc-764e79428d${N}</uuid>
  <metadata>
    <libosinfo:libosinfo xmlns:libosinfo="http://libosinfo.org/xmlns/libvirt/domain/1.0">
      <libosinfo:os id="http://libosinfo.org/linux/2020"/>
    </libosinfo:libosinfo>
  </metadata>
  <memory unit="KiB">4194304</memory>
  <currentMemory unit="KiB">4194304</currentMemory>
  <vcpu placement="static">2</vcpu>
  <os>
    <type arch="x86_64" machine="pc-q35-9.1">hvm</type>
    <boot dev="hd"/>
  </os>
  <features>
    <acpi/>
    <apic/>
  </features>
  <cpu mode="host-passthrough" check="none" migratable="on"/>
  <clock offset="utc">
    <timer name="rtc" tickpolicy="catchup"/>
    <timer name="pit" tickpolicy="delay"/>
  </clock>
  <on_poweroff>destroy</on_poweroff>
  <on_reboot>restart</on_reboot>
  <on_crash>destroy</on_crash>
  <pm>
    <suspend-to-mem enabled="no"/>
    <suspend-to-disk enabled="no"/>
  </pm>
  <devices>
    <emulator>/usr/bin/qemu-system-x86_64</emulator>
    <disk type="file" device="cdrom">
      <driver name="qemu" type="raw"/>
      <target dev="sda" bus="sata"/>
      <readonly/>
      <address type="drive" controller="0" bus="0" target="0" unit="0"/>
    </disk>
    <disk type="file" device="disk">
      <driver name="qemu" type="qcow2"/>
      <source file="$KALI_DIR/kali_base.disk.qcow2"/>
      <target dev="sdb" bus="sata"/>
      <address type="drive" controller="0" bus="0" target="0" unit="1"/>
    </disk>
    <controller type="usb" index="0" model="qemu-xhci" ports="15">
      <address type="pci" domain="0x0000" bus="0x02" slot="0x00" function="0x0"/>
    </controller>
    <controller type="pci" index="0" model="pcie-root"/>
    <controller type="pci" index="1" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="1" port="0x10"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x0" multifunction="on"/>
    </controller>
    <controller type="pci" index="2" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="2" port="0x11"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x1"/>
    </controller>
    <controller type="pci" index="3" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="3" port="0x12"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x2"/>
    </controller>
    <controller type="pci" index="4" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="4" port="0x13"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x3"/>
    </controller>
    <controller type="pci" index="5" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="5" port="0x14"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x4"/>
    </controller>
    <controller type="pci" index="6" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="6" port="0x15"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x5"/>
    </controller>
    <controller type="pci" index="7" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="7" port="0x16"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x6"/>
    </controller>
    <controller type="pci" index="8" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="8" port="0x17"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x02" function="0x7"/>
    </controller>
    <controller type="pci" index="9" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="9" port="0x18"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x03" function="0x0" multifunction="on"/>
    </controller>
    <controller type="pci" index="10" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="10" port="0x19"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x03" function="0x1"/>
    </controller>
    <controller type="pci" index="11" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="11" port="0x1a"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x03" function="0x2"/>
    </controller>
    <controller type="pci" index="12" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="12" port="0x1b"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x03" function="0x3"/>
    </controller>
    <controller type="pci" index="13" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="13" port="0x1c"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x03" function="0x4"/>
    </controller>
    <controller type="pci" index="14" model="pcie-root-port">
      <model name="pcie-root-port"/>
      <target chassis="14" port="0x1d"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x03" function="0x5"/>
    </controller>
    <controller type="scsi" index="0" model="virtio-scsi">
      <address type="pci" domain="0x0000" bus="0x03" slot="0x00" function="0x0"/>
    </controller>
    <controller type="sata" index="0">
      <address type="pci" domain="0x0000" bus="0x00" slot="0x1f" function="0x2"/>
    </controller>
    <controller type="virtio-serial" index="0">
      <address type="pci" domain="0x0000" bus="0x04" slot="0x00" function="0x0"/>
    </controller>
    <filesystem type="mount" accessmode="passthrough">
      <source dir="${SHARE_DIR}"/>
      <target dir="share"/>
      <readonly/>
      <address type="pci" domain="0x0000" bus="0x07" slot="0x00" function="0x0"/>
    </filesystem>
    <interface type="network">
      <mac address="${KALI_MAC}"/>
      <source network="hacking${N}"/>
      <model type="virtio"/>
      <address type="pci" domain="0x0000" bus="0x01" slot="0x00" function="0x0"/>
    </interface>
    <serial type="pty">
      <target type="isa-serial" port="0">
        <model name="isa-serial"/>
      </target>
    </serial>
    <console type="pty">
      <target type="serial" port="0"/>
    </console>
    <channel type="unix">
      <target type="virtio" name="org.qemu.guest_agent.0"/>
      <address type="virtio-serial" controller="0" bus="0" port="1"/>
    </channel>
    <input type="tablet" bus="usb">
      <address type="usb" bus="0" port="1"/>
    </input>
    <input type="mouse" bus="ps2"/>
    <input type="keyboard" bus="ps2"/>
    <graphics type="vnc" port="${VNC_KALI}" autoport="no" listen="127.0.0.1" passwd="${VNC_PASS}">
      <listen type="address" address="127.0.0.1"/>
    </graphics>
    <video>
      <model type="virtio" heads="1" primary="yes"/>
      <address type="pci" domain="0x0000" bus="0x00" slot="0x01" function="0x0"/>
    </video>
    <memballoon model="virtio">
      <address type="pci" domain="0x0000" bus="0x05" slot="0x00" function="0x0"/>
    </memballoon>
    <rng model="virtio">
      <backend model="random">/dev/urandom</backend>
      <address type="pci" domain="0x0000" bus="0x06" slot="0x00" function="0x0"/>
    </rng>
  </devices>
</domain>
EOF
# The XML holds the VNC password
chmod 600 "$KALI_DIR/vm.xml"

# Start vms (target first, then kali, as the course script)
"${VIRSH[@]}" define "$AI_DIR/vm.xml"
"${VIRSH[@]}" start "$AI_NAME"
"${VIRSH[@]}" define "$KALI_DIR/vm.xml"
"${VIRSH[@]}" start "$KALI_NAME"
echo "Started VMs"

# Wait up to 3 minutes for both DHCP leases
lease() {
		"${VIRSH[@]}" net-dhcp-leases "$NET" --mac "$1" | awk -v m="$1" '$3 == m && !ip { split($5, a, "/"); ip = a[1] } END { print ip }'
}
AI_IP=""
KALI_IP=""
for _ in $(seq 36); do
	[ -z "$AI_IP" ] && AI_IP=$(lease "$AI_MAC")
	[ -z "$KALI_IP" ] && KALI_IP=$(lease "$KALI_MAC")
	[ -n "$AI_IP" ] && [ -n "$KALI_IP" ] && break
	sleep 5
done
trap - ERR

cat << EOF

Mini lab $N
  network : $NET (192.168.2${N}.0/24)
  AI VM   : $AI_NAME  ${AI_IP:-NO ADDRESS}
  bundle  : $BUNDLE_DIR
  vm dir  : ${VM_DIR:-none (fake bundle)}
  Kali    : $KALI_NAME  ${KALI_IP:-NO ADDRESS}
  VNC     : remote-viewer vnc://127.0.0.1:$VNC_KALI
  remove  : ai-services/lab/destroy-mini-lab.sh $MAIN_DIR $N --disks
EOF

if [ -z "$AI_IP" ] || [ -z "$KALI_IP" ]; then
	cat >&2 << EOF

WARNING: no DHCP lease after 3 minutes. The VMs are left running to look at:
  virsh -c qemu:///system vncdisplay <name>   (the AI VM's screen, on this host only)
  virsh -c qemu:///system domifaddr <name> --source arp
Write it into the findings table.
EOF
	exit 1
fi