# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2019 Cancer Care Associates and Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import functools
import re

from pymedphys._imports import numpy as np

import pymedphys._base.delivery
import pymedphys._utilities.transforms

from . import utility


class DeliveryMonaco(
    pymedphys._base.delivery.DeliveryBase  # pylint: disable = protected-access
):
    @classmethod
    def from_monaco(cls, tel_path):
        """Create a Delivery from a Monaco TEL file.

        Parameters
        ----------
        tel_path : path-like
            The Monaco TEL file of the plan.

        Returns
        -------
        Delivery
            The cumulative monitor units, the gantry and collimator
            angles, and the MLC and jaw positions at each control point.
            A static segment gives a control point at its start and one
            at its end.

        Raises
        ------
        ValueError
            If, within one dynamic run, an angle of exactly 180 degrees
            has two equally near control points at other angles whose
            signs differ, as for 170, 180 and 190 degrees.

        Notes
        -----
        Gantry and collimator angles are returned from -180 to 180
        degrees. Each static segment (a record marked ``2,2``) is
        converted on its own: its angle of exactly 180 degrees is
        returned as 180 whatever beams are beside it, as for the four
        fields of a box at 0, 90, 180 and 270 degrees, which read 0, 90,
        180 and -90. The records of a dynamic beam (marked ``1,1``) that
        follow one another with increasing monitor units are converted
        together, so an arc stays continuous. Within such a run an angle
        of exactly 180 degrees takes the sign of the nearest control
        point at another angle, and stays 180 where that control point
        is at 0 or 360 degrees. An arc that ends at 180 degrees after
        190 degrees therefore ends at -180, and a static segment at 180
        degrees after it is 180. These are one orientation, as +180 and
        -180 degrees are in the circular rule of ``Delivery.metersetmap``
        and ``Delivery.to_dicom``, which still refuses an ambiguous
        transition such as 179 to -179 degrees. A selection by gantry
        angle in ``Delivery.metersetmap`` selects by shortest circular
        distance, so 180 and -180 degrees select the same control points.
        """
        read_tel_contents = utility.create_read_monaco_file()
        tel_contents = read_tel_contents(tel_path)

        return cls(*delivery_from_tel_plan_contents(tel_contents))


def delivery_from_tel_plan_contents(tel_contents):
    pattern = get_control_point_pattern()
    all_controlpoint_results = re.findall(pattern, tel_contents)

    mu = np.cumsum([float(result[4]) for result in all_controlpoint_results]).tolist()

    iec_gantry_angle = np.array(
        [float(result[2]) for result in all_controlpoint_results]
    )
    iec_coll_angle = np.array([float(result[3]) for result in all_controlpoint_results])

    # Angles are converted over runs of control points. A run ends where the
    # cumulative MU does not increase. A static segment ("2,2") is a run of its
    # own, so that the static beams of a plan do not influence one another: a
    # lone beam at 180 degrees is 180, not the sign of the beams beside it.
    # Dynamic records ("1,1") keep their runs, so that an arc stays continuous.
    is_static = np.array(
        [result[1] == "2,2" for result in all_controlpoint_results], dtype=bool
    )
    diff_mu = np.diff(mu)
    new_beam_cps = np.where((diff_mu == 0) | is_static[1:] | is_static[:-1])[0] + 1
    new_beam_cps = np.concatenate([[0], new_beam_cps, [None]])

    bipolar_gantry_angles = []
    bipolar_coll_angles = []
    for cp_start, cp_end in zip(new_beam_cps[0:-1], new_beam_cps[1::]):
        slc = slice(cp_start, cp_end)

        bipolar_gantry_angles.append(
            pymedphys._utilities.transforms.convert_IEC_angle_to_bipolar(  # pylint: disable = protected-access
                iec_gantry_angle[slc]
            )
        )

        bipolar_coll_angles.append(
            pymedphys._utilities.transforms.convert_IEC_angle_to_bipolar(  # pylint: disable = protected-access
                iec_coll_angle[slc]
            )
        )

    bipolar_gantry_angle = np.concatenate(bipolar_gantry_angles).tolist()
    bipolar_coll_angle = np.concatenate(bipolar_coll_angles).tolist()

    mlcs = [convert_mlc_string(result[0]) for result in all_controlpoint_results]

    jaw_gap = np.array([float(result[5]) for result in all_controlpoint_results])
    jaw_field_centre = np.array(
        [float(result[6]) for result in all_controlpoint_results]
    )
    jaw_a = jaw_field_centre + jaw_gap / 2
    jaw_b = -(jaw_field_centre - jaw_gap / 2)
    jaws = np.vstack([jaw_a, jaw_b]).T.tolist()

    for i in range(len(mu) - 1, -1, -1):
        result = all_controlpoint_results[i]
        if result[1] == "2,2":  #  A nasty hack to attempt to find static fields
            if i == 0:
                mu = [0] + mu
            else:
                mu = mu[0:i] + [mu[i - 1]] + mu[i::]

            bipolar_gantry_angle = (
                bipolar_gantry_angle[0:i]
                + [bipolar_gantry_angle[i]]
                + bipolar_gantry_angle[i::]
            )

            bipolar_coll_angle = (
                bipolar_coll_angle[0:i]
                + [bipolar_coll_angle[i]]
                + bipolar_coll_angle[i::]
            )

            mlcs = mlcs[0:i] + [mlcs[i]] + mlcs[i::]
            jaws = jaws[0:i] + [jaws[i]] + jaws[i::]
        elif result[1] != "1,1":
            raise ValueError(
                "Detection for static or dynamic control points has fallen down"
            )

    return mu, bipolar_gantry_angle, bipolar_coll_angle, mlcs, jaws


def convert_mlc_string(mlc_string):
    mlcs = np.array(mlc_string.replace(" ", "").replace("\n", ",").split(",")).astype(
        float
    )
    mlcs = mlcs.reshape((80, 2))

    mlcs[:, 0] = -mlcs[:, 0]
    mlcs = np.fliplr(np.flipud(mlcs))

    return mlcs


@functools.lru_cache(maxsize=1)
def get_control_point_pattern():
    mlc_pos_pattern = r" *-?\d+\.\d+"
    ten_mlc_pos_pattern = ",".join([mlc_pos_pattern] * 10)
    sixteen_rows_of_mlcs_pattern = "\n".join([ten_mlc_pos_pattern] * 16)

    ones_or_twos = "\n".join([",".join([r"\d"] * 6)] * 13)

    decimal_param = r"-?\d+\.\d+"
    optional_decimal_param = r"-?\d+(?:\.\d+)?"

    monaco_5_51_10_addition = f"(?:,{optional_decimal_param},{optional_decimal_param})?"

    parameters = (
        r"(\d,\d)"
        "\n"
        f"{decimal_param},({optional_decimal_param})\n"
        f"({optional_decimal_param}){monaco_5_51_10_addition}\n"
        f"{decimal_param},{decimal_param},{decimal_param},{decimal_param}\n"
        f"({decimal_param}),{decimal_param},{decimal_param},{decimal_param}\n"
        f"{optional_decimal_param},({optional_decimal_param}),{optional_decimal_param},({optional_decimal_param})"
    )

    total_pattern = f"({sixteen_rows_of_mlcs_pattern})\n{ones_or_twos}\n{parameters}"

    return total_pattern
