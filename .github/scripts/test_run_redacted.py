"""Tests of run_redacted.py."""

import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from run_redacted import CRASHED, _main, code_location, code_name, describe, run

SECRET = "SYNTHETIC-PATIENT-NAME"


def _quiet(main, arguments=()):
    output = StringIO()
    with redirect_stdout(output):
        status = run(main, list(arguments))
    return status, output.getvalue()


class RunRedactedTests(unittest.TestCase):
    def test_refusal_at_import_uses_the_same_fixed_diagnostic(self):
        output = StringIO()
        with (
            mock.patch("importlib.import_module", side_effect=SystemExit(SECRET)),
            redirect_stdout(output),
        ):
            self.assertEqual(_main(["synthetic"]), 1)
        self.assertEqual(output.getvalue(), "Command refused; message withheld.\n")

    def test_exception_type_that_cannot_be_named_discloses_nothing(self):
        class Hostile(type):
            def __getattribute__(cls, name):
                if name == "__qualname__":
                    raise ValueError(SECRET)
                return super().__getattribute__(name)

        class SyntheticError(Exception, metaclass=Hostile):
            pass

        def main(_arguments):
            raise SyntheticError(SECRET)

        self.assertEqual(
            _quiet(main), (CRASHED, "Command crashed; details withheld.\n")
        )

    def test_a_name_that_prints_something_else_is_shown_as_it_matched(self):
        class Name(str):
            def __str__(self):
                return SECRET

        self.assertEqual(code_name(Name("module")), "module")

    # On Windows, os.kill ends the process instead of raising the signal.
    @unittest.skipIf(os.name == "nt", "needs POSIX signals")
    def test_a_second_interrupt_does_not_end_the_report(self):
        def main(_arguments):
            raise ValueError(SECRET)

        def interrupted(error):
            os.kill(os.getpid(), signal.SIGINT)
            return describe(error)

        original = signal.getsignal(signal.SIGINT)
        try:
            with mock.patch("run_redacted.describe", interrupted):
                status, output = _quiet(main)
        finally:
            signal.signal(signal.SIGINT, original)
        self.assertEqual(status, CRASHED)
        self.assertIn("ValueError was raised at:", output)

    def test_returns_the_status_of_main(self):
        self.assertEqual(_quiet(lambda arguments: 0), (0, ""))
        self.assertEqual(_quiet(lambda arguments: None), (0, ""))
        self.assertEqual(_quiet(lambda arguments: 3), (3, ""))
        # An operating system keeps the low byte alone, so 256 would read as 0.
        self.assertEqual(_quiet(lambda arguments: 256), (CRASHED, ""))
        self.assertEqual(_quiet(lambda arguments: sys.exit(512)), (CRASHED, ""))

    def test_a_status_that_is_not_an_integer_is_a_redacted_crash(self):
        status, output = _quiet(lambda arguments: SECRET)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SECRET, output)
        self.assertIn("builtins.TypeError was raised at:", output)

    def test_names_that_are_not_python_names_are_withheld(self):
        text = f"{SECRET}\n::notice::injected"
        odd_type = type(text, (Exception,), {"__module__": text})

        def main(_arguments):
            namespace = {"error": odd_type(SECRET)}
            exec(compile("raise error", f"<{SECRET}>", "exec"), namespace)

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SECRET, output)
        self.assertNotIn("::notice::", output)
        self.assertIn("<name withheld>.<name withheld> was raised at:", output)
        self.assertIn("<elsewhere>:1 in <module>", output)

    @unittest.skipUnless(os.path.exists("/dev/full"), "requires /dev/full")
    def test_a_report_that_cannot_be_printed_discloses_nothing(self):
        script = Path(__file__).with_name("run_redacted.py")
        cases = (("ValueError", CRASHED), ("SystemExit", 1))
        for kind, status in cases:
            with (
                self.subTest(kind=kind),
                tempfile.TemporaryDirectory() as directory,
                open("/dev/full", "w", encoding="utf-8") as full,
            ):
                Path(directory, "leaky.py").write_text(
                    f"def main(arguments):\n    raise {kind}({SECRET!r})\n",
                    encoding="utf-8",
                )
                completed = subprocess.run(
                    [sys.executable, script, "leaky"],
                    stdout=full,
                    stderr=subprocess.PIPE,
                    text=True,
                    cwd=directory,
                    env={**os.environ, "PYTHONPATH": directory},
                    check=False,
                )
                self.assertNotIn(SECRET, completed.stderr)
                self.assertNotIn("Traceback", completed.stderr)
                # Python returns 120 if it can't flush standard output at exit.
                self.assertIn(completed.returncode, (status, 120))

    def test_passes_the_arguments(self):
        seen = []
        _quiet(seen.extend, ["--a", "b"])
        self.assertEqual(seen, ["--a", "b"])

    def test_refusal_cannot_disclose_patient_data(self):
        def main(arguments):
            raise SystemExit(arguments[0])

        for message in (
            f"Cannot open /private/{SECRET}/plan.dcm",
            SECRET.encode(),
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
                raise KeyError(SECRET)
            except KeyError as error:
                raise ValueError(f"/data/{SECRET}/1.dcm") from error

        def main(arguments):
            inner()

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SECRET, output)
        self.assertNotIn("/data", output)
        self.assertIn("builtins.ValueError was raised at:", output)
        self.assertIn("while handling:", output)
        self.assertIn("builtins.KeyError was raised at:", output)
        self.assertIn(" in inner", output)

    def test_implicit_exception_context_is_redacted(self):
        def main(arguments):
            try:
                raise KeyError(SECRET)
            except KeyError:
                raise ValueError(SECRET)  # noqa: B904

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SECRET, output)
        self.assertIn("builtins.ValueError was raised at:", output)
        self.assertIn("while handling:", output)
        self.assertIn("builtins.KeyError was raised at:", output)

    def test_suppressed_exception_context_is_not_reported(self):
        def main(arguments):
            try:
                raise KeyError(SECRET)
            except KeyError:
                raise ValueError(SECRET) from None

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SECRET, output)
        self.assertIn("builtins.ValueError was raised at:", output)
        self.assertNotIn("builtins.KeyError was raised at:", output)
        self.assertNotIn("while handling:", output)

    def test_an_explicit_cause_is_never_asked_for_its_truth_value(self):
        class Cause(Exception):
            def __bool__(self):
                raise RuntimeError(SECRET)

        def main(arguments):
            raise ValueError(SECRET) from Cause(SECRET)

        status, output = _quiet(main)
        self.assertEqual(status, CRASHED)
        self.assertNotIn(SECRET, output)
        self.assertIn("builtins.ValueError was raised at:", output)
        self.assertIn("Cause was raised at:", output)

    def test_cyclic_and_deep_exception_chains_do_not_escape_redaction(self):
        cyclic = ValueError(SECRET)
        cyclic.__cause__ = cyclic
        deep = ValueError(SECRET)
        for _ in range(1500):
            outer = RuntimeError(SECRET)
            outer.__cause__ = deep
            deep = outer
        for error in (cyclic, deep):
            with self.subTest(cyclic=error is cyclic):

                def main(arguments):
                    raise error

                status, output = _quiet(main)
                self.assertEqual(status, CRASHED)
                self.assertNotIn(SECRET, output)
                self.assertIn("builtins.ValueError was raised at:", output)
                if error is cyclic:
                    self.assertIn("<exception chain cycle>", output)

    def test_module_import_failures_are_redacted(self):
        script = Path(__file__).with_name("run_redacted.py")
        cases = (
            (
                f"raise RuntimeError({SECRET!r})",
                CRASHED,
                "builtins.RuntimeError",
            ),
            (f"raise SystemExit({SECRET!r})", 1, "Command refused"),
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
                self.assertNotIn(SECRET, completed.stdout + completed.stderr)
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
                        print("{SECRET}")
                        subprocess.run(
                            [sys.executable, "-c", "print('{SECRET} child')"],
                            check=True,
                        )
                        raise ValueError("{SECRET}")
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
        self.assertNotIn(SECRET, completed.stdout)
        self.assertIn("builtins.ValueError was raised at:", completed.stdout)
        # Each process buffers its own output, so either line may come first.
        self.assertCountEqual(kept.splitlines(), [SECRET, f"{SECRET} child"])

    @unittest.skipUnless(os.name == "posix", "POSIX file permissions")
    def test_private_stdout_file_is_owner_only_even_when_reused(self):
        script = Path(__file__).with_name("run_redacted.py")
        with tempfile.TemporaryDirectory() as directory:
            module = Path(directory, "brief.py")
            module.write_text(
                f"def main(arguments):\n    print('{SECRET}')\n"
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
                self.assertEqual(private.read_text(encoding="utf-8"), SECRET + "\n")

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "requires O_NOFOLLOW")
    def test_refuses_a_link_before_running_the_module(self):
        script = Path(__file__).with_name("run_redacted.py")
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "target")
            target.write_bytes(b"unchanged")
            link = Path(directory, SECRET)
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
        self.assertEqual(code_location(f"/data/{SECRET}/a.py"), "<elsewhere>")


if __name__ == "__main__":
    unittest.main()
