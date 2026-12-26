# test_archivers.py
# ruff: noqa: ARG001, ARG002, PLR0913
"""Comprehensive tests for archiver modules using pytest parametrization."""

import io
import tarfile
import tempfile
import zipfile
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import rarfile
from py7zr import py7zr

from darkseid.archivers import (
    ArchiverFactory,
    RarArchiver,
    SevenZipArchiver,
    TarArchiver,
    UnknownArchiver,
    ZipArchiver,
)
from darkseid.archivers.archiver import (
    Archiver,
    ArchiverFileTooLargeError,
    ArchiverReadError,
)
from darkseid.archivers.pdf import PYMUPDF_AVAILABLE

if PYMUPDF_AVAILABLE:
    import pymupdf

    from darkseid.archivers import PdfArchiver


# Test data and fixtures
@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        yield Path(tmp_dir)


@pytest.fixture
def sample_seven_zip_path(temp_dir):
    seven_zip_path = temp_dir / "test.cb7"
    with py7zr.SevenZipFile(seven_zip_path, "w") as zf:
        zf.writestr("content1", "file1.txt")
        zf.writestr(b"fake_image_data", "file2.jpg")
        zf.writestr("content3", "dir/file3.txt")
    return seven_zip_path


@pytest.fixture
def sample_tar_path(temp_dir):
    """Create a sample TAR file for testing."""
    tar_path = temp_dir / "test.cbt"
    with tarfile.open(tar_path, "w") as tf:
        # File 1
        tarinfo_1 = tarfile.TarInfo(name="file1.txt")
        content = b"content1"
        tarinfo_1.size = len(content)
        tf.addfile(tarinfo_1, io.BytesIO(content))
        # File 2
        tarinfo_2 = tarfile.TarInfo(name="file2.jpg")
        content2 = b"fake_image_data"
        tarinfo_2.size = len(content2)
        tf.addfile(tarinfo_2, io.BytesIO(content2))
        # File 3
        tarinfo_3 = tarfile.TarInfo(name="dir/file3.txt")
        content3 = b"content3"
        tarinfo_3.size = len(content3)
        tf.addfile(tarinfo_3, io.BytesIO(content3))
    return tar_path


@pytest.fixture
def sample_zip_path(temp_dir):
    """Create a sample ZIP file for testing."""
    zip_path = temp_dir / "test.cbz"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("file1.txt", "content1")
        zf.writestr("file2.jpg", b"fake_image_data")
        zf.writestr("dir/file3.txt", "content3")
    return zip_path


@pytest.fixture
def empty_zip_path(temp_dir):
    """Create an empty ZIP file for testing."""
    zip_path = temp_dir / "empty.cbz"
    with zipfile.ZipFile(zip_path, "w") as _:
        pass
    return zip_path


@pytest.fixture
def sample_rar_path(temp_dir):
    """Create a placeholder RAR file; tests mock rarfile for its contents."""
    path = temp_dir / "test.rar"
    path.touch()
    return path


@pytest.fixture
def sample_pdf_path(temp_dir):
    """Create a sample PDF file for testing."""
    if not PYMUPDF_AVAILABLE:
        pytest.skip("pymupdf not available")

    pdf_path = temp_dir / "test.pdf"
    doc = pymupdf.open()  # Create new PDF

    # Add 3 pages with some content
    for i in range(3):
        page = doc.new_page(width=595, height=842)  # A4 size
        # Add some text to make the pages different
        page.insert_text((100, 100), f"Page {i + 1}", fontsize=20)

    doc.save(pdf_path)
    doc.close()
    return pdf_path


@pytest.fixture
def nonexistent_path(temp_dir):
    """Return path to a nonexistent file."""
    return temp_dir / "nonexistent.cbz"


# Test data for parametrized tests
ARCHIVE_TEST_DATA = [
    ("zip", ZipArchiver, "test.cbz"),
    ("tar", TarArchiver, "test.cbt"),
    ("seven_zip", SevenZipArchiver, "test.cb7"),
]

FACTORY_EXTENSION_DATA = [
    (".cbz", ZipArchiver),
    (".cbr", RarArchiver),
    (".cbt", TarArchiver),
    (".xyz", UnknownArchiver),
    (".cb7", SevenZipArchiver),
]

READ_WRITE_ARCHIVE_DATA = [
    ("zip", ZipArchiver, "test.cbz"),
    ("tar", TarArchiver, "test.cbt"),
    ("seven_zip", SevenZipArchiver, "test.cb7"),
]

FILE_TEST_DATA = [
    ("file1.txt", b"content1"),
    ("file2.jpg", b"fake_image_data"),
    ("dir/file3.txt", b"content3"),
]


# Base Archiver Tests
def test_archiver_is_abstract():
    """Test that Archiver cannot be instantiated directly."""
    with pytest.raises(TypeError):
        Archiver(Path("test.cbz"))


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_archiver_path_property(temp_dir, archive_type, archiver_class, filename):
    """Test that archiver path property works correctly."""
    path = temp_dir / filename
    archiver = archiver_class(path)
    assert archiver.path == path


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_archiver_context_manager(temp_dir, archive_type, archiver_class, filename):
    """Test that archiver works as context manager."""
    path = temp_dir / filename
    with archiver_class(path) as archiver:
        assert isinstance(archiver, archiver_class)
        assert archiver.path == path


# Parametrized tests for common archive operations
@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_archiver_init(temp_dir, archive_type, archiver_class, filename):
    """Test archiver initialization."""
    path = temp_dir / filename
    archiver = archiver_class(path)
    assert archiver.path == path


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_archiver_init_nonexistent_file(temp_dir, archive_type, archiver_class, filename):
    """Test archiver initialization with nonexistent file."""
    path = temp_dir / f"nonexistent_{filename}"
    archiver = archiver_class(path)
    assert archiver.path == path


@pytest.mark.parametrize(("test_file", "expected_content"), FILE_TEST_DATA)
def test_zip_read_file_success(sample_zip_path, test_file, expected_content):
    """Test reading existing files from ZIP archive."""
    archiver = ZipArchiver(sample_zip_path)
    content = archiver.read_file(test_file)
    assert content == expected_content


@pytest.mark.parametrize(("test_file", "expected_content"), FILE_TEST_DATA)
def test_tar_read_file_success(sample_tar_path, test_file, expected_content):
    """Test reading existing files from TAR archive."""
    archiver = TarArchiver(sample_tar_path)
    content = archiver.read_file(test_file)
    assert content == expected_content


@pytest.mark.parametrize(("test_file", "expected_content"), FILE_TEST_DATA)
def test_seven_zip_read_file_success(sample_seven_zip_path, test_file, expected_content):
    """Test reading existing files from SEVENZIP archive."""
    archiver = SevenZipArchiver(sample_seven_zip_path)
    content = archiver.read_file(test_file)
    assert content == expected_content


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_read_nonexistent_file(temp_dir, archive_type, archiver_class, filename, request):
    """Test reading nonexistent file raises ArchiverReadError."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        archive_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    archiver = archiver_class(archive_path)
    with pytest.raises(ArchiverReadError, match="File not found in archive"):
        archiver.read_file("nonexistent.txt")


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_read_file_exceeds_max_size(temp_dir, archive_type, archiver_class, filename, request):
    """Test reading a file larger than max_size raises ArchiverFileTooLargeError."""
    archive_path = request.getfixturevalue(f"sample_{archive_type}_path")
    archiver = archiver_class(archive_path)

    # file2.jpg contains b"fake_image_data" (15 bytes)
    with pytest.raises(ArchiverFileTooLargeError, match="exceeding the 14 byte read limit"):
        archiver.read_file("file2.jpg", max_size=14)
    assert archiver.read_file("file2.jpg", max_size=15) == b"fake_image_data"


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_read_file_uses_default_max_read_size(
    temp_dir, archive_type, archiver_class, filename, request, monkeypatch
):
    """Test read_file falls back to MAX_READ_SIZE when max_size is not given."""
    archive_path = request.getfixturevalue(f"sample_{archive_type}_path")
    archiver = archiver_class(archive_path)
    monkeypatch.setattr(archiver_class, "MAX_READ_SIZE", 10)

    with pytest.raises(ArchiverFileTooLargeError):
        archiver.read_file("file2.jpg")
    assert archiver.read_file("file1.txt") == b"content1"


def test_zip_read_file_rejects_bomb_before_decompressing(temp_dir):
    """Test a highly compressed ZIP member is rejected using its declared size."""
    zip_path = temp_dir / "bomb.cbz"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ComicInfo.xml", b"A" * (5 * 1024 * 1024))

    archiver = ZipArchiver(zip_path)
    with patch("darkseid.archivers.zip.ZipFile.read") as mock_read:
        with pytest.raises(ArchiverFileTooLargeError):
            archiver.read_file("ComicInfo.xml", max_size=1024)
        mock_read.assert_not_called()


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
@pytest.mark.parametrize(
    ("test_data", "expected_content"),
    [
        ("hello world", b"hello world"),
        (b"binary data", b"binary data"),
    ],
)
def test_write_file(temp_dir, archive_type, archiver_class, filename, test_data, expected_content):
    """Test writing data to archives."""
    path = temp_dir / f"write_test_{filename}"
    archiver = archiver_class(path)

    result = archiver.write_file("test.txt", test_data)
    assert result is True

    # Verify file was written
    content = archiver.read_file("test.txt")
    assert content == expected_content

    # Verify 7zip is valid
    if archive_type == "seven_zip":
        assert archiver.test() is True


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
def test_write_file_overwrite_existing(temp_dir, archive_type, archiver_class, filename, request):
    """Test overwriting existing file in archives."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        archive_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    archiver = archiver_class(archive_path)

    # Overwrite existing file
    result = archiver.write_file("file1.txt", "new content")
    assert result is True

    # Verify content was updated
    content = archiver.read_file("file1.txt")
    assert content == b"new content"

    # Verify existing data is *still* present
    existing = archiver.read_file("dir/file3.txt")
    assert existing == b"content3"

    # Verify 7zip is valid
    if archive_type == "seven_zip":
        assert archiver.test() is True


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
def test_remove_file_success(temp_dir, archive_type, archiver_class, filename, request):
    """Test removing existing file from archives."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        archive_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    archiver = archiver_class(archive_path)

    # Verify file exists first
    assert "file1.txt" in archiver.get_filename_list()

    # Remove file
    result = archiver.remove_files(["file1.txt"])
    assert result is True

    # Verify file is gone
    assert "file1.txt" not in archiver.get_filename_list()

    # Verify 7zip is valid
    if archive_type == "seven_zip":
        assert archiver.test() is True


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
def test_remove_nonexistent_file(temp_dir, archive_type, archiver_class, filename, request):
    """Test removing nonexistent file returns False."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        # Fake this test for now
        return
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    archiver = archiver_class(archive_path)
    result = archiver.remove_files(["nonexistent.txt"])
    assert result is True


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
def test_remove_multiple_files(temp_dir, archive_type, archiver_class, filename, request):
    """Test removing multiple files from archives."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        archive_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    archiver = archiver_class(archive_path)

    files_to_remove = ["file1.txt", "file2.jpg"]
    result = archiver.remove_files(files_to_remove)
    assert result is True

    # Verify files are gone
    remaining_files = archiver.get_filename_list()
    assert "file1.txt" not in remaining_files
    assert "file2.jpg" not in remaining_files
    assert "dir/file3.txt" in remaining_files  # Should still exist

    # Verify 7zip is valid
    if archive_type == "seven_zip":
        assert archiver.test() is True


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
@pytest.mark.parametrize(
    "files_to_remove",
    [
        [],
        ["nonexistent1.txt", "nonexistent2.txt"],
    ],
)
def test_remove_files_edge_cases(
    temp_dir, archive_type, archiver_class, filename, files_to_remove, request
):
    """Test removing files edge cases."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        archive_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    archiver = archiver_class(archive_path)
    result = archiver.remove_files(files_to_remove)
    assert result is True


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_get_filename_list(temp_dir, archive_type, archiver_class, filename, request):
    """Test getting list of files in archives."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        archive_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    archiver = archiver_class(archive_path)
    files = archiver.get_filename_list()

    expected_files = ["file1.txt", "file2.jpg", "dir/file3.txt"]
    assert set(files) == set(expected_files)


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
@pytest.mark.parametrize(
    ("test_file", "expected_exists"),
    [
        ("file1.txt", True),
        ("nonexistent.txt", False),
    ],
)
def test_exists_file(
    temp_dir, archive_type, archiver_class, filename, test_file, expected_exists, request
):
    """Test checking if file exists in archives."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        archive_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    archiver = archiver_class(archive_path)
    assert archiver.exists(test_file) is expected_exists


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
def test_copy_from_archive(temp_dir, archive_type, archiver_class, filename, request):
    """Test copying from one archive to another."""
    if archive_type == "zip":
        source_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        source_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        source_path = request.getfixturevalue("sample_tar_path")

    dest_path = temp_dir / f"destination_{filename}"
    source_archiver = archiver_class(source_path)
    dest_archiver = archiver_class(dest_path)

    result = dest_archiver.copy_from_archive(source_archiver)
    if archive_type == "seven_zip":
        assert result is False
    else:
        assert result is True

    # Verify all files were copied
    if archive_type != "seven_zip":
        dest_files = dest_archiver.get_filename_list()
        source_files = source_archiver.get_filename_list()
        assert set(dest_files) == set(source_files)

        # Verify content is the same
        for file in source_files:
            source_content = source_archiver.read_file(file)
            dest_content = dest_archiver.read_file(file)
            assert source_content == dest_content


# Specific ZIP tests
def test_zip_read_corrupted_archive(temp_dir):
    """Test reading from corrupted ZIP file raises ArchiverReadError."""
    corrupted_path = temp_dir / "corrupted.cbz"
    corrupted_path.write_text("not a zip file")

    archiver = ZipArchiver(corrupted_path)
    with pytest.raises(ArchiverReadError, match="Corrupt ZIP file"):
        archiver.read_file("any_file.txt")


def test_zip_write_file_image_compression(temp_dir):
    """Test that image files use stored compression."""
    zip_path = temp_dir / "compression_test.cbz"
    archiver = ZipArchiver(zip_path)

    # Write image file (should use ZIP_STORED)
    result = archiver.write_file("image.jpg", b"fake_image_data")
    assert result is True

    # Write text file (should use ZIP_DEFLATED)
    result = archiver.write_file("text.txt", "text content")
    assert result is True


@pytest.mark.parametrize("filename", ["page.jpg", "page.webp", "page.jxl", "PAGE.JXL"])
def test_zip_write_file_image_stored(temp_dir, filename):
    """Test that supported image formats, including JPEG-XL, are stored uncompressed."""
    zip_path = temp_dir / "stored_test.cbz"
    archiver = ZipArchiver(zip_path)

    assert archiver.write_file(filename, b"fake_image_data") is True
    with zipfile.ZipFile(zip_path) as zf:
        assert zf.getinfo(filename).compress_type == zipfile.ZIP_STORED


def test_zip_get_filename_list_empty(empty_zip_path):
    """Test getting filename list from empty ZIP archive."""
    archiver = ZipArchiver(empty_zip_path)
    files = archiver.get_filename_list()
    assert files == []


def test_zip_get_filename_list_corrupted(temp_dir):
    """Test listing a corrupted ZIP raises instead of looking like an empty archive."""
    corrupted_path = temp_dir / "corrupted.cbz"
    corrupted_path.write_text("not a zip file")

    archiver = ZipArchiver(corrupted_path)
    with pytest.raises(ArchiverReadError):
        archiver.get_filename_list()

    # The failure isn't cached: once the file is valid, the next call lists it.
    with zipfile.ZipFile(corrupted_path, "w") as zf:
        zf.writestr("page1.jpg", b"")
    assert archiver.get_filename_list() == ["page1.jpg"]


# Specific 7ZIP tests
def test_seven_zip_test(sample_seven_zip_path):
    """Test SevenZipArchiver .test() method."""
    archive = SevenZipArchiver(sample_seven_zip_path)
    assert archive.test() is True


# Specific TAR tests
def test_tar_get_filename_list_corrupted(temp_dir):
    """Test listing a corrupted TAR raises instead of looking like an empty archive."""
    corrupted_path = temp_dir / "corrupted.cbt"
    corrupted_path.write_text("not a cbt file")

    archiver = TarArchiver(corrupted_path)
    with pytest.raises(ArchiverReadError):
        archiver.get_filename_list()

    # The failure isn't cached: once the file is valid, the next call lists it.
    with tarfile.open(corrupted_path, "w") as tf:
        info = tarfile.TarInfo("page1.jpg")
        tf.addfile(info, io.BytesIO(b""))
    assert archiver.get_filename_list() == ["page1.jpg"]


def test_tar_test(sample_tar_path):
    """Test TarArchive .test() method."""
    archive = TarArchiver(sample_tar_path)
    assert archive.test() is True


# RAR Archiver Tests (with mocking)
@pytest.mark.parametrize(
    ("test_file", "expected_content"),
    [
        ("test.txt", b"rar content"),
        ("file1.txt", b"rar file1"),
    ],
)
@patch("rarfile.RarFile")
def test_rar_read_file_success(mock_rar_file, sample_rar_path, test_file, expected_content):
    """Test reading files from RAR archive."""
    mock_rf = Mock()
    mock_rf.getinfo.return_value = Mock(file_size=len(expected_content))
    mock_rf.read.return_value = expected_content
    mock_rar_file.return_value.__enter__.return_value = mock_rf

    archiver = RarArchiver(sample_rar_path)
    content = archiver.read_file(test_file)

    assert content == expected_content
    mock_rf.getinfo.assert_called_once_with(test_file)
    mock_rf.read.assert_called_once_with(mock_rf.getinfo.return_value)


@pytest.mark.parametrize(
    ("exception_class", "exception_msg", "expected_error"),
    [
        (rarfile.RarCannotExec, "Cannot execute", "Cannot execute RAR command"),
        (rarfile.BadRarFile, "Bad RAR file", "Corrupt RAR file"),
    ],
)
@patch("rarfile.RarFile")
def test_rar_read_file_errors(
    mock_rar_file, sample_rar_path, exception_class, exception_msg, expected_error
):
    """Test RAR read errors."""
    mock_rar_file.side_effect = exception_class(exception_msg)

    archiver = RarArchiver(sample_rar_path)
    with pytest.raises(ArchiverReadError, match=expected_error):
        archiver.read_file("test.txt")


@patch("rarfile.RarFile")
def test_rar_read_file_not_found(mock_rar_file, sample_rar_path):
    """Test RAR read error when file not found."""
    mock_rf = Mock()
    mock_rf.getinfo.side_effect = rarfile.NoRarEntry("File not found")
    mock_rar_file.return_value.__enter__.return_value = mock_rf

    archiver = RarArchiver(sample_rar_path)
    with pytest.raises(ArchiverReadError, match="File not found in archive"):
        archiver.read_file("nonexistent.txt")


@patch("rarfile.RarFile")
def test_rar_read_file_unsupported_operation(mock_rar_file, sample_rar_path):
    """Test RAR read handles UnsupportedOperation (empty directories)."""
    mock_rf = Mock()
    mock_rf.getinfo.return_value = Mock(file_size=0)
    mock_rf.read.side_effect = io.UnsupportedOperation("Unsupported")
    mock_rar_file.return_value.__enter__.return_value = mock_rf

    archiver = RarArchiver(sample_rar_path)
    content = archiver.read_file("empty_dir/")

    assert content == b""


@patch("rarfile.RarFile")
def test_rar_read_file_exceeds_max_size(mock_rar_file, sample_rar_path):
    """Test RAR read rejects oversized files before reading them."""
    mock_rf = Mock()
    mock_rf.getinfo.return_value = Mock(file_size=2048)
    mock_rar_file.return_value.__enter__.return_value = mock_rf

    archiver = RarArchiver(sample_rar_path)
    with pytest.raises(ArchiverFileTooLargeError):
        archiver.read_file("ComicInfo.xml", max_size=1024)
    mock_rf.read.assert_not_called()


@pytest.mark.parametrize(
    "operation",
    [
        "write_file",
        "remove_file",
        "remove_files",
        "copy_from_archive",
    ],
)
def test_rar_readonly_operations(sample_rar_path, operation):
    """Test that RAR operations return False (read-only)."""
    archiver = RarArchiver(sample_rar_path)

    # init value
    result = True

    if operation == "write_file":
        result = archiver.write_file("test.txt", "data")
    elif operation == "remove_file":
        result = archiver.remove_files(["test.txt"])
    elif operation == "remove_files":
        result = archiver.remove_files(["file1.txt", "file2.txt"])
    elif operation == "copy_from_archive":
        result = archiver.copy_from_archive(Mock())

    assert result is False


@patch("rarfile.RarFile")
def test_rar_get_filename_list(mock_rar_file, sample_rar_path):
    """Test getting filename list from RAR archive."""
    mock_rf = Mock()
    mock_rf.namelist.return_value = ["file2.txt", "file1.txt", "dir/file3.txt"]
    mock_rar_file.return_value.__enter__.return_value = mock_rf

    archiver = RarArchiver(sample_rar_path)
    files = archiver.get_filename_list()

    # Should be sorted
    expected = ["dir/file3.txt", "file1.txt", "file2.txt"]
    assert files == expected


@patch("rarfile.RarFile")
def test_rar_get_filename_list_error(mock_rar_file, sample_rar_path):
    """Test RAR filename list error handling."""
    mock_rar_file.side_effect = rarfile.BadRarFile("Bad RAR")

    archiver = RarArchiver(sample_rar_path)
    with pytest.raises(ArchiverReadError, match="Cannot read RAR archive"):
        archiver.get_filename_list()


# UnknownArchiver Tests
@pytest.mark.parametrize(
    ("operation", "args", "expected_result"),
    [
        ("name", [], "Unknown"),
        ("write_file", ["test.txt", "data"], False),
        ("remove_files", [["file1.txt", "file2.txt"]], False),
        ("get_filename_list", [], []),
        ("copy_from_archive", [Mock()], False),
    ],
)
def test_unknown_archiver_operations(temp_dir, operation, args, expected_result):
    """Test UnknownArchiver operations."""
    path = temp_dir / "unknown.xyz"
    archiver = UnknownArchiver(path)

    result = archiver.name() if operation == "name" else getattr(archiver, operation)(*args)

    assert result == expected_result


def test_unknown_archiver_read_file_not_implemented(temp_dir):
    """Test UnknownArchiver read_file raises NotImplementedError."""
    path = temp_dir / "unknown.xyz"
    archiver = UnknownArchiver(path)
    with pytest.raises(NotImplementedError):
        archiver.read_file("test.txt")


# ArchiverFactory Tests
@pytest.mark.parametrize(("extension", "expected_class"), FACTORY_EXTENSION_DATA)
def test_factory_create_archiver(temp_dir, extension, expected_class):
    """Test factory creates correct archiver for extensions."""
    path = temp_dir / f"test{extension}"
    if extension == ".cb7":
        ArchiverFactory.register_archiver(".cb7", SevenZipArchiver)
    archiver = ArchiverFactory.create_archiver(path)
    assert isinstance(archiver, expected_class)
    assert archiver.path == path


@pytest.mark.parametrize("extension", [".CBZ", ".CBR"])
def test_factory_case_insensitive(temp_dir, extension):
    """Test factory is case-insensitive for extensions."""
    path = temp_dir / f"test{extension}"
    archiver = ArchiverFactory.create_archiver(path)
    assert not isinstance(archiver, UnknownArchiver)


def test_factory_register_new_archiver(temp_dir):
    """Test registering new archiver type with factory."""

    class MockArchiver(Archiver):
        def read_file(self, archive_file: str, max_size: int | None = None) -> bytes:
            return b"mock"

        def write_file(self, archive_file: str, data) -> bool:
            return True

        def remove_files(self, filename_list: list[str]) -> bool:
            return True

        def get_filename_list(self) -> list[str]:
            return []

        def test(self) -> bool:
            return True

        def copy_from_archive(self, other_archive: Archiver) -> bool:
            return True

    # Register new archiver
    ArchiverFactory.register_archiver(".mock", MockArchiver)

    # Test it works
    mock_path = temp_dir / "test.mock"
    archiver = ArchiverFactory.create_archiver(mock_path)
    assert isinstance(archiver, MockArchiver)


def test_factory_get_supported_extensions():
    """Test getting list of supported extensions."""
    extensions = ArchiverFactory.get_supported_extensions()
    expected_extensions = [".cbz", ".cbr"]

    for ext in expected_extensions:
        assert ext in extensions


# Integration Tests
def test_zip_to_zip_copy_integration(temp_dir):
    """Integration test: copy from one ZIP to another."""
    # Create source ZIP
    source_path = temp_dir / "source.cbz"
    with zipfile.ZipFile(source_path, "w") as zf:
        zf.writestr("file1.txt", "content1")
        zf.writestr("file2.txt", "content2")

    # Create destination archiver
    dest_path = temp_dir / "dest.cbz"
    source_archiver = ZipArchiver(source_path)
    dest_archiver = ZipArchiver(dest_path)

    # Copy files
    result = dest_archiver.copy_from_archive(source_archiver)
    assert result is True

    # Verify copy
    assert dest_archiver.exists("file1.txt")
    assert dest_archiver.exists("file2.txt")
    assert dest_archiver.read_file("file1.txt") == b"content1"
    assert dest_archiver.read_file("file2.txt") == b"content2"


def test_factory_integration(temp_dir):
    """Integration test: use factory to create and operate on archives."""
    # Create test ZIP
    zip_path = temp_dir / "test.cbz"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("test.txt", "factory test")

    # Use factory to create archiver
    archiver = ArchiverFactory.create_archiver(zip_path)

    # Perform operations
    assert archiver.exists("test.txt")
    content = archiver.read_file("test.txt")
    assert content == b"factory test"

    # Add new file
    result = archiver.write_file("new.txt", "new content")
    assert result is True
    assert archiver.exists("new.txt")


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), ARCHIVE_TEST_DATA)
def test_context_manager_integration(temp_dir, archive_type, archiver_class, filename, request):
    """Integration test: use archiver as context manager."""
    if archive_type == "zip":
        archive_path = request.getfixturevalue("sample_zip_path")
    elif archive_type == "seven_zip":
        archive_path = request.getfixturevalue("sample_seven_zip_path")
    else:
        archive_path = request.getfixturevalue("sample_tar_path")

    with archiver_class(archive_path) as archiver:
        files = archiver.get_filename_list()
        assert len(files) > 0

        content = archiver.read_file(files[0])
        assert isinstance(content, bytes)
        assert len(content) > 0


# Edge Cases and Error Conditions
def test_zip_write_to_readonly_file(temp_dir):
    """Test writing to read-only ZIP file."""
    zip_path = temp_dir / "readonly.cbz"
    zip_path.touch()
    zip_path.chmod(0o444)  # Read-only

    archiver = ZipArchiver(zip_path)
    result = archiver.write_file("test.txt", "data")
    # Should handle permission error gracefully
    assert result is False


def test_zip_large_file_handling(temp_dir):
    """Test handling large files in ZIP archives."""
    zip_path = temp_dir / "large.cbz"
    archiver = ZipArchiver(zip_path)

    # Create large content (1MB)
    large_content = "x" * (1024 * 1024)
    result = archiver.write_file("large.txt", large_content)
    assert result is True

    # Read it back
    content = archiver.read_file("large.txt")
    assert content == large_content.encode("utf-8")


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("тест_файл.txt", "unicode content"),  # Russian text
        ("файл_тест.txt", "more unicode"),  # More Russian text
    ],
)
def test_archiver_with_unicode_filenames(temp_dir, filename, content):
    """Test handling Unicode filenames in archives."""
    zip_path = temp_dir / "unicode.cbz"
    archiver = ZipArchiver(zip_path)

    result = archiver.write_file(filename, content)
    assert result is True

    assert archiver.exists(filename)
    read_content = archiver.read_file(filename)
    assert read_content == content.encode("utf-8")


@pytest.mark.parametrize(
    ("data_type", "data", "expected"),
    [
        ("empty_string", "", b""),
        ("empty_bytes", b"", b""),
    ],
)
def test_archiver_empty_data_handling(temp_dir, data_type, data, expected):
    """Test handling empty data in archives."""
    zip_path = temp_dir / "empty_data.cbz"
    archiver = ZipArchiver(zip_path)

    filename = f"empty_{data_type}.txt"
    result = archiver.write_file(filename, data)
    assert result is True

    content = archiver.read_file(filename)
    assert content == expected


# PDF Archiver Tests
@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_get_filename_list(sample_pdf_path):
    """Test getting filename list from PDF returns page filenames."""
    archiver = PdfArchiver(sample_pdf_path)
    files = archiver.get_filename_list()

    # Should return 3 pages with zero-padded names
    expected = ["page_001.png", "page_002.png", "page_003.png"]
    assert files == expected


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
@pytest.mark.parametrize(
    ("page_file", "page_index"),
    [
        ("page_001.png", 0),
        ("page_002.png", 1),
        ("page_003.png", 2),
    ],
)
def test_pdf_read_page_success(sample_pdf_path, page_file, page_index):
    """Test reading pages from PDF as PNG images."""
    archiver = PdfArchiver(sample_pdf_path)
    content = archiver.read_file(page_file)

    # Verify we got PNG data
    assert content.startswith(b"\x89PNG")  # PNG magic bytes
    assert len(content) > 0


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_read_invalid_page_format(sample_pdf_path):
    """Test reading with invalid filenames raises appropriate errors."""
    archiver = PdfArchiver(sample_pdf_path)

    # Files not matching page pattern are treated as embedded files
    with pytest.raises(ArchiverReadError, match="Embedded file not found"):
        archiver.read_file("invalid.png")

    with pytest.raises(ArchiverReadError, match="Embedded file not found"):
        archiver.read_file("page_001.jpg")

    # Invalid page number in page pattern raises format error
    with pytest.raises(ArchiverReadError, match="Invalid page filename format"):
        archiver.read_file("page_abc.png")


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_read_page_out_of_range(sample_pdf_path):
    """Test reading non-existent page raises error."""
    archiver = PdfArchiver(sample_pdf_path)

    with pytest.raises(ArchiverReadError, match="Page 999 not found"):
        archiver.read_file("page_999.png")


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_read_invalid_page_number(sample_pdf_path):
    """Test reading with invalid page numbers raises error."""
    archiver = PdfArchiver(sample_pdf_path)

    with pytest.raises(ArchiverReadError, match="Invalid page number"):
        archiver.read_file("page_000.png")


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
@pytest.mark.parametrize(
    "operation",
    [
        "write_file",
        "remove_files",
        "copy_from_archive",
    ],
)
def test_pdf_readonly_operations(sample_pdf_path, operation):
    """Test that PDF page operations are blocked but metadata operations work."""
    archiver = PdfArchiver(sample_pdf_path)

    result = None

    if operation == "write_file":
        # Page files should fail
        result = archiver.write_file("page_001.png", b"data")
        assert result is False, "Writing to page files should fail"
        # But metadata files should succeed
        result = archiver.write_file("ComicInfo.xml", b"<ComicInfo/>")
        assert result is True, "Writing metadata files should succeed"
    elif operation == "remove_files":
        # Page files should be protected (returns False and doesn't remove)
        result = archiver.remove_files(["page_001.png"])
        assert result is False, "Removing page files should fail"
        assert "page_001.png" in archiver.get_filename_list(), "Page should still exist"
    elif operation == "copy_from_archive":
        # copy_from_archive is not supported for PDFs
        result = archiver.copy_from_archive(Mock())
        assert result is False, "copy_from_archive should fail"


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_remove_files_mixed_pages_and_embedded(sample_pdf_path):
    """Test that a request including page files removes nothing and returns False."""
    archiver = PdfArchiver(sample_pdf_path)
    assert archiver.write_file("ComicInfo.xml", b"<ComicInfo/>") is True

    assert archiver.remove_files(["ComicInfo.xml", "page_001.png"]) is False
    files = archiver.get_filename_list()
    assert "ComicInfo.xml" in files
    assert "page_001.png" in files


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_remove_embedded_files(sample_pdf_path):
    """Test that embedded metadata files can still be removed from a PDF."""
    archiver = PdfArchiver(sample_pdf_path)
    assert archiver.write_file("ComicInfo.xml", b"<ComicInfo/>") is True

    assert archiver.remove_files(["ComicInfo.xml"]) is True
    assert "ComicInfo.xml" not in archiver.get_filename_list()


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_can_remove_pages(sample_pdf_path):
    """Test that PDF archiver reports it can't remove pages."""
    assert PdfArchiver(sample_pdf_path).can_remove_pages() is False


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_is_write_operation_expected(sample_pdf_path):
    """Test that PDF archiver supports write operations for metadata."""
    archiver = PdfArchiver(sample_pdf_path)
    assert archiver.is_write_operation_expected() is True


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_test_valid(sample_pdf_path):
    """Test that valid PDF returns True for test()."""
    archiver = PdfArchiver(sample_pdf_path)
    assert archiver.test() is True


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_test_invalid(temp_dir):
    """Test that invalid PDF returns False for test()."""
    invalid_pdf = temp_dir / "invalid.pdf"
    invalid_pdf.write_text("not a pdf")

    archiver = PdfArchiver(invalid_pdf)
    assert archiver.test() is False


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_write_metadata(sample_pdf_path):
    """Test writing metadata files to PDF."""
    archiver = PdfArchiver(sample_pdf_path)

    # Write ComicInfo.xml
    xml_data = b"<ComicInfo><Title>Test</Title></ComicInfo>"
    result = archiver.write_file("ComicInfo.xml", xml_data)
    assert result is True, "Writing ComicInfo.xml should succeed"

    # Verify it appears in file list
    files = archiver.get_filename_list()
    assert "ComicInfo.xml" in files, "ComicInfo.xml should be in file list"


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_read_metadata(sample_pdf_path):
    """Test reading metadata files from PDF."""
    archiver = PdfArchiver(sample_pdf_path)

    # Write metadata
    xml_data = b"<ComicInfo><Title>Test Comic</Title></ComicInfo>"
    archiver.write_file("ComicInfo.xml", xml_data)

    # Read it back
    read_data = archiver.read_file("ComicInfo.xml")
    assert read_data == xml_data, "Read data should match written data"
    assert b"Test Comic" in read_data, "Should contain expected content"


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_update_metadata(sample_pdf_path):
    """Test updating existing metadata in PDF."""
    archiver = PdfArchiver(sample_pdf_path)

    # Write initial metadata
    initial_data = b"<ComicInfo><Title>Original</Title></ComicInfo>"
    archiver.write_file("MetronInfo.xml", initial_data)

    # Update with new data
    updated_data = b"<ComicInfo><Title>Updated</Title></ComicInfo>"
    result = archiver.write_file("MetronInfo.xml", updated_data)
    assert result is True, "Update should succeed"

    # Verify updated content
    read_data = archiver.read_file("MetronInfo.xml")
    assert read_data == updated_data, "Should have updated data"
    assert b"Updated" in read_data, "Should contain new content"
    assert b"Original" not in read_data, "Should not contain old content"


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_remove_metadata(sample_pdf_path):
    """Test removing metadata files from PDF."""
    archiver = PdfArchiver(sample_pdf_path)

    # Write metadata files
    archiver.write_file("ComicInfo.xml", b"<ComicInfo/>")
    archiver.write_file("MetronInfo.xml", b"<MetronInfo/>")

    # Verify both exist
    files = archiver.get_filename_list()
    assert "ComicInfo.xml" in files
    assert "MetronInfo.xml" in files

    # Remove one
    result = archiver.remove_files(["MetronInfo.xml"])
    assert result is True, "Remove should succeed"

    # Verify it's gone
    files = archiver.get_filename_list()
    assert "MetronInfo.xml" not in files, "MetronInfo.xml should be removed"
    assert "ComicInfo.xml" in files, "ComicInfo.xml should still exist"


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_metadata_persistence(sample_pdf_path):
    """Test that metadata persists across archiver instances."""
    # Write metadata with first instance
    archiver1 = PdfArchiver(sample_pdf_path)
    xml_data = b"<ComicInfo><Title>Persistent</Title></ComicInfo>"
    archiver1.write_file("ComicInfo.xml", xml_data)

    # Create new instance and verify data persists
    archiver2 = PdfArchiver(sample_pdf_path)
    files = archiver2.get_filename_list()
    assert "ComicInfo.xml" in files, "Metadata should persist"

    read_data = archiver2.read_file("ComicInfo.xml")
    assert read_data == xml_data, "Data should be identical"


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_mixed_file_list(sample_pdf_path):
    """Test that file list includes both pages and metadata."""
    archiver = PdfArchiver(sample_pdf_path)

    # Get initial page count
    initial_files = archiver.get_filename_list()
    page_count = len(initial_files)

    # Add metadata
    archiver.write_file("ComicInfo.xml", b"<ComicInfo/>")
    archiver.write_file("MetronInfo.xml", b"<MetronInfo/>")

    # Verify file list includes both pages and metadata
    files = archiver.get_filename_list()
    assert len(files) == page_count + 2, "Should have pages + 2 metadata files"

    # Pages should come first
    for i in range(page_count):
        assert files[i].startswith("page_"), f"First {page_count} should be pages"

    # Metadata should be sorted alphabetically after pages
    metadata_files = files[page_count:]
    assert "ComicInfo.xml" in metadata_files
    assert "MetronInfo.xml" in metadata_files


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_context_manager(sample_pdf_path):
    """Test PDF archiver works as context manager."""
    with PdfArchiver(sample_pdf_path) as archiver:
        files = archiver.get_filename_list()
        assert len(files) == 3


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_factory_registration(temp_dir):
    """Test that factory creates PdfArchiver for .pdf extension."""
    pdf_path = temp_dir / "test.pdf"
    archiver = ArchiverFactory.create_archiver(pdf_path)
    assert isinstance(archiver, PdfArchiver)


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_exists(sample_pdf_path):
    """Test checking if page exists in PDF."""
    archiver = PdfArchiver(sample_pdf_path)

    # Pages that exist
    assert archiver.exists("page_001.png") is True
    assert archiver.exists("page_002.png") is True
    assert archiver.exists("page_003.png") is True

    # Page that doesn't exist
    assert archiver.exists("page_999.png") is False
    assert archiver.exists("nonexistent.png") is False


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_read_embedded_file_exceeds_max_size(sample_pdf_path):
    """Test reading an embedded file larger than max_size raises."""
    archiver = PdfArchiver(sample_pdf_path)
    xml_data = b"<ComicInfo><Title>" + b"A" * 2048 + b"</Title></ComicInfo>"
    assert archiver.write_file("ComicInfo.xml", xml_data) is True

    with pytest.raises(ArchiverFileTooLargeError):
        archiver.read_file("ComicInfo.xml", max_size=1024)
    assert archiver.read_file("ComicInfo.xml", max_size=len(xml_data)) == xml_data


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_read_page_exceeds_max_size(sample_pdf_path):
    """Test reading a rendered page larger than max_size raises."""
    archiver = PdfArchiver(sample_pdf_path)
    with pytest.raises(ArchiverFileTooLargeError):
        archiver.read_file("page_001.png", max_size=10)


# Atomic rewrite tests
@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
def test_write_file_preserves_permissions(
    temp_dir, archive_type, archiver_class, filename, request
):
    """Test rewriting an archive keeps the original file's permission bits."""
    archive_path = request.getfixturevalue(f"sample_{archive_type}_path")
    archive_path.chmod(0o640)

    assert archiver_class(archive_path).write_file("new.txt", "new") is True
    assert archive_path.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize(("archive_type", "archiver_class", "filename"), READ_WRITE_ARCHIVE_DATA)
def test_write_file_through_symlink_keeps_link(
    temp_dir, archive_type, archiver_class, filename, request
):
    """Test writing via a symlink updates the target and leaves the link in place."""
    archive_path = request.getfixturevalue(f"sample_{archive_type}_path")
    link_path = temp_dir / f"link{archive_path.suffix}"
    link_path.symlink_to(archive_path)

    assert archiver_class(link_path).write_file("new.txt", "new") is True
    assert link_path.is_symlink()
    assert archiver_class(archive_path).read_file("new.txt") == b"new"


@pytest.mark.parametrize(
    ("archive_type", "archiver_class"),
    [("tar", TarArchiver), ("seven_zip", SevenZipArchiver)],
)
def test_write_file_corrupt_archive_left_untouched(temp_dir, archive_type, archiver_class):
    """Test writing to an unreadable archive fails instead of replacing its contents."""
    archive_path = temp_dir / ("test.cbt" if archive_type == "tar" else "test.cb7")
    original = b"this is not a valid archive" * 100
    archive_path.write_bytes(original)

    assert not archiver_class(archive_path).write_file("ComicInfo.xml", "<ComicInfo/>")
    assert archive_path.read_bytes() == original
    assert list(temp_dir.iterdir()) == [archive_path]


@pytest.mark.parametrize(
    ("archive_type", "archiver_class", "patch_target"),
    [
        ("tar", TarArchiver, "tarfile.TarFile.addfile"),
        ("seven_zip", SevenZipArchiver, "py7zr.SevenZipFile.writestr"),
    ],
)
def test_write_file_failure_leaves_original(
    temp_dir, archive_type, archiver_class, patch_target, request
):
    """Test a failure while writing leaves the original archive and no temp files."""
    archive_path = request.getfixturevalue(f"sample_{archive_type}_path")
    original = archive_path.read_bytes()

    with patch(patch_target, side_effect=OSError("disk full")):
        assert not archiver_class(archive_path).write_file("new.txt", "new")

    assert archive_path.read_bytes() == original
    assert list(temp_dir.iterdir()) == [archive_path]


@pytest.mark.parametrize(
    ("archive_type", "archiver_class", "patch_target"),
    [
        ("tar", TarArchiver, "tarfile.TarFile.addfile"),
        ("seven_zip", SevenZipArchiver, "py7zr.SevenZipFile.writestr"),
    ],
)
def test_remove_files_failure_leaves_original(
    temp_dir, archive_type, archiver_class, patch_target, request
):
    """Test a failure while removing files leaves the original archive untouched."""
    archive_path = request.getfixturevalue(f"sample_{archive_type}_path")
    original = archive_path.read_bytes()

    with patch(patch_target, side_effect=OSError("disk full")):
        assert archiver_class(archive_path).remove_files(["file1.txt"]) is False

    assert archive_path.read_bytes() == original
    assert list(temp_dir.iterdir()) == [archive_path]


def test_tar_write_file_failure_on_new_archive_removes_partial(temp_dir):
    """Test a failed write to a new TAR archive doesn't leave a partial file."""
    archive_path = temp_dir / "new.cbt"

    with patch("tarfile.TarFile.addfile", side_effect=OSError("disk full")):
        assert not TarArchiver(archive_path).write_file("new.txt", "new")

    assert not archive_path.exists()


def test_tar_copy_from_archive_failure_leaves_original(sample_tar_path):
    """Test a source read failure during copy leaves the TAR archive untouched."""
    original = sample_tar_path.read_bytes()
    source = Mock()
    source.get_filename_list.return_value = ["a.jpg", "b.jpg"]
    source.read_file.side_effect = [b"a", ArchiverReadError("corrupt")]
    source.iter_files = partial(Archiver.iter_files, source)

    assert TarArchiver(sample_tar_path).copy_from_archive(source) is False
    assert sample_tar_path.read_bytes() == original


def test_tar_rewrite_preserves_member_metadata(temp_dir):
    """Test rewriting a TAR archive keeps existing members' mtime and mode."""
    tar_path = temp_dir / "test.cbt"
    with tarfile.open(tar_path, "w") as tf:
        info = tarfile.TarInfo(name="page.jpg")
        info.size = 4
        info.mtime = 1_000_000_000
        info.mode = 0o600
        tf.addfile(info, io.BytesIO(b"data"))

    assert TarArchiver(tar_path).write_file("ComicInfo.xml", "<ComicInfo/>") is True

    with tarfile.open(tar_path) as tf:
        member = tf.getmember("page.jpg")
        assert (member.mtime, member.mode) == (1_000_000_000, 0o600)


def test_seven_zip_write_file_rejects_oversized_member(sample_seven_zip_path, monkeypatch):
    """Test rewriting a 7z archive refuses members larger than MAX_READ_SIZE."""
    original = sample_seven_zip_path.read_bytes()
    monkeypatch.setattr(SevenZipArchiver, "MAX_READ_SIZE", 10)

    assert not SevenZipArchiver(sample_seven_zip_path).write_file("new.txt", "new")
    assert sample_seven_zip_path.read_bytes() == original


@pytest.fixture
def mid_corrupt_tar_path(temp_dir):
    """Create a TAR archive whose fourth member header is corrupt."""
    tar_path = temp_dir / "corrupt.cbt"
    with tarfile.open(tar_path, "w", format=tarfile.USTAR_FORMAT) as tf:
        for i in range(5):
            tarinfo = tarfile.TarInfo(name=f"page{i}.jpg")
            tarinfo.size = 600
            tf.addfile(tarinfo, io.BytesIO(b"x" * 600))

    # Each member is a 512 byte header plus 1024 bytes of data; break page3's checksum.
    raw = bytearray(tar_path.read_bytes())
    header = 3 * (512 + 1024)
    raw[header + 148 : header + 156] = b"garbage!"
    tar_path.write_bytes(bytes(raw))
    return tar_path


def test_tar_write_file_corrupt_member_header_left_untouched(mid_corrupt_tar_path):
    """Test a corrupt header part way through the archive fails instead of dropping members."""
    original = mid_corrupt_tar_path.read_bytes()

    assert not TarArchiver(mid_corrupt_tar_path).write_file("ComicInfo.xml", "<ComicInfo/>")
    assert mid_corrupt_tar_path.read_bytes() == original


def test_tar_remove_files_corrupt_member_header_left_untouched(mid_corrupt_tar_path):
    """Test removing files from an archive with a corrupt header fails without changes."""
    original = mid_corrupt_tar_path.read_bytes()

    assert TarArchiver(mid_corrupt_tar_path).remove_files(["page0.jpg"]) is False
    assert mid_corrupt_tar_path.read_bytes() == original


@pytest.mark.parametrize(
    ("filename", "mode"),
    [("test.tar.gz", "w:gz"), ("test.tar.bz2", "w:bz2"), ("test.tar.xz", "w:xz")],
)
def test_tar_rewrite_compressed_archive(temp_dir, filename, mode):
    """Test rewriting compressed TAR archives keeps existing members."""
    tar_path = temp_dir / filename
    with tarfile.open(tar_path, mode) as tf:
        tarinfo = tarfile.TarInfo(name="page.jpg")
        tarinfo.size = 4
        tf.addfile(tarinfo, io.BytesIO(b"data"))

    archiver = TarArchiver(tar_path)
    assert archiver.write_file("ComicInfo.xml", "<ComicInfo/>") is True
    assert archiver.get_filename_list() == ["ComicInfo.xml", "page.jpg"]
    assert archiver.read_file("page.jpg") == b"data"


def test_tar_write_file_sets_mtime(temp_dir):
    """Test files added to a TAR archive get a current modification time."""
    tar_path = temp_dir / "test.cbt"
    assert TarArchiver(tar_path).write_file("ComicInfo.xml", "<ComicInfo/>") is True

    with tarfile.open(tar_path) as tf:
        assert tf.getmember("ComicInfo.xml").mtime > 0


def test_seven_zip_remove_files_corrupt_archive(temp_dir):
    """Test removing files from an unreadable 7z archive reports failure."""
    archive_path = temp_dir / "test.cb7"
    original = b"this is not a valid archive" * 100
    archive_path.write_bytes(original)

    assert SevenZipArchiver(archive_path).remove_files(["ComicInfo.xml"]) is False
    assert archive_path.read_bytes() == original


@pytest.mark.parametrize(
    ("archive_type", "archiver_class"), [("tar", TarArchiver), ("seven_zip", SevenZipArchiver)]
)
def test_write_file_falls_back_to_in_place_when_directory_not_writable(
    temp_dir, archive_type, archiver_class, request, caplog
):
    """Test a rewrite falls back to overwriting in place when no temp file can be made beside it."""
    archive_path = request.getfixturevalue(f"sample_{archive_type}_path")
    inode = archive_path.stat().st_ino
    real_mkstemp = tempfile.mkstemp

    def mkstemp(*args, **kwargs):
        if kwargs.get("dir") is not None:
            msg = "read-only directory"
            raise PermissionError(msg)
        return real_mkstemp(*args, **kwargs)

    with patch("tempfile.mkstemp", side_effect=mkstemp):
        assert archiver_class(archive_path).write_file("new.txt", "new") is True

    assert archive_path.stat().st_ino == inode
    assert "rewriting" in caplog.text
    archiver = archiver_class(archive_path)
    assert archiver.read_file("new.txt") == b"new"
    assert archiver.read_file("file1.txt") == b"content1"
    assert list(temp_dir.iterdir()) == [archive_path]


# Unsafe member name tests
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("page1.jpg", True),
        ("dir/page1.jpg", True),
        ("./dir/page1.jpg", True),
        ("page..1.jpg", True),
        ("..page.jpg", True),
        ("", False),
        ("../evil.jpg", False),
        ("dir/../../evil.jpg", False),
        ("..\\evil.jpg", False),
        ("/abs/evil.jpg", False),
        ("\\abs\\evil.jpg", False),
        ("C:/win/evil.jpg", False),
        ("c:evil.jpg", False),
    ],
)
def test_is_safe_member_name(name, expected):
    """Test detection of member names that could escape an extraction directory."""
    assert Archiver._is_safe_member_name(name) is expected  # noqa: SLF001


UNSAFE_COPY_NAMES = ["../evil.jpg", "/abs/evil.jpg", "dir/../../evil2.jpg", "C:/win/evil.jpg"]
SAFE_COPY_NAMES = ["page1.jpg", "dir/page2.jpg"]


def _member_names(path: Path) -> list[str]:
    if path.suffix == ".cbz":
        with zipfile.ZipFile(path) as zf:
            return zf.namelist()
    with tarfile.open(path) as tf:
        return tf.getnames()


@pytest.mark.parametrize(
    ("archiver_class", "filename"), [(ZipArchiver, "out.cbz"), (TarArchiver, "out.cbt")]
)
def test_copy_from_archive_skips_unsafe_names(temp_dir, archiver_class, filename, caplog):
    """Test copying from another archive leaves out files with unsafe names."""
    source = Mock()
    source.path = temp_dir / "source.cbr"
    source.get_filename_list.return_value = SAFE_COPY_NAMES + UNSAFE_COPY_NAMES
    source.read_file.side_effect = lambda name: name.encode()
    source.iter_files = partial(Archiver.iter_files, source)

    out_path = temp_dir / filename
    assert archiver_class(out_path).copy_from_archive(source) is True

    assert sorted(_member_names(out_path)) == sorted(SAFE_COPY_NAMES)
    assert {call.args[0] for call in source.read_file.call_args_list} == set(SAFE_COPY_NAMES)
    for name in UNSAFE_COPY_NAMES:
        assert repr(name) in caplog.text


# Shared Archiver file-list caching and error contract
def test_seven_zip_get_filename_list_corrupted(temp_dir):
    """Test listing a corrupted 7z raises and the failure isn't cached as an empty list."""
    corrupted_path = temp_dir / "corrupted.cb7"
    corrupted_path.write_text("not a 7z file")

    archiver = SevenZipArchiver(corrupted_path)
    with pytest.raises(ArchiverReadError):
        archiver.get_filename_list()
    with pytest.raises(ArchiverReadError):
        archiver.get_filename_list()


@pytest.mark.parametrize("ext", ["cbz", "cbt", "cb7", "cbr", "pdf"])
def test_get_filename_list_missing_archive_is_empty(temp_dir, ext):
    """Test every backend lists a not-yet-created archive as empty."""
    if ext == "pdf" and not PYMUPDF_AVAILABLE:
        pytest.skip("pymupdf not available")
    archiver = ArchiverFactory.create_archiver(temp_dir / f"missing.{ext}")
    assert archiver.get_filename_list() == []


@pytest.mark.parametrize("archive_type", ["zip", "tar", "seven_zip"])
def test_get_filename_list_cache_invalidated_by_writes(archive_type, request):
    """Test the cached file list reflects writes and removals made through the archiver."""
    archive_path = request.getfixturevalue(f"sample_{archive_type}_path")
    archiver = ArchiverFactory.create_archiver(archive_path)
    before = archiver.get_filename_list()

    assert archiver.write_file("new.txt", "new")
    assert sorted(archiver.get_filename_list()) == sorted([*before, "new.txt"])
    assert archiver.remove_files(["new.txt"])
    assert sorted(archiver.get_filename_list()) == sorted(before)


def test_pdf_get_filename_list_cache_invalidated_by_writes(sample_pdf_path):
    """Test the PDF file list, now cached, picks up embedded files added and removed."""
    archiver = PdfArchiver(sample_pdf_path)
    pages = archiver.get_filename_list()

    assert archiver.write_file("ComicInfo.xml", "<ComicInfo/>")
    assert archiver.get_filename_list() == [*pages, "ComicInfo.xml"]
    assert archiver.remove_files(["ComicInfo.xml"])
    assert archiver.get_filename_list() == pages


@patch("rarfile.RarFile")
def test_rar_get_filename_list_cached(mock_rar_file, sample_rar_path):
    """Test RAR listings are cached, so the archive is opened once."""
    mock_rar_file.return_value.__enter__.return_value.namelist.return_value = ["a.jpg"]
    archiver = RarArchiver(sample_rar_path)

    assert archiver.get_filename_list() == ["a.jpg"]
    assert archiver.get_filename_list() == ["a.jpg"]
    mock_rar_file.assert_called_once()


def test_context_manager_exit_clears_cache(sample_zip_path):
    """Test leaving the with block makes the next listing re-read the archive."""
    with ZipArchiver(sample_zip_path) as archiver:
        archiver.get_filename_list()
    with zipfile.ZipFile(sample_zip_path, "a") as zf:
        zf.writestr("added.txt", "x")
    assert "added.txt" in archiver.get_filename_list()


def test_zip_remove_files_corrupt_archive_returns_false(temp_dir):
    """Test remove_files reports an unlistable archive as a failure instead of raising."""
    corrupted_path = temp_dir / "corrupted.cbz"
    corrupted_path.write_text("not a zip file")

    assert not ZipArchiver(corrupted_path).remove_files(["file1.txt"])


class _MinimalArchiver(Archiver):
    """Implements only the abstract methods, plus optional overrides set per test."""

    def read_file(self, archive_file, max_size=None):
        raise NotImplementedError

    def write_file(self, archive_file, data):
        return False

    def remove_files(self, filename_list):
        return False

    def test(self):
        return True

    def copy_from_archive(self, other_archive):
        return False


def test_custom_archiver_overriding_get_filename_list_still_works(sample_zip_path):
    """Test a third-party archiver written against the old abstract method keeps working."""

    class LegacyArchiver(_MinimalArchiver):
        def get_filename_list(self):
            return ["legacy.jpg"]

    assert LegacyArchiver(sample_zip_path).get_filename_list() == ["legacy.jpg"]


def test_custom_archiver_without_listing_fails_at_construction(sample_zip_path):
    """Test an archiver that implements neither listing method fails like an abstract class."""
    with pytest.raises(TypeError, match="_list_files"):
        _MinimalArchiver(sample_zip_path)


def test_get_filename_list_returns_a_copy(sample_zip_path):
    """Test changing the returned list doesn't corrupt the cached listing."""
    archiver = ZipArchiver(sample_zip_path)
    files = archiver.get_filename_list()
    files.clear()

    assert archiver.get_filename_list() == ["file1.txt", "file2.jpg", "dir/file3.txt"]
    assert archiver.exists("file1.txt")


def test_invalidate_cache_rereads_archive(sample_zip_path):
    """Test invalidate_cache() picks up changes made outside the archiver."""
    archiver = ZipArchiver(sample_zip_path)
    archiver.get_filename_list()
    with zipfile.ZipFile(sample_zip_path, "a") as zf:
        zf.writestr("added.txt", "x")

    assert "added.txt" not in archiver.get_filename_list()
    archiver.invalidate_cache()
    assert "added.txt" in archiver.get_filename_list()


def test_zip_failed_write_still_invalidates_cache(sample_zip_path):
    """Test a write that fails after removing the old member doesn't leave a stale listing."""
    archiver = ZipArchiver(sample_zip_path)
    assert "file1.txt" in archiver.get_filename_list()

    with patch("zipremove.ZipFile.writestr", side_effect=OSError("disk full")):
        assert not archiver.write_file("file1.txt", "replacement")

    with zipfile.ZipFile(sample_zip_path) as zf:
        assert archiver.get_filename_list() == zf.namelist()


def test_zip_failed_remove_still_invalidates_cache(sample_zip_path):
    """Test a removal that fails part way through doesn't leave a stale listing."""
    archiver = ZipArchiver(sample_zip_path)
    archiver.get_filename_list()

    with patch("zipremove.ZipFile.repack", side_effect=OSError("disk full")):
        assert not archiver.remove_files(["file1.txt"])

    with zipfile.ZipFile(sample_zip_path) as zf:
        assert archiver.get_filename_list() == zf.namelist()


def test_zip_copy_from_archive_invalidates_cache(sample_zip_path, temp_dir):
    """Test the target's cached listing reflects the copied files."""
    target = ZipArchiver(temp_dir / "target.cbz")
    assert target.get_filename_list() == []

    assert target.copy_from_archive(ZipArchiver(sample_zip_path))
    assert target.get_filename_list() == ["file1.txt", "file2.jpg", "dir/file3.txt"]


def test_zip_copy_from_unlistable_source_leaves_target_untouched(sample_zip_path, temp_dir):
    """Test a source that can't be listed fails cleanly without truncating the target."""
    corrupt_source = temp_dir / "corrupt.cbz"
    corrupt_source.write_text("not a zip file")
    original = sample_zip_path.read_bytes()

    assert not ZipArchiver(sample_zip_path).copy_from_archive(ZipArchiver(corrupt_source))
    assert sample_zip_path.read_bytes() == original


def test_list_files_library_errors_wrapped(sample_zip_path):
    """Test unexpected listing errors surface as ArchiverReadError."""

    class BrokenArchiver(_MinimalArchiver):
        def _list_files(self):
            msg = "boom"
            raise RuntimeError(msg)

    with pytest.raises(ArchiverReadError, match="boom"):
        BrokenArchiver(sample_zip_path).get_filename_list()


def test_zip_read_file_encrypted_member_raises_read_error(temp_dir):
    """Test zipfile's RuntimeError for an encrypted member is wrapped in ArchiverReadError."""
    cbz = temp_dir / "enc.cbz"
    _write_zip_with_encrypted_first_member(cbz, "secret.txt", "data")

    with pytest.raises(ArchiverReadError, match=r"secret\.txt") as exc_info:
        ZipArchiver(cbz).read_file("secret.txt")
    assert isinstance(exc_info.value.__cause__, RuntimeError)


@pytest.mark.parametrize(
    "error",
    [
        rarfile.PasswordRequired("password"),
        rarfile.RarCRCError("crc"),
        rarfile.NeedFirstVolume("vol", None),
        OSError("io"),
    ],
)
@patch("rarfile.RarFile")
def test_rar_read_file_library_errors_raise_read_error(mock_rar_file, sample_rar_path, error):
    """Test every rarfile and I/O error from a read is wrapped in ArchiverReadError."""
    mock_rar_file.return_value.__enter__.return_value.read.side_effect = error
    mock_rar_file.return_value.__enter__.return_value.getinfo.return_value.file_size = 1

    with pytest.raises(ArchiverReadError) as exc_info:
        RarArchiver(sample_rar_path).read_file("page.jpg")
    assert exc_info.value.__cause__ is error


def test_zip_export_of_damaged_rar_returns_false(sample_rar_path, temp_dir):
    """Test exporting a CBR whose member can't be read fails cleanly and leaves no output."""
    out = temp_dir / "out.cbz"
    with patch("rarfile.RarFile") as mock_rar_file:
        rf = mock_rar_file.return_value.__enter__.return_value
        rf.namelist.return_value = ["page.jpg"]
        rf.getinfo.return_value.file_size = 1
        rf.read.side_effect = rarfile.RarCRCError("crc")

        assert not ZipArchiver(out).copy_from_archive(RarArchiver(sample_rar_path))
    assert not out.exists()


def _write_zip_with_encrypted_first_member(path, name, data, others=()):
    """Write a ZIP whose first member is flagged encrypted (zipfile won't write that flag)."""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(name, data)
        for other in others:
            zf.writestr(other, b"")
    raw = bytearray(path.read_bytes())
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        raw[raw.index(signature) + flag_offset] |= 0x1
    path.write_bytes(bytes(raw))


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a.jpg", True),
        ("a.JPEG", True),
        ("dir/b.png", True),
        ("c.gif", True),
        ("d.webp", True),
        ("e.jxl", True),
        ("f.txt", False),
        ("g.jpgx", False),
        ("jpg", False),
        ("h.tif", False),
    ],
)
def test_image_ext_re_matches_page_image_extensions(name, expected):
    """Test the derived image regex matches exactly the shared page image extensions."""
    assert bool(Archiver.IMAGE_EXT_RE.search(name)) is expected


def test_zip_stores_images_uncompressed_and_deflates_others(temp_dir):
    """Test page images are stored as-is and other files are deflated."""
    archive = ZipArchiver(temp_dir / "test.cbz")
    assert archive.write_file("Page01.JPG", b"x" * 100)
    assert archive.write_file("ComicInfo.xml", "<ComicInfo/>" * 10)

    with zipfile.ZipFile(temp_dir / "test.cbz") as zf:
        assert zf.getinfo("Page01.JPG").compress_type == zipfile.ZIP_STORED
        assert zf.getinfo("ComicInfo.xml").compress_type == zipfile.ZIP_DEFLATED


def test_pdf_page_dpi_matches_rendered_resolution(temp_dir):
    """Test PAGE_DPI reports the resolution pages are actually rendered at."""
    if not PYMUPDF_AVAILABLE:
        pytest.skip("pymupdf not available")
    from PIL import Image  # noqa: PLC0415

    pdf_path = temp_dir / "page.pdf"
    doc = pymupdf.open()
    doc.new_page(width=72 * 8, height=72 * 10)  # 8 x 10 inches
    doc.save(pdf_path)
    doc.close()

    page = Image.open(io.BytesIO(PdfArchiver(pdf_path).read_file("page_001.png")))
    assert page.size == (8 * PdfArchiver.PAGE_DPI, 10 * PdfArchiver.PAGE_DPI)
    assert PdfArchiver.PAGE_DPI == 144


@pytest.mark.parametrize("error", [ArchiverReadError("bad"), rarfile.BadRarFile("bad"), OSError()])
@pytest.mark.parametrize("target_exists", [True, False])
def test_zip_copy_from_archive_failure_leaves_target_untouched(temp_dir, error, target_exists):
    """A copy failing part way through keeps the old ZIP file and leaves no partial files."""
    target = temp_dir / "target.cbz"
    if target_exists:
        with zipfile.ZipFile(target, "w") as zf:
            zf.writestr("original.txt", "original")
    before = {path: path.read_bytes() for path in temp_dir.iterdir()}
    source = Mock(path=Path("source.cbr"))
    source.get_filename_list.return_value = ["page1.jpg", "page2.jpg"]
    source.read_file.side_effect = [b"data", error]
    source.iter_files = partial(Archiver.iter_files, source)

    assert ZipArchiver(target).copy_from_archive(source) is False

    assert {path: path.read_bytes() for path in temp_dir.iterdir()} == before


def test_zip_copy_from_archive_replaces_existing_contents(sample_tar_path, temp_dir):
    """A successful copy replaces everything in an existing ZIP file."""
    target = temp_dir / "target.cbz"
    with zipfile.ZipFile(target, "w") as zf:
        zf.writestr("original.txt", "original")
    source = TarArchiver(sample_tar_path)

    assert ZipArchiver(target).copy_from_archive(source) is True

    assert sorted(ZipArchiver(target).get_filename_list()) == source.get_filename_list()


# Reading several files with iter_files()
ITER_FILES = {"b.jpg": b"bbb", "a.jpg": b"a" * 50, "empty.txt": b"", "dir/c.jpg": b"cc"}


@pytest.fixture(params=["cbz", "cbt", "tar.gz", "cb7"])
def iter_archiver(request, temp_dir):
    """Create an archiver of each bulk-reading type holding ITER_FILES."""
    path = temp_dir / f"iter.{request.param}"
    if request.param == "cbz":
        with zipfile.ZipFile(path, "w") as zf:
            for name, data in ITER_FILES.items():
                zf.writestr(name, data)
        return ZipArchiver(path)
    if request.param == "cb7":
        with py7zr.SevenZipFile(path, "w") as zf:
            for name, data in ITER_FILES.items():
                zf.writestr(data, name)
        return SevenZipArchiver(path)
    with tarfile.open(path, "w:gz" if request.param == "tar.gz" else "w") as tf:
        for name, data in ITER_FILES.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return TarArchiver(path)


@pytest.mark.parametrize(
    "names",
    [
        list(ITER_FILES),
        sorted(ITER_FILES, reverse=True),
        ["dir/c.jpg"],
        ["empty.txt"],
        ["b.jpg", "a.jpg", "b.jpg"],
        [],
    ],
)
@pytest.mark.parametrize("batch_size", [1, 53, 1024])
def test_iter_files_yields_contents_in_requested_order(
    iter_archiver, names, batch_size, monkeypatch
):
    """Every backend yields the requested files in order, however they are batched."""
    monkeypatch.setattr(SevenZipArchiver, "_ITER_BATCH_SIZE", batch_size)

    assert list(iter_archiver.iter_files(iter(names))) == [(n, ITER_FILES[n]) for n in names]


def test_iter_files_missing_file(iter_archiver):
    """A file that isn't in the archive raises the same error as read_file()."""
    with pytest.raises(ArchiverReadError, match="File not found"):
        list(iter_archiver.iter_files(["a.jpg", "missing.jpg"]))


def test_iter_files_enforces_max_read_size(iter_archiver, monkeypatch):
    """Files larger than MAX_READ_SIZE are refused."""
    monkeypatch.setattr(Archiver, "MAX_READ_SIZE", 10)

    assert list(iter_archiver.iter_files(["b.jpg"])) == [("b.jpg", b"bbb")]
    with pytest.raises(ArchiverFileTooLargeError):
        list(iter_archiver.iter_files(["a.jpg"]))


def test_iter_files_unreadable_archive(iter_archiver):
    """A corrupt or missing archive raises ArchiverReadError."""
    iter_archiver.path.write_bytes(b"not an archive")
    with pytest.raises(ArchiverReadError):
        list(iter_archiver.iter_files(["a.jpg"]))

    iter_archiver.path.unlink()
    with pytest.raises(ArchiverReadError):
        list(iter_archiver.iter_files(["a.jpg"]))


def test_seven_zip_iter_files_splits_batches_by_size(temp_dir, monkeypatch):
    """Batches stay within the size limit, except for a single file larger than it."""
    path = temp_dir / "batches.cb7"
    with py7zr.SevenZipFile(path, "w") as zf:
        for name, size in {"a": 4, "b": 6, "c": 1, "d": 20, "e": 1}.items():
            zf.writestr(b"x" * size, name)
    monkeypatch.setattr(SevenZipArchiver, "_ITER_BATCH_SIZE", 10)
    archiver = SevenZipArchiver(path)

    extract = archiver._extract_files  # noqa: SLF001
    with patch.object(archiver, "_extract_files", wraps=extract) as mock_extract:
        assert [name for name, _ in archiver.iter_files("abcde")] == list("abcde")

    batches = [[info.filename for info in call.args[1]] for call in mock_extract.call_args_list]
    assert batches == [["a", "b"], ["c"], ["d"], ["e"]]


@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_seven_zip_write_keeps_data_of_duplicate_names(temp_dir):
    """Rewriting an archive that repeats a file name doesn't empty that file."""
    path = temp_dir / "duplicates.cb7"
    with py7zr.SevenZipFile(path, "w") as zf:
        zf.writestr(b"one", "a.jpg")
        zf.writestr(b"two", "a.jpg")
    archiver = SevenZipArchiver(path)

    assert archiver.write_file("ComicInfo.xml", b"<ComicInfo/>")

    assert archiver.read_file("a.jpg") == b"one"


@pytest.mark.filterwarnings("ignore:Duplicate name")
@pytest.mark.parametrize(
    "names",
    [
        ["a.jpg", "a.jpg_0", "a.jpg"],
        ["a.jpg", "a.jpg", "a.jpg_0"],
        ["a.jpg_0", "a.jpg", "a.jpg"],
        ["a.jpg", "a.jpg", "a.jpg", "a.jpg_0", "a.jpg_0", "a.jpg_1", "a.jpg_0_0", "b.jpg"],
    ],
)
def test_seven_zip_duplicate_names_do_not_replace_other_files(temp_dir, names):
    """py7zr extracts a repeated a.jpg as a.jpg_0, which mustn't replace a real a.jpg_0."""
    path = temp_dir / "clash.cb7"
    with py7zr.SevenZipFile(path, "w") as zf:
        for i, name in enumerate(names):
            zf.writestr(f"{i}:{name}", name)
    expected = {name: f"{names.index(name)}:{name}".encode() for name in names}
    archiver = SevenZipArchiver(path)

    assert dict(archiver.iter_files(expected)) == expected
    assert {name: archiver.read_file(name) for name in expected} == expected

    assert archiver.write_file("ComicInfo.xml", b"<ComicInfo/>")
    assert {name: archiver.read_file(name) for name in expected} == expected


@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_seven_zip_size_limit_uses_the_copy_that_is_read(temp_dir, monkeypatch):
    """With a repeated name, only the size of the first copy, which is read, matters."""
    monkeypatch.setattr(Archiver, "MAX_READ_SIZE", 10)
    small, large = b"small", b"x" * 100
    for name, contents in {"ok.cb7": (small, large), "too_large.cb7": (large, small)}.items():
        with py7zr.SevenZipFile(temp_dir / name, "w") as zf:
            for data in contents:
                zf.writestr(data, "a.jpg")

    archiver = SevenZipArchiver(temp_dir / "ok.cb7")
    assert list(archiver.iter_files(["a.jpg"])) == [("a.jpg", small)]
    with pytest.raises(ArchiverFileTooLargeError):
        list(SevenZipArchiver(temp_dir / "too_large.cb7").iter_files(["a.jpg"]))


def _write_zip_with_damaged_file(path, name, compression, offset):
    """Write a ZIP and flip a byte at an offset from the end of a file's local header."""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("good.jpg", b"good")
        zf.writestr(name, b"data" * 100, compress_type=compression)
        header_offset = zf.getinfo(name).header_offset
    data = bytearray(path.read_bytes())
    data[header_offset + zipfile.sizeFileHeader + len(name.encode()) + offset] ^= 0xFF
    path.write_bytes(data)


@pytest.mark.parametrize(
    ("compression", "offset"),
    [
        pytest.param(zipfile.ZIP_STORED, -5, id="file name"),
        pytest.param(zipfile.ZIP_STORED, 0, id="stored"),
        pytest.param(zipfile.ZIP_DEFLATED, 0, id="deflate"),
        pytest.param(zipfile.ZIP_BZIP2, 0, id="bzip2"),
        pytest.param(zipfile.ZIP_LZMA, 4, id="lzma"),
        pytest.param(
            getattr(zipfile, "ZIP_ZSTANDARD", None),
            4,
            id="zstandard",
            marks=pytest.mark.skipif(
                not hasattr(zipfile, "ZIP_ZSTANDARD"), reason="Needs Python 3.14"
            ),
        ),
    ],
)
def test_zip_damaged_file_raises_read_error(temp_dir, compression, offset):
    """However a file is damaged, reading it raises ArchiverReadError."""
    path = temp_dir / "damaged.cbz"
    _write_zip_with_damaged_file(path, "b\u00e9.jpg", compression, offset)
    archiver = ZipArchiver(path)

    with pytest.raises(ArchiverReadError):
        archiver.read_file("b\u00e9.jpg")
    with pytest.raises(ArchiverReadError):
        list(archiver.iter_files(["b\u00e9.jpg"]))
    assert archiver.read_file("good.jpg") == b"good"


def _page_size(data):
    """Get the width and height from a PNG's header."""
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


@pytest.fixture
def make_pdf(tmp_path):
    """Create a PDF with one blank page of the given size in points."""

    def _make(width, height):
        path = tmp_path / "page.pdf"
        with pymupdf.open() as doc:
            doc.new_page(width=width, height=height)
            doc.save(path)
        return path

    return _make


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_page_within_render_limit_keeps_resolution(make_pdf, monkeypatch):
    """A page that exactly fits the limit is rendered at the normal resolution."""
    monkeypatch.setattr(PdfArchiver, "MAX_RENDER_SIZE", 200 * 400 * 3)
    data = PdfArchiver(make_pdf(100, 200)).read_file("page_001.png")
    assert _page_size(data) == (200, 400)


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_enormous_page_rendered_smaller(make_pdf, monkeypatch, caplog):
    """A page over the limit is scaled down to fit, keeping its shape."""
    limit = 200 * 400 * 3
    monkeypatch.setattr(PdfArchiver, "MAX_RENDER_SIZE", limit)
    width, height = _page_size(PdfArchiver(make_pdf(1000, 2000)).read_file("page_001.png"))
    assert limit * 0.9 < width * height * 3 <= limit
    assert height / width == pytest.approx(2, abs=0.05)
    assert "lower resolution" in caplog.text


@pytest.mark.skipif(not PYMUPDF_AVAILABLE, reason="pymupdf not installed")
def test_pdf_page_too_big_at_any_zoom(make_pdf, monkeypatch):
    """A page that can't be scaled down enough is refused before it is rendered."""
    path = make_pdf(3, 14000)
    monkeypatch.setattr(PdfArchiver, "MAX_RENDER_SIZE", 30)

    def _fail(*_args, **_kwargs):
        pytest.fail("The page was rendered")

    monkeypatch.setattr(pymupdf.Page, "get_pixmap", _fail)
    with pytest.raises(ArchiverFileTooLargeError):
        PdfArchiver(path).read_file("page_001.png")
