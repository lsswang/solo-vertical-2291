"""Create and inspect a real Git worktree for the current tally.

The handover exercise must not mutate the sealed source ledger while proving
that a key vote can be withdrawn and restored.  This helper leaves a normal
Git worktree checkout at ``worktrees/current-tally`` where the committed
round/revision checks can be re-run in a separate working tree.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any


class GitWorktreeError(RuntimeError):
    pass


def _git(args: list[str], cwd: str | Path, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        check=False,
    )
    if check and proc.returncode != 0:
        raise GitWorktreeError(
            f"git {' '.join(args)} failed in {cwd} rc={proc.returncode}: "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    return proc


def worktree_list(repo_root: str | Path) -> list[dict[str, str]]:
    """Parse ``git worktree list --porcelain``."""
    proc = _git(["worktree", "list", "--porcelain"], repo_root)
    worktrees: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for raw in proc.stdout.splitlines():
        if not raw:
            if current:
                worktrees.append(current)
                current = {}
            continue
        if " " in raw:
            key, value = raw.split(" ", 1)
        else:
            key, value = raw, ""
        current[key] = value
    if current:
        worktrees.append(current)
    return worktrees


def _registered_path(repo_root: Path, target: Path) -> dict[str, str] | None:
    target_resolved = target.resolve()
    for wt in worktree_list(repo_root):
        wt_path = Path(wt.get("worktree", "")).resolve()
        if wt_path == target_resolved:
            return wt
    return None


def ensure_current_tally_worktree(
    repo_root: str | Path,
    *,
    target_rel: str = "worktrees/current-tally",
    branch: str = "handover/current-tally",
    ref: str = "HEAD",
) -> dict[str, Any]:
    """Return the existing or newly created tally worktree info.

    The default worktree is on a dedicated branch when that branch does not
    already exist.  Re-running the demo reuses the worktree and only refreshes
    its generated tally snapshot.
    """
    repo_root = Path(repo_root).resolve()
    target = repo_root / target_rel
    existing = _registered_path(repo_root, target)
    if existing is None and target.exists():
        raise GitWorktreeError(
            f"{target} exists but is not a registered Git worktree; "
            "remove or register it before running the handover demo"
        )

    if existing is None:
        target.parent.mkdir(parents=True, exist_ok=True)
        branches = _git(["branch", "--list", branch], repo_root).stdout
        if branches.strip():
            _git(["worktree", "add", str(target), branch], repo_root)
        else:
            _git(["worktree", "add", "-b", branch, str(target), ref], repo_root)

    head = _git(["rev-parse", "HEAD"], target).stdout.strip()
    branch_name = _git(["branch", "--show-current"], target, check=False).stdout.strip()
    status = _git(["status", "--short"], target, check=False).stdout
    return {
        "repo_root": str(repo_root),
        "worktree_path": str(target),
        "branch": branch_name or None,
        "head": head,
        "status_short": status,
        "git_worktree_list": worktree_list(repo_root),
    }


def run_python_checks(worktree: str | Path, script_rel: str) -> dict[str, Any]:
    """Run one repository check script inside the supplied worktree."""
    script = Path(worktree) / script_rel
    proc = subprocess.run(
        ["python3", str(script)],
        cwd=str(worktree),
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )
    return {
        "script": script_rel,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
        "ok": proc.returncode == 0,
    }
