locals {
  network = jsondecode(file("${path.module}/../../config/network.json"))

  servers = {
    media = {
      vmid        = 101
      hostname    = "media"
      cores       = 2
      memory      = 4096
      swap        = 1024
      disk_size   = "32G"
      ip          = "${local.network.local_hosts.media}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }
    infra = {
      vmid        = 102
      hostname    = "infra"
      cores       = 2
      memory      = 4096
      swap        = 512
      disk_size   = "64G"
      ip          = "${local.network.local_hosts.infra}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }
    database = {
      vmid        = 103
      hostname    = "database"
      cores       = 2
      memory      = 4096
      swap        = 1024
      disk_size   = "32G"
      ip          = "${local.network.local_hosts.database}${local.network.cidr}"
      nameserver  = "1.1.1.1 8.8.8.8"
      mountpoints = []
    }
    minecraft = {
      vmid        = 105
      hostname    = "minecraft"
      cores       = 4
      memory      = 8192
      swap        = 2048
      disk_size   = "50G"
      ip          = "${local.network.local_hosts.minecraft}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }
    tools = {
      vmid       = 107
      hostname   = "tools"
      cores      = 2
      memory     = 8192
      swap       = 2048
      disk_size  = "50G"
      ip         = "${local.network.local_hosts.tools}${local.network.cidr}"
      nameserver = null
      mountpoints = [
        {
          key    = "mp0"
          slot   = 0
          volume = "/mnt/homeshare"
          mp     = "/mnt/homeshare"
          backup = false
        }
      ]
    }
    n8n = {
      vmid        = 106
      hostname    = "n8n"
      cores       = 2
      memory      = 2048
      swap        = 512
      disk_size   = "6G"
      ip          = "${local.network.local_hosts.n8n}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }
    tailscale = {
      vmid        = 108
      hostname    = "tailscale"
      cores       = 1
      memory      = 512
      swap        = 0
      disk_size   = "5G"
      ip          = "${local.network.local_hosts.tailscale}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }
    authelia = {
      vmid        = 109
      hostname    = "authelia"
      cores       = 1
      memory      = 512
      swap        = 512
      disk_size   = "2G"
      ip          = "${local.network.local_hosts.authelia}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }
    minecraft-be = {
      vmid        = 115
      hostname    = "minecraft-be"
      cores       = 1
      memory      = 1024
      swap        = 512
      disk_size   = "4G"
      ip          = "${local.network.local_hosts.minecraft-be}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }
    hermes = {
      vmid        = 111
      hostname    = "hermes"
      cores       = 4
      memory      = 8192
      swap        = 1024
      disk_size   = "60G"
      ip          = "${local.network.local_hosts.hermes}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }

    ai-tools = {
      vmid        = 112
      hostname    = "ai-tools"
      cores       = 4
      memory      = 8192
      swap        = 1024
      disk_size   = "40G"
      ip          = "${local.network.local_hosts.ai-tools}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }

    mailbot = {
      vmid        = 113
      hostname    = "mailbot"
      cores       = 4
      memory      = 6144
      swap        = 2048
      disk_size   = "20G"
      ip          = "${local.network.local_hosts.mailbot}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }

    # TCC box (Pamella): OpenVPN client to the university (dacom) network + SSH to `delta`,
    # CloudCLI (Claude Code/Codex web UI, cloudcli.local), File Browser (tcc-files.local),
    # latexmk watcher, ai-memory. BFL images in /srv/bfl (root-only).
    # Needs /dev/net/tun: add to /etc/pve/lxc/114.conf (not managed by the provider):
    #   lxc.cgroup2.devices.allow: c 10:200 rwm
    #   lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file
    tcc-idinha = {
      vmid        = 114
      hostname    = "tcc-idinha"
      cores       = 2
      memory      = 4096
      swap        = 1024
      disk_size   = "48G"
      ip          = "${local.network.local_hosts.tcc-idinha}${local.network.cidr}"
      nameserver  = null
      mountpoints = []
    }

  }
}

resource "proxmox_lxc" "servers" {
  for_each = local.servers

  vmid         = each.value.vmid
  hostname     = each.value.hostname
  target_node  = var.pve_node
  ostemplate   = var.lxc_ostemplate
  unprivileged = true
  nameserver   = each.value.nameserver != null ? each.value.nameserver : ""

  cores  = each.value.cores
  memory = each.value.memory
  swap   = each.value.swap > 0 ? each.value.swap : null

  rootfs {
    storage = var.vm_storage
    size    = each.value.disk_size
  }

  features {
    nesting = true
  }

  dynamic "mountpoint" {
    for_each = each.value.mountpoints
    content {
      key    = mountpoint.value.key
      slot   = mountpoint.value.slot
      volume = mountpoint.value.volume
      mp     = mountpoint.value.mp
      backup = mountpoint.value.backup
    }
  }

  network {
    name   = var.lxc_network_interface
    bridge = var.lxc_network_bridge
    ip     = each.value.ip
    gw     = local.network.gateway
  }

  onboot  = true
  startup = "order=1,up=30,down=30"

  ssh_public_keys = file(var.ssh_pub_key_path)
  password        = var.lxc_root_password

  lifecycle {
    ignore_changes = [
      ostemplate,
      password,
      ssh_public_keys,
      rootfs[0].storage,
      description,
      tags,
    ]
  }
}
