from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "installer"))

from pe_imports import PEFormatError, scan_unresolved


def _make_pe(imports: tuple[str, ...] = (), delay_imports: tuple[str, ...] = ()) -> bytes:
    """Build a tiny PE32+ image with normal and delay-import descriptors."""
    image = bytearray(0x800)
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, 0x80)
    image[0x80:0x84] = b"PE\0\0"

    coff = 0x84
    struct.pack_into("<H", image, coff + 2, 1)  # one section
    struct.pack_into("<H", image, coff + 16, 0xF0)
    optional = coff + 20
    struct.pack_into("<H", image, optional, 0x20B)  # PE32+
    struct.pack_into("<Q", image, optional + 24, 0x140000000)
    struct.pack_into("<I", image, optional + 60, 0x200)
    struct.pack_into("<I", image, optional + 108, 16)
    directories = optional + 112

    section = optional + 0xF0
    struct.pack_into("<I", image, section + 8, 0x600)   # VirtualSize
    struct.pack_into("<I", image, section + 12, 0x2000) # VirtualAddress
    struct.pack_into("<I", image, section + 16, 0x600)  # SizeOfRawData
    struct.pack_into("<I", image, section + 20, 0x200)  # PointerToRawData

    import_size = (len(imports) + 1) * 20
    struct.pack_into("<II", image, directories + 8, 0x2000, import_size)
    for index, name in enumerate(imports):
        name_offset = 0x500 + index * 64
        name_rva = 0x2000 + name_offset - 0x200
        struct.pack_into("<IIIII", image, 0x200 + index * 20, 0, 0, 0, name_rva, 0)
        encoded = name.encode("ascii") + b"\0"
        image[name_offset : name_offset + len(encoded)] = encoded

    delay_size = (len(delay_imports) + 1) * 32
    struct.pack_into("<II", image, directories + 13 * 8, 0x2100, delay_size)
    for index, name in enumerate(delay_imports):
        descriptor_offset = 0x300 + index * 32
        name_offset = 0x680 + index * 64
        name_rva = 0x2000 + name_offset - 0x200
        struct.pack_into(
            "<IIIIIIII",
            image,
            descriptor_offset,
            1, name_rva, 0, 0, 0, 0, 0, 0,
        )
        encoded = name.encode("ascii") + b"\0"
        image[name_offset : name_offset + len(encoded)] = encoded
    return bytes(image)


def test_scan_reports_missing_normal_and_delay_imports(tmp_path: Path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "python.exe").write_bytes(
        _make_pe(
            ("kernel32.dll", "api-ms-win-core-file-l1-1-0.dll", "missing-normal.dll"),
            ("missing-delay.dll",),
        )
    )

    assert scan_unresolved(runtime) == {
        "python.exe": ["missing-delay.dll", "missing-normal.dll"]
    }


def test_scan_resolves_imports_from_any_runtime_subdirectory(tmp_path: Path):
    runtime = tmp_path / "runtime"
    (runtime / "DLLs").mkdir(parents=True)
    (runtime / "python.exe").write_bytes(_make_pe(("runtime-dependency.dll",)))
    (runtime / "DLLs" / "runtime-dependency.dll").write_bytes(_make_pe())

    assert scan_unresolved(runtime) == {}


def test_scan_does_not_accept_a_non_pe_file_as_a_dll_dependency(tmp_path: Path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "python.exe").write_bytes(_make_pe(("fake.dll",)))
    (runtime / "fake.dll").write_bytes(b"not a PE image")

    assert scan_unresolved(runtime) == {"python.exe": ["fake.dll"]}


def test_scan_ignores_non_pe_placeholder_files(tmp_path: Path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "python.exe").write_bytes(b"PYTHON")

    assert scan_unresolved(runtime) == {}


def test_scan_fails_closed_for_truncated_dos_headers(tmp_path: Path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "broken.exe").write_bytes(b"MZ\x00\x00")

    with pytest.raises(PEFormatError, match="truncated DOS header"):
        scan_unresolved(runtime)
