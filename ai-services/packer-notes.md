# packer Notes

## Base Image (`suasploitable-ai-base.pkr.hcl`)

One VM disk will be shared by all student VMs. it contains no weaknesses and flags. each student VM is a small copy-on-write disk on top of it (built later)

### Contents

| Content | Version | Location |
|---|---|---|
| Debian | 12.15 | |
| Docker | 29.10.1 | |
| Ollama image | 0.1.33 (vulnerable), 0.17.1 (patched) | Docker |
| Open WebUI image | v0.6.34 (vulnerable), v0.6.41 (patched) | Docker |
| Qdrant image | v1.15.0 (patched) | Docker |
| Chat model TinyLlama | shared by both Ollama versions | `/opt/ai-services/models/ollama` |
| Embedding model all-MiniLM-L6-v2 | | `/opt/ai-services/cache/open-webui` |

### Requirements

Linux with KVM (`/dev/kvm` readable and writable for your user), QEMU, Packer 1.10 or newer, about 4.5 GB free RAM
and 50GB free disk. The build downloads about 10GB

### Build

From the project root:

    packer init packer/qemu-plugin.pkr.hcl        # installs the QEMU plugin
    mkdir -p output/base
    packer build packer/base.pkr.hcl 2>&1 | tee output/base-build.log

This can takes about 1 to 2 honurs (meausred: 1hr 4min). If `build-suasploitable-ai-base/` is left over from an earlier build, delete it first.

### Build steps

The scripts are in `scripts/programs/suasploitable/ai_services/bash/`.

1. Marker `/etc/ai-base-build` (the `base-images.sh` to `base-finish.sh` scripts do not run without it)
2. `install-docker.sh`, `base-environment.sh`: Docker and base packages
3. `base-images.sh`: pulls the images in `files/ai_services/images.json`, writes `images.lock`
4. `base-models.sh`: downloads and checks the models, writes `models.lock`
5. `base-record.sh`: checks that Docker does not listen on TCP, writes `base-manifest.json`
6. `base-finish.sh`: removes containers, volumes, Ollama's key pair and the apt cache, zeroes the free space,
   removes the marker
7. Download of `base-manifest.json` to the host

### Results

In `build-suasploitable-ai-base` and is never commited:

- `ai_base.qcow2`: the base disk (about 27GB)
- `base-manifest.json`: `built` (time in the VM, UTC), `debian_version`, `docker_version`,
  `docker_tcp` (always `false`; otherwise the build fails), `images_json`, `images`, `models`


## Offline check

After the images and models are in place, the build proves that the AI services work without internet access.

**How it works.** 
`base-offline-check.sh` blocks all container traffic to the VM's external interface and removes the rule again on exit. It then runs
`offline_check.py`, which:

- checks that Docker does not listen on TCP
- starts a temporary Compose stack (`--pull never`, ports on `127.0.0.1` only) for each of the four combinations:
  Ollama vulnerable/patched × Open WebUI vulnerable/patched, with the patched Qdrant
- for each stack, checks that the Open WebUI container cannot reach the internet, that Open WebUI starts, that an
  admin account can be created, that TinyLlama is listed and answers a chat, and that an uploaded document is
  embedded offline and stored in Qdrant and lastly
- removes the stack with its volumes afterwards

**Where the results are.** 
In the VM: `/opt/ai-services/offline_check.json`. `base-record.sh` copies it into
`base-manifest.json` as `offline_check`, so it ends up in `build-suasploitable-ai-base/base-manifest.json` on the host.
Each check records `ok`, `seconds` and a value or an error.

**When it fails.** 
The check script never fails the build itself, so the results always reach the host. The last
step of the template reads the downloaded manifest and fails the build if `offline_check.passed` is not `true`.
Then there is no base image.

## Student layer (`suasploitable-ai.pkr.hcl`)

Each student VM is a copy-on-write disk on top of the base image: a small qcow2 file whose backing file is
`build-suasploitable-ai-base/ai_base.qcow2`. It stores only what the student build changes.

**The base image must not be rebuilt, moved, changed or booted while student disks use it.** The disks refer to it
by its absolute path; any change to it breaks every student disk.

### Build

From the project root, after the base image:

    rm -rf build-suasploitable-ai
    packer build -on-error=ask suasploitable-ai.pkr.hcl 2>&1 | tee output/student-build.log

Measured: 2 min 47 s. Result: `build-suasploitable-ai/suasploitable_ai.qcow2`, 29.9 MiB (the base image: 26.5 GiB).

### Build steps

1. Marker `/etc/ai-student-build` (the student scripts do not run without it)
2. `student-egress.sh`: checks that the VM reaches the internet, installs and starts the internet block, checks it
3. Reboot, then `student-egress-verify.sh`: the block must be back by itself; then again after a Docker restart
4. `student-finish.sh`: removes the probe containers, the build files and the apt cache, removes the marker
   (no zero-fill: the disk only stores changes)
5. `scripts/autostart.sh` and `scripts/permissions.sh` from the course, as in the other suasploitable templates
   (`permissions.sh` last: it removes passwordless sudo)

### Internet block

`ai-egress.service` runs `/usr/local/sbin/ai-egress.sh` at every boot, after Docker and before the AI services. It
is restarted with Docker (`PartOf=docker.service`), because Docker rebuilds the chains the block hooks into.

| Traffic | Rule |
|---|---|
| Outgoing from the VM and from containers (Docker bridges) | Only to the ranges in `/etc/default/ai-egress` (default: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16) |
| DNS (port 53) | Blocked completely; the containers reach each other through Docker's internal name service |
| Outgoing IPv6 | Blocked except link-local and multicast |
| Incoming connections and replies | Not affected (Kali can reach the VM) |

To narrow the block to the lab subnet, change `AI_EGRESS_ALLOWED` in `/etc/default/ai-egress` and run
`systemctl restart ai-egress`.

The build checks the block with `egress_check.py`: before (the VM must reach the internet, otherwise the check
would mean nothing), after installing it, after a reboot and after a Docker restart; each time from the VM
(public addresses, DNS, the gateway must stay reachable) and from two probe containers (default bridge and a
user network). A failing check fails the build.

### Deviations from the course repository

- `change_password.sh` also updates `suasploitable-ai-base.pkr.hcl` and `suasploitable-ai.pkr.hcl`.
- `.gitignore`: `build-suasploitable-ai-base` and `build-suasploitable-ai`.

## Mini Lab

The student image is tested in a mini lab, the real lab's network and kali definition with only our VM. Scripts, checks and findings can be found here: `ai-services/lab/README.md`

### WorkAdventure 

The mini lab can also be reached the way students reach the real lab (through the SUASecLab's WorkAdventure). The
avatar sits down at a seat, Kali opens inside WorkAdventure, and from Kali the student attacks our VM. It is not
part of the build (nothing of it goes into the image).

SUASecLab's configuration for this is private and so we rebuilt it from their public repositories (commits, configuration
and steps (`ai-services/lab/workadventure/README.md`)). Their code is cloned outside the repository and not copied in here.

| Check | Result |
|---|---|
| Seat → Kali inside WorkAdventure | works |
| From Kali: `nmap -p 80,6333,11434 192.168.250.222` | 80 (Open WebUI) and 6333 (Qdrant) open, 11434 closed (Ollama is not published without INF-02) |
| Open WebUI in Kali's Firefox | loads |
| Restart button (noVNC → websockify → vm-control) | restarts the AI VM (`virsh destroy` + `start`, a hard power-off); noVNC reports an error although it works |
| Memory | containers 0.64 GiB (0.08 GiB of it SUASecLab's services); AI VM 2.5 GiB resident (4 GiB assigned) |