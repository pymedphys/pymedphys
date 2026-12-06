"""Prepare the 0.42.0 MetersetMap demo from Zenodo record 4579973.

Download pymedphys-gui-demo.zip from https://zenodo.org/records/4579973.
Run python examples/prepare_metersetmap_demo.py SOURCE.zip OUTPUT.zip.
The output must be a new file. Only the configuration's gamma table changes.
"""

import argparse
import hashlib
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
    with source.open("rb") as stream:
        if hashlib.sha256(stream.read()).hexdigest() != SOURCE_SHA256:
            raise ValueError("Expected the original archive from Zenodo record 4579973")

        with ZipFile(stream) as original, ZipFile(output, "x") as candidate:
            candidate.comment = original.comment
            for member in original.infolist():
                content = original.read(member)
                if member.filename == CONFIG_PATH:
                    before, table = content.split(b"[gamma]\r\n", 1)
                    _, after = table.split(b"\r\n\r\n", 1)
                    content = before + GAMMA_TABLE + b"\r\n\r\n" + after
                candidate.writestr(member, content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.output)
