# Copyright (C) 2026-2027 Matthew Jennings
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
        plan=None,
        trial=None,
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


@pytest.mark.parametrize(
    "names, requested, expected",
    [
        # Without a request, the first plan is exported, whatever its name.
        (["A", "B"], None, 0),
        (["A", ""], None, 0),
        (["", ""], None, 0),
        # A request, even for an empty name, needs exactly one match.
        (["A", "B"], "B", 1),
        (["A", ""], "", 1),
        # A missing name isn't an empty one.
        ([None, ""], "", 1),
        (["A", None], "", "Plan not found"),
        (["A", "B"], "C", "Plan not found"),
        (["A", "B"], "", "Plan not found"),
        (["A", "B", "B"], "B", "2 plans have this name"),
        (["A", "", ""], "", "2 plans have this name"),
    ],
)
def test_plan_selection_by_name(
    tmp_path, monkeypatch, capsys, names, requested, expected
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
                SimpleNamespace(plan_info={"PlanName": name}, number=number)
                for number, name in enumerate(names)
            ]

        def export_struct(self, *, plan, export_path):
            del export_path
            exported.append(plan.number)

    monkeypatch.setattr(pinnacle_cli, "PinnacleExport", MockPinnacle)
    if isinstance(expected, int):
        pinnacle_cli.export_cli(args)
        assert exported == [expected]
        return

    with pytest.raises(SystemExit) as caught:
        pinnacle_cli.export_cli(args)
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert expected in captured.out + captured.err
    assert not exported
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    "names, requested, expected",
    [
        (["A", "B"], None, "A"),
        (["A", ""], None, "A"),
        (["A", "B"], "B", "B"),
        (["A", ""], "", ""),
        (["A", "B"], "", "No Trial"),
        (["A", "B"], "C", "No Trial"),
        (["A", "B", "B"], "B", "2 trials in Plan"),
        (["A", "", ""], "", "2 trials in Plan"),
    ],
)
def test_trial_selection_by_name(
    tmp_path, monkeypatch, capsys, names, requested, expected
):
    args = _args(_archive(tmp_path))
    args.list = False
    args.output_directory = str(tmp_path / "output")
    args.modality = ["RTSTRUCT"]
    args.trial = requested
    # A missing name isn't an empty one.
    trials = [*({"Name": name} for name in names), {}]
    exported = []

    class MockPinnacle:
        def __init__(self, _path, _logger):
            plan_info = {"PlanName": "test"}
            self.plans = [
                SimpleNamespace(
                    plan_info=plan_info, trials=trials, active_trial=names[0]
                )
            ]

        def export_struct(self, *, plan, export_path):
            del export_path
            exported.append(plan.active_trial)

    monkeypatch.setattr(pinnacle_cli, "PinnacleExport", MockPinnacle)
    if expected in names:
        pinnacle_cli.export_cli(args)
        assert exported == [expected]
        return

    with pytest.raises(SystemExit) as caught:
        pinnacle_cli.export_cli(args)
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert expected in captured.out + captured.err
    assert not exported
    assert not (tmp_path / "output").exists()
