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
It omits exception messages, source lines, and local values. The caller
sends standard error, where libraries log, to a private file. A non-integer
SystemExit message is withheld because a dependency can include sensitive
details in a refusal.

A library can also log to standard output, so ``--private-stdout`` sends
the module's standard output, and that of any process it starts, to a
private file too, while this script's own report of a refusal or a crash
still goes to the original standard output.

The wrapper keeps the module's numeric exit status. It returns 1 for a
refusal with a message and 2 for a crash during import or execution.
"""

from __future__ import annotations

import importlib
import os
import sys
import traceback
from collections.abc import Callable, Sequence
from pathlib import PurePath
from typing import TextIO

CRASHED = 2
_ROOTS = ("site-packages", "lib")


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
    if filename.startswith("<") and filename.endswith(">"):
        return filename
    parts = PurePath(filename).parts
    for root in _ROOTS:
        if root in parts:
            index = len(parts) - 1 - parts[::-1].index(root)
            rest = parts[index + 1 :]
            if rest and rest[0].startswith("python"):
                rest = rest[1:]  # the standard library
            if rest:
                return "/".join(rest)
    return "<elsewhere>"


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
        lines.append(f"{kind.__module__}.{kind.__qualname__} was raised at:")
        for frame in traceback.extract_tb(current.__traceback__):
            lines.append(
                f"  {code_location(frame.filename)}:{frame.lineno} in {frame.name}"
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
        status = main(arguments)
    except SystemExit as error:
        # A dependency can raise SystemExit with patient text or a file path.
        # Treat it as untrusted just like every other exception message.
        if error.code is not None and not isinstance(error.code, int):
            print(
                "Command refused; message withheld.",
                file=report or sys.stdout,
                flush=True,
            )
            return 1
        return 0 if error.code is None else int(error.code)
    except BaseException as error:  # pylint: disable = broad-exception-caught
        try:
            lines = describe(error)
        except BaseException:  # pylint: disable = broad-exception-caught
            # A metaclass or property on the exception can raise private text.
            lines = ["Command crashed; details withheld."]
        print("\n".join(lines), file=report or sys.stdout, flush=True)
        return CRASHED
    return 0 if status is None else int(status)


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
