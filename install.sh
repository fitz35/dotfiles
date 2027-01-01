#!/usr/bin/env bash
# Link the dotfiles of this repository in the home directory (the system itself is installed by nixos/).
# Can be run again at any time (after adding a file for example) : it doesn't change what is already linked.
# The links point to the repository, so they work on every OS using this /home (nixos and the fedora fallback).
set -e

repo_dir="$(cd "$(dirname "$0")" && pwd)"

# link <path in the repository> <target> : an existing file or folder (not a link) is kept as <target>.bak
link() {
    local source="$repo_dir/$1"
    local target="$2"
    mkdir -p "$(dirname "$target")"
    if [ -e "$target" ] && [ ! -L "$target" ]; then
        if [ -e "$target.bak" ]; then
            echo "Error: $target exists and $target.bak too, move one of them first"
            exit 1
        fi
        echo "keep the existing $target as $target.bak"
        mv "$target" "$target.bak"
    fi
    ln -sfn "$source" "$target"
}

# window manager, bar and screens (autorandr profiles + the postswitch hook updating i3)
link i3 "$HOME/.config/i3"
link i3/autorandr "$HOME/.config/autorandr"
link polybar "$HOME/.config/polybar"
link sway "$HOME/.config/sway"
link waybar "$HOME/.config/waybar"
link kanshi "$HOME/.config/kanshi"
link eww "$HOME/.config/eww"

# wallpapers (used by my_script wallpaper)
link assets "$HOME/.config/assets"

link greenclip/greenclip.toml "$HOME/.config/greenclip.toml"
link dunst/dunstrc "$HOME/.config/dunst/dunstrc"
link flameshot/flameshot.ini "$HOME/.config/flameshot/flameshot.ini"
link zed/settings.json "$HOME/.config/zed/settings.json"
link zed/keymap.json "$HOME/.config/zed/keymap.json"
link zed/tasks.json "$HOME/.config/zed/tasks.json"

# Claude Code : global rules, settings (Claude Code writes into it too : check its diff) and the context reminder hook
link claude/CLAUDE.md "$HOME/.claude/CLAUDE.md"
link claude/settings.json "$HOME/.claude/settings.json"
link claude/hooks "$HOME/.claude/hooks"

# Codex : global rules ; the settings are copied, not linked : Codex writes local project paths into them
link codex/AGENTS.md "$HOME/.codex/AGENTS.md"
cp -n "$repo_dir/codex/config.toml" "$HOME/.codex/config.toml"

for font in "$repo_dir"/fonts/*.ttf; do
    link "fonts/$(basename "$font")" "$HOME/.fonts/$(basename "$font")"
done

# copied, not linked : the local ssh config keeps the private hosts that aren't in the repository
mkdir -p "$HOME/.ssh"
cp -n "$repo_dir/ssh/config" "$HOME/.ssh/config"

echo "Dotfiles linked"
