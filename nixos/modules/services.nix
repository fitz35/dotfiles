# System and services : nix itself, locale, network and VPN, bluetooth, ssh, docker, the dev tools.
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

  # ------------------------------ NETWORK AND VPN ------------------------------
  networking.networkmanager.enable = true;
  # VPN : the "vpn inria" connection (AnyConnect, password in the keyring), toggled by my_script vpn_menu or nm-applet
  networking.networkmanager.plugins = [ pkgs.networkmanager-openconnect ];
  # Tailscale (https://tailscale.com/), also toggled by my_script vpn_menu
  services.tailscale.enable = true;
  # the user can run tailscale up / down without sudo (my_script vpn_menu)
  services.tailscale.extraSetFlags = [ "--operator=${myConf.USER_NAME}" ];

  # Syncthing (https://syncthing.net/) : syncs the Obsidian vaults only (never the home folder) with the phone,
  # through Tailscale only (no global discovery, no relays). The phone is paired by hand in the GUI
  # (http://127.0.0.1:8384), with the address tcp://<phone>.<tailnet>.ts.net:22000.
  services.syncthing = {
    enable = true;
    user = myConf.USER_NAME;
    group = "users";
    # syncthing's own settings, keys and database ; this folder is not shared
    dataDir = "/home/${myConf.USER_NAME}/.local/state/syncthing";
    configDir = "/home/${myConf.USER_NAME}/.local/state/syncthing";
    guiAddress = "127.0.0.1:8384";
    openDefaultPorts = false; # 22000 is opened on the tailscale interface only, below
    overrideDevices = false; # the phone is paired in the GUI
    overrideFolders = true; # only the folders listed here : a folder added in the GUI is removed at the rebuild
    settings = {
      options = {
        globalAnnounceEnabled = false;
        relaysEnabled = false;
        natEnabled = false;
        localAnnounceEnabled = false;
        urAccepted = -1; # no usage reports
      };
      # one entry per vault ; once the phone is paired, declare it in `settings.devices."<name>"`
      # (`id`, `addresses`) and add its name to `devices` (the module looks up the ID there)
      devices."phone" = {
        id = "ZUF7E35-5XFXA6R-23JHWPG-6DXU35H-R6WOF6B-ALETHWT-LVCVBHU-XYEE7QY";
        addresses = [ "tcp://je-sappelle-l.tail649594.ts.net:22000" ];
      };
      folders."Notes" = {
        path = "/home/${myConf.USER_NAME}/Notes";
        devices = [ "phone" ];
      };
    };
  };
  systemd.services.syncthing.environment.STNODEFAULTFOLDER = "yes"; # no ~/Sync default folder

  hardware.bluetooth.enable = true;
  services.blueman.enable = true; # bluetooth manager (blueberry was removed in 26.05)

  # ------------------------------ SSH ------------------------------
  # the ssh server : only through Tailscale (closed on the wifi / ethernet networks), with a key only ;
  # the keys allowed to log in are in ~/.ssh/authorized_keys
  services.openssh = {
    enable = true;
    openFirewall = false;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
    };
  };
  networking.firewall.interfaces.${config.services.tailscale.interfaceName}.allowedTCPPorts = config.services.openssh.ports ++ [ 22000 ]; # ssh, syncthing
  # the ssh agent (ssh to the other machines : github, servers...)
  programs.ssh.startAgent = true;

  # ------------------------------ DISKS, PRIVILEGES ------------------------------
  services.udisks2.enable = true; # mount the USB keys without root (nautilus)
  # polkit (https://nixos.wiki/wiki/Polkit) : privileges for the GUI apps (disks, network...)
  security.polkit.enable = true;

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
}
