from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPOSITORY = "https://github.com/renatapetan61-ops/Apolo-Free-Claude-Code.git"
ROOT = Path(__file__).resolve().parents[1]


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=check,
    )


def _verify_checkout() -> None:
    if not (ROOT / ".git").exists():
        raise RuntimeError(
            "This installation is not a Git checkout. Reinstall from the official "
            "repository with the cURL installer before using self-update."
        )
    remote = _git("remote", "get-url", "origin").stdout.strip()
    normalized = remote.removesuffix(".git").rstrip("/")
    if normalized not in (
        "https://github.com/renatapetan61-ops/Apolo-Free-Claude-Code",
        "git@github.com:renatapetan61-ops/Apolo-Free-Claude-Code",
    ):
        raise RuntimeError(f"Refusing update from non-official origin: {remote}")


def list_updates() -> int:
    _verify_checkout()
    _git("fetch", "--quiet", "--prune", "origin", "main")
    current = _git("rev-parse", "HEAD").stdout.strip()
    latest = _git("rev-parse", "origin/main").stdout.strip()
    if current == latest:
        print("AFCC is up to date.")
        print(f"Installed commit: {current[:12]}")
        return 0
    commits = _git("log", "--oneline", "--decorate", "HEAD..origin/main").stdout.strip()
    count = _git("rev-list", "--count", "HEAD..origin/main").stdout.strip()
    print(f"{count} update(s) available.")
    print(f"Installed: {current[:12]}")
    print(f"Latest:    {latest[:12]}")
    if commits:
        print("\nChanges:")
        print(commits)
    return 0


def update() -> int:
    _verify_checkout()
    _git("fetch", "--quiet", "--prune", "origin", "main")
    branch = _git("branch", "--show-current").stdout.strip()
    if branch != "main":
        raise RuntimeError(
            f"Current branch is '{branch}', not 'main'. Switch to main before updating."
        )
    before = _git("rev-parse", "HEAD").stdout.strip()
    after = _git("rev-parse", "origin/main").stdout.strip()
    if before == after:
        print("AFCC is already up to date.")
        return 0
    _git("merge", "--ff-only", "origin/main")
    print("Repository updated. Updating Python package...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-e", str(ROOT)], check=True)
    print("AFCC update completed.")
    return 0
