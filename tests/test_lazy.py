"""Tests for loading slow third-party modules only when they are needed."""

import subprocess
import sys

import pytest

from darkseid._lazy import LazyModule, is_installed


def _run(code):
    """Run code in a new interpreter, where nothing has been imported yet."""
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_importing_darkseid_does_not_load_slow_modules():
    """The slow modules aren't loaded just by importing the public modules."""
    code = """
import sys
import darkseid.archivers, darkseid.comic, darkseid.metadata, darkseid.utils, darkseid.validate
print([name for name in ("py7zr", "pymupdf", "xmlschema") if name in sys.modules])
"""
    assert _run(code) == "[]"


@pytest.mark.parametrize(
    ("module", "extension", "flag"),
    [
        ("py7zr", ".cb7", "darkseid.archivers.sevenzip.PY7ZR_AVAILABLE"),
        ("pymupdf", ".pdf", "darkseid.archivers.pdf.PYMUPDF_AVAILABLE"),
    ],
)
def test_missing_optional_module_disables_its_format(module, extension, flag):
    """Without an optional module, its format isn't registered."""
    code = f"""
import sys
sys.modules["{module}"] = None  # Makes the module look uninstalled
import darkseid.comic
from darkseid.archivers import ArchiverFactory
print({flag}, "{extension}" in ArchiverFactory.get_supported_extensions())
"""
    assert _run(code) == "False False"


def test_lazy_module_loads_on_first_use():
    """The module is imported when an attribute is needed, not before."""
    code = """
import sys
from darkseid._lazy import LazyModule
module = LazyModule("wave")
print("wave" in sys.modules, module.open.__name__, "wave" in sys.modules)
"""
    assert _run(code) == "False open True"


def test_lazy_module_missing():
    """A missing module raises ImportError when it is used."""
    module = LazyModule("darkseid_no_such_module")
    with pytest.raises(ImportError):
        _ = module.anything


def test_is_installed():
    """Modules are found without importing them."""
    assert is_installed("json")
    assert not is_installed("darkseid_no_such_module")
