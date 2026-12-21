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

"""Exercise RT Dose decoding through on-disk DICOM encodings."""

import math
from decimal import Decimal
from io import BytesIO

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom.dose import _dose_metadata
from pymedphys.tests.delivery.test_from_dicom import _field, _plan_referencing

from ._synthetic_rtdose import rtdose

pytestmark = pytest.mark.pydicom


def _encoded(implicit, *, malformed=False):
    # With an HFS origin at z = 0, the frame offsets are patient z positions.
    ds = rtdose("HFS", position=(100.0, -200.0, 0.0))
    ds.file_meta = pydicom.dataset.FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )
    ds.SOPClassUID = pydicom.uid.RTDoseStorage
    ds.SOPInstanceUID = "1.2.3.4"
    ds.SpecificCharacterSet = "ISO_IR 192"
    unit = pydicom.Dataset()
    unit.CodeValue = "Gy"
    unit.CodingSchemeDesignator = "UCUM"
    unit.CodeMeaning = "Gray"
    modifier = pydicom.Dataset()
    modifier.CodeValue = "A"
    modifier.CodingSchemeDesignator = "99TEST"
    modifier.CodeMeaning = "Α"
    kind = pydicom.Dataset()
    kind.CodeValue = "131400"
    kind.CodingSchemeDesignator = "DCM"
    kind.CodeMeaning = "Radiation Dose"
    kind.add_new(0x30040022, "SQ", [modifier])
    ds.add_new(0x30040020, "SQ", [unit, unit] if malformed else [unit])
    ds.add_new(0x30040021, "SQ", [kind])
    ds.add_new(0x30040024, "SQ", [modifier])
    buf = BytesIO()
    pydicom.dcmwrite(buf, ds, enforce_file_format=True)
    buf.seek(0)
    return buf


@pytest.mark.parametrize("implicit", [True, False])
@pytest.mark.usefixtures("pydicom_behaviour")
def test_rt_dose_code_sequences(implicit):
    # Future pydicom mode can reject pixel reads. Exercise the code sequences
    # separately so this check covers both dictionary behaviours.
    ds = pydicom.dcmread(_encoded(implicit))
    metadata = _dose_metadata(ds)
    assert metadata.units_code == ("Gy", "UCUM", None, "Gray")
    assert metadata.type_code.value == "131400"
    assert metadata.modifiers[0].meaning == metadata.intent.meaning == "Α"
    with pytest.raises(ValueError, match="one item"):
        _dose_metadata(pydicom.dcmread(_encoded(implicit, malformed=True)))


@pytest.mark.parametrize("implicit", [True, False])
@pytest.mark.parametrize("decimal", [True, False])
def test_encoded_dose_interpolation(implicit, decimal):
    buf = _encoded(implicit)
    old = pydicom.config.use_DS_decimal
    try:
        pydicom.config.DS_decimal(decimal)
        ds = pydicom.dcmread(buf)
        grid = pymedphys.dicom.dose_grid(ds)
        assert grid.dose_units_code.value == "Gy"
        assert grid.values[1, 2, 3] == pytest.approx(0.0033)
        actual = pymedphys.dicom.dicom_dose_interpolate(([2.5], [-196], [109]), ds)
        assert actual.item() == pytest.approx(0.0033)
        frames = pymedphys.dicom.dicom_dose_interpolate(
            (ds.GridFrameOffsetVector, [-200.0], [100.0]), ds
        )
        np.testing.assert_allclose(frames, [[[0.0]], [[0.002]], [[0.004]]])
        alternate = ds.GridFrameOffsetVector[::2]
        for offsets in (alternate, tuple(alternate)):
            selected = pymedphys.dicom.dicom_dose_interpolate(
                (offsets, [-200.0], [100.0]), ds
            )
            np.testing.assert_allclose(selected, [[[0.0]], [[0.004]]])
        _, writable = pymedphys.dicom.zyx_and_dose_from_dataset(ds)
        assert writable.flags.writeable
        if decimal:
            assert isinstance(writable[1, 2, 3], Decimal)
    finally:
        pydicom.config.DS_decimal(old)


def test_interpolation_accepts_a_range():
    ds = rtdose("HFS", position=(100.0, -200.0, 0.0))
    row = pymedphys.dicom.dicom_dose_interpolate(
        ([0.0], [-200.0], range(100, 113, 3)), ds
    )
    np.testing.assert_allclose(row, [[[0.0, 0.0001, 0.0002, 0.0003, 0.0004]]])


@pytest.mark.parametrize(
    "vector",
    [
        [True, False],
        [True, 302.5],
        np.array([False, True]),
        np.ma.array([300.0, 302.5], mask=[False, True]),
        pydicom.multival.MultiValue(lambda item: item, [True, 302.5]),
    ],
)
def test_interpolation_rejects_boolean_or_masked_coordinates(vector):
    with pytest.raises(TypeError):
        pymedphys.dicom.dicom_dose_interpolate((vector, [-196], [109]), rtdose("HFS"))


def test_dose_system_is_already_stated():
    grid = pymedphys.dicom.dose_grid(rtdose("HFS"))
    assert grid.with_coordinate_system(grid.coordinate_system) is grid
    assert grid.dose_units == "GY"
    with pytest.raises(ValueError):
        grid.with_coordinate_system("other")


def _surface_plan(gantry=0):
    point = pydicom.Dataset()
    point.SurfaceEntryPoint = [106, -200, 302.5]
    point.GantryAngle = gantry
    beam = pydicom.Dataset()
    beam.ControlPointSequence = [point]
    plan = pydicom.Dataset()
    plan.BeamSequence = [beam]
    return plan


@pytest.mark.parametrize("implicit", [True, False])
@pytest.mark.parametrize("orientation", ["HFS", "HFP"])
@pytest.mark.parametrize("sampler", ["depth_dose", "profile"])
def test_sampling_saved_orientation(read_with_ds_mode, implicit, orientation, sampler):
    plan = _surface_plan()
    ds = rtdose(orientation, pixel_values=261 + np.arange(60).reshape(3, 4, 5))
    ds.DoseGridScaling = "0.013"
    ds.file_meta.TransferSyntaxUID = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )
    ds.SOPClassUID = pydicom.uid.RTDoseStorage
    ds.SOPInstanceUID = "1.2.3.4"
    buf = BytesIO()
    ds.save_as(buf, enforce_file_format=True)
    buf.seek(0)
    dose = read_with_ds_mode(buf)
    assert (
        isinstance(dose.ImageOrientationPatient, np.ndarray)
        == pydicom.config.use_DS_numpy
    )

    def sample():
        if sampler == "depth_dose":
            return pymedphys.dicom.depth_dose([0], dose, plan)
        return pymedphys.dicom.profile([0], 0, "crossplane", dose, plan)

    if orientation == "HFP":
        with pytest.raises(ValueError, match="Patient position is not HFS"):
            sample()
    else:
        # At (106, -200, 302.5) mm the stored value is 261 + 20 * 1 + 2.
        assert sample().item() == pytest.approx(3.679)


@pytest.mark.parametrize("direction", ["inline", "inplane", "crossline", "crossplane"])
def test_profiles_follow_the_requested_patient_direction(direction):
    # The stored index is 20 * slice + 5 * row + column. At 3 mm depth
    # the row is 1.5 and the central point is slice 1, column 2.
    ds = rtdose("HFS")
    offsets = [2.5, -1.25, 0, -1.25]
    step = 20 / 2.5 if direction.startswith("in") else 1 / 3
    expected = 1e-4 * (29.5 + step * np.array(offsets))
    actual = pymedphys.dicom.profile(offsets, 3, direction, ds, _surface_plan())
    np.testing.assert_allclose(actual, expected)
    single = pymedphys.dicom.profile([0], 3, direction, ds, _surface_plan())
    assert single.shape == ()
    assert single.item() == pytest.approx(0.00295)


def test_depths_preserve_order_and_convert_dicom_decimals():
    ds = rtdose("HFS")
    plan = _surface_plan()
    depths = [pydicom.valuerep.DSdecimal(number) for number in ("6", "0", "1", "1")]
    actual = pymedphys.dicom.depth_dose(depths, ds, plan)
    np.testing.assert_allclose(actual, [0.0037, 0.0022, 0.00245, 0.00245])
    assert pymedphys.dicom.depth_dose([3], ds, plan).shape == ()
    assert pymedphys.dicom.depth_dose([], ds, plan).shape == (0,)


@pytest.mark.parametrize(
    "invalid, error",
    [
        ([0, True], TypeError),
        (np.ma.array([1.0], mask=[True]), TypeError),
        ([[1.0]], ValueError),
        ([float("nan")], ValueError),
        ([20.0], ValueError),
    ],
)
def test_dose_queries_reject_invalid_positions_before_sampling(invalid, error):
    ds = rtdose("HFS")
    plan = _surface_plan()
    with pytest.raises(error):
        pymedphys.dicom.depth_dose(invalid, ds, plan)
    with pytest.raises(error):
        pymedphys.dicom.profile(invalid, 3, "inline", ds, plan)


def test_dose_queries_keep_geometry_restrictions():
    with pytest.raises(ValueError):
        pymedphys.dicom.depth_dose([0], rtdose("HFP"), _surface_plan())
    with pytest.raises(ValueError, match="Gantry"):
        pymedphys.dicom.profile([0], 3, "inline", rtdose("HFS"), _surface_plan(90))


@pytest.mark.parametrize("decimal", [False, True])
def test_plan_distances_and_explicit_surface_give_same_queries(decimal):
    # HFS with the gantry at zero gives y = -100 + 900 - 1000 = -200 mm.
    ds = rtdose("HFS")
    plan = _surface_plan()
    beam = plan.BeamSequence[0]
    point = beam.ControlPointSequence[0]
    del point.SurfaceEntryPoint
    point.IsocenterPosition = [106, -100, 302.5]
    point.SourceToSurfaceDistance = 900
    beam.SourceAxisDistance = 1000
    plan.SOPClassUID = pydicom.uid.RTPlanStorage
    plan.SOPInstanceUID = "2.25.1"
    plan.file_meta = pydicom.dataset.FileMetaDataset()
    plan.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    buf = BytesIO()
    plan.save_as(buf, enforce_file_format=True)
    buf.seek(0)
    previous = pydicom.config.use_DS_decimal
    try:
        pydicom.config.DS_decimal(decimal)
        saved = pydicom.dcmread(buf)
        depths = pymedphys.dicom.depth_dose([0, 1], ds, saved)
        profile = pymedphys.dicom.profile([-3, 0, 3], 2, "crossline", ds, saved)
        saved.BeamSequence[0].ControlPointSequence[0].SurfaceEntryPoint = [
            "106",
            "-200",
            "302.5",
        ]
        np.testing.assert_array_equal(
            depths, pymedphys.dicom.depth_dose([0, 1], ds, saved)
        )
        np.testing.assert_array_equal(
            profile, pymedphys.dicom.profile([-3, 0, 3], 2, "crossline", ds, saved)
        )
    finally:
        pydicom.config.DS_decimal(previous)

    # 20 * slice + 5 * row + column, scaled by 1e-4 Gy.
    np.testing.assert_allclose(depths, [0.0022, 0.00245])
    np.testing.assert_allclose(profile, [0.0026, 0.0027, 0.0028])


@pytest.mark.parametrize(
    "keyword", ["FrameOfReferenceUID", "PatientID", "IssuerOfPatientID"]
)
def test_conflicting_patient_or_frame_identifiers_prevent_sampling(keyword):
    dose = rtdose("HFS")
    plan = _surface_plan()
    setattr(dose, keyword, "2.25.10")
    setattr(plan, keyword, "2.25.11")

    with pytest.raises(ValueError, match=keyword):
        pymedphys.dicom.depth_dose([0], dose, plan)
    with pytest.raises(ValueError, match=keyword):
        pymedphys.dicom.profile([0], 0, "inline", dose, plan)

    setattr(plan, keyword, "2.25.10")
    assert pymedphys.dicom.depth_dose([0], dose, plan).item() == pytest.approx(0.0022)


def test_surface_fallback_cannot_borrow_a_setup_source_distance():
    plan = _surface_plan()
    setup = _surface_plan().BeamSequence[0]
    setup.TreatmentDeliveryType = "SETUP"
    setup.SourceAxisDistance = 1000
    plan.BeamSequence.append(setup)
    for beam in plan.BeamSequence:
        first = beam.ControlPointSequence[0]
        del first.SurfaceEntryPoint
        first.IsocenterPosition = [106, -100, 302.5]
        first.SourceToSurfaceDistance = 900
    with pytest.raises(ValueError, match="SourceAxisDistance"):
        pymedphys.dicom.depth_dose([0], rtdose("HFS"), plan)


def _sampling_plans(tmp_path, *, rolled, omitted):
    # PS3.3 C.8.8.14.12. At roll atan(4/100), the IEC entrance vector
    # (-4, 0, 100) has horizontal component -4 cos(theta) + 100 sin(theta)
    # equal to zero after rotation. With no tilt the entrance is at x=0.
    x = -4 if rolled else 0
    treatment = _field(1, 0, 6, 15)
    setup = _field(2, 0, 6, 15)
    setup.TreatmentDeliveryType = "SETUP"
    for beam in (treatment, setup):
        beam.SourceAxisDistance = 1000
        first = beam.ControlPointSequence[0]
        first.IsocenterPosition = [0, 0, 0]
        first.TableTopRollAngle = math.degrees(math.atan(-x / 100))
        first.TableTopRollRotationDirection = "NONE"
        first.SourceToSurfaceDistance = pydicom.valuerep.format_number_as_ds(
            1000 - math.hypot(x, 100)
        )
        if beam.TreatmentDeliveryType != omitted:
            first.SurfaceEntryPoint = [x, -100, 0]

    plan = _plan_referencing((treatment, 20), (setup, 0))
    plan.SOPClassUID = pydicom.uid.RTPlanStorage
    plan.SOPInstanceUID = "2.25.1"
    plan.file_meta = pydicom.dataset.FileMetaDataset()
    plan.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    plan.save_as(tmp_path / "source.dcm", enforce_file_format=True)
    source = pydicom.dcmread(tmp_path / "source.dcm")
    written = pymedphys.Delivery.from_dicom(source).to_dicom(source)
    written.save_as(tmp_path / "written.dcm", enforce_file_format=True)
    return source, pydicom.dcmread(tmp_path / "written.dcm")


def _sampling_dose():
    # D(x) = 1 + 0.05 |x| Gy. Both the true entrance (-4, -100, 0) and
    # the vertical approximation (0, -sqrt(10016), 0) are inside this grid.
    shape = (2, 3, 5)
    return rtdose(
        "HFS",
        position=(-4, -101, 0),
        shape=shape,
        pixel_spacing=(1, 2),
        pixel_values=np.broadcast_to([12000, 11000, 10000, 11000, 12000], shape),
    )


@pytest.mark.parametrize("omitted", [None, "SETUP", "TREATMENT"])
@pytest.mark.usefixtures("pydicom_behaviour")
def test_a_rolled_table_precludes_vertical_sampling(tmp_path, omitted):
    dose = _sampling_dose()
    for plan in _sampling_plans(tmp_path, rolled=True, omitted=omitted):
        # Even an explicit entrance does not make patient y the depth axis.
        with pytest.raises(ValueError, match="TableTopRoll"):
            pymedphys.dicom.depth_dose([0], dose, plan)
        with pytest.raises(ValueError, match="TableTopRoll"):
            pymedphys.dicom.profile([0], 0, "crossplane", dose, plan)


@pytest.mark.parametrize("omitted", [None, "SETUP", "TREATMENT"])
def test_only_treatment_geometry_determines_the_sampling_surface(tmp_path, omitted):
    dose = _sampling_dose()
    for plan in _sampling_plans(tmp_path, rolled=False, omitted=omitted):
        treatment, setup = plan.BeamSequence
        # Neither the setup direction nor its entrance is a treatment datum.
        setup.ControlPointSequence[0].GantryAngle = 90
        if omitted != "SETUP":
            setup.ControlPointSequence[0].SurfaceEntryPoint = [-4, -100, 0]
        if omitted != "TREATMENT":
            del treatment.ControlPointSequence[0].SourceToSurfaceDistance
        assert pymedphys.dicom.depth_dose([0], dose, plan) == 1
        assert pymedphys.dicom.profile([0], 0, "crossplane", dose, plan) == 1


@pytest.mark.parametrize("keyword", ["GantryPitch", "TableTopPitch", "TableTopRoll"])
@pytest.mark.parametrize("motion", [False, True])
def test_tilt_and_rotation_during_treatment_are_unsupported(keyword, motion):
    plan = _surface_plan()
    points = plan.BeamSequence[0].ControlPointSequence
    points.append(pydicom.Dataset())
    if motion:
        setattr(points[0], f"{keyword}RotationDirection", "CW")
    else:
        setattr(points[-1], f"{keyword}Angle", -1.0)
    dose = rtdose("HFS")
    with pytest.raises(ValueError, match=keyword):
        pymedphys.dicom.depth_dose([1], dose, plan)
    with pytest.raises(ValueError, match=keyword):
        pymedphys.dicom.profile([0], 1, "inline", dose, plan)


def test_partial_treatment_points_cannot_trigger_a_plan_wide_fallback():
    plan = _surface_plan()
    plan.BeamSequence.append(_surface_plan().BeamSequence[0])
    for beam in plan.BeamSequence:
        beam.SourceAxisDistance = 1000
        point = beam.ControlPointSequence[0]
        point.IsocenterPosition = [106, -100, 302.5]
        point.SourceToSurfaceDistance = 901
    del plan.BeamSequence[1].ControlPointSequence[0].SurfaceEntryPoint
    with pytest.raises(ValueError, match="SurfaceEntryPoint"):
        pymedphys.dicom.depth_dose([0], rtdose("HFS"), plan)


def test_setup_only_plan_cannot_establish_a_treatment_surface():
    plan = _surface_plan()
    plan.BeamSequence[0].TreatmentDeliveryType = "SETUP"
    with pytest.raises(ValueError, match="treatment"):
        pymedphys.dicom.profile([0], 1, "inline", rtdose("HFS"), plan)


def test_use_the_patient_setup_of_the_treatment_beam():
    plan = _surface_plan()
    plan.PatientSetupSequence = [pydicom.Dataset(), pydicom.Dataset()]
    for number, position in enumerate(("HFP", "HFS")):
        setup = plan.PatientSetupSequence[number]
        setup.PatientSetupNumber = number + 1
        setup.PatientPosition = position
    beam = plan.BeamSequence[0]
    beam.ReferencedPatientSetupNumber = 2
    dose = rtdose("HFS")
    assert pymedphys.dicom.depth_dose([0], dose, plan) == pytest.approx(0.0022)

    for unsupported in (1, 3):
        beam.ReferencedPatientSetupNumber = unsupported
        with pytest.raises(ValueError, match="patient setup"):
            pymedphys.dicom.depth_dose([0], dose, plan)


@pytest.mark.parametrize("isocentre", [[109, -100, 302.5], [106, -100, 305]])
def test_explicit_surface_and_isocentre_must_share_a_vertical_axis(isocentre):
    plan = _surface_plan()
    plan.BeamSequence[0].ControlPointSequence[0].IsocenterPosition = isocentre
    with pytest.raises(ValueError, match="SurfaceEntryPoint"):
        pymedphys.dicom.profile([0], 1, "inline", rtdose("HFS"), plan)


@pytest.mark.parametrize("distance", [0, -1])
def test_nonpositive_source_distances_cannot_define_a_surface(distance):
    plan = _surface_plan()
    beam = plan.BeamSequence[0]
    beam.SourceAxisDistance = 1000
    point = beam.ControlPointSequence[0]
    del point.SurfaceEntryPoint
    point.IsocenterPosition = [106, 800, 302.5]
    point.SourceToSurfaceDistance = distance
    with pytest.raises(ValueError, match="Source distances"):
        pymedphys.dicom.depth_dose([1], rtdose("HFS"), plan)


def test_vertical_source_distances_cannot_contradict_an_explicit_surface(tmp_path):
    for plan in _sampling_plans(tmp_path, rolled=False, omitted="SETUP"):
        plan.BeamSequence[0].ControlPointSequence[0].SourceToSurfaceDistance = 904
        with pytest.raises(ValueError, match="SurfaceEntryPoint"):
            pymedphys.dicom.depth_dose([0], _sampling_dose(), plan)
        with pytest.raises(ValueError, match="SurfaceEntryPoint"):
            pymedphys.dicom.profile([0], 0, "crossplane", _sampling_dose(), plan)


def test_sampling_requires_agreement_even_when_ssd_may_have_been_rounded():
    plan = _surface_plan()
    beam = plan.BeamSequence[0]
    beam.SourceAxisDistance = 1000
    point = beam.ControlPointSequence[0]
    point.IsocenterPosition = [0, 0, 0]
    point.SurfaceEntryPoint = [0, -100.04, 0]
    point.SourceToSurfaceDistance = "900.0"
    shape = (2, 3, 4)
    dose = rtdose(
        "HFS",
        position=(-1, -101, 0),
        shape=shape,
        pixel_spacing=(1, 1),
        pixel_values=np.broadcast_to([[10000], [11000], [12000]], shape),
    )
    with pytest.raises(ValueError, match="SurfaceEntryPoint.*rounding"):
        pymedphys.dicom.depth_dose([0], dose, plan)
    with pytest.raises(ValueError, match="SurfaceEntryPoint.*rounding"):
        pymedphys.dicom.profile([0], 0, "crossplane", dose, plan)

    # The confirmed entrance is 0.96 mm beyond the first row at -101 mm.
    # At 0.1 Gy/mm the dose there is 1 + 0.96 * 0.1 = 1.096 Gy.
    point.SourceToSurfaceDistance = "899.96"
    assert pymedphys.dicom.depth_dose([0], dose, plan) == pytest.approx(1.096)
    assert pymedphys.dicom.profile([0], 0, "crossplane", dose, plan) == pytest.approx(
        1.096
    )


def test_context_independent_treatment_entrance(tmp_path):
    from decimal import localcontext

    dose = _sampling_dose()
    dose.ImagePositionPatient = [-4, -100.1, 0]
    for plan in _sampling_plans(tmp_path, rolled=False, omitted="SETUP"):
        first = plan.BeamSequence[0].ControlPointSequence[0]
        first.SourceToSurfaceDistance = 899.6
        with localcontext(prec=3):
            with pytest.raises(ValueError, match="SurfaceEntryPoint"):
                pymedphys.dicom.depth_dose([0], dose, plan)
            with pytest.raises(ValueError, match="SurfaceEntryPoint"):
                pymedphys.dicom.profile([0], 0, "crossplane", dose, plan)
        # 0.1 + 899.8 - 1000 is exactly the first sample at -100.1 mm.
        first.IsocenterPosition = [0, 0.1, 0]
        first.SourceToSurfaceDistance = 899.8
        first.SurfaceEntryPoint = [0, -100.1, 0]
        for explicit in (True, False):
            if not explicit:
                del first.SurfaceEntryPoint
            assert pymedphys.dicom.depth_dose([0], dose, plan) == 1
            assert pymedphys.dicom.profile([0], 0, "crossplane", dose, plan) == 1


@pytest.mark.parametrize("implicit", [False, True])
def test_grid_scaling_is_independent_of_decimal_precision(implicit):
    from decimal import localcontext

    inputs = [_encoded(implicit), _encoded(implicit)]
    previous = pydicom.config.use_DS_decimal
    try:
        pydicom.config.DS_decimal(True)
        grids = []
        for count, stream in zip((10451, 10800), inputs, strict=True):
            ds = pydicom.dcmread(stream)
            ds.PixelData = np.full((3, 4, 5), count, dtype="<u4").tobytes()
            assert isinstance(ds.DoseGridScaling, Decimal)
            with localcontext(prec=3):
                grids.append(pymedphys.dicom.dose_grid(ds))
        result = pymedphys.gamma(*grids, 3, 2, gamma_cap=2, interpolator="scipy")
        # Each field is constant, so the exact minimum has zero separation.
        assert result.counts.passed == 0
        assert result.counts.analysed == 60
        np.testing.assert_allclose(result.values, 349 / (0.03 * 10451), rtol=1e-13)
    finally:
        pydicom.config.DS_decimal(previous)


def test_multiple_stored_planes_require_a_declared_count():
    ds = rtdose("HFS")
    del ds.NumberOfFrames
    with pytest.raises(ValueError, match="NumberOfFrames"):
        pymedphys.dicom.dose_grid(ds)


@pytest.mark.parametrize("implicit", [True, False])
@pytest.mark.parametrize("profile", [True, False])
def test_sampling_cannot_lose_an_inconsistent_middle_point(tmp_path, implicit, profile):
    from pymedphys.tests.delivery.test_from_dicom import _beam

    beam = _beam(1, 0, [0, 0.5, 1], 1)
    for point, x in zip(beam.ControlPointSequence, [106, 116, 106], strict=True):
        point.SurfaceEntryPoint = [x, -200, 302.5]
    plan = _plan_referencing((beam, 20))
    plan.SOPClassUID = pydicom.uid.RTPlanStorage
    plan.SOPInstanceUID = "2.25.2"
    plan.file_meta = pydicom.dataset.FileMetaDataset()
    plan.file_meta.TransferSyntaxUID = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )

    def sample():
        path = tmp_path / "plan.dcm"
        plan.save_as(path, enforce_file_format=True)
        saved = pydicom.dcmread(path)
        if profile:
            return pymedphys.dicom.profile([0], 3, "inline", rtdose("HFS"), saved)
        return pymedphys.dicom.depth_dose([3], rtdose("HFS"), saved)

    with pytest.raises(ValueError, match="SurfaceEntryPoint"):
        sample()
    del beam.ControlPointSequence[1]
    with pytest.raises(ValueError, match="NumberOfControlPoints"):
        sample()
    beam.NumberOfControlPoints = 2
    with pytest.raises(ValueError, match="indices"):
        sample()
    beam.ControlPointSequence[-1].ControlPointIndex = 1
    np.testing.assert_allclose(sample(), 0.00295, atol=1e-14, rtol=0)
