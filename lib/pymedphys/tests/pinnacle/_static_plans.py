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


"""Independent comparisons of reconstructed and vendor RT Plans."""

from decimal import Decimal

from pymedphys._imports import numpy as np


def assert_static_plan(actual, reference, sources=None):
    """Compare all supported static beam apertures with the native DICOM."""
    (group,) = actual.FractionGroupSequence
    (native_group,) = reference.FractionGroupSequence
    assert group.NumberOfFractionsPlanned == native_group.NumberOfFractionsPlanned
    for i, (item, native) in enumerate(
        zip(
            group.ReferencedBeamSequence,
            native_group.ReferencedBeamSequence,
            strict=True,
        )
    ):
        assert item.BeamMeterset == native.BeamMeterset
        if sources is None:
            assert item.BeamDose == native.BeamDose
        else:
            prescription_cgy = sources[i]["MonitorUnitInfo"]["PrescriptionDose"]
            assert Decimal(str(item.BeamDose)) == Decimal(str(prescription_cgy)) / 100
        # The reference rounds points to 0.00001 mm and native point
        # coordinates to 0.000001 cm. Compare at their combined precision.
        np.testing.assert_allclose(
            item.BeamDoseSpecificationPoint,
            native.BeamDoseSpecificationPoint,
            atol=1e-5,
            rtol=0,
        )
    for beam, original in zip(actual.BeamSequence, reference.BeamSequence, strict=True):
        assert beam.BeamType == original.BeamType == "STATIC"
        first, last = beam.ControlPointSequence
        expected, end = original.ControlPointSequence
        assert first.CumulativeMetersetWeight == expected.CumulativeMetersetWeight == 0
        assert last.CumulativeMetersetWeight == end.CumulativeMetersetWeight == 1
        assert "ReferencedDoseReferenceSequence" not in first
        assert "ReferencedDoseReferenceSequence" not in last
        for name in (
            "NominalBeamEnergy",
            "DoseRateSet",
            "GantryAngle",
            "BeamLimitingDeviceAngle",
            "PatientSupportAngle",
            "SourceToSurfaceDistance",
        ):
            assert getattr(first, name) == getattr(expected, name)
        np.testing.assert_allclose(
            first.IsocenterPosition, expected.IsocenterPosition, atol=1e-5, rtol=0
        )
        for device, native in zip(
            beam.BeamLimitingDeviceSequence,
            original.BeamLimitingDeviceSequence,
            strict=True,
        ):
            assert device.NumberOfLeafJawPairs == native.NumberOfLeafJawPairs
            assert list(device.get("LeafPositionBoundaries", [])) == list(
                native.get("LeafPositionBoundaries", [])
            )
        for device, native in zip(
            first.BeamLimitingDevicePositionSequence,
            expected.BeamLimitingDevicePositionSequence,
            strict=True,
        ):
            # The vendor may use ASYMX or ASYMY even on symmetric fields.
            assert (
                device.RTBeamLimitingDeviceType
                == native.RTBeamLimitingDeviceType.removeprefix("ASYM")
            )
            assert device.LeafJawPositions == native.LeafJawPositions
