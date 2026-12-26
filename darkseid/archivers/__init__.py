"""Archive handling modules for different file formats."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from darkseid._lazy import can_import
from darkseid.archivers import pdf, sevenzip
from darkseid.archivers.archiver import (
    Archiver,
    ArchiverError,
    ArchiverFileTooLargeError,
    ArchiverReadError,
    ArchiverWriteError,
)
from darkseid.archivers.factory import ArchiverFactory, UnknownArchiver
from darkseid.archivers.rar import RarArchiver
from darkseid.archivers.tar import TarArchiver
from darkseid.archivers.zip import ZipArchiver

_ALWAYS_EXPORTED = [
    "Archiver",
    "ArchiverError",
    "ArchiverFactory",
    "ArchiverFileTooLargeError",
    "ArchiverReadError",
    "ArchiverWriteError",
    "RarArchiver",
    "TarArchiver",
    "UnknownArchiver",
    "ZipArchiver",
]

# Optional archivers and the module each one needs. They're only exported if that module
# works, which is checked on first use because importing it is slow.
_OPTIONAL_EXPORTS = {
    "PdfArchiver": (pdf.PdfArchiver, "pymupdf"),
    "SevenZipArchiver": (sevenzip.SevenZipArchiver, "py7zr"),
}
_AVAILABLE_FLAGS = {"PYMUPDF_AVAILABLE": "pymupdf", "PY7ZR_AVAILABLE": "py7zr"}

# Type checkers need a fixed list. At runtime __getattr__() works it out instead.
if TYPE_CHECKING:
    from darkseid.archivers.pdf import PdfArchiver
    from darkseid.archivers.sevenzip import SevenZipArchiver

    __all__ = [
        "Archiver",
        "ArchiverError",
        "ArchiverFactory",
        "ArchiverFileTooLargeError",
        "ArchiverReadError",
        "ArchiverWriteError",
        "PdfArchiver",
        "RarArchiver",
        "SevenZipArchiver",
        "TarArchiver",
        "UnknownArchiver",
        "ZipArchiver",
    ]


def __getattr__(name: str) -> Any:
    """Look up __all__ and the names that depend on an optional module."""
    if name == "__all__":
        optional = [key for key, (_, module) in _OPTIONAL_EXPORTS.items() if can_import(module)]
        return _ALWAYS_EXPORTED + optional
    if name in _AVAILABLE_FLAGS:
        return can_import(_AVAILABLE_FLAGS[name])
    if name in _OPTIONAL_EXPORTS:
        archiver_class, module = _OPTIONAL_EXPORTS[name]
        if can_import(module):
            return archiver_class
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
