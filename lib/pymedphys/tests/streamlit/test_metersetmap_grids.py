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


"""The MetersetMap app caches named grids and their gamma results."""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys


def _fixed_field(mu):
    return pymedphys.Delivery(
        (0.0, mu),
        (0.0, 0.0),
        (0.0, 0.0),
        [[(5.0, 5.0)] * 80] * 2,
        [(5.0, 5.0)] * 2,
    )


def test_named_grid_batch_arithmetic_and_gamma_cache(monkeypatch):
    pytest.importorskip("streamlit")
    from pymedphys._streamlit.apps.metersetmap.main import (
        calculate_batch_metersetmap,
        calculate_gamma,
        calculate_metersetmap,
    )

    first, second = _fixed_field(10.0), _fixed_field(20.0)
    calculate_metersetmap.clear()
    calculate_gamma.clear()
    try:
        reference = calculate_batch_metersetmap([first, second])
        first_map = calculate_metersetmap(first)
        second_map = calculate_metersetmap(second)
        np.testing.assert_array_equal(
            reference.values, first_map.values + second_map.values
        )
        assert reference.dims == ("jaw", "mlc")

        calls = []
        gamma = pymedphys.gamma

        def record_call(*args, **kwargs):
            calls.append(args)
            return gamma(*args, **kwargs)

        monkeypatch.setattr(pymedphys, "gamma", record_call)
        config = {
            "dose_criterion_percent": 3,
            "distance_criterion_mm": 2,
            "interpolator": "scipy",
        }
        result = calculate_gamma(reference, reference, config)
        repeated = calculate_gamma(
            calculate_batch_metersetmap([first, second]), reference, config
        )
        assert isinstance(repeated, pymedphys.GammaGrid)
        assert len(calls) == 1
        assert result.percent_passed == 100
        np.testing.assert_array_equal(result.values, repeated.values)
        assert result.settings == repeated.settings

        changed = pymedphys.Grid(reference.values * 1.1, reference.coords)
        calculate_gamma(reference, changed, config)
        assert len(calls) == 2
    finally:
        calculate_gamma.clear()
        calculate_metersetmap.clear()
