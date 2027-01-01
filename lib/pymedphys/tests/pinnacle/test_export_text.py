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

"""Check Pinnacle header decoding, prescription links, and RT Structure Set labels."""

import functools
import logging
from types import MethodType, SimpleNamespace

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._pinnacle import pinnacle_image, rtstruct
from pymedphys._pinnacle.pinn_yaml import pinn_to_dict
from pymedphys._pinnacle.pinnacle_plan import PinnaclePlan
from pymedphys.pinnacle import PinnacleExport, PinnacleImage
from pymedphys.tests.dicom.conftest import (  # pylint: disable=unused-import
    fixture_pydicom_behaviour,
)

from .test_export_edge_cases import VALID_DOSE, _make_plan
from .test_pinn_yaml import ISSUE_STORE_BLOCK, _write

pytestmark = pytest.mark.pydicom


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

    The other Pinnacle text readers use ISO 8859-1, and the generated RT
    objects declare ISO_IR 100. A UTF-8 default could prevent image
    listing and RTSTRUCT, RTPLAN, or RTDOSE export from reading this
    Latin-1 header. Copying the original CT files needs no header read.
    Byte 0x81, which code page 1252 cannot decode, is the control
    character U+0081 in ISO 8859-1.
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
    ``path / "export"``. The plan is a synthetic dose plan with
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
    plan.logger = logging.getLogger(__name__)
    plan.convert_point = MethodType(PinnaclePlan.convert_point, plan)
    plan.points = list(points)
    plan.pinnacle.patient_info["ReferringPhysician"] = ""
    plan.primary_image.image_header = {"patient_position": "HFS"}
    plan.primary_image.image_info[0].update(
        TablePosition=0, SeriesUID="1.2.3.9", InstanceUID="1.2.3.10"
    )

    PinnacleExport.export_struct(plan, export_path=export, skip_pattern=skip_pattern)

    (struct_file,) = export.glob("RS.*.dcm")
    return pydicom.dcmread(struct_file)


def _roi_warnings(caplog):
    """Account for the original-image warning once and return every other warning."""
    warnings = [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == __name__ and record.levelno >= logging.WARNING
    ]
    image_warning = (
        logging.WARNING,
        "The RT Structure Set references original DICOM images. Verify "
        "that every referenced instance is available before using the set.",
    )
    assert warnings.count(image_warning) == 1
    warnings.remove(image_warning)
    return warnings


@pytest.mark.usefixtures("utf8_default_open", "pydicom_behaviour")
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
    assert _roi_warnings(caplog) == [
        (
            logging.WARNING,
            "The name of ROI 1 in plan.roi (ROI Number 2) contains bytes from 0x80 "
            "to 0x9F, which ISO 8859-1 reads as control codes. Each is exported as '?'",
        )
    ]


@pytest.mark.usefixtures("utf8_default_open", "pydicom_behaviour")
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
        skip_pattern=r"^(Skipped Zoë|Cord[?]s)$",
        points=[point],
        color="unlisted",
    )

    assert structure_set.SpecificCharacterSet == "ISO_IR 100"
    assert [roi.ROINumber for roi in structure_set.StructureSetROISequence] == [1, 2]
    assert [roi.ReferencedROINumber for roi in structure_set.ROIContourSequence] == [
        1,
        2,
    ]
    assert [
        roi.ReferencedROINumber for roi in structure_set.RTROIObservationsSequence
    ] == [1, 2]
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
        "The colour of ROI 1 in plan.roi is unknown. Assigning "
    )
    assert not _roi_warnings(caplog)
    forbidden = [*roi_names, "Cord?s", "Cord[?]", "unlisted", str(tmp_path / "source")]
    assert not [m for m in messages if any(value in m for value in forbidden)]


@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("store", ["", ISSUE_STORE_BLOCK], ids=["plain", "store"])
@pytest.mark.parametrize("joined", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("fractions, other", [(25, 5), (5, 25)])
def test_list_indent_cannot_redirect_a_beam_to_another_prescription(
    tmp_path, store, joined, reverse, fractions, other
):
    """Export the intended fraction count even when the next name has a dash."""
    # The continuation lines up with the control point. Adding a YAML
    # list marker there would give the exact name of the other prescription.
    entries = [("rx;\n          two", fractions), ("rx; - two", other)]
    if reverse:
        entries.reverse()
    prescriptions = "\n".join(
        f"""    Prescription ={{
      Name = "{name}";
      NumberOfFractions = {count};
    }};"""
        for name, count in entries
    )
    template = """\
Trial ={
  Name = "trial";
  STORE
  PrescriptionList ={
PRESCRIPTIONS
  };
  BeamList ={
    Beam ={
      Name = "1";
      CPManager ={
        ControlPointList ={
          ControlPoint ={
            Weight = 1;
          }; };
      };
      PrescriptionName = "rx;
          two";
    };
  };
};
"""
    if not joined:
        template = template.replace("}; };", "};\n        };")
    template = template.replace("PRESCRIPTIONS", prescriptions)
    path = _write(tmp_path / "plan.Trial", template, store)
    trial = pinn_to_dict(path, require_trial=True)["Trial"]
    (beam,) = trial["BeamList"]
    assert beam["PrescriptionName"] == "rx; two"
    assert {
        rx["Name"]: rx["NumberOfFractions"] for rx in trial["PrescriptionList"]
    } == {
        "rx; two": fractions,
        "rx; - two": other,
    }

    # At 100 cGy per fraction the number of fractions is the PLAN dose in Gy.
    plan = _make_plan(tmp_path, [VALID_DOSE])
    plan.trial_info["PrescriptionList"] = trial["PrescriptionList"]
    plan.trial_info["BeamList"][0].update(beam)
    PinnacleExport.export_dose(plan, tmp_path)
    dose = pydicom.dcmread(next(tmp_path.glob("RD.*.dcm")))
    assert dose.DoseUnits == "GY" and dose.DoseSummationType == "PLAN"
    assert dose.file_meta.TransferSyntaxUID in (
        pydicom.uid.ImplicitVRLittleEndian,
        pydicom.uid.ExplicitVRLittleEndian,
    )
    assert dose.BitsAllocated == 16 and dose.PixelRepresentation == 0
    counts = np.frombuffer(dose.PixelData, dtype="<u2")
    assert counts.size == 8
    np.testing.assert_array_equal(counts * dose.DoseGridScaling, fractions)
