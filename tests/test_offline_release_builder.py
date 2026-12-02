"""Release builder contract for the single-file offline installer payload."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "installer"))
sys.path.insert(0, str(ROOT / "plugin" / "spot6_cage_detection" / "core"))

import build_offline_release as builder
import release


def _write(path: Path, body: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))


def _make_plugin_tree(plugin: Path, edition: str = "ai") -> Path:
    required = (
        builder.TRADITIONAL_PLUGIN_FILES
        if edition == "traditional"
        else builder.AI_PLUGIN_FILES
    )
    for relative in required:
        if relative == "metadata.txt":
            _write(plugin / relative, "[general]\nversion=0.6.0\n")
        else:
            _write(plugin / relative, f"# test fixture: {relative}\n")
    return plugin


def test_builder_creates_verifiable_payload_and_recovery_cache(tmp_path, monkeypatch):
    """The shipping tree must be self-contained and repairable without a network."""
    plugin = tmp_path / "plugin" / "spot6_cage_detection"
    runtime = tmp_path / "runtime"
    weights = tmp_path / "best.pt"
    model_json = tmp_path / "model.json"
    config = tmp_path / "spot6_v3.yaml"
    smoke_fixture = tmp_path / "spot6_hai_phong_positive_1024.tif"
    output = tmp_path / "release"
    _make_plugin_tree(plugin, "ai")
    _write(runtime / "python.exe", b"PYTHON")
    _write(weights, b"MODEL")
    _write(
        model_json,
        json.dumps(
            {
                "model_version": "spot6_human_v3",
                "preprocess": {
                    "normalize": {
                        "mode": "percentile",
                        "p_low": 2.0,
                        "p_high": 98.0,
                        "roi": "water",
                    },
                    "channel_order": "bgr",
                    "resample": "INTER_CUBIC",
                    "out_size": 1024,
                    "tile_m": 768.0,
                },
                "preprocess_id": "cace97da662e",
                "dataset_id": "ds_20260823_191930_73e4b9fd",
            }
        ),
    )
    _write(config, "version: {config: spot6_v3}\n")
    _write(smoke_fixture, b"GEOTIFF")
    monkeypatch.setattr(
        builder.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="cpu runtime ok", stderr=""),
    )
    # These tests use a synthetic runtime, not a distributable Windows Python build.
    monkeypatch.setattr(builder, "_install_vcruntime", lambda *_args, **_kwargs: None)

    result = builder.assemble_release(
        output_dir=output,
        plugin_source=plugin,
        runtime_source=runtime,
        weights=weights,
        model_json=model_json,
        config=config,
        smoke_fixture=smoke_fixture,
        release_id="spot6-0.4.0",
        status="PILOT_UNVALIDATED",
        allow_dirty=True,
    )

    manifest = release.load_release_manifest(result.manifest_path)
    assert {
        "git_sha",
        "git_dirty",
        "built_at_utc",
        "builder_host",
        "source_tree_sha256",
    } <= manifest.keys()
    assert manifest["model"]["id"] == "spot6_human_v3"
    assert manifest["model"]["weights"] == "models/spot6_human_v3/best.pt"
    assert "installer/online_runtime.ps1" not in manifest["owned_files"]
    assert "installer/online_runtime.json" not in manifest["owned_files"]
    assert (result.payload_data / "models" / "spot6_human_v3" / "best.pt").read_bytes() == b"MODEL"
    assert (result.recovery_data / "models" / "spot6_human_v3" / "best.pt").read_bytes() == b"MODEL"
    assert (result.payload_data / "smoke" / smoke_fixture.name).read_bytes() == b"GEOTIFF"
    assert manifest["smoke_fixture"] == {
        "path": f"smoke/{smoke_fixture.name}",
        "sha256": release.sha256_file(smoke_fixture),
    }
    assert (
        release.verify_release(
            manifest,
            {
                "data": result.payload_data,
                "plugin": result.payload_plugin,
            },
        )
        == []
    )


def test_online_ai_release_tracks_its_hash_pinned_bootstrap_files(tmp_path):
    plugin = _make_plugin_tree(tmp_path / "plugin" / "spot6_cage_detection", "ai")
    weights = tmp_path / "best.pt"
    model_json = tmp_path / "model.json"
    config = tmp_path / "spot6_model.yaml"
    _write(weights, b"MODEL")
    _write(
        model_json,
        json.dumps(
            {
                "model_version": "spot6_online_test",
                "preprocess": {
                    "normalize": {"mode": "percentile", "p_low": 2, "p_high": 98},
                    "channel_order": "bgr",
                    "resample": "INTER_CUBIC",
                    "out_size": 1024,
                },
            }
        ),
    )
    _write(config, "version: {config: online-test}\n")

    result = builder.assemble_release(
        output_dir=tmp_path / "online-release",
        plugin_source=plugin,
        runtime_source=None,
        weights=weights,
        model_json=model_json,
        config=config,
        online=True,
        release_id="spot6-online-test",
        allow_dirty=True,
    )

    manifest = release.load_release_manifest(result.manifest_path)
    assert manifest["distribution"]["runtime"] == "cpu-online"
    assert "installer/online_runtime.ps1" in manifest["owned_files"]
    assert "installer/online_runtime.json" in manifest["owned_files"]


def test_builder_rejects_model_without_preprocess_contract(tmp_path):
    """A release cannot ship a model that allows untracked input preprocessing."""
    plugin = tmp_path / "plugin" / "spot6_cage_detection"
    runtime = tmp_path / "runtime"
    weights = tmp_path / "best.pt"
    model_json = tmp_path / "model.json"
    config = tmp_path / "spot6.yaml"
    _write(plugin / "plugin.py", "PLUGIN")
    _write(runtime / "python.exe", b"PYTHON")
    _write(weights, b"MODEL")
    _write(model_json, json.dumps({"model_version": "spot6_human_v3"}))
    _write(config, "version: {config: spot6_v3}\n")

    with pytest.raises(builder.ReleaseBuildError, match="preprocess"):
        builder.assemble_release(
            output_dir=tmp_path / "release",
            plugin_source=plugin,
            runtime_source=runtime,
            weights=weights,
            model_json=model_json,
            config=config,
            release_id="spot6-0.4.0",
            status="PILOT_UNVALIDATED",
            allow_dirty=True,
        )


def test_builder_rejects_incomplete_plugin_source(tmp_path):
    plugin = tmp_path / "plugin" / "spot6_cage_detection"
    _make_plugin_tree(plugin, "ai")
    (plugin / "core" / "qc_matching.py").unlink()
    identity = builder.release_contract.identity_for_edition("ai", parallel=False)

    with pytest.raises(builder.ReleaseBuildError, match="qc_matching.py"):
        builder._copy_plugin(plugin, tmp_path / "payload", "ai", identity)


def test_builder_refuses_runtime_that_is_not_cpu_only(tmp_path, monkeypatch):
    """A CUDA-capable or incomplete runtime must not enter the CPU release payload."""
    runtime = tmp_path / "runtime"
    _write(runtime / "python.exe", b"PYTHON")
    monkeypatch.setattr(
        builder.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="CUDA build"),
    )

    with pytest.raises(builder.ReleaseBuildError, match="CPU"):
        builder._validate_cpu_runtime(runtime)


def test_builder_allows_cold_cpu_runtime_imports_enough_startup_time(tmp_path, monkeypatch):
    """The bundled scientific stack may need more than one minute on a clean host."""
    runtime = tmp_path / "runtime"
    _write(runtime / "python.exe", b"PYTHON")
    observed = {}

    def successful_probe(*args, **kwargs):
        observed.update(kwargs)
        return SimpleNamespace(returncode=0, stdout="cpu runtime ok", stderr="")

    monkeypatch.setattr(builder.subprocess, "run", successful_probe)

    builder._validate_cpu_runtime(runtime)

    assert observed["timeout"] >= 120


def test_builder_copies_nested_runtime_paths_that_exceed_windows_legacy_limit(
    tmp_path, monkeypatch
):
    """The staging UUID must not make a valid runtime fail at a 260-char path."""
    plugin = tmp_path / "plugin" / "spot6_cage_detection"
    runtime = tmp_path / "runtime"
    weights = tmp_path / "best.pt"
    model_json = tmp_path / "model.json"
    config = tmp_path / "spot6_v3.yaml"
    output = tmp_path / "release"
    _make_plugin_tree(plugin, "ai")
    _write(runtime / "python.exe", b"PYTHON")
    nested_name = "a" * max(1, min(200, 220 - len(str(runtime))))
    nested_file = runtime / "Lib" / "site-packages" / nested_name
    _write(nested_file, b"LONG-PATH")
    _write(weights, b"MODEL")
    _write(
        model_json,
        json.dumps(
            {
                "model_version": "spot6_human_v3",
                "preprocess": {
                    "normalize": {"mode": "percentile"},
                    "channel_order": "bgr",
                    "resample": "INTER_CUBIC",
                    "out_size": 1024,
                },
            }
        ),
    )
    _write(config, "version: spot6_v3\n")
    monkeypatch.setattr(
        builder.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="cpu runtime ok", stderr=""),
    )
    # These tests use a synthetic runtime, not a distributable Windows Python build.
    monkeypatch.setattr(builder, "_install_vcruntime", lambda *_args, **_kwargs: None)

    result = builder.assemble_release(
        output_dir=output,
        plugin_source=plugin,
        runtime_source=runtime,
        weights=weights,
        model_json=model_json,
        config=config,
        release_id="spot6-0.4.0",
        status="PILOT_UNVALIDATED",
        allow_dirty=True,
    )

    copied = result.recovery_data / "runtime" / "Lib" / "site-packages" / nested_name
    with open(builder._filesystem_path(copied), "rb") as handle:
        assert handle.read() == b"LONG-PATH"


def test_builder_excludes_windows_desktop_ini_from_payload_and_manifest(
    tmp_path, monkeypatch
):
    """Windows folder metadata must not make an installed recovery cache invalid."""
    plugin = tmp_path / "plugin" / "spot6_cage_detection"
    runtime = tmp_path / "runtime"
    weights = tmp_path / "best.pt"
    model_json = tmp_path / "model.json"
    config = tmp_path / "spot6_v3.yaml"
    output = tmp_path / "release"
    _make_plugin_tree(plugin, "ai")
    _write(runtime / "python.exe", b"PYTHON")
    _write(runtime / "DLLs" / "desktop.ini", b"[.ShellClassInfo]\n")
    _write(weights, b"MODEL")
    _write(
        model_json,
        json.dumps(
            {
                "model_version": "spot6_human_v3",
                "preprocess": {
                    "normalize": {"mode": "percentile"},
                    "channel_order": "bgr",
                    "resample": "INTER_CUBIC",
                    "out_size": 1024,
                },
            }
        ),
    )
    _write(config, "version: spot6_v3\n")
    monkeypatch.setattr(
        builder.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="cpu runtime ok", stderr=""),
    )
    # These tests use a synthetic runtime, not a distributable Windows Python build.
    monkeypatch.setattr(builder, "_install_vcruntime", lambda *_args, **_kwargs: None)

    result = builder.assemble_release(
        output_dir=output,
        plugin_source=plugin,
        runtime_source=runtime,
        weights=weights,
        model_json=model_json,
        config=config,
        release_id="spot6-0.4.2",
        status="PILOT_UNVALIDATED",
        allow_dirty=True,
    )

    manifest = release.load_release_manifest(result.manifest_path)
    assert not (result.payload_data / "runtime" / "DLLs" / "desktop.ini").exists()
    assert not (result.recovery_data / "runtime" / "DLLs" / "desktop.ini").exists()
    assert "runtime/DLLs/desktop.ini" not in manifest["managed_files"]["data"]


def test_runtime_copy_drops_torch_headers_without_touching_lookalike_paths(tmp_path):
    """Skipping by name alone would also delete numpy's headers the build needs."""
    source = tmp_path / "runtime"
    torch_include = source / "Lib" / "site-packages" / "torch" / "include" / "ATen"
    torch_include.mkdir(parents=True)
    (torch_include / "Tensor.h").write_text("header", encoding="utf-8")
    numpy_include = source / "Lib" / "site-packages" / "numpy" / "core" / "include"
    numpy_include.mkdir(parents=True)
    (numpy_include / "numpy.h").write_text("header", encoding="utf-8")
    torch_lib = source / "Lib" / "site-packages" / "torch" / "lib"
    torch_lib.mkdir(parents=True)
    (torch_lib / "torch_cpu.dll").write_bytes(b"MZ")

    destination = tmp_path / "payload"
    builder._copytree(source, destination, skip=builder.RUNTIME_PRUNE)

    assert not (destination / "Lib" / "site-packages" / "torch" / "include").exists()
    assert (destination / "Lib" / "site-packages" / "numpy" / "core" / "include" / "numpy.h").is_file()
    assert (destination / "Lib" / "site-packages" / "torch" / "lib" / "torch_cpu.dll").is_file()


def test_traditional_builder_creates_payload_without_ai_inputs(tmp_path):
    """Traditional setup must not require or copy an AI runtime/model."""
    plugin = tmp_path / "plugin" / "spot6_cage_detection"
    _make_plugin_tree(plugin, "traditional")

    result = builder.assemble_release(
        output_dir=tmp_path / "traditional",
        plugin_source=plugin,
        runtime_source=None,
        weights=None,
        model_json=None,
        config=None,
        edition="traditional",
        release_id="spot6-0.6.0-traditional",
        status="PILOT_UNVALIDATED",
        allow_dirty=True,
    )

    manifest = release.load_release_manifest(result.manifest_path)
    assert manifest["edition"] == "traditional"
    assert manifest["model"] is None
    assert manifest["release_version"] == "0.6.0"
    assert manifest["release_status"] == "RELEASE_CANDIDATE"
    assert manifest["model_validation_status"] == "NOT_APPLICABLE"
    assert not (result.payload_data / "runtime").exists()
    assert not (result.payload_data / "models").exists()
    assert not (result.payload_data / "managed").exists()


def test_builder_exposes_source_provenance_and_clean_tree_guard():
    provenance = builder.build_provenance(ROOT, allow_dirty=True)
    assert len(provenance["git_sha"]) in {40, 64}
    assert provenance["builder_host"]
    assert len(provenance["source_tree_sha256"]) == 64
    with pytest.raises(builder.ReleaseBuildError, match="dirty"):
        builder.require_clean_tree({"git_dirty": True}, allow_dirty=False)


def test_manifest_accepts_traditional_without_model(tmp_path):
    data = tmp_path / "data"
    plugin = tmp_path / "plugin"
    _write(data / "release.txt", "release")
    _write(plugin / "plugin.py", "plugin")

    manifest = release.create_release_manifest(
        release_id="spot6-0.6.0-traditional",
        status="PILOT_UNVALIDATED",
        edition="traditional",
        author="Nguyễn Đức Toàn",
        plugin_version="0.6.0",
        model=None,
        managed_roots={"data": data, "plugin": plugin},
    )

    assert manifest["edition"] == "traditional"


def test_traditional_builder_rewrites_ai_only_catalog_copy(tmp_path):
    plugin = tmp_path / "plugin" / "spot6_cage_detection"
    _make_plugin_tree(plugin, "traditional")
    _write(
        plugin / "metadata.txt",
        "[general]\n"
        "description=YOLO OBB with offline AI runtime\n"
        "about=Quick Run and bundled model\n"
        "tags=yolo,obb,ai\n"
        "version=0.6.0\n",
    )

    result = builder.assemble_release(
        output_dir=tmp_path / "traditional",
        plugin_source=plugin,
        runtime_source=None,
        weights=None,
        model_json=None,
        config=None,
        edition="traditional",
        release_id="spot6-0.6.0-traditional",
        release_status="RELEASE_CANDIDATE",
        model_validation_status="NOT_APPLICABLE",
        allow_dirty=True,
    )

    metadata = (result.payload_plugin / "metadata.txt").read_text(encoding="utf-8").lower()
    assert "yolo" not in metadata
    assert "quick run" not in metadata
    assert "ai runtime" not in metadata
    assert "k-means" in metadata
