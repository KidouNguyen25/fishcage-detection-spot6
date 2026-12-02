from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "installer"))
sys.path.insert(0, str(ROOT / "plugin"))
sys.path.insert(0, str(ROOT / "plugin" / "spot6_cage_detection" / "core"))

import build_offline_release as builder
from spot6_cage_detection.core import release_contract


def _write(path: Path, body: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def _make_traditional_plugin_tree(plugin: Path) -> Path:
    for relative in builder.TRADITIONAL_PLUGIN_FILES:
        body = (
            "[general]\nname=SPOT6 Cage Detection\n"
            if relative == "metadata.txt"
            else f"# test fixture: {relative}\n"
        )
        _write(plugin / relative, body)
    return plugin


def test_parallel_identity_map_has_distinct_plugin_provider_and_data_roots():
    ai = release_contract.identity_for_edition("ai", parallel=True)
    traditional = release_contract.identity_for_edition("traditional", parallel=True)

    assert ai["plugin_id"] == "spot6_cage_detection_ai"
    assert traditional["plugin_id"] == "spot6_cage_detection_traditional"
    assert ai["provider_id"] == "spot6cage_ai"
    assert traditional["provider_id"] == "spot6cage_traditional"
    assert ai["data_dir_name"] == "SPOT6CageDetection-AI"
    assert traditional["data_dir_name"] == "SPOT6CageDetection-Traditional"
    assert ai["plugin_id"] != traditional["plugin_id"]
    assert ai["provider_id"] != traditional["provider_id"]
    assert ai["app_id"] != traditional["app_id"]


def test_legacy_identity_remains_unchanged():
    identity = release_contract.identity_for_edition("ai", parallel=False)

    assert identity["plugin_id"] == "spot6_cage_detection"
    assert identity["provider_id"] == "spot6cage"
    assert identity["data_dir_name"] == "SPOT6CageDetection"


def test_parallel_builder_stamps_identity_and_uses_variant_plugin_folder(tmp_path, monkeypatch):
    plugin = _make_traditional_plugin_tree(tmp_path / "plugin")
    monkeypatch.setattr(
        builder,
        "build_provenance",
        lambda *args, **kwargs: {
            "git_sha": "a" * 40,
            "git_dirty": False,
            "allow_dirty": False,
            "built_at_utc": "2026-09-03T00:00:00Z",
            "builder_host": "test",
            "source_tree_sha256": "b" * 64,
        },
    )

    result = builder.assemble_release(
        output_dir=tmp_path / "release",
        plugin_source=plugin,
        runtime_source=None,
        weights=None,
        model_json=None,
        config=None,
        edition="traditional",
        release_id="spot6-0.6.0-traditional-parallel",
        parallel=True,
    )

    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert result.payload_plugin.name == "spot6_cage_detection_traditional"
    assert manifest["install_identity"]["plugin_id"] == "spot6_cage_detection_traditional"
    assert manifest["install_identity"]["provider_id"] == "spot6cage_traditional"
    assert (
        result.payload_plugin / "core" / "install_identity.py"
    ).read_text(encoding="utf-8").find("spot6_cage_detection_traditional") >= 0


def test_plugin_provider_and_quick_run_use_variant_identity():
    provider = (ROOT / "plugin" / "spot6_cage_detection" / "provider.py").read_text(
        encoding="utf-8"
    )
    plugin = (ROOT / "plugin" / "spot6_cage_detection" / "plugin.py").read_text(
        encoding="utf-8"
    )
    quick_run = (
        ROOT / "plugin" / "spot6_cage_detection" / "algorithms" / "alg00_quick_run.py"
    ).read_text(encoding="utf-8")
    full_chain = (
        ROOT / "plugin" / "spot6_cage_detection" / "algorithms" / "alg99_full_chain.py"
    ).read_text(encoding="utf-8")

    assert "install_identity.PROVIDER_ID" in provider
    assert "install_identity.MENU_NAME" in plugin
    assert "install_identity.PROVIDER_ID" in plugin
    assert "install_identity.PROVIDER_ID" in quick_run
    assert "install_identity.PROVIDER_ID" in full_chain
    assert '"spot6cage:' not in full_chain


def test_profile_scripts_resolve_plugin_id_instead_of_hardcoding_legacy_id():
    install = (ROOT / "installer" / "install_profiles.ps1").read_text(encoding="utf-8")
    uninstall = (ROOT / "installer" / "uninstall_profiles.ps1").read_text(encoding="utf-8")
    verify_py = (ROOT / "installer" / "verify_install.py").read_text(encoding="utf-8")
    verify_ps = (ROOT / "installer" / "verify_install.ps1").read_text(encoding="utf-8")

    assert "PluginId" in install
    assert "PluginId" in uninstall
    assert "plugin_id" in verify_py
    assert "plugin_id" in verify_ps
    assert "Join-Path $pluginsDir 'spot6_cage_detection'" not in install
    assert "python\\plugins\\spot6_cage_detection'" not in uninstall


def test_profile_installer_keeps_ai_and_traditional_plugins_side_by_side(tmp_path):
    powershell = shutil.which("powershell.exe") or str(
        Path(os.environ["WINDIR"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    )
    if not Path(powershell).is_file():
        pytest.skip("Windows PowerShell is required")

    qgis_root = tmp_path / "QGIS"
    profile = qgis_root / "QGIS3" / "profiles" / "default"
    _write(profile / "QGIS" / "QGIS3.ini", "[PythonPlugins]\nprocessing=true\n")
    sources = {}
    for plugin_id in (
        "spot6_cage_detection_ai",
        "spot6_cage_detection_traditional",
    ):
        source = tmp_path / plugin_id
        _write(source / "metadata.txt", "[general]\nname=SPOT6\n")
        sources[plugin_id] = source
        completed = subprocess.run(
            [
                powershell,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ROOT / "installer" / "install_profiles.ps1"),
                "-PluginSource",
                str(source),
                "-QgisRoot",
                str(qgis_root),
                "-PluginId",
                plugin_id,
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, completed.stderr or completed.stdout

    assert all((profile / "python" / "plugins" / plugin_id).is_dir() for plugin_id in sources)
    ini = (profile / "QGIS" / "QGIS3.ini").read_text(encoding="utf-8")
    assert "spot6_cage_detection_ai=true" in ini
    assert "spot6_cage_detection_traditional=true" in ini


@pytest.mark.parametrize("edition", ("ai", "traditional"))
def test_parallel_release_transaction_and_verifier_use_manifest_identity(tmp_path, edition):
    powershell = shutil.which("powershell.exe") or str(
        Path(os.environ["WINDIR"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    )
    if not Path(powershell).is_file():
        pytest.skip("Windows PowerShell is required")

    build = ROOT / "installer" / f"build-0.6.0-Parallel-{edition.title()}-clean"
    if not build.is_dir():
        build = ROOT / "installer" / f"build-0.6.0-Parallel-{edition.title()}"
    if not build.is_dir():
        pytest.skip("parallel release payload has not been built")
    stage = tmp_path / "stage"
    shutil.copytree(build / "payload" / "data", stage)
    shutil.copytree(build / "recovery" / "data", stage / "recovery" / "data")
    shutil.copytree(build / "recovery" / "plugin", stage / "recovery" / "plugin")
    installer = stage / "installer"
    installer.mkdir()
    for name in ("install_profiles.ps1", "uninstall_profiles.ps1", "verify_install.py", "verify_install.ps1"):
        shutil.copy2(ROOT / "installer" / name, installer / name)

    qgis_root = tmp_path / "QGIS"
    for family, ini_name in (("QGIS3", "QGIS3.ini"), ("QGIS4", "QGIS4.ini")):
        profile = qgis_root / family / "profiles" / "default"
        _write(profile / "QGIS" / ini_name, "[PythonPlugins]\nprocessing=true\n")
    app = tmp_path / "app"
    completed = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "installer" / "install_release.ps1"),
            "-StagedRoot",
            str(stage),
            "-AppRoot",
            str(app),
            "-QgisRoot",
            str(qgis_root),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout

    manifest = json.loads((app / "release_manifest.json").read_text(encoding="utf-8"))
    plugin_id = manifest["install_identity"]["plugin_id"]
    assert (qgis_root / "QGIS3" / "profiles" / "default" / "python" / "plugins" / plugin_id).is_dir()
    assert f"{plugin_id}=true" in (
        qgis_root / "QGIS3" / "profiles" / "default" / "QGIS" / "QGIS3.ini"
    ).read_text(encoding="utf-8")

    spec = importlib.util.spec_from_file_location(
        f"verify_install_{edition}", app / "installer" / "verify_install.py"
    )
    assert spec is not None and spec.loader is not None
    verify_install = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verify_install)

    assert verify_install.verify_data(app) == manifest["release_id"]
    assert set(verify_install.verify_profiles(app, qgis_root)) == {
        "QGIS3/default",
        "QGIS4/default",
    }
    if edition == "ai":
        assert (app / "runtime" / "python.exe").is_file()


def test_inno_setup_uses_variant_app_id_for_failed_install_cleanup():
    script = (ROOT / "installer" / "SPOT6CageDetection.iss").read_text(encoding="utf-8")

    assert "AppId={#VariantAppId}" in script
    assert "VariantAppIdPlain" in script
    assert "'{#VariantAppIdPlain}'" in script
    assert "6E46C72B-A9D4-438B-AF6F-864A08F251F4}_is1" not in script


@pytest.mark.parametrize("edition", ("ai", "traditional"))
def test_parallel_manifest_identity_is_not_shared_between_editions(edition):
    identity = release_contract.identity_for_edition(edition, parallel=True)
    other = release_contract.identity_for_edition(
        "traditional" if edition == "ai" else "ai", parallel=True
    )
    assert identity["data_dir_name"] != other["data_dir_name"]
    assert hashlib.sha256(identity["plugin_id"].encode()).hexdigest() != hashlib.sha256(
        other["plugin_id"].encode()
    ).hexdigest()
