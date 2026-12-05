# Copyright (C) 2026 Marchant Van der Walt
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

"""Exercise Pinnacle export edge cases without downloading patient datasets."""

import functools
import logging
import struct
from types import SimpleNamespace

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._pinnacle import pinnacle_image, rtstruct
from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingBeamDoseError,
    MissingCTImageError,
    MissingTrialBeamsError,
)
from pymedphys.pinnacle import PinnacleExport, PinnacleImage

pytestmark = pytest.mark.pydicom

VALID_DOSE = struct.pack(">8f", *([1.0] * 8))
ZERO_DOSE = bytes(32)


def _make_plan(path, payloads):
    """Supply a two-voxel-per-axis plan with 1 Gy per valid beam.

    Each beam has 1 cGy/MU at every voxel and is prescribed 100 cGy in
    one fraction. The prescription point lies at the grid centre, so
    normalisation and DICOM scaling should preserve that 1 Gy dose.
    A None payload represents an absent file.
    """
    beams = []
    for index, payload in enumerate(payloads, 1):
        if payload is not None:
            (path / f"plan.Trial.binary.{index:03}").write_bytes(payload)
        beams.append(
            {
                "Name": f"beam{index}",
                "DoseVolume": str(index),
                "PrescriptionName": "rx",
                "PrescriptionPointName": "point",
                "MonitorUnitInfo": {"PrescriptionDose": 100},
            }
        )

    version = {"WriteTimeStamp": "2026-09-25 10:00:00"}
    trial = {
        "ObjectVersion": version,
        "BeamList": beams,
        "PrescriptionList": [{"Name": "rx", "NumberOfFractions": 1}],
    }
    for axis in "XYZ":
        trial[f"DoseGrid .Dimension .{axis}"] = 2
        trial[f"DoseGrid .VoxelSize .{axis}"] = 1
        trial[f"DoseGrid .Origin .{axis}"] = 0

    return SimpleNamespace(
        path=str(path),
        logger=logging.getLogger(__name__),
        patient_position="HFS",
        primary_image=SimpleNamespace(
            image_info=[{"StudyInstanceUID": "1.2.3.4", "FrameUID": "1.2.3.5"}],
            image={"StudyID": "1"},
        ),
        dose_inst_uid="1.2.3.6",
        plan_inst_uid="1.2.3.7",
        struct_inst_uid="1.2.3.8",
        machine_info={},
        plan_info={
            "ObjectVersion": version,
            "PinnacleVersionDescription": "16",
            "PlanName": "Synthetic",
        },
        trial_info=trial,
        pinnacle=SimpleNamespace(
            patient_info={
                "RadiationOncologist": "",
                "FullName": "Synthetic^Test",
                "DOB": "20000101",
                "MedicalRecordNumber": "synthetic",
                "Gender": "M",
                "Comment": "",
            }
        ),
        points=[{"Name": "point", "XCoord": 0, "YCoord": 0, "ZCoord": 0}],
        convert_point=lambda point: [5, -5, -5],
    )


@pytest.mark.parametrize(
    "payloads, expected_dose",
    [
        pytest.param([VALID_DOSE], 1, id="one-valid"),
        pytest.param([VALID_DOSE, VALID_DOSE], 2, id="two-valid"),
        pytest.param([b"", VALID_DOSE], 1, id="empty-first"),
        pytest.param([VALID_DOSE, b""], 1, id="empty-last"),
        pytest.param([ZERO_DOSE, VALID_DOSE], 1, id="zero-first"),
        pytest.param([VALID_DOSE, ZERO_DOSE], 1, id="zero-last"),
        pytest.param([b"", VALID_DOSE, ZERO_DOSE, VALID_DOSE, b""], 2, id="mixed"),
    ],
)
def test_export_dose_preserves_valid_beam_sum(tmp_path, payloads, expected_dose):
    """Read back the actual RTDOSE, checking dose values and its plan reference."""
    plan = _make_plan(tmp_path, payloads)

    PinnacleExport.export_dose(plan, export_path=tmp_path)

    files = list(tmp_path.glob("RD.*.dcm"))
    assert len(files) == 1
    dose = pydicom.dcmread(files[0])
    assert dose.Modality == "RTDOSE"
    assert dose.DoseUnits == "GY"
    assert dose.DoseSummationType == "PLAN"
    assert dose.pixel_array.shape == (2, 2, 2)
    np.testing.assert_allclose(
        dose.pixel_array * dose.DoseGridScaling, expected_dose, rtol=0, atol=1e-6
    )
    assert (
        dose.ReferencedRTPlanSequence[0].ReferencedSOPInstanceUID == plan.plan_inst_uid
    )


@pytest.mark.parametrize("payloads", [[b""], [ZERO_DOSE], [b"", ZERO_DOSE]])
def test_export_dose_rejects_all_empty_beams(tmp_path, payloads):
    plan = _make_plan(tmp_path, payloads)

    with pytest.raises(MissingBeamDoseError, match="All beams"):
        PinnacleExport.export_dose(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize("payloads", [[None], [None, VALID_DOSE], [VALID_DOSE, None]])
def test_missing_dose_file_aborts_export(tmp_path, caplog, payloads):
    """A missing file must not crash or result in a partial summed RTDOSE."""
    plan = _make_plan(tmp_path, payloads)

    PinnacleExport.export_dose(plan, export_path=tmp_path)

    assert "Dose file not found:" in caplog.text
    assert "Skipping generating RTDOSE" in caplog.text
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "exporter",
    [
        PinnacleExport.export_dose,
        PinnacleExport.export_plan,
        PinnacleExport.export_struct,
    ],
)
def test_exports_reject_missing_primary_image(tmp_path, exporter):
    plan = _make_plan(tmp_path, [])
    plan.primary_image = None

    with pytest.raises(MissingCTImageError, match="no primary image"):
        exporter(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "exporter", [PinnacleExport.export_dose, PinnacleExport.export_plan]
)
@pytest.mark.parametrize("beam_list", [[], None])
def test_exports_reject_missing_trial_beams(tmp_path, exporter, beam_list):
    plan = _make_plan(tmp_path, [])
    plan.trial_info["BeamList"] = beam_list

    with pytest.raises(MissingTrialBeamsError, match="No Beams"):
        exporter(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.fixture
def utf8_default_open(monkeypatch):
    """Make UTF-8 the default encoding of the Pinnacle readers' ``open``.

    ``open`` without an encoding uses the locale's, which is UTF-8 on Linux
    and macOS but usually code page 1252 on Windows, where every Latin-1
    letter decodes as in ISO 8859-1. A UTF-8 default makes the tests below
    fail without an explicit encoding on every platform. An encoding given
    in the call takes precedence over this default.
    """
    utf8_open = functools.partial(open, encoding="utf-8")
    for module in (pinnacle_image, rtstruct):
        monkeypatch.setattr(module, "open", utf8_open, raising=False)


@pytest.mark.usefixtures("utf8_default_open")
def test_image_header_is_read_as_latin_1(tmp_path):
    """Read the image header as ISO 8859-1 (Latin-1), whatever the default encoding.

    The exporter reads Pinnacle's other text files as ISO 8859-1, the
    character set that its DICOM files declare (ISO_IR 100). Decoded with
    the locale's encoding instead, these letters cannot be read where that
    encoding is UTF-8, as on Linux and macOS, and the image, RTSTRUCT,
    RTPLAN and RTDOSE exports read this header. Byte 0x81, which code page
    1252 cannot decode, is the control character U+0081 in ISO 8859-1.
    """
    header = "patient_position : HFS\ndb_name : Synthétique^Zoë\x81\n"
    (tmp_path / "ImageSet_0.header").write_bytes(header.encode("iso-8859-1"))
    pinnacle = SimpleNamespace(logger=logging.getLogger(__name__))

    image = PinnacleImage(pinnacle, str(tmp_path), {"ImageSetID": 0})

    assert image.image_header == {
        "patient_position": "HFS",
        "db_name": "Synthétique^Zoë\x81",
    }


def test_image_header_logs_file_names_not_paths(tmp_path, caplog):
    """Give the image header's file name in the log, not its path.

    The folders above a Pinnacle file can identify the patient.
    """
    caplog.set_level(logging.DEBUG, logger=__name__)
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "ImageSet_0.header").write_bytes(b"patient_position : HFS\n")
    pinnacle = SimpleNamespace(logger=logging.getLogger(__name__))

    assert PinnacleImage(pinnacle, str(folder), {"ImageSetID": 1}).image_header is None
    assert PinnacleImage(pinnacle, str(folder), {"ImageSetID": 0}).image_header == {
        "patient_position": "HFS"
    }

    assert [r.getMessage() for r in caplog.records if r.name == __name__] == [
        "ImageHeader file doesn't exist: ImageSet_1.header",
        "Reading image data from: ImageSet_0.header",
    ]


def _export_struct(path, roi_names, skip_pattern="^$", points=(), color="red"):
    """Export an RTSTRUCT from an ISO 8859-1 plan.roi with one triangle per ROI.

    plan.roi is written to ``path / "source"`` and the RTSTRUCT to
    ``path / "export"``. The plan is the synthetic dose plan above, with
    the fields that ``convert_struct`` needs (``ReferringPhysician``,
    ``TablePosition``, ``SeriesUID``, ``InstanceUID`` and a header with
    ``patient_position``), the given points of interest, and the given
    colour for every ROI.
    """
    source, export = path / "source", path / "export"
    source.mkdir()
    export.mkdir()
    roi_file = "".join(
        f"//  Beginning of ROI: {roi_name}\n"
        "roi={\n"
        "  roiinterpretedtype: ORGAN\n"
        f"  color: {color}\n"
        "//  Curve 1 of 1\n"
        "  curve={\n"
        "    num_points =  3;\n"
        "    points={\n"
        "0 0 0\n"
        "1 0 0\n"
        "1 1 0\n"
        "    };  // End of points for curve 1\n"
        "  }; // End of curve 1\n"
        "}; // End of ROI\n"
        for roi_name in roi_names
    )
    (source / "plan.roi").write_bytes(roi_file.encode("iso-8859-1"))
    plan = _make_plan(source, [])
    plan.points = list(points)
    plan.pinnacle.patient_info["ReferringPhysician"] = ""
    plan.primary_image.image_header = {"patient_position": "HFS"}
    plan.primary_image.image_info[0].update(
        TablePosition=0, SeriesUID="1.2.3.9", InstanceUID="1.2.3.10"
    )

    PinnacleExport.export_struct(plan, export_path=export, skip_pattern=skip_pattern)

    (struct_file,) = export.glob("RS.*.dcm")
    return pydicom.dcmread(struct_file)


@pytest.mark.usefixtures("utf8_default_open")
def test_struct_export_reads_latin_1_roi_names(tmp_path):
    """Export an ROI name from an ISO 8859-1 plan.roi to the RTSTRUCT unchanged.

    Decoded with the locale's encoding instead, the name cannot be read
    where that encoding is UTF-8, as on Linux and macOS.
    """
    roi_name = "Moelle épinière"

    structure_set = _export_struct(tmp_path, [roi_name])

    assert structure_set.SpecificCharacterSet == "ISO_IR 100"
    assert structure_set.StructureSetROISequence[0].ROIName == roi_name


@pytest.mark.usefixtures("utf8_default_open")
@pytest.mark.parametrize(
    "roi_name, exported_name",
    [
        pytest.param("Cord\x92s \x81\x9f", "Cord?s ??", id="inside"),
        pytest.param("Cord\x85", "Cord?", id="trailing-0x85"),
    ],
)
def test_struct_export_replaces_control_codes_in_roi_names(
    tmp_path, caplog, roi_name, exported_name
):
    """Export each byte from 0x80 to 0x9F in an ROI name as ``?``, with a warning.

    ISO 8859-1 reads these bytes as control codes, which an ROI Name, a
    Long String (LO), cannot contain. Code page 1252 reads 0x85, 0x92 and
    0x9F as punctuation and a letter that ISO_IR 100 cannot encode, and
    cannot decode 0x81. ``str.rstrip`` removes U+0085 as whitespace, so the
    trailing 0x85 shows that the name is stripped after the replacement.
    The warning gives the ROI's position in plan.roi and its ROI Number,
    which differ because a point of interest comes first.
    """
    caplog.set_level(logging.WARNING, logger=__name__)
    point = {"Name": "Iso", "Color": "red", "XCoord": 0, "YCoord": 0, "ZCoord": 0}

    structure_set = _export_struct(tmp_path, [roi_name], points=[point])

    assert structure_set.StructureSetROISequence[1].ROIName == exported_name
    warning_messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == __name__ and record.levelno == logging.WARNING
    ]
    assert warning_messages == [
        "The name of ROI 1 in plan.roi (ROI Number 2) contains bytes from 0x80 "
        "to 0x9F, which ISO 8859-1 reads as control codes; each is exported as '?'"
    ]


@pytest.mark.usefixtures("utf8_default_open")
def test_struct_export_logs_roi_positions_instead_of_names(tmp_path, caplog):
    """Identify each ROI in the export's log by its position in plan.roi.

    The log must not contain the names of the ROIs in plan.roi, other
    values from plan.roi, the skip pattern, which names an ROI here, or the
    source path, whether an ROI is exported or skipped. A point of interest
    comes first, so an ROI's position and its ROI Number differ. The skip
    pattern sees the name as exported, with ``?`` for byte 0x92, and the
    skipped ROI gives no warning.
    """
    caplog.set_level(logging.DEBUG, logger=__name__)
    roi_names = ["Moelle épinière", "Skipped Zoë", "Cord\x92s"]
    point = {"Name": "Iso", "Color": "red", "XCoord": 0, "YCoord": 0, "ZCoord": 0}

    structure_set = _export_struct(
        tmp_path,
        roi_names,
        skip_pattern=r"^(Skipped Zoë|Cord\?)",
        points=[point],
        color="unlisted",
    )

    assert [roi.ROIName for roi in structure_set.StructureSetROISequence] == [
        "Iso",
        "Moelle épinière",
    ]
    records = [r for r in caplog.records if r.name == __name__]
    messages = [r.getMessage() for r in records]
    assert "Exporting ROI 1 in plan.roi as ROI Number 2" in messages
    assert "Skipping ROI 2 in plan.roi: its name matches the skip pattern" in messages
    assert "Skipping ROI 3 in plan.roi: its name matches the skip pattern" in messages
    colour_messages = [m for m in messages if m.startswith("The colour of ROI 1 ")]
    assert len(colour_messages) == 1
    assert colour_messages[0].startswith(
        "The colour of ROI 1 in plan.roi is not known; assigning "
    )
    assert not [r for r in records if r.levelno >= logging.WARNING]
    forbidden = [*roi_names, "Cord?s", "unlisted", str(tmp_path / "source")]
    assert not [m for m in messages if any(value in m for value in forbidden)]
