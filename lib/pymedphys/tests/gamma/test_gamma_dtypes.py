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

"""Gamma is calculated in float64, whatever the dtype of either dose.

A dose may hold bool, integer, or real floating-point values. Each is cast to
float64 before any value is read from it, so a result never depends on the
dtype a dose happened to be stored in: it equals the result for the same
values cast to float64.
"""

import re
import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys

REAL_DTYPES = [
    np.float32,
    np.float16,
    np.longdouble,
    np.int16,
    np.int32,
    np.int64,
    np.uint16,
    np.bool_,
]

# Lengths differ along every dimension, and every peak is off the grid's
# centre and between its points, so that no case is symmetric.
_X = np.linspace(0.0, 30.0, 31)
_Y = np.linspace(0.0, 40.0, 41)
_Z = np.linspace(0.0, 12.0, 7)


def _fields(dimensions):
    """A reference dose, and an evaluation shifted and scaled from it.

    Doses of order 10000, so that int16 and uint16 hold them with no
    overflow and their rounding to whole numbers matters little. The peak
    lies between grid points and is not a round number, so the default
    normalisation dose, and the cutoff taken from it, are rounded in float16
    and float32, and a cast made after they are taken would show.
    """
    axes, centre, width = {
        1: ((_X,), (14.3,), 90.0),
        2: ((_X, _Y), (14.3, 20.45), 150.0),
        3: ((_X[:9], _Y[:11], _Z), (4.3, 5.45, 6.7), 40.0),
    }[dimensions]
    shift = (0.6, -0.8, -0.2)[:dimensions]

    points = np.meshgrid(*axes, indexing="ij")
    squared = sum((p - c) ** 2 for p, c in zip(points, centre))
    shifted = sum((p - c - s) ** 2 for p, c, s in zip(points, centre, shift))

    reference = 9731.3 * np.exp(-squared / width)
    evaluation = 9877.3 * np.exp(-shifted / width)
    return axes, reference, evaluation


def _typed(dose, dtype):
    """``dose`` stored as ``dtype``; a bool dose marks where it is high."""
    if np.dtype(dtype) == np.bool_:
        return dose > 3000
    return dose.astype(dtype)


def _observed(result):
    """Everything a caller reads from a result, gamma bit for bit."""
    return (
        result.gamma.dtype,
        result.gamma.shape,
        result.gamma.tobytes(),
        (result.passed, result.analysed, result.eligible),
        result.settings,
    )


CASES = [
    pytest.param(1, (2, 1), {}, id="1D"),
    pytest.param(2, (3, 3), {}, id="2D"),
    pytest.param(2, (1, 1), {"normalisation": "local"}, id="2D-local"),
    pytest.param(2, (2, 2), {"normalisation_dose": 9500.7}, id="2D-normalisation-dose"),
    pytest.param(2, (2, 1), {"random_subset": 200, "random_state": 7}, id="2D-subset"),
    pytest.param(2, (3, 2), {"lower_dose_cutoff_percent": 35.5}, id="2D-cutoff-35.5"),
    pytest.param(2, (2, 2), {"interpolator": "scipy"}, id="2D-scipy"),
    pytest.param(3, (3, 3), {}, id="3D"),
]


@pytest.mark.parametrize(("dimensions", "criteria", "options"), CASES)
@pytest.mark.parametrize("dtype", REAL_DTYPES, ids=lambda d: np.dtype(d).name)
def test_a_reference_of_any_real_dtype_gives_the_result_of_its_float64_cast(
    dtype, dimensions, criteria, options
):
    axes, reference, evaluation = _fields(dimensions)
    if np.dtype(dtype) == np.bool_:
        # A bool dose is 0 or 1, so the evaluation and any supplied
        # normalisation dose are put on that scale.
        evaluation = (evaluation > 3000) * 0.98 + 0.01
        if "normalisation_dose" in options:
            options = {**options, "normalisation_dose": 0.97}
    reference = _typed(reference, dtype)

    typed = pymedphys.gamma(axes, reference, axes, evaluation, *criteria, **options)
    cast = pymedphys.gamma(
        axes, reference.astype(np.float64), axes, evaluation, *criteria, **options
    )

    assert typed.analysed > 0
    assert _observed(typed) == _observed(cast)


@pytest.mark.parametrize("dtype", REAL_DTYPES, ids=lambda d: np.dtype(d).name)
def test_an_evaluation_of_any_real_dtype_gives_the_result_of_its_float64_cast(
    dtype,
):
    axes, reference, evaluation = _fields(2)
    if np.dtype(dtype) == np.bool_:
        reference = (reference > 3000) * 1.0
    evaluation = _typed(evaluation, dtype)

    typed = pymedphys.gamma(axes, reference, axes, evaluation, 2, 2)
    cast = pymedphys.gamma(axes, reference, axes, evaluation.astype(np.float64), 2, 2)

    assert typed.analysed > 0
    assert _observed(typed) == _observed(cast)


@pytest.mark.parametrize("normalisation_dose", [None, 7.0])
def test_a_float32_dose_just_below_the_cutoff_is_not_analysed(normalisation_dose):
    # float32 holds 1.4 as 1.39999997615814..., which is below the cutoff of
    # 20% of 7.0, or 1.4000000000000001 in float64. That cutoff is the one
    # recorded, and the stored value is the one compared with it, so only
    # the second point is eligible and analysed.
    position = np.array([0.0, 1.0])
    reference = np.array([1.4, 7.0], dtype=np.float32)
    assert float(reference[0]) < 20 / 100 * 7.0

    result = pymedphys.gamma(
        position,
        reference,
        position,
        reference,
        3,
        1,
        normalisation_dose=normalisation_dose,
    )

    assert result.settings.normalisation_dose == 7.0
    assert result.settings.lower_dose_cutoff == 1.4000000000000001
    assert (result.eligible, result.analysed) == (1, 1)
    np.testing.assert_array_equal(result.gamma, [np.nan, 0.0])


@pytest.mark.parametrize(
    ("dtype", "normalisation_dose"),
    [
        (np.float32, None),
        (np.float32, 7.0),
        (np.float16, None),
        (np.float16, 7.0025),
    ],
    ids=["float32-default", "float32-7.0", "float16-default", "float16-7.0025"],
)
def test_the_recorded_cutoff_is_the_one_each_point_was_compared_with(
    dtype, normalisation_dose
):
    # Values packed around 20% of the normalisation dose. Each supplied
    # normalisation dose puts the float64 cutoff just above a value the
    # narrower dtype holds, which an earlier version, comparing in that
    # dtype, analysed. With the default normalisation that version rounded
    # the cutoff too, so those two cases guard the rule without having
    # broken it.
    position = np.arange(42.0)
    reference = np.append(np.linspace(1.39, 1.41, 41), 7.0).astype(dtype)

    result = pymedphys.gamma(
        position,
        reference,
        position,
        reference,
        3,
        1,
        normalisation_dose=normalisation_dose,
    )

    at_or_above = reference.astype(np.float64) >= result.settings.lower_dose_cutoff
    assert 0 < np.count_nonzero(at_or_above) < reference.size
    np.testing.assert_array_equal(~np.isnan(result.gamma), at_or_above)
    assert result.eligible == result.analysed == np.count_nonzero(at_or_above)


@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
def test_gamma_of_a_float32_reference_is_not_rounded_to_float32(interpolator):
    # Both doses are uniform, so the dose difference is the same everywhere
    # and gamma is smallest at zero distance, where by definition it is
    # (101.000000001 - 100) / (1% of 100) = 1.000000001, a fail. In float32
    # that is 0.99999998, a pass. float32 holds 100 exactly.
    position = np.array([0.0, 1.0])

    result = pymedphys.gamma(
        position,
        np.full(2, 100, dtype=np.float32),
        position,
        np.full(2, 101.000000001),
        1,
        1,
        interpolator=interpolator,
    )

    np.testing.assert_allclose(result.gamma, 1.000000001, rtol=1e-12, atol=0)
    assert result.gamma.dtype == np.float64
    assert (result.passed, result.analysed) == (0, 2)


_BASE = np.array([10.0, 20.0, 30.0, 40.0, 50.0])
NOT_REAL = [
    pytest.param(_BASE.astype(np.complex128), id="complex128"),
    pytest.param(_BASE.astype(np.complex64), id="complex64"),
    pytest.param(_BASE.astype(object), id="object"),
    pytest.param(_BASE.astype(str), id="text"),
    pytest.param(_BASE.astype(bytes), id="bytes"),
    pytest.param(_BASE.astype("timedelta64[s]"), id="timedelta"),
]


@pytest.mark.parametrize("dose", NOT_REAL)
@pytest.mark.parametrize("which", ["reference", "evaluation"])
def test_a_dose_that_does_not_hold_real_numbers_is_refused(which, dose):
    # Complex doses with zero imaginary parts are refused too: discarding an
    # imaginary part is never what a caller wants, and today's complex
    # evaluation dose loses it under a warning that is easy to filter.
    position = np.arange(5.0)
    doses = {"reference": _BASE, "evaluation": _BASE * 1.01}
    doses[which] = dose

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(
            TypeError, match=rf"dose_{which} .*{re.escape(str(dose.dtype))}"
        ):
            pymedphys.gamma(
                position, doses["reference"], position, doses["evaluation"], 3, 1
            )


def test_a_list_of_text_is_refused_by_its_dtype():
    position = np.arange(3.0)
    with pytest.raises(TypeError, match="dose_reference .*<U2"):
        pymedphys.gamma(position, ["10", "20", "30"], position, np.ones(3), 3, 1)


# Whether long double holds values beyond the range of float64. On some
# platforms, such as Windows, it is float64. pylint cannot see the attributes
# of numpy.finfo.
_LONG_DOUBLE_MAX = np.finfo(np.longdouble).max  # pylint: disable=no-member
_FLOAT64_MAX = np.finfo(np.float64).max  # pylint: disable=no-member
_LONG_DOUBLE_HAS_FLOAT64_RANGE = bool(_LONG_DOUBLE_MAX <= _FLOAT64_MAX)


@pytest.mark.skipif(
    _LONG_DOUBLE_HAS_FLOAT64_RANGE,
    reason="long double has the range of float64 on this platform",
)
@pytest.mark.parametrize("which", ["reference", "evaluation"])
def test_a_dose_beyond_the_range_of_float64_is_refused_as_infinite(which):
    position = np.arange(5.0)
    doses = {"reference": _BASE, "evaluation": _BASE * 1.01}
    doses[which] = _BASE.astype(np.longdouble) * np.longdouble("1e399")
    assert np.all(np.isfinite(doses[which]))

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(ValueError, match=f"dose_{which} must be finite"):
            pymedphys.gamma(
                position, doses["reference"], position, doses["evaluation"], 3, 1
            )


@pytest.mark.parametrize("dtype", [np.float32, np.float64])
def test_the_caller_s_reference_is_neither_changed_nor_required_writable(dtype):
    axes, reference, evaluation = _fields(2)
    reference = reference.astype(dtype)
    reference.flags.writeable = False
    before = reference.copy()

    pymedphys.gamma(axes, reference, axes, evaluation, 3, 3)

    np.testing.assert_array_equal(reference, before)
    assert reference.dtype == dtype


def test_a_masked_reference_keeps_its_mask_through_the_cast():
    # Only the dtype changes. The default normalisation dose still ignores
    # masked values, as the maximum of a masked array does, so it is 40 and
    # not the masked 500, and a float32 masked reference gives the result
    # of its float64 cast.
    position = np.arange(5.0)
    data = np.array([10.0, 20.0, 30.0, 40.0, 500.0])
    mask = [False, False, False, False, True]
    evaluation = np.array([10.0, 20.0, 30.0, 40.0, 50.0]) * 1.01

    typed = pymedphys.gamma(
        position,
        np.ma.masked_array(data.astype(np.float32), mask=mask),
        position,
        evaluation,
        3,
        1,
    )
    cast = pymedphys.gamma(
        position, np.ma.masked_array(data, mask=mask), position, evaluation, 3, 1
    )

    assert typed.settings.normalisation_dose == 40.0
    assert _observed(typed) == _observed(cast)


@pytest.mark.parametrize(
    "dtype, value",
    [
        pytest.param(np.float64, "inf", id="float64-infinite"),
        pytest.param(
            np.longdouble,
            "1e400",
            id="longdouble-beyond-float64",
            marks=pytest.mark.skipif(
                _LONG_DOUBLE_HAS_FLOAT64_RANGE,
                reason="long double has the range of float64 on this platform",
            ),
        ),
    ],
)
def test_a_positive_infinite_reference_dose_is_refused_even_where_masked(dtype, value):
    # The search compares the values under a mask with the cutoff too, and
    # positive infinity lies above every cutoff, so it would be analysed and
    # gamma could not be found for it. It is refused as an unmasked one is.
    position = np.arange(5.0)
    data = np.array([10.0, 20.0, 30.0, 40.0, 50.0], dtype=dtype)
    data[4] = dtype(value)
    reference = np.ma.masked_array(data, mask=[False, False, False, False, True])

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(ValueError, match="dose_reference must be finite"):
            pymedphys.gamma(position, reference, position, _BASE * 1.01, 3, 1)


def test_a_masked_negative_infinite_reference_dose_is_left_out_as_a_masked_nan_is():
    # Negative infinity lies below every cutoff, so the search never analyses
    # it, and a masked one gives the result that a masked NaN gives.
    position = np.arange(5.0)
    mask = [False, False, False, False, True]
    results = {
        value: pymedphys.gamma(
            position,
            np.ma.masked_array([10.0, 20.0, 30.0, 40.0, value], mask=mask),
            position,
            _BASE * 1.01,
            3,
            1,
        )
        for value in (-np.inf, np.nan)
    }

    assert results[-np.inf].analysed == 4
    assert np.isnan(results[-np.inf].gamma[4])
    assert _observed(results[-np.inf]) == _observed(results[np.nan])


def test_a_masked_reference_point_is_analysed_unless_filled_with_nan():
    # As the docstring of pymedphys.gamma says: the default normalisation
    # dose ignores masked values, but the cutoff and the search read the
    # value under the mask. Filling masked points with NaN, with
    # exclude_nan_reference, leaves them out.
    position = np.arange(3.0)
    reference = np.ma.masked_array(
        np.array([1.0, 2.0, 5.0], dtype=np.float32), mask=[False, False, True]
    )
    evaluation = np.array([1.0, 2.0, 2.0])

    masked = pymedphys.gamma(position, reference, position, evaluation, 3, 1)
    filled = pymedphys.gamma(
        position,
        np.ma.filled(reference.astype(float), np.nan),
        position,
        evaluation,
        3,
        1,
        exclude_nan_reference=True,
    )

    assert masked.settings.normalisation_dose == 2.0
    assert (masked.passed, masked.analysed) == (2, 3)
    assert (filled.passed, filled.analysed) == (2, 2)
    assert np.isnan(filled.gamma[2])


@pytest.mark.parametrize("dtype", [np.float32, np.int32])
def test_a_masked_evaluation_of_another_dtype_gives_the_result_of_its_float64_cast(
    dtype,
):
    # The evaluation is cast without a copy where it is already float64, and
    # a masked one of another dtype is cast as an unmasked one is.
    axes, reference, evaluation = _fields(2)
    mask = np.zeros(evaluation.shape, dtype=bool)
    mask[0, 0] = True
    typed = np.ma.masked_array(evaluation.astype(dtype), mask=mask)
    cast = np.ma.masked_array(typed.data.astype(np.float64), mask=mask)

    assert _observed(pymedphys.gamma(axes, reference, axes, typed, 3, 3)) == (
        _observed(pymedphys.gamma(axes, reference, axes, cast, 3, 3))
    )
