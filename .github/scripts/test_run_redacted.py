"""Tests of run_redacted.py."""

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from run_redacted import CRASHED, _main, code_location, run

SYNTHETIC_TEXT = "SYNTHETIC-PATIENT-NAME"


def _quiet(main, arguments=()):
    output = StringIO()
    with redirect_stdout(output):
        status = run(main, list(arguments))
    return status, output.getvalue()


class RunRedactedTests(unittest.TestCase):
    def test_refusal_at_import_uses_the_same_fixed_diagnostic(self):
        output = StringIO()
        with (
            mock.patch(
                "importlib.import_module", side_effect=SystemExit(SYNTHETIC_TEXT)
            ),
            redirect_stdout(output),
        ):
            self.assertEqual(_main(["synthetic"]), 1)
        self.assertEqual(output.getvalue(), "Command refused; message withheld.\n")

    def test_exception_type_that_cannot_be_named_discloses_nothing(self):
        class Hostile(type):
            def __getattribute__(cls, name):
                if name == "__qualname__":
                    raise ValueError(SYNTHETIC_TEXT)
                return super().__getattribute__(name)

        class SyntheticError(Exception, metaclass=Hostile):
            pass

        def main(_arguments):
            raise SyntheticError(SYNTHETIC_TEXT)

        self.assertEqual(
            _quiet(main), (CRASHED, "Command crashed; details withheld.\n")
        )

    def test_returns_the_status_of_main(self):
        self.assertEqual(_quiet(lambda arguments: 0), (0, ""))
        self.assertEqual(_quiet(lambda arguments: None), (0, ""))
        self.assertEqual(_quiet(lambda arguments: 3), (3, ""))

    def test_passes_the_arguments(self):
        seen = []
        _quiet(seen.extend, ["--a", "b"])
        self.assertEqual(seen, ["--a", "b"])

    def test_refusal_cannot_disclose_patient_data(self):
        def main(arguments):
            raise SystemExit(arguments[0])

        for message in (
            f"Cannot open /private/{SYNTHETIC_TEXT}/plan.dcm",
            SYNTHETIC_TEXT.encode(),
        ):
            with self.subTest(kind=type(message)):
                self.assertEqual(
                    _quiet(main, [message]), (1, "Command refused; message withheld.\n")
                )

    def test_keeps_a_numeric_exit(self):
        def main(arguments):
            raise SystemExit(*arguments)

        self.assertEqual(_quiet(main, [4]), (4, ""))
        self.assertEqual(_quiet(main), (0, ""))

    def test_a_crash_names_its_type_and_frames_but_no_message(self):
        def inner():
            try:
                raise KeyError(SYNTHETIC_TEXT)
            except KeyError as error:
                raise ValueError(f"/data/{SYNTHETIC_TEXT}/1.dcm") from error

        def main(arguments):
            inner()

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SYNTHETIC_TEXT, output)
        self.assertNotIn("/data", output)
        self.assertIn("builtins.ValueError was raised at:", output)
        self.assertIn("while handling:", output)
        self.assertIn("builtins.KeyError was raised at:", output)
        self.assertIn(" in inner", output)

    def test_implicit_exception_context_is_redacted(self):
        def main(arguments):
            try:
                raise KeyError(SYNTHETIC_TEXT)
            except KeyError:
                raise ValueError(SYNTHETIC_TEXT)  # noqa: B904

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SYNTHETIC_TEXT, output)
        self.assertIn("builtins.ValueError was raised at:", output)
        self.assertIn("while handling:", output)
        self.assertIn("builtins.KeyError was raised at:", output)

    def test_suppressed_exception_context_is_not_reported(self):
        def main(arguments):
            try:
                raise KeyError(SYNTHETIC_TEXT)
            except KeyError:
                raise ValueError(SYNTHETIC_TEXT) from None

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SYNTHETIC_TEXT, output)
        self.assertIn("builtins.ValueError was raised at:", output)
        self.assertNotIn("builtins.KeyError was raised at:", output)
        self.assertNotIn("while handling:", output)

    def test_an_explicit_cause_is_never_asked_for_its_truth_value(self):
        class Cause(Exception):
            def __bool__(self):
                raise RuntimeError(SYNTHETIC_TEXT)

        def main(arguments):
            raise ValueError(SYNTHETIC_TEXT) from Cause(SYNTHETIC_TEXT)

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SYNTHETIC_TEXT, output)
        self.assertIn("builtins.ValueError was raised at:", output)
        self.assertIn("Cause was raised at:", output)

    def test_cyclic_and_deep_exception_chains_do_not_escape_redaction(self):
        cyclic = ValueError(SYNTHETIC_TEXT)
        cyclic.__cause__ = cyclic
        deep = ValueError(SYNTHETIC_TEXT)
        for _ in range(1500):
            outer = RuntimeError(SYNTHETIC_TEXT)
            outer.__cause__ = deep
            deep = outer
        for error in (cyclic, deep):
            with self.subTest(cyclic=error is cyclic):

                def main(arguments):
                    raise error

                status, output = _quiet(main)
                self.assertEqual(status, CRASHED)
                self.assertNotIn(SYNTHETIC_TEXT, output)
                self.assertIn("builtins.ValueError was raised at:", output)
                if error is cyclic:
                    self.assertIn("<exception chain cycle>", output)

    def test_module_import_failures_are_redacted(self):
        script = Path(__file__).with_name("run_redacted.py")
        cases = (
            (
                f"raise RuntimeError({SYNTHETIC_TEXT!r})",
                CRASHED,
                "builtins.RuntimeError",
            ),
            (f"raise SystemExit({SYNTHETIC_TEXT!r})", 1, "Command refused"),
            ("raise SystemExit(4)", 4, ""),
        )
        for source, status, public in cases:
            with (
                self.subTest(status=status),
                tempfile.TemporaryDirectory() as directory,
            ):
                Path(directory, "leaky_import.py").write_text(
                    source + "\n", encoding="utf-8"
                )
                completed = subprocess.run(
                    [sys.executable, script, "leaky_import"],
                    capture_output=True,
                    text=True,
                    cwd=directory,
                    env={**os.environ, "PYTHONPATH": directory},
                    check=False,
                )
                self.assertEqual(completed.returncode, status)
                self.assertNotIn(SYNTHETIC_TEXT, completed.stdout + completed.stderr)
                if public:
                    self.assertIn(public, completed.stdout)
                else:
                    self.assertEqual(completed.stdout, "")

    def test_a_private_stdout_keeps_the_modules_output_and_not_the_report(self):
        script = Path(__file__).with_name("run_redacted.py")
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "leaky.py").write_text(
                textwrap.dedent(
                    f"""
                    import subprocess, sys

                    def main(arguments):
                        print("{SYNTHETIC_TEXT}")
                        subprocess.run(
                            [sys.executable, "-c", "print('{SYNTHETIC_TEXT} child')"],
                            check=True,
                        )
                        raise ValueError("{SYNTHETIC_TEXT}")
                    """
                ),
                encoding="utf-8",
            )
            private = Path(directory, "stdout.log")
            completed = subprocess.run(
                [sys.executable, script, "--private-stdout", private, "leaky"],
                capture_output=True,
                text=True,
                cwd=directory,
                env={**os.environ, "PYTHONPATH": directory},
                check=False,
            )
            kept = private.read_text(encoding="utf-8")

        self.assertEqual(completed.returncode, CRASHED)
        self.assertNotIn(SYNTHETIC_TEXT, completed.stdout)
        self.assertIn("builtins.ValueError was raised at:", completed.stdout)
        # Each process buffers its own output, so either line may come first.
        self.assertCountEqual(
            kept.splitlines(), [SYNTHETIC_TEXT, f"{SYNTHETIC_TEXT} child"]
        )

    @unittest.skipUnless(os.name == "posix", "POSIX file permissions")
    def test_private_stdout_file_is_owner_only_even_when_reused(self):
        script = Path(__file__).with_name("run_redacted.py")
        with tempfile.TemporaryDirectory() as directory:
            module = Path(directory, "brief.py")
            module.write_text(
                f"def main(arguments):\n    print('{SYNTHETIC_TEXT}')\n"
                "    raise SystemExit('private-refusal')\n",
                encoding="utf-8",
            )
            private = Path(directory, "stdout.log")
            for preexisting in (False, True):
                if preexisting:
                    private.chmod(0o644)
                result = subprocess.run(
                    [sys.executable, script, "--private-stdout", private, "brief"],
                    capture_output=True,
                    cwd=directory,
                    env={**os.environ, "PYTHONPATH": directory},
                    check=False,
                )
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b"Command refused; message withheld.\n")
                self.assertEqual(private.stat().st_mode & 0o777, 0o600)
                self.assertEqual(
                    private.read_text(encoding="utf-8"), SYNTHETIC_TEXT + "\n"
                )

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "requires O_NOFOLLOW")
    def test_refuses_a_link_before_running_the_module(self):
        script = Path(__file__).with_name("run_redacted.py")
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "target")
            target.write_bytes(b"unchanged")
            link = Path(directory, SYNTHETIC_TEXT)
            link.symlink_to(target)
            result = subprocess.run(
                [sys.executable, script, "--private-stdout", link, "unavailable"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, CRASHED)
            self.assertEqual(result.stdout, "")
            self.assertEqual(
                result.stderr, "Could not open private benchmark output.\n"
            )
            self.assertEqual(target.read_bytes(), b"unchanged")

    def test_code_locations_drop_installation_paths(self):
        self.assertEqual(
            code_location("/v/lib/python3.14/site-packages/pydicom/x.py"),
            "pydicom/x.py",
        )
        self.assertEqual(
            code_location("/w/pymedphys/lib/pymedphys/_dicom/run.py"),
            "pymedphys/_dicom/run.py",
        )
        self.assertEqual(code_location(f"/data/{SYNTHETIC_TEXT}/a.py"), "<elsewhere>")


if __name__ == "__main__":
    unittest.main()
