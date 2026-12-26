"""7-Zip archiver implementation using py7zr library.

This module provides 7-Zip archive support for the darkseid archiver system.
It implements the Archiver abstract base class to provide consistent interface
for 7-Zip archive operations.

Requirements:
    py7zr >= 1.0.0

Examples:
    Basic usage:

    >>> from pathlib import Path
    >>> from darkseid.archivers.sevenzip import SevenZipArchiver
    >>>
    >>> # Add files to a .cb7 archive
    >>> with SevenZipArchiver(Path("example.cb7")) as archive:
    ...     archive.write_file("hello.txt", "Hello, World!")
    ...     archive.write_file("page1.jpg", b'bogus image')
    ...
    ...     # Read files from the archive
    ...     content = archive.read_file("hello.txt")
    ...     print(content.decode())  # Output: Hello, World!
    ...
    ...     # List all files
    ...     files = archive.get_filename_list()
    ...     print(files)  # Output: ['hello.txt', 'data.json']

    Reading existing archives:

    >>> with SevenZipArchiver(Path("existing.cb7")) as archive:
    ...     if archive.exists("config.txt"):
    ...         config = archive.read_file("config.txt").decode()
    ...         print(f"Config: {config}")

"""

from __future__ import annotations

import logging
from collections import Counter
from contextlib import suppress
from pathlib import PurePath
from typing import TYPE_CHECKING, ClassVar

# Pyright treats the module as always bound; at runtime it's only used when available.
if TYPE_CHECKING:
    import py7zr
    import py7zr.io

try:
    import py7zr
    import py7zr.io

    PY7ZR_AVAILABLE = True
except ImportError:
    PY7ZR_AVAILABLE = False

from darkseid.archivers.archiver import Archiver, ArchiverReadError
from darkseid.constants import IMAGE_EXTENSIONS

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

    from py7zr import FileInfo, SevenZipFile


logger = logging.getLogger(__name__)


class SevenZipArchiver(Archiver):
    """7-Zip archiver implementation using py7zr library.

    This class provides comprehensive 7-Zip archive support following the Archiver interface.
    It handles reading, writing, and management of 7-Zip archives (.cb7) using the
    py7zr library with efficient filename caching and batch operations.

    Features:
        - Full read/write support for 7-Zip archives
        - LZMA compression for optimal file size reduction
        - Filename list caching for improved performance
        - Batch operations for multiple files
        - Memory-efficient streaming operations
        - Context manager support for proper resource cleanup

    Limitations:
        - Requires py7zr >= 1.0.0 to be installed
        - Write operations require full archive reconstruction
        - No password protection support
        - Some advanced 7-Zip features may not be available
        - Performance may be slower than native 7-Zip for very large archives

    Performance Notes:
        - Filename lists are cached to avoid repeated archive parsing
        - Write operations rewrite the entire archive (7-Zip format limitation)
        - Use batch operations (remove_files) when possible

    Thread Safety:
        See darkseid.archivers.archiver.Archiver for the full contract.

    Error Handling:
        read_file() and get_filename_list() raise ArchiverReadError on failure.
        write_file(), remove_files() and copy_from_archive() log the error and
        return False.

    Examples:
        Writing to a cbz archive:

        >>> from pathlib import Path
        >>> from darkseid.archivers.sevenzip import SevenZipArchiver
        >>>
        >>> # Add files
        >>> with SevenZipArchiver(Path("comic.cb7")) as archive:
        ...     # Add text file
        ...     archive.write_file("metadata.txt", "Comic metadata here")
        ...
        ...     # Add binary file (e.g., image)
        ...     with open("page1.jpg", "rb") as f:
        ...         archive.write_file("pages/page1.jpg", f.read())
        ...
        ...     # Verify files were added
        ...     files = archive.get_filename_list()
        ...     print(f"Archive contains: {files}")

        Reading from an existing 7z archive:

        >>> # Read from existing archive
        >>> with SevenZipArchiver(Path("existing.cb7")) as archive:
        ...     # Check if archive is valid
        ...     if archive.test():
        ...         # List all files
        ...         files = archive.get_filename_list()
        ...         print(f"Found {len(files)} files")
        ...
        ...         # Read specific file
        ...         if "metadata.txt" in files:
        ...             content = archive.read_file("metadata.txt")
        ...             print(f"Metadata: {content.decode()}")
        ...
        ...         # Process all files
        ...         for filename in files:
        ...             if filename.endswith('.jpg'):
        ...                 image_data = archive.read_file(filename)
        ...                 print(f"Image {filename}: {len(image_data)} bytes")

        Batch operations for better performance:

        >>> with SevenZipArchiver(Path("batch.cb7")) as archive:
        ...     # Remove multiple files at once
        ...     files_to_remove = ["temp1.txt", "temp2.txt", "old_data.json"]
        ...     success = archive.remove_files(files_to_remove)
        ...
        ...     if success:
        ...         print("Batch removal successful")
        ...     else:
        ...         print("Some files could not be removed")

        Error handling:

        >>> from darkseid.archivers import ArchiverReadError
        >>>
        >>> try:
        ...     with SevenZipArchiver(Path("nonexistent.cb7")) as archive:
        ...         content = archive.read_file("missing.txt")
        ... except ArchiverReadError as e:
        ...     print(f"Read error: {e}")
        >>>
        >>> # Writes report failure with a False return instead of raising
        >>> if not SevenZipArchiver(Path("archive.cb7")).write_file("a.txt", "data"):
        ...     print("Write failed")

    Attributes:
        path (Path): Path to the 7-Zip archive file

    """

    # Uncompressed bytes iter_files() holds in memory at once. Each batch decompresses a
    # solid archive again from the start, so smaller batches use less memory but are slower.
    _ITER_BATCH_SIZE: ClassVar[int] = 64 * 1024 * 1024  # 64 MiB

    def __init__(self, path: Path) -> None:
        """Initialize SevenZipArchiver.

        Creates a new SevenZipArchiver instance for the specified archive file.
        The archive file doesn't need to exist yet - it will be created when
        first written to.

        Args:
            path: Path to the 7-Zip archive file. Can be any extension,
                  but typically .cb7 for comic book archives.

        Note:
            The parent directory will be created automatically when writing
            if it doesn't exist.

        Examples:
            >>> from pathlib import Path
            >>> archiver1 = SevenZipArchiver(Path("my_archive.cb7"))
            >>> archiver2 = SevenZipArchiver(Path("comics/issue1.cb7"))

        """
        super().__init__(path)

    def read_file(self, archive_file: str, max_size: int | None = None) -> bytes:
        """Read a file from the 7z archive.

        Reads the specified file from the archive and returns its contents as bytes.

        Args:
            archive_file: Path of the file within the archive. Use forward slashes
                         for directory separators regardless of platform.
            max_size: Maximum uncompressed size in bytes to read. Defaults to
                     MAX_READ_SIZE when None.

        Returns:
            The file contents as bytes. For text files, use .decode() to convert
                to string.

        Raises:
            ArchiverFileTooLargeError: If the file's uncompressed size exceeds max_size.
            ArchiverReadError: If the file cannot be read, doesn't exist, or
                             the archive is corrupted.

        Examples:
            >>> with SevenZipArchiver(Path("archive.cb7")) as archive:
            ...     # Read text file
            ...     text_data = archive.read_file("config.txt")
            ...     config = text_data.decode('utf-8')
            ...
            ...     # Read binary file
            ...     image_data = archive.read_file("images/photo.jpg")
            ...     print(f"Image size: {len(image_data)} bytes")
            ...
            ...     # Read file in subdirectory
            ...     data = archive.read_file("data/records/file.json")

        """
        if not self._path.exists():
            msg = f"Archive file does not exist: {self._path}"
            raise ArchiverReadError(msg)

        # py7zr expects consistent path separators
        normalized_path = archive_file.replace("\\", "/")
        limit = self._resolve_max_size(max_size)
        try:
            with py7zr.SevenZipFile(self._path, mode="r") as archive:
                # Reject oversized files before decompressing anything
                for info in archive.list():
                    if info.filename == normalized_path:
                        self._check_size(archive_file, info.uncompressed, limit)
                        break

                # read specific file; the factory limit bounds memory if the header lies
                seven_zip_factory = py7zr.io.BytesIOFactory(limit + 1)
                archive.extract(targets=[normalized_path], factory=seven_zip_factory)
                file_obj = seven_zip_factory.products.get(normalized_path)

                if file_obj is None:
                    msg = f"File not found in archive: {archive_file}"
                    raise ArchiverReadError(msg)  # noqa: TRY301

                # Handle different return types from py7zr
                if hasattr(file_obj, "read"):
                    content = file_obj.read()
                else:
                    raise ArchiverReadError  # noqa: TRY301
                self._check_size(archive_file, len(content), limit)
        except ArchiverReadError:
            raise
        except Exception as e:
            self._handle_error("read", archive_file, e)
            msg = f"Failed to read file {archive_file}"
            raise ArchiverReadError(msg) from e
        else:
            return content

    def iter_files(self, filenames: Iterable[str]) -> Iterator[tuple[str, bytes]]:
        """Read several files, decompressing them in batches.

        Reading a file from a solid archive decompresses everything before it, so
        reading files together is far faster than calling read_file() for each.
        See Archiver.iter_files() for the full contract.
        """
        # py7zr expects consistent path separators
        requested = [(filename, filename.replace("\\", "/")) for filename in filenames]
        if not requested:
            return
        try:
            with py7zr.SevenZipFile(self._path, mode="r") as archive:
                infos = self._first_by_name(
                    info for info in archive.list() if not info.is_directory
                )
                for batch in self._batch_files(requested, infos):
                    contents = self._extract_files(archive, [infos[name] for _, name in batch])
                    for filename, name in batch:
                        yield filename, contents[name]
                    del contents  # Free this batch before reading the next
        except ArchiverReadError:
            raise
        except Exception as e:
            self._handle_error("read", "<multiple files>", e)
            msg = f"Failed to read files from {self._path}: {e}"
            raise ArchiverReadError(msg) from e

    def _batch_files(
        self, requested: list[tuple[str, str]], infos: dict[str, FileInfo]
    ) -> Iterator[list[tuple[str, str]]]:
        """Split files into batches of at most _ITER_BATCH_SIZE uncompressed bytes.

        A file larger than that gets a batch of its own.

        Args:
            requested: Pairs of the requested file name and its name in the archive.
            infos: The archive's entries by name.

        Yields:
            Consecutive, non-empty runs of requested.

        Raises:
            ArchiverReadError: If a file isn't in the archive.

        """
        batch: list[tuple[str, str]] = []
        batch_size = 0
        for filename, name in requested:
            if name not in infos:
                msg = f"File not found in archive: {filename}"
                raise ArchiverReadError(msg)
            size = infos[name].uncompressed
            if batch and batch_size + size > self._ITER_BATCH_SIZE:
                yield batch
                batch, batch_size = [], 0
            batch.append((filename, name))
            batch_size += size
        if batch:
            yield batch

    @staticmethod
    def _first_by_name(infos: Iterable[FileInfo]) -> dict[str, FileInfo]:
        """Map file names to entries, using the first of a repeated name as read_file() does."""
        first: dict[str, FileInfo] = {}
        for info in infos:
            first.setdefault(info.filename, info)
        return first

    @staticmethod
    def _split_clashing_names(archive: SevenZipFile, names: Iterable[str]) -> list[list[str]]:
        """Split names into groups that can each be extracted together safely.

        py7zr extracts the repeats of a file named "a" as "a_0", "a_1" and so on, which
        can't be told apart from real files with those names. Any such file is put in a
        group of its own.
        """
        renamed = {
            f"{name}_{i}"
            for name, count in Counter(archive.getnames()).items()
            for i in range(count - 1)
        }
        together, alone = [], []
        for name in names:
            if name in renamed:
                alone.append([name])
            else:
                together.append(name)
        return [together, *alone] if together else alone

    def _extract_files(self, archive: SevenZipFile, infos: list[FileInfo]) -> dict[str, bytes]:
        """Read the given files from an open archive into memory.

        Each file's declared uncompressed size is checked against MAX_READ_SIZE
        before anything is decompressed.

        Args:
            archive: The archive, opened for reading.
            infos: Entries from archive.list() to read. Only the first of a repeated
                name is read.

        Returns:
            A mapping of file name to contents, in the order given.

        Raises:
            ArchiverFileTooLargeError: If a file exceeds MAX_READ_SIZE.
            Exception: Any py7zr failure reading the archive.

        """
        first = self._first_by_name(infos)
        for info in first.values():
            self._check_size(info.filename, info.uncompressed, self.MAX_READ_SIZE)

        members = {}
        for names in self._split_clashing_names(archive, first):
            archive.reset()  # py7zr can't extract twice without this
            factory = py7zr.io.BytesIOFactory(self.MAX_READ_SIZE + 1)
            archive.extract(targets=names, factory=factory)
            for filename in names:
                content = factory.products[filename].read()
                self._check_size(filename, len(content), self.MAX_READ_SIZE)
                members[filename] = content
        return {filename: members[filename] for filename in first}

    @staticmethod
    def _is_image(filename: str) -> bool:
        """Check whether a file is an image, going by its extension."""
        return PurePath(filename).suffix.lower() in IMAGE_EXTENSIONS

    def _write_archive(self, files: dict[str, bytes]) -> None:
        """Write a new archive holding files and swap it in for the current one.

        The archive is written to a temporary file that replaces the original only
        once it is complete, so the original is left untouched if writing fails.

        Images are already compressed, so they are stored as they are; compressing
        them again is very slow and saves little space. A py7zr session uses one
        compression method throughout, so other files are appended in a second one.
        An archive with fewer than two images is compressed as a whole.

        Args:
            files: A mapping of file name to contents. Images are written first,
                otherwise keeping this order.

        Raises:
            Exception: Any py7zr or file system failure writing the archive.

        """
        images = {name: data for name, data in files.items() if data and self._is_image(name)}
        # py7zr (1.1.4) writes a corrupt archive when appending to one whose only block has
        # a single file, or none with any data, so store images separately only from two up.
        if len(images) < 2:  # noqa: PLR2004
            images = {}
        others = {name: data for name, data in files.items() if name not in images}
        with self._atomic_replace() as out_path:
            mode = "w"
            for group, filters in ((images, [{"id": py7zr.FILTER_COPY}]), (others, None)):
                if group:
                    with py7zr.SevenZipFile(out_path, mode=mode, filters=filters) as archive:
                        for filename, content in group.items():
                            archive.writestr(content, filename)
                    mode = "a"

        self.invalidate_cache()

    def write_file(self, archive_file: str, data: str | bytes) -> bool:
        """Write a file to the 7z archive.

        Writes the specified data to a file in the archive. If the archive already
        exists, it will be completely reconstructed with the new file added or
        replaced. This is a limitation of the 7-Zip format.

        Args:
            archive_file: Path of the file within the archive. Use forward slashes
                         for directory separators. Parent directories will be
                         created automatically.
            data: Data to write. Can be a string (will be UTF-8 encoded) or bytes.

        Returns:
            True if the write operation was successful. False if the existing
                archive can't be read, one of its files exceeds MAX_READ_SIZE, or
                the write fails (permissions, disk space, other I/O errors). The
                original archive is left untouched on failure.

        Examples:
            >>> with SevenZipArchiver(Path("archive.cb7")) as archive:
            ...     # Write text file
            ...     archive.write_file("readme.txt", "This is a readme file")
            ...
            ...     # Write binary data
            ...     with open("image.jpg", "rb") as f:
            ...         archive.write_file("images/photo.jpg", f.read())
            ...
            ...     # Write to subdirectory
            ...     archive.write_file("data/config.json", '{"setting": "value"}')

        Performance:
            This operation rewrites the entire archive, so it can be slow for
            large archives. Consider batching multiple writes when possible.

        """
        # py7zr expects consistent path separators
        normalized_path = archive_file.replace("\\", "/")
        new_data = data.encode("utf-8") if isinstance(data, str) else data

        # Read existing files to keep into memory, leaving out any file being replaced.
        files: dict[str, bytes] = {}
        if self._path.exists() and self._path.stat().st_size > 0:
            try:
                with py7zr.SevenZipFile(self._path, mode="r") as archive:
                    keep = [
                        info
                        for info in archive.list()
                        if not info.is_directory and info.filename != normalized_path
                    ]
                    files = self._extract_files(archive, keep)
            except Exception as e:  # noqa: BLE001 - convert any py7zr failure to a bool result
                self._handle_error("open_for_read", str(self._path), e)
                return False

        files[normalized_path] = new_data
        try:
            self._write_archive(files)
        except Exception as e:  # noqa: BLE001 - convert any py7zr failure to a bool result
            self._handle_error("write", archive_file, e)
            return False
        else:
            return True

    def remove_files(self, filename_list: list[str]) -> bool:
        """Remove multiple files from the 7z archive.

        Removes all specified files from the archive in a single operation.

        Args:
            filename_list: List of file paths to remove from the archive.

        Returns:
            True if all files were removed successfully (or didn't exist),
                False if the operation failed.

        Examples:
            >>> with SevenZipArchiver(Path("archive.cb7")) as archive:
            ...     # Remove multiple files at once
            ...     files_to_remove = ["temp1.txt", "temp2.txt", "old/data.json"]
            ...     success = archive.remove_files(files_to_remove)
            ...
            ...     if success:
            ...         print("All files removed successfully")
            ...     else:
            ...         print("Some files could not be removed")

        Note:
            The operation is atomic - either all files are removed or none are.
            Files that don't exist are ignored (not treated as errors).

        """
        if not self._path.exists():
            return True  # Archive doesn't exist, so removal is successful

        # py7zr expects consistent path separators
        files_to_remove = {filename.replace("\\", "/") for filename in filename_list}

        try:
            with py7zr.SevenZipFile(self._path, mode="r") as archive:
                current = [info for info in archive.list() if not info.is_directory]
                keep = [info for info in current if info.filename not in files_to_remove]
                if len(keep) == len(current):
                    return True  # None of the files to remove are in the archive

                # Read data for files to keep
                remaining = self._extract_files(archive, keep)
        except Exception as e:  # noqa: BLE001 - convert any py7zr failure to a bool result
            self._handle_error("open_for_read", str(self._path), e)
            return False

        if not remaining:
            # If no files to keep, remove the archive.
            self._path.unlink(missing_ok=True)
            self.invalidate_cache()
            return True

        # Rewrite archive without the removed files, replacing the original once complete
        try:
            self._write_archive(remaining)
        except Exception as e:  # noqa: BLE001 - convert any py7zr failure to a bool result
            self._handle_error("remove_files", str(filename_list), e)
            return False
        else:
            return True

    def _list_files(self) -> list[str]:
        """List the files in the 7z archive; directories are left out.

        Returns:
            The file paths, sorted alphabetically, using forward slashes.

        """
        with py7zr.SevenZipFile(self._path, mode="r") as archive:
            return sorted(file_.filename for file_ in archive.list() if not file_.is_directory)

    def test(self) -> bool:
        """Test whether the 7z archive is valid.

        Checks if the archive file exists and is a valid 7-Zip archive
        that can be read. This is useful for validating archives before
        attempting to read from them.

        Returns:
            True if the archive is valid and can be read, False otherwise.

        Examples:
            >>> archive = SevenZipArchiver(Path("archive.cb7"))
            >>> if archive.test():
            ...     print("Archive is valid")
            ...     with archive:
            ...         files = archive.get_filename_list()
            ... else:
            ...     print("Archive is invalid or corrupted")

        Note:
            This method does not require the archive to be opened with
            a context manager - it can be called on any instance.

        """
        with suppress(Exception):
            return py7zr.is_7zfile(self._path)
        return False

    def copy_from_archive(self, other_archive: Archiver) -> bool:
        """Copy files from another archive to this 7z archive.

        Note:
            This operation is not supported for 7-Zip archives and will
            always return False. Converting other archive formats to 7-Zip
            is not recommended as it may not provide meaningful benefits
            and could reduce compatibility.

        Args:
            other_archive: The source archive to copy files from.

        Returns:
            False: This operation is not supported for 7-Zip archives.

        Warning:
            A warning will be logged when this method is called, indicating
            that the copy operation was attempted on a 7-Zip archive.

        Examples:
            >>> seven_zip_archive = SevenZipArchiver(Path("target.cb7"))
            >>> zip_archive = ZipArchiver(Path("source.cbz"))
            >>> result = seven_zip_archive.copy_from_archive(zip_archive)
            >>> print(f"Copy successful: {result}")  # Will print: Copy successful: False

        """
        logger.warning("Cannot copy to 7ZIP archive from: %s", other_archive.path)
        return False
