from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "installer"))

import verify_install


def _write(path: Path, content: bytes | str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = content if isinstance(content, bytes) else content.encode("utf-8")
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def _make_install(tmp_path: Path):
    data = tmp_path / "app"
    qgis = tmp_path / "QGIS"
    plugin_id = "spot6_cage_detection_ai"
    data_hash = _write(data / "models" / "weights.bin", b"model")
    _write(data / "runtime" / "python.exe", b"python")
    plugin_hash = hashlib.sha256(b"plugin").hexdigest()

    manifest = {
        "release_id": "spot6-0.6.0-ai-parallel",
        "edition": "ai",
        "distribution": {"runtime": "cpu-offline"},
        "install_identity": {"plugin_id": plugin_id},
        "managed_files": {
            "data": {"models/weights.bin": data_hash},
            "plugin": {"plugin.py": plugin_hash},
        },
    }
    (data / "release_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )

    for family, ini_name in (("QGIS3", "QGIS3.ini"), ("QGIS4", "QGIS4.ini")):
        profile = qgis / family / "profiles" / "default"
        _write(
            profile / "python" / "plugins" / plugin_id / "plugin.py",
            b"plugin",
        )
        _write(
            profile / "QGIS" / ini_name,
            f"[PythonPlugins]\nprocessing=true\n{plugin_id}=true\n",
        )
    return data, qgis


def test_verifier_checks_data_plugin_hashes_and_both_qgis_families(tmp_path):
    data, qgis = _make_install(tmp_path)

    assert verify_install.verify_data(data) == "spot6-0.6.0-ai-parallel"
    assert verify_install.verify_profiles(data, qgis) == [
        "QGIS3/default",
        "QGIS4/default",
    ]


def test_verifier_rejects_tampered_managed_data(tmp_path):
    data, qgis = _make_install(tmp_path)
    (data / "models" / "weights.bin").write_bytes(b"tampered")

    with pytest.raises(verify_install.InstallVerificationError, match="sha256_mismatch"):
        verify_install.verify_data(data)


@pytest.mark.parametrize(
    "unsafe_path",
    [
        "../escape.bin",
        r"..\\escape.bin",
        r"C:\\Windows\\system.ini",
        "C:/Windows/system.ini",
        r"\\\\server\\share\\payload.bin",
        "folder/payload.bin:stream",
    ],
)
def test_verifier_rejects_unsafe_cross_platform_manifest_paths(tmp_path, unsafe_path):
    data, _qgis = _make_install(tmp_path)
    manifest_path = data / "release_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["managed_files"]["data"] = {unsafe_path: "0" * 64}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(verify_install.InstallVerificationError, match="Unsafe managed file path"):
        verify_install.verify_data(data)
