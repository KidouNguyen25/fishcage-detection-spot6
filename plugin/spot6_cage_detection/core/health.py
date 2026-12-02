"""Health checking and safe repair for an installed offline release."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import release


class HealthError(RuntimeError):
    """The product cannot establish a trusted release/recovery contract."""


@dataclass(frozen=True)
class HealthReport:
    status: str
    release_id: str
    repaired: list[str]
    restart_required: bool


def _load_manifest(data_root: Path) -> tuple[dict, bool]:
    primary = Path(data_root) / "release_manifest.json"
    try:
        return release.load_release_manifest(primary), False
    except release.ReleaseManifestError as primary_error:
        recovery = Path(data_root) / "recovery" / "data" / "release_manifest.json"
        try:
            manifest = release.load_release_manifest(recovery)
        except release.ReleaseManifestError as recovery_error:
            raise HealthError(
                "Release manifest va recovery cache deu khong hop le. "
                "Chay lai Setup.exe o che do Repair. "
                f"Primary: {primary_error}; recovery: {recovery_error}"
            ) from recovery_error
        # The manifest itself cannot hash itself. Restore only after a valid recovery copy exists.
        release.write_release_manifest(primary, manifest)
        return manifest, True


def check_and_repair(data_root: Path, plugin_root: Path) -> HealthReport:
    """Verify managed files and automatically repair from the bundled recovery cache."""
    data = Path(data_root)
    plugin = Path(plugin_root)
    manifest, manifest_repaired = _load_manifest(data)
    installed = {"data": data, "plugin": plugin}
    issues = release.verify_release(manifest, installed)
    if not issues:
        repaired = ["data/release_manifest.json"] if manifest_repaired else []
        status = "REPAIRED" if manifest_repaired else "HEALTHY"
        return HealthReport(status, str(manifest["release_id"]), repaired, False)

    try:
        repaired = release.repair_release(
            manifest,
            installed_roots=installed,
            recovery_roots={
                "data": data / "recovery" / "data",
                "plugin": data / "recovery" / "plugin",
            },
        )
    except release.RepairError as exc:
        raise HealthError(
            "Khong the tu sua goi SPOT6 tu recovery cache. "
            "Chay lai Setup.exe o che do Repair. "
            f"Chi tiet: {exc}"
        ) from exc

    remaining = release.verify_release(manifest, installed)
    if remaining:
        raise HealthError(f"Repair khong hoan tat: {remaining}")
    status = "REPAIRED_RESTART_REQUIRED" if repaired.restart_required else "REPAIRED"
    repaired_paths = (["data/release_manifest.json"] if manifest_repaired else []) + repaired.repaired
    return HealthReport(status, str(manifest["release_id"]), repaired_paths, repaired.restart_required)
