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

The module counts a leaf pair in the MCS when its centre lies within the Y
jaws and its leaves are at least 1 mm apart (a convention of the module, not
of the papers). For the beam area, the beam irregularity and the beam
modulation it clips each leaf strip to the jaw-defined field, so that a Y jaw
that crosses a leaf strip counts the part of the strip inside the jaws, and
it counts a strip when its leaves are at least 1 mm apart before clipping. It
takes each irradiating interval's aperture at the interval's first control
point, and skips an interval that adds no meterset. The MCS reference is each
leaf pair's widest opening over the control points that bound an irradiating
interval, and the union of the apertures for the beam modulation is the
union of the irradiating apertures, which differs from that reference when a
leaf pair opens in separate places. Every beam is synthetic, on the 60 leaf
pairs of the Millennium 120 MLC that the module models, and every expected
value is worked out by hand from these definitions.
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


MILLENNIUM_BOUNDARIES = tuple(
    np.append(
        LEAF_CENTRES - np.array(data.TrueBeamThick) / 2,
        LEAF_CENTRES[-1] + data.TrueBeamThick[-1] / 2,
    )
)

# The 60 leaf pairs of an HD120: 14 pairs of 5 mm, 32 of 2.5 mm, 14 of 5 mm.
HD120_BOUNDARIES = (
    list(np.arange(-110, -40, 5.0))
    + list(np.arange(-40, 40, 2.5))
    + list(np.arange(40, 111, 5.0))
)

DECLARED = ("ASYMX", "ASYMY", "MLCX")


def _declared(types=DECLARED, boundaries=MILLENNIUM_BOUNDARIES):
    """The Beam Limiting Device Sequence of a beam declaring ``types``."""
    sequence = []
    for device_type in types:
        item = {"RTBeamLimitingDeviceType": device_type}
        if device_type == "MLCX":
            item["NumberOfLeafJawPairs"] = len(boundaries) - 1
            if boundaries is not None:
                item["LeafPositionBoundaries"] = [float(b) for b in boundaries]
        else:
            item["NumberOfLeafJawPairs"] = 1
        sequence.append(item)
    return sequence


def _plan(control_points, beam_type="DYNAMIC", final_weight=1.0, declared=None):
    """A plan with one beam, from (cumulative weight, devices listed) pairs.

    A control point that lists no device has no Beam Limiting Device Position
    Sequence, as DICOM allows when no device moves. The beam declares the
    devices ``declared``, by default both jaw pairs and the Millennium MLC.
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
        "BeamLimitingDeviceSequence": (_declared() if declared is None else declared),
        "ControlPointSequence": sequence,
    }
    return create.dicom_dataset_from_dict({"BeamSequence": [beam]})


def _step_and_shoot(segments, final_weight=1.0, declared=None):
    """A STATIC beam from (meterset weight, devices listed) segments.

    Segment k is delivered between control points 2k and 2k + 1, and nothing
    moves while the beam is on. The MLC changes between segments, so DICOM
    requires its positions at every control point (PS3.3 C.8.8.14, Beam
    Limiting Device Position Sequence); the jaws are listed only where a
    segment gives them.
    """
    control_points = []
    cumulative = 0.0
    mlc = None
    for weight, devices in segments:
        for device in devices:
            if device["RTBeamLimitingDeviceType"] == "MLCX":
                mlc = device
        control_points.append((cumulative, devices))
        cumulative += weight
        control_points.append((cumulative, [mlc]))
    return _plan(control_points, "STATIC", final_weight, declared)


def _mcs(ds):
    return ModulationComplexity(ds=ds).calcMCS()[0]["B"]


def _beam_complexity(ds):
    """Beam area (cm2), beam irregularity and beam modulation."""
    area, irregularity, modulation = BeamComplexity(ds=ds).calcBeamComplexity()
    return area["B"], irregularity["B"], modulation["B"]


SQUARE = [(20, -50, 50)]  # 10 x 10 cm
STRIP = [(20, -20, 20)]  # 4 x 10 cm


@pytest.mark.parametrize(
    "first_devices, later_jaws, declared",
    [
        pytest.param(
            lambda mlc: _jaws() + [mlc],
            [],
            DECLARED,
            id="jaws-in-first-control-point-only",
        ),
        pytest.param(
            lambda mlc: _jaws() + [mlc],
            _jaws(),
            DECLARED,
            id="jaws-repeated-in-every-control-point",
        ),
        pytest.param(
            lambda mlc: [mlc] + _jaws()[::-1],
            [],
            DECLARED,
            id="mlc-listed-before-the-jaws",
        ),
        pytest.param(
            lambda mlc: [
                _device("X", (-200, 200)),
                _device("Y", (-50, 50)),
                mlc,
            ],
            [],
            ("X", "Y", "MLCX"),
            id="symmetric-jaw-types",
        ),
    ],
)
def test_devices_are_read_by_type_and_kept_until_they_move(
    first_devices, later_jaws, declared
):
    # DICOM PS3.3 C.8.8.14: the first control point gives every device, and
    # later ones only the devices that move. The arc opens a 10 x 10 cm square
    # at the first control point and a 4 x 10 cm strip at the next two, and
    # its jaws do not move, whichever way the plan lists the devices.
    ds = _plan(
        [
            (0.0, first_devices(_mlc(SQUARE))),
            (0.5, later_jaws + [_mlc(STRIP)]),
            (1.0, later_jaws + [_mlc(STRIP)]),
        ],
        declared=_declared(declared),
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


def test_mlc_with_other_leaf_boundaries_raises():
    # An HD120 also has 60 leaf pairs and 120 positions, but its central 32
    # leaf pairs are 2.5 mm wide, so the Millennium leaf widths would double
    # its aperture area. DICOM PS3.3 C.8.8.14 (Table C.8-50) gives the
    # boundaries in Leaf Position Boundaries (300A,00BE).
    ds = _plan(
        [(0.0, _jaws() + [_mlc(SQUARE)]), (1.0, [])],
        declared=_declared(boundaries=HD120_BOUNDARIES),
    )

    with pytest.raises(ValueError, match="leaf boundaries"):
        operations.getMLCdata(ds)


def test_mlc_with_shifted_boundaries_of_the_same_leaf_count_raises():
    shifted = [boundary + 5 for boundary in MILLENNIUM_BOUNDARIES]
    ds = _plan(
        [(0.0, _jaws() + [_mlc(SQUARE)]), (1.0, [])],
        declared=_declared(boundaries=shifted),
    )

    with pytest.raises(ValueError, match="leaf boundaries"):
        operations.getMLCdata(ds)


def test_mlc_without_boundaries_raises():
    declared = _declared()
    del declared[-1]["LeafPositionBoundaries"]
    ds = _plan([(0.0, _jaws() + [_mlc(SQUARE)]), (1.0, [])], declared=declared)

    with pytest.raises(ValueError, match="leaf boundaries"):
        operations.getMLCdata(ds)


def test_beam_without_a_declared_mlc_or_device_sequence_raises():
    no_mlc = _declared(("ASYMX", "ASYMY"))
    ds = _plan([(0.0, _jaws() + [_mlc(SQUARE)]), (1.0, [])], declared=no_mlc)
    with pytest.raises(ValueError, match="MLCX"):
        operations.getMLCdata(ds)

    ds = _plan([(0.0, _jaws() + [_mlc(SQUARE)]), (1.0, [])], declared=[])
    with pytest.raises(ValueError, match="MLCX"):
        operations.getMLCdata(ds)


def test_a_jaw_the_beam_does_not_declare_is_not_required():
    # DICOM requires the first control point to give the devices the beam
    # declares (PS3.3 C.8.8.14). A beam with Y jaws and an MLC but no X jaws
    # has an aperture within the Y jaws and the leaves; a beam that declares
    # the X jaws and omits them at its first control point is incomplete.
    y_only = _declared(("ASYMY", "MLCX"))
    devices = [_device("ASYMY", (-50, 50)), _mlc(SQUARE)]
    ds = _step_and_shoot([(1.0, devices)], declared=y_only)

    assert _beam_complexity(ds) == pytest.approx((100, 4 / math.pi, 0))

    omitted = _step_and_shoot([(1.0, [_device("ASYMY", (-50, 50)), _mlc(SQUARE)])])
    with pytest.raises(ValueError, match="X jaw"):
        operations.getMLCdata(omitted)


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


def test_a_closed_aperture_between_irradiating_intervals_is_skipped():
    # DICOM PS3.3 C.8.8.14.5: a configuration that adds no meterset is only a
    # repositioning. The beam delivers 10 x 10 cm from control point 0 to 1
    # and again from 3 to 4, and is closed at control point 2 with the beam
    # off, so Du et al's BA, BI and BM and the MCS are those of the square.
    closed = _mlc([(20, 0, 0)])
    square = _mlc(SQUARE)
    ds = _plan(
        [
            (0.0, _jaws() + [square]),
            (0.5, [square]),
            (0.5, [closed]),
            (0.5, [square]),
            (1.0, [square]),
        ],
        "STATIC",
    )

    assert _beam_complexity(ds) == pytest.approx((100, 4 / math.pi, 0))
    assert _mcs(ds) == pytest.approx(1)


@pytest.mark.parametrize("beam_type", ["STATIC", "DYNAMIC"])
def test_a_configuration_without_meterset_is_not_a_beam_reference(beam_type):
    # The beam delivers a 10 x 10 cm square, then opens to 20 x 10 cm with
    # the beam off (the last interval adds no meterset). The irradiating
    # aperture and the union of the irradiating apertures are both the
    # square, so BM = 0, and each leaf pair's widest irradiating opening is
    # 100 mm, so AAV = 1 and MCS = 1.
    wide = _mlc([(20, -100, 100)])
    square = _mlc(SQUARE)
    ds = _plan(
        [
            (0.0, _jaws() + [square]),
            (1.0, [square]),
            (1.0, [wide]),
        ],
        beam_type,
    )

    assert _beam_complexity(ds) == pytest.approx((100, 4 / math.pi, 0))
    assert _mcs(ds) == pytest.approx(1)


def test_arc_reference_keeps_both_ends_of_an_irradiating_interval():
    # The arc goes from a 4 x 10 cm strip to a 10 x 10 cm square over its
    # one irradiating interval, then to 20 x 10 cm with the beam off.
    # McNiven and Masi: the interval uses the mean of its two ends, with AAV
    # 0.4 and 1 against a widest opening of 100 mm, so MCS = (0.4 + 1) / 2.
    ds = _plan(
        [
            (0.0, _jaws() + [_mlc(STRIP)]),
            (1.0, [_mlc(SQUARE)]),
            (1.0, [_mlc([(20, -100, 100)])]),
        ]
    )

    assert _mcs(ds) == pytest.approx(0.7)


def test_beam_modulation_uses_the_union_of_separate_openings():
    # Two segments of equal weight open the same 20 leaf pairs over
    # X = -60 to -20 mm and +20 to +60 mm: each 4 x 10 cm = 40 cm2. Du et al
    # Eq. (4): the union is 80 cm2, so BM = 1 - 40 / 80 = 0.5, and each
    # aperture has AI = 28^2 / (4 pi 40) = 4.9 / pi. McNiven's AAV reference
    # is each leaf pair's widest opening, -60 to 60 mm = 120 mm, so
    # AAV = 40 / 120 and MCS = 1 / 3.
    left = _mlc([(20, -60, -20)])
    right = _mlc([(20, 20, 60)])
    ds = _step_and_shoot([(0.5, _jaws() + [left]), (0.5, [right])])

    assert _beam_complexity(ds) == pytest.approx((40, 4.9 / math.pi, 0.5))
    assert _mcs(ds) == pytest.approx(1 / 3)


def test_beam_modulation_union_of_overlapping_openings():
    # 10 x 10 cm square and the same square moved 5 cm: 100 cm2 each, union
    # 150 cm2, so BM = 1 - 100 / 150 = 1 / 3.
    first = _mlc(SQUARE)
    second = _mlc(_shifted(SQUARE, 50))
    ds = _step_and_shoot([(0.5, _jaws(x=(-200, 200)) + [first]), (0.5, [second])])

    assert _beam_complexity(ds)[2] == pytest.approx(1 / 3)


@pytest.mark.parametrize(
    "jaws, area, perimeter",
    [
        # Du et al Sec. 2.A: the aperture is the opening within the jaw
        # field. 10 x 10 cm opening, X jaws at +-30 mm: 6 x 10 cm.
        pytest.param(_jaws(x=(-30, 30)), 60, 32, id="x-jaws"),
        # Y jaws at +-28 mm cross the 5 mm leaf strips: 10 x 5.6 cm.
        pytest.param(_jaws(y=(-28, 28)), 56, 31.2, id="y-jaws-across-leaves"),
        pytest.param(_jaws(x=(-30, 30), y=(-28, 28)), 33.6, 23.2, id="both"),
        # Jaws asymmetric about the opening: X from -50 to 20 mm.
        pytest.param(_jaws(x=(-50, 20)), 70, 34, id="asymmetric-x-jaws"),
    ],
)
def test_aperture_is_clipped_to_the_jaw_field(jaws, area, perimeter):
    ds = _step_and_shoot([(1.0, jaws + [_mlc(SQUARE)])])

    irregularity = perimeter**2 / (4 * math.pi * area)
    assert _beam_complexity(ds)[:2] == pytest.approx((area, irregularity))


@pytest.mark.parametrize(
    "x_jaws, y, area, perimeter",
    [
        ((-30, 30), 50, 60, 32),
        ((-50, 20), 50, 70, 34),
        ((-200, 200), 28, 56, 31.2),
    ],
)
def test_area_and_perimeter_clip_each_jaw_direction(x_jaws, y, area, perimeter):
    a, b = _rows(*SQUARE)

    assert _calcApertureArea(LEAF_CENTRES, a, b, y, -y, *x_jaws) == pytest.approx(area)
    assert _calcAperturePerim(LEAF_CENTRES, a, b, y, -y, *x_jaws) == pytest.approx(
        perimeter
    )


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
    # Random apertures drawn on a 1 mm grid within the jaw field: the
    # perimeter is the number of grid edges between open and closed squares.
    # Leaf positions and X jaws are whole millimetres and the Y jaws and leaf
    # edges multiples of 5 mm, so the drawing is exact.
    rng = np.random.default_rng(2026)
    thicknesses = np.array(data.TrueBeamThick)
    lower_edges = (LEAF_CENTRES - thicknesses / 2).astype(int)
    for _ in range(50):
        y_lower = -5 * int(rng.integers(0, 40))
        y_upper = 5 * int(rng.integers(0, 40))
        x_lower = -int(rng.integers(0, 150))
        x_upper = int(rng.integers(0, 150))
        a = rng.integers(-150, 100, LEAF_PAIRS)
        b = a + rng.integers(0, 100, LEAF_PAIRS)

        grid = np.zeros((400, 400), dtype=bool)  # y and x from -200 to 200 mm
        for pair in range(LEAF_PAIRS):
            if b[pair] - a[pair] < 1:
                continue
            bottom = max(lower_edges[pair], y_lower)
            top = min(lower_edges[pair] + thicknesses[pair], y_upper)
            left = max(a[pair], x_lower)
            right = min(b[pair], x_upper)
            if top > bottom and right > left:
                grid[bottom + 200 : top + 200, left + 200 : right + 200] = True
        padded = np.pad(grid, 1)
        edges = np.sum(padded[1:] != padded[:-1]) + np.sum(
            padded[:, 1:] != padded[:, :-1]
        )

        a = a.astype(float)
        b = b.astype(float)
        assert _calcApertureArea(
            LEAF_CENTRES, a, b, y_upper, y_lower, x_lower, x_upper
        ) == pytest.approx(np.sum(grid) / 100)
        assert _calcAperturePerim(
            LEAF_CENTRES, a, b, y_upper, y_lower, x_lower, x_upper
        ) == pytest.approx(edges / 10)
