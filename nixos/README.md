# NixOS

The system is built directly from this folder (a flake, with its `flake.lock`) :

| File | Content |
| --- | --- |
| `flake.nix` | the inputs (nixpkgs stable, minegrub, NixOS-WSL) and one entry per machine |
| `configuration.nix` | the configuration shared by all the machines (WSL included) : the user and `modules/base.nix` (nix, locale, docker, direnv, command line tools) |
| `modules/workstation.nix` | a real machine with a screen : imports `modules/` boot, desktop, services (network, bluetooth, ssh server) and packages (GUI apps) |
| `hosts/<hostname>/` | the machine specific part : `hardware-configuration.nix` (generated) and `default.nix` (user name, keyboard, encryption, `system.stateVersion`, and the import of `workstation.nix`) |
| `hosts/wsl/` | NixOS in WSL2 on the Windows gaming pc : the base only, see [WSL](#wsl) |
| `update_config.sh` | `nixos-rebuild switch` for this machine (picked by its hostname) |
| `flake_update.sh` | update `flake.lock` (then run `update_config.sh`) |
| `nas.nix`, `nas_setup.sh` | the NAS shares through Tailscale ; their private values are generated in `/etc/nixos/nas-private.nix` by `nas_setup.sh` |

> WARN : stay on the stable release (`nixos-XX.YY`), not unstable.

> WARN : a new file must be added to git (`git add`) before a rebuild, else the flake doesn't see it.

The installation of a new machine is described in the [README](../README.md#new-machine). To install from another linux instead of the ISO, see [here](https://nixos.org/manual/nixos/stable/#sec-installing-from-other-distro) (mount the partitions in `/mnt`, the efi one in `/mnt/boot/efi`, then `nixos-install --flake`).

## WSL

NixOS in WSL2 (https://github.com/nix-community/NixOS-WSL) on the Windows gaming pc, to develop without a dual boot : the `wsl` entry of `flake.nix` has the base only (no boot, desktop, network services or GUI apps, Windows does them ; the GUI linux apps work through WSLg).

1. In an admin PowerShell : `wsl --install --no-distribution` (reboot if asked), download `nixos.wsl` from the [releases](https://github.com/nix-community/NixOS-WSL/releases/latest), then `wsl --install --from-file nixos.wsl` and `wsl -d NixOS` (the default user is `nixos`).
2. Clone this repository : `nix-shell -p git --run "git clone https://github.com/fitz35/dotfiles ~/dotfiles"`, copy `system.stateVersion` from the generated `/etc/nixos/configuration.nix` in `nixos/hosts/wsl/default.nix`, and add the NixOS-WSL input to `flake.lock` : `nix --extra-experimental-features 'nix-command flakes' flake lock ./dotfiles/nixos` (only the new input, the others stay pinned).
3. Build, then restart WSL to switch to the user of the config (the NixOS-WSL way to change the user) :
   ```shell
   nixos-rebuild boot --flake ~/dotfiles/nixos#wsl --sudo
   ```
   then in PowerShell : `wsl -t NixOS`, `wsl -d NixOS --user root exit`, `wsl -t NixOS`, and `wsl -d NixOS` opens the new user.
4. Move the repository : `sudo mv /home/nixos/dotfiles ~/ && sudo chown -R $USER: ~/dotfiles`, then `./install.sh` (the zed, Claude Code and ssh links are the useful ones here). The hostname is now `wsl` : `sh nixos/update_config.sh` picks this entry.

> WARN : keep the projects in the linux home (`~/...`), not in `/mnt/c/...` : the Windows disk is very slow from WSL (git, nix builds).

> The RAM used by WSL can be limited in `%UserProfile%\.wslconfig` (`[wsl2]` then `memory=12GB`), or WSL stopped before gaming : `wsl --shutdown`.

Old generations are removed automatically every week (`nix.gc`, 2 weeks kept), and `/tmp` is cleaned at each boot.

## Direnv

The extension nix-env-selector doesn't work with [flake](https://github.com/arrterian/nix-env-selector/issues/53), a workaround is to use [nix direnv](https://github.com/nix-community/nix-direnv).

`programs.direnv.enable = true;` allows `use flake` in `.envrc` (the bash hook is added automatically) and environment management like this [extension](https://marketplace.visualstudio.com/items?itemName=mkhl.direnv).

## Locales

> WARN : take care of the locales !!!!! the default one of a config is us_US so if it has incoherence with the system it will raise the `perl : warn your locales are bad !` error message. See [here](https://nixos.org/manual/nixos/stable/options#opt-i18n.defaultLocale)

> Warn : Polybar need us_US

# Sound

> WARN : Don't use pulseaudio daemon, it will screw up the sound config ! See [here](https://discourse.nixos.org/t/cant-get-alsa-nixos-working/644/2) But you can add pulseaudio as package to have pactl for example.

# Using zotero

To use effectively zotero in nixos, we must follow [these](https://nixos.wiki/wiki/Zotero).

# Backgrounds

- GDM : gnome-shell is patched (overlay in `configuration.nix`, see [here](https://discourse.nixos.org/t/unable-to-change-background-in-gdm/33563/4)) to display `/var/lib/login-background/background.png`, a random image of `assets/login_images/` chosen at each boot.
- grub : a random [minegrub](https://github.com/Lxtharia/minegrub-theme) background is chosen at each boot, for the next one.

# NAS

`nas.nix` mounts the NAS's Samba shares in `/mnt/nas/<share>` through Tailscale (direct at home, through Tailscale away) : mounted when first opened, unmounted after 10 idle minutes, an error after ~10 s if the NAS is unreachable, and unmounted at once when Tailscale is turned off. Its address and shares stay out of this public repository, in `/etc/nixos/nas-private.nix` (that's why the rebuild is `--impure`), generated once per machine with Tailscale on :

```shell
sh nixos/nas_setup.sh <tailscale name of the NAS>   # finds its address and shares, asks the sudo password
sh nixos/update_config.sh
```

# Wifi 802.1X (inria-interne, eduroam)

Since 26.05, `wpa_supplicant` runs sandboxed (`ProtectHome=yes`) and can't read the CA certificates stored in `/home` : the connection fails with `Failed to load root certificates`. The certificates are kept out of this repo, in `/etc/nixos/wifi-certs/` :

```shell
sudo mkdir -p /etc/nixos/wifi-certs
sudo cp <inria CA chain>.pem /etc/nixos/wifi-certs/inria-intern.pem
sudo cp ~/.config/cat_installer/ca.pem /etc/nixos/wifi-certs/eduroam.pem
nmcli connection modify inria-interne 802-1x.ca-cert /etc/nixos/wifi-certs/inria-intern.pem
nmcli connection modify eduroam 802-1x.ca-cert /etc/nixos/wifi-certs/eduroam.pem
```

# Xsession

The description can be found [here](https://gist.github.com/bennofs/bb41b17deeeb49e345904f2339222625).
