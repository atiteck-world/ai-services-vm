# lab/

Lab operation for the AI Services VM. So far the **mini lab**

## Mini lab

The mini lab is the real lab's setup in code, with only two machines: **Kali** (the student's machine, reached
over VNC) and **our AI VM** (reached from Kali over the lab network). It copies the course script
`build-individual-hacking-machines.sh` wherever possible, so that a problem that would appear in the real lab
appears here first.

| | Real lab (`build-individual-hacking-machines.sh`) | Mini lab |
|---|---|---|
| Network | `hacking<N>`, `192.168.2<N>.0/24`, DHCP `.128–.254`, no route out | the same XML, copied unchanged |
| Kali | `kali<N>`, 4 GiB, 2 vCPUs, VNC on `0.0.0.0:<port>` with password, read-only share | the same XML, except VNC listens on `127.0.0.1` |
| Targets | basic, cloud, cms, devbox | only `suasploitable<N>-ai` |
| Target disks | copy-on-write disk on the built image | disk → student layer → base image |
| `virsh` | `sudo virsh` | `virsh -c qemu:///system` (same libvirt, user in the `libvirt` group) |

The AI VM is the course's `cms` definition with these changes: name `suasploitable<N>-ai`, UUID
`d59e6e2b-86ed-42b5-9556-7614286273<N>`, MAC `52:54:00:a1:1e:<N>`, 4 GiB and 2 vCPUs (the services need it),
VNC like `basic` (automatic port, host only, no password; not for students).

### Requirements

- Linux with KVM, libvirt, QEMU, Packer, `qemu-img`, `virsh`, `python3`, `getfacl`; the user in the `libvirt` group
- About 9 GiB free memory (Kali 4 GiB, AI VM 4 GiB) and about 40 GB free disk (Kali build 19.5 GB plus its copy)
- The base image `build-suasploitable-ai-base/ai_base.qcow2` and the lab CA (`(cd files/ca && ./ca.sh)`, once)
- A VNC viewer, for example `remote-viewer` (package `virt-viewer`)
- QEMU runs as `libvirt-qemu` and must be able to enter every folder above the disks and the share. If the
  home folder is `750`, allow entering (not listing): `setfacl -m u:libvirt-qemu:x $HOME`. The build script
  checks this and prints the command.

### Usage

Run from the repository root.

```bash
mkdir -p ~/mini-lab/share
ai-services/lab/build-mini-lab.sh ~/mini-lab 50 5950 <VNC password> ~/mini-lab/share 2>&1 | tee output/mini-lab.log
remote-viewer vnc://127.0.0.1:5950
ai-services/lab/reset-mini-lab.sh ~/mini-lab 50
ai-services/lab/destroy-mini-lab.sh ~/mini-lab 50 [--disks]
```

| Script | Parameters | What it does |
|---|---|---|
| `build-mini-lab.sh` | main dir, running number (`00`–`55`), VNC port of Kali, VNC password (1–8 characters), shared dir | Builds Kali if missing, copies it, builds the AI student layer into `<main dir>/ai` (`packer build -var`, the template is not rewritten), creates the network and both VMs, starts them, waits for both addresses. Stops before changing anything if the network, a VM or a VM folder exists already. |
| `reset-mini-lab.sh` | main dir, running number | Stops the AI VM, replaces its disk with a new one on the student layer, starts it. Everything changed in the VM is gone; Kali keeps running. |
| `destroy-mini-lab.sh` | main dir, running number, `--disks` | Removes both VMs and the network; missing pieces are no error. With `--disks` also `<main dir>/kali`, `<main dir>/ai` and `network.xml`; never `build-kali/` or the base image. Needed before the next build. |

Logins: Kali logs in automatically as `laboratory` after the VNC password (course setting, `files/lightdm.conf`);
`sudo` in Kali and SSH to the AI VM (`vagrant`) use the build password (`TH3P455W0RD` unless changed with
`change_password.sh`).

### Checks

Run on 5 December 2026 with running number 50 (AI VM without services).

| # | Check | How | Result |
|---|---|---|---|
| 1 | Both VMs run and have addresses | `virsh list`, `virsh net-dhcp-leases hacking50` | passed: AI VM `192.168.250.222` (hostname `ai-services`), Kali `192.168.250.178` |
| 2 | VNC to Kali | `remote-viewer vnc://127.0.0.1:5950` | passed: password asked, then the desktop with automatic login |
| 3 | Kali reaches the AI VM by address | `ping`, `nmap -sV` | passed: 22/tcp open (OpenSSH 9.2p1 Debian 2+deb12u10); also 111/tcp (rpcbind), see findings |
| 4 | Kali reaches the AI VM by name | `getent hosts ai-services.hacking50`, `ping` | passed: resolved by the lab network's DNS, reverse name too |
| 5 | Kali trusts the lab CA | `ls /usr/local/share/ca-certificates/`, `trust list` | passed: `suasploitable_ca.crt`, "SUASploitable CA Root", anchor |
| 6 | The AI VM is offline | `curl -m 5 https://1.1.1.1`, `getent hosts example.org`, `systemctl is-active ai-egress docker` | passed: no connection, no DNS, both services active. The lab network gives no default route, so the internet block itself was not reached here; it is tested in the student build (`[egress]` checks) |
| 7 | The AI VM reaches the lab | `ping` gateway and Kali | passed |
| 8 | Reset | file in `/root` before, `reset-mini-lab.sh`, look again | passed: file gone, same address, `ai-egress` active, same SSH host key |
| 9 | Resources | `virsh dommemstat`, `free -m` | AI VM: 404 MiB used in the guest, 0.84 GiB on the host; Kali: 1.8 GiB on the host; the host kept 8.3 GiB available (14.4 GiB total) |
| 10 | Clean up | `destroy-mini-lab.sh`, `virsh list --all`, `virsh net-list --all` | passed (after fix 2 below) |

Times: Kali build 19 min 52 s (after a separate ISO download), AI student layer 2 min 28 s, AI VM disk chain:
VM disk 13 MB → student layer 31 MB → base image 26.5 GiB.

### Findings

| # | Finding | Cause | What we did |
|---|---|---|---|
| 1 | Kali build fails: "Download failed context deadline exceeded" after 30 min | Kali 2025.2 is only on `old.kali.org` (very slow); Packer stops a download after 30 min | Download the ISO with `wget -c`, check the sha256, build once with a temporary `file://` `iso_url`, `git restore kali.pkr.hcl` |
| 2 | `destroy-mini-lab.sh` left the network | `virsh … \| grep -q` with `set -o pipefail`: `grep -q` stops reading, `virsh` gets a broken pipe, the condition is false | Read the `virsh` output first, then `grep`; the same fix in four places of `build-mini-lab.sh` |
| 3 | `ai_base.qcow2` and the student layer belong to `libvirt-qemu:kvm` after the first start | libvirt takes ownership of disk images and does not give back read-only backing files | None needed: the files are read-only anyway, and the folder still belongs to the user. To get them back: `sudo chown` |
| 4 | Port 111 (rpcbind) open on the AI VM | The course preseed installs `nfs-common` | Open; decide in 3c (probably disable in our layer, so students do not chase a non-weakness) |
| 5 | DNS does not work on the AI VM, also not for lab names | The internet block allows no DNS (intended) | None; matters in 3c only if a service needs names |
| 6 | All AI VMs share one SSH host key | The key is created in the base image | Noted; possible improvement: new key at first boot |
| 7 | "Last login … from 10.0.2.2" from the base build | Login history is kept in the image | Noted; possible cleanup in `student-finish.sh` |
| 8 | `sudo` on the AI VM asks for a password | The course's `scripts/permissions.sh` at the end of the build | Correct for students; use `ssh -t` when running `sudo` over SSH |
| 9 | Kali packages differ between builds | The course provisioning upgrades from `kali-rolling` during the build | Not ours to fix; noted in the reproduction steps |

### What is not tested yet

The AI services, the weaknesses and the flags; HTTPS with the lab certificate; memory with the services running.