"""Run the existing gamma and MetersetMap checks for the #2811 draft stack."""

import importlib.util
import subprocess
import sys
import unittest


class TestGammaGridDraft(unittest.TestCase):
    def test_gamma_and_metersetmap_suites(self):
        self.assertIsNotNone(importlib.util.find_spec("streamlit"))
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pymedphys",
                "dev",
                "tests",
                "tests/gamma",
                "tests/dicom/test_orientation_invariance.py",
                "tests/metersetmap",
                "tests/streamlit/test_metersetmap_grids.py",
                "tests/streamlit/test_metersetmap_gamma_options.py",
                "tests/streamlit/test_metersetmap.py",
                "-v",
                "-rs",
            ],
            check=True,
        )
