"""Run a module's ``main`` and report a crash without its message.

Usage: ``python .github/scripts/run_redacted.py [--private-stdout <file>]
<module> [arguments...]``.

The MIDI-B benchmark workflow runs the de-identification tools over data
whose synthetic identifiers the project treats as real, and the logs of a
public repository's workflows are public. Those tools refuse with messages
that quote no value, but an unexpected exception's message, or a frame's
local variables, could quote one. This wrapper handles exceptions during
import and in ``<module>.main(arguments)``. It reports exception types and
code locations along the exception chain, stopping at a repeated exception.
It omits exception messages, source lines, and local values, and replaces a
type, function, or file name that doesn't look like a name in Python code. A
non-integer SystemExit message is withheld because a dependency can include
sensitive details in a refusal.

Standard error isn't redacted. Libraries log there, and so does Python for
warnings and for errors in threads and at exit, so the caller should send it
to a private file.

A library can also log to standard output, so ``--private-stdout`` sends
the module's standard output, and that of any process it starts, to a
private file too, while this script's own report of a refusal or a crash
still goes to the original standard output.

The wrapper keeps an exit status from 0 to 255. It returns 1 for a refusal
with a message, and 2 for a crash during import or execution or for any other
status.
"""

from __future__ import annotations

import importlib
import operator
import os
import re
import signal
import sys
import threading
import traceback
from collections.abc import Callable, Sequence
from pathlib import PurePath
from typing import TextIO

CRASHED = 2
_ROOTS = ("site-packages", "lib")
_NAME = re.compile(r"[A-Za-z_<][A-Za-z0-9_.<>]{0,199}")
_SYNTHETIC_FILE = re.compile(r"<(?:string|stdin|frozen [A-Za-z0-9_.]{1,100})>")
_SOURCE_FILE = re.compile(r"[A-Za-z0-9_./+-]{1,300}\.pyx?")


def code_location(filename: str) -> str:
    """The part of a source path that names code, not where it is installed.

    >>> code_location("/opt/venv/lib/python3.14/site-packages/pydicom/dataset.py")
    'pydicom/dataset.py'
    >>> code_location("/work/pymedphys/lib/pymedphys/_dicom/deidentify/run.py")
    'pymedphys/_dicom/deidentify/run.py'
    >>> code_location("/usr/lib/python3.14/concurrent/futures/_base.py")
    'concurrent/futures/_base.py'
    >>> code_location("<frozen runpy>")
    '<frozen runpy>'
    >>> code_location("/data/somewhere/else.py")
    '<elsewhere>'
    """
    if _SYNTHETIC_FILE.fullmatch(filename):
        return filename
    parts = PurePath(filename).parts
    for root in _ROOTS:
        if root in parts:
            index = len(parts) - 1 - parts[::-1].index(root)
            rest = parts[index + 1 :]
            if rest and rest[0].startswith("python"):
                rest = rest[1:]  # the standard library
            location = "/".join(rest)
            if _SOURCE_FILE.fullmatch(location):
                return location
    return "<elsewhere>"


def code_name(name: object) -> str:
    """A name from Python code, or a fixed notice for any other text.

    >>> code_name("run.<locals>.<lambda>")
    'run.<locals>.<lambda>'
    >>> code_name("two words")
    '<name withheld>'
    """
    match = _NAME.fullmatch(name) if isinstance(name, str) else None
    # The text that matched, as a subclass of str can print something else.
    return match.group() if match else "<name withheld>"


def exit_status(value: object) -> int:
    """The exit status for what ``main`` returned or passed to SystemExit.

    The operating system keeps only part of a status outside 0 to 255, which
    could turn a failure into a success.
    """
    if value is None:
        return 0
    status = operator.index(value)  # type: ignore[arg-type]
    return status if 0 <= status <= 255 else CRASHED


def describe(error: BaseException) -> list[str]:
    """Lines naming the exception's type and each frame's code location."""
    lines: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None:
        if id(current) in seen:
            lines.append("<exception chain cycle>")
            break
        seen.add(id(current))
        kind = type(current)
        lines.append(
            f"{code_name(kind.__module__)}.{code_name(kind.__qualname__)}"
            " was raised at:"
        )
        for frame in traceback.extract_tb(current.__traceback__):
            lines.append(
                f"  {code_location(frame.filename)}:{frame.lineno}"
                f" in {code_name(frame.name)}"
            )
        # An exception can implement its own truth test, which may raise.
        if current.__cause__ is not None:
            current = current.__cause__
        elif current.__suppress_context__:
            current = None
        else:
            current = current.__context__
        if current is not None:
            lines.append("while handling:")

    return lines


def run(
    main: Callable[[Sequence[str]], int | None],
    arguments: Sequence[str],
    report: TextIO | None = None,
) -> int:
    """Call ``main(arguments)`` and return its exit status, redacting a crash.

    A refusal or a crash is reported to ``report``, by default standard
    output.
    """
    try:
        try:
            return exit_status(main(arguments))
        except SystemExit as error:
            # A dependency can raise SystemExit with patient text or a file path.
            # Treat it as untrusted just like every other exception message.
            if error.code is None or isinstance(error.code, int):
                return exit_status(error.code)
        _report(["Command refused; message withheld."], report)
        return 1
    except BaseException as error:  # pylint: disable = broad-exception-caught
        _ignore_interrupts()
        try:
            lines = describe(error)
        except BaseException:  # pylint: disable = broad-exception-caught
            # A metaclass or property on the exception can raise private text.
            lines = ["Command crashed; details withheld."]
        _report(lines, report)
        return CRASHED


def _ignore_interrupts() -> None:
    """Keep a second interrupt from ending the report of the first exception.

    Python would print both, with their messages.
    """
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, signal.SIG_IGN)


def _report(lines: Sequence[str], report: TextIO | None) -> None:
    """Print ``lines``, or nothing if the stream can't be written.

    An error raised here would carry the withheld exception as its context,
    and Python would print both.
    """
    try:
        print("\n".join(lines), file=report or sys.stdout, flush=True)
    except BaseException:  # pylint: disable = broad-exception-caught
        pass


def private_stdout(path: str) -> TextIO:
    """Send standard output to ``path``, and return the original's stream.

    The file descriptor is redirected, so processes started later write
    there too.
    """
    sys.stdout.flush()
    # Benchmark output can contain clinical identifiers. Create its private
    # file with owner-only permissions, even if the process umask is permissive.
    # Refuse an existing symlink where the platform supports O_NOFOLLOW.
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "w", encoding="utf-8") as private:
        if os.name != "nt":
            os.fchmod(private.fileno(), 0o600)
        original = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
        try:
            os.dup2(private.fileno(), sys.stdout.fileno())
        except OSError:
            original.close()
            raise
    return original


def _main(argv: Sequence[str]) -> int:
    report = None
    if argv[:1] == ["--private-stdout"] and len(argv) >= 2:
        try:
            report = private_stdout(argv[1])
        except OSError:
            print("Could not open private benchmark output.", file=sys.stderr)
            return CRASHED
        argv = argv[2:]
    if not argv:
        raise SystemExit(
            "usage: run_redacted.py [--private-stdout <file>] <module> [arguments...]"
        )

    def module_main(arguments: Sequence[str]) -> int | None:
        # Module initialisation can fail with the same private values as main.
        return importlib.import_module(argv[0]).main(arguments)

    return run(module_main, argv[1:], report)


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
