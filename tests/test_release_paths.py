from __future__ import annotations

from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "spot6_cage_detection" / "core"))

import release


@pytest.mark.parametrize(
    "value",
    [
        "",
        "../outside.txt",
        "folder/../../outside.txt",
        r"..\outside.txt",
        r"folder\..\outside.txt",
        r"C:\Windows\system.ini",
        "C:/Windows/system.ini",
        r"\\server\share\file.txt",
        "folder/file.txt:stream",
        "/absolute/path.txt",
    ],
)
def test_release_manifest_rejects_unsafe_cross_platform_paths(value):
    with pytest.raises(release.ReleaseManifestError):
        release._safe_relative_path(value)


def test_release_manifest_accepts_portable_relative_paths():
    path = release._safe_relative_path("runtime/Lib/site-packages/pip/__init__.py")

    assert path.parts == ("runtime", "Lib", "site-packages", "pip", "__init__.py")


def test_safe_join_rejects_symlink_escape(tmp_path: Path):
    root = tmp_path / "installed"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "payload.bin").write_bytes(b"outside")
    link = root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("This Windows environment does not permit directory symlinks.")

    with pytest.raises(release.ReleaseManifestError, match="outside"):
        release._safe_join(root, "linked/payload.bin")
