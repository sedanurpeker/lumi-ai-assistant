"""
Shared allowlist/path-safety primitives, extracted from FileSearchTool
(Phase 6) so file.open / file.move / file.rename (Phase 9) reuse the
EXACT same security model rather than each reimplementing it slightly
differently. Every filesystem tool in this project resolves paths
through this module.

Security properties, enforced in code:
- A root is always chosen from a fixed set of known *keys* ("downloads",
  "documents") resolved server-side from configuration — the AI never
  supplies a raw filesystem path as a root.
- Every candidate path — whether it came from a prior tool result or was
  typed by the AI — is resolved with os.path.realpath() and checked to
  still be inside its allowed root's real path before being trusted.
  This blocks both ".."-style traversal and symlink escapes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional


@dataclass(frozen=True)
class AllowedRoot:
    key: str
    path: Path


class PathSecurityError(Exception):
    """Raised when a candidate path cannot be proven to stay inside an
    allowed root — traversal, symlink escape, or simply outside it."""


def default_allowed_roots() -> List[AllowedRoot]:
    home = Path.home()
    candidates = [
        AllowedRoot("downloads", home / "Downloads"),
        AllowedRoot("documents", home / "Documents"),
    ]
    return [r for r in candidates if r.path.is_dir()]


def real_root(root: AllowedRoot) -> str:
    return os.path.realpath(root.path)


def is_inside_root(real_path: str, allowed_real_root: str) -> bool:
    return real_path == allowed_real_root or real_path.startswith(allowed_real_root + os.sep)


def resolve_safe_path(root: AllowedRoot, candidate: str) -> str:
    """Resolves `candidate` (absolute or relative — either is accepted,
    since a candidate might be a raw filename the AI typed, or a full
    path copied from an earlier file.search result) against `root`, and
    returns the resolved real path ONLY if it stays inside the root.
    Raises PathSecurityError otherwise."""
    allowed_real_root = real_root(root)

    if os.path.isabs(candidate):
        real_candidate = os.path.realpath(candidate)
    else:
        real_candidate = os.path.realpath(os.path.join(allowed_real_root, candidate))

    if not is_inside_root(real_candidate, allowed_real_root):
        raise PathSecurityError(f"That path isn't inside the allowed '{root.key}' location.")

    return real_candidate


def safe_join_name(root: AllowedRoot, directory_real_path: str, filename: str) -> str:
    """Joins `filename` onto `directory_real_path` and verifies the
    result stays inside `root` — used for destination paths (move
    target, new name after rename) where the filename itself must not
    contain path separators that could escape the directory."""
    if os.sep in filename or (os.altsep and os.altsep in filename) or "/" in filename or "\\" in filename:
        raise PathSecurityError("A filename can't contain path separators.")

    candidate = os.path.join(directory_real_path, filename)
    return resolve_safe_path(root, candidate)


def find_root_containing(real_path: str, roots: List[AllowedRoot]) -> Optional[AllowedRoot]:
    for root in roots:
        if is_inside_root(real_path, real_root(root)):
            return root
    return None
