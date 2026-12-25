# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2019 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import contextlib
import functools
import hashlib
import importlib.util
import itertools
import json
import logging
import os
import pathlib
import re
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Iterable, Iterator
from http import HTTPStatus

from pymedphys._imports import tqdm

import pymedphys._utilities.filehash
from pymedphys import _config as pmp_config
from pymedphys._utilities.filesystem import exclusive_lock

from . import retry, zenodo

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_HASHES_PATH = HERE.joinpath("hashes.json")


# Every URL comes from the package's own urls.json, a Zenodo record listing,
# or the caller of data_path(url=...). file: is kept for local mirrors; the
# caller already has filesystem access, so it grants nothing new. Every other
# scheme, including the ftp: and data: schemes that urllib would accept, is
# rejected.
SUPPORTED_URL_SCHEMES = ("http", "https", "file")

# Seconds to wait for the server to respond, and for each socket read after
# that. A stalled connection then raises instead of hanging the caller
# indefinitely.
DOWNLOAD_TIMEOUT_SECONDS = 60

# HTTP statuses worth retrying. Anything else (404, 403, and so on) will not
# change on a second attempt, so the download gives up at once.
RETRYABLE_HTTP_STATUSES = frozenset(
    {
        HTTPStatus.REQUEST_TIMEOUT,
        HTTPStatus.TOO_EARLY,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.INTERNAL_SERVER_ERROR,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
        HTTPStatus.GATEWAY_TIMEOUT,
    }
)

DATA_DIR_ENVIRONMENT_VARIABLE = "PYMEDPHYS_DATA_DIR"

# Bytes read per iteration. The progress bar updates once per chunk, so this
# keeps it responsive on slow links (about 0.6 s per update at 100 kB/s) while
# the per-call overhead stays negligible. It does not affect stall detection:
# the timeout applies to each socket read, whatever the chunk size.
_CHUNK_SIZE = 64 * 1024


def _validated_cache_name(filename):
    """Refuse names that could place a cache file outside the data directory."""
    name = str(filename).replace(os.sep, "/")
    # Windows recognises both separators, even for a drive-relative path.
    path = pathlib.PureWindowsPath(name)
    if (
        not path.parts
        or path.anchor
        or "\x00" in name
        or any(not part.rstrip(" .") for part in path.parts)
    ):
        raise ValueError("Cache filename must be relative with no parent components.")

    return name


class _NoProgress:
    """Stands in for tqdm's progress bar where tqdm is not installed."""

    def update(self, _count: int) -> None:
        pass


def _tqdm_installed() -> bool:
    return importlib.util.find_spec("tqdm") is not None


def _progress_bar(total: int | None):
    """A progress bar for a download, which shows nothing without tqdm.

    tqdm comes with the user extra; text-detection downloads its model
    without it.
    """
    if not _tqdm_installed():
        return contextlib.nullcontext(_NoProgress())
    return tqdm.tqdm(
        total=total,
        unit="B",
        unit_scale=True,
        miniters=1,
        desc="Downloading",
    )


def _is_permanent_failure(error: BaseException) -> bool:
    return (
        isinstance(error, urllib.error.HTTPError)
        and error.code not in RETRYABLE_HTTP_STATUSES
    )


@retry.retry(
    (urllib.error.URLError, ConnectionError, TimeoutError),
    giveup=_is_permanent_failure,
)
def download_with_progress(url: str, filepath: str | os.PathLike[str]) -> None:
    """Download ``url`` to ``filepath`` while showing a progress bar.

    With tqdm the progress bar shows the byte count without the URL.
    Without tqdm the download is silent.

    The download is written to a temporary file beside ``filepath`` and only
    moved into place once it is complete, so an interrupted download never
    leaves a truncated file behind. Network errors, timeouts, and transient
    HTTP statuses are retried with an exponential backoff; other HTTP errors,
    such as 404, are raised immediately. Conflicting or malformed response
    framing raises ``ValueError`` before the cached file is replaced.

    Parameters
    ----------
    url : str
        An ``http``, ``https``, or ``file`` URL. Any other scheme raises
        ``ValueError``.
    filepath : str or os.PathLike
        Where the download is written.
    """
    scheme = urllib.parse.urlsplit(url).scheme
    if scheme not in SUPPORTED_URL_SCHEMES:
        raise ValueError(
            f"Unsupported URL scheme {scheme!r}; "
            f"expected one of {SUPPORTED_URL_SCHEMES}"
        )

    filepath = pathlib.Path(filepath)

    # The scheme was checked against SUPPORTED_URL_SCHEMES above, and the
    # note on that constant explains why file: is acceptable here.
    with urllib.request.urlopen(  # nosec B310
        url, timeout=DOWNLOAD_TIMEOUT_SECONDS
    ) as response:
        content_lengths = response.headers.get_all("Content-Length", [])
        transfer_encodings = response.headers.get_all("Transfer-Encoding", [])
        if content_lengths and transfer_encodings:
            # Header presence matters even when a field value is blank.
            # RFC 9112 treats conflicting response framing as an error.
            raise ValueError("Conflicting Content-Length and Transfer-Encoding headers")
        if len(content_lengths) > 1:
            # Do not trust the first of several potentially differing lengths.
            raise ValueError("Multiple Content-Length headers are invalid")

        expected_size = None
        if content_lengths:
            content_length = content_lengths[0].strip()
            if content_length.startswith("-"):
                raise ValueError("Negative Content-Length is invalid")
            if (
                not content_length
                or not content_length.isascii()
                or not content_length.isdecimal()
            ):
                raise ValueError("Invalid Content-Length header")
            expected_size = int(content_length)

        file_descriptor, temp_name = tempfile.mkstemp(
            dir=filepath.parent, prefix=".download.", suffix=".part"
        )
        temp_path = pathlib.Path(temp_name)
        try:
            with (
                os.fdopen(file_descriptor, "wb") as temp_file,
                _progress_bar(expected_size) as progress,
            ):
                received = 0
                while chunk := response.read(_CHUNK_SIZE):
                    received += len(chunk)
                    if expected_size is not None and received > expected_size:
                        raise ValueError(
                            "Download exceeded the declared Content-Length; "
                            "refusing to cache an oversized response."
                        )
                    temp_file.write(chunk)
                    progress.update(len(chunk))

            if expected_size is not None and received < expected_size:
                raise urllib.error.ContentTooShortError(
                    f"Download stopped after {received} of {expected_size} bytes",
                    (str(filepath), response.headers),
                )

            os.replace(temp_path, filepath)
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise


def get_data_dir():
    """Return the directory that caches downloaded data, creating it if needed.

    The ``PYMEDPHYS_DATA_DIR`` environment variable overrides the default of
    ``~/.pymedphys/data``. PyMedPhys requests mode 0700 for the new cache
    directory. Existing permissions are preserved. For shared use, create
    the directory first with the required ownership and permissions.
    """
    override = os.environ.get(DATA_DIR_ENVIRONMENT_VARIABLE)
    if override:
        data_dir = pathlib.Path(override)
    else:
        data_dir = pmp_config.get_config_dir().joinpath("data")

    # Restrict newly created caches: downloaded files can contain clinical data.
    # Do not alter the permissions of a caller-supplied existing directory.
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

    return data_dir


def get_file_within_data_zip(zip_name, file_name):
    dose_data_files = pymedphys.zip_data_paths(zip_name)
    path_match = [path for path in dose_data_files if path.name == file_name]

    if len(path_match) != 1:
        raise ValueError(
            f"Found {len(path_match)} matching files. Exactly 1 file is expected."
        )

    return str(path_match[0])


@functools.lru_cache()
def get_url_map():
    with open(HERE.joinpath("urls.json")) as f:
        url_map = json.load(f)

    return url_map


def get_url(filename):
    filename = str(filename).replace(os.sep, "/")
    url_map = get_url_map()

    try:
        url = url_map[filename]
    except KeyError:
        raise ValueError("The file provided isn't within pymedphys' urls.json record.")

    return url


def download_all():
    paths = []
    for file_name in get_url_map().keys():
        paths.append(data_path(file_name))

    return paths


def data_path(
    filename,
    check_hash=True,
    redownload_on_hash_mismatch=True,
    delete_when_no_hash_found=True,
    url=None,
    hash_filepath=None,
):
    """Return a cached file, downloading or repairing it when needed.

    Parameters
    ----------
    filename : str or path-like
        Relative cache name, for example ``nested/example.txt``. Absolute,
        drive-qualified, empty, and parent paths are refused on all systems.
    check_hash : bool
        Require the file to match a recorded hash.
    redownload_on_hash_mismatch : bool
        Replace a mismatched download and check it once more.
    delete_when_no_hash_found : bool
        Remove an unverifiable cached file when checking hashes.
    url : str, optional
        Source URL in place of the package's URL for the file.
    hash_filepath : path-like, optional
        JSON file of expected hashes in place of the package's list.

    Returns
    -------
    pathlib.Path
        The resolved file path.

    Raises
    ------
    ValueError
        For an unsafe name, before the cache is opened, or a failed hash
        comparison after any retry.
    KeyError
        If verification is required but the expected hash is missing.
    """
    filename = _validated_cache_name(filename)
    filepath = get_data_dir().joinpath(filename)

    containing_directory = pathlib.Path(filepath).parent
    containing_directory.mkdir(exist_ok=True, parents=True)

    # Callers of the same file take turns to check, download, or repair it, so
    # two of them cannot both replace or delete it; replacing a file that
    # another process has open fails on Windows. A valid file is never
    # modified, so callers can use the returned path after the lock is
    # released.
    with download_lock(filepath):
        return _checked_data_path(
            filename,
            filepath,
            check_hash=check_hash,
            redownload_on_hash_mismatch=redownload_on_hash_mismatch,
            delete_when_no_hash_found=delete_when_no_hash_found,
            url=url,
            hash_filepath=hash_filepath,
        )


def _checked_data_path(
    filename,
    filepath,
    check_hash,
    redownload_on_hash_mismatch,
    delete_when_no_hash_found,
    url,
    hash_filepath,
):
    """Check, download, or repair one cached file; the caller holds its lock."""
    logging.debug("Requested file already cached: %s", filepath.exists())

    if check_hash:
        try:
            get_cached_filehash(filename, hash_filepath=hash_filepath)
        except NoHashFound:
            # Unverifiable data is never served: remove any cached copy so a
            # later call cannot pick it up, and do not download it.
            if delete_when_no_hash_found and filepath.exists():
                filepath.unlink()
            raise

    if not filepath.exists():
        if url is None:
            url = get_url(filename)

        download_with_progress(url, filepath)

    if check_hash:
        hash_agrees = data_file_hash_check(filename, hash_filepath=hash_filepath)

        if not hash_agrees:
            if redownload_on_hash_mismatch:
                filepath.unlink()
                # Retry inside the lock this call already holds.
                return _checked_data_path(
                    filename,
                    filepath,
                    check_hash=True,
                    redownload_on_hash_mismatch=False,
                    delete_when_no_hash_found=True,
                    url=url,
                    hash_filepath=hash_filepath,
                )

            raise ValueError("The file on disk does not match the recorded hash.")

    return filepath.resolve()


class NoHashFound(KeyError):
    """The file has no recorded hash, so its contents cannot be verified."""


def get_cached_filehash(filename, hash_filepath=None):
    if hash_filepath is None:
        hash_filepath = DEFAULT_HASHES_PATH

    filename = str(filename).replace(os.sep, "/")

    with open(hash_filepath) as hash_file:
        hashes = json.load(hash_file)

    try:
        cached_filehash = hashes[filename]
    except KeyError:
        raise NoHashFound(
            "No hash is recorded for this file. Record its hash, or pass "
            "check_hash=False to use it unverified."
        ) from None

    return cached_filehash


def data_file_hash_check(filename, hash_filepath=None):
    if hash_filepath is None:
        hash_filepath = DEFAULT_HASHES_PATH

    filename = str(filename).replace(os.sep, "/")

    filepath = get_data_dir().joinpath(filename)
    calculated_filehash = pymedphys._utilities.filehash.hash_file(  # pylint: disable = protected-access
        filepath
    )

    cached_filehash = get_cached_filehash(filename, hash_filepath=hash_filepath)

    return cached_filehash == calculated_filehash


# Apply the same portable rules on every supported Python and OS.
_WINDOWS_DEVICE = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]")


def _unsafe_component(part: str) -> bool:
    return (
        not part
        or part.endswith((" ", "."))
        or re.search(r'[<>:"\\|?*\x00-\x1f\ud800-\udfff]', part) is not None
        or _WINDOWS_DEVICE.fullmatch(part.partition(".")[0].rstrip(" ").upper())
        is not None
    )


def _safe_zenodo_cache_component(value, description):
    """Reject non-text, absolute, ambiguous, and reserved cache paths."""
    if not isinstance(value, str) or any(
        _unsafe_component(part) for part in value.split("/")
    ):
        raise ValueError(f"Unsafe Zenodo {description} path")

    path = pathlib.Path(value)
    if description == "file" and path.suffix == ".zip" and _unsafe_component(path.stem):
        raise ValueError("Unsafe Zenodo file path")

    return path


def _zenodo_destinations(path: pathlib.Path) -> Iterator[pathlib.Path]:
    """Reserve each file, its lock, and the whole managed extraction tree."""
    yield path
    yield _sidecar_path(path, DOWNLOAD_LOCK_SUFFIX)
    if path.suffix == ".zip":
        directory = path.with_suffix("")
        yield directory
        yield _sidecar_path(directory, EXTRACTION_LOCK_SUFFIX)
        yield _sidecar_path(directory, EXTRACTED_ARCHIVE_MARKER)


def _check_zenodo_destinations(paths: Iterable[pathlib.Path]) -> None:
    # Compare components so that x conflicts with x/y but does not block xy.
    # Sorting puts a duplicate or the first descendant immediately after
    # its reserved destination. Use the same conservative rule on every OS.
    destinations = sorted(
        tuple(unicodedata.normalize("NFC", part.casefold()) for part in target.parts)
        for path in paths
        for target in _zenodo_destinations(path)
    )
    for current, following in itertools.pairwise(destinations):
        if following[: len(current)] == current:
            raise ValueError("Unsafe Zenodo file path")


def zenodo_data_paths(
    record_name, check_hash=True, redownload_on_hash_mismatch=True, filenames=None
):
    """Download selected files from a registered Zenodo record.

    Parameters
    ----------
    record_name : str
        Registered record name. Use relative names with forward slashes
        and no empty, dot, or parent components.
    check_hash : bool
        Require a recorded hash for each selected file.
    redownload_on_hash_mismatch : bool
        Retry a mismatched download once.
    filenames : collection of str, optional
        Select original file keys such as ``nested/data.zip``. By default,
        download all files. Every key is checked before this selection.

    Returns
    -------
    list of pathlib.Path
        Cached files and the extracted files of each ``.zip`` archive.

    Raises
    ------
    ValueError
        If the record or any file name is unsafe, including a reserved
        Windows name or a component ending in a space or period. This
        includes the extraction directory derived from a ZIP name.
        Also raised for conflicting files, lock names, or extraction
        destinations after case folding and Unicode normalisation.

    Notes
    -----
    Name validation precedes cache access. Later download, hash, or
    extraction errors can leave earlier files in place. Use a trusted
    cache directory without links. The metadata limit is 8 MiB.
    """
    relative_record_path = _safe_zenodo_cache_component(record_name, "record")
    file_urls = zenodo.get_zenodo_file_urls(record_name)
    paths = {name: _safe_zenodo_cache_component(name, "file") for name in file_urls}
    _check_zenodo_destinations(paths.values())
    safe_files = [
        (path, file_urls[name])
        for name, path in paths.items()
        if filenames is None or name in filenames
    ]

    logging.debug("Selected %d Zenodo file(s)", len(safe_files))

    record_directory = get_data_dir().joinpath(relative_record_path)
    record_directory.mkdir(exist_ok=True, parents=True)

    data_paths = []
    for filename, url in safe_files:
        save_filename = relative_record_path.joinpath(filename)

        if filename.suffix == ".zip":
            data_paths += zip_data_paths(
                save_filename,
                check_hash=check_hash,
                redownload_on_hash_mismatch=redownload_on_hash_mismatch,
                url=url,
            )
        else:
            data_paths.append(
                data_path(
                    save_filename,
                    check_hash=check_hash,
                    redownload_on_hash_mismatch=redownload_on_hash_mismatch,
                    url=url,
                )
            )

    return data_paths


EXTRACTED_ARCHIVE_MARKER = ".pymedphys-extracted-archive-sha1"
EXTRACTION_LOCK_SUFFIX = ".pymedphys-extraction-lock"
DOWNLOAD_LOCK_SUFFIX = ".pymedphys-download-lock"


def _sidecar_path(path, suffix):
    """Return a hidden file beside a cached file or directory, named after it.

    Keeping metadata outside the extracted members means an archive can never
    contain it, and naming it after the directory gives one file per
    directory even when several archives share that directory. A valid
    name can leave too little room for the suffix, so overlong names are
    hashed to fit the usual 255-byte filename component limit.
    """
    name = f".{path.name}{suffix}"
    if len(os.fsencode(name)) > 255:
        path_key = hashlib.sha256(os.fsencode(os.path.normcase(path.name))).hexdigest()
        name = f".{path_key}{suffix}"
    return path.with_name(name)


def extraction_lock(extract_directory):
    """Hold the lock that serialises the use of one cached archive.

    ``zip_data_paths`` holds it, for the archive's extraction directory in the
    data cache, while it downloads or repairs the archive, opens it, and
    extracts it.
    """
    return exclusive_lock(
        _sidecar_path(pathlib.Path(extract_directory), EXTRACTION_LOCK_SUFFIX)
    )


def download_lock(filepath):
    """Hold the lock that serialises checking, downloading, or repairing a file.

    ``data_path`` holds it for each cached file.
    """
    return exclusive_lock(_sidecar_path(pathlib.Path(filepath), DOWNLOAD_LOCK_SUFFIX))


def _extraction_is_current(zip_file, extract_directory, archive_hash, marker):
    """Whether the directory holds a complete extraction of this archive.

    The marker names the archive the files came from; each file must also still
    have its archived size, which catches truncated or partly written files.
    """
    try:
        if (
            not extract_directory.is_dir()
            or marker.read_bytes().strip() != archive_hash.encode("ascii")
        ):
            return False
    except OSError:
        return False

    # extractall() resolves names to their final ZipInfo entry when an archive
    # contains duplicates, so check the same entries that it actually writes.
    for name in zip_file.namelist():
        info = zip_file.getinfo(name)
        path = extract_directory.joinpath(name)
        if info.is_dir():
            if not path.is_dir():
                return False
            continue
        try:
            size = path.stat().st_size
        except OSError:
            return False
        if size != info.file_size:
            return False

    return True


def _refresh_cached_extraction(zip_file, zip_filepath, extract_directory):
    """Extract the archive again unless the cache already holds it intact."""
    archive_hash = pymedphys._utilities.filehash.hash_file(  # pylint: disable = protected-access
        zip_filepath
    )
    marker = _sidecar_path(extract_directory, EXTRACTED_ARCHIVE_MARKER)
    if _extraction_is_current(zip_file, extract_directory, archive_hash, marker):
        return

    # Record the archive only once every member has been written, so an
    # interrupted extraction is repeated in full next time.
    marker.unlink(missing_ok=True)
    extract_directory.mkdir(parents=True, exist_ok=True)
    zip_file.extractall(path=extract_directory)
    marker.write_text(archive_hash, encoding="utf-8")


def zip_data_paths(
    filename,
    check_hash=True,
    redownload_on_hash_mismatch=True,
    delete_when_no_hash_found=True,
    url=None,
    extract_directory=None,
    hash_filepath=None,
):
    """Download a ZIP archive and return the paths of its extracted files.

    Parameters
    ----------
    filename : str or path-like
        Relative cache name, for example ``nested/data.zip``. The cache
        name rules of ``data_path`` apply even for a custom destination.
    check_hash : bool
        Require the archive to match its recorded hash.
    redownload_on_hash_mismatch : bool
        Retry a mismatched download once.
    delete_when_no_hash_found : bool
        Remove an unverifiable cached archive when checking hashes.
    url : str, optional
        Source URL in place of the registered URL.
    extract_directory : path-like, optional
        Directory in which to add missing files. This may be outside the
        cache. By default PyMedPhys manages the extraction in the cache.
    hash_filepath : path-like, optional
        JSON file of expected hashes in place of the package's list.

    Returns
    -------
    list of pathlib.Path
        Resolved paths of extracted files.

    Raises
    ------
    ValueError
        If the cache name is unsafe, before creating the extraction lock,
        or if the hash comparison fails after any retry.
    """
    filename = _validated_cache_name(filename)
    cache_directory = get_data_dir().joinpath(
        pathlib.Path(os.path.splitext(filename)[0])
    )
    if extract_directory is None:
        extract_directory = cache_directory
        cache_managed = True
    else:
        extract_directory = pathlib.Path(extract_directory)
        cache_managed = False

    # Every caller of this archive, including one that extracts into its own
    # directory, holds the lock from checking or downloading the archive until
    # the extraction is complete. Otherwise another process could replace or
    # delete the archive while it is open, which fails on Windows, or rewrite
    # files while they are read.
    with extraction_lock(cache_directory):
        zip_filepath = data_path(
            filename,
            check_hash=check_hash,
            redownload_on_hash_mismatch=redownload_on_hash_mismatch,
            delete_when_no_hash_found=delete_when_no_hash_found,
            url=url,
            hash_filepath=hash_filepath,
        )

        with zipfile.ZipFile(zip_filepath, "r") as zip_file:
            namelist = zip_file.namelist()

            if cache_managed:
                _refresh_cached_extraction(zip_file, zip_filepath, extract_directory)
            else:
                # A caller-chosen directory, such as the GUI demo's working
                # directory, may hold files the user has edited: only add the
                # files that are missing.
                for zipped_filename in namelist:
                    if not extract_directory.joinpath(zipped_filename).exists():
                        zip_file.extract(zipped_filename, path=extract_directory)

    resolved_paths = [
        extract_directory.joinpath(zipped_filename).resolve()
        for zipped_filename in namelist
    ]

    resolved_filepaths = [path for path in resolved_paths if path.is_file()]

    return resolved_filepaths
