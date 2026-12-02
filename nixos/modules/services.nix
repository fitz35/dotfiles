# The services of the workstation : network and VPN, bluetooth, the ssh server, disks and privileges.
# (nix itself, locale, the ssh agent, docker and the dev tools are in base.nix, shared with WSL)
{ config, lib, pkgs, myConf, ... }:

{
  # ------------------------------ NETWORK AND VPN ------------------------------
  networking.networkmanager.enable = true;
  # VPN : the "vpn inria" connection (AnyConnect, password in the keyring), toggled by my_script vpn_menu or nm-applet
  networking.networkmanager.plugins = [ pkgs.networkmanager-openconnect ];
  # Tailscale (https://tailscale.com/), also toggled by my_script vpn_menu
  services.tailscale.enable = true;
  # the user can run tailscale up / down without sudo (my_script vpn_menu)
  services.tailscale.extraSetFlags = [ "--operator=${myConf.USER_NAME}" ];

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

  # ------------------------------ DISKS, PRIVILEGES ------------------------------
  services.udisks2.enable = true; # mount the USB keys without root (nautilus)
  # polkit (https://nixos.wiki/wiki/Polkit) : privileges for the GUI apps (disks, network...)
  security.polkit.enable = true;
}
