"""Tests for loading slow third-party modules only when they are needed."""

import subprocess
import sys
import zipfile

import pytest

from darkseid._lazy import LazyModule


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


def test_using_a_cbz_does_not_load_optional_modules(tmp_path):
    """Working with common formats doesn't pay for the optional ones."""
    path = tmp_path / "comic.cbz"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("page.jpg", b"data")
    code = f"""
import sys
from pathlib import Path
from darkseid.comic import Comic
from darkseid.utils import get_recursive_filelist
files = get_recursive_filelist([Path({str(tmp_path)!r})])
print(len(files), Comic(files[0]).is_valid_comic())
print([name for name in ("py7zr", "pymupdf") if name in sys.modules])
"""
    assert _run(code).splitlines() == ["1 True", "[]"]


OPTIONAL = [
    ("py7zr", "cb7", "sevenzip", "SevenZipArchiver", "PY7ZR_AVAILABLE"),
    ("pymupdf", "pdf", "pdf", "PdfArchiver", "PYMUPDF_AVAILABLE"),
]


def _support_report(tmp_path, setup, optional):
    """Run setup in a new interpreter, then report each way of asking about a format."""
    _, extension, submodule, archiver, flag = optional
    comic = tmp_path / f"comic.{extension}"
    comic.write_bytes(b"data")
    code = f"""
import logging, sys
from pathlib import Path
{setup}
logging.basicConfig(stream=sys.stdout, format="LOG %(message)s")
import darkseid.archivers
from darkseid.archivers import {submodule}, ArchiverFactory
from darkseid.comic import Comic
from darkseid.utils import get_recursive_filelist
path = Path({str(comic)!r})
exported = {{}}
exec("from darkseid.archivers import *", exported)
print("RESULT", [
    {submodule}.{flag},
    darkseid.archivers.{flag},
    hasattr(darkseid.archivers, "{archiver}"),
    "{archiver}" in exported,
    ".{extension}" in ArchiverFactory.get_supported_extensions(),
    ArchiverFactory.is_supported(path),
    type(ArchiverFactory.create_archiver(path)).__name__ == "{archiver}",
    type(Comic(path)._archiver).__name__ == "{archiver}",
    path in get_recursive_filelist([path.parent]),
])
"""
    lines = _run(code).splitlines()
    result = next(line for line in lines if line.startswith("RESULT "))
    return result.removeprefix("RESULT "), [line for line in lines if line.startswith("LOG ")]


@pytest.mark.parametrize("optional", OPTIONAL)
def test_working_optional_module_enables_its_format(tmp_path, optional):
    """With a working optional module, its format is reported as supported everywhere."""
    pytest.importorskip(optional[0])
    result, logged = _support_report(tmp_path, "", optional)
    assert result == str([True] * 9)
    assert logged == []


@pytest.mark.parametrize("optional", OPTIONAL)
def test_missing_optional_module_disables_its_format(tmp_path, optional):
    """Without an optional module, its format isn't reported as supported anywhere."""
    setup = f'sys.modules["{optional[0]}"] = None  # Makes the module look uninstalled'
    result, logged = _support_report(tmp_path, setup, optional)
    assert result == str([False] * 9)
    assert logged == []


@pytest.mark.parametrize("error", ["ImportError", "OSError"])
@pytest.mark.parametrize("optional", OPTIONAL)
def test_broken_optional_module_disables_its_format(tmp_path, optional, error):
    """A module that is installed but can't be imported is the same as a missing one."""
    module = optional[0]
    (tmp_path / f"{module}.py").write_text(f'raise {error}("missing native library")')
    setup = f"sys.path.insert(0, {str(tmp_path)!r})"
    result, logged = _support_report(tmp_path, setup, optional)
    assert result == str([False] * 9)
    assert logged == [f"LOG '{module}' is installed but can't be used"]


@pytest.mark.parametrize("error", ["ImportError", "OSError"])
@pytest.mark.parametrize("optional", OPTIONAL)
def test_archiver_used_directly_with_broken_module(tmp_path, optional, error):
    """An archiver created without the factory still fails in the documented ways."""
    module, extension, submodule, archiver, _ = optional
    (tmp_path / f"{module}.py").write_text(f'raise {error}("missing native library")')
    comic = tmp_path / f"comic.{extension}"
    comic.write_bytes(b"data")
    code = f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(tmp_path)!r})
from darkseid.archivers import ArchiverReadError
from darkseid.archivers.{submodule} import {archiver}
archive = {archiver}(Path({str(comic)!r}))
for read in (
    lambda: archive.read_file("page_001.png"),
    lambda: archive.read_file("ComicInfo.xml"),
    archive.get_filename_list,
):
    try:
        read()
    except ArchiverReadError:
        print("ArchiverReadError")
print(archive.test(), archive.write_file("a.xml", "a"), archive.remove_files(["a.xml"]))
"""
    assert _run(code).splitlines() == [*["ArchiverReadError"] * 3, "False False False"]
    assert comic.read_bytes() == b"data"


def test_registered_archiver_overrides_optional_one():
    """A custom archiver for an optional format is used without loading its module."""
    code = """
import sys
from pathlib import Path
from darkseid.archivers import ArchiverFactory, ZipArchiver
ArchiverFactory.register_archiver(".pdf", ZipArchiver)
print(type(ArchiverFactory.create_archiver(Path("a.pdf"))).__name__, "pymupdf" in sys.modules)
ArchiverFactory.clear_registry()
print(type(ArchiverFactory.create_archiver(Path("a.pdf"))).__name__ != "ZipArchiver")
"""
    assert _run(code).splitlines() == ["ZipArchiver False", "True"]


def test_py7zr_without_io_disables_cb7(tmp_path):
    """Versions of py7zr before 1.0 lack py7zr.io, which darkseid needs."""
    package = tmp_path / "py7zr"
    package.mkdir()
    (package / "__init__.py").write_text("class SevenZipFile: pass")
    setup = f"sys.path.insert(0, {str(tmp_path)!r})"
    result, logged = _support_report(tmp_path, setup, OPTIONAL[0])
    assert result == str([False] * 9)
    assert logged == ["LOG 'py7zr' is installed but can't be used"]


def test_stubbed_module_counts_as_working():
    """A stub in sys.modules, as test suites use, is accepted although it has no spec."""
    code = """
import sys, types
sys.modules["pymupdf"] = types.ModuleType("pymupdf")
from darkseid.archivers import ArchiverFactory
print(".pdf" in ArchiverFactory.get_supported_extensions())
"""
    assert _run(code) == "True"


def test_broken_xmlschema_is_not_reported_as_invalid_metadata(tmp_path):
    """A required module that can't be imported raises instead of failing validation."""
    (tmp_path / "xmlschema.py").write_text('raise ImportError("missing dependency")')
    code = f"""
import sys
sys.path.insert(0, {str(tmp_path)!r})
from darkseid.validate import SchemaVersion, ValidateMetadata
validator = ValidateMetadata(b"<ComicInfo/>")
for check in (
    validator.validate,
    validator.validate_all,
    lambda: validator.get_validation_errors(SchemaVersion.COMIC_INFO_V2),
    lambda: ValidateMetadata.load_schema(SchemaVersion.COMIC_INFO_V2),
):
    try:
        print("returned", check())
    except ImportError as e:
        print(e)
"""
    assert _run(code).splitlines() == ["missing dependency"] * 4


def test_lazy_module_loads_on_first_use():
    """The module is imported when an attribute is needed, not before."""
    code = """
import sys
from darkseid._lazy import LazyModule
module = LazyModule("xmlschema")
print("xmlschema" in sys.modules, module.XMLSchema11.__name__, "xmlschema" in sys.modules)
"""
    assert _run(code) == "False XMLSchema11 True"


def test_lazy_module_missing(monkeypatch):
    """A missing module raises ImportError when it is used."""
    monkeypatch.setitem(sys.modules, "xmlschema", None)
    module = LazyModule("xmlschema")
    with pytest.raises(ImportError):
        _ = module.anything
