"""Release integrity contract for the offline SPOT6 end-user package.

This module deliberately uses only the Python standard library so the QGIS
front-end can diagnose a damaged AI runtime before importing it.  The release
manifest contains hashes only for files owned by the product; user settings
and output directories are therefore never repaired or overwritten.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

SCHEMA_VERSION = 1
_LEGACY_MODEL_STATUSES = frozenset({"PILOT_UNVALIDATED", "NOT_APPLICABLE"})


class ReleaseManifestError(ValueError):
    """The release manifest is malformed or unsafe to use."""


class RepairError(RuntimeError):
    """The recovery source is not trustworthy enough to repair from."""


@dataclass(frozen=True, order=True)
class IntegrityIssue:
    root: str
    relative_path: str
    reason: str


@dataclass(frozen=True)
class RepairResult:
    repaired: list[str]
    restart_required: bool


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "." in path.parts:
        raise ReleaseManifestError(f"managed file must be a safe relative path: {value!r}")
    return path


def _safe_join(root: Path, relative_path: str) -> Path:
    relative = _safe_relative_path(relative_path)
    return Path(root).joinpath(*relative.parts)


def _validate_hash(value: object, label: str) -> None:
    if not isinstance(value, str) or len(value) != 64:
        raise ReleaseManifestError(f"invalid sha256 for {label}")
    try:
        int(value, 16)
    except ValueError as exc:
        raise ReleaseManifestError(f"invalid sha256 for {label}") from exc


def validate_release_manifest(manifest: Mapping[str, object]) -> None:
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ReleaseManifestError("unsupported release manifest schema_version")
    if not isinstance(manifest.get("release_id"), str) or not manifest["release_id"]:
        raise ReleaseManifestError("release manifest missing release_id")
    release_status = manifest.get("release_status", manifest.get("status"))
    if not isinstance(release_status, str) or not release_status.strip():
        raise ReleaseManifestError("release manifest missing release_status")
    if "status" in manifest and str(manifest["status"]) != release_status:
        raise ReleaseManifestError("release manifest status aliases disagree")
    if "release_version" in manifest and (
        not isinstance(manifest["release_version"], str)
        or not manifest["release_version"].strip()
    ):
        raise ReleaseManifestError("release manifest has invalid release_version")
    if "model_validation_status" in manifest and (
        not isinstance(manifest["model_validation_status"], str)
        or not manifest["model_validation_status"].strip()
    ):
        raise ReleaseManifestError("release manifest has invalid model_validation_status")
    owned_files = manifest.get("owned_files")
    if owned_files is not None:
        if not isinstance(owned_files, list):
            raise ReleaseManifestError("release manifest owned_files must be a list")
        for relative_path in owned_files:
            if not isinstance(relative_path, str):
                raise ReleaseManifestError("owned file path must be text")
            _safe_relative_path(relative_path)
    edition = str(manifest.get("edition", "ai")).strip().lower()
    if edition not in {"traditional", "ai", "development"}:
        raise ReleaseManifestError(f"unknown release edition: {edition!r}")
    model = manifest.get("model")
    if edition == "traditional":
        if model is not None:
            raise ReleaseManifestError("traditional release must not contain a model")
    elif not isinstance(model, Mapping) or not isinstance(model.get("id"), str):
        raise ReleaseManifestError("release manifest missing model.id")
    files = manifest.get("managed_files")
    if not isinstance(files, Mapping):
        raise ReleaseManifestError("release manifest missing managed_files")
    for root_name, root_files in files.items():
        if not isinstance(root_name, str) or not root_name:
            raise ReleaseManifestError("managed root must have a name")
        if not isinstance(root_files, Mapping):
            raise ReleaseManifestError(f"managed root {root_name!r} must contain file hashes")
        for relative_path, digest in root_files.items():
            if not isinstance(relative_path, str):
                raise ReleaseManifestError("managed file path must be text")
            _safe_relative_path(relative_path)
            _validate_hash(digest, f"{root_name}/{relative_path}")


# Tooling junk the recovery/install copy drops (see build_offline_release._copytree).
# Keep in step with that ignore set so the manifest never lists a file the install omits.
_MANAGED_JUNK_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})
_MANAGED_JUNK_DIRS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache"})


def _is_managed_junk(relative: Path) -> bool:
    parts = relative.parts
    if any(part.lower() in _MANAGED_JUNK_DIRS for part in parts[:-1]):
        return True
    name = parts[-1].lower()
    return name in _MANAGED_JUNK_NAMES or name.endswith((".pyc", ".pyo"))


def create_release_manifest(
    *,
    release_id: str,
    model: Mapping[str, object] | None,
    managed_roots: Mapping[str, Path],
    edition: str = "ai",
    author: str | None = None,
    plugin_version: str | None = None,
    status: str | None = None,
    release_version: str | None = None,
    release_status: str | None = None,
    model_validation_status: str | None = None,
) -> dict:
    """Create a deterministic manifest from the known-good release staging tree."""
    if not release_id:
        raise ReleaseManifestError("release_id is required")
    edition = str(edition).strip().lower()
    if edition not in {"traditional", "ai", "development"}:
        raise ReleaseManifestError(f"unknown release edition: {edition!r}")
    if edition == "traditional":
        if model is not None:
            raise ReleaseManifestError("traditional release must not contain a model")
    elif not isinstance(model, Mapping) or not isinstance(model.get("id"), str) or not model["id"]:
        raise ReleaseManifestError("model.id is required")
    legacy_status = str(status).strip() if status is not None else ""
    if release_status is None:
        if legacy_status in _LEGACY_MODEL_STATUSES:
            software_status = "RELEASE_CANDIDATE"
        else:
            software_status = legacy_status or "RELEASE_CANDIDATE"
    else:
        software_status = str(release_status).strip()
    if not software_status:
        raise ReleaseManifestError("release_status is required")
    if model_validation_status is None:
        if edition == "traditional":
            validation_status = "NOT_APPLICABLE"
        elif legacy_status in _LEGACY_MODEL_STATUSES:
            validation_status = legacy_status
        else:
            validation_status = "PILOT_UNVALIDATED"
    else:
        validation_status = str(model_validation_status).strip()
    if not validation_status:
        raise ReleaseManifestError("model_validation_status is required")
    managed_files: dict[str, dict[str, str]] = {}
    for root_name, root_path in sorted(managed_roots.items()):
        root = Path(root_path)
        if not root.is_dir():
            raise ReleaseManifestError(f"managed root does not exist: {root_name}={root}")
        entries: dict[str, str] = {}
        for path in sorted(item for item in root.rglob("*") if item.is_file()):
            # The recovery/install copy strips tooling junk (desktop.ini injected
            # by cloud-sync clients, __pycache__, *.pyc). If the manifest hashed
            # them, post-install verification would demand files the install can
            # never contain, so the walk must skip exactly what the copy skips.
            if _is_managed_junk(path.relative_to(root)):
                continue
            relative = path.relative_to(root).as_posix()
            entries[relative] = sha256_file(path)
        managed_files[root_name] = entries
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "release_id": release_id,
        "release_status": software_status,
        "model_validation_status": validation_status,
        # Kept as a read-only compatibility alias for older installed code.
        "status": software_status,
        "model": dict(model) if isinstance(model, Mapping) else None,
        "edition": edition,
        "managed_files": managed_files,
    }
    if release_version is not None:
        manifest["release_version"] = str(release_version)
    if author is not None:
        manifest["author"] = str(author)
    if plugin_version is not None:
        manifest["plugin_version"] = str(plugin_version)
    validate_release_manifest(manifest)
    return manifest


def write_release_manifest(path: Path, manifest: Mapping[str, object]) -> None:
    validate_release_manifest(manifest)
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, output)
    finally:
        if temporary.exists():
            temporary.unlink()


def load_release_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseManifestError(f"cannot read release manifest {path}: {exc}") from exc
    validate_release_manifest(manifest)
    return manifest


def verify_release(
    manifest: Mapping[str, object], roots: Mapping[str, Path]
) -> list[IntegrityIssue]:
    """Return every missing or modified product-owned file in deterministic order."""
    validate_release_manifest(manifest)
    issues: list[IntegrityIssue] = []
    managed_files = manifest["managed_files"]
    assert isinstance(managed_files, Mapping)
    for root_name in sorted(managed_files):
        root = roots.get(root_name)
        if root is None:
            raise ReleaseManifestError(f"missing installed root mapping for {root_name!r}")
        root_files = managed_files[root_name]
        assert isinstance(root_files, Mapping)
        for relative_path in sorted(root_files):
            expected = root_files[relative_path]
            target = _safe_join(Path(root), str(relative_path))
            if not target.is_file():
                issues.append(IntegrityIssue(str(root_name), str(relative_path), "missing"))
            elif sha256_file(target) != expected:
                issues.append(IntegrityIssue(str(root_name), str(relative_path), "sha256_mismatch"))
    return issues


def repair_release(
    manifest: Mapping[str, object],
    *,
    installed_roots: Mapping[str, Path],
    recovery_roots: Mapping[str, Path],
) -> RepairResult:
    """Repair invalid product files from a verified cache, never user-owned files.

    All recovery sources are checked before the first installed file is
    replaced, preventing a corrupt cache from making a damaged installation
    worse.  Each individual replacement uses ``os.replace``.
    """
    issues = verify_release(manifest, installed_roots)
    if not issues:
        return RepairResult([], False)

    managed_files = manifest["managed_files"]
    assert isinstance(managed_files, Mapping)
    sources: list[tuple[IntegrityIssue, Path, Path]] = []
    for issue in issues:
        recovery_root = recovery_roots.get(issue.root)
        if recovery_root is None:
            raise RepairError(f"Recovery cache has no root for {issue.root!r}")
        source = _safe_join(Path(recovery_root), issue.relative_path)
        expected = managed_files[issue.root][issue.relative_path]
        if not source.is_file() or sha256_file(source) != expected:
            raise RepairError(f"Recovery cache is invalid for {issue.root}/{issue.relative_path}")
        destination = _safe_join(Path(installed_roots[issue.root]), issue.relative_path)
        sources.append((issue, source, destination))

    repaired: list[str] = []
    for issue, source, destination in sources:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.repair")
        try:
            shutil.copy2(source, temporary)
            if sha256_file(temporary) != sha256_file(source):
                raise RepairError(
                    f"Temporary repair copy failed for {issue.root}/{issue.relative_path}"
                )
            os.replace(temporary, destination)
        finally:
            if temporary.exists():
                temporary.unlink()
        repaired.append(f"{issue.root}/{issue.relative_path}")
    return RepairResult(repaired, any(issue.root == "plugin" for issue in issues))
