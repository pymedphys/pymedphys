# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2025-2026 Matthew Ward
# Copyright (C) 2019 South Western Sydney Local Health District,
# University of New South Wales

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Independent comparison of a reconstructed Dynamic Arc with the vendor RT Plan."""

from pymedphys._imports import numpy as np


def _devices(control_point):
    return {
        item.RTBeamLimitingDeviceType: np.array(item.LeafJawPositions, dtype=float)
        for item in control_point.BeamLimitingDevicePositionSequence
    }


def assert_dynamic_arc_plan(actual, reference):
    """Compare every control point of the arc with the native DICOM.

    Checks all gantry angles, all gantry intervals and every jaw and leaf
    position after the bank and row mapping.
    """
    (group,) = actual.FractionGroupSequence
    (native_group,) = reference.FractionGroupSequence
    assert group.NumberOfFractionsPlanned == native_group.NumberOfFractionsPlanned
    (item,) = group.ReferencedBeamSequence
    (native_item,) = native_group.ReferencedBeamSequence
    assert item.BeamMeterset == native_item.BeamMeterset == 544
    assert "BeamDoseSpecificationPoint" not in item
    assert "ReferencedDoseReferenceUID" not in item
    assert "DoseReferenceSequence" not in actual

    (beam,) = actual.BeamSequence
    (native,) = reference.BeamSequence
    assert beam.BeamType == native.BeamType == "DYNAMIC"
    assert beam.NumberOfControlPoints == native.NumberOfControlPoints == 180
    assert beam.FinalCumulativeMetersetWeight == native.FinalCumulativeMetersetWeight
    assert beam.SourceAxisDistance == native.SourceAxisDistance
    assert beam.TreatmentMachineName == native.TreatmentMachineName
    for device, native_device in zip(
        beam.BeamLimitingDeviceSequence, native.BeamLimitingDeviceSequence, strict=True
    ):
        assert device.RTBeamLimitingDeviceType == native_device.RTBeamLimitingDeviceType
        assert device.NumberOfLeafJawPairs == native_device.NumberOfLeafJawPairs
        assert list(device.get("LeafPositionBoundaries", [])) == list(
            native_device.get("LeafPositionBoundaries", [])
        )

    points = list(beam.ControlPointSequence)
    native_points = list(native.ControlPointSequence)
    assert len(points) == len(native_points) == 180

    # 180 gantry angles
    angles = np.array([float(cp.GantryAngle) for cp in points])
    native_angles = np.array([float(cp.GantryAngle) for cp in native_points])
    np.testing.assert_allclose(angles, native_angles, atol=1e-9, rtol=0)
    # 179 intervals, each with its direction
    assert len(np.diff(angles)) == 179
    np.testing.assert_allclose(
        np.diff(angles) % 360, np.diff(native_angles) % 360, atol=1e-9, rtol=0
    )
    assert [cp.GantryRotationDirection for cp in points] == [
        cp.GantryRotationDirection for cp in native_points
    ]

    leaf_count = 0
    for index, (cp, native_cp) in enumerate(zip(points, native_points, strict=True)):
        assert cp.ControlPointIndex == native_cp.ControlPointIndex == index
        assert "SourceToSurfaceDistance" not in cp
        assert "ReferencedDoseReferenceSequence" not in cp
        devices, native_devices = _devices(cp), _devices(native_cp)
        assert list(devices) == list(native_devices) == ["ASYMX", "ASYMY", "MLCX"]
        for name in devices:
            np.testing.assert_array_equal(devices[name], native_devices[name])
        leaf_count += len(devices["MLCX"])
        # Pinnacle rounds weights to six digits, but the vendor DICOM comes
        # from unrounded weights: the last digit may differ.
        assert (
            abs(
                float(cp.CumulativeMetersetWeight)
                - float(native_cp.CumulativeMetersetWeight)
            )
            <= 1e-6 + 1e-12
        )
    assert leaf_count == 28_800

    # The point whose prefix lies at a rounding boundary matches exactly.
    assert (
        points[80].CumulativeMetersetWeight
        == native_points[80].CumulativeMetersetWeight
    )
    assert points[0].CumulativeMetersetWeight == 0
    assert points[-1].CumulativeMetersetWeight == 1

    first, native_first = points[0], native_points[0]
    for name in (
        "NominalBeamEnergy",
        "DoseRateSet",
        "BeamLimitingDeviceAngle",
        "PatientSupportAngle",
        "BeamLimitingDeviceRotationDirection",
        "PatientSupportRotationDirection",
    ):
        assert getattr(first, name) == getattr(native_first, name), name
    np.testing.assert_allclose(
        first.IsocenterPosition, native_first.IsocenterPosition, atol=1e-5, rtol=0
    )
