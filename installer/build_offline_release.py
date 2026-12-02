"""Assemble the verifiable payload consumed by the per-user Windows installer.

The script never downloads packages: callers must provide an already-prepared
portable CPU runtime. This makes the eventual Setup.exe genuinely offline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "plugin" / "spot6_cage_detection" / "core"))
import pe_imports  # noqa: E402
import release  # noqa: E402
import release_contract  # noqa: E402

DEFAULT_VCRUNTIME_SOURCE = ROOT / "installer" / "toolchain" / "vcruntime-x64"
CPU_RUNTIME_PROBE_TIMEOUT_SECONDS = 180

# Visual C++ runtime. Windows does not ship these; torch, torchvision and
# opencv import them, so an offline release has to carry its own copies next to
# python.exe where the loader looks first.
VCRUNTIME_FILES = (
    "concrt140.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll",
    "msvcp140_codecvt_ids.dll",
    "vcomp140.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "vcruntime140_threads.dll",
)

# C++ headers for building torch extensions: 9412 files and 65 MB that no
# inference path reads. Dropping them keeps every extracted path clear of the
# 260-character limit and nearly halves the SHA-256 verification pass.
# torch/include is 9412 C++ headers only a compiler reads, and pkg_resources/tests
# holds the five longest paths in the runtime. Neither is reachable at inference time.
RUNTIME_PRUNE = (
    Path("Lib") / "site-packages" / "torch" / "include",
    Path("Lib") / "site-packages" / "pkg_resources" / "tests",
)


class ReleaseBuildError(RuntimeError):
    """A supplied model/runtime is not suitable for an offline release."""


def _git_output(repo: Path, *arguments: str) -> str:
    process = subprocess.Popen(
        ["git", "-C", str(repo), *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    stdout, stderr = process.communicate()
    if process.returncode != 0:
        raise subprocess.CalledProcessError(
            process.returncode, process.args, output=stdout, stderr=stderr
        )
    return stdout


def build_provenance(repo: Path, allow_dirty: bool = False) -> dict[str, object]:
    repo = Path(repo).resolve()
    if not (repo / ".git").exists():
        raise ReleaseBuildError(f"Git metadata khong ton tai trong: {repo}")
    try:
        git_sha = _git_output(repo, "rev-parse", "HEAD").strip()
        status = _git_output(repo, "status", "--porcelain", "--untracked-files=all")
        tracked = _git_output(repo, "ls-files", "-z")
        untracked = _git_output(repo, "ls-files", "--others", "--exclude-standard", "-z")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseBuildError(f"Khong doc duoc provenance Git: {exc}") from exc
    tree_hash = hashlib.sha256()
    # Include non-ignored files copied from Drive even before they are added to Git.
    source_paths = {
        relative
        for relative in (tracked + "\0" + untracked).split("\0")
        if relative
    }
    for relative in sorted(source_paths):
        source = repo / Path(relative)
        if not source.is_file():
            continue
        tree_hash.update(relative.replace("\\", "/").encode("utf-8"))
        tree_hash.update(b"\0")
        tree_hash.update(hashlib.sha256(source.read_bytes()).hexdigest().encode("ascii"))
        tree_hash.update(b"\n")
    provenance = {
        "git_sha": git_sha,
        "git_dirty": bool(status.strip()),
        "allow_dirty": bool(allow_dirty),
        "built_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "builder_host": socket.gethostname(),
        "source_tree_sha256": tree_hash.hexdigest(),
    }
    require_clean_tree(provenance, allow_dirty=allow_dirty)
    return provenance


def require_clean_tree(provenance: dict[str, object], allow_dirty: bool = False) -> None:
    if bool(provenance.get("git_dirty")) and not allow_dirty:
        raise ReleaseBuildError("Git tree dang thay doi; dung --allow-dirty de xay dung co chu y.")


@dataclass(frozen=True)
class ReleaseBuildResult:
    root: Path
    edition: str
    payload_data: Path
    payload_plugin: Path
    recovery_data: Path
    recovery_plugin: Path
    manifest_path: Path


def _require_file(path: Path, label: str) -> Path:
    candidate = Path(path)
    if not candidate.is_file():
        raise ReleaseBuildError(f"{label} khong ton tai: {candidate}")
    return candidate


_IGNORE_PATTERNS = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    ".pytest_cache",
    ".ruff_cache",
    "desktop.ini",
)


def _copytree(source: Path, destination: Path, skip: tuple[Path, ...] = ()) -> None:
    """Copy a tree, never copying `skip` paths so nothing has to be deleted after.

    Deleting from a freshly written tree loses races against antivirus scans
    (WinError 5), so unwanted directories are dropped during the walk instead.
    """
    rules = [(Path(relative).parent.parts, Path(relative).name) for relative in skip]

    def ignore(directory: str, names: list[str]) -> set[str]:
        ignored = set(_IGNORE_PATTERNS(directory, names))
        parts = Path(directory).parts
        for parent_parts, name in rules:
            if name in names and parts[len(parts) - len(parent_parts) :] == parent_parts:
                ignored.add(name)
        return ignored

    shutil.copytree(_filesystem_path(source), _filesystem_path(destination), ignore=ignore)


COMMON_PLUGIN_FILES = (
    "__init__.py",
    "metadata.txt",
    "plugin.py",
    "provider.py",
    "algorithms/__init__.py",
    "algorithms/base.py",
    "algorithms/alg01_preflight.py",
    "algorithms/alg04_raster_to_vector.py",
    "algorithms/alg05_split_area.py",
    "algorithms/alg06_smooth.py",
    "algorithms/alg07_bbox_label.py",
    "algorithms/alg08_export_qc.py",
    "algorithms/alg99_full_chain.py",
    "core/__init__.py",
    "core/env.py",
    "core/geometry.py",
    "core/geo_contract.py",
    "core/health.py",
    "core/params.py",
    "core/release.py",
    "core/release_contract.py",
    "core/raster_contract.py",
    "core/qc_matching.py",
    "core/install_identity.py",
)
TRADITIONAL_PLUGIN_FILES = COMMON_PLUGIN_FILES + ("algorithms/alg03_classify.py",)
AI_PLUGIN_FILES = COMMON_PLUGIN_FILES + (
    "algorithms/alg00_quick_run.py",
    "algorithms/alg02_detect.py",
    "core/layer_style.py",
    "core/ext/__init__.py",
    "core/ext/ext_detect.py",
)


def _identity_module(identity: dict[str, object]) -> str:
    values = {
        "PLUGIN_ID": identity["plugin_id"],
        "PROVIDER_ID": identity["provider_id"],
        "DATA_DIR_NAME": identity["data_dir_name"],
        "MENU_NAME": identity["menu_name"],
        "DISPLAY_NAME": identity["display_name"],
        "PARALLEL": bool(identity["parallel"]),
    }
    return (
        '"""Generated install identity for this SPOT6 release."""\n\n'
        + "\n".join(f"{key} = {value!r}" for key, value in values.items())
        + "\n"
    )


def _copy_plugin(
    source: Path, destination: Path, edition: str, identity: dict[str, object]
) -> None:
    """Copy only the product code required by one installed edition."""
    files = (
        TRADITIONAL_PLUGIN_FILES
        if edition == release_contract.EDITION_TRADITIONAL
        else AI_PLUGIN_FILES
    )
    missing = [relative for relative in files if not (source / relative).is_file()]
    if missing:
        raise ReleaseBuildError(
            "Plugin source khong day du cho edition "
            f"{edition!r}; thieu: " + ", ".join(missing)
        )
    for relative in files:
        source_file = source / relative
        destination_file = destination / relative
        destination_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, destination_file)

    metadata = destination / "metadata.txt"
    identity_path = destination / "core" / "install_identity.py"
    identity_path.parent.mkdir(parents=True, exist_ok=True)
    identity_path.write_text(_identity_module(identity), encoding="utf-8")
    if metadata.is_file() and edition == release_contract.EDITION_TRADITIONAL:
        lines = metadata.read_text(encoding="utf-8").splitlines()
        replacements = {
            "description": (
                "Nhan dien long be tu anh SPOT6 bang phan doan anh truyen thong "
                "(K-means), vector hoa va hau xu ly hinh hoc."
            ),
            "about": (
                "Bo cong cu Processing cho phuong phap xu ly anh truyen thong: "
                "kiem tra anh, K-means, raster phan doan sang vector, lam sach, "
                "gan nhan va xuat GPKG + QC. Ban nay chi xu ly anh bang "
                "phuong phap truyen thong."
            ),
            "tags": "aquaculture,cage,segmentation,spot6,kmeans,raster,vector",
        }
        updated = []
        for line in lines:
            key, separator, _value = line.partition("=")
            updated.append(
                f"{key}{separator}{replacements[key]}"
                if separator and key in replacements
                else line
            )
        metadata.write_text("\n".join(updated) + "\n", encoding="utf-8")
    if metadata.is_file() and bool(identity["parallel"]):
        lines = metadata.read_text(encoding="utf-8").splitlines()
        updated = []
        found = False
        for line in lines:
            key, separator, _value = line.partition("=")
            if separator and key == "name":
                updated.append(f"name={identity['display_name']}")
                found = True
            else:
                updated.append(line)
        if not found:
            updated.insert(0, f"name={identity['display_name']}")
        metadata.write_text("\n".join(updated) + "\n", encoding="utf-8")


def _filesystem_path(path: Path) -> str:
    """Return an absolute filesystem path, opting into Windows long-path I/O."""
    absolute = Path(path).resolve()
    if os.name != "nt":
        return str(absolute)
    value = str(absolute)
    if value.startswith("\\\\?\\"):
        return value
    if value.startswith("\\\\"):
        return "\\\\?\\UNC\\" + value.lstrip("\\")
    return "\\\\?\\" + value


def _runtime_python(runtime: Path) -> Path:
    for relative in (Path("python.exe"), Path("Scripts") / "python.exe"):
        candidate = runtime / relative
        if candidate.is_file():
            return candidate
    raise ReleaseBuildError(f"Runtime source khong co python.exe: {runtime}")


def _validate_cpu_runtime(runtime: Path) -> None:
    """Reject runtimes that cannot run this worker or contain CUDA PyTorch."""
    probe = (
        "import cv2, rasterio, shapely, torch, ultralytics; "
        "assert torch.version.cuda is None, 'CUDA-enabled torch build'; "
        "assert not torch.cuda.is_available(), 'CUDA is available'; "
        "print('cpu runtime ok')"
    )
    try:
        result = subprocess.run(
            [str(_runtime_python(runtime)), "-c", probe],
            capture_output=True,
            text=True,
            timeout=CPU_RUNTIME_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReleaseBuildError(f"Khong the kiem tra runtime CPU: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "khong ro loi").strip()
        raise ReleaseBuildError(f"Runtime khong dat yeu cau CPU-only: {detail}")


def _install_vcruntime(runtime_root: Path, source: Path) -> None:
    """Place the Visual C++ runtime beside python.exe for app-local loading."""
    if not source.is_dir():
        # Minimal test runtimes and already-self-contained runtimes need no
        # external VC++ source tree. Real PE imports are checked immediately
        # afterwards by _require_dll_closure; unresolved VC++ imports still
        # fail the build instead of silently producing a broken installer.
        unresolved = pe_imports.scan_unresolved(runtime_root)
        required_vcruntime = sorted(
            {
                name
                for names in unresolved.values()
                for name in names
                if name.casefold() in {item.casefold() for item in VCRUNTIME_FILES}
            }
        )
        if required_vcruntime:
            raise ReleaseBuildError(
                "Thieu VC++ runtime DLL trong runtime va khong co nguon bo sung: "
                + ", ".join(required_vcruntime)
            )
        return
    missing = [name for name in VCRUNTIME_FILES if not (source / name).is_file()]
    if missing:
        raise ReleaseBuildError(f"Thieu DLL VC++ runtime trong {source}: {', '.join(missing)}")
    for name in VCRUNTIME_FILES:
        shutil.copy2(source / name, runtime_root / name)


def _require_dll_closure(runtime_root: Path) -> None:
    """Refuse to ship a runtime that resolves an import off the build machine."""
    unresolved = pe_imports.scan_unresolved(runtime_root)
    if not unresolved:
        return
    detail = "; ".join(
        f"{path} -> {', '.join(names)}" for path, names in sorted(unresolved.items())[:10]
    )
    raise ReleaseBuildError(
        "Runtime phu thuoc DLL khong duoc dong goi (may trang se hong): " + detail
    )


def _model_metadata(model_json: Path, weights: Path) -> dict:
    try:
        document = json.loads(model_json.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseBuildError(f"Khong doc duoc model.json: {model_json}: {exc}") from exc
    model_id = document.get("model_version")
    preprocess = document.get("preprocess")
    if not isinstance(model_id, str) or not model_id:
        raise ReleaseBuildError("model.json thieu model_version")
    if not isinstance(preprocess, dict) or not isinstance(preprocess.get("normalize"), dict):
        raise ReleaseBuildError("model.json thieu preprocess contract")
    if str(preprocess.get("channel_order", "")).lower() != "bgr":
        raise ReleaseBuildError("model.json preprocess channel_order phai la 'bgr'")
    if str(preprocess.get("resample", "")) != "INTER_CUBIC":
        raise ReleaseBuildError("model.json preprocess resample phai la 'INTER_CUBIC'")
    try:
        if int(preprocess["out_size"]) <= 0:
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ReleaseBuildError("model.json preprocess out_size khong hop le") from exc
    return {
        "id": model_id,
        "weights": f"models/{model_id}/best.pt",
        "weights_sha256": release.sha256_file(weights),
        "preprocess": preprocess,
        "preprocess_id": document.get("preprocess_id"),
        "dataset_id": document.get("dataset_id"),
        "source_model_json": f"models/{model_id}/model.json",
    }


def assemble_release(
    *,
    output_dir: Path,
    plugin_source: Path,
    runtime_source: Path | None,
    weights: Path | None,
    model_json: Path | None,
    config: Path | None,
    edition: str = release_contract.EDITION_AI,
    release_id: str,
    status: str | None = None,
    release_status: str | None = None,
    model_validation_status: str | None = None,
    release_version: str | None = None,
    smoke_fixture: Path | None = None,
    vcruntime_source: Path = DEFAULT_VCRUNTIME_SOURCE,
    allow_dirty: bool = False,
    parallel: bool = False,
    online: bool = False,
) -> ReleaseBuildResult:
    """Create payload + recovery trees and one manifest shared by installer/QGIS.

    When `online` is set (AI only) the heavy CPU runtime is not bundled; the
    installer provisions it from PyPI at install time. The model, config and
    plugin are still shipped and verified.
    """
    provenance = build_provenance(ROOT, allow_dirty=allow_dirty)
    edition = release_contract.validate_edition(edition)
    identity = release_contract.identity_for_edition(edition, parallel=parallel)
    plugin_source = Path(plugin_source)
    if edition == release_contract.EDITION_AI:
        if weights is None or model_json is None or config is None:
            raise ReleaseBuildError("AI edition requires weights, model.json, and config")
        if online:
            runtime_source = None
        elif runtime_source is None:
            raise ReleaseBuildError("Offline AI edition requires a prepared runtime")
        else:
            runtime_source = Path(runtime_source)
        weights = _require_file(weights, "Weights")
        model_json = _require_file(model_json, "model.json")
        config = _require_file(config, "Config")
    else:
        runtime_source = None
        weights = None
        model_json = None
        config = None
    if smoke_fixture is not None:
        smoke_fixture = _require_file(smoke_fixture, "Smoke fixture")
    if not plugin_source.is_dir():
        raise ReleaseBuildError(f"Plugin source khong ton tai: {plugin_source}")
    if runtime_source is not None and not runtime_source.is_dir():
        raise ReleaseBuildError(f"Runtime source khong ton tai: {runtime_source}")
    model = _model_metadata(model_json, weights) if edition == release_contract.EDITION_AI else None
    if runtime_source is not None:
        _validate_cpu_runtime(runtime_source)

    output = Path(output_dir)
    if output.exists():
        raise ReleaseBuildError(
            f"Thu muc output da ton tai: {output}. Xoa/doi ten truoc khi build."
        )
    staging = output.with_name(f".{output.name}.{uuid.uuid4().hex}.staging")
    try:
        payload_data = staging / "payload" / "data"
        payload_plugin = staging / "payload" / "plugin" / str(identity["plugin_id"])
        payload_data.mkdir(parents=True)
        if edition == release_contract.EDITION_AI and runtime_source is not None:
            assert weights is not None and model_json is not None and config is not None
            payload_runtime = payload_data / "runtime"
            _copytree(runtime_source, payload_runtime, skip=RUNTIME_PRUNE)
            _install_vcruntime(payload_runtime, Path(vcruntime_source))
            # Prove the assembled copy still runs and owns every DLL it imports.
            _validate_cpu_runtime(payload_runtime)
            _require_dll_closure(payload_runtime)
        _copy_plugin(plugin_source, payload_plugin, edition, identity)
        managed_config = None
        if edition == release_contract.EDITION_AI:
            assert model is not None and weights is not None and model_json is not None and config is not None
            model_dir = payload_data / "models" / model["id"]
            model_dir.mkdir(parents=True)
            shutil.copy2(weights, model_dir / "best.pt")
            shutil.copy2(model_json, model_dir / "model.json")
            managed_config = payload_data / "managed" / "spot6_model.yaml"
            managed_config.parent.mkdir(parents=True)
            shutil.copy2(config, managed_config)
        installed_smoke_fixture = None
        if smoke_fixture is not None:
            installed_smoke_fixture = payload_data / "smoke" / smoke_fixture.name
            installed_smoke_fixture.parent.mkdir(parents=True)
            shutil.copy2(smoke_fixture, installed_smoke_fixture)

        manifest = release.create_release_manifest(
            release_id=release_id,
            status=status,
            release_status=release_status,
            model_validation_status=model_validation_status,
            release_version=release_version or release_contract.RELEASE_VERSION,
            model=model,
            edition=edition,
            author=release_contract.AUTHOR,
            plugin_version=release_contract.RELEASE_VERSION,
            managed_roots={"data": payload_data, "plugin": payload_plugin},
        )
        manifest.update(provenance)
        manifest["install_identity"] = identity
        if managed_config is not None:
            manifest["config"] = {
                "path": "managed/spot6_model.yaml",
                "sha256": release.sha256_file(managed_config),
            }
        if edition == release_contract.EDITION_AI:
            runtime_mode = "cpu-online" if online else "cpu-offline"
        else:
            runtime_mode = "qgis-host"
        manifest["distribution"] = {
            "platform": "windows-x64",
            "runtime": runtime_mode,
            "edition": edition,
        }
        if installed_smoke_fixture is not None:
            manifest["smoke_fixture"] = {
                "path": installed_smoke_fixture.relative_to(payload_data).as_posix(),
                "sha256": release.sha256_file(installed_smoke_fixture),
            }
        recovery_data = staging / "recovery" / "data"
        recovery_plugin = staging / "recovery" / "plugin"
        _copytree(payload_data, recovery_data)
        _copytree(payload_plugin, recovery_plugin)
        owned_files = {"release_manifest.json"}
        owned_files.update(
            path.relative_to(payload_data).as_posix()
            for path in payload_data.rglob("*")
            if path.is_file()
        )
        owned_files.update(
            "recovery/data/" + path.relative_to(recovery_data).as_posix()
            for path in recovery_data.rglob("*")
            if path.is_file()
        )
        owned_files.update(
            "recovery/plugin/" + path.relative_to(recovery_plugin).as_posix()
            for path in recovery_plugin.rglob("*")
            if path.is_file()
        )
        owned_files.update(
            f"installer/{name}"
            for name in (
                "install_profiles.ps1",
                "uninstall_profiles.ps1",
                "verify_install.py",
                "verify_install.ps1",
            )
        )
        if online:
            owned_files.update(
                {
                    "installer/online_runtime.ps1",
                    "installer/online_runtime.json",
                }
            )
        manifest["owned_files"] = sorted(owned_files)
        manifest_path = payload_data / "release_manifest.json"
        release.write_release_manifest(manifest_path, manifest)
        shutil.copy2(manifest_path, recovery_data / "release_manifest.json")
        staging.rename(output)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return ReleaseBuildResult(
        root=output,
        edition=edition,
        payload_data=output / "payload" / "data",
        payload_plugin=output / "payload" / "plugin" / str(identity["plugin_id"]),
        recovery_data=output / "recovery" / "data",
        recovery_plugin=output / "recovery" / "plugin",
        manifest_path=output / "payload" / "data" / "release_manifest.json",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble SPOT6 offline installer payload")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--runtime",
        required=False,
        type=Path,
        help="Portable CPU Python runtime with locked packages already installed",
    )
    parser.add_argument("--weights", required=False, type=Path)
    parser.add_argument("--model-json", required=False, type=Path)
    parser.add_argument("--config", required=False, type=Path)
    parser.add_argument("--smoke-fixture", required=False, type=Path)
    parser.add_argument(
        "--edition",
        choices=(release_contract.EDITION_TRADITIONAL, release_contract.EDITION_AI),
        default=release_contract.EDITION_AI,
    )
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--status", default=None, help="Legacy status alias")
    parser.add_argument("--release-status", default=None)
    parser.add_argument("--model-validation-status", default=None)
    parser.add_argument("--release-version", default=release_contract.RELEASE_VERSION)
    parser.add_argument(
        "--plugin-source", type=Path, default=ROOT / "plugin" / "spot6_cage_detection"
    )
    parser.add_argument("--vcruntime-source", type=Path, default=DEFAULT_VCRUNTIME_SOURCE)
    parser.add_argument("--allow-dirty", action="store_true", help="allow building from a dirty Git tree")
    parser.add_argument("--parallel", action="store_true", help="use a side-by-side plugin/install identity")
    parser.add_argument("--online", action="store_true", help="do not bundle the CPU runtime; provision it from PyPI at install time")
    args = parser.parse_args()
    result = assemble_release(
        output_dir=args.output,
        plugin_source=args.plugin_source,
        runtime_source=args.runtime,
        weights=args.weights,
        model_json=args.model_json,
        config=args.config,
        edition=args.edition,
        release_id=args.release_id,
        status=args.status,
        release_status=args.release_status,
        model_validation_status=args.model_validation_status,
        release_version=args.release_version,
        smoke_fixture=args.smoke_fixture,
        vcruntime_source=args.vcruntime_source,
        allow_dirty=args.allow_dirty,
        parallel=args.parallel,
        online=args.online,
    )
    print(
        json.dumps(
            {
                "release_root": str(result.root),
                "manifest": str(result.manifest_path),
                "payload_data": str(result.payload_data),
                "payload_plugin": str(result.payload_plugin),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
