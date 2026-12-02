# NixOS in WSL2, on the Windows gaming pc (https://github.com/nix-community/NixOS-WSL) : no boot, no desktop, no network
# services (Windows does them), only the base of configuration.nix. The GUI linux apps work through WSLg.
# Install : see "WSL" in ../../README.md
{ lib, pkgs, ... }:

let
  USER_NAME = "clahoche";
in
{
  imports = [
    ../../modules/syncthing.nix # the vault sync with the laptop and the phone (outgoing only, see the module)
  ];

  # pc relative information, used by configuration.nix (named myConf to not shadow the module "config" argument)
  _module.args.myConf = {
    inherit USER_NAME;
    KEYBOARD_LAYOUT = "fr";
    DISK_ENCRYPTION = false; # unused in WSL (no boot)
  };

  # the hostname picks this entry of flake.nix (update_config.sh), after the first rebuild with #wsl
  networking.hostName = "wsl";

  wsl = {
    enable = true;
    defaultUser = USER_NAME; # the user of `wsl -d NixOS`
    # the Windows NVIDIA / AMD driver, for the GPU in WSL (OpenGL / Vulkan in WSLg, CUDA) : check with glxinfo -B
    useWindowsDriver = true;
  };
  hardware.graphics.enable = true;

  # the home is a normal folder here, not a mount point (see configuration.nix)
  users.users.${USER_NAME}.createHome = lib.mkForce true;

  # graphics check (glxinfo, glxgears)
  # python3 : the Claude Code hooks (claude/hooks/*.py, the vault brief and handoff)
  # claude-code : the CLI that local-ai-setup/scripts/route.py launches (`claude -p`), unfree (allowed in base.nix)
  # ruff, basedpyright : the Python checks of ~/.claude/CLAUDE.md (the Windows Zed doesn't install them in WSL)
  environment.systemPackages = [
    pkgs.mesa-demos
    pkgs.python3
    pkgs.claude-code
    pkgs.ruff
    pkgs.basedpyright
  ];

  # The NixOS release of the first install of this system (the one of the nixos.wsl image) : copy it from the
  # generated /etc/nixos/configuration.nix at the install, then leave it, even after upgrading
  system.stateVersion = "26.05";
}
