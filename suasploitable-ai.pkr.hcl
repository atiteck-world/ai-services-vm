# Student layer of the AI Services VM
# A copy-on-write disk on of the base image.
# The base image is read only. It must not be rebuilt, moved or booted while student disks use it.
#
# Usage: 
#   packer init qemu-plugin.pkr.hcl
#   packer build suasploitable-ai.pkr.hcl
# 
# Result
#   build-suasploitable-ai/suasploitable_ai.qcow2

variable "ssh_password" {
  type        = string
  default     = "TH3P455W0RD"
  description = "Password of the build user vagrant"
}

variable "base_image" {
  type        = string
  default     = "build-suasploitable-ai-base/ai_base.qcow2"
  description = "Base image built by suasploitable-ai-base.pkr.hcl, it is used as the backing file"
}

variable "bundle_dir" {
  type        = string
  description = "Bundle folder written by the renderer (output/students/<id>/bundle). for tests purposees ai-services/lab/fake-bundle/<name>"
  validation {
    condition     = fileexists("${var.bundle_dir}/docker-compose.yml")
    error_message = "The bundle_dir must be a bundle folder with docker-compose.yml, e.g. -var bundle_dir=ai-services/lab/fake-bundle/none."
  }
}

variable "output_directory" {
  type        = string
  default     = "build-suasploitable-ai"
  description = "Folder for the student disk"
}

source "qemu" "student" {
  # The base image is the starting disk
  iso_url          = abspath(var.base_image)
  iso_checksum     = "none"
  disk_image       = true
  use_backing_file = true

  output_directory = var.output_directory
  vm_name          = "suasploitable_ai.qcow2"
  format           = "qcow2"
  disk_size        = "40G"
  disk_interface   = "virtio"

  cpus        = 4
  memory      = 4096
  accelerator = "kvm"
  headless    = true

  # SSH into the build VM
  ssh_username     = "vagrant"
  ssh_password     = var.ssh_password
  ssh_timeout      = "15m"
  host_port_min    = 2000
  host_port_max    = 2010
  shutdown_command = "echo '${var.ssh_password}' | sudo -S /sbin/shutdown -hP now"

  vnc_bind_address = "127.0.0.1"

  qemuargs = [
    ["-netdev", "user,id=net0,hostfwd=tcp:127.0.0.1:{{ .SSHHostPort }}-:22"],
    ["-device", "virtio-net,netdev=net0"]
  ]

  # The disk already has an installed system: no boot command, no preseed
  boot_wait = "5s"
}

build {
  sources = ["source.qemu.student"]

  provisioner "shell" {
    execute_command = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    inline = [
      "echo 'AI Services VM student build - disposable build VM' > /etc/ai-student-build",
      "install -d -m 0700 -o vagrant /tmp/ai-student",
      "install -d -m 0700 -o vagrant /tmp/ai-student/bundle"
    ]
  }

  # download packages that install_script.sh may need before the internet block
  provisioner "shell" {
    execute_command  = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    environment_vars = ["DEBIAN_FRONTEND=noninteractive"]
    inline           = ["apt-get update", "apt-get install -y --download-only unattended-upgrades fail2ban"]
    timeout          = "15m"
  }

  # Files for the internet block
  provisioner "file" {
    sources = [
      "${path.root}/scripts/programs/suasploitable/ai_services/bash/ai-egress.sh",
      "${path.root}/files/ai_services/ai-egress.service",
      "${path.root}/scripts/programs/suasploitable/ai_services/python/egress_check.py"
    ]
    destination = "/tmp/ai-student/"
  }

  # Install the internet block and check it (VM and containers); a failing check fails the build
  provisioner "shell" {
    execute_command = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    script          = "${path.root}/scripts/programs/suasploitable/ai_services/bash/student-egress.sh"
    timeout         = "30m"
  }

  # The bundle from the renderer. It install it and start the ai services for the first time.
  provisioner "file" {
    source      = "${abspath(var.bundle_dir)}/"
    destination = "/tmp/ai-student/bundle"
  }

  provisioner "shell" {
    execute_command = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    script          = "${path.root}/scripts/programs/suasploitable/ai_services/bash/student-bundle.sh"
    timeout         = "30m"
  }
  
    # Plant the drawn weaknesses and flags (reads admin.json and data.json, then deletes them)
  provisioner "file" {
    source      = "${path.root}/scripts/programs/suasploitable/ai_services/python/student-plant.py"
    destination = "/tmp/ai-student/student-plant.py"
  }

  provisioner "shell" {
    execute_command = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    inline          = ["python3 /tmp/ai-student/student-plant.py /opt/ai-services"]
    timeout         = "30m"
  }

  provisioner "shell" {
    execute_command   = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    inline            = ["shutdown -r now"]
    expect_disconnect = true
  }

  # /tmp may be emptied at boot: create the folder and upload the check again
  provisioner "shell" {
    pause_before = "30s"
    inline       = ["install -d -m 0700 /tmp/ai-student"]
  }

  provisioner "file" {
    source      = "${path.root}/scripts/programs/suasploitable/ai_services/python/egress_check.py"
    destination = "/tmp/ai-student/egress_check.py"
  }

  # host weaknesses and joker, after the reboot so the sshd changes cannot lock packer out
  provisioner "shell" {
    execute_command  = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    environment_vars = ["DEBIAN_FRONTEND=noninteractive"]
    script           = "${path.root}/scripts/programs/suasploitable/ai_services/bash/student-host.sh"
    timeout          = "30m"
  }

  # The block after the reboot and after a Docker restart
  provisioner "shell" {
    execute_command = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    script          = "${path.root}/scripts/programs/suasploitable/ai_services/bash/student-egress-verify.sh"
    timeout         = "30m"
  }

  # the services after reboot and docker restart
  provisioner "shell" {
    execute_command  = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    environment_vars = ["MODE=verify"]
    script           = "${path.root}/scripts/programs/suasploitable/ai_services/bash/student-bundle.sh"
    timeout          = "20m"
  }

  # Cleanup, removes the marker
  provisioner "shell" {
    execute_command = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    script          = "${path.root}/scripts/programs/suasploitable/ai_services/bash/student-finish.sh"
  }

  # Course scripts, as in the other suasploitable templates. permissions.sh must be last: it removes
  # passwordless sudo
  provisioner "shell" {
    environment_vars = ["DEBIAN_FRONTEND=noninteractive"]
    execute_command  = "echo '${var.ssh_password}' | sudo -S env {{ .Vars }} {{ .Path }}"
    scripts = [
      "${path.root}/scripts/autostart.sh",
      "${path.root}/scripts/permissions.sh"
    ]
  }
}