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