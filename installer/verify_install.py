"""Verify an installed SPOT6 release without importing QGIS or third-party packages.

The verifier is copied into the installed application, so it intentionally uses
only the Python standard library and validates every manifest path before I/O.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Mapping


class InstallVerificationError(RuntimeError):
    """The installed release or one of its QGIS profile copies is invalid."""


def _load_manifest(app_root: Path) -> dict:
    path = Path(app_root) / "release_manifest.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InstallVerificationError(f"Cannot read release manifest {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise InstallVerificationError("Release manifest must be a JSON object")
    release_id = document.get("release_id")
    if not isinstance(release_id, str) or not release_id.strip():
        raise InstallVerificationError("Release manifest is missing release_id")
    managed = document.get("managed_files")
    if not isinstance(managed, dict):
        raise InstallVerificationError("Release manifest is missing managed_files")
    return document


def _safe_child(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative.strip() or "\\x00" in relative:
        raise InstallVerificationError("Managed file path must be non-empty text")
    # Manifest paths are POSIX-only. Reject Windows separators, drive paths,
    # UNC roots and NTFS alternate data streams rather than normalizing them.
    if "\\" in relative or ":" in relative:
        raise InstallVerificationError(f"Unsafe managed file path: {relative!r}")
    posix = PurePosixPath(relative)
    windows = PureWindowsPath(relative)
    if (
        posix.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or any(part in {"", ".", ".."} for part in posix.parts)
    ):
        raise InstallVerificationError(f"Unsafe managed file path: {relative!r}")
    base = Path(root).resolve()
    target = base.joinpath(*posix.parts)
    try:
        target.resolve(strict=False).relative_to(base)
    except ValueError as exc:
        raise InstallVerificationError(f"Managed path escapes its root: {relative!r}") from exc
    return target


def _verify_managed_root(manifest: Mapping, root_name: str, root: Path) -> list[str]:
    managed = manifest.get("managed_files")
    entries = managed.get(root_name) if isinstance(managed, Mapping) else None
    if not isinstance(entries, Mapping):
        raise InstallVerificationError(f"Manifest is missing managed root: {root_name}")
    issues = []
    for relative, expected in sorted(entries.items()):
        target = _safe_child(root, relative)
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
            raise InstallVerificationError(f"Invalid SHA-256 for {root_name}/{relative}")
        if not target.is_file():
            issues.append(f"{root_name}/{relative}: missing")
            continue
        digest = hashlib.sha256()
        try:
            with target.open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
        except OSError as exc:
            issues.append(f"{root_name}/{relative}: unreadable ({exc})")
            continue
        if digest.hexdigest() != expected.lower():
            issues.append(f"{root_name}/{relative}: sha256_mismatch")
    return issues


def _plugin_id(manifest: Mapping) -> str:
    identity = manifest.get("install_identity")
    value = identity.get("plugin_id") if isinstance(identity, Mapping) else None
    plugin_id = str(value or "spot6_cage_detection")
    if not re.fullmatch(r"[a-z0-9_]+", plugin_id):
        raise InstallVerificationError(f"Invalid plugin_id: {plugin_id!r}")
    return plugin_id


def _plugin_enabled(ini_path: Path, plugin_id: str) -> bool:
    if not ini_path.is_file():
        return False
    section = ""
    try:
        lines = ini_path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().casefold()
            continue
        if section != "pythonplugins" or not stripped or stripped.startswith((";", "#")):
            continue
        key, separator, value = stripped.partition("=")
        if separator and key.strip().casefold() == plugin_id.casefold():
            return value.strip().casefold() in {"true", "1", "yes"}
    return False


def verify_data(app_root: Path) -> str:
    """Verify application-owned data files and return the installed release ID."""
    root = Path(app_root).resolve()
    manifest = _load_manifest(root)
    issues = _verify_managed_root(manifest, "data", root)
    if issues:
        raise InstallVerificationError("Installed data verification failed: " + "; ".join(issues))
    return str(manifest["release_id"])


def verify_profiles(app_root: Path, qgis_root: Path) -> list[str]:
    """Verify the plugin payload and enabled flag in every existing QGIS3/QGIS4 profile."""
    app = Path(app_root).resolve()
    qgis = Path(qgis_root).resolve()
    manifest = _load_manifest(app)
    plugin_id = _plugin_id(manifest)
    checked: list[str] = []
    issues: list[str] = []

    for family, ini_name in (("QGIS3", "QGIS3.ini"), ("QGIS4", "QGIS4.ini")):
        profiles_root = qgis / family / "profiles"
        if not profiles_root.is_dir():
            continue
        for profile in sorted(path for path in profiles_root.iterdir() if path.is_dir()):
            label = f"{family}/{profile.name}"
            plugin_root = profile / "python" / "plugins" / plugin_id
            issues.extend(
                f"{label}: {issue}"
                for issue in _verify_managed_root(manifest, "plugin", plugin_root)
            )
            ini_path = profile / "QGIS" / ini_name
            if not _plugin_enabled(ini_path, plugin_id):
                issues.append(f"{label}: plugin {plugin_id} is not enabled or {ini_name} is missing")
            checked.append(label)

    if not checked:
        raise InstallVerificationError(
            "No QGIS3/QGIS4 profiles found. Open QGIS once, close it, then run Setup again."
        )
    if issues:
        raise InstallVerificationError("QGIS profile verification failed: " + "; ".join(issues))
    return checked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify SPOT6 installed data and QGIS profiles.")
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--qgis-root", required=True, type=Path)
    arguments = parser.parse_args(argv)
    try:
        release_id = verify_data(arguments.data_root)
        profiles = verify_profiles(arguments.data_root, arguments.qgis_root)
    except InstallVerificationError as exc:
        parser.exit(1, f"SPOT6 verification failed: {exc}\\n")
    print(
        json.dumps(
            {"release_id": release_id, "profiles": profiles, "verified": True},
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
