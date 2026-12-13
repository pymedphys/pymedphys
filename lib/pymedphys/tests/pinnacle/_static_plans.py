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


def _check_prescription_marker(structure, native, point_name):
    names = {roi.ROINumber: roi.ROIName for roi in structure.StructureSetROISequence}
    markers = {
        roi.ReferencedROINumber
        for roi in structure.RTROIObservationsSequence
        if roi.RTROIInterpretedType == "MARKER"
    }
    candidates = [
        contour.ContourData
        for roi in structure.ROIContourSequence
        if roi.ReferencedROINumber in markers
        and (point_name is None or names[roi.ReferencedROINumber] == point_name)
        for contour in roi.ContourSequence
        if contour.ContourGeometricType == "POINT"
    ]
    if point_name is not None:
        assert len(candidates) == 1
    # Native points round to 0.000001 cm and the vendor DICOM rounds to
    # 0.00001 mm. Half a unit in each representation gives 0.00001 mm.
    assert any(
        np.allclose(xyz, native.BeamDoseSpecificationPoint, atol=1e-5, rtol=0)
        for xyz in candidates
    )


def assert_static_plan(actual, reference, structure, sources=None):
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
        assert "BeamDoseSpecificationPoint" not in item
        assert "ReferencedDoseReferenceUID" not in item
        assert (
            actual.ReferencedStructureSetSequence[0].ReferencedSOPInstanceUID
            == structure.SOPInstanceUID
        )
        name = None if sources is None else sources[i]["PrescriptionPointName"]
        _check_prescription_marker(structure, native, name)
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
