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

"""Check the preparation of the MetersetMap demo without a network download."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zipfile import ZipFile

import prepare_metersetmap_demo as demo


class TestDemoArchive(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = directory / "source.zip"
        self.output = directory / "demo.zip"
        with ZipFile(self.source, "x") as archive:
            archive.writestr(
                demo.CONFIG_PATH, b"[gamma]\r\nquiet = true\r\n\r\n[other]"
            )
            archive.writestr("data", b"original")
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.enterContext(mock.patch.object(demo, "SOURCE_SHA256", self.digest))

    def test_rejected_input_leaves_no_output(self):
        self.source.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            demo.prepare(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_reads_only_verified_bytes(self):
        def change_source(data):
            self.source.write_bytes(b"changed")
            return hashlib.sha256(data)

        with mock.patch.object(demo, "hashlib") as hashing:
            hashing.sha256.side_effect = change_source
            demo.prepare(self.source, self.output)

        with ZipFile(self.output) as archive:
            self.assertEqual(archive.namelist(), [demo.CONFIG_PATH, "data"])
            self.assertEqual(archive.read("data"), b"original")
            self.assertEqual(
                archive.read(demo.CONFIG_PATH), demo.GAMMA_TABLE + b"\r\n\r\n[other]"
            )

    def test_failed_write_allows_retry_without_overwriting(self):
        with mock.patch.object(ZipFile, "writestr", side_effect=OSError):
            with self.assertRaises(OSError):
                demo.prepare(self.source, self.output)
        self.assertEqual(list(self.source.parent.iterdir()), [self.source])
        demo.prepare(self.source, self.output)
        self.output.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            demo.prepare(self.source, self.output)
        self.assertEqual(self.output.read_bytes(), b"existing")
