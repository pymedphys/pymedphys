# Copyright (C) 2027 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Keep object identifiers out of what the transfer commands report.

``pymedphys dicom send`` and ``pymedphys dicom listen`` own their process, so
unlike the library classes they can change its logging. pynetdicom decodes
messages and runs handlers in threads of its own, which the thread-scoped
redaction in :mod:`pymedphys._dicom.deidentify.diagnostics` does not reach.
"""

from __future__ import annotations

import contextlib
import logging
import sys
import threading
import warnings
from collections.abc import Iterator

from pymedphys._dicom.deidentify.diagnostics import WARNING_SUMMARY, safe_summary

_PYNETDICOM_SUMMARY = (
    "pynetdicom reported a problem. Details are not shown because they can "
    "contain DICOM values."
)
# What an operator needs to fix a connection. None of these holds anything
# read from an object.
_CONNECTION_PROBLEMS = (
    "ACSE timeout reached while waiting for response to association request",
    "Aborting Association",
    "Association Aborted",
    "Association Rejected",
    "Association request failed: unable to connect to remote",
    "Connection closed while waiting for DIMSE message",
    "DIMSE timeout reached while waiting for message response",
    "Network timeout reached",
    "No accepted presentation contexts",
)
_CONNECTION_PROBLEM_PREFIXES = ("Reason: ", "Result: ", "TCP Initialisation Error: ")
# These two describe an association: AE titles, addresses, and contexts. A
# peer can also send a user name and a password, which they print.
_ASSOCIATION_LOGGERS = ("pynetdicom._handlers", "pynetdicom.acse")
_CREDENTIALS = ("Username:", "Password:")


def _belongs_to(record: logging.LogRecord, package: str) -> bool:
    return record.name == package or record.name.startswith(f"{package}.")


def _without_identifiers(record: logging.LogRecord) -> bool:
    """Summarise or drop a record that could hold an object's values."""
    try:
        message = record.getMessage()
    # A record whose arguments don't fit its message can't be formatted, and
    # the error would quote them.
    except Exception:  # pylint: disable = broad-exception-caught
        message = ""

    if _belongs_to(record, "pydicom"):
        default = None
    elif _belongs_to(record, "pynetdicom"):
        if record.levelno < logging.WARNING:
            return (
                record.name in _ASSOCIATION_LOGGERS
                and bool(message)
                and not any(credential in message for credential in _CREDENTIALS)
            )
        default = _PYNETDICOM_SUMMARY
    else:
        return True

    if default is None:
        message = safe_summary(message)
    elif message not in _CONNECTION_PROBLEMS and not message.startswith(
        _CONNECTION_PROBLEM_PREFIXES
    ):
        message = default

    record.msg = message
    record.args = ()
    record.exc_info = None
    record.exc_text = None
    record.stack_info = None
    return True


def _show_warning_summary(
    message, category, filename, lineno, file=None, line=None
) -> None:
    """Replace ``warnings.showwarning``, which has this signature."""
    del filename, lineno, line
    summary = safe_summary(str(message), WARNING_SUMMARY)
    print(f"{category.__name__}: {summary}", file=file or sys.stderr)


def _show_thread_error(args) -> None:
    """Replace ``threading.excepthook``, which prints the whole traceback."""
    if args.exc_type is not SystemExit:
        print(
            f"Error in a background thread: {args.exc_type.__name__}. Details are "
            "not shown because they can contain DICOM values.",
            file=sys.stderr,
        )


@contextlib.contextmanager
def transfer_command_diagnostics() -> Iterator[None]:
    """Keep an object's values out of a command's logs, warnings, and errors.

    It applies to every thread, so it is for commands and not for library
    code. Records from pydicom and pynetdicom are filtered at the root
    logger's handlers. Connection problems are kept as they are; other
    problems are reported without their details. Below ``WARNING``, only
    pynetdicom's description of each association is kept, without any user
    name or password. The error that ends the command isn't changed here.
    """
    handlers = list(logging.getLogger().handlers)
    show = warnings.showwarning
    thread_hook = threading.excepthook
    for handler in handlers:
        handler.addFilter(_without_identifiers)
    warnings.showwarning = _show_warning_summary
    threading.excepthook = _show_thread_error
    try:
        yield
    finally:
        warnings.showwarning = show
        threading.excepthook = thread_hook
        for handler in handlers:
            handler.removeFilter(_without_identifiers)
