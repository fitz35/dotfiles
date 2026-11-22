# The NixOS configuration shared by all the machines (workstation and WSL) : the user and the base (modules/base.nix).
# The machine specific part (hardware, user name, keyboard...) is in hosts/<hostname>/, see flake.nix : a real
# machine also imports modules/workstation.nix (boot, desktop, network, GUI apps).
{ config, lib, pkgs, inputs, options, myConf, ... }:

let
  # hashed password
  #mkpasswd -m sha-512
  USER_HASHED_PASSWORD = "$6$bIx/kUybHUmZ.QMQ$VimchBjbSHObo3MdTcmf3rqAax/QdVWzofy8epjnSilKzKUUlMr5fE34q/f903023PQYUsXYwCJ/igeWw8k.y1";
in
{
  imports = [
    ./modules/base.nix # nix, locale, ssh agent, docker, direnv, command line tools
  ];

  users.mutableUsers = false;
  users.users."${myConf.USER_NAME}" = {
    isNormalUser = true; # no privileges
    home = "/home/${myConf.USER_NAME}";       # Home directory path
    createHome = false;        # Don't create the home directory since it's a mount point (forced to true in hosts/wsl/)
    # wheel : Enable ‘sudo’ for the user, 
    # docker : allow the user to use docker
    # (networkmanager : in modules/workstation.nix)
    extraGroups = [ "wheel" "docker" ]; 
    #mkpasswd -m sha-512
    hashedPassword = "${USER_HASHED_PASSWORD}";
  };

  users.users."root" = {
    initialHashedPassword = "${USER_HASHED_PASSWORD}";
    hashedPassword = "${USER_HASHED_PASSWORD}";
  };

  # system.stateVersion : per machine, in hosts/<hostname>/ (the release of its first install)
}
