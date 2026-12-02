# A real machine with a screen (imported by hosts/<hostname>/default.nix) : the boot, the desktop, the network
# services and the GUI apps, on top of the base of configuration.nix (shared with WSL).
{ myConf, ... }:

{
  imports = [
    ./boot.nix # grub (minegrub theme), the boot console, the shutdown
    ./desktop.nix # login (GDM), sway and i3, sound, fonts, portals, notifications
    ./services.nix # network and VPN, bluetooth, ssh server, disks
    ./syncthing.nix # the vault sync (shared with WSL)
    ./packages.nix # the GUI applications
  ];

  # networkmanager : the user can change the network (nm-applet, nmcli)
  users.users.${myConf.USER_NAME}.extraGroups = [ "networkmanager" ];
}
