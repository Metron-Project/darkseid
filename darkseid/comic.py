"""A class to represent a single comic archive with comprehensive metadata support.

This module provides the Comic class for reading, writing, and manipulating comic book archives
(CBZ/ZIP, CBR/RAR, CBT, and CB7 (optional) formats) along with their associated metadata in ComicInfo and MetronInfo
formats.

Examples:
    Basic usage of the Comic class:

    >>> from pathlib import Path
    >>> comic = Comic(Path("example.cbz"))
    >>> print(f"Comic has {comic.get_number_of_pages()} pages")
    >>> metadata = comic.read_metadata(MetadataFormat.COMIC_INFO)
    >>> print(f"Issue: {metadata.series.name} #{metadata.issue}")

"""

# Copyright 2012-2014 Anthony Beville
# Copyright 2019 Brian Pepple
from __future__ import annotations

__all__ = ["Comic", "ComicArchiveError", "ComicError", "ComicMetadataError", "MetadataFormat"]

import copy
import io
import logging
import os
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import TYPE_CHECKING, Final

from natsort import natsorted, ns

# Pyright treats the module as always bound; at runtime it's only used when available.
if TYPE_CHECKING:
    from PIL import Image

try:
    from PIL import Image

    PILLOW_AVAILABLE = True
except ImportError:
    PILLOW_AVAILABLE = False


from darkseid.archivers import ArchiverError, ArchiverFactory, ArchiverReadError
from darkseid.archivers.zip import ZipArchiver
from darkseid.constants import CBZ, IMAGE_EXTENSIONS, PDF
from darkseid.metadata.base_handler import XmlError
from darkseid.metadata.comicinfo import ComicInfo
from darkseid.metadata.data_classes import ImageMetadata, Metadata
from darkseid.metadata.metroninfo import MetronInfo
from darkseid.validate import SchemaVersion, ValidateMetadata, ValidationError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from darkseid.archivers.archiver import Archiver

logger = logging.getLogger(__name__)

# Constants
SUPPORTED_IMAGE_EXTENSIONS: Final[frozenset[str]] = IMAGE_EXTENSIONS
COMIC_RACK_FILENAME: Final[str] = "ComicInfo.xml"
METRON_INFO_FILENAME: Final[str] = "MetronInfo.xml"
# Metadata XML is small; refuse anything larger to guard against decompression bombs.
MAX_METADATA_SIZE: Final[int] = 10 * 1024 * 1024  # 10 MiB


class MetadataFormat(Enum):
    """An enumeration of supported metadata formats for comic books.

    This enum defines the different metadata formats that can be stored within
    comic book archives. Each format has specific characteristics and use cases.

    Attributes:
        METRON_INFO: MetronInfo format - A comprehensive metadata format that includes
                    detailed bibliographic information and is designed for library
                    and collection management systems.
        COMIC_INFO: ComicInfo format - The standard metadata format used by ComicRack
                   and other comic reading applications.
        UNKNOWN: Unknown or unsupported metadata format.

    Examples:
        >>> fmt = MetadataFormat.COMIC_INFO
        >>> print(fmt)  # Output: ComicInfo
        >>> comic = Comic(Path("example.cbz"))
        >>> comic.has_metadata(MetadataFormat.METRON_INFO)

    """

    METRON_INFO = auto()
    COMIC_INFO = auto()
    UNKNOWN = auto()

    def __str__(self) -> str:
        """Return a human-readable string representation of the metadata format.

        Returns:
            str: A capitalized string representation (e.g., "ComicInfo", "MetronInfo").

        Examples:
            >>> str(MetadataFormat.COMIC_INFO)
            'ComicInfo'

        """
        return "".join(word.capitalize() for word in self.name.split("_"))


@dataclass
class ComicCache:
    """Cache holder for comic archive data to improve performance.

    This class centralizes all cached data for a comic, making it easier to
    manage cache invalidation and state.
    """

    metadata_present: dict[MetadataFormat, bool] = field(default_factory=dict)
    page_count: int | None = None
    page_list: list[str] | None = None
    unsorted_page_list: list[str] | None = None
    metadata: dict[MetadataFormat, Metadata] = field(default_factory=dict)

    def reset(self) -> None:
        """Clear all cached data to ensure fresh reads."""
        self.metadata_present.clear()
        self.page_count = None
        self.page_list = None
        self.unsorted_page_list = None
        self.metadata.clear()


@dataclass(frozen=True)
class _FormatSpec:
    """Everything format-specific that Comic needs to read, write, or check a metadata format.

    Attributes:
        filename: The metadata filename at the archive root.
        handler: The parser/serializer class for the format.
        calc_page_sizes: Whether writes fill in page sizes and dimensions.

    """

    filename: str
    handler: type[ComicInfo | MetronInfo]
    calc_page_sizes: bool


# The single source of format-specific settings used by Comic. Every MetadataFormat
# except UNKNOWN must have an entry.
_FORMAT_SPECS: Final[dict[MetadataFormat, _FormatSpec]] = {
    MetadataFormat.COMIC_INFO: _FormatSpec(COMIC_RACK_FILENAME, ComicInfo, calc_page_sizes=True),
    MetadataFormat.METRON_INFO: _FormatSpec(
        METRON_INFO_FILENAME, MetronInfo, calc_page_sizes=False
    ),
}


class ComicError(Exception):
    """Base exception for all comic-related errors.

    This is the parent class for all exceptions raised by the Comic class
    and related functionality. Use this for general exception handling.
    """


class ComicArchiveError(ComicError):
    """Exception raised when there are issues with the comic archive file.

    This exception is raised when:

    - The comic file doesn't exist
    - The archive is corrupted or unreadable
    - Archive format is not supported
    - File system permissions prevent access
    """


class ComicMetadataError(ComicError):
    """Exception raised when there are issues with comic metadata operations.

    This exception is raised when:

    - Metadata format is not supported
    - Metadata parsing fails
    - Metadata validation errors occur
    """


class Comic:
    """A comprehensive comic book archive handler with metadata support.

    The Comic class provides a high-level interface for working with comic book archives
    in CBZ (ZIP) CBR (RAR), CBT (TAR) and CB7 (7ZIP) formats. It supports reading and writing metadata in
    ComicInfo and MetronInfo formats, page manipulation, and archive validation.

    Key Features:
        - Support for CBZ/ZIP, CBR/RAR, CBT/TAR, and CB7/7ZIP (optional) comic archives
        - Read/write ComicInfo and MetronInfo metadata
        - Page extraction and manipulation
        - Archive validation and format detection
        - Metadata validation with schema version detection
        - Export capabilities (e.g., CBR to CBZ conversion / CBT to CBZ conversion)

    Thread Safety:
        A single Comic instance must not be shared across threads; each thread
        should use its own instance. Read-only operations on separate instances
        (one per thread) are safe to run concurrently, except for PDF comics,
        which aren't safe for concurrent use at all (see PdfArchiver). Write
        operations must not run concurrently with any other operation, read or
        write, on the same underlying file, even from separate instances. See
        darkseid.archivers.archiver.Archiver for the full contract.

    Performance Considerations:
        - Page lists and metadata are cached after first access
        - Large archives may consume significant memory when processing all pages
        - RAR archives are read-only due to library limitations

    Examples:
        Basic usage:

        >>> from pathlib import Path
        >>> comic = Comic(Path("my_comic.cbz"))
        >>>
        >>> # Check if it's a valid comic
        >>> if comic.is_valid_comic():
        ...     print(f"Comic '{comic.name}' has {comic.get_number_of_pages()} pages")
        >>>
        >>> # Read metadata
        >>> if comic.has_metadata(MetadataFormat.COMIC_INFO):
        ...     metadata = comic.read_metadata(MetadataFormat.COMIC_INFO)
        ...     print(f"Series: {metadata.series.name}")
        >>>
        >>> # Get a page
        >>> page_data = comic.get_page(0)  # First page
        >>> if page_data:
        ...     with open("cover.jpg", "wb") as f:
        ...         f.write(page_data)

    Attributes:
        path (Path): The file system path to the comic archive.
        name (str): The filename of the comic archive.
        size (int): The size of the comic archive in bytes.

    """

    def __init__(self, path: Path | str) -> None:
        """Initialize a Comic object with the provided path.

        Args:
            path: The file system path to the comic archive. Can be a string or Path object.
                 The file must exist and be a valid ZIP or RAR archive.

        Raises:
            ComicArchiveError: If the path doesn't exist, isn't accessible, or can't be
                             opened as a valid archive format.

        Examples:
            >>> comic = Comic("my_comic.cbz")
            >>> comic_ = Comic(Path("/path/to/comic.cbr"))
            >>> print(comic.name)
            >>> print(comic_.name)

        """
        self._path: Path = Path(path) if isinstance(path, str) else path
        # This needs to be initialized *before* the archivers
        self._supported_extensions: set[str] = set()
        self._validate_path()
        self._initialize_archiver()
        self._initialize_attributes()

    def _validate_path(self) -> None:
        """Validate that the comic file path exists and is accessible.

        Raises:
            ComicArchiveError: If the path doesn't exist or isn't accessible.

        """
        if not self._path.exists():
            msg = f"Comic file does not exist: {self._path}"
            raise ComicArchiveError(msg)

    def _initialize_archiver(self) -> None:
        """Initialize the appropriate archiver for the comic file format.

        Raises:
            ComicArchiveError: If no suitable archiver can be created for the file.

        """
        try:
            self._archiver: Archiver = ArchiverFactory.create_archiver(self._path)
        except Exception as e:
            msg = f"Failed to create archiver for {self._path}: {e}"
            raise ComicArchiveError(msg) from e
        # Set the supported archive extensions
        self._supported_extensions = set(ArchiverFactory.get_supported_extensions())

    def _initialize_attributes(self) -> None:
        """Initialize instance attributes and set up caching system."""
        self._cache = ComicCache()

    def __str__(self) -> str:
        """Return the name of the comic file.

        Returns:
            str: The filename of the comic archive.

        """
        return self._path.name

    def __repr__(self) -> str:
        """Return a detailed string representation of the Comic object.

        Returns:
            str: A string representation showing the path and page count.

        Examples:
            >>> comic = Comic(Path("example.cbz"))
            >>> repr(comic)
            "Comic(path=PosixPath('/comics/example.cbz'), pages=24)"

        """
        return f"Comic(path={self._path!r}, pages={self.get_number_of_pages()})"

    def __eq__(self, other: object) -> bool:
        """Check if two Comic objects are equal based on their file paths.

        Args:
            other: Another object to compare with.

        Returns:
            bool: True if both objects are Comic instances with the same path.

        """
        if not isinstance(other, Comic):
            return NotImplemented
        return self._path == other._path

    def __hash__(self) -> int:
        """Make Comic objects hashable based on their file path.

        Returns:
            int: Hash value based on the file path.

        Note:
            This allows Comic objects to be used in sets and as dictionary keys.

        """
        return hash(self._path)

    @property
    def path(self) -> Path:
        """Get the file system path of the comic archive.

        Returns:
            Path: The path to the comic archive file.

        """
        return self._path

    @property
    def name(self) -> str:
        """Get the filename of the comic archive.

        Returns:
            str: The filename without the directory path.

        """
        return self._path.name

    @property
    def size(self) -> int:
        """Get the size of the comic archive file in bytes.

        Returns:
            int: The file size in bytes.

        Raises:
            OSError: If the file cannot be accessed or doesn't exist.

        """
        return self._path.stat().st_size

    def _reset_cache(self) -> None:
        """Clear all cached data to ensure fresh reads.

        This method is called after every attempt to modify the archive, whether it
        succeeded, failed or raised, so cached data never outlives a change to the archive.
        The archiver's own file-list cache is cleared too.
        """
        self._cache.reset()
        self._archiver.invalidate_cache()

    def _validate_page_index(self, index: int) -> None:
        """Validate that a page index is within the valid range.

        Args:
            index: The page index to validate (0-based).

        Raises:
            ValueError: If the index is negative or exceeds the available pages.

        Note:
            Page indices are 0-based, so valid indices range from 0 to page_count-1.

        """
        if index < 0:
            msg = f"Page index cannot be negative: {index}"
            raise ValueError(msg)

        page_count = self.get_number_of_pages()
        if index >= page_count:
            msg = f"Page index {index} is out of range (0-{page_count - 1})"
            raise ValueError(msg)

    def is_archive_valid(self) -> bool:
        """Test whether the archive file is valid and readable.

        This method performs a comprehensive check to determine if the archive
        can be opened and read as either a ZIP or RAR file.

        Returns:
            bool: True if the archive is valid and readable, False otherwise.

        Note:
            This method is more thorough than just checking file extensions,
            as it actually attempts to open and validate the archive structure.

        """
        try:
            return self._archiver.test()
        except (ArchiverError, OSError) as e:
            logger.debug("Archive test failed for %s: %s", self._path, e)
            return False

    def is_writable(self) -> bool:
        """Check if the archive supports write operations.

        Returns:
            bool: True if the archive can be modified, False otherwise.

        Note:
            RAR archives are typically read-only due to library limitations.
            ZIP archives can be written to if the file system permissions allow it.

        """
        return self._archiver.is_write_operation_expected() and os.access(self._path, os.W_OK)

    def can_remove_pages(self) -> bool:
        """Check if pages can be removed from this comic.

        Returns:
            bool: True if the archive is writable and its format supports page
                removal (CBZ, CBT, CB7), False otherwise (e.g. CBR, PDF).

        Note:
            PDFs are writable so metadata can be embedded, but their pages can't
            be removed, so is_writable() alone isn't enough to answer this.

        """
        return self._archiver.can_remove_pages() and self.is_writable()

    def seems_to_be_a_comic_archive(self) -> bool:
        """Determine if the file appears to be a comic book archive.

        A file is considered a comic archive if it meets the following criteria:

        1. It's a supported archive based on it's extension
        2. It contains at least one image file

        Returns:
            bool: True if the file appears to be a comic archive, False otherwise.

        Note:
            This is a heuristic check and may not catch all edge cases.
            Use is_valid_comic() for a more comprehensive validation.

        """
        return (self._path.suffix.lower() in self._supported_extensions) and (
            self.get_number_of_pages() > 0
        )

    def get_page(self, index: int) -> bytes | None:
        """Retrieve the raw image data for a specific page.

        Args:
            index: The 0-based index of the page to retrieve.

        Returns:
            bytes | None: The raw image data of the page, or None if the page
                         cannot be retrieved (invalid index or read error).

        Examples:
            >>> comic = Comic(Path("example.cbz"))
            >>> page_data = comic.get_page(0)  # Get first page
            >>> if page_data:
            ...     with open("page_1.jpg", "wb") as f:
            ...         f.write(page_data)

        Note:
            The returned data is the raw image file content and can be written
            directly to a file or processed with image libraries like PIL.

        """
        try:
            self._validate_page_index(index)
        except ValueError:
            logger.warning("Invalid page index %d for comic %s", index, self._path)
            return None

        filename = self.get_page_name(index)
        return None if filename is None else self._read_file_safely(filename)

    def _read_file_safely(self, filename: str) -> bytes | None:
        """Safely read a file from the archive with error handling.

        Args:
            filename: The name of the file to read from the archive.

        Returns:
            bytes | None: The file data, or None if an error occurs.

        """
        try:
            return self._archiver.read_file(filename)
        except (OSError, ArchiverReadError):
            logger.exception("Error reading '%s' from '%s'", filename, self._path)
            return None

    def get_page_name(self, index: int) -> str | None:
        """Get the filename of a page by its index.

        Args:
            index: The 0-based index of the page.

        Returns:
            str | None: The filename of the page within the archive, or None if
                       the index is invalid or out of range.

        Examples:
            >>> comic = Comic(Path("example.cbz"))
            >>> filename = comic.get_page_name(0)
            >>> print(filename)  # Output: "page_01.jpg"

        """
        if index < 0:
            return None

        page_list = self._get_sorted_page_list()
        return page_list[index] if index < len(page_list) else None

    @staticmethod
    def is_image(name_path: Path) -> bool:
        """Check if a file is a supported image format.

        Args:
            name_path: The path to check (can be filename or full path).

        Returns:
            bool: True if the file has a supported image extension and isn't
                 a hidden file (doesn't start with '.').

        Note:
            Supported formats are listed in darkseid.constants.IMAGE_EXTENSIONS.
            Hidden files (starting with '.') are excluded.

        """
        return (
            name_path.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
            and not name_path.name.startswith(".")
        )

    def get_page_name_list(self, sort_list: bool = True) -> list[str]:  # noqa: FBT001, FBT002
        """Get a list of all page filenames in the archive.

        Args:
            sort_list: Whether to sort the list using natural sorting. Default is True.

        Returns:
            list[str]: A list of page filenames, filtered to include only image files.

        Note:
            - Only image files are included in the list
            - Hidden files (starting with '.') are excluded
            - Natural sorting ensures proper ordering (e.g., page10.jpg comes after page2.jpg)
            - Sorted and unsorted results are cached separately, so the order returned
              always matches ``sort_list`` regardless of call order
            - The list is a copy, so changing it doesn't affect the comic

        """
        if not sort_list:
            return list(self._get_unsorted_page_list())
        return list(self._get_sorted_page_list())

    def _get_sorted_page_list(self) -> list[str]:
        """Get the image filenames in natural order, cached after the first read."""
        if self._cache.page_list is None:
            self._cache.page_list = natsorted(self._get_unsorted_page_list(), alg=ns.IGNORECASE)
        return self._cache.page_list

    def _get_unsorted_page_list(self) -> list[str]:
        """Get the image filenames in archive order, cached after the first read."""
        if self._cache.unsorted_page_list is not None:
            return self._cache.unsorted_page_list

        try:
            files = self._archiver.get_filename_list()
            self._cache.unsorted_page_list = [
                str(name) for name in files if self.is_image(Path(str(name)))
            ]
        except ArchiverReadError:
            logger.exception("Error getting page list from %s", self._path)
            self._cache.unsorted_page_list = []

        return self._cache.unsorted_page_list

    def get_number_of_pages(self) -> int:
        """Get the total number of pages (images) in the archive.

        Returns:
            int: The number of image files in the archive.

        Note:
            This count includes only supported image formats and excludes hidden files.
            The result is cached for performance.

        """
        if self._cache.page_count is None:
            self._cache.page_count = len(self._get_unsorted_page_list())
        return self._cache.page_count

    def read_metadata(self, metadata_format: MetadataFormat, *, strict: bool = False) -> Metadata:
        """Read metadata from the archive in the specified format.

        Args:
            metadata_format: The format of metadata to read (COMIC_INFO or METRON_INFO).
            strict: If True, raise ComicMetadataError when the archive contains a metadata
                file for this format that can't be read, decoded, or parsed. If False (the
                default), such errors are logged and an empty Metadata instance is returned.

        Returns:
            Metadata: The parsed metadata object, or an empty Metadata instance
                     if the format is not recognized, the archive has no metadata in this
                     format, or (in non-strict mode) the metadata couldn't be parsed.

        Raises:
            ComicMetadataError: If ``strict`` is True and the metadata file exists but
                can't be read, decoded, or parsed (e.g. malformed XML). The original
                exception is available as ``__cause__``.

        Examples:
            >>> comic = Comic(Path("example.cbz"))
            >>> if comic.has_metadata(MetadataFormat.COMIC_INFO):
            ...     metadata = comic.read_metadata(MetadataFormat.COMIC_INFO)
            ...     print(f"Series: {metadata.series.name}")
            ...     print(f"Issue: {metadata.issue}")

        Note:
            - The result is cached after first read
            - Page list validation is performed to ensure consistency
            - Returns empty Metadata object if format is unsupported
            - Metadata that fails to parse is not cached, so a later strict call
              still reports the error

        """
        spec = _FORMAT_SPECS.get(metadata_format)
        if spec is None:
            logger.warning("Unknown metadata format: %s", metadata_format)
            return Metadata()

        return self._read_and_cache_metadata(metadata_format, spec.handler(), strict=strict)

    def _read_and_cache_metadata(
        self, metadata_format: MetadataFormat, parser: MetronInfo | ComicInfo, *, strict: bool
    ) -> Metadata:
        """Read, parse, and cache metadata in the given format.

        Args:
            metadata_format: The metadata format to read.
            parser: The metadata parser instance (ComicInfo or MetronInfo).
            strict: Raise ComicMetadataError instead of returning empty metadata on failure.

        Returns:
            Metadata: The parsed metadata, or empty Metadata if none exists (or, in
                non-strict mode, if it couldn't be read or parsed).

        Raises:
            ComicMetadataError: If ``strict`` is True and the metadata can't be read or parsed.

        """
        cached = self._cache.metadata.get(metadata_format)
        if cached is not None:
            return cached

        try:
            metadata = self._parse_metadata(self._load_raw_metadata(metadata_format), parser)
        except ComicMetadataError:
            if strict:
                raise
            logger.exception("Error reading %s metadata from %s", metadata_format, self._path)
            # Don't cache the failure; a later strict read must still see the error.
            # Still give the empty result a default page list, as a successful read would.
            metadata = Metadata()
            metadata.set_default_page_list(self.get_number_of_pages())
            return metadata

        self._validate_and_fix_page_list(metadata)
        self._cache.metadata[metadata_format] = metadata
        return metadata

    def _parse_metadata(self, raw_metadata: str | None, parser: MetronInfo | ComicInfo) -> Metadata:
        """Parse raw metadata XML using the appropriate parser.

        Args:
            raw_metadata: The raw XML metadata string.
            parser: The metadata parser instance (ComicInfo or MetronInfo).

        Returns:
            Metadata: Parsed metadata object, or empty Metadata if there is no raw metadata.

        Raises:
            ComicMetadataError: If the raw metadata can't be parsed, including when the
                metadata file exists but is empty.

        """
        if raw_metadata is None:
            return Metadata()

        try:
            return parser.metadata_from_string(raw_metadata)
        # The XML is untrusted, so any parser failure is reported as ComicMetadataError
        # (raised in strict mode, logged otherwise) rather than escaping as a bare error.
        except Exception as e:
            msg = f"Unable to parse metadata from {self._path}: {e}"
            raise ComicMetadataError(msg) from e

    def _validate_and_fix_page_list(self, metadata: Metadata) -> None:
        """Validate and fix inconsistencies in the metadata page list.

        This method ensures that the page count in metadata matches the actual
        number of image files in the archive. If there's a mismatch, it resets
        the page list to default values.

        Args:
            metadata: The metadata whose page list is checked and fixed in place.

        """
        actual_page_count = self.get_number_of_pages()
        metadata_page_count = len(metadata.pages)

        # If page counts don't match, reset the page list
        if metadata_page_count not in (0, actual_page_count):
            logger.warning(
                "Page count mismatch in %s: metadata has %d pages, archive has %d",
                self._path,
                metadata_page_count,
                actual_page_count,
            )
            metadata.pages = []

        # Set default page list if empty
        if not metadata.pages:
            metadata.set_default_page_list(actual_page_count)

    def _read_raw_metadata(self, metadata_format: MetadataFormat) -> str | None:
        """Read raw metadata XML from the archive.

        Args:
            metadata_format: The format of metadata to read.

        Returns:
            str | None: The raw XML metadata as a string, or None if not found or error.

        """
        try:
            return self._load_raw_metadata(metadata_format)
        except ComicMetadataError:
            logger.exception("Error reading raw metadata from %s", self._path)
            return None

    def _load_raw_metadata(self, metadata_format: MetadataFormat) -> str | None:
        """Read raw metadata XML from the archive, raising on read or decode errors.

        Args:
            metadata_format: The format of metadata to read.

        Returns:
            str | None: The raw XML metadata as a string, or None if the archive has none.

        Raises:
            ComicMetadataError: If the metadata file exists but can't be read or decoded.

        """
        if not self.has_metadata(metadata_format):
            return None

        filename = self._get_metadata_filename(metadata_format)
        if filename is None:
            return None

        try:
            raw_bytes = self._read_metadata_file(filename)
            if raw_bytes is None:
                # has_metadata() said the file exists, so not finding it now is an error.
                msg = f"{filename} not found in {self._path}"
                raise ComicMetadataError(msg)
            return raw_bytes.decode("utf-8")
        except ArchiverReadError as e:
            msg = f"Unable to read {filename} from {self._path}: {e}"
            raise ComicMetadataError(msg) from e
        except UnicodeDecodeError as e:
            msg = f"Unable to decode {filename} from {self._path} as UTF-8: {e}"
            raise ComicMetadataError(msg) from e

    def _get_metadata_filename(self, metadata_format: MetadataFormat) -> str | None:
        """Get the standard filename for the specified metadata format.

        Args:
            metadata_format: The metadata format.

        Returns:
            str | None: The filename for the metadata format, or None if unknown.

        """
        spec = _FORMAT_SPECS.get(metadata_format)
        return spec.filename if spec else None

    def _find_metadata_members(self, filename: str) -> list[str]:
        """Find every root-level archive member matching a metadata filename, best match first.

        Matching ignores case, so ``comicinfo.xml`` matches ``ComicInfo.xml``. Only members
        at the archive root count: ``sub/ComicInfo.xml`` does not, so a bundle of issues
        with per-folder metadata is not mistaken for one comic. An exact-case match sorts
        first.

        Args:
            filename: The standard metadata filename (e.g., "ComicInfo.xml").

        Returns:
            list[str]: The actual member names in the archive, best match first.

        """
        target = filename.lower()
        matches = [
            str(path) for path in self._archiver.get_filename_list() if str(path).lower() == target
        ]
        return sorted(matches, key=lambda member: (member != filename, member))

    def _read_metadata_file(self, filename: str) -> bytes | None:
        """Read the best-matching archive member for a metadata filename.

        Args:
            filename: The standard metadata filename (e.g., "ComicInfo.xml").

        Returns:
            bytes | None: The member's contents, or None if no member matches.

        Raises:
            ArchiverReadError: If the member can't be read.

        """
        members = self._find_metadata_members(filename)
        if not members:
            return None
        return self._archiver.read_file(members[0], max_size=MAX_METADATA_SIZE)

    def read_raw_ci_metadata(self) -> str | None:
        """Read raw ComicInfo metadata XML from the archive.

        Returns:
            str | None: The raw ComicInfo XML as a string, or None if not found.

        Note:
            This method returns the raw XML content without any parsing or validation.
            Use read_metadata() for parsed metadata objects.

        """
        return self._read_raw_metadata(MetadataFormat.COMIC_INFO)

    def read_raw_mi_metadata(self) -> str | None:
        """Read raw MetronInfo metadata XML from the archive.

        Returns:
            str | None: The raw MetronInfo XML as a string, or None if not found.

        Note:
            This method returns the raw XML content without any parsing or validation.
            Use read_metadata() for parsed metadata objects.

        """
        return self._read_raw_metadata(MetadataFormat.METRON_INFO)

    def write_metadata(self, metadata: Metadata, metadata_format: MetadataFormat) -> bool:
        """Write metadata to the comic archive in the specified format.

        Args:
            metadata: Metadata object to write.
            metadata_format: Format to use:
                - COMIC_INFO: ComicRack reader standard format
                - METRON_INFO: A new comic book metadata format
        Returns:
            bool: True if successful. False if the archive is read-only or the write
                fails because of an archive, I/O or metadata-value error; the error
                is logged.

        Raises:
            ComicMetadataError: If metadata format is not supported.
            TypeError, AttributeError: If ``metadata`` is malformed, for example a
                field holding the wrong type. These indicate a bug in the caller and
                are not converted to False.

        Note:
            - ``metadata`` itself is never modified, whether the write succeeds or fails.
              The archive's page count and (for ComicInfo) page sizes are added to a copy
              before it's written; read the metadata back to get them.
            - ComicInfo writes include page size calculations (slower for large archives).
              MetronInfo writes skip page calculations (faster).

        Examples:
            >>> comic = Comic("example.cbz")
            >>> metadata = Metadata(series=Series(name="Amazing Spider-Man"), issue="1")
            >>> comic.write_metadata(metadata, MetadataFormat.COMIC_INFO)
            >>> written = comic.read_metadata(MetadataFormat.COMIC_INFO)  # with page info

        """
        if not self.is_writable():
            logger.warning("Cannot write metadata to read-only archive: %s", self._path)
            return False

        spec = _FORMAT_SPECS.get(metadata_format)
        if spec is None:
            msg = f"Unsupported metadata format: {metadata_format}"
            raise ComicMetadataError(msg)

        if metadata is None:
            return False

        # Work on a copy so archive details (page count, page sizes) and serializer
        # changes never leak into the caller's object, even when the write fails.
        return self._write_metadata_format(copy.deepcopy(metadata), metadata_format, spec)

    def _write_metadata_format(
        self, metadata: Metadata, metadata_format: MetadataFormat, spec: _FormatSpec
    ) -> bool:
        """Write metadata in a specific format to the archive.

        Existing XML for the format is read first so the serializer can preserve
        elements it doesn't manage, and the result is written to the canonical filename
        (e.g. "ComicInfo.xml"). If the existing XML came from a copy differing only in
        case (e.g. "comicinfo.xml"), that copy is removed afterwards, since its contents
        now live in the canonical file. Other copies were never read, so they're left
        alone rather than deleted along with anything only they contain.

        The write and the removal are separate archive operations: if the process stops
        between them, both files remain, and reads keep preferring the canonical one.

        Args:
            metadata: The metadata to write.
            metadata_format: The format being written.
            spec: The format's filename, handler and page-size setting.

        Returns:
            bool: True if the metadata was written, False otherwise. Failing to remove
                the replaced copy is logged but doesn't make the write fail.

        """
        raw_metadata = self._read_raw_metadata(metadata_format)
        merged_from = None if raw_metadata is None else self._metadata_source(spec.filename)
        try:
            self._apply_archive_info_to_metadata(metadata, calc_page_sizes=spec.calc_page_sizes)

            raw_bytes = raw_metadata.encode("utf-8") if raw_metadata else b""
            md_string = spec.handler().string_from_metadata(metadata, raw_bytes)
            written = self._archiver.write_file(spec.filename, md_string)
        except (ArchiverError, OSError, ValueError, XmlError):
            logger.exception("Error writing metadata to %s", self._path)
            return False
        else:
            if written and merged_from is not None and merged_from != spec.filename:
                self._remove_replaced_metadata_file(merged_from)
            return written
        finally:
            # A failed or partial write may still have changed the archive.
            self._reset_cache()

    def _metadata_source(self, filename: str) -> str | None:
        """Return the archive member existing metadata is read from, or None if there is none.

        This is the same best match that _read_metadata_file() reads.

        Args:
            filename: The canonical metadata filename (e.g., "ComicInfo.xml").

        """
        try:
            members = self._find_metadata_members(filename)
        except ArchiverReadError:
            return None
        return members[0] if members else None

    def _remove_replaced_metadata_file(self, member: str) -> None:
        """Remove a case-variant metadata file whose contents were merged into a write.

        Called after the canonical file has been written, so the new metadata is already
        in place; a failure here leaves the old copy behind, which is logged.

        Args:
            member: The archive member the existing metadata was read from.

        """
        try:
            if not self._archiver.remove_files([member]):
                logger.warning("Could not remove replaced %s from %s", member, self._path)
        except (ArchiverError, OSError):
            logger.warning(
                "Could not remove replaced %s from %s", member, self._path, exc_info=True
            )

    def remove_metadata(self, metadata_format_list: list[MetadataFormat]) -> bool:
        """Remove metadata from the comic archive.

        Args:
            metadata_format_list: A list of metadata formats to remove.

        Returns:
            bool: True if any metadata was successfully removed or didn't exist,
                 False if an error occurred, including when the archive can't be read.

        Examples:
            >>> comic = Comic(Path("example.cbz"))
            >>> success = comic.remove_metadata([MetadataFormat.COMIC_INFO])
            >>> if success:
            ...     print("ComicInfo metadata removed")

        Note:
            - If the metadata doesn't exist, this method returns True
            - The archive must be writable
            - All metadata files matching the format are removed (case-insensitive)

        """
        if not any(fmt in _FORMAT_SPECS for fmt in metadata_format_list):
            logger.warning("Unsupported metadata formats for removal: %s", metadata_format_list)
            return False

        # Look for the files directly rather than through has_metadata(), which reports
        # an unreadable archive, or one without pages, as having no metadata.
        return self._remove_metadata_files(metadata_format_list)

    def _metadata_present(self, metadata_format_filenames: list[str]) -> list[str]:
        """Find all metadata files present in the archive (case-insensitive).

        Args:
            metadata_format_filenames: List of metadata filenames to search for.

        Returns:
            List of actual file paths found in the archive matching the filenames.

        """
        members: list[str] = []
        for filename in metadata_format_filenames:
            members.extend(m for m in self._find_metadata_members(filename) if m not in members)
        return members

    def _remove_metadata_files(self, metadata_format_list: list[MetadataFormat]) -> bool:
        """Remove metadata files from the archive.

        Args:
            metadata_format_list: A list of metadata formats to remove.

        Returns:
            bool: True if the files were removed or none were present, False if the
                archive can't be read or the removal fails.

        """
        # Build list of filenames to remove
        metadata_format_filenames = []

        for fmt in metadata_format_list:
            filename = self._get_metadata_filename(fmt)
            if filename is not None:
                metadata_format_filenames.append(filename)

        try:
            all_metadata_present = self._metadata_present(metadata_format_filenames)
        except ArchiverReadError:
            logger.exception("Cannot remove metadata from unreadable archive %s", self._path)
            return False
        if not all_metadata_present:
            logger.info("No metadata found in %s", self._path)
            return True  # Already removed, consider it success

        try:
            return self._archiver.remove_files(all_metadata_present)
        except (ArchiverError, OSError):
            logger.exception("Error removing metadata from %s", self._path)
            return False
        finally:
            # A failed or partial removal may still have changed the archive.
            self._reset_cache()

    def remove_pages(self, pages_index: list[int]) -> bool:
        """Remove pages from the comic archive by their indices (0-based).

        This is a destructive operation that cannot be undone. Cached data is
        cleared after any removal attempt, successful or not.

        Args:
            pages_index: List of zero-based page indices to remove.

        Returns:
            bool: True if successful, False if failed.

        Raises:
            ValueError: If any page index is negative or out of range.

        """
        if not pages_index:
            logger.warning("No pages specified for removal")
            return False

        if not self.can_remove_pages():
            logger.warning("Cannot remove pages from archive: %s", self._path)
            return False

        return self._remove_pages_by_index(pages_index)

    def _remove_pages_by_index(self, pages_index: list[int]) -> bool:
        """Remove pages by their indices.

        Args:
            pages_index: List of page indices to remove.

        Returns:
            True if successful, False otherwise.

        """
        try:
            # Validate all indices first
            for idx in pages_index:
                self._validate_page_index(idx)

            # Get page names to remove
            pages_to_remove = [
                page_name
                for idx in pages_index
                if (page_name := self.get_page_name(idx)) is not None
            ]

        except ValueError:
            logger.exception("Invalid page index for removal")
            return False

        if not pages_to_remove:
            logger.warning("No valid pages found for removal")
            return False

        try:
            return self._archiver.remove_files(pages_to_remove)
        except (ArchiverError, OSError):
            logger.exception("Error removing pages from %s", self._path)
            return False
        finally:
            # A failed or partial removal may still have changed the archive.
            self._reset_cache()

    def _check_metadata_present(self, filename: str) -> bool:
        """Check the archive for a metadata file, without using the cache.

        Args:
            filename: The metadata filename to check for.

        Returns:
            True if the archive looks like a comic and has the file, False otherwise.

        """
        if not self.seems_to_be_a_comic_archive():
            return False
        try:
            return bool(self._find_metadata_members(filename))
        except ArchiverReadError:
            logger.exception("Error checking for metadata file in %s", self._path)
            return False

    def has_metadata(self, fmt: MetadataFormat) -> bool:
        """Check if the archive contains metadata in the specified format.

        Performs case-insensitive search for metadata files. Results are cached.

        Args:
            fmt: Metadata format to check (COMIC_INFO or METRON_INFO).

        Returns:
            bool: True if metadata exists, False otherwise.

        """
        spec = _FORMAT_SPECS.get(fmt)
        if spec is None:
            return False

        cached = self._cache.metadata_present.get(fmt)
        if cached is None:
            cached = self._cache.metadata_present[fmt] = self._check_metadata_present(spec.filename)
        return cached

    def _apply_archive_info_to_metadata(
        self,
        metadata: Metadata,
        calc_page_sizes: bool = False,  # noqa: FBT002, FBT001
    ) -> None:
        """Apply page information from the archive to the metadata.

        When ``calc_page_sizes`` is set, each page's ImageSize (its size in bytes) is
        filled in, plus ImageWidth/ImageHeight when Pillow is installed.

        Args:
            metadata: The metadata object to update.
            calc_page_sizes: Whether to calculate page sizes. Default is False.

        """
        metadata.page_count = self.get_number_of_pages()

        # Do not calculate page sizes for PDF files, as it can be very slow and resource-intensive.
        if not calc_page_sizes or self._path.suffix.lower() == PDF:
            return

        if not PILLOW_AVAILABLE:
            logger.warning(
                "Unable to calculate page dimensions since Pillow is not available: %s",
                self._path.name,
            )

        self._calculate_all_page_info(metadata)

    def _calculate_all_page_info(self, metadata: Metadata) -> None:
        """Calculate page information for all pages in metadata.

        Args:
            metadata: The metadata object containing pages.

        """
        pages_by_filename: dict[str, list[ImageMetadata]] = {}
        for page in metadata.pages:
            if self._should_calculate_page_info(page):
                filename = self._get_page_filename(page)
                if filename is not None:
                    pages_by_filename.setdefault(filename, []).append(page)

        for filename, data in self._iter_files_safely(list(pages_by_filename)):
            for page in pages_by_filename[filename]:
                self._set_page_info(page, data, filename)

    def _iter_files_safely(self, filenames: list[str]) -> Iterator[tuple[str, bytes]]:
        """Read several files from the archive, logging and leaving out unreadable ones.

        Files are read in bulk. If that fails, the rest are read one at a time so that
        a single bad file doesn't affect the others.

        Args:
            filenames: The names of the files to read.

        Yields:
            Each readable file's name and contents.

        """
        if not filenames:
            return

        remaining = dict.fromkeys(filenames)
        try:
            for filename, data in self._archiver.iter_files(filenames):
                del remaining[filename]
                yield filename, data
        # Damaged files can raise errors the archivers don't convert, such as a codec's own
        except Exception:
            logger.warning(
                "Bulk read of '%s' failed, reading files individually", self._path, exc_info=True
            )

        for filename in remaining:
            try:
                data = self._read_file_safely(filename)
            except Exception:
                logger.exception("Error reading '%s' from '%s'", filename, self._path)
                continue
            if data is not None:
                yield filename, data

    @staticmethod
    def _should_calculate_page_info(page: ImageMetadata) -> bool:
        """Determine if page information should be calculated.

        Without Pillow only ImageSize can be filled in, so pages that already have it
        are skipped rather than re-read on every write.
        """
        required_keys = (
            {"ImageSize", "ImageHeight", "ImageWidth"} if PILLOW_AVAILABLE else {"ImageSize"}
        )
        return any(key not in page for key in required_keys)

    def _get_page_filename(self, page: ImageMetadata) -> str | None:
        """Get the archive filename a page's metadata refers to, or None if it's invalid."""
        image = page.get("Image")
        try:
            if image is None:
                raise ValueError  # noqa: TRY301
            idx = int(image)
            self._validate_page_index(idx)
        except (TypeError, ValueError, OverflowError):  # Page data is untrusted
            logger.warning("Invalid page index in metadata for %s: %s", self._path, image)
            return None
        return self.get_page_name(idx)

    def _set_page_info(self, page: ImageMetadata, data: bytes, filename: str) -> None:
        """Set a page's size in bytes and, when they can be read, its dimensions.

        Args:
            page: The page metadata to update.
            data: The image data.
            filename: The page's filename, for logging.

        """
        page["ImageSize"] = str(len(data))
        try:
            self._set_image_dimensions(page, data, filename)
        except Exception:  # Image data is untrusted; sizing is best effort
            logger.exception("Error calculating page info for page %s", filename)

    @staticmethod
    def _set_image_dimensions(page: ImageMetadata, data: bytes, filename: str) -> None:
        """Set image dimensions for a page.

        Args:
            page: The page metadata to update.
            data: The image data.
            filename: The page's filename, for logging.

        """
        if not PILLOW_AVAILABLE:
            return
        try:
            with Image.open(io.BytesIO(data)) as page_image:
                width, height = page_image.size
                page["ImageHeight"] = str(height)
                page["ImageWidth"] = str(width)
        except (OSError, Image.DecompressionBombError):
            # If we can't get dimensions, at least we have the size
            logger.debug("Could not get image dimensions for page %s", filename)

    def export_as_zip(self, zip_filename: Path) -> bool:
        """Export the comic archive to CBZ (ZIP) format.

        Converts RAR/CBR, CBT, or CB7 archives to ZIP/CBZ format. Returns True immediately
        if already ZIP. Preserves all pages, metadata, and directory structure. Files with
        unsafe names (absolute paths, drive letters or '..' components) are skipped.

        Args:
            zip_filename: Path where the ZIP archive will be created (overwrites if exists).

        Returns:
            bool: True if successful or already ZIP, False if failed.

        Note:
            Large archives may require significant time and disk space for conversion.

        """
        if self._path.suffix.lower() == CBZ:
            logger.info("Archive %s is already in ZIP format", self._path)
            return True

        try:
            zip_archiver = ZipArchiver(zip_filename)
            return zip_archiver.copy_from_archive(self._archiver)
        except (ArchiverError, OSError):
            logger.exception("Error exporting %s to ZIP format", self._path)
            return False

    def get_metadata_formats(self) -> set[MetadataFormat]:
        """Return the set of metadata formats present in the archive.

        Returns:
            A set of MetadataFormat enums representing the available metadata.

        """
        return {fmt for fmt in _FORMAT_SPECS if self.has_metadata(fmt)}

    def validate_metadata(self, metadata_format: MetadataFormat) -> SchemaVersion:
        """Validate metadata XML and return its schema version.

        Args:
            metadata_format: Format to validate (COMIC_INFO or METRON_INFO).

        Returns:
            SchemaVersion: Detected schema version, or SchemaVersion.UNKNOWN if invalid/not found.

        """
        spec = _FORMAT_SPECS.get(metadata_format)
        if spec is None or not self.has_metadata(metadata_format):
            return SchemaVersion.UNKNOWN

        return self._validate_metadata_xml(metadata_format, spec.filename)

    def _validate_metadata_xml(
        self, metadata_format: MetadataFormat, filename: str
    ) -> SchemaVersion:
        """Validate metadata XML and return schema version.

        Args:
            metadata_format: The metadata format being validated.
            filename: The filename of the metadata file.

        Returns:
            The schema version of the metadata.

        """
        try:
            xml_bytes = self._read_metadata_file(filename)
            if xml_bytes is None:
                return SchemaVersion.UNKNOWN
            vm = ValidateMetadata(xml_bytes)
            return vm.validate()
        except (ArchiverReadError, ValidationError):
            logger.exception("Error validating %s XML archive from %s", metadata_format, self._path)
            return SchemaVersion.UNKNOWN

    def is_valid_comic(self) -> bool:
        """Perform comprehensive validation of the comic archive.

        Checks file existence, archive validity, and comic content (at least one image).

        Returns:
            bool: True if valid comic archive, False otherwise.

        """
        try:
            return (
                self._path.exists()
                and self.is_archive_valid()
                and self.seems_to_be_a_comic_archive()
            )
        except OSError:
            logger.exception("Error validating comic %s", self._path)
            return False
