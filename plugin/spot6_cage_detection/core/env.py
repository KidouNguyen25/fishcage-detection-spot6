"""Moi truong AI tu chu cho goi SPOT6 offline.

QGIS chi dieu phoi; Python CPU, dependencies va model phat hanh nam trong
``%LOCALAPPDATA%\\SPOT6CageDetection``. Khong dung chung runtime/checkpoint hay
duong dan voi plugin khac.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

from . import install_identity, release


def _local_base() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share"))


def tool_data_dir() -> Path:
    override = os.environ.get("SPOT6_CAGE_DATA_DIR")
    d = Path(override) if override else _local_base() / install_identity.DATA_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def config_path() -> Path:
    return tool_data_dir() / "config.json"


def release_manifest_path() -> Path:
    return tool_data_dir() / "release_manifest.json"


def installed_release_present() -> bool:
    """Recognize an installed release even when its primary manifest needs repair."""
    data = tool_data_dir()
    return (data / "release_manifest.json").is_file() or (
        data / "recovery" / "data" / "release_manifest.json"
    ).is_file()


def release_edition() -> str:
    """Return the installed edition, or the full contract in a source tree."""
    from . import release_contract

    override = os.environ.get("SPOT6_CAGE_EDITION")
    if override:
        try:
            return release_contract.validate_edition(override)
        except ValueError as exc:
            raise ConfigurationError(str(exc)) from exc
    manifest = load_release_manifest()
    if manifest is None:
        return release_contract.EDITION_DEVELOPMENT
    try:
        return release_contract.validate_edition(
            str(manifest.get("edition", release_contract.EDITION_DEVELOPMENT))
        )
    except ValueError as exc:
        raise ConfigurationError(str(exc)) from exc


class ConfigurationError(RuntimeError):
    """config.json ton tai nhung khong doc duoc - phai bao, khong duoc coi la 'chua cau hinh'."""


def _read_json(path: Path) -> dict:
    """File hong bao loi ro. Truoc day tra {} nen mat cau hinh ma khong ai biet."""
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        raise ConfigurationError(f"Khong doc duoc {path}: {exc}") from exc


def load_config() -> dict:
    """Chi doc thiet lap rieng cua nguoi dung, khong doc plugin khac."""
    override = os.environ.get("SPOT6_CAGE_CONFIG")
    return _read_json(Path(override)) if override else _read_json(config_path())


def load_release_manifest() -> dict | None:
    path = release_manifest_path()
    if not path.exists():
        return None
    try:
        return release.load_release_manifest(path)
    except release.ReleaseManifestError as exc:
        raise ConfigurationError(f"Khong doc duoc release manifest {path}: {exc}") from exc


def release_provenance() -> dict:
    """Stable release/model identifiers suitable for every output manifest."""
    manifest = load_release_manifest()
    if manifest is None:
        return {
            "release_id": "DEVELOPER_TREE",
            "release_version": None,
            "release_status": "UNPACKAGED",
            "model_validation_status": "NOT_APPLICABLE",
            "model_id": None,
            "weights_sha256": None,
            "preprocess_id": None,
        }
    model = manifest.get("model")
    if not isinstance(model, dict):
        model = {}
    return {
        "release_id": str(manifest["release_id"]),
        "release_version": manifest.get("release_version"),
        "release_status": str(manifest.get("release_status", manifest.get("status", "UNVERIFIED"))),
        "model_validation_status": str(
            manifest.get(
                "model_validation_status",
                "NOT_APPLICABLE" if str(manifest.get("edition", "ai")) == "traditional" else "PILOT_UNVALIDATED",
            )
        ),
        "edition": str(manifest.get("edition", "ai")),
        "model_id": model.get("id"),
        "weights_sha256": model.get("weights_sha256"),
        "preprocess_id": model.get("preprocess_id"),
    }


def _release_path(relative_path: str) -> Path:
    try:
        return tool_data_dir().joinpath(*release._safe_relative_path(relative_path).parts)
    except release.ReleaseManifestError as exc:
        raise ConfigurationError(f"Duong dan trong release manifest khong hop le: {exc}") from exc


def plugin_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def default_weights() -> Path | None:
    """Weights phat hanh da khoa; khong fallback sang plugin/duong dan ben ngoai."""
    manifest = load_release_manifest()
    if manifest is None:
        cand = plugin_dir() / "models" / "best.pt"  # developer-tree fallback only
        return cand if cand.is_file() else None
    model = manifest["model"]
    assert isinstance(model, dict)
    relative = str(model.get("weights") or f"models/{model['id']}/best.pt")
    weights = _release_path(relative)
    if not weights.is_file():
        raise ConfigurationError(
            f"Khong tim thay model phat hanh: {weights}. Mo 'Suc khoe & Sua chua' de khoi phuc."
        )
    return weights


def resolve_inference_weights(
    requested: str | Path | None, recorded: str | Path | None
) -> Path | None:
    """Resolve a model without allowing an installed release to impersonate another one."""
    manifest = load_release_manifest()
    if manifest is not None:
        released = default_weights()
        assert released is not None
        released_path = os.path.normcase(str(released.resolve()))
        for candidate in (requested, recorded):
            if not candidate:
                continue
            candidate_path = os.path.normcase(str(Path(candidate).resolve()))
            if candidate_path != released_path:
                raise ConfigurationError(
                    "Ban phat hanh da khoa weights theo manifest; khong chay weights ben ngoai."
                )
        return released

    for candidate in (requested, recorded):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return default_weights()


def _venv_python_names():
    """Ho tro layout runtime co interpreter o Scripts/ hoac bin/."""
    return (Path("Scripts") / "python.exe", Path("bin") / "python3", Path("bin") / "python")


def venv_python() -> Path | None:
    manifest = load_release_manifest()
    if manifest is not None:
        runtime = tool_data_dir() / "runtime"
        for rel in (Path("python.exe"), *_venv_python_names()):
            local = runtime / rel
            if local.is_file():
                return local
        raise ConfigurationError(
            f"Khong tim thay runtime AI phat hanh trong {runtime}. Mo 'Suc khoe & Sua chua' de khoi phuc."
        )
    return None


def clean_subprocess_env() -> dict:
    """Moi truong sach cho runtime ngoai QGIS: bo bien QGIS de khong pha import."""
    e = dict(os.environ)
    for key in (
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "PYTHONUTF8",
        "GDAL_DATA",
        "GDAL_DRIVER_PATH",
        "PROJ_LIB",
        "PROJ_DATA",
        "QGIS_PREFIX_PATH",
        "QT_PLUGIN_PATH",
    ):
        e.pop(key, None)
    e["PYTHONIOENCODING"] = "utf-8"
    e["PYTHONUNBUFFERED"] = "1"
    return e


def _stop_external_process(proc: subprocess.Popen) -> None:
    """Terminate a worker gracefully, then kill it if it ignores termination."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)


def run_external(
    python_exe,
    script: Path,
    args: list,
    feedback=None,
    cwd: Path | None = None,
    timeout_seconds: float = 6 * 60 * 60,
) -> int:
    """Run the isolated AI worker with responsive cancellation and a hard timeout.

    Return -1 when cancelled and -2 when the worker exceeds its time budget.
    """
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be greater than zero")
    cmd = [str(python_exe), "-u", str(script)] + [str(a) for a in args]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd) if cwd else None,
        env=clean_subprocess_env(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    lines: queue.Queue = queue.Queue()

    def _pump(stream):
        try:
            for raw in stream:
                lines.put(raw)
        finally:
            stream.close()
            lines.put(None)

    reader = threading.Thread(target=_pump, args=(proc.stdout,), daemon=True)
    reader.start()
    started = time.monotonic()

    try:
        while True:
            try:
                raw = lines.get(timeout=0.2)
            except queue.Empty:
                if feedback is not None and feedback.isCanceled():
                    _stop_external_process(proc)
                    return -1
                if time.monotonic() - started >= timeout_seconds:
                    _stop_external_process(proc)
                    return -2
                continue

            if raw is None:
                break
            line = raw.rstrip()
            if not line or feedback is None:
                continue
            if line.startswith("PROGRESS "):
                try:
                    feedback.setProgress(float(line.split()[1]))
                    continue
                except (ValueError, IndexError):
                    pass
            feedback.pushInfo(line)
            if feedback.isCanceled():
                _stop_external_process(proc)
                return -1

        remaining = max(0.1, timeout_seconds - (time.monotonic() - started))
        try:
            return proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            _stop_external_process(proc)
            return -2
    finally:
        reader.join(timeout=1)
