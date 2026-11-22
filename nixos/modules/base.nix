# The base shared by every machine, with a screen or not (workstation, WSL...) : nix itself, locale, the ssh agent,
# docker, direnv and the command line tools.
# The parts needing real hardware or a desktop (boot, desktop, network, GUI apps) are in workstation.nix.
{ config, lib, pkgs, myConf, ... }:

{
  # ------------------------------ NIX ------------------------------
  nixpkgs.config.allowUnfree = true; # unfree licences, like vscode
  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  # keep the / partition from filling up
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d"; # keep 2 weeks of generations to rollback
  };
  services.journald.extraConfig = "SystemMaxUse=200M"; # the journal can't grow forever
  nix.settings.auto-optimise-store = true; # hard link identical files in the store
  # https://github.com/Mic92/nix-ld : run the binaries not built for nixos (vscode servers, pip wheels...)
  programs.nix-ld.enable = true;
  # /bin/bash for the scripts using #!/bin/bash (nixos only provides /bin/sh)
  systemd.tmpfiles.rules = [ "L+ /bin/bash - - - - /run/current-system/sw/bin/bash" ];

  # ------------------------------ LOCALE ------------------------------
  time.timeZone = "Europe/Paris";
  i18n.defaultLocale = "en_US.UTF-8"; # polybar needs en_US
  console.keyMap = "fr";

  # ------------------------------ SSH ------------------------------
  # the ssh agent (ssh to the other machines : github, servers...), the ssh server is in services.nix
  programs.ssh.startAgent = true;

  # ------------------------------ DEV TOOLS ------------------------------
  virtualisation.docker.enable = true;
  # stop the containers with the daemon (default true : they are left running for a docker upgrade, then killed
  # at the end of the shutdown, slow and unclean for postgres, "Exited (255)")
  virtualisation.docker.liveRestore = false;
  # weekly : unused images (not only the dangling ones) and build cache, like the nix garbage collection
  virtualisation.docker.autoPrune = {
    enable = true;
    dates = "weekly";
    flags = [ "--all" ];
  };
  # direnv and .envrc (https://github.com/nix-community/nix-direnv), also adds the direnv hook to bash
  programs.direnv.enable = true;

  # ------------------------------ COMMAND LINE TOOLS ------------------------------
  # (the GUI apps are in packages.nix ; the per-project tools, like LaTeX or a compiler version, go in a flake dev
  # shell of the project)
  users.users.${myConf.USER_NAME}.packages = with pkgs; [
    gdu # disk usage explorer (click on the waybar disk)
    unzip
    tree
    lshw # hardware info
    iotop # the processes with a high io usage
  ];

  environment.systemPackages = with pkgs; [
    vim # always there to fix a config
    git
    git-lfs
    wget
    htop
    fastfetch
    lsof # the open files
    usbutils # lsusb
    openssl

    # dev (the rest in the dev shells of the projects)
    gcc
    python3 # scripting (no python packages here)
  ];
}
