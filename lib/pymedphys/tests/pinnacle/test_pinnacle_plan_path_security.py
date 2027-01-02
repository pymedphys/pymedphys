"""Pinnacle plan IDs must not redirect the export reader outside one patient."""

import logging

import pytest

from pymedphys._pinnacle import pinnacle


def _export(tmp_path, plan_ids):
    with pytest.warns(UserWarning, match="research purposes only"):
        export = pinnacle.PinnacleExport(
            str(tmp_path / "selected-patient"),
            logger=logging.getLogger("pinnacle-plan-path-test"),
        )
    export._patient_info = {
        "PlanList": [{"PlanID": item} for item in plan_ids],
    }
    return export


@pytest.mark.parametrize(
    "plan_id",
    ["", "../../outside", "folder/../outside", r"..\..\outside", "C:outside", "invalid:plan", "bad\x00name"],
)
def test_pinnacle_export_rejects_unsafe_plan_id_before_opening_files(
    tmp_path, monkeypatch, plan_id
):
    constructed = []
    monkeypatch.setattr(
        pinnacle,
        "PinnaclePlan",
        lambda *_args: constructed.append(True),
    )
    export = _export(tmp_path, ["1", plan_id])

    with pytest.raises(ValueError, match="Unsafe Pinnacle plan identifier"):
        _ = export.plans

    assert constructed == []


def test_pinnacle_export_rejects_symlink_plan_directory(tmp_path):
    root = tmp_path / "selected-patient"
    root.mkdir()
    outside = tmp_path / "unrelated-patient"
    outside.mkdir()
    try:
        (root / "Plan_7").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable")

    export = _export(tmp_path, ["7"])
    with pytest.raises(ValueError, match="Unsafe Pinnacle plan directory"):
        _ = export.plans


def test_pinnacle_export_preserves_regular_plan_directory_names(
    tmp_path, monkeypatch
):
    paths = []
    monkeypatch.setattr(
        pinnacle,
        "PinnaclePlan",
        lambda _export, path, _plan: paths.append(path) or path,
    )
    export = _export(tmp_path, ["1", "2"])

    assert export.plans == [
        str(tmp_path / "selected-patient" / "Plan_1"),
        str(tmp_path / "selected-patient" / "Plan_2"),
    ]
    assert len(paths) == 2
