# Shared by the Claude Code hooks of the personal agent (context_reminder.py, session_brief.py) :
# where the Obsidian vault is, which project a working folder belongs to, read-only git calls.
# Design : local-ai-setup/docs/agent-design-v1.md.
import os
import socket
import subprocess
from pathlib import Path
from typing import NamedTuple, TypedDict

# the vault, synced with Syncthing (same default as local-ai-setup/laptop/sync-habits.sh)
VAULT = Path(os.environ.get("VAULT", "~/Notes")).expanduser()

# repository folder name -> project folder in the vault (Projects/<project>/)
REPOS: dict[str, str] = {
    "experiments": "experiments",
    "my_yu_gi_oh_card_collection": "card-collection",
    "deck_builder_main_branch": "deck-builder",
    "dotfiles": "dotfiles",
    "local-ai-setup": "local-ai-setup",
}

# hostname -> the name written in the handoffs ("wsl" is the NixOS-WSL of the home PC)
MACHINES: dict[str, str] = {"nixos": "laptop", "wsl": "home-pc"}

GIT_TIMEOUT = 5  # seconds : a hook must stay fast


class HookInput(TypedDict, total=False):
    """The json a hook reads on stdin (the fields used here)."""
    cwd: str
    transcript_path: str


class Usage(TypedDict, total=False):
    input_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int


class ContentBlock(TypedDict, total=False):
    type: str
    text: str


class Message(TypedDict, total=False):
    usage: Usage
    content: list[ContentBlock] | str


class TranscriptEntry(TypedDict, total=False):
    """One line of a session's jsonl transcript (the fields used here)."""
    type: str
    isSidechain: bool
    message: Message


class Project(NamedTuple):
    name: str  # the project folder name in the vault
    folder: Path  # VAULT/Projects/<name>
    repo: Path  # the repository root


def git(repo: Path, *args: str) -> str | None:
    """Output of a read-only git command (no optional locks), None if it fails."""
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def project_for(cwd: Path) -> Project | None:
    """The project of a working folder : its main repository (a worktree counts as its repository),
    mapped by REPOS, with an existing vault folder."""
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return None
    repo = Path(common).parent  # <repo>/.git -> <repo>
    name = REPOS.get(repo.name)
    if name is None:
        return None
    folder = VAULT / "Projects" / name
    if not folder.is_dir():
        return None
    return Project(name, folder, repo)


def machine() -> str:
    host = socket.gethostname()
    return MACHINES.get(host, host)
