"""Regression tests for reproducible source provenance."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "installer"))

import build_offline_release as builder


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_provenance_hash_includes_untracked_drive_import_files(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*arguments):
        return builder.subprocess.run(
            ["git", "-C", str(repo), *arguments],
            check=True,
            stdout=builder.subprocess.PIPE,
            stderr=builder.subprocess.PIPE,
            text=True,
        )

    builder.subprocess.run(
        ["git", "init", str(repo)],
        check=True,
        stdout=builder.subprocess.PIPE,
        stderr=builder.subprocess.PIPE,
        text=True,
    )
    git("config", "user.name", "SPOT6 Test")
    git("config", "user.email", "spot6-test@example.invalid")
    _write(repo / "tracked.py", "TRACKED = True\n")
    git("add", "tracked.py")
    git("commit", "-m", "test baseline")

    imported_source = repo / "drive_imported.py"
    _write(imported_source, "VALUE = 1\n")
    first = builder.build_provenance(repo, allow_dirty=True)
    _write(imported_source, "VALUE = 2\n")
    second = builder.build_provenance(repo, allow_dirty=True)

    assert first["git_dirty"] is True
    assert first["source_tree_sha256"] != second["source_tree_sha256"]
