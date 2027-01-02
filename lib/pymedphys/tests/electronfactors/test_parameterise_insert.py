# Copyright (C) 2026 Vishu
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

"""Equivalent-ellipse parameterisation of an electron insert."""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys._electronfactors import core


def test_elliptical_insert_is_parameterised_by_its_axes():
    # An off-centre ellipse, 6 cm by 4 cm, is its own equivalent ellipse.
    theta = np.linspace(0, 2 * np.pi, 120, endpoint=False)
    x = 3 * np.cos(theta) + 0.5
    y = 2 * np.sin(theta) - 0.25

    width, length, circle_centre = core.parameterise_insert(x, y)

    assert width == pytest.approx(4, abs=0.05)
    assert length == pytest.approx(6, abs=0.05)
    np.testing.assert_allclose(circle_centre, [0.5, -0.25], atol=0.05)


L_SHAPE_WIDTH = 8 - 4 * np.sqrt(2)


def _l_shape():
    # An L with arms 2 cm thick. The largest circle touches both outer edges
    # and the inner corner.
    x = np.array([0, 10, 10, 2, 2, 0])
    y = np.array([0, 0, 2, 2, 10, 10])
    return x, y


def test_l_shape_matches_the_analytic_largest_circle():
    x, y = _l_shape()

    width, _, circle_centre = core.parameterise_insert(x, y)

    assert width == pytest.approx(L_SHAPE_WIDTH, abs=1e-4)
    np.testing.assert_allclose(circle_centre, [L_SHAPE_WIDTH / 2] * 2, atol=1e-3)


def test_l_shape_width_is_the_same_on_every_run():
    x, y = _l_shape()

    widths = [core.parameterise_insert(x, y)[0] for _ in range(10)]

    assert len(set(widths)) == 1


def test_non_square_rectangle_width_is_exact():
    # A 10 by 4 cm rectangle: the largest circle has diameter 4 cm. Older
    # Shapely releases needed over a million search cells for this shape.
    x = np.array([0, 10, 10, 0])
    y = np.array([0, 0, 4, 4])

    width, _, _ = core.parameterise_insert(x, y)

    assert width == pytest.approx(4, abs=1e-4)


def test_tapered_rectangle_matches_the_analytic_largest_circle():
    # The circle touches the bottom, the right edge, and the sloping top.
    # The random search used in 0.41.0 could underestimate this width.
    slope = 0.5 / 20
    x = np.array([0, 20, 20, 0])
    y = np.array([0, 0, 4, 3.5])

    width, _, _ = core.parameterise_insert(x, y)

    radius = 4 / (1 + slope + np.sqrt(1 + slope**2))
    assert width == pytest.approx(2 * radius, abs=1e-4)


def test_callback_is_called_once_with_the_final_circle():
    x, y = _l_shape()
    calls = []

    def record(centre, objective, accepted):
        calls.append((np.array(centre), objective, accepted))

    width, _, circle_centre = core.parameterise_insert(x, y, callback=record)

    assert len(calls) == 1
    np.testing.assert_allclose(calls[0][0], circle_centre)
    assert calls[0][1] == pytest.approx(-width / 2)
    assert calls[0][2] is True
