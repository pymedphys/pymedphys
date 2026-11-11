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

"""Plan complexity metrics checked against their published definitions.

McNiven et al, Med Phys 37(2) 2010, define the modulation complexity score
(MCS) of a step-and-shoot beam as the sum over its segments of
LSV x AAV x (segment MU / beam MU). For each bank, the leaf sequence
variability is LSV = sum over n = 1 to N - 1 of
(pos_max - |pos_n - pos_n+1|) / ((N - 1) x pos_max) over the N open leaf
pairs, where pos_max is the bank's range of positions over those pairs; the
segment's LSV is the product of the two banks' values. The aperture area
variability AAV is the sum of the segment's leaf gaps over the sum of each
leaf pair's widest opening in the beam. Masi et al, Med Phys 40(7) 2013,
extend the MCS to arcs: each interval between control points contributes the
mean LSV and mean AAV of its two control points, times its share of the beam
MU.

Du et al, Med Phys 41(2) 2014, define the aperture area AA, perimeter AP and
irregularity AI = AP^2 / (4 pi AA), the beam area BA and beam irregularity BI
as the MU-weighted means of AA and AI, and the beam modulation
BM = 1 - BA / (area of the union of the apertures).

The module counts a leaf pair when its centre lies within the Y jaws and its
leaves are at least 1 mm apart. For the beam area, the beam irregularity and
the step-and-shoot MCS, it takes each interval's aperture at the interval's
first control point. It takes the union of the apertures as each leaf pair's
widest opening in the beam, which equals the union unless a leaf pair opens
in separate places, as none does here. Every beam is synthetic, on
the 60 leaf pairs of the Millennium 120 MLC that the module models, and every
expected value is worked out by hand from these definitions.
"""

import math

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys._dicom import create
from pymedphys._experimental.plancomplexity import data, operations
from pymedphys._experimental.plancomplexity.classes import (
    BeamComplexity,
    ModulationComplexity,
    _calcApertureArea,
    _calcAperturePerim,
)

LEAF_PAIRS = 60
LEAF_CENTRES = np.array(data.TrueBeam, dtype=float)

# Y jaws at -50 and +50 mm leave the twenty 5 mm leaf pairs 20 to 39 in the
# field, which together are 100 mm long.
FIRST_PAIR_IN_FIELD = 20


def _rows(*rows, first=FIRST_PAIR_IN_FIELD):
    """Bank A and bank B positions (mm) for leaf pairs opened row by row.

    Each row is (number of leaf pairs, bank A position, bank B position),
    starting at leaf pair ``first``. The other leaf pairs are closed at 0.
    """
    a = np.zeros(LEAF_PAIRS)
    b = np.zeros(LEAF_PAIRS)
    pair = first
    for count, left, right in rows:
        a[pair : pair + count] = left
        b[pair : pair + count] = right
        pair += count
    return a, b


def _shifted(rows, shift):
    """The same rows moved by ``shift`` mm along the leaf travel."""
    return [(count, left + shift, right + shift) for count, left, right in rows]


def _device(device_type, positions):
    return {
        "RTBeamLimitingDeviceType": device_type,
        "LeafJawPositions": [float(position) for position in positions],
    }


def _jaws(y=(-50, 50), x=(-200, 200)):
    return [_device("ASYMX", x), _device("ASYMY", y)]


def _mlc(rows, first=FIRST_PAIR_IN_FIELD):
    a, b = _rows(*rows, first=first)
    return _device("MLCX", list(a) + list(b))


def _plan(control_points, beam_type="DYNAMIC", final_weight=1.0):
    """A plan with one beam, from (cumulative weight, devices listed) pairs.

    A control point that lists no device has no Beam Limiting Device Position
    Sequence, as DICOM allows when no device moves.
    """
    sequence = []
    for weight, devices in control_points:
        control_point = {"CumulativeMetersetWeight": float(weight)}
        if devices:
            control_point["BeamLimitingDevicePositionSequence"] = devices
        sequence.append(control_point)

    beam = {
        "BeamName": "B",
        "BeamType": beam_type,
        "FinalCumulativeMetersetWeight": float(final_weight),
        "ControlPointSequence": sequence,
    }
    return create.dicom_dataset_from_dict({"BeamSequence": [beam]})


def _step_and_shoot(segments, final_weight=1.0):
    """A STATIC beam from (meterset weight, devices listed) segments.

    Segment k is delivered between control points 2k and 2k + 1, and nothing
    moves while the beam is on, so the second control point lists no device.
    """
    control_points = []
    cumulative = 0.0
    for weight, devices in segments:
        control_points.append((cumulative, devices))
        cumulative += weight
        control_points.append((cumulative, []))
    return _plan(control_points, "STATIC", final_weight)


def _mcs(ds):
    return ModulationComplexity(ds=ds).calcMCS()[0]["B"]


def _beam_complexity(ds):
    """Beam area (cm2), beam irregularity and beam modulation."""
    area, irregularity, modulation = BeamComplexity(ds=ds).calcBeamComplexity()
    return area["B"], irregularity["B"], modulation["B"]


SQUARE = [(20, -50, 50)]  # 10 x 10 cm
STRIP = [(20, -20, 20)]  # 4 x 10 cm


@pytest.mark.parametrize(
    "first_devices, later_jaws",
    [
        pytest.param(
            lambda mlc: _jaws() + [mlc],
            [],
            id="jaws-in-first-control-point-only",
        ),
        pytest.param(
            lambda mlc: _jaws() + [mlc],
            _jaws(),
            id="jaws-repeated-in-every-control-point",
        ),
        pytest.param(
            lambda mlc: [mlc] + _jaws()[::-1],
            [],
            id="mlc-listed-before-the-jaws",
        ),
        pytest.param(
            lambda mlc: [
                _device("X", (-200, 200)),
                _device("Y", (-50, 50)),
                mlc,
            ],
            [],
            id="symmetric-jaw-types",
        ),
    ],
)
def test_devices_are_read_by_type_and_kept_until_they_move(first_devices, later_jaws):
    # DICOM PS3.3 C.8.8.14: the first control point gives every device, and
    # later ones only the devices that move. The arc opens a 10 x 10 cm square
    # at the first control point and a 4 x 10 cm strip at the next two, and
    # its jaws do not move, whichever way the plan lists the devices.
    ds = _plan(
        [
            (0.0, first_devices(_mlc(SQUARE))),
            (0.5, later_jaws + [_mlc(STRIP)]),
            (1.0, later_jaws + [_mlc(STRIP)]),
        ]
    )

    leaf_positions = operations.getMLCdata(ds)[0]["B"]
    assert leaf_positions[1][30, 1] == -20

    # Du et al: each interval has half the meterset and takes the aperture at
    # its first control point, so BA = 0.5 x 100 + 0.5 x 40 = 70 cm2. The
    # union of the apertures is the square, so BM = 1 - 70 / 100 = 0.3. The
    # square has AI = 40^2 / (4 pi 100) = 4 / pi and the strip
    # AI = 28^2 / (4 pi 40) = 4.9 / pi, so BI = 0.5 x 4 / pi + 0.5 x 4.9 / pi.
    assert _beam_complexity(ds) == pytest.approx((70, 4.45 / math.pi, 0.3))

    # McNiven and Masi: no leaf varies within a bank, so LSV = 1 throughout.
    # Each of the 20 leaf pairs opens at most 100 mm, so AAV is 1 for the
    # square and 20 x 40 / (20 x 100) = 0.4 for the strip, and
    # MCS = 0.5 x (1 + 0.4) / 2 + 0.5 x (0.4 + 0.4) / 2 = 0.55.
    assert _mcs(ds) == pytest.approx(0.55)


@pytest.mark.parametrize("missing", ["ASYMX", "ASYMY", "MLCX"])
def test_first_control_point_without_a_device_raises(missing):
    devices = [
        device
        for device in _jaws() + [_mlc(SQUARE)]
        if device["RTBeamLimitingDeviceType"] != missing
    ]
    ds = _plan([(0.0, devices), (1.0, [])])

    with pytest.raises(ValueError, match="first control point"):
        operations.getMLCdata(ds)


def test_device_listed_twice_in_a_control_point_raises():
    ds = _plan([(0.0, _jaws() + [_mlc(SQUARE), _mlc(STRIP)]), (1.0, [])])

    with pytest.raises(ValueError, match="more than once"):
        operations.getMLCdata(ds)


def test_mlc_with_a_different_number_of_leaf_pairs_raises():
    eighty_pairs = _device("MLCX", [-50.0] * 80 + [50.0] * 80)
    ds = _plan([(0.0, _jaws() + [eighty_pairs]), (1.0, [])])

    with pytest.raises(ValueError, match="60 leaf pairs"):
        operations.getMLCdata(ds)


# All 60 leaf pairs open, within Y jaws at -200 and +200 mm. Bank A is at -50
# mm for pairs 0 to 29 and -40 mm for pairs 30 to 59, and bank B mirrors it.
# For each bank pos_max = 10 mm and one of the 59 adjacent differences is
# 10 mm, so LSV = (58 x 10 + 0) / (59 x 10) per bank. The aperture never
# changes, so AAV = 1 and MCS = (58 / 59)^2.
STEP = [(30, -50, 50), (30, -40, 40)]
STEP_MCS = (58 / 59) ** 2


@pytest.mark.parametrize(
    "beam_type, cumulative_weights, final_weight",
    [
        pytest.param("STATIC", [0, 1], 1, id="one-segment"),
        pytest.param("STATIC", [0, 0.25, 0.25, 0.5, 0.5, 1], 1, id="three-segments"),
        pytest.param("DYNAMIC", [0, 0.5, 1], 1, id="arc"),
        pytest.param("DYNAMIC", [0, 50, 100], 100, id="arc-weights-in-percent"),
    ],
)
def test_mcs_counts_every_segment_and_interval(
    beam_type, cumulative_weights, final_weight
):
    devices = _jaws(y=(-200, 200)) + [_mlc(STEP, first=0)]
    ds = _plan(
        [(weight, devices) for weight in cumulative_weights],
        beam_type,
        final_weight,
    )

    assert _mcs(ds) == pytest.approx(STEP_MCS)


@pytest.mark.parametrize("final_weight", [1, 100])
@pytest.mark.parametrize("shift", [0, 60])
def test_segments_count_by_their_share_of_the_beam_meterset(final_weight, shift):
    # A 10 x 10 cm square for a quarter of the meterset, then its left half
    # (5 x 10 cm) for the rest. DICOM PS3.3 C.8.8.14.1 lets the cumulative
    # weights end at 1, 100 or the beam MU, and moving both apertures along
    # the leaf travel changes neither their areas nor their shapes.
    full = _mlc(_shifted(SQUARE, shift))
    half = _mlc(_shifted([(20, -50, 0)], shift))
    ds = _step_and_shoot(
        [(0.25 * final_weight, _jaws() + [full]), (0.75 * final_weight, [half])],
        final_weight,
    )

    # McNiven: LSV = 1 for both segments, and each leaf pair opens at most
    # 100 mm, so AAV is 1 for the square and 0.5 for the half, and
    # MCS = 0.25 x 1 + 0.75 x 0.5 = 0.625.
    assert _mcs(ds) == pytest.approx(0.625)

    # Du et al: BA = 0.25 x 100 + 0.75 x 50 = 62.5 cm2 and the union of the
    # apertures is the square, so BM = 1 - 62.5 / 100 = 0.375. The half has
    # AI = 30^2 / (4 pi 50) = 4.5 / pi, so BI = 0.25 x 4 / pi + 0.75 x 4.5 / pi.
    assert _beam_complexity(ds) == pytest.approx((62.5, 4.375 / math.pi, 0.375))


@pytest.mark.parametrize("shift", [0, 50])
@pytest.mark.parametrize("beam", ["one-segment", "arc"])
def test_unchanging_field_scores_the_same_wherever_it_sits(beam, shift):
    # A 6 x 10 cm field that never changes, centred on or 50 mm off the axis.
    mlc = _mlc(_shifted([(20, -30, 30)], shift))
    if beam == "one-segment":
        ds = _step_and_shoot([(1.0, _jaws() + [mlc])])
    else:
        ds = _plan([(0.0, _jaws() + [mlc]), (0.5, [mlc]), (1.0, [mlc])])

    # McNiven: no leaf varies, so LSV = 1, and every leaf pair is at its
    # widest opening throughout, so AAV = 1 and MCS = 1 (an open field).
    assert _mcs(ds) == pytest.approx(1)

    # Du et al: BA = 60 cm2, AI = 32^2 / (4 pi 60) = 64 / (15 pi), and the
    # union of the apertures is the field itself, so BM = 0.
    assert _beam_complexity(ds) == pytest.approx((60, 64 / (15 * math.pi), 0))


# An aperture whose banks vary differently. Bank A is at -10 mm for 5 leaf
# pairs, -30 mm for 5 and -20 mm for 10: pos_max = 20 mm and the adjacent
# differences include 20 and 10 mm, so its LSV is (17 x 20 + 0 + 10) / (19 x 20)
# = 35 / 38. Bank B is at 30 mm for 10 leaf pairs and 50 mm for 10, so its LSV
# is (18 x 20 + 0) / (19 x 20) = 36 / 38. The aperture never changes, so
# AAV = 1 and MCS = (35 / 38) x (36 / 38).
STAIRS = [(5, -10, 30), (5, -30, 30), (10, -20, 50)]


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param(STAIRS, id="original"),
        pytest.param(
            [(count, -right, -left) for count, left, right in STAIRS], id="mirrored"
        ),
        pytest.param(STAIRS[::-1], id="upside-down"),
    ],
)
def test_mcs_does_not_change_when_the_aperture_is_mirrored_or_turned_over(rows):
    devices = _jaws() + [_mlc(rows)]
    ds = _plan([(0.0, devices), (1.0, devices), (1.0, devices)])

    assert _mcs(ds) == pytest.approx((35 / 38) * (36 / 38))


def test_each_control_point_uses_its_own_jaw_positions():
    # The Y jaws close from -50/+50 mm to -25/+25 mm over an arc interval
    # while the leaves keep a 10 x 10 cm square, leaving the 10 leaf pairs 25
    # to 34 in the field at the second control point. McNiven and Masi: LSV
    # is 1 at both, AAV is 1 at the first and 10 x 100 / (20 x 100) = 0.5 at
    # the second, so MCS = (1 + 0.5) / 2 = 0.75.
    ds = _plan(
        [
            (0.0, _jaws() + [_mlc(SQUARE)]),
            (1.0, [_device("ASYMY", (-25, 25))]),
        ]
    )

    assert _mcs(ds) == pytest.approx(0.75)


@pytest.mark.parametrize(
    "rows, first, y_jaw, area, perimeter",
    [
        pytest.param(SQUARE, 20, 50, 100, 40, id="10x10-square"),
        # 10 x 5 cm below the axis and 5 x 5 cm above: an L whose perimeter
        # equals that of its 10 x 10 cm bounding square.
        pytest.param([(10, -50, 50), (10, -50, 0)], 20, 50, 75, 40, id="L"),
        pytest.param([(10, -50, 0), (10, -50, 50)], 20, 50, 75, 40, id="L-upside-down"),
        pytest.param([(10, -50, 50), (10, 0, 50)], 20, 50, 75, 40, id="L-mirrored"),
        # Every leaf pair open 10 cm, within Y jaws at -200 and +200 mm:
        # 10 x 40 cm, perimeter 2 x (10 + 40).
        pytest.param([(60, -50, 50)], 0, 200, 400, 100, id="10x40-field"),
        # A closed leaf pair splits the square into 10 x 2.5 cm and 10 x 7 cm
        # rectangles, with perimeters 25 and 34 cm.
        pytest.param(
            [(5, -50, 50), (1, 0, 0), (14, -50, 50)],
            20,
            50,
            95,
            59,
            id="split-by-a-closed-pair",
        ),
        # Two adjacent leaf pairs whose openings do not overlap: two separate
        # 4 x 0.5 cm rectangles, with perimeters of 9 cm each.
        pytest.param([(1, -50, -10), (1, 10, 50)], 29, 50, 4, 18, id="offset-pairs"),
    ],
)
def test_aperture_area_and_perimeter(rows, first, y_jaw, area, perimeter):
    a, b = _rows(*rows, first=first)

    assert _calcApertureArea(LEAF_CENTRES, a, b, y_jaw, -y_jaw) == pytest.approx(area)
    assert _calcAperturePerim(LEAF_CENTRES, a, b, y_jaw, -y_jaw) == pytest.approx(
        perimeter
    )


def test_aperture_perimeter_matches_the_aperture_drawn_on_a_grid():
    # Random apertures drawn on a 1 mm grid: the perimeter is the number of
    # grid edges between open and closed squares. Leaf positions are whole
    # millimetres and leaf edges multiples of 5 mm, so the drawing is exact.
    rng = np.random.default_rng(2026)
    thicknesses = np.array(data.TrueBeamThick)
    lower_edges = (LEAF_CENTRES - thicknesses / 2).astype(int)
    for _ in range(50):
        y_lower = -5 * int(rng.integers(0, 40))
        y_upper = 5 * int(rng.integers(0, 40))
        a = rng.integers(-150, 100, LEAF_PAIRS)
        b = a + rng.integers(0, 100, LEAF_PAIRS)

        grid = np.zeros((400, 400), dtype=bool)  # y and x from -200 to 200 mm
        for pair in range(LEAF_PAIRS):
            in_field = y_lower <= LEAF_CENTRES[pair] <= y_upper
            if in_field and b[pair] - a[pair] >= 1:
                y = lower_edges[pair] + 200
                grid[y : y + thicknesses[pair], a[pair] + 200 : b[pair] + 200] = True
        padded = np.pad(grid, 1)
        edges = np.sum(padded[1:] != padded[:-1]) + np.sum(
            padded[:, 1:] != padded[:, :-1]
        )

        a = a.astype(float)
        b = b.astype(float)
        assert _calcApertureArea(LEAF_CENTRES, a, b, y_upper, y_lower) == pytest.approx(
            np.sum(grid) / 100
        )
        assert _calcAperturePerim(
            LEAF_CENTRES, a, b, y_upper, y_lower
        ) == pytest.approx(edges / 10)
