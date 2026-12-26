"""Load slow third-party modules only when they are first used."""

from __future__ import annotations

import logging
from functools import cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

logger = logging.getLogger(__name__)


# These use import statements rather than import_module() so that tools which bundle
# applications, such as Nuitka and PyInstaller, can see that the modules are needed.
def _load_py7zr() -> ModuleType:
    import py7zr  # noqa: PLC0415
    import py7zr.io  # noqa: PLC0415 - darkseid needs this, and py7zr before 1.0 lacks it

    return py7zr


def _load_pymupdf() -> ModuleType:
    import pymupdf  # noqa: PLC0415

    return pymupdf


def _load_xmlschema() -> ModuleType:
    import xmlschema  # noqa: PLC0415

    return xmlschema


_LOADERS: dict[str, Callable[[], ModuleType]] = {
    "py7zr": _load_py7zr,
    "pymupdf": _load_pymupdf,
    "xmlschema": _load_xmlschema,
}


class LazyModule:
    """A stand-in for a module that imports it when an attribute is first needed.

    Pair it with a normal import under TYPE_CHECKING, so type checkers see the real module.
    """

    def __init__(self, name: str) -> None:
        """Initialize the stand-in without importing the module.

        Args:
            name: The name of the module, which must be in _LOADERS.

        """
        self._load = _LOADERS[name]

    def __getattr__(self, attribute: str) -> Any:
        """Get an attribute of the module, importing it if necessary."""
        return getattr(self._load(), attribute)


@cache
def can_import(name: str) -> bool:
    """Check whether an optional module works, by importing it.

    Finding a module isn't enough, since importing it can still fail, such as when a native
    library it needs is missing. The import is slow, so only call this once the answer is
    needed, not when darkseid is imported. The answer is remembered.

    Args:
        name: The name of the module, which must be in _LOADERS.

    Returns:
        True if the module was imported, False if it is missing, broken or too old. A module
            that is installed but can't be used is also logged.

    """
    try:
        _LOADERS[name]()
    except Exception as e:  # A broken module can raise anything, such as OSError
        # If another module is the one that's missing, this one is installed but broken
        if not (isinstance(e, ModuleNotFoundError) and e.name == name):
            logger.warning("'%s' is installed but can't be used", name, exc_info=True)
        return False
    return True
