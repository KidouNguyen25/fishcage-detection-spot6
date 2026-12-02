"""Dependency-free PE import scanner used to validate offline Windows runtimes.

The release builder must not ship a runtime that accidentally resolves a DLL from
the build machine.  This module reads the PE import and delay-import tables
without executing binaries or requiring the optional `pefile` package.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Iterable


class PEFormatError(ValueError):
    """A file claims to be a PE image but has malformed headers or import data."""


# These libraries are part of Windows itself.  The Visual C++ runtime DLLs are
# intentionally absent: the release builder must bundle those beside python.exe.
_WINDOWS_DLLS = frozenset(
    {
        "advapi32.dll",
        "bcrypt.dll",
        "bcryptprimitives.dll",
        "cabinet.dll",
        "cfgmgr32.dll",
        "combase.dll",
        "comctl32.dll",
        "comdlg32.dll",
        "crypt32.dll",
        "cryptbase.dll",
        "cryptsp.dll",
        "dnsapi.dll",
        "dwmapi.dll",
        "gdi32.dll",
        "imm32.dll",
        "iphlpapi.dll",
        "kernel32.dll",
        "kernelbase.dll",
        "mpr.dll",
        "msasn1.dll",
        "msvcrt.dll",
        "netapi32.dll",
        "normaliz.dll",
        "ntdll.dll",
        "ole32.dll",
        "oleaut32.dll",
        "powrprof.dll",
        "profapi.dll",
        "psapi.dll",
        "rpcrt4.dll",
        "sechost.dll",
        "secur32.dll",
        "setupapi.dll",
        "shcore.dll",
        "shell32.dll",
        "shlwapi.dll",
        "user32.dll",
        "userenv.dll",
        "usp10.dll",
        "version.dll",
        "win32u.dll",
        "wininet.dll",
        "winmm.dll",
        "wintrust.dll",
        "ws2_32.dll",
        "wtsapi32.dll",
        "uxtheme.dll",
        "ucrtbase.dll",
    }
)
_PE_EXTENSIONS = frozenset({".dll", ".pyd", ".exe", ".ocx", ".cpl", ".drv", ".sys"})
_MAX_IMPORT_DESCRIPTORS = 4096


def _unpack(fmt: str, data: bytes, offset: int, label: str) -> tuple:
    try:
        return struct.unpack_from(fmt, data, offset)
    except struct.error as exc:
        raise PEFormatError(f"truncated {label}") from exc


def _c_string(data: bytes, offset: int, label: str) -> str:
    if offset < 0 or offset >= len(data):
        raise PEFormatError(f"invalid {label} offset")
    end = data.find(b"\0", offset, min(len(data), offset + 512))
    if end < 0:
        raise PEFormatError(f"unterminated {label}")
    try:
        value = data[offset:end].decode("ascii")
    except UnicodeDecodeError as exc:
        raise PEFormatError(f"non-ASCII {label}") from exc
    value = value.strip()
    if not value or "/" in value or "\\" in value or ":" in value:
        raise PEFormatError(f"invalid DLL name: {value!r}")
    return value.casefold()


def _parse_pe_imports(data: bytes) -> tuple[str, ...]:
    """Return normal and delay-load DLL imports from one PE image."""
    if len(data) < 2 or data[:2] != b"MZ":
        return ()
    if len(data) < 0x40:
        raise PEFormatError("truncated DOS header")

    pe_offset = _unpack("<I", data, 0x3C, "DOS e_lfanew")[0]
    if pe_offset + 24 > len(data) or data[pe_offset : pe_offset + 4] != b"PE\0\0":
        raise PEFormatError("missing PE signature")

    coff = pe_offset + 4
    section_count = _unpack("<H", data, coff + 2, "COFF section count")[0]
    optional_size = _unpack("<H", data, coff + 16, "COFF optional-header size")[0]
    optional = coff + 20
    if optional + optional_size > len(data):
        raise PEFormatError("truncated optional header")

    magic = _unpack("<H", data, optional, "optional-header magic")[0]
    if magic == 0x10B:  # PE32
        image_base = _unpack("<I", data, optional + 28, "PE32 image base")[0]
        directory_count_offset = optional + 92
        directories_offset = optional + 96
    elif magic == 0x20B:  # PE32+
        image_base = _unpack("<Q", data, optional + 24, "PE32+ image base")[0]
        directory_count_offset = optional + 108
        directories_offset = optional + 112
    else:
        raise PEFormatError(f"unsupported optional-header magic: 0x{magic:04x}")

    size_headers = _unpack("<I", data, optional + 60, "SizeOfHeaders")[0]
    directory_count = _unpack("<I", data, directory_count_offset, "directory count")[0]

    sections = []
    section_table = optional + optional_size
    for index in range(section_count):
        offset = section_table + index * 40
        if offset + 40 > len(data):
            raise PEFormatError("truncated section table")
        virtual_size, virtual_address, raw_size, raw_offset = _unpack(
            "<IIII", data, offset + 8, "section header"
        )
        sections.append((virtual_address, max(virtual_size, raw_size), raw_size, raw_offset))

    def rva_to_offset(rva: int, size: int = 1) -> int:
        if rva < 0 or size < 0:
            raise PEFormatError("negative RVA")
        if rva < size_headers:
            offset = rva
        else:
            for virtual_address, span, raw_size, raw_offset in sections:
                if virtual_address <= rva < virtual_address + span:
                    delta = rva - virtual_address
                    if delta + size > raw_size:
                        raise PEFormatError("RVA points outside section raw data")
                    offset = raw_offset + delta
                    break
            else:
                raise PEFormatError(f"RVA 0x{rva:x} is not mapped by a section")
        if offset + size > len(data):
            raise PEFormatError("RVA points outside file")
        return offset

    imports: set[str] = set()

    def read_directory(rva: int, size: int, descriptor_format: str, name_index: int, label: str,
                       delay_va: bool = False) -> None:
        if not rva:
            return
        descriptor_size = struct.calcsize(descriptor_format)
        limit = min(
            _MAX_IMPORT_DESCRIPTORS,
            max(1, size // descriptor_size) if size else _MAX_IMPORT_DESCRIPTORS,
        )
        terminated = False
        for index in range(limit):
            descriptor_offset = rva_to_offset(rva + index * descriptor_size, descriptor_size)
            fields = _unpack(descriptor_format, data, descriptor_offset, label)
            if not any(fields):
                terminated = True
                break
            name_rva = int(fields[name_index])
            if delay_va:
                attributes = int(fields[0])
                if not (attributes & 1):
                    name_rva -= image_base
            if name_rva <= 0:
                raise PEFormatError(f"invalid DLL-name RVA in {label}")
            imports.add(_c_string(data, rva_to_offset(name_rva), f"{label} DLL name"))
        if not terminated and (not size or limit < _MAX_IMPORT_DESCRIPTORS):
            raise PEFormatError(f"unterminated {label}")

    if directory_count > 1 and directories_offset + 16 <= optional + optional_size:
        import_rva, import_size = _unpack(
            "<II", data, directories_offset + 8, "import data directory"
        )
        read_directory(import_rva, import_size, "<IIIII", 3, "import table")

    # IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT (13), eight DWORDs per descriptor.
    if directory_count > 13 and directories_offset + 14 * 8 <= optional + optional_size:
        delay_rva, delay_size = _unpack(
            "<II", data, directories_offset + 13 * 8, "delay-import data directory"
        )
        read_directory(delay_rva, delay_size, "<IIIIIIII", 1, "delay-import table", True)

    return tuple(sorted(imports))


def _is_windows_system_dll(name: str) -> bool:
    normalized = name.casefold()
    return (
        normalized in _WINDOWS_DLLS
        or normalized.startswith("api-ms-win-")
        or normalized.startswith("ext-ms-win-")
    )


def scan_unresolved(runtime_root: Path) -> dict[str, list[str]]:
    """Return PE files with imports absent from the runtime or Windows.

    The result is deterministic and uses runtime-relative POSIX paths.  A
    malformed file with an MZ signature raises PEFormatError instead of being
    silently treated as a valid, dependency-free executable.
    """
    root = Path(runtime_root).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"runtime directory does not exist: {root}")

    available: set[str] = set()
    imports_by_file: dict[Path, tuple[str, ...]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.casefold() not in _PE_EXTENSIONS:
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise OSError(f"cannot inspect PE dependency file {path}: {exc}") from exc
        if data[:2] != b"MZ":
            # A text placeholder named *.dll/*.exe is not a loadable dependency.
            continue
        imports_by_file[path] = _parse_pe_imports(data)
        available.add(path.name.casefold())

    unresolved: dict[str, list[str]] = {}
    for path, imports in imports_by_file.items():
        missing = [
            name for name in imports
            if name not in available and not _is_windows_system_dll(name)
        ]
        if missing:
            unresolved[path.relative_to(root).as_posix()] = sorted(set(missing))
    return unresolved
