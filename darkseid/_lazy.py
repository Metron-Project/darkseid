"""Load slow third-party modules only when they are first used."""

from __future__ import annotations

import logging
from functools import cache
from importlib import import_module
from importlib.util import find_spec
from typing import Any

logger = logging.getLogger(__name__)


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


@cache
def can_import(name: str) -> bool:
    """Check whether an optional top-level module works, by importing it.

    Finding a module isn't enough, since importing it can still fail, such as when a native
    library it needs is missing. The import is slow, so only call this once the answer is
    needed, not when darkseid is imported. The answer is remembered.

    Args:
        name: The name of the module.

    Returns:
        True if the module was imported, False if it is missing or broken. A module that is
            installed but broken is also logged.

    """
    if find_spec(name) is None:
        return False
    try:
        import_module(name)
    except ImportError:
        logger.warning("'%s' is installed but can't be imported", name, exc_info=True)
        return False
    return True
