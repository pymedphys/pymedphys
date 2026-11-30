# Copyright (C) 2026 Chen-Yang Su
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

import math
import os
import sys
import textwrap
from copy import deepcopy
from decimal import Decimal
from typing import Union, cast

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from pymedphys._base.delivery import DeliveryBase
from pymedphys._dicom import rtplan as _pmp_rtplan
from pymedphys._dicom.delivery import utilities
from pymedphys._utilities.controlpoints import find_relevant_control_points
from pymedphys._utilities.transforms import convert_IEC_angle_to_bipolar

dicom_path_or_dataset = Union[os.PathLike, "pydicom.Dataset", str]


def _load_dicom_file(filepath: os.PathLike) -> "pydicom.Dataset":
    dicom_dataset = pydicom.dcmread(filepath, force=True, stop_before_pixels=True)

    return dicom_dataset


def _pretty_print(string):
    sections = textwrap.dedent(string).split("\n\n")
    wrapped = ["\n".join(textwrap.wrap(section)) for section in sections]

    return "\n\n".join(wrapped)


def _check_for_supported_collimation_device(
    beam_limiting_device_sequence: "pydicom.Sequence",
):
    """Validate whether or not the beam limiting devices in use are
    supported for use by ``pymedphys.Delivery.from_dicom``.

    Parameters
    ----------
    beam_limiting_device_sequence
        The ``BeamLimitingDeviceSequence`` from within a single item
        within the ``BeamSequence`` of an RT Plan DICOM dataset.

    Raises
    ------
    ValueError
        If the device types are not contained within the supported
        configrations.

    """
    rt_beam_limiting_device_types = {
        item.RTBeamLimitingDeviceType for item in beam_limiting_device_sequence
    }

    supported_configurations = [{"MLCX", "ASYMY"}]

    if rt_beam_limiting_device_types not in supported_configurations:
        raise ValueError(
            _pretty_print(
                """\
                    Currently only DICOM files where the beam
                    limiting devices consist of one of the following
                    combinations are supported:

                    * {supported_configurations}

                    The provided RT Plan DICOM file has the
                    following:

                        {rt_beam_limiting_device_types}

                    This is not yet supported.
                    This is due to a range of assumptions being made
                    internally that assume a single jaw system.
                    There are some cases where this restriction is
                    too tight. Currently however there is not enough
                    testing data to appropriately implement these
                    cases.
                    If you would like to have your device supported
                    please consider uploading anonymised DICOM files
                    and their TRF counterparts to the following
                    issue
                    <https://github.com/pymedphys/pymedphys/issues/1142>.

                """
            ).format(
                supported_configurations="\n* ".join(
                    [str(item) for item in supported_configurations]
                ),
                rt_beam_limiting_device_types=rt_beam_limiting_device_types,
            )
        )


def _check_control_points_that_leave_out_a_device(
    beam_limiting_device_position_sequences, beam_limiting_device_sequence
):
    """Validate the control points that leave out a beam limiting device.

    After the first control point, an RT Plan lists only the devices
    whose positions change during the beam (PS3.3 C.8.8.14), so
    ``pymedphys.Delivery.from_dicom`` gives a device that is left out
    the positions it was last given. That reading holds only for a list
    of devices that the beam defines. A control point that lists every
    device of the beam is read as it always was.

    Parameters
    ----------
    beam_limiting_device_position_sequences
        The ``BeamLimitingDevicePositionSequence`` that applies at each
        control point of a beam, in control point order.
    beam_limiting_device_sequence
        The ``BeamLimitingDeviceSequence`` of that beam.

    Raises
    ------
    ValueError
        If a control point that leaves out one of the beam's devices
        has an empty ``BeamLimitingDevicePositionSequence``, or lists a
        device that the beam does not define.

    """
    defined_types = {
        item.RTBeamLimitingDeviceType for item in beam_limiting_device_sequence
    }

    for index, sequence in enumerate(beam_limiting_device_position_sequences):
        listed_types = {item.RTBeamLimitingDeviceType for item in sequence}

        if defined_types <= listed_types:
            continue

        if not listed_types:
            raise ValueError(
                "The Beam Limiting Device Position Sequence of control point "
                f"{index}, counting from 0, is empty. A control point at "
                "which no beam limiting device moves leaves the sequence out."
            )

        if not listed_types <= defined_types:
            raise ValueError(
                f"Control point {index}, counting from 0, leaves out a beam "
                "limiting device and lists one that the Beam Limiting Device "
                "Sequence of its beam does not define."
            )


def _gantry_movement_from_deltas(deltas, n_points):
    if n_points == 0:
        return []

    if not np.all(np.isfinite(deltas)):
        raise ValueError(
            "Cannot determine GantryRotationDirection for a beam segment "
            "with missing or non-finite gantry angle samples or an ambiguous "
            "180-degree step."
        )

    if any(abs(delta) >= 360.0 for delta in deltas):
        raise ValueError(
            "Cannot represent an intra-beam gantry rotation of 360 degrees or "
            "more between consecutive kept control points in DICOM without "
            "intermediate control points (PS3.3 C.8.8.14.8)."
        )

    movement = [
        "CW" if delta > 0 else "CC" if delta < 0 else "NONE" for delta in deltas
    ]
    movement.append("NONE")
    return movement


def _device_positions_by_type(control_point):
    return {
        item.RTBeamLimitingDeviceType: [
            Decimal(str(value)) for value in item.LeafJawPositions
        ]
        for item in control_point.get("BeamLimitingDevicePositionSequence", [])
    }


def _has_dynamic_control_point_change(control_points):
    """Return True if any written beam parameter changes across changing weight.

    Per DICOM PS3.3 Table C.8-50 (Beam Type), C.8.8.14.1, and C.8.8.14.5,
    a STATIC beam has no beam parameter changes while dose is delivered
    (between control points with different CumulativeMetersetWeight); changes
    between equal-weight control points stay STATIC.
    """
    for current_cp, next_cp in zip(control_points[:-1], control_points[1:]):
        if Decimal(str(next_cp.CumulativeMetersetWeight)) == Decimal(
            str(current_cp.CumulativeMetersetWeight)
        ):
            continue

        if current_cp.GantryRotationDirection != "NONE":
            return True
        if Decimal(str(next_cp.GantryAngle)) != Decimal(str(current_cp.GantryAngle)):
            return True
        if current_cp.BeamLimitingDeviceRotationDirection != "NONE":
            return True
        if Decimal(str(next_cp.BeamLimitingDeviceAngle)) != Decimal(
            str(current_cp.BeamLimitingDeviceAngle)
        ):
            return True
        if _device_positions_by_type(next_cp) != _device_positions_by_type(current_cp):
            return True

    return False


class DeliveryDicom(DeliveryBase):
    @classmethod
    def from_dicom(cls, rtplan: dicom_path_or_dataset, fraction_group_number=None):
        """Create a ``pymedphys.Delivery`` object from an RT Plan DICOM
        dataset.

        Parameters
        ----------
        rtplan : pydicom.Dataset or pathlib.Path
            An RT Plan DICOM dataset, or the filepath to such a dataset.
        fraction_group_number : 'all' or int, optional
            This parameter is only required when there are more than one
            perscriptions within the provided RT plan file. This
            represents the particular perscription to be converted. The
            number required here must match the corresponding
            FractionGroupNumber within the RT plan file. You may also
            provide 'all' here and all fraction groups will be exported
            as a dictionary of pymedphys.Delivery indexed by the
            FractionGroupNumber.

        Returns
        -------
        delivery : pymedphys.Delivery or dict of pymedphys.Delivery

        """

        if isinstance(rtplan, pydicom.Dataset):
            rtplan_dataset = cast(pydicom.Dataset, rtplan)
        else:
            rtplan_filepath = cast(os.PathLike, rtplan)
            rtplan_dataset = _load_dicom_file(rtplan_filepath)

        if str(fraction_group_number).lower() == "all":
            return cls._load_all_fraction_groups(rtplan_dataset)

        if fraction_group_number is None:
            fraction_groups = rtplan_dataset.FractionGroupSequence
            fraction_group_numbers = [
                fraction_group.FractionGroupNumber for fraction_group in fraction_groups
            ]

            if len(fraction_group_numbers) == 1:
                fraction_group_number = fraction_group_numbers[0]
            else:
                raise ValueError(
                    "There is more than one fraction group in this DICOM plan, please provide"
                    " the `fraction_group_number` parameter to define which one to pull.\n"
                    f"   Fraction numbers to choose from are: {fraction_group_numbers}"
                )

        (
            beam_sequence,
            metersets,
        ) = _pmp_rtplan.get_fraction_group_beam_sequence_and_meterset(
            rtplan_dataset, fraction_group_number
        )

        delivery_data_by_beam_sequence = []
        for beam, meterset in zip(beam_sequence, metersets):
            delivery_data_by_beam_sequence.append(cls._from_dicom_beam(beam, meterset))

        return cls.combine(*delivery_data_by_beam_sequence)

    def to_dicom(self, dicom_template, fraction_group_number=None):
        """Write this delivery into a copy of an RT Plan template.

        Parameters
        ----------
        dicom_template : pydicom.Dataset
            An RT Plan whose beams each have a single gantry angle, with
            no two beams of a fraction group less than 0.2 degree apart on
            the circle. The delivery's control points are assigned by
            circular gantry angle (modulo 360 degrees) to the beams of the
            fraction group written, each to the beam within a tolerance of
            its own angle: half the smallest circular spacing between that
            fraction group's beam angles, less 0.1 degree, and at most
            3 degrees, which is the tolerance for a fraction group with one
            beam. Control points with no change in monitor units on either
            side are left out. Each beam must define one ASYMY jaw pair and
            one MLCX beam limiting device.
        fraction_group_number : int, optional
            The fraction group to write. By default, the template's only
            fraction group, or the one whose Beam Metersets and gantry
            angles match the delivery's (using each candidate fraction
            group's circular beam tolerance, capped at 3 degrees).

        Returns
        -------
        pydicom.Dataset
            A copy of the template with only that fraction group and its
            beams, holding this delivery's control points and Beam
            Metersets.

        Raises
        ------
        ValueError
            If a template beam does not define exactly one ASYMY and one
            MLCX beam limiting device, if its Final Cumulative Meterset
            Weight is not a positive, finite number or is below
            ``sys.float_info.min``, where a float no longer has full
            precision, if no single fraction group matches the entire
            delivery, if any kept control point or irradiated interval does
            not fall within the gantry angle tolerance of a template beam or
            leaves a template beam empty, if gantry angle assignment is
            ambiguous (an exact tie or an irradiated interval whose samples
            favour different beams) or matches a beam non-contiguously, if a
            beam segment's gantry rotation direction cannot be determined
            because of a non-finite gantry sample or an exact 180-degree
            step, or if an intra-beam segment records a net gantry rotation
            of 360 degrees or more that cannot be represented between two
            consecutive control points (PS3.3 C.8.8.14.8).

        Notes
        -----
        Every control point is written with ASYMY and MLCX positions,
        in whatever order the template lists the devices, including
        where a template control point leaves a device out. Cumulative
        Meterset Weights are written on the scale of the template beam's
        Final Cumulative Meterset Weight, which the weight at the end of
        the beam equals (PS3.3 C.8.8.14); a beam without one is given a
        Final Cumulative Meterset Weight of 1. Each weight is written to
        within a millionth of the final weight, whatever that scale is:
        with six decimal places, with more where the final weight is
        below 1, and with seven significant figures where those do not
        fit the 16 characters of a Decimal String. After the first
        control point, whose Cumulative Dose Reference Coefficients
        PS3.3 C.8.8.14.7 defines as zero, the coefficients in each
        Referenced Dose Reference Sequence are left empty, because they
        come from the dose calculated for the template, which a delivery
        does not record. Other control point attributes are copied from
        the template's first control point for the first, and from its
        last control point for the rest.

        Gantry angles and template-beam spacing wrap modulo 360 degrees
        across the +/-180 degree boundary, with decimal spacing and
        floating-point round-off handling at inclusive boundaries, so
        beams at 179.9 and 180.1 degrees have a 0-degree tolerance and
        beams at 179 and 181 degrees have a 0.9-degree tolerance that
        includes samples at 179.9 and 180.1 degrees. Both endpoints of
        every irradiated interval (consecutive control points with
        changing monitor units) are kept together in one beam; when
        multiple template beams cover an interval within tolerance, one
        beam must be strictly closer to every sample in the interval.
        Every kept irradiated run must be assigned and every template
        beam in the selected fraction group must receive control points;
        both automatic fraction-group selection and export enforce this
        complete-coverage check.

        ``GantryRotationDirection`` (PS3.3 Table C.8-50, C.8.8.14.8) is
        inferred per beam segment by summing each recorded gantry step
        between consecutive kept control points the short way round modulo
        360 degrees, including constant-MU samples dropped by filtering
        and trajectories preserved by ``Delivery.from_icom``,
        ``Delivery.combine``, and ``Delivery.merge``. When intermediate
        samples were discarded before ``Delivery`` construction, direction
        is inferred by the shorter circular arc between the remaining
        endpoints. Non-finite samples between separate beams are ignored;
        within a beam segment, non-finite samples, exact 180-degree single
        steps, or net rotations of 360 degrees or more (which cannot be
        encoded by two control-point endpoints and one direction) raise
        ``ValueError``.

        When a template beam has ``BeamType`` set to ``STATIC`` and any
        written beam parameter (gantry angle or rotation direction,
        collimator angle or rotation direction, ``ASYMY`` jaw positions,
        or ``MLCX`` leaf positions) changes across consecutive control
        points with different ``CumulativeMetersetWeight``, ``BeamType``
        is updated to ``DYNAMIC``; parameter changes between equal-weight
        control points keep ``STATIC`` (PS3.3 Table C.8-50, C.8.8.14.1,
        and C.8.8.14.5).
        """
        filtered = self._filter_cps()
        if fraction_group_number is None:
            fraction_group_number = self._fraction_group_number(dicom_template)

        single_fraction_group_template = _pmp_rtplan.convert_to_one_fraction_group(
            dicom_template, fraction_group_number
        )

        template_gantry_angles = _pmp_rtplan.get_gantry_angles_from_dicom(
            single_fraction_group_template
        )

        gantry_tol = utilities.gantry_tol_from_gantry_angles(template_gantry_angles)

        masks = filtered._gantry_angle_masks(  # pylint: disable = protected-access
            template_gantry_angles, gantry_tol
        )

        # Compute each kept segment's net gantry rotation independently so
        # inter-field gaps (such as missing beam-off angles between beams)
        # cannot affect later beams, while preserving beam-off rewinds from
        # unfiltered deliveries and from Delivery.from_icom / combine / merge.
        relevant_indices = np.where(find_relevant_control_points(self.monitor_units))[0]
        segment_deltas = self._resolved_segment_gantry_deltas(relevant_indices)

        fraction_index = _pmp_rtplan.get_fraction_group_index(
            single_fraction_group_template, fraction_group_number
        )

        single_beam_dicoms = []
        for beam_index, mask in enumerate(masks):
            masked_delivery_data = filtered._apply_mask_to_delivery_data(mask)  # pylint: disable = protected-access
            mask_indices = np.where(mask)[0]
            if len(mask_indices) >= 2:
                beam_deltas = segment_deltas[mask_indices[0] : mask_indices[-1]]
            else:
                beam_deltas = ()
            single_beam_dicoms.append(
                masked_delivery_data._to_dicom_beam(  # pylint: disable = protected-access
                    single_fraction_group_template,
                    beam_index,
                    fraction_index,
                    beam_deltas,
                )
            )

        return _pmp_rtplan.merge_beam_sequences(single_beam_dicoms)

    @classmethod
    def _load_all_fraction_groups_from_file(cls, filepath):
        return cls._load_all_fraction_groups(_load_dicom_file(filepath))

    @classmethod
    def _load_all_fraction_groups(cls, dicom_dataset):
        fraction_group_numbers = tuple(
            fraction_group.FractionGroupNumber
            for fraction_group in dicom_dataset.FractionGroupSequence
        )

        all_fraction_groups = {
            fraction_group_number: cls.from_dicom(dicom_dataset, fraction_group_number)
            for fraction_group_number in fraction_group_numbers
        }

        return all_fraction_groups

    @classmethod
    def _from_dicom_file(cls, filepath, fraction_group_number):
        return cls.from_dicom(_load_dicom_file(filepath), fraction_group_number)

    @classmethod
    def _from_dicom_beam(cls, beam, meterset):
        if meterset is None:
            raise ValueError("Meterset should never be None")

        beam_limiting_device_sequence = beam.BeamLimitingDeviceSequence
        _check_for_supported_collimation_device(beam_limiting_device_sequence)

        mlc_sequence = [
            item
            for item in beam_limiting_device_sequence
            if item.RTBeamLimitingDeviceType == "MLCX"
        ]

        if len(mlc_sequence) != 1:
            raise ValueError("Expected there to be only one device labelled as MLCX")

        mlc_limiting_device = mlc_sequence[0]

        leaf_boundaries = mlc_limiting_device.LeafPositionBoundaries
        leaf_widths = np.diff(leaf_boundaries)

        if mlc_limiting_device.NumberOfLeafJawPairs != len(leaf_widths):
            raise ValueError(
                "Expected number of leaf pairs to be the same as "
                "the length of leaf widths"
            )

        num_leaves = len(leaf_widths)

        control_points = beam.ControlPointSequence

        beam_limiting_device_position_sequences = (
            _pmp_rtplan.get_cp_attribute_leaning_on_prior(
                control_points, "BeamLimitingDevicePositionSequence"
            )
        )
        _check_control_points_that_leave_out_a_device(
            beam_limiting_device_position_sequences, beam_limiting_device_sequence
        )

        dicom_mlcs = _pmp_rtplan.get_leaf_jaw_positions_for_type(
            beam_limiting_device_position_sequences, "MLCX"
        )

        mlcs = [
            np.array(
                [-np.array(mlc[0:num_leaves][::-1]), np.array(mlc[num_leaves::][::-1])][
                    ::-1
                ]
            ).T
            for mlc in dicom_mlcs
        ]

        dicom_jaw = _pmp_rtplan.get_leaf_jaw_positions_for_type(
            beam_limiting_device_position_sequences, "ASYMY"
        )

        jaw = np.array(dicom_jaw)

        second_col = deepcopy(jaw[:, 1])

        jaw[:, 1] = jaw[:, 0]
        jaw[:, 0] = second_col

        jaw[:, 1] = -jaw[:, 1]

        final_mu_weight = np.array(beam.FinalCumulativeMetersetWeight)

        if final_mu_weight is None:
            raise ValueError("FinalCumulativeMetersetWeight should not be None")

        # https://dicom.innolitics.com/ciods/rt-plan/rt-beams/300a00b0/300a0111/300a0134
        # http://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.8.14.html#sect_C.8.8.14.1

        cumulative_meterset_weight = [
            control_point.CumulativeMetersetWeight for control_point in control_points
        ]

        for weight in cumulative_meterset_weight:
            if weight is None:
                raise ValueError(
                    "Cumulative Meterset weight not set within DICOM RT plan file. "
                    "This may be due to the plan being exported from a planning system "
                    "without the dose being calculated."
                )

        # The weight is divided by the final weight first, so that a large
        # weight does not overflow its product with the meterset. The NumPy
        # value comes first, so that the result stays a NumPy float.
        mu = [
            (np.array(weight) / final_mu_weight) * meterset
            for control_point, weight in zip(control_points, cumulative_meterset_weight)
        ]

        gantry_angles = convert_IEC_angle_to_bipolar(
            _pmp_rtplan.get_cp_attribute_leaning_on_prior(control_points, "GantryAngle")
        )

        collimator_angles = convert_IEC_angle_to_bipolar(
            _pmp_rtplan.get_cp_attribute_leaning_on_prior(
                control_points, "BeamLimitingDeviceAngle"
            )
        )

        return cls(mu, gantry_angles, collimator_angles, mlcs, jaw)

    def _to_dicom_beam(
        self, dicom_template, beam_index, fraction_index, gantry_step_deltas
    ):
        created_dicom = deepcopy(dicom_template)
        data_converted = self._coordinate_convert(gantry_step_deltas)

        beam = created_dicom.BeamSequence[beam_index]

        device_types = [
            device.get("RTBeamLimitingDeviceType")
            for device in beam.get("BeamLimitingDeviceSequence", [])
        ]
        if device_types.count("ASYMY") != 1 or device_types.count("MLCX") != 1:
            raise ValueError(
                "Delivery.to_dicom needs each template beam to define one "
                "ASYMY and one MLCX beam limiting device, the jaws and MLC "
                "whose positions it writes."
            )

        # Required (Type 1C) once the control points have weights.
        if beam.get("FinalCumulativeMetersetWeight") in (None, ""):
            beam.FinalCumulativeMetersetWeight = 1

        # The scale of the weights that are written. Below the smallest
        # normal float, the weights could not be scaled at full precision.
        final_cumulative_meterset_weight = beam.FinalCumulativeMetersetWeight
        if not (
            math.isfinite(final_cumulative_meterset_weight)
            and final_cumulative_meterset_weight >= sys.float_info.min
        ):
            raise ValueError(
                "Delivery.to_dicom needs each template beam's Final "
                "Cumulative Meterset Weight to be a positive, finite number "
                "that a float holds at full precision, because it is the "
                "scale of the weights that are written."
            )

        cp_sequence = beam.ControlPointSequence
        initial_cp = cp_sequence[0]
        subsequent_cp = cp_sequence[-1]

        all_control_points = _pmp_rtplan.build_control_points(
            initial_cp,
            subsequent_cp,
            data_converted,
            final_cumulative_meterset_weight,
        )

        # PS3.3 Table C.8-50, C.8.8.14.1, and C.8.8.14.5: any beam parameter
        # change (gantry, collimator, jaws, or MLC) across changing
        # CumulativeMetersetWeight makes the beam DYNAMIC; changes between
        # equal-weight control points can stay STATIC.
        if beam.get("BeamType") == "STATIC" and _has_dynamic_control_point_change(
            all_control_points
        ):
            beam.BeamType = "DYNAMIC"

        beam_meterset = "{:.6f}".format(data_converted["monitor_units"][-1])
        _pmp_rtplan.replace_fraction_group(
            created_dicom, beam_meterset, beam_index, fraction_index
        )
        _pmp_rtplan.replace_beam_sequence(created_dicom, all_control_points, beam_index)

        return created_dicom

    def _matches_fraction_group(
        self, dicom_dataset, fraction_group_number, gantry_tol=3, meterset_tol=0.5
    ):
        filtered = self._filter_cps()
        dicom_metersets = _pmp_rtplan.get_fraction_group_beam_sequence_and_meterset(
            dicom_dataset, fraction_group_number
        )[1]

        rtplan_with_single_fraction_group = _pmp_rtplan.convert_to_one_fraction_group(
            dicom_dataset, fraction_group_number
        )

        gantry_angles = _pmp_rtplan.get_gantry_angles_from_dicom(
            rtplan_with_single_fraction_group
        )
        effective_gantry_tol = min(
            gantry_tol, utilities.gantry_tol_from_gantry_angles(gantry_angles)
        )

        try:
            delivery_metersets = filtered._metersets(  # pylint: disable = protected-access
                gantry_angles, effective_gantry_tol, allow_missing_angles=False
            )
            if len(delivery_metersets) != len(dicom_metersets):
                return False
            maximmum_diff = np.max(
                np.abs(np.array(dicom_metersets) - np.array(delivery_metersets))
            )
        except ValueError:
            maximmum_diff = np.inf

        return maximmum_diff <= meterset_tol

    def _fraction_group_number(self, dicom_template, gantry_tol=3, meterset_tol=0.5):
        fraction_groups = dicom_template.FractionGroupSequence

        if len(fraction_groups) == 1:
            return fraction_groups[0].FractionGroupNumber

        fraction_group_numbers = [
            fraction_group.FractionGroupNumber for fraction_group in fraction_groups
        ]

        fraction_group_matches = np.array(
            [
                self._matches_fraction_group(
                    dicom_template,
                    fraction_group_number,
                    gantry_tol=gantry_tol,
                    meterset_tol=meterset_tol,
                )
                for fraction_group_number in fraction_group_numbers
            ]
        )

        if np.sum(fraction_group_matches) < 1:
            raise ValueError(
                "A fraction group was not able to be found with the metersets "
                "and gantry angles defined by the tolerances provided. "
                "Please manually define the fraction group number."
            )

        if np.sum(fraction_group_matches) > 1:
            raise ValueError(
                "More than one fraction group was found that had metersets "
                "and gantry angles within the tolerances provided. "
                "Please manually define the fraction group number."
            )

        fraction_group_number = np.array(fraction_group_numbers)[fraction_group_matches]

        return fraction_group_number

    def _coordinate_convert(self, gantry_step_deltas):
        monitor_units = self.monitor_units
        mlc = utilities.mlc_dd2dcm(self.mlc)
        jaw = utilities.jaw_dd2dcm(self.jaw)
        gantry_angle, _ = utilities.angle_dd2dcm(self.gantry)
        gantry_movement = _gantry_movement_from_deltas(
            gantry_step_deltas, len(self.gantry)
        )
        collimator_angle, collimator_movement = utilities.angle_dd2dcm(self.collimator)

        return {
            "monitor_units": monitor_units,
            "mlc": mlc,
            "jaw": jaw,
            "gantry_angle": gantry_angle,
            "gantry_movement": gantry_movement,
            "collimator_angle": collimator_angle,
            "collimator_movement": collimator_movement,
        }
