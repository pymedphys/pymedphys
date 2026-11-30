# Copyright (C) 2026 Chen-Yang Su

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Gantry-angle masking across the +/-180 degree wraparound boundary."""

import subprocess
import sys
import textwrap

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys


def _simple_beam_delivery(gantry_angles, mu):
    """Build an 80-leaf-pair delivery with a fixed rectangular MLC opening."""
    n_cp = len(gantry_angles)
    collimator = np.zeros(n_cp)
    mlc = np.zeros((n_cp, 80, 2))
    mlc[:, 35:45, 0] = 20.0
    mlc[:, 35:45, 1] = 20.0
    jaw = np.full((n_cp, 2), 50.0)
    return pymedphys.Delivery(mu, gantry_angles, collimator, mlc, jaw)


def _item(**elements):
    item = pydicom.Dataset()
    for keyword, value in elements.items():
        setattr(item, keyword, value)
    return item


def _plan_for_beams(
    metersets,
    gantry_angles=(0.0, 180.0),
    beam_numbers=None,
    fraction_group_number=1,
    n_leaf_pairs=4,
):
    """Return a step-and-shoot RT Plan with matching leaf-pair geometry."""
    if beam_numbers is None:
        beam_numbers = tuple(range(1, len(gantry_angles) + 1))

    jaw = [-50.0, 60.0]
    if n_leaf_pairs == 4:
        first_mlc = [-5.0, -6.0, -7.0, -8.0, 5.0, 6.0, 7.0, 8.0]
        second_mlc = [-15.0, -16.0, -17.0, -18.0, 15.0, 16.0, 17.0, 18.0]
        leaf_boundaries = [-20.0, -10.0, 0.0, 10.0, 20.0]
    else:
        first_mlc = [-10.0] * n_leaf_pairs + [10.0] * n_leaf_pairs
        second_mlc = [-20.0] * n_leaf_pairs + [20.0] * n_leaf_pairs
        leaf_boundaries = np.linspace(
            -2.5 * n_leaf_pairs, 2.5 * n_leaf_pairs, n_leaf_pairs + 1
        ).tolist()

    control_point_specs = [
        (0.0, first_mlc),
        (0.5, first_mlc),
        (0.5, second_mlc),
        (1.0, second_mlc),
    ]
    beams = []
    for beam_number, gantry_angle in zip(beam_numbers, gantry_angles, strict=True):
        control_points = []
        for index, (weight, mlc) in enumerate(control_point_specs):
            cp = _item(
                ControlPointIndex=index,
                CumulativeMetersetWeight=weight,
                BeamLimitingDevicePositionSequence=[
                    _item(RTBeamLimitingDeviceType="ASYMY", LeafJawPositions=jaw),
                    _item(RTBeamLimitingDeviceType="MLCX", LeafJawPositions=mlc),
                ],
            )
            if index == 0:
                cp.GantryAngle = gantry_angle
                cp.BeamLimitingDeviceAngle = 0.0
            control_points.append(cp)

        beams.append(
            _item(
                BeamNumber=beam_number,
                FinalCumulativeMetersetWeight=1.0,
                NumberOfControlPoints=len(control_points),
                ControlPointSequence=control_points,
                BeamLimitingDeviceSequence=[
                    _item(RTBeamLimitingDeviceType="ASYMY", NumberOfLeafJawPairs=1),
                    _item(
                        RTBeamLimitingDeviceType="MLCX",
                        NumberOfLeafJawPairs=n_leaf_pairs,
                        LeafPositionBoundaries=leaf_boundaries,
                    ),
                ],
            )
        )

    referenced_beams = [
        _item(ReferencedBeamNumber=beam_number, BeamMeterset=meterset)
        for beam_number, meterset in zip(beam_numbers, metersets, strict=True)
    ]

    return _item(
        BeamSequence=beams,
        FractionGroupSequence=[
            _item(
                FractionGroupNumber=fraction_group_number,
                NumberOfBeams=len(beams),
                ReferencedBeamSequence=referenced_beams,
            )
        ],
    )


def _multi_group_plan(groups, n_leaf_pairs=4):
    """Build a template containing multiple fraction groups.

    Each entry in ``groups`` is ``(metersets, gantry_angles)``.
    """
    beam_sequence = []
    fraction_groups = []
    next_beam_number = 1
    for fg_number, (metersets, gantry_angles) in enumerate(groups, start=1):
        beam_numbers = tuple(
            range(next_beam_number, next_beam_number + len(gantry_angles))
        )
        next_beam_number += len(gantry_angles)
        plan = _plan_for_beams(
            metersets=metersets,
            gantry_angles=gantry_angles,
            beam_numbers=beam_numbers,
            fraction_group_number=fg_number,
            n_leaf_pairs=n_leaf_pairs,
        )
        beam_sequence.extend(plan.BeamSequence)
        fraction_groups.extend(plan.FractionGroupSequence)

    return _item(BeamSequence=beam_sequence, FractionGroupSequence=fraction_groups)


@pytest.mark.parametrize("pa_target", [180.0, -180.0])
@pytest.mark.parametrize(
    "pa_measured",
    [
        [179.9, -179.9],
        [-179.9, 179.9],
        [179.9, -179.9, 179.9],
    ],
)
def test_metersetmap_handles_gantry_crossing_180_boundary(pa_target, pa_measured):
    n_pa = len(pa_measured)
    mu = np.concatenate(([0.0, 10.0], np.linspace(10.0, 25.0, n_pa)))
    gantry = np.concatenate(([0.0, 0.1], pa_measured))

    delivery = _simple_beam_delivery(gantry, mu)
    reference_pa = _simple_beam_delivery(np.zeros(n_pa), np.linspace(0.0, 15.0, n_pa))

    ap_map, pa_map = delivery.metersetmap(gantry_angles=[0.0, pa_target])
    expected_pa_map = reference_pa.metersetmap(gantry_angles=[0.0])

    np.testing.assert_allclose(pa_map, expected_pa_map)
    assert np.max(ap_map) > 0


@pytest.mark.parametrize(
    ("pa_gantry", "expected_angles", "expected_directions"),
    [
        # Recorded as -179.9 degrees, written as IEC 180.1 degrees.
        (
            [-179.9, -179.9, -179.9, -179.9],
            [180.1, 180.1, 180.1, 180.1],
            ["NONE", "NONE", "NONE", "NONE"],
        ),
        # Moving clockwise from IEC 180.1 to 180.5 degrees without crossing 180.
        (
            [-179.9, -179.9, -179.5, -179.5],
            [180.1, 180.1, 180.5, 180.5],
            ["NONE", "CW", "NONE", "NONE"],
        ),
    ],
)
def test_to_dicom_writes_beam_recorded_past_180_degrees(
    pa_gantry, expected_angles, expected_directions
):
    template = _plan_for_beams(metersets=[100.0, 50.0])
    delivered = pymedphys.Delivery.from_dicom(_plan_for_beams(metersets=[80.0, 40.0]))
    pa_delivery = pymedphys.Delivery(
        delivered.monitor_units,
        np.concatenate(([0.0, 0.0, 0.1, 0.1], pa_gantry)),
        delivered.collimator,
        delivered.mlc,
        delivered.jaw,
    )

    written = pa_delivery.to_dicom(template)

    referenced = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [80.0, 40.0]

    pa_beam = written.BeamSequence[1]
    pa_angles = [float(cp.GantryAngle) for cp in pa_beam.ControlPointSequence]
    pa_directions = [cp.GantryRotationDirection for cp in pa_beam.ControlPointSequence]
    np.testing.assert_allclose(pa_angles, expected_angles)
    assert pa_directions == expected_directions

    read_back = pymedphys.Delivery.from_dicom(written)
    np.testing.assert_allclose(read_back.gantry[4:], pa_gantry)
    np.testing.assert_allclose(read_back.monitor_units, delivered.monitor_units)


@pytest.mark.parametrize(
    ("gantry", "mu"),
    [
        # Clockwise across 180 degrees between equal-MU control points.
        ([179.9, 179.9, -179.9, -179.9], [0.0, 20.0, 20.0, 40.0]),
        # Clockwise across 180 degrees while irradiating.
        ([179.9, -179.9, -179.9, -179.9], [0.0, 20.0, 20.0, 40.0]),
        # Counter-clockwise across 180 degrees.
        ([-179.9, -179.9, 179.9, 179.9], [0.0, 20.0, 20.0, 40.0]),
        # Through exactly 180 degrees.
        ([179.9, 180.0, -179.9], [0.0, 20.0, 40.0]),
        # Stationary at IEC 180 degrees, recorded as +180 then -180.
        ([180.0, 180.0, -180.0, -180.0], [0.0, 20.0, 20.0, 40.0]),
        # Beam-off reversal whose middle sample the filter drops.
        ([180.0, 180.0, 178.0, -180.0, -180.0], [0.0, 20.0, 20.0, 20.0, 40.0]),
        # Beam-off rewind from IEC 177.2 via 90, 0 and 270 to 182.8 degrees.
        (
            [177.2, 177.2, 90.0, 0.0, -90.0, -177.2, -177.2],
            [0.0, 20.0, 20.0, 20.0, 20.0, 20.0, 40.0],
        ),
    ],
)
def test_to_dicom_rejects_beam_crossing_180_degrees(gantry, mu):
    template = _plan_for_beams(
        metersets=[40.0], gantry_angles=(180.0,), n_leaf_pairs=80
    )
    delivery = _simple_beam_delivery(np.array(gantry), np.array(mu))

    with pytest.raises(ValueError, match="crosses 180 degrees"):
        delivery.to_dicom(template)


def test_to_dicom_selects_and_exports_neighbouring_beams_across_180_boundary():
    delivered = pymedphys.Delivery.from_dicom(
        _plan_for_beams(metersets=[80.0, 40.0], gantry_angles=(179.0, 181.0))
    )
    template = _multi_group_plan(
        [
            ([80.0, 40.0], (179.0, 181.0)),
            ([40.0, 20.0], (179.0, 181.0)),
        ]
    )

    written = delivered.to_dicom(template)

    (fraction_group,) = written.FractionGroupSequence
    assert fraction_group.FractionGroupNumber == 1
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2]
    referenced = fraction_group.ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [80.0, 40.0]
    for beam, gantry_angle in zip(written.BeamSequence, [179.0, 181.0], strict=True):
        control_points = beam.ControlPointSequence
        assert [float(cp.GantryAngle) for cp in control_points] == [gantry_angle] * 4
        assert [float(cp.CumulativeMetersetWeight) for cp in control_points] == [
            0.0,
            0.5,
            0.5,
            1.0,
        ]


def test_metersetmap_keeps_neighbouring_beams_across_180_boundary_separate():
    # Fixed beams at IEC 179 and 181 degrees (bipolar 179 and -179 degrees),
    # 80 MU then 40 MU, selected at the default 3 degree tolerance.
    delivery = _simple_beam_delivery(
        np.array([179.0, 179.0, -179.0, -179.0]), np.array([0.0, 80.0, 80.0, 120.0])
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=[179.0, -179.0])

    expected_first = _simple_beam_delivery(np.zeros(2), np.array([0.0, 80.0]))
    expected_second = _simple_beam_delivery(np.zeros(2), np.array([0.0, 40.0]))
    np.testing.assert_allclose(first_map, expected_first.metersetmap())
    np.testing.assert_allclose(second_map, expected_second.metersetmap())


def test_to_dicom_rejects_competing_subset_fraction_group():
    # Delivery has three beams at IEC 0, 90, and 179 degrees (40, 25, 20 MU).
    # Candidate group 2 (0 and 181 degrees expecting 40 and 20 MU) covers only
    # a subset of the delivery and must be rejected so group 1 is selected.
    delivery = _simple_beam_delivery(
        np.array([0.0, 0.0, 90.0, 90.0, 179.0, 179.0]),
        np.array([0.0, 40.0, 40.0, 65.0, 65.0, 85.0]),
    )
    template = _multi_group_plan(
        [
            ([40.0, 25.0, 20.0], (0.0, 90.0, 179.0)),
            ([40.0, 20.0], (0.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )

    written = delivery.to_dicom(template)

    (fraction_group,) = written.FractionGroupSequence
    assert fraction_group.FractionGroupNumber == 1
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2, 3]
    referenced = fraction_group.ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [40.0, 25.0, 20.0]


def test_metersetmap_keeps_irradiated_interval_together_for_off_centre_sample():
    # IEC 177 and 181 degrees (bipolar 177 and -179). The 179.5 degree sample
    # ends the 40 -> 80 MU irradiated interval started at 177 degrees, so both
    # endpoints remain in the 177 degree field and total MU stays 80 + 40 = 120.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=[177.0, -179.0])

    assert np.max(first_map) == pytest.approx(80.0)
    assert np.max(second_map) == pytest.approx(40.0)
    assert np.max(first_map) + np.max(second_map) == pytest.approx(120.0)


def test_reassignment_of_separate_irradiated_run_across_180_boundary():
    # Consecutive 40 MU open-aperture runs at 177, 179.5, and 181 degrees
    # separated by equal-MU pauses: the 179.5-degree run is 1.5 degrees from
    # 181 degrees across +/-180 (versus 2.5 degrees from 177 degrees), so it
    # assigns to 181 degrees, giving 40/80 MU in metersetmap. to_dicom selects
    # the 40/80 MU fraction group, then rejects the 181 degree beam because
    # its control points cross 180 degrees.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 40.0, 80.0, 80.0, 120.0]),
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=[177.0, -179.0])
    assert np.max(first_map) == pytest.approx(40.0)
    assert np.max(second_map) == pytest.approx(80.0)

    template = _multi_group_plan(
        [
            ([80.0, 40.0], (177.0, 181.0)),
            ([40.0, 80.0], (177.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )
    with pytest.raises(ValueError, match="crosses 180 degrees"):
        delivery.to_dicom(template)


def test_to_dicom_rejects_unassigned_run_even_when_beam_has_another_run():
    # First 40 MU run [177, 179.5] exceeds the 1.9 degree tolerance of a
    # 177/181 template, while the second 40 MU run [177, 177] fits 177 and
    # the third fits 181. Export must reject both automatic and explicit
    # selection rather than dropping the first 40 MU run (including under -O).
    delivery = _simple_beam_delivery(
        np.array([177.0, 179.5, 177.0, 177.0, -179.0, -179.0]),
        np.array([0.0, 40.0, 40.0, 80.0, 80.0, 120.0]),
    )
    template = _multi_group_plan(
        [
            ([80.0, 40.0], (177.0, 181.0)),
            ([40.0, 40.0], (177.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )

    with pytest.raises(ValueError, match="fraction group"):
        delivery.to_dicom(template)

    with pytest.raises(ValueError, match="gantry tolerance"):
        delivery.to_dicom(template, fraction_group_number=1)

    with pytest.raises(ValueError, match="gantry tolerance"):
        delivery.to_dicom(template, fraction_group_number=2)

    # Verify the same rejection holds when Python runs with -O (asserts stripped).
    probe = textwrap.dedent(
        """
        import numpy as np
        import pymedphys
        from pymedphys.tests.delivery.test_gantry_angle_mask import (
            _multi_group_plan,
            _simple_beam_delivery,
        )

        delivery = _simple_beam_delivery(
            np.array([177.0, 179.5, 177.0, 177.0, -179.0, -179.0]),
            np.array([0.0, 40.0, 40.0, 80.0, 80.0, 120.0]),
        )
        template = _multi_group_plan(
            [([80.0, 40.0], (177.0, 181.0)), ([40.0, 40.0], (177.0, 181.0))],
            n_leaf_pairs=80,
        )
        for fg in (None, 1, 2):
            try:
                delivery.to_dicom(template, fraction_group_number=fg)
            except ValueError:
                continue
            raise SystemExit(f"Expected ValueError for fraction_group_number={fg}")
        """
    )
    result = subprocess.run(
        [sys.executable, "-O", "-c", probe],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_empty_requested_field_raises_value_error_in_metersetmap_and_to_dicom():
    # Both runs (179.5 and 181 degrees) assign to 181 degrees, leaving 177
    # degrees empty. Both metersetmap and to_dicom must raise ValueError
    # cleanly rather than crashing with a NumPy reduction error or IndexError.
    delivery = _simple_beam_delivery(
        np.array([179.5, 179.5, -179.0, -179.0]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(177.0, 181.0),
        n_leaf_pairs=80,
    )

    with pytest.raises(ValueError, match="No control points were captured"):
        delivery.metersetmap(gantry_angles=[177.0, -179.0])

    with pytest.raises(ValueError, match="No control points were captured"):
        delivery.to_dicom(template, fraction_group_number=1)


def test_to_dicom_rejects_off_centre_irradiated_interval_beyond_beam_tolerance():
    # Beams at 177 and 181 degrees have circular spacing 4 degrees -> 1.9 deg
    # export tolerance. The 179.5 degree sample is 2.5 deg from 177 degrees,
    # so export must reject the delivery rather than split the 40 -> 80 MU
    # interval or choose a competing 40/40 fraction group.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )
    template = _multi_group_plan(
        [
            ([80.0, 40.0], (177.0, 181.0)),
            ([40.0, 40.0], (177.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )

    with pytest.raises(ValueError, match="fraction group"):
        delivery.to_dicom(template)

    with pytest.raises(ValueError, match="gantry tolerance"):
        delivery.to_dicom(template, fraction_group_number=1)


def test_to_dicom_selects_fraction_group_for_off_centre_sample_within_tolerance():
    # With 178.5 degrees (1.5 deg from 177 deg, within the 1.9 deg tolerance),
    # automatic selection picks the 80/40 group over the competing 40/40 group
    # and exports all 120 MU.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 178.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )
    template = _multi_group_plan(
        [
            ([80.0, 40.0], (177.0, 181.0)),
            ([40.0, 40.0], (177.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )

    written = delivery.to_dicom(template)

    (fraction_group,) = written.FractionGroupSequence
    assert fraction_group.FractionGroupNumber == 1
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2]
    referenced = fraction_group.ReferencedBeamSequence
    metersets = [float(beam.BeamMeterset) for beam in referenced]
    assert metersets == [80.0, 40.0]
    assert sum(metersets) == pytest.approx(120.0)


def test_to_dicom_accepts_documented_inclusive_decimal_angle_boundaries():
    # 1. Exact 0.2 degree beam spacing across +/-180 (179.9 / 180.1) yields
    #    0.0 degree tolerance and accepts an exact-centred delivery.
    tight_template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(179.9, 180.1),
        n_leaf_pairs=80,
    )
    centred = _simple_beam_delivery(
        np.array([179.9, 179.9, -179.9, -179.9]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    written_tight = centred.to_dicom(tight_template)
    referenced_tight = written_tight.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced_tight] == [80.0, 40.0]

    # A delivery shifted 0.01 degrees off-centre fails the 0.0 degree tolerance.
    off_centred = _simple_beam_delivery(
        np.array([179.91, 179.91, -179.9, -179.9]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    with pytest.raises(ValueError, match="gantry tolerance"):
        off_centred.to_dicom(tight_template)

    # A template narrower than 0.2 degrees (179.9 / 180.09) rejects even an
    # exact-centred delivery.
    too_close_template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(179.9, 180.09),
        n_leaf_pairs=80,
    )
    too_close_delivery = _simple_beam_delivery(
        np.array([179.9, 179.9, -179.91, -179.91]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    with pytest.raises(ValueError, match="gantry tolerance"):
        too_close_delivery.to_dicom(too_close_template)

    # 2. Exact 0.9 degree boundary for a 179 / 181 template accepts 179.9 and
    #    -179.9 (180.1), while rejecting 179.91 (0.91 degrees from 179).
    boundary_template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(179.0, 181.0),
        n_leaf_pairs=80,
    )
    at_boundary = _simple_beam_delivery(
        np.array([179.9, 179.9, -179.9, -179.9]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    written_boundary = at_boundary.to_dicom(boundary_template)
    referenced_boundary = written_boundary.FractionGroupSequence[
        0
    ].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced_boundary] == [80.0, 40.0]

    past_boundary = _simple_beam_delivery(
        np.array([179.91, 179.91, -179.9, -179.9]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    with pytest.raises(ValueError, match="gantry tolerance"):
        past_boundary.to_dicom(boundary_template)


@pytest.mark.parametrize(
    ("gantry_angles", "gantry", "mu"),
    [
        # Exact tie at 180.0 degrees between 179 and 181 degrees.
        ([179.0, -179.0], [180.0, 180.0], [0.0, 40.0]),
        # Exact decimal midpoint at 180.0 between 179.9 and -179.9 despite
        # binary float round-off in circular distances.
        ([179.9, -179.9], [180.0, 180.0], [0.0, 40.0]),
        # Single irradiated interval whose endpoints favour different beams.
        ([179.0, -179.0], [179.0, -179.5], [0.0, 40.0]),
    ],
)
def test_metersetmap_rejects_ambiguous_gantry_assignment(gantry_angles, gantry, mu):
    delivery = _simple_beam_delivery(np.array(gantry), np.array(mu))

    with pytest.raises(ValueError, match="ambiguous"):
        delivery.metersetmap(gantry_angles=gantry_angles)


@pytest.mark.parametrize(
    ("target", "measured", "tol", "expected"),
    [
        (180.0, -177.0, 3.0, True),
        (180.0, -176.9, 3.0, False),
        (-180.0, 177.0, 3.0, True),
        (-180.0, 176.9, 3.0, False),
        (179.0, 179.9, 0.9, True),
        (179.0, 179.91, 0.9, False),
        (180.0, -179.9, 0.1, True),
        (0.3, 0.0, 0.3, True),
    ],
)
def test_gantry_angle_mask_exact_tolerance_boundaries(target, measured, tol, expected):
    delivery = _simple_beam_delivery(
        np.array([measured, measured]), np.array([0.0, 5.0])
    )
    mask = delivery._gantry_angle_mask(target, tol)  # pylint: disable=protected-access
    assert bool(np.all(mask)) is expected
