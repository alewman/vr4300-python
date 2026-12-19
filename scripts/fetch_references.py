#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fetch the pinned documents, test ROMs and source trees into reference/.

Nothing fetched here is committed (see .gitignore). Two pin files drive it:

- ``scripts/pinned_files.json``: one entry per file, with its URL, SHA-256 and
  kind. Kinds ``document`` and ``test-rom`` must match their hash exactly; a
  mismatch is an error and the file is not kept. A ``.zip`` test-rom is
  unpacked into a directory beside itself.
- ``scripts/pinned_repos.json``: one entry per git repository, fetched at the
  pinned revision with ``--depth 1 --filter=blob:none`` (sparse where the entry
  lists paths).

The n64brew wiki pages are pinned separately, by revision, in
``scripts/pinned_wiki.json`` (``scripts/fetch_wiki.py``).

    python -I scripts/fetch_references.py            # everything missing
    python -I scripts/fetch_references.py --verify   # check what is present, fetch nothing
    python -I scripts/fetch_references.py --no-repos # files only
    python -I scripts/fetch_references.py --skip ares  # all but reference/src/ares

Fetched programs are data: nothing here builds or runs them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "scripts" / "pinned_files.json"
REPOS = ROOT / "scripts" / "pinned_repos.json"
# An honest, generic client name (no personal details); one request at a time, with a pause.
USER_AGENT = "reference-fetch/1.0 (one-time pin of public documents)"
PAUSE_SECONDS = 5


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, target: Path) -> None:
    time.sleep(PAUSE_SECONDS)
    result = subprocess.run(
        ["curl", "-sSfL", "--max-time", "1800", "-A", USER_AGENT, "-o", str(target), url],
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise OSError(result.stderr.decode("utf-8", "replace").strip())


def fetch_files(verify_only: bool) -> int:
    if not FILES.exists():
        return 0
    problems = 0
    for entry in json.loads(FILES.read_text(encoding="utf-8")):
        path = ROOT / entry["path"]
        if path.exists():
            if sha256(path) != entry["sha256"]:
                print(f"ERROR: {entry['path']} does not match its pin")
                problems += 1
            continue
        if verify_only:
            print(f"missing: {entry['path']}")
            problems += 1
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            partial = Path(handle.name)
        partial.chmod(0o644)  # mkstemp makes 0600; the emu share reads as another user
        try:
            download(entry["url"], partial)
        except OSError as error:
            partial.unlink(missing_ok=True)
            print(f"ERROR: {entry['url']}: {error}")
            problems += 1
            continue
        digest = sha256(partial)
        if digest != entry["sha256"]:
            partial.unlink()
            print(f"ERROR: {entry['url']} has SHA-256 {digest}, pinned {entry['sha256']}; not kept")
            problems += 1
            continue
        partial.replace(path)
        if entry["kind"] == "test-rom" and path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                archive.extractall(path.with_suffix(""))
        print(f"fetched {entry['path']}")
    return problems


def fetch_repos(verify_only: bool, skip: set[str]) -> int:
    if not REPOS.exists():
        return 0
    problems = 0
    for entry in json.loads(REPOS.read_text(encoding="utf-8")):
        if Path(entry["path"]).name in skip:
            continue
        path = ROOT / entry["path"]
        if path.exists():
            head = subprocess.run(
                ["git", "-C", str(path), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip()
            if head != entry["rev"]:
                print(f"ERROR: {entry['path']} is at {head}, pinned {entry['rev']}")
                problems += 1
            continue
        if verify_only:
            print(f"missing: {entry['path']}")
            problems += 1
            continue
        path.mkdir(parents=True)
        git = ["git", "-C", str(path)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "remote", "add", "origin", entry["url"]], check=True)
        if entry["sparse"]:
            # gitignore-style patterns (/dir/, /file), not cone directories.
            subprocess.run(
                [*git, "sparse-checkout", "set", "--no-cone", *entry["sparse"]], check=True
            )
        subprocess.run(
            [*git, "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", entry["rev"]],
            check=True,
        )
        subprocess.run([*git, "checkout", "-q", "FETCH_HEAD"], check=True)
        print(f"cloned {entry['path']} at {entry['rev'][:12]}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--verify", action="store_true", help="check what is present; fetch nothing"
    )
    parser.add_argument("--no-repos", action="store_true", help="skip the git repositories")
    parser.add_argument(
        "--skip",
        action="append",
        default=[],
        metavar="NAME",
        help="skip the repository checked out at reference/src/NAME (repeatable)",
    )
    args = parser.parse_args()
    problems = fetch_files(args.verify)
    if not args.no_repos:
        problems += fetch_repos(args.verify, set(args.skip))
    print("all pins satisfied" if not problems else f"{problems} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
