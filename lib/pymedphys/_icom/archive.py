# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Read archived iCOM records with bounded output, input, and decoder memory."""

import lzma
import os
from typing import BinaryIO

# Per-record output budget and resource limits for the compressed decoder.
MAX_DECOMPRESSED_ICOM_BYTES = 256 * 1024 * 1024
MAX_COMPRESSED_ICOM_BYTES = 128 * 1024 * 1024
MAX_LZMA_DECODER_MEMORY = 128 * 1024 * 1024
ICOM_INPUT_CHUNK_BYTES = 64 * 1024


class IcomArchiveError(ValueError):
    """The viewer cannot read the whole archive within the resource limits."""


def read_icom_archive(
    path: os.PathLike[str] | str, *, limit: int = MAX_DECOMPRESSED_ICOM_BYTES
) -> bytes:
    """Read a complete iCOM archive within the viewer's input and output limits.

    Parameters
    ----------
    path
        A compressed recording. XZ streams may be concatenated.
    limit
        Maximum decoded bytes to retain, including all streams. Pass the
        remaining selection allowance when loading several recordings.

    Returns
    -------
    bytes
        The samples from all streams in file order, without XZ padding.

    Raises
    ------
    ValueError
        If the limit is negative or is not an integer.
    IcomArchiveError
        If the file cannot be read, the archive is invalid or incomplete,
        or a compressed, decompressed, or decoder memory limit is exceeded.
        The limits exclude memory used by later delivery processing.
    """
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        raise ValueError("iCOM decompression limit must be non-negative")

    try:
        with open(path, "rb") as source:
            return _decode_archive(source, limit)
    except lzma.LZMAError:
        raise IcomArchiveError("Unsafe or invalid iCOM archive") from None
    except PermissionError:
        raise IcomArchiveError("No permission to read iCOM archive") from None
    except OSError:
        raise IcomArchiveError("Cannot read iCOM archive") from None


def _decode_archive(source: BinaryIO, limit: int) -> bytes:
    output = bytearray()
    remaining = MAX_COMPRESSED_ICOM_BYTES
    pending = b""
    decoder = None
    seen_stream = False
    padding = 0
    while True:
        if pending:
            # The previous read already counts these bytes.
            chunk, pending = pending, b""
        elif decoder is not None and not decoder.needs_input:
            chunk = b""
        else:
            chunk = source.read(min(ICOM_INPUT_CHUNK_BYTES, remaining + 1))
            remaining -= len(chunk)
            if remaining < 0:
                raise IcomArchiveError("iCOM archive exceeds the compressed size limit")
            if not chunk:
                if not seen_stream or decoder is not None:
                    raise IcomArchiveError("Empty or incomplete iCOM archive")
                if padding % 4:
                    raise IcomArchiveError("Invalid iCOM archive padding")
                return bytes(output)

        if decoder is None:
            if seen_stream:
                # XZ stream padding is a multiple of four zero bytes.
                # It may cross input chunks and follow the final stream.
                stripped = chunk.lstrip(b"\x00")
                padding += len(chunk) - len(stripped)
                if not stripped:
                    continue
                if padding % 4:
                    raise IcomArchiveError("Invalid iCOM archive padding")
                padding = 0
                chunk = stripped
            decoder = lzma.LZMADecompressor(
                format=lzma.FORMAT_AUTO, memlimit=MAX_LZMA_DECODER_MEMORY
            )

        output.extend(
            decoder.decompress(
                chunk, max_length=min(ICOM_INPUT_CHUNK_BYTES, limit - len(output) + 1)
            )
        )
        if len(output) > limit:
            raise IcomArchiveError("iCOM archive exceeds the decompressed size limit")
        if decoder.eof:
            seen_stream = True
            pending = decoder.unused_data
            decoder = None
