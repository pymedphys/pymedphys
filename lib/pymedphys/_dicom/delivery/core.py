# Copyright (C) 2026 Matthew Jennings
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

# The reader, the writer and their shared helpers read one RT Plan together.
# pylint: disable = too-many-lines

import math
import os
import sys
import textwrap
from copy import deepcopy
from typing import Self, SupportsFloat, Union, cast

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from pymedphys._base.delivery import DeliveryBase
from pymedphys._dicom import rtplan as _pmp_rtplan
from pymedphys._dicom.delivery import gantry, utilities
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


def _is_absent_or_empty(value: object) -> bool:
    # pydicom reads an empty value from a file as None, and keeps "" when a
    # value is set to an empty string; callers pass None for an absent one.
    return value is None or (isinstance(value, str) and not value.strip())


def _is_absent_empty_or_zero(value: SupportsFloat | str | None) -> bool:
    return value is None or _is_absent_or_empty(value) or float(value) == 0


def _delivers_meterset(
    beam: "pydicom.Dataset", beam_meterset: SupportsFloat | str | None
) -> bool:
    """Classify a fraction group's beam before reading its geometry."""
    if beam.get("TreatmentDeliveryType") == "SETUP":
        return False

    if beam_meterset is None or _is_absent_or_empty(beam_meterset):
        raise ValueError(
            f"Beam {getattr(beam, 'BeamNumber', '?')} is not a SETUP beam and "
            "its fraction group gives it no Beam Meterset (300A,0086), so "
            "the meterset that it delivers is unknown. Give the beam a "
            "Beam Meterset, which is zero when it delivers none."
        )

    return float(beam_meterset) != 0


def _fraction_group_beams_and_metersets(rtplan_dataset, fraction_group_number):
    """The beams that a fraction group references, with the Beam Meterset
    that the group gives for each, or ``None`` where it gives none.

    A fraction group that declares zero beams (Number of Beams (300A,0080))
    and has no Referenced Beam Sequence, or an empty one, references none.
    A group with a positive count requires at least one reference, and an
    empty sequence with a missing or negative count is an error. Each
    referenced Beam Number must identify exactly one beam of the plan.
    """
    fraction_group_index = _pmp_rtplan.get_fraction_group_index(
        rtplan_dataset, fraction_group_number
    )
    fraction_group = rtplan_dataset.FractionGroupSequence[fraction_group_index]

    if (
        "ReferencedBeamSequence" not in fraction_group
        and fraction_group.get("NumberOfBeams") == 0
    ):
        return [], []

    referenced_beams = fraction_group.ReferencedBeamSequence
    if not referenced_beams:
        number_of_beams = fraction_group.get("NumberOfBeams")
        if number_of_beams is not None and number_of_beams > 0:
            raise ValueError(
                f"Fraction group {fraction_group_number} declares beams but its "
                "Referenced Beam Sequence is empty."
            )
        if number_of_beams != 0:
            raise ValueError(
                f"Fraction group {fraction_group_number} has an empty Referenced "
                "Beam Sequence, so its Number of Beams (300A,0080) must be 0, "
                f"but it is {'missing' if number_of_beams is None else number_of_beams}."
            )
        return [], []

    beams_by_number: dict = {}
    for beam in rtplan_dataset.BeamSequence:
        beams_by_number.setdefault(beam.BeamNumber, []).append(beam)

    beams = []
    for referenced_beam in referenced_beams:
        candidates = beams_by_number[referenced_beam.ReferencedBeamNumber]
        if len(candidates) != 1:
            raise ValueError(
                f"Fraction group {fraction_group_number} references Beam Number "
                f"{referenced_beam.ReferencedBeamNumber}, which more than one beam "
                "of the plan's Beam Sequence has, so the beam it references "
                "is unknown."
            )
        beams.append(candidates[0])
    # Beam Meterset (300A,0086) is optional (Type 3), so it may be absent.
    metersets = [
        getattr(referenced_beam, "BeamMeterset", None)
        for referenced_beam in referenced_beams
    ]
    for beam, meterset in zip(beams, metersets, strict=True):
        if (
            beam.get("TreatmentDeliveryType") != "SETUP"
            and meterset is not None
            and not _is_absent_or_empty(meterset)
            and not math.isfinite(float(meterset))
        ):
            raise ValueError(
                f"Fraction group {fraction_group_number} has a non-finite "
                "Beam Meterset (300A,0086)."
            )

    return beams, metersets


def _template_with_only_beam(dicom_template, beam_index, fraction_index):
    """A copy of the template holding only one of its beams, with its
    Referenced Beam, so that ``merge_beam_sequences`` can join it to the
    beams that are written."""
    created_dicom = deepcopy(dicom_template)
    fraction_group = created_dicom.FractionGroupSequence[fraction_index]
    fraction_group.ReferencedBeamSequence = [
        fraction_group.ReferencedBeamSequence[beam_index]
    ]
    created_dicom.BeamSequence = [created_dicom.BeamSequence[beam_index]]

    return created_dicom


class _BeamAssignmentError(ValueError):
    """The measured delivery cannot be mapped to a fraction group."""


class _AmbiguousBeamAssignmentError(_BeamAssignmentError):
    """The geometry might fit, but the beam assignment is uncertain."""


class DeliveryDicom(DeliveryBase):
    @classmethod
    def from_dicom(cls, rtplan: dicom_path_or_dataset, fraction_group_number=None):
        """Create a ``pymedphys.Delivery`` object from an RT Plan DICOM
        dataset.

        Within each beam, the meterset at a control point is the Beam
        Meterset (300A,0086) multiplied by the control point's Cumulative
        Meterset Weight (300A,0134) and divided by the beam's Final
        Cumulative Meterset Weight (300A,010E), as DICOM PS3.3 Section
        C.8.8.14.1 defines; the delivery accumulates these over the beams
        in turn. The calculation is in floating point, and the values are
        read as monitor units whatever the Primary Dosimeter Unit
        (300A,00B3) is: nothing is rounded to the resolution of a delivery
        system, and a plan in minutes is not converted. Beams that deliver
        no meterset are left out: SETUP beams, whose Treatment Delivery
        Type (300A,00CE) means that no treatment beam is applied, and
        other beams whose Beam Meterset is zero. A beam other than a SETUP
        beam whose Beam Meterset is absent or empty has an unknown
        meterset, and is an error.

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
            provide 'all' here, and the fraction groups in which a beam
            delivers a meterset will be returned as a dictionary of
            pymedphys.Delivery indexed by the FractionGroupNumber. A
            fraction group in which no beam delivers a meterset, such as
            one that references no beam, is left out of that dictionary,
            and any other error that a fraction group has is raised.

        Returns
        -------
        delivery : pymedphys.Delivery or dict of pymedphys.Delivery
            With ``fraction_group_number='all'``, a dict keyed by
            fraction group number that leaves out the fraction groups in
            which no beam delivers a meterset. Otherwise the delivery of
            the fraction group, which is the plan's only one by default.

        Raises
        ------
        ValueError
            If the plan has more than one fraction group and
            ``fraction_group_number`` is not given; if no beam in the
            fraction group delivers a meterset (with ``'all'``, only if
            no beam in any fraction group does); if a beam other than a
            SETUP beam has an absent, empty, or non-finite Beam Meterset, in any
            fraction group that is read; if a beam that delivers a
            meterset has empty Cumulative Meterset Weights or an absent,
            empty or zero Final Cumulative Meterset Weight; if a group
            declares beams but supplies an empty Referenced Beam Sequence,
            or supplies one with a missing or negative Number of Beams
            (an explicit zero declares that the group has no beams); if a
            Beam Number that a group references belongs to more than one
            beam; or if a beam's beam limiting devices are not supported.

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

        delivery = cls._from_fraction_group(rtplan_dataset, fraction_group_number)

        if delivery is None:
            raise ValueError(
                "No beam in this fraction group delivers a meterset: each "
                "referenced beam is a SETUP beam or has a zero Beam Meterset "
                "(300A,0086)."
            )

        return delivery

    @classmethod
    def _from_fraction_group(
        cls, rtplan_dataset: "pydicom.Dataset", fraction_group_number: int
    ) -> Self | None:
        """The combined delivery of one fraction group, or ``None`` when no
        beam in it delivers a meterset."""
        beam_sequence, metersets = _fraction_group_beams_and_metersets(
            rtplan_dataset, fraction_group_number
        )

        delivery_data_by_beam_sequence = []
        for beam, meterset in zip(beam_sequence, metersets):
            if _delivers_meterset(beam, meterset):
                delivery_data_by_beam_sequence.append(
                    cls._from_dicom_beam(beam, meterset)
                )

        if not delivery_data_by_beam_sequence:
            return None

        return cls.combine(*delivery_data_by_beam_sequence)

    def to_dicom(self, dicom_template, fraction_group_number=None):
        """Write this delivery into a copy of an RT Plan template.

        Parameters
        ----------
        dicom_template : pydicom.Dataset
            An RT Plan in which each beam that delivers meterset has a single
            gantry angle, with at least 0.2 degree between those beams within
            each fraction group.
            The delivery's control points are assigned by gantry angle to
            the beams of the fraction group written, each to the beam
            within a tolerance of its own angle: half the smallest spacing
            between the candidate static beam angles, less 0.1 degree,
            and at most 3 degrees, which is the tolerance for a fraction
            group with one candidate beam. The 3-degree boundary is inclusive
            within floating-point round-off. A stationary treatment beam can
            receive measured MU even when the template records zero.
            Its signed gantry angle is derived from the complete sequence
            of control points, as on import.
            Export raises ``ValueError`` when multiple beams share a measured
            orientation, a competing field is at least as close as the
            match when angles are compared modulo whole turns (across the
            signed 180-degree boundary, or stored a turn or more apart), or a
            moving zero-meterset beam could irradiate there. Increases in Cumulative
            Meterset Weight identify where that beam could irradiate,
            excluding beam-off positioning moves.
            Equivalent orientations such as 0 and 360 degrees are stationary
            with direction ``NONE``. With ``CW`` or ``CC``, they describe a
            full turn.
            SETUP beams and unassigned zero-meterset beams are copied from
            the template. Control points with no change in monitor
            units on either side are left out. Each beam that receives
            delivery control points must define one ASYMY jaw pair and
            one MLCX beam limiting device.
        fraction_group_number : int, optional
            The fraction group to write. By default, the template's only
            fraction group, or the one whose Beam Metersets and gantry
            angles match the delivery's. Matching uses the same gantry
            windows and control-point coverage as export. Specify the
            group when multiple groups match, when a group matches after
            omitting template beams, or when a plausible group has
            ambiguous beam assignments.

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
            precision, if no single fraction group matches the delivery,
            if the measured control points cannot be assigned
            unambiguously or deliver MU between template beams, or if
            a beam other than a SETUP beam has an absent, empty, or non-finite
            Beam Meterset.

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

        Gantry angles, and the spacing between beams, are taken from
        -180 to 180 degrees without wrapping round at 180 degrees, so
        beams at 179 and 181 degrees count as 358 degrees apart, and a
        lone beam at 180 degrees takes control points at 179.5 degrees
        but not at 180.5 degrees.
        """
        filtered = self._filter_cps()
        if fraction_group_number is None:
            fraction_group_number = self._fraction_group_number(dicom_template)

        template_beams, template_metersets = _fraction_group_beams_and_metersets(
            dicom_template, fraction_group_number
        )
        assignments = filtered._assign_to_template_beams(  # pylint: disable = protected-access
            template_beams, template_metersets
        )
        single_fraction_group_template = _pmp_rtplan.convert_to_one_fraction_group(
            dicom_template, fraction_group_number
        )

        fraction_index = _pmp_rtplan.get_fraction_group_index(
            single_fraction_group_template, fraction_group_number
        )

        single_beam_dicoms = []
        for beam_index in range(len(template_beams)):
            if beam_index in assignments:
                single_beam_dicoms.append(
                    assignments[beam_index]._to_dicom_beam(  # pylint: disable = protected-access
                        single_fraction_group_template, beam_index, fraction_index
                    )
                )
            else:
                single_beam_dicoms.append(
                    _template_with_only_beam(
                        single_fraction_group_template, beam_index, fraction_index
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

        all_fraction_groups = {}
        for fraction_group_number in fraction_group_numbers:
            delivery = cls._from_fraction_group(dicom_dataset, fraction_group_number)
            if delivery is not None:
                all_fraction_groups[fraction_group_number] = delivery

        if not all_fraction_groups:
            raise ValueError(
                "No beam in any fraction group delivers a meterset: each "
                "referenced beam is a SETUP beam or has a zero Beam Meterset "
                "(300A,0086)."
            )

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

        # https://dicom.innolitics.com/ciods/rt-plan/rt-beams/300a00b0/300a0111/300a0134
        # http://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.8.14.html#sect_C.8.8.14.1

        cumulative_meterset_weight = [
            control_point.CumulativeMetersetWeight for control_point in control_points
        ]

        for weight in cumulative_meterset_weight:
            if _is_absent_or_empty(weight):
                raise ValueError(
                    "Cumulative Meterset weight not set within DICOM RT plan file. "
                    "This may be due to the plan being exported from a planning system "
                    "without the dose being calculated."
                )

        # The divisor of the meterset calculation. It is absent when the
        # weights are empty, which the check above reports first.
        final_mu_weight = getattr(beam, "FinalCumulativeMetersetWeight", None)

        if _is_absent_empty_or_zero(final_mu_weight):
            raise ValueError(
                "A beam with a non-zero Beam Meterset (300A,0086) has an "
                "absent, empty or zero Final Cumulative Meterset Weight "
                "(300A,010E), so its meterset cannot be divided among its "
                "control points."
            )

        final_mu_weight = np.array(final_mu_weight)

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

    def _to_dicom_beam(self, dicom_template, beam_index, fraction_index):
        created_dicom = deepcopy(dicom_template)
        data_converted = self._coordinate_convert()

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

        beam_meterset = "{:.6f}".format(data_converted["monitor_units"][-1])
        _pmp_rtplan.replace_fraction_group(
            created_dicom, beam_meterset, beam_index, fraction_index
        )
        _pmp_rtplan.replace_beam_sequence(created_dicom, all_control_points, beam_index)

        return created_dicom

    def _assign_to_template_beams(self, beams, metersets):
        """Map the control points of a filtered delivery to template beams."""
        planned_beams = {
            index: beam
            for index, (beam, meterset) in enumerate(zip(beams, metersets))
            if _delivers_meterset(beam, meterset)
        }
        beam_indices_by_angle = {}
        planned_angles = _pmp_rtplan.get_gantry_angles_from_beams(
            planned_beams.values()
        )
        for index, angle in zip(planned_beams, planned_angles):
            beam_indices_by_angle.setdefault(angle, []).append(index)

        if not self.mu:
            raise _BeamAssignmentError(
                "Delivery.to_dicom found no measured MU to assign to a template beam."
            )
        if not np.all(np.isfinite(self.mu)):
            raise _BeamAssignmentError("Measured monitor units must be finite.")

        # Static zero-meterset beams can receive MU. A moving beam can also
        # make the assignment ambiguous at the angles where it irradiates.
        measured_angles = np.asarray(self.gantry, dtype=float)
        uncertain_coverage = np.zeros_like(measured_angles, dtype=bool)
        for index, beam in enumerate(beams):
            if index in planned_beams or beam.get("TreatmentDeliveryType") == "SETUP":
                continue

            steps = gantry.zero_meterset_gantry_steps(beam)
            angle = gantry.static_gantry_angle(steps)
            if angle is None:
                irradiation = gantry.possible_irradiation_steps(
                    beam.get("ControlPointSequence"), steps
                )
                uncertain_coverage |= gantry.possible_gantry_overlap(
                    irradiation, measured_angles
                )
            else:
                beam_indices_by_angle.setdefault(angle, []).append(index)

        gantry_angles = tuple(beam_indices_by_angle)
        if np.any(uncertain_coverage):
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom cannot determine whether a moving or "
                "incompletely specified zero-meterset template beam received "
                "monitor units at a measured gantry angle.",
                additional_coverage=uncertain_coverage,
            )

        if not gantry_angles:
            raise _BeamAssignmentError(
                "Delivery.to_dicom found no measured MU to assign to a template beam."
            )

        try:
            gantry_tol = utilities.gantry_tol_from_gantry_angles(gantry_angles)
        except ValueError as error:
            raise self._template_assignment_error(
                gantry_angles, planned_angles, str(error)
            ) from error

        try:
            if gantry_tol == utilities.MAX_GANTRY_TOLERANCE:
                gantry_tol += utilities.GANTRY_ANGLE_ROUND_OFF
            masks = self._gantry_angle_masks(
                gantry_angles, gantry_tol, allow_missing_angles=True
            )
        except (AssertionError, ValueError) as error:
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom could not assign contiguous control points "
                "to the template beams by gantry angle.",
            ) from error

        if not np.all(np.sum(masks, axis=0) == 1):
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom could not assign every retained control "
                "point to exactly one template beam by gantry angle.",
            )

        beam_by_control_point = np.argmax(masks, axis=0)
        # Each point already has a match within the signed tolerance. A
        # closer or tied candidate across the boundary makes it ambiguous.
        # Orientations are compared modulo whole turns, so that a template
        # beam stored at -540 degrees competes with a measured 180 degrees.
        angles = np.asarray(gantry_angles)
        distances = gantry.physical_separation(angles[:, None], measured_angles)
        points = np.arange(len(measured_angles))
        competing_matches = (
            distances
            <= distances[beam_by_control_point, points]
            + utilities.GANTRY_ANGLE_ROUND_OFF
        )
        competing_matches[beam_by_control_point, points] = False
        if np.any(competing_matches):
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom found more than one template beam for a "
                "measured gantry orientation across the signed angle boundary.",
                competing_matches=competing_matches,
            )

        delivered = np.diff(np.asarray(self.mu, dtype=float)) > 0
        if np.any(delivered & (np.diff(beam_by_control_point) != 0)):
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom cannot write monitor units delivered between "
                "control points assigned to different template beams.",
            )

        assignments = {}
        for (angle, indices), mask in zip(beam_indices_by_angle.items(), masks):
            if not np.any(mask):
                continue
            beams_at_orientation = sum(
                len(other_indices)
                for other_angle, other_indices in beam_indices_by_angle.items()
                if gantry.same_orientation(angle, other_angle)
            )
            if beams_at_orientation != 1:
                raise self._template_assignment_error(
                    gantry_angles,
                    planned_angles,
                    "Delivery.to_dicom found more than one template beam at "
                    "the same measured gantry orientation.",
                )
            beam_delivery = self._apply_mask_to_delivery_data(mask)
            if beam_delivery.mu[-1] > 0:
                assignments[indices[0]] = beam_delivery

        if not assignments or set(planned_beams) - assignments.keys():
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom could not assign positive monitor units "
                "to every template beam with a non-zero Beam Meterset.",
            )

        return assignments

    def _template_assignment_error(
        self,
        gantry_angles,
        planned_angles,
        message,
        *,
        additional_coverage=None,
        competing_matches=None,
    ):
        # Only rule out the group on geometry if even the widest supported
        # acceptance windows cannot cover the measured points and planned beams.
        measured_angles = np.asarray(self.gantry, dtype=float)
        possible = (
            gantry.physical_separation(
                np.asarray(gantry_angles)[:, None], measured_angles
            )
            <= utilities.MAX_GANTRY_TOLERANCE + utilities.GANTRY_ANGLE_ROUND_OFF
        )
        if competing_matches is not None:
            possible |= competing_matches
        # One signed window can cover several template beams at the same
        # orientation. This is still a plausible but ambiguous group.
        covered_angles = np.asarray(gantry_angles)[np.any(possible, axis=1)]
        covers_planned = all(
            any(
                gantry.same_orientation(angle, covered_angle)
                for covered_angle in covered_angles
            )
            for angle in planned_angles
        )
        covered = np.any(possible, axis=0)
        if additional_coverage is not None:
            covered |= additional_coverage
        if np.all(covered) and covers_planned:
            return _AmbiguousBeamAssignmentError(message)

        return _BeamAssignmentError(message)

    def _fraction_group_number(self, dicom_template, meterset_tol=0.5):
        fraction_groups = dicom_template.FractionGroupSequence

        if len(fraction_groups) == 1:
            return fraction_groups[0].FractionGroupNumber

        filtered = self._filter_cps()
        increments = np.diff(np.asarray(filtered.mu, dtype=float))
        delivered_total = float(np.sum(increments[increments > 0]))
        matches = []
        matches_with_omitted_beams = []
        groups_with_ambiguous_beams = []
        for group in fraction_groups:
            number = group.FractionGroupNumber
            beams, metersets = _fraction_group_beams_and_metersets(
                dicom_template, number
            )
            try:
                assignments = filtered._assign_to_template_beams(  # pylint: disable = protected-access
                    beams, metersets
                )
            except _AmbiguousBeamAssignmentError:
                # A candidate still has to fit the total MU, even when its
                # field assignments cannot be determined. Allow each beam's
                # matching tolerance and the rounding used to rebase MU.
                planned = [
                    float(meterset)
                    for beam, meterset in zip(beams, metersets, strict=True)
                    if beam.get("TreatmentDeliveryType") != "SETUP"
                ]
                total_tolerance = (meterset_tol + 1e-7) * len(planned)
                if abs(sum(planned) - delivered_total) <= total_tolerance:
                    groups_with_ambiguous_beams.append(int(number))
                continue
            except _BeamAssignmentError:
                continue

            differences = (
                abs(float(metersets[index]) - beam_delivery.mu[-1])
                for index, beam_delivery in assignments.items()
            )
            if not all(
                math.isfinite(diff) and diff <= meterset_tol for diff in differences
            ):
                continue
            if len(assignments) < len(beams):
                matches_with_omitted_beams.append(int(number))
            else:
                matches.append(number)

        if groups_with_ambiguous_beams:
            raise ValueError(
                "Cannot determine beam assignments in fraction group(s) "
                f"{groups_with_ambiguous_beams}. "
                "Please manually define the fraction group number."
            )

        # A match after dropping beams cannot identify the source group.
        if matches_with_omitted_beams:
            raise ValueError(
                "Fraction group(s) "
                f"{matches_with_omitted_beams} match the "
                "delivery only without their SETUP beams or beams with a "
                "zero Beam Meterset, which Delivery.from_dicom leaves out, "
                "so the delivery does not say which group it was read "
                "from. Please manually define the fraction group number."
            )

        if not matches:
            raise ValueError(
                "A fraction group was not able to be found with the metersets "
                "and gantry angles defined by the tolerances provided. "
                "Please manually define the fraction group number."
            )

        if len(matches) > 1:
            raise ValueError(
                "More than one fraction group was found that had metersets "
                "and gantry angles within the tolerances provided. "
                "Please manually define the fraction group number."
            )

        return matches[0]

    def _coordinate_convert(self):
        monitor_units = self.monitor_units
        mlc = utilities.mlc_dd2dcm(self.mlc)
        jaw = utilities.jaw_dd2dcm(self.jaw)
        gantry_angle, gantry_movement = utilities.angle_dd2dcm(self.gantry)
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
