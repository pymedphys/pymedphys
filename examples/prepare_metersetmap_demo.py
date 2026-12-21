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

"""Prepare the 0.42.0 MetersetMap demo from Zenodo record 4579973.

Download pymedphys-gui-demo.zip from https://zenodo.org/records/4579973.
Run python examples/prepare_metersetmap_demo.py SOURCE.zip OUTPUT.zip.
The output must be a new file. Only the configuration's gamma table changes.
"""

import argparse
import hashlib
import io
import tempfile
from pathlib import Path
from zipfile import ZipFile

SOURCE_SHA256 = "c520c6c3ad31d70ba0a3e6c62918e887853fbead2fef01f4e161b2ea7d8a3e93"
CONFIG_PATH = "pymedphys-gui-demo/config.toml"
GAMMA_TABLE = b"""[gamma]
dose_criterion_percent = 2
distance_criterion_mm = 0.5
normalisation = "local"
gamma_cap = 5
lower_dose_cutoff_percent = 20""".replace(b"\n", b"\r\n")


def prepare(source: Path, output: Path) -> None:
    """Preserve member paths, order, timestamps, and original line endings."""
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA256:
        raise ValueError("Expected the original archive from Zenodo record 4579973")

    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory) / "candidate.zip"
        with ZipFile(io.BytesIO(data)) as original, ZipFile(staged, "x") as candidate:
            candidate.comment = original.comment
            for member in original.infolist():
                content = original.read(member)
                if member.filename == CONFIG_PATH:
                    before, table = content.split(b"[gamma]\r\n", 1)
                    _, after = table.split(b"\r\n\r\n", 1)
                    content = before + GAMMA_TABLE + b"\r\n\r\n" + after
                candidate.writestr(member, content)

        # Publish the closed ZIP in one step, refusing to replace an existing file.
        output.hardlink_to(staged)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.output)
