#!/usr/bin/env python3
"""Opt-in release watcher. Deployment remains disabled until migration."""
import argparse
import fcntl
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

CONFIG = Path("/etc/wpo/auto-update.json")
STATE = Path("/opt/wpo")
LOCK = Path("/run/lock/wpo-auto-update.lock")
REPO_RE = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"

def version(tag):
    match = re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag)
    if not match:
        raise ValueError("Expected stable semantic version")
    return tuple(map(int, match.groups()))

def validate_release(release, repo, current):
    if release.get("draft") or release.get("prerelease"):
        return None
    tag = release.get("tag_name", "")
    try:
        if version(tag) <= version(current):
            return None
    except ValueError:
        return None
    assets = {a["name"]: a for a in release.get("assets", [])}
    for name in ("wpo-amd64.gz", "wpo-amd64.gz.sha256"):
        expected = f"https://github.com/{repo}/releases/download/{tag}/{name}"
        if assets.get(name, {}).get("browser_download_url") != expected:
            raise RuntimeError("Incomplete or unexpected release assets")
    return tag

def installed_version(root=STATE):
    cfg = json.loads((root / "compose.json").read_text())
    tags = []
    for name in ("panel", "node"):
        service = cfg["services"].get(name)
        if service is None:
            continue
        mounts = [v for v in service["volumes"] if isinstance(v, str) and v.endswith(":/app/x-ui:ro")]
        if len(mounts) != 1:
            raise RuntimeError("No unique installed release mount")
        path = Path(mounts[0].split(":", 1)[0])
        if path.parent != root / "runtime":
            raise RuntimeError("Unexpected release mount")
        version(path.name)
        tags.append(path.name)
    if not tags or len(set(tags)) != 1:
        raise RuntimeError("Installed services disagree on release")
    return tags[0]

def fetch_latest(repo):
    if not re.fullmatch(REPO_RE, repo):
        raise ValueError("Invalid repository")
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"User-Agent": "WPO-auto-update", "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)

def check(config=CONFIG, root=STATE, fetch=fetch_latest):
    if not config.is_file():
        return None
    settings = json.loads(config.read_text())
    if settings.get("enabled") is not True:
        return None
    repo = settings["repository"]
    if not re.fullmatch(REPO_RE, repo):
        raise ValueError("Invalid repository")
    if not (root / "state.json").is_file() or (root / "install-stage").read_text().strip() != "complete":
        return None
    current = installed_version(root)
    return validate_release(fetch(repo), repo, current)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", required=True)
    parser.parse_args()
    with LOCK.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        tag = check()
        if tag:
            print("Stable update available:", tag, flush=True)
            # Deliberately fail closed. The migration must provide a pinned
            # transactional updater and fleet coordination before activation.
            print("Automatic installation is not enabled in this preparation build.", flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("WPO auto-update check failed:", type(error).__name__, file=sys.stderr)
        sys.exit(1)
