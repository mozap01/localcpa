#!/usr/bin/env python3
"""Fast (<40ms) SessionStart hook for LocalCPA.

Injects a 2-line startup snapshot (`HEAD` SHA, dirty working-tree sibling-WIP warning,
port :8742 status, and latest handoff artifact path) so new sessions skip exploratory
git/port shell calls and never silently clobber concurrent agent WIP.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=2,
    )
    return r.stdout.rstrip("\r\n") if r.returncode == 0 else ""


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.05)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _latest_handoff() -> str:
    brain = Path.home() / ".gemini" / "antigravity-cli" / "brain"
    if not brain.exists():
        return ""
    best_mtime = 0.0
    best_path = ""
    try:
        with os.scandir(brain) as it:
            for entry in it:
                if not entry.is_dir():
                    continue
                try:
                    with os.scandir(entry.path) as sub:
                        for f in sub:
                            if f.is_file() and f.name.startswith("handoff") and f.name.endswith(".md"):
                                st = f.stat()
                                if st.st_mtime > best_mtime:
                                    best_mtime = st.st_mtime
                                    best_path = f.path
                except OSError:
                    continue
    except OSError:
        return ""
    return best_path


def main() -> int:
    _ = sys.stdin.read()
    repo = Path(__file__).resolve().parents[2]
    head = _git(repo, "rev-parse", "--short", "HEAD") or "unknown"
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "unknown"
    dirty_lines = [ln for ln in _git(repo, "status", "--porcelain").splitlines() if ln.strip()]
    wt_lines = [ln for ln in _git(repo, "worktree", "list").splitlines() if ln.strip()]

    if dirty_lines:
        sample = ", ".join(ln[3:].strip() for ln in dirty_lines[:5])
        more = f" (+{len(dirty_lines) - 5} more)" if len(dirty_lines) > 5 else ""
        git_note = (
            f"DIRTY ({len(dirty_lines)} uncommitted item(s): {sample}{more} — "
            "check whether a sibling session has active WIP before modifying or reverting)"
        )
    else:
        git_note = "clean"

    port_note = "ACTIVE (:8742 listening)" if _port_open(8742) else "free"
    wt_note = f"{len(wt_lines)} worktree(s)" if len(wt_lines) > 1 else "1 worktree"
    handoff = _latest_handoff()
    handoff_note = f" | latest_handoff=file://{handoff}" if handoff else ""

    msg = (
        f"[LocalCPA Workspace Snapshot] branch={branch}@{head} | {wt_note} | "
        f"working_tree={git_note} | port_8742={port_note}{handoff_note}"
    )
    out = {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
    sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
