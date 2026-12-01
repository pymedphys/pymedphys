# Copyright (C) 2026 Marchant Van der Walt

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Conversion of IEC 61217 angles, from 0 up to 360, to bipolar angles.

A bipolar angle lies between -180 and 180: an IEC angle above 180 becomes the
angle minus 360, and an IEC angle of exactly 180 becomes 180 or -180, taking
its sign from its nearest neighbour at another angle. Its magnitude stays 180:
a nearest neighbour at 0 gives no sign, and the angle stays 180.
"""

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom
from pymedphys._imports import pytest

import pymedphys
from pymedphys._utilities.transforms import convert_IEC_angle_to_bipolar


@pytest.mark.parametrize(
    "iec, bipolar",
    [
        ([350.0, 10.0], [-10.0, 10.0]),
        ([176.0, 178.0, 180.0], [176.0, 178.0, 180.0]),
        ([180.0, 182.0, 184.0], [-180.0, -178.0, -176.0]),
        ([180.0, 180.0], [180.0, 180.0]),
        # A nearest neighbour at 0 gives no sign, so 180 stays 180. It became 0.
        ([0.0, 180.0], [0.0, 180.0]),
        ([180.0, 0.0], [180.0, 0.0]),
        ([180.0, 360.0], [180.0, 0.0]),
        ([180.0, 180.0, 0.0], [180.0, 180.0, 0.0]),
    ],
)
def test_convert_iec_angle_to_bipolar(iec, bipolar):
    converted = convert_IEC_angle_to_bipolar(np.array(iec))

    assert np.array_equal(converted, bipolar)


@pytest.mark.parametrize(
    "iec",
    [
        [170.0, 180.0, 190.0],
        # Two nearest neighbours at the same distance, one at 0 and one not,
        # leave the angle ambiguous, as before.
        [90.0, 180.0, 0.0],
        [0.0, 180.0, 270.0],
        [0.0, 180.0, 180.0, 180.0, 90.0],
    ],
)
def test_ambiguous_angles_raise(iec):
    with pytest.raises(ValueError, match="180 or"):
        convert_IEC_angle_to_bipolar(np.array(iec))


def _two_control_point_arc(start, stop):

    mlc_device = pydicom.Dataset()
    mlc_device.RTBeamLimitingDeviceType = "MLCX"
    mlc_device.NumberOfLeafJawPairs = 2
    mlc_device.LeafPositionBoundaries = [-10.0, 0.0, 10.0]
    jaw_device = pydicom.Dataset()
    jaw_device.RTBeamLimitingDeviceType = "ASYMY"

    mlc = pydicom.Dataset()
    mlc.RTBeamLimitingDeviceType = "MLCX"
    mlc.LeafJawPositions = [-5.0, -5.0, 5.0, 5.0]
    jaw = pydicom.Dataset()
    jaw.RTBeamLimitingDeviceType = "ASYMY"
    jaw.LeafJawPositions = [-10.0, 10.0]

    first = pydicom.Dataset()
    first.GantryAngle = start
    # Equal end angles with CW would describe a full turn (PS3.3 C.8.8.14.8).
    first.GantryRotationDirection = "NONE" if start == stop else "CW"
    first.BeamLimitingDeviceAngle = 0.0
    first.CumulativeMetersetWeight = 0.0
    first.BeamLimitingDevicePositionSequence = [mlc, jaw]
    last = pydicom.Dataset()
    last.GantryAngle = stop
    last.CumulativeMetersetWeight = 1.0

    beam = pydicom.Dataset()
    beam.BeamNumber = 1
    beam.FinalCumulativeMetersetWeight = 1.0
    beam.BeamLimitingDeviceSequence = [mlc_device, jaw_device]
    beam.ControlPointSequence = [first, last]

    referenced_beam = pydicom.Dataset()
    referenced_beam.ReferencedBeamNumber = 1
    referenced_beam.BeamMeterset = 100.0
    fraction_group = pydicom.Dataset()
    fraction_group.FractionGroupNumber = 1
    fraction_group.ReferencedBeamSequence = [referenced_beam]

    plan = pydicom.Dataset()
    plan.BeamSequence = [beam]
    plan.FractionGroupSequence = [fraction_group]

    return plan


@pytest.mark.pydicom
def test_half_arc_from_dicom_keeps_its_stop_angle():
    # A half arc from 0 to 180 was read as a static beam at gantry 0.
    delivery = pymedphys.Delivery.from_dicom(_two_control_point_arc(0.0, 180.0))

    assert np.array_equal(delivery.gantry, [0.0, 180.0])


@pytest.mark.pydicom
def test_collimator_from_dicom_keeps_180():
    plan = _two_control_point_arc(90.0, 90.0)
    plan.BeamSequence[0].ControlPointSequence[1].BeamLimitingDeviceAngle = 180.0

    delivery = pymedphys.Delivery.from_dicom(plan)

    assert np.array_equal(delivery.collimator, [0.0, 180.0])


@pytest.mark.pydicom
def test_to_dicom_refuses_a_half_arc_template():
    # Taken for a static beam at gantry 0, a half arc in a template passed the
    # check for one gantry angle per beam, which Delivery.to_dicom shares with
    # pymedphys.dicom.depth_dose and pymedphys.dicom.profile.
    delivery = pymedphys.Delivery.from_dicom(_two_control_point_arc(0.0, 0.0))

    with pytest.raises(ValueError, match="Only a single gantry angle per beam"):
        delivery.to_dicom(_two_control_point_arc(0.0, 180.0))


def _static_tel_segment(gantry, monitor_units):
    leaf_rows = "\n".join([",".join(["0.00"] * 10)] * 16)
    flag_rows = "\n".join([",".join(["2"] * 6)] * 13)

    return "\n".join(
        [
            leaf_rows,
            flag_rows,
            "2,2",
            f"0.0,{gantry:.1f}",
            "0.0",
            "0.0,0.0,0.0,0.0",
            f"{monitor_units:.1f},0.0,0.0,0.0",
            "0.0,10.0,0.0,0.0",
        ]
    )


def test_monaco_beam_at_180_after_one_at_0(tmp_path):
    # Monaco's static beams are converted together, so the second beam of this
    # AP/PA pair, whose nearest segment at another angle is in the beam at 0,
    # read as 0.
    tel_path = tmp_path / "tel.1"
    tel_path.write_text(
        "\n".join([_static_tel_segment(0.0, 50.0), _static_tel_segment(180.0, 50.0)]),
        encoding="utf-8",
    )

    delivery = pymedphys.Delivery.from_monaco(tel_path)

    assert np.array_equal(delivery.gantry, [0.0, 0.0, 180.0, 180.0])
