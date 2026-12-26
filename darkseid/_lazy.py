"""Load slow third-party modules only when they are first used."""

from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec
from typing import Any


class LazyModule:
    """A stand-in for a module that imports it when an attribute is first needed.

    Pair it with a normal import under TYPE_CHECKING, so type checkers see the real module.
    """

    def __init__(self, name: str) -> None:
        """Initialize the stand-in without importing the module.

        Args:
            name: The full name of the module.

        """
        self._name = name

    def __getattr__(self, attribute: str) -> Any:
        """Get an attribute of the module, importing it if necessary."""
        return getattr(import_module(self._name), attribute)


def is_installed(name: str) -> bool:
    """Check whether a top-level module can be found, without importing it."""
    return find_spec(name) is not None
