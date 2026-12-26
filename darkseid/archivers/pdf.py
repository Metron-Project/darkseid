"""PDF document implementation.

This module provides an interface for working with PDF documents as archives.
PDF files are treated as archives where:
- Each page is rendered as a PNG image (page_001.png, page_002.png, etc.)
- Metadata files (ComicInfo.xml, MetronInfo.xml) can be embedded as attachments

The implementation uses pymupdf for PDF processing.

Examples:
    >>> from pathlib import Path
    >>> archiver = PdfArchiver(Path("example.pdf"))
    >>> files = archiver.get_filename_list()
    >>> # Returns: ['page_001.png', 'page_002.png', ..., 'ComicInfo.xml']
    >>> page_data = archiver.read_file("page_001.png")
    >>> # Returns PNG image data for first page
    >>> metadata = archiver.read_file("ComicInfo.xml")
    >>> # Returns ComicInfo XML data
    >>> archiver.write_file("MetronInfo.xml", xml_data)
    >>> # Embeds MetronInfo XML as attachment

Note:
    Pages are read-only (virtual PNG files rendered from PDF pages).
    Only embedded files (like ComicInfo.xml, MetronInfo.xml) can be written/removed.
    copy_from_archive() is not supported for PDFs.

"""

from __future__ import annotations

import logging
import math
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, Any

from darkseid._lazy import LazyModule, can_import
from darkseid.archivers.archiver import Archiver, ArchiverReadError

# PyMuPDF is slow to import, so it's only loaded once a PDF is used.
if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    import pymupdf

    PYMUPDF_AVAILABLE: bool
else:
    pymupdf = LazyModule("pymupdf")

logger = logging.getLogger(__name__)


def __getattr__(name: str) -> bool:
    """Work out PYMUPDF_AVAILABLE when it is first used, since that imports pymupdf."""
    if name == "PYMUPDF_AVAILABLE":
        return can_import("pymupdf")
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


class PdfArchiver(Archiver):
    """An archiver for PDF files with support for embedded metadata.

    This class provides an interface for reading pages from PDF documents
    and managing embedded metadata files. Each page is treated as a separate
    PNG image file within the archive, and metadata files (like ComicInfo.xml
    and MetronInfo.xml) can be embedded as PDF attachments.

    Pages are numbered sequentially with zero-padding (page_001.png, page_002.png, etc.).

    The implementation uses pymupdf for PDF rendering and processing.

    Attributes:
        path (Path): The filesystem path to the PDF file.

    Note:
        - PDF pages are read-only virtual files rendered at PAGE_DPI
        - Metadata files can be embedded, read, and removed as PDF attachments
        - copy_from_archive() is not supported for PDFs

    Thread Safety:
        This archiver is NOT safe for concurrent use, even from separate
        instances on separate files. PyMuPDF (pymupdf) does not support
        being called from multiple threads at once, so PdfArchiver must be
        used from a single thread at a time. This is stricter than the
        general contract in darkseid.archivers.archiver.Archiver.

    """

    # Constants for page rendering
    PAGE_ZOOM_FACTOR = 2.0
    # PDF coordinates are 72 units per inch, so the rendered resolution follows the zoom.
    PAGE_DPI = int(PAGE_ZOOM_FACTOR * 72)
    PAGE_NUMBER_PADDING = 3  # Zero-padding width (e.g., 001, 002)
    # Most memory a rendered page may use before it's compressed to PNG. A tiny file can
    # declare enormous pages, so bigger ones are rendered at a lower resolution to fit.
    MAX_RENDER_SIZE = 256 * 1024 * 1024  # 256 MiB
    _BYTES_PER_PIXEL = 3  # RGB without alpha

    def __init__(self, path: Path) -> None:
        """Initialize a PdfArchiver with the provided path.

        Args:
            path: The filesystem path to the PDF file.

        Note:
            This constructor does not validate that the file exists or is
            a valid PDF document. Validation occurs when operations are
            performed on the document.

        """
        super().__init__(path)

    def is_write_operation_expected(self) -> bool:
        """Check if write operations are supported.

        Returns:
            True: PDF files support writing embedded files (metadata).

        Note:
            This method is used by the parent class to determine if write
            operations should be attempted. For PDF files, this returns True
            to allow embedding metadata files like ComicInfo.xml and MetronInfo.xml.
            Note that PDF pages themselves remain read-only virtual files.

        """
        return True

    def can_remove_pages(self) -> bool:
        """Check if pages can be removed from the PDF.

        Returns:
            False: PDF pages are virtual, read-only files and can't be removed.

        """
        return False

    @staticmethod
    def _is_page_file(filename: str) -> bool:
        """Check if a filename represents a virtual page file.

        Args:
            filename: The filename to check.

        Returns:
            True if the filename matches the page file pattern (page_NNN.png).

        """
        return filename.startswith("page_") and filename.endswith(".png")

    @contextmanager
    def _open_pdf(self) -> Generator:
        """Context manager for safely opening and closing PDF documents.

        Yields:
            pymupdf.Document: The opened PDF document.

        Raises:
            ArchiverReadError: If PyMuPDF is installed but can't be imported.

        Note:
            This ensures the PDF is properly closed even if an exception occurs.

        """
        try:
            open_document = pymupdf.open  # Imports PyMuPDF if this is its first use
        except Exception as e:  # A broken install can raise anything, such as OSError
            msg = f"PyMuPDF can't be imported: {e}"
            raise ArchiverReadError(msg) from e
        doc = open_document(self.path)
        try:
            yield doc
        finally:
            doc.close()

    def _parse_page_number(self, archive_file: str) -> int:
        """Parse page number from filename like 'page_001.png'.

        Args:
            archive_file: The page filename (e.g., 'page_001.png').

        Returns:
            Zero-based page index.

        Raises:
            ArchiverReadError: If the filename format is invalid or page number is negative.

        """
        try:
            page_str = archive_file[5:-4]  # Extract number from "page_NNN.png"
            page_index = int(page_str) - 1
            if page_index < 0:
                msg = f"Invalid page number: {page_str}"
                raise ArchiverReadError(msg)
            return page_index  # noqa: TRY300
        except ValueError as e:
            msg = f"Invalid page filename format: {archive_file}"
            raise ArchiverReadError(msg) from e

    def _save_pdf(self, doc: Any) -> None:
        """Save PDF with incremental updates.

        Args:
            doc: The PDF document to save.

        Note:
            Uses incremental save to preserve existing content and maintain
            existing encryption settings. The cached file list is cleared even if
            the save fails, since a partial save may still have changed the file.

        """
        try:
            doc.saveIncr()
        finally:
            self.invalidate_cache()

    def _render_matrix(self, archive_file: str, page: pymupdf.Page) -> pymupdf.Matrix:
        """Get the scale to render a page at, keeping it within MAX_RENDER_SIZE.

        Args:
            archive_file: The page filename, for error messages.
            page: The page to render.

        Returns:
            A matrix for PAGE_ZOOM_FACTOR, or a smaller zoom if the page is too big for it.

        Raises:
            ArchiverFileTooLargeError: If the page is too big at any usable zoom.

        """
        matrix = pymupdf.Matrix(self.PAGE_ZOOM_FACTOR, self.PAGE_ZOOM_FACTOR)
        size = self._render_size(page, matrix)
        if size > self.MAX_RENDER_SIZE:
            # The size follows the square of the zoom. Aim a little low to allow for rounding.
            zoom = self.PAGE_ZOOM_FACTOR * math.sqrt(self.MAX_RENDER_SIZE / size) * 0.99
            matrix = pymupdf.Matrix(zoom, zoom)
            self._check_size(archive_file, self._render_size(page, matrix), self.MAX_RENDER_SIZE)
            logger.warning(
                "Rendering '%s' from '%s' at a lower resolution because it is so big",
                archive_file,
                self.path,
            )
        return matrix

    def _render_size(self, page: pymupdf.Page, matrix: pymupdf.Matrix) -> int:
        """Calculate the bytes of memory a page needs when rendered with a matrix."""
        area = (page.rect * matrix).irect
        return area.width * area.height * self._BYTES_PER_PIXEL

    def _read_page(self, archive_file: str, max_size: int) -> bytes:
        """Read and render a page as PNG.

        Args:
            archive_file: The page filename (e.g., 'page_001.png').
            max_size: Maximum size in bytes of the rendered PNG.

        Returns:
            PNG image data rendered at PAGE_DPI resolution, or lower if the page is so
                big that it would exceed MAX_RENDER_SIZE.

        Raises:
            ArchiverReadError: If the page cannot be read or rendered.

        """
        page_index = self._parse_page_number(archive_file)

        try:
            with self._open_pdf() as doc:
                if page_index >= len(doc):
                    msg = f"Page {page_index + 1} not found (document has {len(doc)} pages)"
                    raise ArchiverReadError(msg)  # noqa: TRY301

                page = doc[page_index]
                pix = page.get_pixmap(matrix=self._render_matrix(archive_file, page))
                data = pix.tobytes("png")
                self._check_size(archive_file, len(data), max_size)
                return data

        except ArchiverReadError:  # Must come first: pymupdf may not be importable
            raise
        except pymupdf.FileDataError as e:
            self._handle_error("read", archive_file, e)
            msg = f"Corrupt or invalid PDF file: {e}"
            raise ArchiverReadError(msg) from e
        except Exception as e:
            self._handle_error("read", archive_file, e)
            msg = f"Failed to read page from PDF: {e}"
            raise ArchiverReadError(msg) from e

    def _read_embedded_file(self, archive_file: str, max_size: int) -> bytes:
        """Read an embedded file from the PDF.

        Args:
            archive_file: The embedded filename (e.g., 'ComicInfo.xml').
            max_size: Maximum uncompressed size in bytes to read.

        Returns:
            The embedded file content as bytes.

        Raises:
            ArchiverReadError: If the file cannot be read.

        """
        try:
            with self._open_pdf() as doc:
                # Check if the embedded file exists
                if archive_file not in doc.embfile_names():
                    msg = f"Embedded file not found: {archive_file}"
                    raise ArchiverReadError(msg)  # noqa: TRY301

                # Reject oversized files using the recorded size before decompressing
                declared_size = doc.embfile_info(archive_file).get("size", -1)
                self._check_size(archive_file, declared_size, max_size)

                data = doc.embfile_get(archive_file)
                self._check_size(archive_file, len(data), max_size)
                return data

        except ArchiverReadError:  # Must come first: pymupdf may not be importable
            raise
        except pymupdf.FileDataError as e:
            self._handle_error("read", archive_file, e)
            msg = f"Corrupt or invalid PDF file: {e}"
            raise ArchiverReadError(msg) from e
        except Exception as e:
            self._handle_error("read", archive_file, e)
            msg = f"Failed to read embedded file from PDF: {e}"
            raise ArchiverReadError(msg) from e

    def read_file(self, archive_file: str, max_size: int | None = None) -> bytes:
        """Read a file from the PDF (page or embedded file).

        Args:
            archive_file: The filename within the archive. Can be:
                         - Page file: 'page_NNN.png' (zero-padded page number, starts at 001)
                         - Embedded file: e.g., 'ComicInfo.xml', 'MetronInfo.xml'
            max_size: Maximum size in bytes to read. Defaults to MAX_READ_SIZE when None.

        Returns:
            File data as bytes:
                - For page files: PNG image data rendered at PAGE_DPI resolution, or
                  lower for enormous pages
                - For embedded files: Raw file content

        Raises:
            ArchiverFileTooLargeError: If the file's size exceeds max_size.
            ArchiverReadError: If the file cannot be read due to:

                - Invalid page filename format
                - Page number out of range
                - File not found in archive
                - Corrupt or invalid PDF file
                - PDF processing errors
                - Other I/O errors

        Examples:
            >>> archiver = PdfArchiver(Path("document.pdf"))
            >>> # Read a page
            >>> image_data = archiver.read_file("page_001.png")
            >>> # Read embedded metadata
            >>> metadata = archiver.read_file("ComicInfo.xml")

        """
        limit = self._resolve_max_size(max_size)
        if self._is_page_file(archive_file):
            return self._read_page(archive_file, limit)
        return self._read_embedded_file(archive_file, limit)

    def write_file(self, archive_file: str, data: str | bytes) -> bool:
        """Write an embedded file to the PDF.

        Args:
            archive_file: The filename for the embedded file (e.g., 'ComicInfo.xml').
                         Cannot be a page file (page_NNN.png) as pages are read-only.
            data: The data to embed (string or bytes).

        Returns:
            True if the file was successfully embedded, False otherwise.

        Note:
            - Only embedded files can be written (not PDF pages)
            - If the embedded file already exists, it will be replaced
            - String data is automatically encoded as UTF-8
            - Commonly used for ComicInfo.xml and MetronInfo.xml metadata

        Warning:
            Attempting to write to a page file (page_NNN.png) will fail
            and log a warning, as pages are read-only virtual files.

        Examples:
            >>> archiver = PdfArchiver(Path("comic.pdf"))
            >>> xml_data = '<?xml version="1.0"?><ComicInfo>...</ComicInfo>'
            >>> success = archiver.write_file("ComicInfo.xml", xml_data)

        """
        # Prevent writing to page files (they are virtual/read-only)
        if self._is_page_file(archive_file):
            logger.warning("Cannot write to virtual page file: %s", archive_file)
            return False

        # Convert string data to bytes if needed
        if isinstance(data, str):
            data = data.encode("utf-8")

        try:
            with self._open_pdf() as doc:
                # Remove existing embedded file if present
                if archive_file in doc.embfile_names():
                    doc.embfile_del(archive_file)

                # Add the new embedded file
                doc.embfile_add(archive_file, data)

                # Save the document
                self._save_pdf(doc)

            return True  # noqa: TRY300

        except Exception as e:  # noqa: BLE001 - convert any pymupdf failure to a bool result
            self._handle_error("write", archive_file, e)
            logger.warning("Failed to write embedded file to PDF: %s", e)
            return False

    def remove_files(self, filename_list: list[str]) -> bool:
        """Remove embedded files from the PDF.

        Args:
            filename_list: A list of filenames to remove. Only embedded files
                          can be removed (not page files like page_NNN.png).

        Returns:
            True if all existing embedded files were successfully removed,
                False if any error occurred or any page file was requested.
                Returns True if the list is empty or contains only non-existent files.

        Note:
            - Only embedded files can be removed (page files are read-only)
            - Non-existent files are silently ignored
            - If any page file (page_NNN.png) is requested, a warning is logged and
              nothing is removed
            - All removals are performed in a single transaction

        Examples:
            >>> archiver = PdfArchiver(Path("comic.pdf"))
            >>> archiver.remove_files(["ComicInfo.xml", "MetronInfo.xml"])
            >>> # Removes both metadata files if they exist

        """
        if not filename_list:
            return True

        # Page files are virtual, so refuse the whole request rather than
        # reporting success for a removal that can't happen.
        page_files = [f for f in filename_list if self._is_page_file(f)]
        if page_files:
            logger.warning("Cannot remove virtual page files: %s", page_files)
            return False

        embedded_files_to_remove = filename_list

        try:
            with self._open_pdf() as doc:
                # Get list of existing embedded files
                existing_embedded = set(doc.embfile_names())

                # Only remove files that actually exist
                files_to_remove = [f for f in embedded_files_to_remove if f in existing_embedded]

                if not files_to_remove:
                    return True

                # Remove each embedded file
                for filename in files_to_remove:
                    doc.embfile_del(filename)

                # Save the document
                self._save_pdf(doc)

            return True  # noqa: TRY300

        except Exception as e:  # noqa: BLE001 - convert any pymupdf failure to a bool result
            self._handle_error("remove_multiple", str(embedded_files_to_remove), e)
            logger.warning("Failed to remove embedded files from PDF: %s", e)
            return False

    def _list_files(self) -> list[str]:
        """List the PDF's virtual page files followed by its embedded files.

        Returns:
            Virtual page files ('page_001.png', ...; generated on demand when read),
                then embedded files such as 'ComicInfo.xml', sorted alphabetically.

        Raises:
            ArchiverReadError: If the PDF is corrupt or invalid, or PyMuPDF can't be
                imported.

        """
        try:
            with self._open_pdf() as doc:
                page_files = [
                    f"page_{i + 1:0{self.PAGE_NUMBER_PADDING}d}.png" for i in range(len(doc))
                ]
                return page_files + sorted(doc.embfile_names())
        except ArchiverReadError:  # Must come first: pymupdf may not be importable
            raise
        except pymupdf.FileDataError as e:
            msg = f"Corrupt or invalid PDF file: {e}"
            raise ArchiverReadError(msg) from e

    def test(self) -> bool:
        """Test whether the file is a valid PDF document.

        Returns:
            bool: True if the file is a valid PDF, False otherwise.

        Note:
            This method attempts to open the PDF with pymupdf to validate
            its structure, not just checking the file extension.

        """
        with suppress(Exception):
            with self._open_pdf():
                pass
            return True
        return False

    def copy_from_archive(self, other_archive: Archiver) -> bool:
        """Attempt to copy files from another archive to the PDF.

        Args:
            other_archive: The source archive to copy files from.

        Returns:
            False: This operation is not supported for PDF archives.

        Note:
            This method logs a warning and returns False immediately.
            Copying entire archives to PDF is not supported because:
            - PDF pages cannot be replaced with image files
            - PDFs maintain their original page structure
            - Only embedded metadata files can be written individually

            To add metadata to a PDF, use write_file() instead:
                >>> pdf.write_file("ComicInfo.xml", xml_data)

        Warning:
            A warning will be logged indicating that the copy operation
            was attempted on a PDF archive.

        Examples:
            >>> pdf_archive = PdfArchiver(Path("target.pdf"))
            >>> zip_archive = ZipArchiver(Path("source.cbz"))
            >>> success = pdf_archive.copy_from_archive(zip_archive)
            >>> print(f"Copy successful: {success}")  # Will print: Copy successful: False

        """
        logger.warning("Cannot copy to PDF archive from: %s", other_archive.path)
        return False
