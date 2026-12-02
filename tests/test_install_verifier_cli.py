"""Command-line integration tests for the installed release verifier."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from test_install_verifier import ROOT, _make_install




def test_verifier_cli_checks_both_data_and_profiles(tmp_path):
    data, qgis = _make_install(tmp_path)
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "installer" / "verify_install.py"),
            "--data-root",
            str(data),
            "--qgis-root",
            str(qgis),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result["release_id"] == "spot6-0.6.0-ai-parallel"
    assert result["profiles"] == ["QGIS3/default", "QGIS4/default"]
    assert result["verified"] is True


def test_verifier_cli_returns_nonzero_for_tampered_data(tmp_path):
    data, qgis = _make_install(tmp_path)
    (data / "models" / "weights.bin").write_bytes(b"tampered")
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "installer" / "verify_install.py"),
            "--data-root",
            str(data),
            "--qgis-root",
            str(qgis),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode != 0
    assert "sha256_mismatch" in completed.stderr
