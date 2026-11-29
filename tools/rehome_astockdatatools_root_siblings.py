#!/usr/bin/env python3
"""Rehome ONLY four inventoried AStockDataTools sibling folders under its project.

User-owned root directories are never deleted. The default is read-only
--plan; --apply requires a separate operator invocation after inspecting plan.
Other repositories and their worktrees are OUT OF SCOPE. Git registered linked
worktrees use 'git worktree move'; ordinary backup/scratch folders or true
self-contained clones are moved by an atomic same-volume rename. Verify all
content bytes before and after; fail closed on links, .git indirection, collisions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess

OWNER = "AStockDataTools"
KNOWN = (
    "AStockDataTools-ManualBackup",
    "AStockDataTools-PR243-rollback-20261125",
    "AStockDataTools-ScheduleBackup",
    "AStockDataTools-UntrackedBackup",
)
FORMAT = "astockdatatools_root_siblings_exact_four_rehome_v1"


def guard(ok, reason):
    if not ok:
        raise ValueError(reason)


def kind(path):
    try:
        item = Path(path).lstat()
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unsafe"
    if stat.S_ISLNK(item.st_mode) or (getattr(item, "st_file_attributes", 0)
                                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
        return "unsafe"
    if stat.S_ISDIR(item.st_mode):
        return "directory"
    if stat.S_ISREG(item.st_mode):
        return "file"
    return "unsafe"


def git(root, *args):
    p = subprocess.run(["git", "-C", str(root), *args], check=False,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    guard(p.returncode == 0, "REHOME_GIT_OPERATION_FAILED")
    return p.stdout.decode("utf-8", errors="strict").strip()


def worktrees(project):
    out = git(project, "worktree", "list", "--porcelain", "-z")
    return {
        Path(entry[9:]).resolve(strict=False)
        for entry in out.split("\x00")
        if entry.startswith("worktree ")
    }


def tree_hash(root, *, ignore_git_pointer=False):
    """Prove contents without ever logging private file names or bytes."""
    stack = [root]
    digest = hashlib.sha256()
    files = 0
    total_bytes = 0
    while stack:
        folder = stack.pop()
        guard(kind(folder) == "directory", "REHOME_UNSAFE_SOURCE_CONTENT")
        for child in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
            tp = kind(child)
            guard(tp in ("directory", "file"), "REHOME_UNSAFE_SOURCE_CONTENT")
            rel = child.relative_to(root).as_posix()
            # A nested linked repository may hold an external worktree
            # pointer. Renaming its parent would break Git registration.
            guard(not (child.name.casefold() == ".git" and child.parent != root),
                  "REHOME_NESTED_GIT_METADATA_BLOCKED")
            if ignore_git_pointer and child.parent == root and child.name == ".git":
                guard(tp == "file", "REHOME_WORKTREE_GIT_MARKER_INVALID")
                continue  # git worktree move legitimately rewrites its .git pointer
            if tp == "directory":
                digest.update(("D:"+rel+"\n").encode("utf-8"))
                stack.append(child)
            else:
                files += 1
                size = child.stat().st_size
                total_bytes += size
                digest.update(("F:"+rel+":"+str(size)+"\n").encode("utf-8"))
                with child.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024*1024), b""):
                        digest.update(block)
    return {"files": files, "bytes": total_bytes, "sha256": digest.hexdigest()}


def ensure_parent(project, target):
    item = target.parent
    while item != project:
        guard(project in item.parents, "REHOME_TARGET_OUTSIDE_PROJECT")
        guard(kind(item) in ("directory", "missing"),
              "REHOME_TARGET_PARENT_UNSAFE")
        item = item.parent


def classify(project, source, registered):
    if source.resolve(strict=True) in registered:
        guard(kind(source/".git") == "file",
              "REHOME_WORKTREE_GIT_MARKER_INVALID")
        return "REGISTERED_GIT_WORKTREE"
    marker = source/".git"
    if kind(marker) != "missing":
        guard(kind(marker) == "directory",
              "REHOME_UNREGISTERED_GIT_POINTER_BLOCKED")
        actual = Path(git(source, "rev-parse", "--show-toplevel")).resolve()
        guard(actual == source.resolve(), "REHOME_INDEPENDENT_GIT_ROOT_INVALID")
        # A genuine independent repository is relocatable as a directory,
        # but an origin explicitly pointing to another repository is not.
        p = subprocess.run(["git", "-C", str(source), "remote", "get-url", "origin"],
                           check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode == 0:
            orig = p.stdout.decode("utf-8", errors="strict").strip().lower().replace("\\","/")
            # Require the actual CrazyA1ice owner, not another repo with
            # the same terminal project name.
            guard(orig.endswith("/crazya1ice/astockdatatools.git") or
                  orig.endswith("/crazya1ice/astockdatatools") or
                  orig.endswith(":crazya1ice/astockdatatools.git") or
                  orig.endswith(":crazya1ice/astockdatatools"),
                  "REHOME_INDEPENDENT_REMOTE_OWNER_MISMATCH")
        elif source.name not in (
            "AStockDataTools-ManualBackup", "AStockDataTools-ScheduleBackup",
            "AStockDataTools-UntrackedBackup"):
            raise ValueError("REHOME_UNKNOWN_INDEPENDENT_CLONE_OWNER")
        return "INDEPENDENT_GIT_BACKUP"
    return "PROJECT_SCRATCH_OR_BACKUP"


def local_exclude(project):
    """Only edit the owning repository's untracked .git/info/exclude."""
    file = project/".git"/"info"/"exclude"
    guard(kind(file) in ("file", "missing"), "REHOME_GIT_EXCLUDE_UNSAFE")
    before = file.read_bytes() if file.exists() else b""
    lines = set(before.splitlines())
    added = [line for line in (b"/worktrees/", b"/.local/")
             if line not in lines]
    if not added:
        return
    with file.open("ab") as stream:
        if before and not before.endswith((b"\r", b"\n")):
            stream.write(b"\n")
        for line in added:
            stream.write(line + b"\n")
        stream.flush()
        os.fsync(stream.fileno())


def inventory(root):
    guard(kind(root) == "directory", "REHOME_WORKSPACE_ROOT_UNSAFE")
    root = root.resolve(strict=True)
    project = root/OWNER
    guard(kind(project) == "directory" and
          kind(project/".git") == "directory" and
          kind(project/".git"/"info") == "directory",
          "REHOME_MAIN_PROJECT_NOT_SAFE")
    guard(project.resolve(strict=True) in worktrees(project),
          "REHOME_MAIN_PROJECT_GIT_UNREGISTERED")
    registered = worktrees(project)
    moves, already = [], []
    for name in KNOWN:
        src = root/name
        plain = project/".local"/"root-siblings"/name
        linked = project/"worktrees"/name
        ensure_parent(project, plain)
        ensure_parent(project, linked)
        if kind(src) == "missing":
            guard(not (kind(plain) != "missing" and kind(linked) != "missing"),
                  "REHOME_DUPLICATE_EXISTING_DESTINATIONS")
            present = plain if kind(plain) != "missing" else linked
            if kind(present) != "missing":
                guard(kind(present) == "directory", "REHOME_EXISTING_DESTINATION_UNSAFE")
                already.append(name)
            continue
        guard(kind(src) == "directory" and src.resolve(strict=True).parent == root,
              "REHOME_SOURCE_UNSAFE")
        tp = classify(project, src, registered)
        dest = linked if tp == "REGISTERED_GIT_WORKTREE" else plain
        guard(kind(dest) == "missing", "REHOME_DESTINATION_ALREADY_EXISTS")
        proof = tree_hash(src, ignore_git_pointer=tp == "REGISTERED_GIT_WORKTREE")
        moves.append((src, dest, tp, proof))
    remaining_unclassified = sorted(
        p.name for p in root.iterdir()
        if kind(p) == "directory" and p.name.casefold().startswith("astockdatatools-")
        and p.name not in KNOWN
    )
    return project, moves, already, remaining_unclassified


def run(root, *, apply=False, emit=print):
    project, moves, already, unknown = inventory(Path(root))
    report_items = []
    for src, dest, tp, proof in moves:
        guard(tree_hash(src, ignore_git_pointer=tp == "REGISTERED_GIT_WORKTREE") ==
              proof, "REHOME_SOURCE_CHANGED_AFTER_PREFLIGHT")
        if apply:
            ensure_parent(project, dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            guard(kind(dest.parent) == "directory" and kind(dest) == "missing",
                  "REHOME_DESTINATION_ALREADY_EXISTS")
            original_head = git(project, "rev-parse", "HEAD")
            local_exclude(project)
            if tp == "REGISTERED_GIT_WORKTREE":
                git(project, "worktree", "move", str(src), str(dest))
                guard(dest.resolve(strict=True) in worktrees(project),
                      "REHOME_GIT_POSTMOVE_REGISTRATION_FAILED")
            else:
                src.rename(dest)
                if tp == "INDEPENDENT_GIT_BACKUP":
                    guard(Path(git(dest, "rev-parse", "--show-toplevel")).resolve()
                          == dest.resolve(), "REHOME_INDEPENDENT_GIT_POSTMOVE_FAILED")
            guard(kind(src) == "missing" and kind(dest) == "directory"
                  and tree_hash(dest, ignore_git_pointer=tp == "REGISTERED_GIT_WORKTREE") ==
                  proof and git(project, "rev-parse", "HEAD") == original_head,
                  "REHOME_CONTENT_OR_HEAD_POSTMOVE_MISMATCH")
        report_items.append({"name": src.name, "kind": tp,
                             "dest": str(dest), **proof})
    report = {"format": FORMAT,
              "status": "PROJECT_ROOT_REHOME_COMPLETED" if apply else
                        "PROJECT_ROOT_REHOME_PLAN_ONLY",
              "project": OWNER, "known_inventory_size": len(KNOWN),
              "planned": [] if apply else report_items,
              "moved": report_items if apply else [],
              "moved_count": len(moves) if apply else 0,
              "already_moved": already,
              "unclassified_root_siblings_not_touched": unknown,
              "root_remaining_known_siblings": [
                  name for name in KNOWN if kind(Path(root)/name) != "missing"],
              "unrelated_projects_touched": False,
              "market_dat_or_legacy_month_written": False,
              "deleted_files": 0}
    emit("ASTOCK_ROOT_REHOME=" + json.dumps(report, ensure_ascii=False,
                                           sort_keys=True))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(r"D:\ChatGPT"))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    try:
        run(args.root, apply=args.apply)
        return 0
    except Exception as exc:
        value = str(exc)
        reason = (value if type(exc) is ValueError
                  and value.startswith("REHOME_") else "REHOME_UNKNOWN_ERROR")
        print(json.dumps({"status": "ASTOCK_PROJECT_ROOT_REHOME_REVIEW_REQUIRED",
                          "reason": reason, "deleted_files": 0,
                          "unrelated_projects_touched": False},
                         sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
