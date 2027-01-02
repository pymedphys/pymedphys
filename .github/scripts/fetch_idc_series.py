# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Download series from NCI Imaging Data Commons' public bucket.

Each series is a folder of the ``idc-open-data`` bucket named by its
``crdc_series_uuid``, served anonymously over HTTPS by Amazon S3. This lists
each folder with S3's ListObjectsV2, page by page, and downloads each file
into ``<out>/<uuid>/`` with 1 MiB reads. Truncated listings need a fresh
continuation token. Incomplete object transfers retry from the start.
A rejected listing leaves no new folder for that series. Use a fresh
output folder after a partial download. The validation workflow checks
the file count and digest of each complete series separately.

Run as ``python .github/scripts/fetch_idc_series.py --out DIR UUID ...``.
Only the standard library is used, so that it runs before the project's
environment is installed.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import http.client
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Sequence

BUCKET = "https://idc-open-data.s3.amazonaws.com/"
_NAMESPACE = "{http://s3.amazonaws.com/doc/2006-03-01/}"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_ATTEMPTS = 5
_WORKERS = 16
# S3 ListObjectsV2 returns at most 1000 keys; allow room for metadata/XML.
_MAX_LISTING_BYTES = 8 << 20


def _get(url: str, timeout: float = 120.0, *, max_bytes: int | None = None) -> bytes:
    """The body of a GET, optionally capped for untrusted XML listings."""
    for attempt in range(_ATTEMPTS):
        try:
            # Only the fixed https bucket URL is ever opened.
            with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310
                if max_bytes is None:
                    return response.read()
                data = response.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError("IDC object listing exceeds the size limit")
                # A bounded read can stop before the declared length, even
                # when the body so far contains a complete XML document.
                if isinstance(response, http.client.HTTPResponse) and response.length:
                    raise OSError("Incomplete IDC object listing")
                return data
        except (OSError, http.client.IncompleteRead):
            if attempt == _ATTEMPTS - 1:
                raise
            time.sleep(2 ** (attempt + 1))
    raise AssertionError("unreachable")


def _download_to_file(url: str, destination: pathlib.Path, timeout: float = 120.0):
    """Stream an object using bounded memory, retrying from the beginning.

    Only a failed transfer is retried. An error from the destination, such as
    a full disk, stops at once with its error number and without the path.
    """
    for attempt in range(_ATTEMPTS):
        created = False
        receiving = True
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310
                receiving = False
                interruption = None
                with destination.open("xb") as target:
                    created = True
                    while True:
                        try:
                            chunk = response.read(1 << 20)
                        except (OSError, http.client.HTTPException) as error:
                            # Close the file first. If that fails too, the
                            # destination's error is the one to report.
                            interruption = error
                            break
                        if not chunk:
                            break
                        target.write(chunk)
                receiving = True
                if interruption is not None:
                    raise interruption
                # Sized reads can reach EOF with a positive Content-Length
                # balance, even though the last read returned no bytes.
                if isinstance(response, http.client.HTTPResponse) and response.length:
                    raise OSError("Incomplete IDC object")
            return
        except (OSError, http.client.HTTPException) as error:
            if created:
                try:
                    destination.unlink(missing_ok=True)
                except OSError:
                    raise OSError("Cannot remove incomplete IDC object") from None
            if not receiving and isinstance(error, OSError):
                raise OSError(error.errno, "Cannot write IDC object") from None
            if attempt == _ATTEMPTS - 1:
                raise OSError("IDC object download failed") from None
            time.sleep(2 ** (attempt + 1))


def keys(uuid: str) -> list[str]:
    """Every object key under a series' folder, page by page."""
    found: list[str] = []
    token = None
    seen_tokens: set[str] = set()
    while True:
        query = {"list-type": "2", "prefix": f"{uuid}/"}
        if token:
            query["continuation-token"] = token
        root = ET.fromstring(
            _get(
                BUCKET + "?" + urllib.parse.urlencode(query),
                max_bytes=_MAX_LISTING_BYTES,
            )
        )
        found += [key.text or "" for key in root.iter(f"{_NAMESPACE}Key") if key.text]
        truncated = root.findtext(f"{_NAMESPACE}IsTruncated") == "true"
        token = root.findtext(f"{_NAMESPACE}NextContinuationToken")
        if not truncated:
            return found
        if not token:
            raise ValueError("Truncated IDC S3 listing has no continuation token")
        if token in seen_tokens:
            raise ValueError("IDC S3 listing repeated a continuation token")
        seen_tokens.add(token)


def _safe_filename(name: str) -> bool:
    """Allow a single ordinary filename, including when run on Windows."""
    if not name or name.startswith(".") or name.endswith((" ", ".")):
        return False
    # Keep a component within 255 bytes on UTF-8 filesystems. This also
    # limits its length to at most 255 UTF-16 code units on Windows.
    if len(name.encode("utf-8")) > 255:
        return False
    if any(c in '<>:"/\\|?*' or ord(c) < 32 or ord(c) == 127 for c in name):
        return False

    # Windows checks the part before the first dot, ignoring trailing spaces.
    stem = name.partition(".")[0].rstrip(" ").upper()
    return not re.fullmatch(
        r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", stem
    )


def fetch(uuid: str, out: pathlib.Path) -> int:
    """Download one series into ``out / uuid``, and return its file count."""
    if not _UUID.fullmatch(uuid):
        raise SystemExit("Not a series UUID.")
    folder = out / uuid
    if folder.exists() or folder.is_symlink():
        raise FileExistsError("The series destination already exists.")
    names = keys(uuid)
    if not names:
        raise SystemExit("The bucket holds nothing for this series.")

    # S3 keys are hierarchical; flattening them to basename can silently
    # overwrite another DICOM object. Check the *whole listing* before any
    # download starts, including case-insensitive collisions on Windows.
    seen: set[str] = set()
    for key in names:
        name = key.rsplit("/", 1)[-1]
        if not key.startswith(f"{uuid}/") or not _safe_filename(name):
            raise SystemExit("Unexpected object name in series.")
        folded = name.casefold()
        if folded in seen:
            raise SystemExit("Colliding object names in series.")
        seen.add(folded)

    # A refused listing leaves nothing to clean up. Still require a new
    # directory if another process created the destination during the listing.
    folder.mkdir(parents=True, exist_ok=False)

    def download(key: str) -> None:
        name = key.rsplit("/", 1)[-1]
        _download_to_file(BUCKET + urllib.parse.quote(key), folder / name)

    with concurrent.futures.ThreadPoolExecutor(_WORKERS) as pool:
        list(pool.map(download, names))
    return len(names)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="A directory for the series.")
    parser.add_argument("series", nargs="+", help="Each series' crdc_series_uuid.")
    arguments = parser.parse_args(argv)
    out = pathlib.Path(arguments.out)
    for uuid in arguments.series:
        print(f"{uuid}: {fetch(uuid, out)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
