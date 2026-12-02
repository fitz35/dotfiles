# Syncthing (https://syncthing.net/) : syncs the Obsidian vault only (never the home folder) between the laptop, the
# phone and the home pc, through Tailscale only (no global discovery, no relays). Shared by the laptop
# (modules/workstation.nix) and the WSL host (hosts/wsl/). The devices are paired by hand in the GUI
# (http://127.0.0.1:8384), with the address tcp://<device>.<tailnet>.ts.net:22000.
# The firewall port 22000 (on the tailscale interface) is opened in modules/services.nix, for the laptop only :
# in WSL nothing listens, the pc connects out to the others.
{ myConf, ... }:

{
  services.syncthing = {
    enable = true;
    user = myConf.USER_NAME;
    group = "users";
    # syncthing's own settings, keys and database ; this folder is not shared
    dataDir = "/home/${myConf.USER_NAME}/.local/state/syncthing";
    configDir = "/home/${myConf.USER_NAME}/.local/state/syncthing";
    guiAddress = "127.0.0.1:8384";
    openDefaultPorts = false;
    overrideDevices = false; # the devices are paired in the GUI
    overrideFolders = true; # only the folders listed here : a folder added in the GUI is removed at the rebuild
    settings = {
      options = {
        globalAnnounceEnabled = false;
        relaysEnabled = false;
        natEnabled = false;
        localAnnounceEnabled = false;
        urAccepted = -1; # no usage reports
      };
      # one entry per vault ; once a device is paired, declare it in `settings.devices."<name>"`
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
}
