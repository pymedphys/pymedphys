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

"""Compare one planned field with the combined MU of two synthetic deliveries."""

import numpy as np

import pymedphys


def field(mu):
    # Two control points, three leaf pairs, and one fixed gantry angle.
    leaves = np.empty((2, 3, 2))
    leaves[:] = (4.0, 3.0)
    return pymedphys.Delivery([0, mu], [0, 0], [0, 0], leaves, [(3.0, 4.0)] * 2)


def compare(plan, deliveries):
    """Sum deliveries from the same geometry and compare against the plan."""
    geometry = {"spacing": 1, "leaf_pair_widths": (4, 4, 4), "max_leaf_gap": 40}
    reference = plan.metersetmap_grid(**geometry)
    total = np.zeros(reference.shape)
    count = 0
    for delivery in deliveries:
        measured = delivery.metersetmap_grid(**geometry)
        total += measured.reorder_like(reference).values
        count += 1
    if not count:
        raise ValueError("Supply at least one delivered field.")
    evaluation = reference.with_values(total)
    return pymedphys.gamma(
        reference,
        evaluation,
        dose_criterion_percent=2,
        distance_criterion_mm=0.5,
        normalisation="local",
        gamma_cap=2,
    )


if __name__ == "__main__":
    result = compare(field(100), [field(40), field(59)])
    counts = result.counts
    if counts.analysed:
        print(
            f"{counts.percent_passed:.2f}% passed "
            f"({counts.passed} of {counts.analysed} analysed points). "
            f"Gamma capped at {result.settings.gamma_cap:g}."
        )
    else:
        print("No points analysed. Check the cutoff and delivered MU.")
