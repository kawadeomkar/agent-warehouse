# -*- mode: ruby -*-
# End-to-end test of the system play, playbooks/system.yml (layer 1), on a real
# Ubuntu VM (VirtualBox). Docker-based Molecule tests cover the roles and the
# play; this additionally exercises the docker service and a full cloud image.
# qemu-guest-agent stays stopped: VirtualBox gives the VM no guest-agent port.
#
#   just vagrant        # ~10 minutes on first run
#   vagrant ssh
#   just vagrant destroy
#
# No fleet's settings are read: role variables are passed directly. No
# credentials are needed: the play is the system layer alone, with no sign-in.
require "fileutils"
require "json"
SSH_PORT = 2222
INVENTORY = File.join(__dir__, ".vagrant", "system-inventory.json")
SSH_PUBLIC_KEY = ENV.fetch("SSH_PUBLIC_KEY") do
  path = File.expand_path("~/.ssh/id_ed25519.pub")
  # Vagrant injects its own key; this one only needs to be well-formed.
  File.exist?(path) ? File.read(path).strip : "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPlaceholderKeyForVagrantTestsOnly0000000 vagrant@test"
end

Vagrant.configure("2") do |config|
  config.vm.box = "bento/ubuntu-24.04"
  # A box version moves only when this line does, as every other download is
  # pinned. bento publishes no checksum for its boxes, so the version is all
  # that holds it: Vagrant verifies nothing past the download's TLS.
  config.vm.box_version = "202510.26.0"
  config.vm.hostname = "claude-dev"
  # The play reads its inventory back as the engine writes one, JSON, and holds
  # every connection variable in effect to it (its first task): Vagrant's own
  # inventory is INI, so the provisioner is given one of these, for a port that
  # stays the one it names.
  config.vm.network "forwarded_port", id: "ssh", guest: 22, host: SSH_PORT, host_ip: "127.0.0.1", auto_correct: false
  # Vagrant shares the project folder with the VM, read-write at /vagrant,
  # unless told not to - in a checkout that holds .vault_pass and the vault.
  # The VM runs an agent with sudo: it would read every secret, and could
  # change the files this machine runs next (tools/env-run, .git/hooks). The
  # Ansible provisioner runs here and needs no share.
  config.vm.synced_folder ".", "/vagrant", disabled: true
  config.vm.provider "virtualbox" do |vb|
    vb.memory = 4096
    vb.cpus = 2
  end

  config.vm.provision "ansible" do |ansible|
    ansible.compatibility_mode = "2.0"
    # The project's own, which just vagrant passes; run without it, the one
    # tools/env-run finds - never one merely first on PATH - with this
    # checkout's own collections. With no environment, a path that says what is
    # missing, so a provision fails on it rather than on another Ansible.
    ansible.playbook_command = ENV.fetch("ANSIBLE_PLAYBOOK") do
      bin = `tools/env-run --bin 2>/dev/null`.strip
      File.join(bin.empty? ? "/no-environment-for-agent-warehouse-run-just-install" : bin, "ansible-playbook")
    end
    ENV["ANSIBLE_COLLECTIONS_PATH"] ||= `tools/env-run --collections`.strip
    FileUtils.mkdir_p(File.dirname(INVENTORY))
    File.write(INVENTORY, JSON.generate("all" => { "hosts" => { "default" => {
      "ansible_host" => "127.0.0.1",
      "ansible_port" => SSH_PORT,
      "ansible_user" => "vagrant",
      "ansible_ssh_private_key_file" => File.join(__dir__, ".vagrant", "machines", "default", "virtualbox", "private_key"),
    } } }))
    ansible.inventory_path = INVENTORY
    ansible.limit = "default"
    ansible.playbook = "playbooks/system.yml"
    ansible.extra_vars = {
      # Vagrant's box has no cloud-init to wait for.
      configure_wait_for_cloud_init: false,
      common_manage_hostname: false,
      common_user_ssh_public_keys: [SSH_PUBLIC_KEY],
      # The real tailscaled is installed here, and a test never reaches
      # Tailscale: logs off from its first start, and nothing joins. Chosen
      # as the VPN, as the engine's wiring hands the role.
      tailscale_wanted: true,
      tailscale_upload_logs: false,
    }
  end
end
