# ruff: noqa: SLF001
"""Tests for the Comic class using function-based pytest approach."""

import copy
import io
import tarfile
import tempfile
import zipfile
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from PIL import Image
from py7zr import py7zr

from darkseid.archivers import Archiver, ArchiverReadError
from darkseid.comic import (
    _FORMAT_SPECS,
    COMIC_RACK_FILENAME,
    METRON_INFO_FILENAME,
    SUPPORTED_IMAGE_EXTENSIONS,
    Comic,
    ComicArchiveError,
    ComicError,
    ComicMetadataError,
    MetadataFormat,
)
from darkseid.metadata import XmlError
from darkseid.metadata.data_classes import ImageMetadata, Metadata, Series
from darkseid.validate import SchemaVersion


# Fixtures
@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def sample_cbz_file(temp_dir):
    """Create a sample CBZ file for testing."""
    cbz_path = temp_dir / "test_comic.cbz"

    # Create a simple image in memory
    img = Image.new("RGB", (100, 150), color="red")
    img_bytes = io.BytesIO()
    img.save(img_bytes, format="JPEG")
    img_data = img_bytes.getvalue()

    # Create CBZ file
    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.writestr("page001.jpg", img_data)
        zf.writestr("page002.jpg", img_data)
        zf.writestr("ComicInfo.xml", "<ComicInfo><Title>Test Comic</Title></ComicInfo>")

    return cbz_path


@pytest.fixture
def sample_seven_zip_path(temp_dir):
    seven_zip_path = temp_dir / "test.cb7"
    with py7zr.SevenZipFile(seven_zip_path, "w") as zf:
        zf.writestr("content1", "file1.txt")
        zf.writestr(b"fake_image_data", "file2.jpg")
        zf.writestr("content3", "dir/file3.txt")
    return seven_zip_path


@pytest.fixture
def sample_pdf_file(temp_dir):
    """Create a sample PDF file for testing."""
    pdf_path = temp_dir / "test_comic.pdf"
    pdf_path.touch()
    return pdf_path


@pytest.fixture
def sample_metadata():
    """Create sample metadata for testing."""
    metadata = Metadata()
    metadata.title = "Test Comic"
    metadata.issue = "1"
    metadata.page_count = 2
    return metadata


@pytest.fixture
def mock_archiver():
    """Create a mock archiver for testing."""
    archiver = Mock()
    archiver.is_write_operation_expected.return_value = True
    archiver.get_filename_list.return_value = ["page001.jpg", "page002.jpg", "ComicInfo.xml"]
    archiver.read_file.return_value = b"test image data"
    archiver.write_file.return_value = True
    archiver.remove_files.return_value = True
    return archiver


# Test MetadataFormat enum
def test_metadata_format_string_representation():
    """Test MetadataFormat string representation."""
    assert str(MetadataFormat.COMIC_INFO) == "ComicInfo"
    assert str(MetadataFormat.METRON_INFO) == "MetronInfo"
    assert str(MetadataFormat.UNKNOWN) == "Unknown"


# Test Comic initialization
def test_comic_init_with_valid_path(sample_cbz_file):
    """Test Comic initialization with valid path."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)
        assert comic.path == sample_cbz_file
        assert comic.name == sample_cbz_file.name


def test_comic_init_with_string_path(sample_cbz_file):
    """Test Comic initialization with string path."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(str(sample_cbz_file))
        assert comic.path == sample_cbz_file


def test_comic_init_nonexistent_file():
    """Test Comic initialization with nonexistent file."""
    with pytest.raises(ComicArchiveError, match="Comic file does not exist"):
        Comic("/nonexistent/path.cbz")


def test_comic_init_archiver_creation_failure(sample_cbz_file):
    """Test Comic initialization when archiver creation fails."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.side_effect = Exception("Archiver creation failed")
        with pytest.raises(ComicArchiveError, match="Failed to create archiver"):
            Comic(sample_cbz_file)


# Test string representations
def test_comic_str(sample_cbz_file):
    """Test Comic string representation."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)
        assert str(comic) == sample_cbz_file.name


def test_comic_repr(sample_cbz_file):
    """Test Comic detailed string representation."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        repr_str = repr(comic)
        assert "Comic(path=" in repr_str
        assert "pages=2" in repr_str


# Test properties
def test_comic_properties(sample_cbz_file):
    """Test Comic properties."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        assert comic.path == sample_cbz_file
        assert comic.name == sample_cbz_file.name
        assert comic.size > 0


# Test archive validation
def test_is_archive_valid_zip(sample_cbz_file):
    """Test archive validation for ZIP files."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic._archiver, "test", return_value=True):
            assert comic.is_archive_valid() is True


def test_is_archive_valid_rar(sample_cbz_file):
    """Test archive validation for RAR files."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic._archiver, "test", return_value=True):
            assert comic.is_archive_valid() is True


def test_is_archive_valid_neither(sample_cbz_file):
    """Test archive validation when neither ZIP nor RAR."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic._archiver, "test", return_value=False):
            assert comic.is_archive_valid() is False


def test_is_archive_valid_exception(sample_cbz_file):
    """Test archive validation when exception occurs."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic._archiver, "test", side_effect=OSError()):
            assert comic.is_archive_valid() is False


# Test archive type detection
# def test_zip_test(sample_cbz_file):
#     """Test ZIP file detection."""
#     with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
#         mock_factory.return_value = Mock()
#         comic = Comic(sample_cbz_file)
#         assert comic._archiver.test() is True
#
#
# def test_rar_test(sample_cbz_file):
#     """Test RAR file detection."""
#     with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
#         mock_factory.return_value = Mock()
#         comic = Comic(sample_cbz_file)
#
#         with patch("rarfile.is_rarfile", return_value=True):
#             assert comic._archiver.test() is True
#
#
# def test_rar_test_exception(sample_cbz_file):
#     """Test RAR file detection with exception."""
#     with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
#         mock_factory.return_value = Mock()
#         comic = Comic(sample_cbz_file)
#
#         with patch("rarfile.is_rarfile", side_effect=Exception()):
#             assert comic._archiver.test() is False


def test_is_zip_by_extension(temp_dir):
    """Test ZIP detection by file extension."""
    zip_path = temp_dir / "test.cbz"
    zip_path.touch()

    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(zip_path)
        assert (comic.path.suffix.lower() == ".cbz") is True


def test_is_rar_by_extension(temp_dir):
    """Test RAR detection by file extension."""
    rar_path = temp_dir / "test.cbr"
    rar_path.touch()

    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(rar_path)
        assert (comic.path.suffix.lower() == ".cbr") is True


# Test writability
def test_is_writable_true(sample_cbz_file):
    """Test writability when conditions are met."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.is_write_operation_expected.return_value = True
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch("os.access", return_value=True):
            assert comic.is_writable() is True


def test_is_writable_archiver_not_writable(sample_cbz_file):
    """Test writability when archiver doesn't support writing."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.is_write_operation_expected.return_value = False
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        assert comic.is_writable() is False


def test_is_writable_no_file_access(sample_cbz_file):
    """Test writability when file access is denied."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.is_write_operation_expected.return_value = True
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch("os.access", return_value=False):
            assert comic.is_writable() is False


# Test comic archive detection
def test_seems_to_be_a_comic_archive(sample_cbz_file):
    """Test comic archive detection."""
    comic = Comic(sample_cbz_file)
    assert comic.seems_to_be_a_comic_archive() is True


def test_seems_to_be_a_comic_archive_no_pages(sample_cbz_file):
    """Test comic archive detection with no pages."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = []
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        assert comic.seems_to_be_a_comic_archive() is False


# Test page operations
def test_get_page_valid_index(sample_cbz_file):
    """Test getting a page with valid index."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg"]
        mock_archiver.read_file.return_value = b"image data"
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        page_data = comic.get_page(0)
        assert page_data == b"image data"


def test_get_page_invalid_index(sample_cbz_file):
    """Test getting a page with invalid index."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        assert comic.get_page(-1) is None
        assert comic.get_page(10) is None


def test_get_page_read_error(sample_cbz_file):
    """Test getting a page when read fails."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_archiver.read_file.side_effect = OSError("Read failed")
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        assert comic.get_page(0) is None


def test_get_page_name_valid_index(sample_cbz_file):
    """Test getting page name with valid index."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        assert comic.get_page_name(0) == "page1.jpg"
        assert comic.get_page_name(1) == "page2.jpg"


def test_get_page_name_invalid_index(sample_cbz_file):
    """Test getting page name with invalid index."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        assert comic.get_page_name(-1) is None
        assert comic.get_page_name(10) is None


# Test image detection
@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("image.jpg", True),
        ("image.jpeg", True),
        ("image.png", True),
        ("image.gif", True),
        ("image.webp", True),
        ("image.jxl", True),
        ("image.JXL", True),
        ("image.JPG", True),  # Case insensitive
        ("image.txt", False),
        (".hidden.jpg", False),  # Hidden files
        ("normal.jpg", True),
    ],
)
def test_is_image(filename, expected):
    """Test image file detection."""
    path = Path(filename)
    assert Comic.is_image(path) == expected


def test_jxl_pages_counted(tmp_path):
    """Test that JPEG-XL pages are listed alongside other image formats."""
    cbz_path = tmp_path / "jxl.cbz"
    with zipfile.ZipFile(cbz_path, "w") as zf:
        zf.writestr("page01.jxl", b"fake_jxl_data")
        zf.writestr("page02.jpg", b"fake_jpg_data")
        zf.writestr("notes.txt", "not a page")

    comic = Comic(cbz_path)
    assert comic.get_page_name_list() == ["page01.jxl", "page02.jpg"]
    assert comic.get_number_of_pages() == 2


# Test page list operations
def test_get_page_name_list(sample_cbz_file):
    """Test getting page name list."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = [
            "page2.jpg",
            "page1.jpg",
            "info.txt",
            ".hidden.jpg",
        ]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        page_list = comic.get_page_name_list()

        # Should be sorted and only include image files
        assert page_list == ["page1.jpg", "page2.jpg"]


def test_get_page_name_list_no_sort(sample_cbz_file):
    """Test getting page name list without sorting."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page2.jpg", "page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        page_list = comic.get_page_name_list(sort_list=False)

        # Should maintain original order but filter images
        assert page_list == ["page2.jpg", "page1.jpg"]


def test_get_page_name_list_sort_flag_respected_after_caching(sample_cbz_file):
    """Test that each sort_list value returns its own order regardless of call order."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page2.jpg", "page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        assert comic.get_page_name_list(sort_list=False) == ["page2.jpg", "page1.jpg"]
        assert comic.get_page_name_list() == ["page1.jpg", "page2.jpg"]
        assert comic.get_page_name_list(sort_list=False) == ["page2.jpg", "page1.jpg"]
        # Indexed page lookups must use the sorted order even after an unsorted call
        assert comic.get_page_name(0) == "page1.jpg"
        mock_archiver.get_filename_list.assert_called_once()


def test_get_page_name_list_cached(sample_cbz_file):
    """Test that page name list is cached."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # First call
        page_list1 = comic.get_page_name_list()
        # Second call should use cache
        page_list2 = comic.get_page_name_list()

        assert page_list1 == page_list2
        # Archiver should only be called once
        mock_archiver.get_filename_list.assert_called_once()


def test_get_page_name_list_exception(sample_cbz_file):
    """Test page name list when exception occurs."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.side_effect = ArchiverReadError("Error")
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        page_list = comic.get_page_name_list()
        assert page_list == []


def test_get_number_of_pages(sample_cbz_file):
    """Test getting number of pages."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg", "info.txt"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        assert comic.get_number_of_pages() == 2


def test_get_number_of_pages_cached(sample_cbz_file):
    """Test that page count is cached."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Multiple calls should use cache
        count1 = comic.get_number_of_pages()
        count2 = comic.get_number_of_pages()

        assert count1 == count2 == 1
        mock_archiver.get_filename_list.assert_called_once()


# Test metadata operations
def test_read_metadata_comic_rack(sample_cbz_file):
    """Test reading ComicInfo metadata."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "ComicInfo.xml"]
        mock_archiver.read_file.return_value = b"<ComicInfo><Number>1</Number></ComicInfo>"
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch("darkseid.metadata.comicinfo.ComicInfo.metadata_from_string") as mock_parse:
            mock_metadata = Metadata()
            mock_metadata.issue = "1"
            mock_parse.return_value = mock_metadata

            metadata = comic.read_metadata(MetadataFormat.COMIC_INFO)
            assert metadata.issue == "1"


def test_read_metadata_metron_info(sample_cbz_file):
    """Test reading MetronInfo metadata."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "MetronInfo.xml"]
        mock_archiver.read_file.return_value = b"<MetronInfo><Number>2</Number></MetronInfo>"
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch("darkseid.metadata.metroninfo.MetronInfo.metadata_from_string") as mock_parse:
            mock_metadata = Metadata()
            mock_metadata.issue = "2"
            mock_parse.return_value = mock_metadata

            metadata = comic.read_metadata(MetadataFormat.METRON_INFO)
            assert metadata.issue == "2"


def test_read_metadata_unknown_format(sample_cbz_file):
    """Test reading metadata with unknown format."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        metadata = comic.read_metadata(MetadataFormat.UNKNOWN)
        assert isinstance(metadata, Metadata)


def test_read_metadata_parse_error(sample_cbz_file):
    """Test reading metadata when parsing fails."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["ComicInfo.xml"]
        mock_archiver.read_file.return_value = b"invalid xml"
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch(
            "darkseid.metadata.comicinfo.ComicInfo.metadata_from_string", side_effect=Exception()
        ):
            metadata = comic.read_metadata(MetadataFormat.COMIC_INFO)
            assert isinstance(metadata, Metadata)
            assert metadata.is_empty


def _write_cbz(path, metadata_files):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("01.jpg", b"")
        for name, content in metadata_files.items():
            zf.writestr(name, content)
    return path


@pytest.mark.parametrize(
    ("metadata_format", "filename", "content"),
    [
        (MetadataFormat.COMIC_INFO, "ComicInfo.xml", "<ComicInfo><Series>Aquaman"),
        (MetadataFormat.METRON_INFO, "MetronInfo.xml", "<MetronInfo><Series><Name>Aquaman"),
    ],
)
def test_read_metadata_malformed_xml_strict_raises(tmp_path, metadata_format, filename, content):
    """Strict mode reports malformed XML instead of returning empty metadata."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {filename: content}))

    assert comic.has_metadata(metadata_format)
    with pytest.raises(ComicMetadataError) as exc_info:
        comic.read_metadata(metadata_format, strict=True)
    assert isinstance(exc_info.value.__cause__, XmlError)


@pytest.mark.parametrize(
    ("metadata_format", "filename", "content"),
    [
        (MetadataFormat.COMIC_INFO, "ComicInfo.xml", "<ComicInfo><Series>Aquaman"),
        (MetadataFormat.METRON_INFO, "MetronInfo.xml", "<MetronInfo><Series><Name>Aquaman"),
    ],
)
def test_read_metadata_malformed_xml_non_strict(tmp_path, metadata_format, filename, content):
    """Non-strict mode keeps returning empty metadata for malformed XML."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {filename: content}))

    assert comic.read_metadata(metadata_format).is_empty


def test_read_metadata_failure_not_cached(tmp_path):
    """A non-strict failed read must not hide the error from a later strict read."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {"ComicInfo.xml": "<ComicInfo><Series>"}))

    assert comic.read_metadata(MetadataFormat.COMIC_INFO).is_empty
    with pytest.raises(ComicMetadataError):
        comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True)


def test_read_metadata_malformed_xml_non_strict_sets_default_page_list(tmp_path):
    """Non-strict failure still returns a default page list, as before strict mode existed."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {"ComicInfo.xml": "<ComicInfo><Series>"}))

    metadata = comic.read_metadata(MetadataFormat.COMIC_INFO)
    assert len(metadata.pages) == comic.get_number_of_pages() == 1


@pytest.mark.parametrize("filename", ["ComicInfo.xml", "MetronInfo.xml"])
def test_read_metadata_zero_byte_file_strict_raises(tmp_path, filename):
    """An existing but empty metadata file is malformed, not missing."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {filename: ""}))
    metadata_format = (
        MetadataFormat.COMIC_INFO if filename == "ComicInfo.xml" else MetadataFormat.METRON_INFO
    )

    assert comic.has_metadata(metadata_format)
    assert comic.read_metadata(metadata_format).is_empty
    with pytest.raises(ComicMetadataError):
        comic.read_metadata(metadata_format, strict=True)


def _metadata_with_series(name):
    metadata = Metadata()
    metadata.series = Series(name)
    metadata.issue = "1"
    return metadata


def _write_cbz_with_both_formats(path):
    _write_cbz(path, {})
    Comic(path).write_metadata(_metadata_with_series("From ComicInfo"), MetadataFormat.COMIC_INFO)
    Comic(path).write_metadata(_metadata_with_series("From MetronInfo"), MetadataFormat.METRON_INFO)
    return path


@pytest.mark.parametrize(
    "read_order",
    [
        (MetadataFormat.COMIC_INFO, MetadataFormat.METRON_INFO),
        (MetadataFormat.METRON_INFO, MetadataFormat.COMIC_INFO),
    ],
)
def test_read_metadata_each_format_returns_its_own_data(tmp_path, read_order):
    """Reading one format must not make a later read of the other format return its data."""
    comic = Comic(_write_cbz_with_both_formats(tmp_path / "test.cbz"))
    expected = {
        MetadataFormat.COMIC_INFO: "From ComicInfo",
        MetadataFormat.METRON_INFO: "From MetronInfo",
    }

    for metadata_format in read_order:
        assert comic.read_metadata(metadata_format).series.name == expected[metadata_format]
    # Cached reads also keep the formats apart.
    for metadata_format in read_order:
        assert comic.read_metadata(metadata_format).series.name == expected[metadata_format]


def test_read_metadata_strict_not_masked_by_other_format_cache(tmp_path):
    """A cached valid ComicInfo must not hide a malformed MetronInfo from a strict read."""
    xml = "<ComicInfo><Series>Aquaman</Series></ComicInfo>"
    comic = Comic(
        _write_cbz(
            tmp_path / "test.cbz",
            {"ComicInfo.xml": xml, "MetronInfo.xml": "<MetronInfo><Series>"},
        )
    )

    assert comic.read_metadata(MetadataFormat.COMIC_INFO).series.name == "Aquaman"
    with pytest.raises(ComicMetadataError):
        comic.read_metadata(MetadataFormat.METRON_INFO, strict=True)


@pytest.mark.parametrize("metadata_format", [MetadataFormat.COMIC_INFO, MetadataFormat.METRON_INFO])
def test_read_metadata_after_write_returns_new_data(tmp_path, metadata_format):
    """Writing metadata clears the cache so the next read sees the new data."""
    comic = Comic(_write_cbz_with_both_formats(tmp_path / "test.cbz"))
    comic.read_metadata(MetadataFormat.COMIC_INFO)
    comic.read_metadata(MetadataFormat.METRON_INFO)

    assert comic.write_metadata(_metadata_with_series("Updated"), metadata_format)
    assert comic.read_metadata(metadata_format).series.name == "Updated"


def _cached_comic_with_both_formats(path):
    comic = Comic(_write_cbz_with_both_formats(path))
    comic.read_metadata(MetadataFormat.COMIC_INFO)
    comic.read_metadata(MetadataFormat.METRON_INFO)
    assert set(comic._cache.metadata) == {MetadataFormat.COMIC_INFO, MetadataFormat.METRON_INFO}
    return comic


def test_write_metadata_exception_clears_cache(tmp_path):
    """A write that raises may have changed the archive, so the cache is cleared."""
    comic = _cached_comic_with_both_formats(tmp_path / "test.cbz")

    with patch.object(comic._archiver, "write_file", side_effect=OSError("disk full")):
        assert not comic.write_metadata(_metadata_with_series("X"), MetadataFormat.COMIC_INFO)

    assert comic._cache.metadata == {}
    assert comic._cache.metadata_present == {}


def test_remove_metadata_exception_clears_cache(tmp_path):
    """A metadata removal that raises may have changed the archive, so the cache is cleared."""
    comic = _cached_comic_with_both_formats(tmp_path / "test.cbz")

    with patch.object(comic._archiver, "remove_files", side_effect=OSError("disk full")):
        assert not comic.remove_metadata([MetadataFormat.METRON_INFO])

    assert comic._cache.metadata == {}
    assert comic._cache.metadata_present == {}


def test_remove_pages_exception_clears_cache(tmp_path):
    """A page removal that raises may have changed the archive, so the cache is cleared."""
    comic = _cached_comic_with_both_formats(tmp_path / "test.cbz")

    with patch.object(comic._archiver, "remove_files", side_effect=OSError("disk full")):
        assert not comic.remove_pages([0])

    assert comic._cache.metadata == {}
    assert comic._cache.page_list is None


def test_remove_metadata_then_has_metadata_is_false(tmp_path):
    """After removing a format, has_metadata() reflects the archive, not stale flags."""
    comic = _cached_comic_with_both_formats(tmp_path / "test.cbz")

    assert comic.remove_metadata([MetadataFormat.METRON_INFO])
    assert not comic.has_metadata(MetadataFormat.METRON_INFO)
    assert comic.has_metadata(MetadataFormat.COMIC_INFO)
    assert comic.read_metadata(MetadataFormat.METRON_INFO).is_empty


def test_read_metadata_invalid_utf8_strict_raises(tmp_path):
    """Strict mode reports metadata that isn't valid UTF-8."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {"ComicInfo.xml": b"\xff\xfe<ComicInfo/>"}))

    assert comic.read_metadata(MetadataFormat.COMIC_INFO).is_empty
    with pytest.raises(ComicMetadataError) as exc_info:
        comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True)
    assert isinstance(exc_info.value.__cause__, UnicodeDecodeError)


def test_read_metadata_strict_valid_and_missing(tmp_path):
    """Strict mode doesn't raise for valid or absent metadata."""
    xml = "<ComicInfo><Series>Aquaman</Series></ComicInfo>"
    comic = Comic(_write_cbz(tmp_path / "valid.cbz", {"ComicInfo.xml": xml}))
    assert comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True).series.name == "Aquaman"

    comic = Comic(_write_cbz(tmp_path / "none.cbz", {}))
    assert comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True).is_empty


def test_read_raw_metadata_not_found(sample_cbz_file):
    """Test reading raw metadata when file not found."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = []
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        assert comic.read_raw_ci_metadata() is None


def test_read_raw_metadata_decode_error(sample_cbz_file):
    """Test reading raw metadata with decode error."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["ComicInfo.xml"]
        mock_archiver.read_file.side_effect = UnicodeDecodeError("utf-8", b"", 0, 1, "error")
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        assert comic.read_raw_ci_metadata() is None


# Test metadata writing
def test_write_metadata_comic_rack(sample_cbz_file, sample_metadata):
    """Test writing ComicInfo metadata."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.is_write_operation_expected.return_value = True
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_archiver.write_file.return_value = True
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with (
            patch.object(comic, "is_writable", return_value=True),
            patch(
                "darkseid.metadata.comicinfo.ComicInfo.string_from_metadata", return_value="<xml/>"
            ),
        ):
            result = comic.write_metadata(sample_metadata, MetadataFormat.COMIC_INFO)
            assert result is True


def test_write_metadata_not_writable(sample_cbz_file, sample_metadata):
    """Test writing metadata when archive is not writable."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic, "is_writable", return_value=False):
            result = comic.write_metadata(sample_metadata, MetadataFormat.COMIC_INFO)
            assert result is False


def test_write_metadata_unsupported_format(sample_cbz_file, sample_metadata):
    """Test writing metadata with unsupported format."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with pytest.raises(ComicMetadataError, match="Unsupported metadata format"):
            comic.write_metadata(sample_metadata, MetadataFormat.UNKNOWN)


def test_write_metadata_none_metadata(sample_cbz_file):
    """Test writing None metadata."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        result = comic.write_metadata(None, MetadataFormat.COMIC_INFO)  # type: ignore
        assert result is False


def test_write_metadata_exception(sample_cbz_file, sample_metadata):
    """Test writing metadata when exception occurs."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.is_write_operation_expected.return_value = True
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with (
            patch.object(comic, "is_writable", return_value=True),
            patch.object(comic, "_apply_archive_info_to_metadata", side_effect=OSError()),
        ):
            result = comic.write_metadata(sample_metadata, MetadataFormat.COMIC_INFO)
            assert result is False


# Test metadata removal
def test_remove_metadata_comic_rack(sample_cbz_file):
    """Test removing ComicInfo metadata."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["ComicInfo.xml", "page1.jpg"]
        mock_archiver.remove_files.return_value = True
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "has_metadata", return_value=True):
            result = comic.remove_metadata([MetadataFormat.COMIC_INFO])
            assert result is True


def test_remove_metadata_not_found(sample_cbz_file):
    """Test removing metadata when not found."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver
        comic = Comic(sample_cbz_file)

        result = comic.remove_metadata([MetadataFormat.COMIC_INFO])
        assert result is True  # No metadata to remove is considered success
        mock_archiver.remove_files.assert_not_called()


def test_remove_metadata_unsupported_format(sample_cbz_file):
    """Test removing metadata with unsupported format."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        result = comic.remove_metadata([MetadataFormat.UNKNOWN])
        assert result is False


def test_remove_metadata_case_insensitive(sample_cbz_file):
    """Test removing metadata with case-insensitive filename matching."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["COMICINFO.XML", "page1.jpg"]
        mock_archiver.remove_files.return_value = True
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "has_metadata", return_value=True):
            result = comic.remove_metadata([MetadataFormat.COMIC_INFO])
            assert result is True
            mock_archiver.remove_files.assert_called_once_with(["COMICINFO.XML"])


# def test_remove_metadata_exception(sample_cbz_file):
#     """Test removing metadata when exception occurs."""
#     with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
#         mock_archiver = Mock()
#         mock_archiver.get_filename_list.side_effect = Exception("Error")
#         mock_factory.return_value = mock_archiver
#
#         comic = Comic(sample_cbz_file)
#
#         with patch.object(comic, "has_metadata", return_value=True):
#             result = comic.remove_metadata([MetadataFormat.COMIC_INFO])
#             assert result is False


# Test page removal
def test_remove_pages_success(sample_cbz_file):
    """Test successful page removal."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg", "page3.jpg"]
        mock_archiver.remove_files.return_value = True
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "is_writable", return_value=True):
            result = comic.remove_pages([0, 2])  # Remove first and third pages
            assert result is True
            mock_archiver.remove_files.assert_called_once_with(["page1.jpg", "page3.jpg"])


def test_remove_pages_empty_list(sample_cbz_file):
    """Test removing pages with empty list."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        result = comic.remove_pages([])
        assert result is False


def test_remove_pages_not_writable(sample_cbz_file):
    """Test removing pages when archive is not writable."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic, "is_writable", return_value=False):
            result = comic.remove_pages([0])
            assert result is False


def test_remove_pages_invalid_index(sample_cbz_file):
    """Test removing pages with invalid index."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "is_writable", return_value=True):
            result = comic.remove_pages([10])  # Invalid index
            assert result is False


def test_remove_pages_exception(sample_cbz_file):
    """Test removing pages when exception occurs."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_archiver.remove_files.side_effect = OSError("Error")
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "is_writable", return_value=True):
            result = comic.remove_pages([0])
            assert result is False


def test_can_remove_pages_cbz(sample_cbz_file):
    """Test that zip archives support page removal."""
    assert Comic(sample_cbz_file).can_remove_pages() is True


def test_can_remove_pages_rar(temp_dir):
    """Test that RAR archives don't support page removal."""
    cbr_path = temp_dir / "test_comic.cbr"
    cbr_path.touch()
    assert Comic(cbr_path).can_remove_pages() is False


def test_can_remove_pages_pdf(temp_dir):
    """Test that PDFs don't support page removal even though they are writable."""
    pymupdf = pytest.importorskip("pymupdf")
    pdf_path = temp_dir / "test_comic.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(pdf_path)
    doc.close()

    comic = Comic(pdf_path)
    assert comic.is_writable() is True
    assert comic.can_remove_pages() is False


def test_remove_pages_pdf_returns_false(temp_dir):
    """Test that removing pages from a PDF fails and leaves the PDF unchanged."""
    pymupdf = pytest.importorskip("pymupdf")
    pdf_path = temp_dir / "test_comic.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.new_page()
    doc.save(pdf_path)
    doc.close()

    comic = Comic(pdf_path)
    before = comic.get_number_of_pages()

    assert comic.remove_pages([1]) is False
    assert comic.get_number_of_pages() == before


def test_remove_pages_rar_returns_false(temp_dir):
    """Test that removing pages from a RAR archive fails."""
    cbr_path = temp_dir / "test_comic.cbr"
    cbr_path.touch()

    assert Comic(cbr_path).remove_pages([0]) is False


# Test metadata detection
def test_has_metadata_comic_rack(sample_cbz_file):
    """Test ComicInfo metadata detection."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "ComicInfo.xml"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "seems_to_be_a_comic_archive", return_value=True):
            assert comic.has_metadata(MetadataFormat.COMIC_INFO) is True


def test_has_metadata_metron_info(sample_cbz_file):
    """Test MetronInfo metadata detection."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "MetronInfo.xml"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "seems_to_be_a_comic_archive", return_value=True):
            assert comic.has_metadata(MetadataFormat.METRON_INFO) is True


def test_has_metadata_not_comic_archive(sample_cbz_file):
    """Test metadata detection when not a comic archive."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic, "seems_to_be_a_comic_archive", return_value=False):
            assert comic.has_metadata(MetadataFormat.COMIC_INFO) is False


def test_has_metadata_case_insensitive(sample_cbz_file):
    """Test metadata detection is case insensitive."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "COMICINFO.XML"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "seems_to_be_a_comic_archive", return_value=True):
            assert comic.has_metadata(MetadataFormat.COMIC_INFO) is True


def test_has_metadata_cached(sample_cbz_file):
    """Test that metadata detection is cached."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["ComicInfo.xml"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "seems_to_be_a_comic_archive", return_value=True):
            # Multiple calls should use cache
            result1 = comic.has_metadata(MetadataFormat.COMIC_INFO)
            result2 = comic.has_metadata(MetadataFormat.COMIC_INFO)

            assert result1 == result2 is True
            mock_archiver.get_filename_list.assert_called_once()


def test_has_metadata_exception(sample_cbz_file):
    """Test metadata detection when exception occurs."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.side_effect = ArchiverReadError("Error")
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with patch.object(comic, "seems_to_be_a_comic_archive", return_value=True):
            assert comic.has_metadata(MetadataFormat.COMIC_INFO) is False


def test_has_metadata_unknown_format(sample_cbz_file):
    """Test metadata detection with unknown format."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        assert comic.has_metadata(MetadataFormat.UNKNOWN) is False


# Test archive info application to metadata
def test_apply_archive_info_to_metadata_basic(sample_cbz_file, sample_metadata):
    """Test applying basic archive info to metadata."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)
        comic._apply_archive_info_to_metadata(sample_metadata)

        assert sample_metadata.page_count == 2


@pytest.mark.parametrize(
    ("suffix", "calc_page_sizes", "expect_warning"),
    [
        (".cbz", False, False),  # e.g. MetronInfo writes never calculate page sizes
        (".pdf", True, False),  # PDFs skip page size calculation
        (".cbz", True, True),
    ],
)
def test_pillow_missing_warning_only_when_page_sizes_needed(
    temp_dir, caplog, suffix, calc_page_sizes, expect_warning
):
    """Without Pillow, sizes are still calculated when needed, with a dimensions warning."""
    path = temp_dir / f"test{suffix}"
    path.write_bytes(b"")
    sample_metadata = Metadata()
    with (
        patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory,
        patch("darkseid.comic.PILLOW_AVAILABLE", new=False),
    ):
        mock_factory.return_value.get_filename_list.return_value = ["page1.jpg"]
        comic = Comic(path)
        with patch.object(comic, "_calculate_all_page_info") as mock_calc:
            comic._apply_archive_info_to_metadata(sample_metadata, calc_page_sizes=calc_page_sizes)

        # Page sizes are calculated whenever they're needed, even without Pillow.
        assert mock_calc.called is expect_warning
    assert ("Pillow is not available" in caplog.text) is expect_warning
    assert sample_metadata.page_count == 1


def test_apply_archive_info_to_metadata_with_page_sizes(sample_cbz_file, sample_metadata):
    """Test applying archive info with page size calculation."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_archiver.read_file.return_value = b"fake image data"
        mock_archiver.iter_files = partial(Archiver.iter_files, mock_archiver)
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Add a page that needs size calculation
        page = ImageMetadata()
        page["Image"] = "0"
        sample_metadata.pages = [page]

        # Mock PIL Image
        mock_image = Mock()
        mock_image.size = (100, 150)
        mock_image.__enter__ = Mock(return_value=mock_image)
        mock_image.__exit__ = Mock(return_value=None)

        with patch("PIL.Image.open", return_value=mock_image):
            comic._apply_archive_info_to_metadata(sample_metadata, calc_page_sizes=True)

        assert page["ImageSize"] == "15"  # len(b"fake image data")
        assert page["ImageWidth"] == "100"
        assert page["ImageHeight"] == "150"


def test_apply_archive_info_to_metadata_skip_complete_pages(sample_cbz_file, sample_metadata):
    """Test skipping pages that already have complete info."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Add a page with complete info
        page = ImageMetadata()
        page["Image"] = "0"
        page["ImageSize"] = "1000"
        page["ImageWidth"] = "100"
        page["ImageHeight"] = "150"
        sample_metadata.pages = [page]

        comic._apply_archive_info_to_metadata(sample_metadata, calc_page_sizes=True)

        # Page info should remain unchanged
        assert page["ImageSize"] == "1000"
        mock_archiver.read_file.assert_not_called()


def test_apply_archive_info_to_metadata_invalid_page_index(sample_cbz_file, sample_metadata):
    """Test handling invalid page index during info application."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Add a page with invalid index
        page = ImageMetadata()
        page["Image"] = "invalid"
        sample_metadata.pages = [page]

        # Should not raise exception
        comic._apply_archive_info_to_metadata(sample_metadata, calc_page_sizes=True)


def test_apply_archive_info_to_metadata_image_error(sample_cbz_file, sample_metadata):
    """Test handling image processing errors during info application."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_archiver.read_file.return_value = b"fake image data"
        mock_archiver.iter_files = partial(Archiver.iter_files, mock_archiver)
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        page = ImageMetadata()
        page["Image"] = "0"
        sample_metadata.pages = [page]

        with patch("PIL.Image.open", side_effect=OSError("Cannot identify image")):
            # Should not raise exception
            comic._apply_archive_info_to_metadata(sample_metadata, calc_page_sizes=True)

            # Should still set image size
            assert page["ImageSize"] == "15"


def test_apply_archive_info_skips_page_sizes_for_pdf(sample_pdf_file, sample_metadata):
    """Test that page size calculation is skipped for PDF files."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_pdf_file)

        page = ImageMetadata()
        page["Image"] = "0"
        sample_metadata.pages = [page]

        with patch.object(comic, "_calculate_all_page_info") as mock_calc:
            comic._apply_archive_info_to_metadata(sample_metadata, calc_page_sizes=True)
            mock_calc.assert_not_called()


def test_apply_archive_info_calculates_page_sizes_for_non_pdf(sample_cbz_file, sample_metadata):
    """Test that page size calculation runs for non-PDF files when requested."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        page = ImageMetadata()
        page["Image"] = "0"
        sample_metadata.pages = [page]

        with patch.object(comic, "_calculate_all_page_info") as mock_calc:
            comic._apply_archive_info_to_metadata(sample_metadata, calc_page_sizes=True)
            mock_calc.assert_called_once_with(sample_metadata)


# Test ZIP export
def test_export_as_zip_already_zip(sample_cbz_file, temp_dir):
    """Test exporting when already ZIP format."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        result = comic.export_as_zip(temp_dir / "output.cbz")
        assert result is True


# def test_export_as_zip_success(sample_cbz_file, temp_dir):
#     """Test successful ZIP export."""
#     with patch('darkseid.comic.ArchiverFactory.create_archiver') as mock_factory:
#         mock_archiver = Mock()
#         mock_factory.return_value = mock_archiver
#
#         comic = Comic(sample_cbz_file)
#
#         with patch.object(comic, 'is_zip', return_value=False):
#             with patch('darkseid.archivers.zip.ZipArchiver') as mock_zip_class:
#                 mock_zip_archiver = Mock()
#                 mock_zip_archiver.copy_from_archive.return_value = True
#                 mock_zip_class.return_value = mock_zip_archiver
#
#                 result = comic.export_as_zip(temp_dir / "output.cbz")
#                 assert result is True


def test_export_as_zip_failure(sample_seven_zip_path, temp_dir):
    """Test ZIP export failure."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_seven_zip_path)

        with (
            patch("darkseid.comic.ZipArchiver", side_effect=OSError("Error")),
        ):
            result = comic.export_as_zip(temp_dir / "output.cbz")
            assert result is False


# Test metadata formats detection
def test_get_metadata_formats(sample_cbz_file):
    """Test getting available metadata formats."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic, "has_metadata") as mock_has:

            def has_metadata_side_effect(fmt):
                return fmt in [MetadataFormat.COMIC_INFO, MetadataFormat.METRON_INFO]

            mock_has.side_effect = has_metadata_side_effect

            formats = comic.get_metadata_formats()
            expected = {MetadataFormat.COMIC_INFO, MetadataFormat.METRON_INFO}
            assert formats == expected


def test_get_metadata_formats_empty(sample_cbz_file):
    """Test getting metadata formats when none present."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic, "has_metadata", return_value=False):
            formats = comic.get_metadata_formats()
            assert formats == set()


# Test comic validation
def test_is_valid_comic_true(sample_cbz_file):
    """Test valid comic detection."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with (
            patch.object(comic, "is_archive_valid", return_value=True),
            patch.object(comic, "seems_to_be_a_comic_archive", return_value=True),
        ):
            assert comic.is_valid_comic() is True


def test_is_valid_comic_file_not_exists():
    """Test comic validation when file doesn't exist."""
    # This will fail during initialization, so we test differently
    non_existent = Path("/nonexistent/file.cbz")

    with pytest.raises(ComicArchiveError):
        Comic(non_existent)


def test_is_valid_comic_invalid_archive(sample_cbz_file):
    """Test comic validation with invalid archive."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic, "is_archive_valid", return_value=False):
            assert comic.is_valid_comic() is False


def test_is_valid_comic_not_comic_archive(sample_cbz_file):
    """Test comic validation when not a comic archive."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with (
            patch.object(comic, "is_archive_valid", return_value=True),
            patch.object(comic, "seems_to_be_a_comic_archive", return_value=False),
        ):
            assert comic.is_valid_comic() is False


def test_is_valid_comic_exception(sample_cbz_file):
    """Test comic validation when exception occurs."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with patch.object(comic, "is_archive_valid", side_effect=OSError("Error")):
            assert comic.is_valid_comic() is False


# Test cache reset
def test_reset_cache(sample_cbz_file):
    """Test cache reset functionality."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Populate cache
        comic.get_number_of_pages()
        assert comic._cache.page_count is not None

        # Reset cache
        comic._reset_cache()

        # Verify cache is cleared
        assert comic._cache.page_count is None
        assert comic._cache.page_list is None
        assert comic._cache.metadata_present == {}
        assert comic._cache.metadata == {}


# Test page validation
def test_validate_page_index_valid(sample_cbz_file):
    """Test page index validation with valid index."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Should not raise exception
        comic._validate_page_index(0)
        comic._validate_page_index(1)


def test_validate_page_index_negative(sample_cbz_file):
    """Test page index validation with negative index."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_factory.return_value = Mock()
        comic = Comic(sample_cbz_file)

        with pytest.raises(ValueError, match="Page index cannot be negative"):
            comic._validate_page_index(-1)


def test_validate_page_index_out_of_range(sample_cbz_file):
    """Test page index validation with out of range index."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with pytest.raises(ValueError, match=r"Page index .* is out of range"):
            comic._validate_page_index(10)


# Test page list validation and fixing
def test_validate_and_fix_page_list_mismatch(sample_cbz_file):
    """Test page list validation when counts mismatch."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Create metadata with wrong page count
        metadata = Metadata()
        metadata.pages = [ImageMetadata()]  # Only 1 page in metadata

        comic._validate_and_fix_page_list(metadata)

        # Pages should be reset and default list created
        assert len(metadata.pages) == 2  # Should match actual page count


def test_validate_and_fix_page_list_empty_pages(sample_cbz_file):
    """Test page list validation when pages list is empty."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "page2.jpg"]
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Create metadata with empty pages
        metadata = Metadata()
        metadata.pages = []

        with patch.object(metadata, "set_default_page_list") as mock_set_default:
            comic._validate_and_fix_page_list(metadata)
            mock_set_default.assert_called_once_with(2)


# Test error handling in exception classes
def test_comic_error_inheritance():
    """Test that custom exceptions inherit correctly."""
    assert issubclass(ComicArchiveError, ComicError)
    assert issubclass(ComicMetadataError, ComicError)
    assert issubclass(ComicError, Exception)


def test_comic_exceptions_can_be_raised():
    """Test that custom exceptions can be raised and caught."""
    msg = "Test error"
    with pytest.raises(ComicError):
        raise ComicError(msg)

    msg = "Archive error"
    with pytest.raises(ComicArchiveError):
        raise ComicArchiveError(msg)

    msg = "Metadata error"
    with pytest.raises(ComicMetadataError):
        raise ComicMetadataError(msg)


# Test constants
def test_constants():
    """Test that constants are properly defined."""
    assert isinstance(SUPPORTED_IMAGE_EXTENSIONS, frozenset)
    assert ".jpg" in SUPPORTED_IMAGE_EXTENSIONS
    assert ".jpeg" in SUPPORTED_IMAGE_EXTENSIONS
    assert ".png" in SUPPORTED_IMAGE_EXTENSIONS
    assert ".gif" in SUPPORTED_IMAGE_EXTENSIONS
    assert ".webp" in SUPPORTED_IMAGE_EXTENSIONS
    assert ".jxl" in SUPPORTED_IMAGE_EXTENSIONS

    assert COMIC_RACK_FILENAME == "ComicInfo.xml"
    assert METRON_INFO_FILENAME == "MetronInfo.xml"


# Integration-style tests
def test_full_workflow_read_metadata(sample_cbz_file):
    """Test a complete workflow of reading metadata."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.get_filename_list.return_value = ["page1.jpg", "ComicInfo.xml"]
        mock_archiver.read_file.return_value = b"<ComicInfo><Number>1.MU</Number></ComicInfo>"
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        # Check if has metadata
        with patch.object(comic, "seems_to_be_a_comic_archive", return_value=True):
            assert comic.has_metadata(MetadataFormat.COMIC_INFO) is True

        # Read raw metadata
        raw_data = comic.read_raw_ci_metadata()
        assert raw_data == "<ComicInfo><Number>1.MU</Number></ComicInfo>"

        # Read parsed metadata
        with patch("darkseid.metadata.comicinfo.ComicInfo.metadata_from_string") as mock_parse:
            mock_metadata = Metadata()
            mock_metadata.issue = "1.MU"
            mock_parse.return_value = mock_metadata

            metadata = comic.read_metadata(MetadataFormat.COMIC_INFO)
            assert metadata.issue == "1.MU"


def test_full_workflow_write_and_remove_metadata(sample_cbz_file, sample_metadata):
    """Test a complete workflow of writing and removing metadata."""
    with patch("darkseid.comic.ArchiverFactory.create_archiver") as mock_factory:
        mock_archiver = Mock()
        mock_archiver.is_write_operation_expected.return_value = True
        mock_archiver.get_filename_list.return_value = ["page1.jpg"]
        mock_archiver.write_file.return_value = True
        mock_archiver.remove_files.return_value = True
        mock_factory.return_value = mock_archiver

        comic = Comic(sample_cbz_file)

        with (
            patch.object(comic, "is_writable", return_value=True),
            patch(
                "darkseid.metadata.comicinfo.ComicInfo.string_from_metadata", return_value="<xml/>"
            ),
        ):
            # Write metadata
            result = comic.write_metadata(sample_metadata, MetadataFormat.COMIC_INFO)
            assert result is True

            # Now remove it
            with patch.object(comic, "has_metadata", return_value=True):
                result = comic.remove_metadata([MetadataFormat.COMIC_INFO])
                assert result is True


def test_read_metadata_rejects_oversized_metadata(temp_dir, monkeypatch):
    """Test oversized metadata files are refused instead of loaded into memory."""
    monkeypatch.setattr("darkseid.comic.MAX_METADATA_SIZE", 1024)
    cbz_path = temp_dir / "bomb.cbz"
    with zipfile.ZipFile(cbz_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("page001.jpg", b"fake_image_data")
        zf.writestr(
            COMIC_RACK_FILENAME,
            "<ComicInfo><Title>" + "A" * 4096 + "</Title></ComicInfo>",
        )

    comic = Comic(cbz_path)
    assert comic.has_metadata(MetadataFormat.COMIC_INFO)
    assert comic.read_raw_ci_metadata() is None
    assert not comic.read_metadata(MetadataFormat.COMIC_INFO).stories
    assert comic.validate_metadata(MetadataFormat.COMIC_INFO) == SchemaVersion.UNKNOWN


VALID_COMICINFO = "<ComicInfo><Series>Aquaman</Series><Number>1</Number></ComicInfo>"


@pytest.mark.parametrize("member", ["comicinfo.xml", "COMICINFO.XML"])
def test_non_canonical_metadata_name_is_read_and_validated(tmp_path, member):
    """Metadata found under a non-canonical name must also be readable and validatable."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {member: VALID_COMICINFO}))

    assert comic.has_metadata(MetadataFormat.COMIC_INFO)
    assert comic.read_raw_ci_metadata() == VALID_COMICINFO
    metadata = comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True)
    assert metadata.series.name == "Aquaman"
    assert comic.validate_metadata(MetadataFormat.COMIC_INFO) != SchemaVersion.UNKNOWN


@pytest.mark.parametrize(
    "members",
    [
        ["sub/ComicInfo.xml"],
        ["Issue1/ComicInfo.xml", "Issue2/ComicInfo.xml"],
        ["sub\\ComicInfo.xml"],
        ["extras/ComicInfo.xml/"],
    ],
)
def test_metadata_outside_archive_root_is_ignored(tmp_path, members):
    """Only root-level metadata counts, so per-folder metadata in a bundle isn't misread."""
    cbz = _write_cbz(tmp_path / "test.cbz", dict.fromkeys(members, VALID_COMICINFO))
    comic = Comic(cbz)

    assert not comic.has_metadata(MetadataFormat.COMIC_INFO)
    assert comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True).is_empty
    assert comic.remove_metadata([MetadataFormat.COMIC_INFO])
    with zipfile.ZipFile(cbz) as zf:
        assert set(members) <= set(zf.namelist())


def test_strict_read_raises_when_detected_metadata_disappears(tmp_path):
    """A stale has_metadata() result must not turn a strict read into empty metadata."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {"ComicInfo.xml": VALID_COMICINFO}))

    with patch.object(comic, "has_metadata", return_value=True):
        comic._archiver._filename_list_cache = ["01.jpg"]
        with pytest.raises(ComicMetadataError):
            comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True)


def test_canonical_metadata_name_preferred_over_others(tmp_path):
    """The exact-case root-level name wins over other matches and nested files."""
    comic = Comic(
        _write_cbz(
            tmp_path / "test.cbz",
            {
                "sub/ComicInfo.xml": "<ComicInfo><Series>Wrong</Series></ComicInfo>",
                "comicinfo.xml": "<ComicInfo><Series>Also Wrong</Series></ComicInfo>",
                "ComicInfo.xml": VALID_COMICINFO,
            },
        )
    )

    assert comic.read_metadata(MetadataFormat.COMIC_INFO).series.name == "Aquaman"


def test_remove_metadata_removes_every_matching_member(tmp_path):
    """Removal deletes all root-level matches, not just one, and leaves nested files alone."""
    cbz = _write_cbz(
        tmp_path / "test.cbz",
        {
            "ComicInfo.xml": VALID_COMICINFO,
            "comicinfo.xml": VALID_COMICINFO,
            "sub/ComicInfo.xml": VALID_COMICINFO,
        },
    )
    comic = Comic(cbz)

    assert comic.remove_metadata([MetadataFormat.COMIC_INFO])
    assert not comic.has_metadata(MetadataFormat.COMIC_INFO)
    with zipfile.ZipFile(cbz) as zf:
        assert zf.namelist() == ["01.jpg", "sub/ComicInfo.xml"]


def test_validate_metadata_unreadable_returns_unknown(sample_cbz_file):
    """Test validate_metadata returns UNKNOWN when the metadata can't be read."""
    comic = Comic(sample_cbz_file)
    with patch.object(comic._archiver, "read_file", side_effect=ArchiverReadError("boom")):
        assert comic.validate_metadata(MetadataFormat.COMIC_INFO) == SchemaVersion.UNKNOWN


def test_every_metadata_format_has_a_spec():
    """Each real MetadataFormat must be readable, writable and checkable by Comic."""
    assert set(_FORMAT_SPECS) == set(MetadataFormat) - {MetadataFormat.UNKNOWN}
    assert _FORMAT_SPECS[MetadataFormat.COMIC_INFO].filename == COMIC_RACK_FILENAME
    assert _FORMAT_SPECS[MetadataFormat.METRON_INFO].filename == METRON_INFO_FILENAME


def test_comic_corrupt_archive_listing_error_is_handled(tmp_path):
    """Test Comic still treats an unlistable archive as having no pages or metadata."""
    corrupt = tmp_path / "corrupt.cbz"
    corrupt.write_text("not a zip file")
    comic = Comic(corrupt)

    assert comic.get_page_name_list() == []
    assert not comic.has_metadata(MetadataFormat.COMIC_INFO)
    assert comic.read_metadata(MetadataFormat.COMIC_INFO).is_empty
    assert comic.validate_metadata(MetadataFormat.COMIC_INFO) == SchemaVersion.UNKNOWN


def test_comic_reset_cache_clears_archiver_listing(tmp_path):
    """Test Comic's cache reset also makes the archiver re-read the archive."""
    cbz = _write_cbz(tmp_path / "test.cbz", {})
    comic = Comic(cbz)
    assert not comic.has_metadata(MetadataFormat.COMIC_INFO)

    with zipfile.ZipFile(cbz, "a") as zf:
        zf.writestr("ComicInfo.xml", VALID_COMICINFO)
    comic._reset_cache()

    assert comic.has_metadata(MetadataFormat.COMIC_INFO)


def test_comic_corrupt_archive_listing_logged_once(tmp_path, caplog):
    """Test an unlistable archive produces one error log, not one per layer."""
    corrupt = tmp_path / "corrupt.cbz"
    corrupt.write_text("not a zip file")

    Comic(corrupt).get_page_name_list()

    assert len([r for r in caplog.records if r.levelname == "ERROR"]) == 1


def test_remove_metadata_corrupt_archive_returns_false(tmp_path):
    """Test removing metadata from an unreadable archive fails instead of reporting success."""
    corrupt = tmp_path / "corrupt.cbz"
    corrupt.write_text("not a zip file")

    assert Comic(corrupt).remove_metadata([MetadataFormat.COMIC_INFO]) is False


def test_remove_metadata_without_metadata_still_succeeds(tmp_path):
    """Test a readable archive with nothing to remove still reports success."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {}))

    assert comic.remove_metadata([MetadataFormat.COMIC_INFO]) is True


def test_write_metadata_malformed_metadata_raises(tmp_path):
    """Test a caller bug (wrong field type) raises instead of becoming a silent False."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {}))
    metadata = Metadata()
    metadata.series = "Amazing Spider-Man"  # should be a Series

    with pytest.raises(AttributeError):
        comic.write_metadata(metadata, MetadataFormat.COMIC_INFO)


def test_write_metadata_archive_failure_returns_false(tmp_path):
    """Test an archive write failure is still reported as False."""
    comic = Comic(_write_cbz(tmp_path / "test.cbz", {}))

    with patch.object(comic._archiver, "write_file", side_effect=OSError("disk full")):
        assert comic.write_metadata(_metadata_with_series("X"), MetadataFormat.COMIC_INFO) is False


def test_unexpected_listing_error_propagates(sample_cbz_file):
    """Test errors outside the archiver contract surface instead of looking like no pages."""
    comic = Comic(sample_cbz_file)

    with (
        patch.object(comic._archiver, "get_filename_list", side_effect=RuntimeError("bug")),
        pytest.raises(RuntimeError, match="bug"),
    ):
        comic.get_page_name_list()


def test_remove_metadata_from_archive_without_pages(tmp_path):
    """Test metadata is removed even when the archive has no images."""
    cbz = tmp_path / "no_pages.cbz"
    with zipfile.ZipFile(cbz, "w") as zf:
        zf.writestr("ComicInfo.xml", VALID_COMICINFO)
        zf.writestr("notes.txt", "x")

    assert Comic(cbz).remove_metadata([MetadataFormat.COMIC_INFO]) is True
    with zipfile.ZipFile(cbz) as zf:
        assert zf.namelist() == ["notes.txt"]


def test_is_archive_valid_failure_not_logged_as_error(sample_cbz_file, caplog):
    """Test a failed validity check is a quiet False, not an ERROR traceback."""
    comic = Comic(sample_cbz_file)

    with patch.object(comic._archiver, "test", side_effect=OSError("unreadable")):
        assert comic.is_archive_valid() is False
    assert not [r for r in caplog.records if r.levelname == "ERROR"]


def test_read_metadata_encrypted_member_is_handled(tmp_path):
    """Test an encrypted ComicInfo.xml is a metadata error, not a raw RuntimeError."""
    cbz = tmp_path / "enc.cbz"
    _write_zip_with_encrypted_first_member(cbz, "ComicInfo.xml", VALID_COMICINFO, ["01.jpg"])
    comic = Comic(cbz)

    assert comic.has_metadata(MetadataFormat.COMIC_INFO)
    assert comic.read_metadata(MetadataFormat.COMIC_INFO).is_empty
    with pytest.raises(ComicMetadataError):
        comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True)
    # A write replaces the unreadable member instead of raising RuntimeError.
    assert comic.write_metadata(_metadata_with_series("X"), MetadataFormat.COMIC_INFO) is True
    assert comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True).series.name == "X"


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


def test_write_comicinfo_without_pillow_fills_image_size(tmp_path):
    """Test ImageSize is written without Pillow, and pages that have it aren't re-read."""
    cbz = tmp_path / "test.cbz"
    with zipfile.ZipFile(cbz, "w") as zf:
        zf.writestr("01.jpg", b"x" * 10)
        zf.writestr("02.jpg", b"y" * 25)
    metadata = _metadata_with_series("X")
    metadata.set_default_page_list(2)

    with patch("darkseid.comic.PILLOW_AVAILABLE", new=False):
        comic = Comic(cbz)
        assert comic.write_metadata(metadata, MetadataFormat.COMIC_INFO)
        pages = comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True).pages

        assert [p["ImageSize"] for p in pages] == ["10", "25"]
        assert not any("ImageWidth" in p or "ImageHeight" in p for p in pages)

        with patch.object(comic, "get_page", wraps=comic.get_page) as get_page:
            assert comic.write_metadata(
                comic.read_metadata(MetadataFormat.COMIC_INFO), MetadataFormat.COMIC_INFO
            )
        get_page.assert_not_called()


def _write_archive(path, members):
    """Write members ({name: str}) to a CBZ, CBT or CB7 archive chosen by suffix."""
    if path.suffix == ".cbz":
        with zipfile.ZipFile(path, "w") as zf:
            for name, content in members.items():
                zf.writestr(name, content)
    elif path.suffix == ".cbt":
        with tarfile.open(path, "w") as tf:
            for name, content in members.items():
                data = content.encode()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
    else:
        with py7zr.SevenZipFile(path, "w") as sz:
            for name, content in members.items():
                sz.writestr(content, name)
    return path


STALE_COMICINFO = "<ComicInfo><Series>Old</Series><Custom>keep me</Custom></ComicInfo>"


@pytest.mark.parametrize("suffix", [".cbz", ".cbt", ".cb7"])
def test_write_metadata_replaces_case_variant_copy(tmp_path, suffix):
    """Test writing ComicInfo.xml removes a stale comicinfo.xml, keeping its extra elements."""
    archive = _write_archive(
        tmp_path / f"test{suffix}", {"01.jpg": "x", "comicinfo.xml": STALE_COMICINFO}
    )
    comic = Comic(archive)

    assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.COMIC_INFO)

    names = comic._archiver.get_filename_list()
    assert "ComicInfo.xml" in names
    assert "comicinfo.xml" not in names
    raw = comic.read_raw_ci_metadata()
    assert "<Series>New</Series>" in raw
    assert "<Custom>keep me</Custom>" in raw  # preserved from the old file


def test_write_metron_info_replaces_case_variant_copy(tmp_path):
    """Test the cleanup applies to MetronInfo.xml too."""
    archive = _write_archive(
        tmp_path / "test.cbz",
        {
            "01.jpg": "x",
            "METRONINFO.XML": "<MetronInfo><Series><Name>Old</Name></Series></MetronInfo>",
        },
    )
    comic = Comic(archive)

    assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.METRON_INFO)

    names = comic._archiver.get_filename_list()
    assert "MetronInfo.xml" in names
    assert "METRONINFO.XML" not in names


def test_write_metadata_leaves_nested_copies_alone(tmp_path):
    """Test only root-level copies are removed, matching how metadata is found."""
    archive = _write_archive(
        tmp_path / "test.cbz", {"01.jpg": "x", "sub/comicinfo.xml": STALE_COMICINFO}
    )
    comic = Comic(archive)

    assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.COMIC_INFO)

    assert "sub/comicinfo.xml" in comic._archiver.get_filename_list()


def test_write_metadata_succeeds_when_stale_copy_cannot_be_removed(tmp_path, caplog):
    """Test a failed cleanup is a warning; the new metadata is written and read first."""
    archive = _write_archive(
        tmp_path / "test.cbz", {"01.jpg": "x", "comicinfo.xml": STALE_COMICINFO}
    )
    comic = Comic(archive)

    with patch.object(comic._archiver, "remove_files", return_value=False):
        assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.COMIC_INFO)

    assert "Could not remove replaced" in caplog.text
    assert comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True).series.name == "New"


def test_write_metadata_keeps_variant_when_canonical_file_exists(tmp_path):
    """Test a case variant that wasn't read is kept, so its unique content isn't lost."""
    archive = _write_archive(
        tmp_path / "test.cbz",
        {
            "01.jpg": "x",
            "ComicInfo.xml": "<ComicInfo><Series>Current</Series></ComicInfo>",
            "comicinfo.xml": STALE_COMICINFO,
        },
    )
    comic = Comic(archive)

    assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.COMIC_INFO)

    assert {"ComicInfo.xml", "comicinfo.xml"} <= set(comic._archiver.get_filename_list())
    assert comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True).series.name == "New"


def test_write_metadata_removes_only_the_variant_it_read(tmp_path):
    """Test with several variants, only the one merged into the write is removed."""
    archive = _write_archive(
        tmp_path / "test.cbz",
        {
            "01.jpg": "x",
            "COMICINFO.XML": "<ComicInfo><Upper>a</Upper></ComicInfo>",
            "comicinfo.xml": "<ComicInfo><Lower>b</Lower></ComicInfo>",
        },
    )
    comic = Comic(archive)

    assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.COMIC_INFO)

    variants = {"COMICINFO.XML": "<Upper>a</Upper>", "comicinfo.xml": "<Lower>b</Lower>"}
    names = set(comic._archiver.get_filename_list())
    kept = [v for v in variants if v in names]
    removed = [v for v in variants if v not in names]
    assert "ComicInfo.xml" in names
    assert len(kept) == 1
    assert len(removed) == 1
    raw = comic.read_raw_ci_metadata()
    assert variants[removed[0]] in raw  # the removed variant's content was merged
    assert variants[kept[0]] not in raw  # the kept one was never read


def test_write_metadata_keeps_variant_that_could_not_be_read(tmp_path):
    """Test an unreadable variant isn't deleted, since its contents weren't carried over."""
    cbz = tmp_path / "enc.cbz"
    _write_zip_with_encrypted_first_member(cbz, "comicinfo.xml", STALE_COMICINFO, ["01.jpg"])
    comic = Comic(cbz)

    assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.COMIC_INFO)

    assert {"ComicInfo.xml", "comicinfo.xml"} <= set(comic._archiver.get_filename_list())


def test_write_metadata_succeeds_when_removing_replaced_copy_raises(tmp_path, caplog):
    """Test a cleanup that raises is logged with its error and doesn't fail the write."""
    archive = _write_archive(
        tmp_path / "test.cbz", {"01.jpg": "x", "comicinfo.xml": STALE_COMICINFO}
    )
    comic = Comic(archive)

    with patch.object(comic._archiver, "remove_files", side_effect=OSError("permission denied")):
        assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.COMIC_INFO)

    assert "Could not remove replaced comicinfo.xml" in caplog.text
    assert "permission denied" in caplog.text  # the error itself is logged
    assert comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True).series.name == "New"


def test_write_metadata_replaces_case_variant_in_pdf(tmp_path):
    """Test PDFs, whose embedded file names are case-sensitive, get the same cleanup."""
    pymupdf = pytest.importorskip("pymupdf")
    pdf = tmp_path / "test.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.embfile_add("comicinfo.xml", STALE_COMICINFO.encode())
    doc.save(pdf)
    doc.close()
    comic = Comic(pdf)

    assert comic.write_metadata(_metadata_with_series("New"), MetadataFormat.COMIC_INFO)

    names = comic._archiver.get_filename_list()
    assert "ComicInfo.xml" in names
    assert "comicinfo.xml" not in names
    assert "<Custom>keep me</Custom>" in comic.read_raw_ci_metadata()


def _metadata_with_pages(page_count):
    metadata = _metadata_with_series("X")
    metadata.set_default_page_list(page_count)
    return metadata


def test_failed_write_leaves_caller_metadata_unchanged(tmp_path):
    """Test a failed write doesn't leave page count or page sizes in the caller's object."""
    comic = Comic(_write_archive(tmp_path / "test.cbz", {"01.jpg": "x" * 10}))
    metadata = _metadata_with_pages(1)
    before = copy.deepcopy(metadata)

    with patch.object(comic._archiver, "write_file", return_value=False):
        assert comic.write_metadata(metadata, MetadataFormat.COMIC_INFO) is False

    assert metadata == before


def test_successful_write_leaves_caller_metadata_unchanged(tmp_path):
    """Test a write doesn't modify the caller's object; the page info is in the file."""
    comic = Comic(_write_archive(tmp_path / "test.cbz", {"01.jpg": "x" * 10}))
    metadata = _metadata_with_pages(1)
    before = copy.deepcopy(metadata)

    assert comic.write_metadata(metadata, MetadataFormat.COMIC_INFO)

    assert metadata == before
    assert metadata.page_count is None
    assert metadata.pages[0]["Image"] == 0  # not converted to a string by the serializer
    assert "ImageSize" not in metadata.pages[0]
    written = comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True)
    assert written.page_count == 1
    assert written.pages[0]["ImageSize"] == "10"


@pytest.mark.parametrize("sort_list", [True, False])
def test_changing_page_name_list_does_not_affect_comic(sample_cbz_file, sort_list):
    """The returned list is a copy, so callers can't corrupt the cached page list."""
    comic = Comic(sample_cbz_file)
    comic.get_page_name_list(sort_list=sort_list).clear()

    assert comic.get_page_name_list(sort_list=sort_list) == ["page001.jpg", "page002.jpg"]
    assert comic.get_page_name(0) == "page001.jpg"
    assert comic.get_number_of_pages() == 2


def test_failed_export_as_zip_keeps_existing_target(sample_seven_zip_path, sample_cbz_file):
    """A failed export must not delete or change a file already at the target path."""
    original = sample_cbz_file.read_bytes()
    comic = Comic(sample_seven_zip_path)

    with patch.object(comic._archiver, "iter_files", side_effect=ArchiverReadError("bad")):
        assert comic.export_as_zip(sample_cbz_file) is False

    assert sample_cbz_file.read_bytes() == original


@pytest.fixture
def cb7_pages(temp_dir):
    """Create a CB7 whose pages all have different dimensions."""
    path = temp_dir / "pages.cb7"
    with py7zr.SevenZipFile(path, "w") as zf:
        for i in range(1, 5):
            buffer = io.BytesIO()
            Image.new("RGB", (i * 10, i * 20)).save(buffer, format="PNG")
            zf.writestr(buffer.getvalue(), f"page{i}.png")
    return path


def _page_dimensions(comic):
    pages = comic.read_metadata(MetadataFormat.COMIC_INFO).pages
    return [(page.get("ImageWidth"), page.get("ImageHeight")) for page in pages]


def test_page_sizes_are_read_in_bulk(cb7_pages):
    """Page sizing reads the pages together, and matches each to the right page."""
    comic = Comic(cb7_pages)
    metadata = Metadata(series=Series("Foo"))
    metadata.set_default_page_list(4)

    with patch.object(comic._archiver, "read_file") as mock_read:
        assert comic.write_metadata(metadata, MetadataFormat.COMIC_INFO)
        mock_read.assert_not_called()

    assert _page_dimensions(comic) == [("10", "20"), ("20", "40"), ("30", "60"), ("40", "80")]


@pytest.mark.parametrize(
    "error",
    [ArchiverReadError("bad"), RuntimeError("codec"), UnicodeDecodeError("utf-8", b"", 0, 1, "x")],
)
def test_page_sizes_survive_one_unreadable_page(cb7_pages, error):
    """When the bulk read fails, every page that can be read still gets its size."""
    comic = Comic(cb7_pages)
    metadata = Metadata(series=Series("Foo"))
    metadata.set_default_page_list(4)
    read_file = comic._archiver.read_file

    def failing_read(name, max_size=None):
        if name == "page2.png":
            raise error
        return read_file(name, max_size)

    with (
        patch.object(comic._archiver, "read_file", failing_read),
        patch.object(comic._archiver, "iter_files", partial(Archiver.iter_files, comic._archiver)),
    ):
        assert comic.write_metadata(metadata, MetadataFormat.COMIC_INFO)

    assert _page_dimensions(comic) == [("10", "20"), (None, None), ("30", "60"), ("40", "80")]


def test_page_sizes_with_duplicate_and_invalid_page_indexes(cb7_pages):
    """Pages sharing an index are all sized, and bad indexes don't affect the others."""
    comic = Comic(cb7_pages)
    metadata = Metadata()
    metadata.pages = [{"Image": i} for i in (1, 1, -1, 99, None, "x", [], 0)]

    comic._calculate_all_page_info(metadata)

    widths = [page.get("ImageWidth") for page in metadata.pages]
    assert widths == ["20", "20", None, None, None, None, None, "10"]


def _damage_local_file_name(path, name):
    """Make a file's name in its local ZIP header invalid UTF-8."""
    with zipfile.ZipFile(path) as zf:
        info = zf.getinfo(name)
    data = bytearray(path.read_bytes())
    data[info.header_offset + 7] |= 0x08  # Flag the name as UTF-8
    data[info.header_offset + zipfile.sizeFileHeader] = 0xFF
    path.write_bytes(data)


def test_get_page_returns_none_for_damaged_page(sample_cbz_file):
    """A damaged page is reported as None, and the other pages can still be read."""
    _damage_local_file_name(sample_cbz_file, "page001.jpg")
    comic = Comic(sample_cbz_file)

    assert comic.get_page(0) is None
    assert comic.get_page(1) is not None


def test_read_metadata_handles_damaged_metadata_file(sample_cbz_file):
    """Damaged metadata gives an empty result, or ComicMetadataError when strict."""
    _damage_local_file_name(sample_cbz_file, "ComicInfo.xml")
    comic = Comic(sample_cbz_file)

    assert comic.read_metadata(MetadataFormat.COMIC_INFO).is_empty
    with pytest.raises(ComicMetadataError):
        comic.read_metadata(MetadataFormat.COMIC_INFO, strict=True)
