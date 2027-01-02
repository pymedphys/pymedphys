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


"""Pinnacle clinical TAR extracts must not persist after CLI termination."""

import io
import logging
import tarfile
from pathlib import Path
from types import SimpleNamespace

from pymedphys._imports import pytest

from pymedphys._pinnacle import pinnacle_cli


@pytest.fixture(autouse=True)
def _isolate_logger(monkeypatch):
    logger = logging.getLogger(pinnacle_cli.__name__)
    monkeypatch.setattr(logger, "handlers", [])
    previous = logger.level
    yield
    for handler in logger.handlers:
        handler.close()
    logger.setLevel(previous)


def _archive(tmp_path):
    archive = tmp_path / "clinical.tar"
    with tarfile.open(archive, "w") as output:
        contents = b"synthetic patient data"
        member = tarfile.TarInfo("Patient_001/Patient")
        member.size = len(contents)
        output.addfile(member, io.BytesIO(contents))
    return archive


def _args(archive):
    return SimpleNamespace(
        input_path=str(archive),
        output_directory=None,
        verbose=False,
        modality=[],
        plan="",
        trial="",
        list=True,
        image=None,
        uid_prefix=None,
        roiskip=None,
        mrn=False,
    )


def test_export_cleans_extracted_patient_files_on_early_exit(tmp_path, monkeypatch):
    seen = []

    class MockPinnacle:
        def __init__(self, path, _logger):
            seen.append(Path(path))
            assert (Path(path) / "Patient").is_file()

        def log_trial_names(self):
            return None

        def log_images(self):
            return None

    monkeypatch.setattr(pinnacle_cli, "PinnacleExport", MockPinnacle)

    with pytest.raises(SystemExit):
        pinnacle_cli.export_cli(_args(_archive(tmp_path)))

    assert len(seen) == 1
    assert not seen[0].exists(), "the extracted patient folder must be removed"


def test_export_cleans_extracted_patient_files_on_exception(tmp_path, monkeypatch):
    seen = []

    def failing_extract(_archive_path, scratch):
        root = Path(scratch)
        seen.append(root)
        (root / "patient-file").write_text("synthetic data", encoding="utf-8")
        raise RuntimeError("synthetic extraction failure")

    monkeypatch.setattr(pinnacle_cli, "extract_tar", failing_extract)
    with pytest.raises(RuntimeError, match="synthetic extraction failure"):
        pinnacle_cli.export_cli(_args(_archive(tmp_path)))

    assert len(seen) == 1
    assert not seen[0].exists(), "partial extracted patient data must be removed"


def test_successful_export_removes_only_the_extraction(tmp_path, monkeypatch, capsys):
    archive = _archive(tmp_path)
    args = _args(archive)
    args.list = False
    args.output_directory = str(tmp_path / "output")
    args.modality = ["RTSTRUCT"]
    args.plan = "test"
    seen = []

    class MockPinnacle:
        def __init__(self, path, _logger):
            self.patient = Path(path)
            self.plans = [SimpleNamespace(plan_info={"PlanName": "test"})]

        def export_struct(self, *, plan, export_path):
            assert plan is self.plans[0]
            assert (self.patient / "Patient").read_bytes() == b"synthetic patient data"
            seen.append(self.patient)
            (Path(export_path) / "exported").write_bytes(b"synthetic output")

    monkeypatch.setattr(pinnacle_cli, "PinnacleExport", MockPinnacle)
    pinnacle_cli.export_cli(args)
    assert len(seen) == 1
    assert not seen[0].parent.exists()
    assert str(seen[0].parent) not in capsys.readouterr().out
    assert archive.exists()
    assert (tmp_path / "output" / "exported").read_bytes() == b"synthetic output"


def test_export_by_an_ambiguous_plan_name_stops(tmp_path, monkeypatch, capsys):
    args = _args(_archive(tmp_path))
    args.list = False
    args.output_directory = str(tmp_path / "output")
    args.modality = ["RTSTRUCT"]
    args.plan = "test"

    class MockPinnacle:
        def __init__(self, _path, _logger):
            self.plans = [SimpleNamespace(plan_info={"PlanName": "test"})] * 2

        def export_struct(self, **_kwargs):
            pytest.fail("It isn't clear which plan to export")

    monkeypatch.setattr(pinnacle_cli, "PinnacleExport", MockPinnacle)
    with pytest.raises(SystemExit) as caught:
        pinnacle_cli.export_cli(args)

    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert "2 plans have this name" in captured.out + captured.err


@pytest.mark.parametrize("requested", [None, ""])
def test_unnamed_plans_are_not_ambiguous_without_a_request(
    tmp_path, monkeypatch, requested
):
    args = _args(_archive(tmp_path))
    args.list = False
    args.output_directory = str(tmp_path / "output")
    args.modality = ["RTSTRUCT"]
    args.plan = requested
    exported = []

    class MockPinnacle:
        def __init__(self, _path, _logger):
            self.plans = [
                SimpleNamespace(plan_info={"PlanName": requested}, number=number)
                for number in range(2)
            ]

        def export_struct(self, *, plan, export_path):
            del export_path
            exported.append(plan.number)

    monkeypatch.setattr(pinnacle_cli, "PinnacleExport", MockPinnacle)
    pinnacle_cli.export_cli(args)

    assert exported == [0]
