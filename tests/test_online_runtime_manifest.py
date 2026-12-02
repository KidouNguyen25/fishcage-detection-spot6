from __future__ import annotations

import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_online_runtime_bootstrap_artifacts_are_versioned_and_hash_pinned():
    manifest = json.loads(
        (ROOT / "installer" / "online_runtime.json").read_text(encoding="utf-8")
    )

    for name in ("python", "pip"):
        artifact = manifest[name]
        assert artifact["url"].startswith("https://")
        assert re.fullmatch(r"[0-9a-f]{64}", artifact["sha256"])
        assert artifact["version"] in artifact["url"]

    assert manifest["python"]["version"] == "3.13.17"
    assert manifest["python"]["sha256"] == (
        "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
    )
    assert manifest["pip"]["version"] == "26.0.1"
    assert manifest["pip"]["sha256"] == (
        "bdb1b08f4274833d62c1aa29e20907365a2ceb950410df15fc9521bad440122b"
    )


def test_online_runtime_does_not_execute_mutable_get_pip_script():
    script = (ROOT / "installer" / "online_runtime.ps1").read_text(encoding="utf-8")

    assert "pip_url" not in script.lower()
    assert "$manifest.pip.url" in script.lower()
    assert "Ensure-CheckedDownload" in script
    assert "ExpectedSha256" in script
    assert "Expand-Archive" in script
