# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2019 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


from pymedphys._imports import numpy as np

from pymedphys._mocks import wlutz
from pymedphys._mocks.profiles import (
    create_profile_function,
    create_square_field_function,
    gaussian_cdf,
    scaled_penumbra_sig,
)


def test_scaled_penumbra():
    profile_shoulder_edges = [0.7, 0.8, 0.9]

    for profile_shoulder_edge in profile_shoulder_edges:
        sig = scaled_penumbra_sig(profile_shoulder_edge)
        np.testing.assert_allclose(
            gaussian_cdf([-0.5, 0, 0.5], sig=sig),
            [1 - profile_shoulder_edge, 0.5, profile_shoulder_edge],
        )


def test_profile_function():
    x = [-5, -1, 0, 1, 3, 5, 7, 9, 10, 11, 15]
    centre = 5
    field_width = 10
    penumbra_width = 2
    expected_profile_values = [0, 0.2, 0.5, 0.8, 1, 1, 1, 0.8, 0.5, 0.2, 0]

    profile = create_profile_function(centre, field_width, penumbra_width)

    np.testing.assert_allclose(expected_profile_values, profile(x), atol=0.01)


def test_field_function():
    centre = [5, 5]
    side_length = 2
    penumbra_width = 0.3
    rotation = 10

    field = create_square_field_function(centre, side_length, penumbra_width, rotation)

    yy, xx = np.meshgrid([4, 5, 6], np.linspace(3, 7, 10), indexing="ij")

    expected_results = [
        [0.0, 0.0, 0.11, 0.29, 0.45, 0.62, 0.64, 0.06, 0.0, 0.0],
        [0.0, 0.0, 0.3, 0.97, 1.0, 1.0, 0.97, 0.3, 0.0, 0.0],
        [0.0, 0.0, 0.06, 0.64, 0.62, 0.45, 0.29, 0.11, 0.0, 0.0],
    ]

    field_values = np.round(field(xx, yy), 2)

    assert np.all(field_values == expected_results)


def test_off_centre_field_on_square_and_rectangular_images():
    # Half intensity at an edge, one quarter where two edges meet.
    # The other samples lie at least 16 standard deviations from an edge.
    x = [-8, 2, 5, 7]
    y = [0, 1, 8]
    expected = np.array([[0, 1, 0.5, 0], [0, 0.5, 0.25, 0], [0, 0, 0, 0]])
    for width in (3, 4):
        image = wlutz.create_test_image(
            x[:width],
            y,
            field_centre=(2, 0),
            field_side_lengths=(6, 2),
            field_penumbra=0.1,
            field_rotation=0,
            bb_centre=(2, 0),
            bb_diameter=1,
            bb_max_attenuation=0,
        )
        np.testing.assert_array_equal(image, expected[:, :width])
