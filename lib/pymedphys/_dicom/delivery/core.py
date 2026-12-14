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

import math
import os
import sys
from copy import deepcopy
from typing import Self, SupportsFloat, Union, cast

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from pymedphys._base.delivery import (
    DeliveryBase,
    GANTRY_ANGLE_ROUND_OFF,
    gantry_separation,
)
from pymedphys._dicom import rtplan as _pmp_rtplan
from pymedphys._dicom.delivery import gantry, rotation, utilities

dicom_path_or_dataset = Union[os.PathLike, "pydicom.Dataset", str]


def _load_dicom_file(filepath: os.PathLike) -> "pydicom.Dataset":
    dicom_dataset = pydicom.dcmread(filepath, force=True, stop_before_pixels=True)

    return dicom_dataset


def _require_mu(beam):
    """PS3.3 C.8.8.14.1 measures Beam Meterset in Primary Dosimeter Unit."""
    unit = beam.get("PrimaryDosimeterUnit")
    if not _is_absent_or_empty(unit) and unit != "MU":
        raise ValueError(
            "Delivery requires a Primary Dosimeter Unit (300A,00B3) of MU. "
            "Use an RT Plan with verified monitor units."
        )


def _check_for_supported_collimation_device(beam_limiting_device_sequence):
    """Only the two devices represented in Delivery can shape the beam."""
    devices = [
        item.get("RTBeamLimitingDeviceType") for item in beam_limiting_device_sequence
    ]
    if len(devices) != 2 or set(devices) != {"MLCX", "ASYMY"}:
        raise ValueError(
            "This combination of beam limiting devices is not yet supported. "
            "Delivery requires exactly one ASYMY and one MLCX beam limiting device."
        )


def _check_control_points_that_leave_out_a_device(
    beam_limiting_device_position_sequences, beam_limiting_device_sequence
):
    """Validate the control points that leave out a beam limiting device.

    After the first control point, an RT Plan lists only the devices
    whose positions change during the beam (PS3.3 C.8.8.14), so
    ``pymedphys.Delivery.from_dicom`` gives a device that is left out
    the positions it was last given. That reading holds only for a list
    of devices that the beam defines. An extra device could change the
    aperture even when both supported devices are present.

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

        if len(listed_types) != len(sequence):
            raise ValueError("Duplicate beam limiting device positions.")
        if defined_types == listed_types:
            continue
        if defined_types < listed_types:
            raise ValueError(
                "An undeclared beam limiting device could change the aperture."
            )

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


def _delivers_meterset(
    beam: "pydicom.Dataset", beam_meterset: SupportsFloat | str | None
) -> bool:
    """Classify a fraction group's beam before reading its geometry."""
    if beam.get("TreatmentDeliveryType") == "SETUP":
        return False

    if beam_meterset is None or _is_absent_or_empty(beam_meterset):
        raise ValueError(
            "A beam is not a SETUP beam and "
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
    Any supplied count must match the number of references, and an
    empty sequence with a missing or negative count is an error. Each
    referenced Beam Number must identify exactly one beam of the plan.
    """
    fraction_group_index = _pmp_rtplan.get_fraction_group_index(
        rtplan_dataset, fraction_group_number
    )
    fraction_group = rtplan_dataset.FractionGroupSequence[fraction_group_index]

    group = f"Fraction group {fraction_group_index + 1} in sequence order"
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
                f"{group} declares beams but its Referenced Beam Sequence is empty."
            )
        if number_of_beams != 0:
            raise ValueError(
                f"{group} has an empty Referenced "
                "Beam Sequence, so its Number of Beams (300A,0080) must be 0."
            )
        return [], []

    if "NumberOfBeams" in fraction_group and fraction_group.NumberOfBeams != len(
        referenced_beams
    ):
        raise ValueError(
            "Number of Beams (300A,0080) does not match the length of the "
            "Referenced Beam Sequence (300C,0004). Check the complete group "
            "before excluding setup or zero-meterset beams."
        )

    beams_by_number: dict = {}
    for beam in rtplan_dataset.BeamSequence:
        beams_by_number.setdefault(beam.BeamNumber, []).append(beam)

    beams = []
    for position, referenced_beam in enumerate(referenced_beams, start=1):
        candidates = beams_by_number.get(referenced_beam.ReferencedBeamNumber, ())
        if not candidates:
            raise ValueError(
                "A Referenced Beam Number is missing from the Beam Sequence."
            )
        if len(candidates) != 1:
            raise ValueError(
                f"{group} at reference {position} specifies a Beam Number "
                "that more than one beam "
                "of the plan's Beam Sequence has, so the beam it references "
                "is unknown."
            )
        if any(candidate is candidates[0] for candidate in beams):
            raise ValueError(
                "A fraction group references the same beam more than once."
            )
        beams.append(candidates[0])
    # Beam Meterset (300A,0086) is optional (Type 3), so it may be absent.
    metersets = [
        getattr(referenced_beam, "BeamMeterset", None)
        for referenced_beam in referenced_beams
    ]
    for beam, meterset in zip(beams, metersets, strict=True):
        if beam.get("TreatmentDeliveryType") == "SETUP" or _is_absent_or_empty(
            meterset
        ):
            continue
        if not math.isfinite(float(meterset)):
            raise ValueError(f"{group} has a non-finite Beam Meterset (300A,0086).")

        if float(meterset) < 0:
            raise ValueError("Treatment Beam Meterset must be non-negative.")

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
        """Read one or all fraction groups from a DICOM RT Plan.

        A control point receives its beam's Beam Meterset (300A,0086)
        times its Cumulative Meterset Weight (300A,0134) divided by the
        Final Cumulative Meterset Weight (300A,010E), following DICOM
        PS3.3 C.8.8.14.1. The delivery accumulates these values in
        referenced beam order without machine rounding. Participating
        beams must use monitor units. A missing or empty Primary Dosimeter
        Unit (300A,00B3) is assumed to mean MU. Check the original record
        when the unit is unspecified. An explicit non-MU unit is refused.
        SETUP beams and zero-meterset beams are omitted.
        Each participating beam must contain its declared number of
        control points, at least two, starting at index zero (PS3.3
        Table C.8-50). PyMedPhys also requires consecutive indices to
        detect missing, repeated, or reordered points.

        Parameters
        ----------
        rtplan : pydicom.Dataset or pathlib.Path
            An RT Plan DICOM dataset or its file path.
        fraction_group_number : 'all' or int, optional
            The selected Fraction Group Number. Supply a number or
            ``'all'`` for plans containing multiple fraction groups.

        Returns
        -------
        pymedphys.Delivery or dict of pymedphys.Delivery
            The delivery for the selected group. With ``'all'``, a
            dictionary keyed by Fraction Group Number containing only
            groups in which at least one beam delivers a meterset.

        Raises
        ------
        ValueError
            For an ambiguous selection, no delivered beams, inconsistent
            beam counts, control points, or references, unsupported devices,
            or a rotation
            whose declared path would be lost. Each non-SETUP beam needs
            a finite, non-negative Beam Meterset. A beam delivering MU
            needs finite, non-decreasing Cumulative Meterset Weights
            from zero to its positive Final Cumulative Meterset Weight.

        Notes
        -----
        IEC gantry and collimator angles above 180 degrees have 360
        subtracted. Extended DICOM angles outside -180 to 360 are reduced
        modulo 360 first. Exactly 180 degrees takes the sign of the
        nearest different angle and stays positive beside 0 or 360.
        The result records angles alone. A source-directed full turn or
        a declared long rotation that would become a short step raises
        an error.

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
                    "Specify `fraction_group_number` when the plan does not "
                    "contain exactly one fraction group."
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

        combined = cls.combine(*delivery_data_by_beam_sequence)
        # A small step representable within one beam can disappear when
        # added to the cumulative meterset of previous beams.
        irradiation = np.concatenate(
            [np.diff(beam.mu, prepend=0) > 0 for beam in delivery_data_by_beam_sequence]
        )
        if not np.all(np.isfinite(combined.mu)) or not np.array_equal(
            np.diff(combined.mu, prepend=0) > 0, irradiation
        ):
            raise ValueError("Cannot preserve meterset intervals when combining beams.")
        return combined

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
            round the circle between candidate static beam angles, less 0.1 degree,
            and at most 3 degrees, which is the tolerance for a fraction
            group with one candidate beam. The 3-degree boundary is inclusive
            within floating-point round-off. A stationary treatment beam can
            receive measured MU even when the template records zero.
            Its stationary orientation must hold across all control points.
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
            the template. A beam-local MU counter may restart at zero
            between template beams. Control points with no change in
            monitor units on either side are left out. Each beam that receives
            delivery control points must define exactly one ASYMY jaw pair
            and one MLCX beam limiting device. This also applies to a
            zero-meterset treatment beam that receives measured MU.
            Primary Dosimeter Unit must be MU if specified.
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
            Metersets. Each export is a new, unapproved RT Plan instance
            in a separate series identifying PyMedPhys as its creator
            (PS3.3 C.12.1 and C.8.8.16). It carries no template review or
            digital signatures. A changed gantry path clears surface and
            external contour intersections and distances throughout the
            beam. Recalculate geometry and dose and review before use.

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
            a beam other than a SETUP beam has an absent, empty, negative,
            or non-finite Beam Meterset. The template and delivery must
            agree on the number of jaw and leaf pairs. Additional
            limiting devices, other dosimeter units, and unsupported
            template motion are refused. Candidate beams need complete,
            consecutively indexed control points. A Beam Delivery Duration
            Limit or
            planned verification images require independent reassessment
            before a beam can be rebuilt. An irradiating collimator half-turn
            or a step over 180 degrees between wrapped angles (signed or
            unsigned) cannot establish an unambiguous rotation direction.

        Notes
        -----
        The first control point lists both ASYMY and MLCX positions in
        template order. Later points list only devices that move anywhere
        in that beam, including during holds (PS3.3 C.8.8.14.5). Cumulative
        Meterset Weights are written on the scale of the template beam's
        Final Cumulative Meterset Weight, which the weight at the end of
        the beam equals (PS3.3 C.8.8.14); a beam without one is given a
        Final Cumulative Meterset Weight of 1. Each weight is written to
        within a millionth of the final weight, whatever that scale is:
        with six decimal places, with more where the final weight is
        below 1, and with seven significant figures where those do not
        fit the 16 characters of a Decimal String. If rounding would turn
        an irradiation interval into a hold, the exporter retries with
        additional precision and refuses any remaining collapse.
        After the first
        control point, whose Cumulative Dose Reference Coefficients
        PS3.3 C.8.8.14.7 defines as zero, the coefficients in each
        Referenced Dose Reference Sequence are left empty, because they
        come from the dose calculated for the template, which a delivery
        does not record. Rewritten beams lose their calculated doses and
        dose verification points. References to previous RT Dose instances
        are removed from the plan, fraction group, rewritten beams, and
        their control points. Other control point attributes are copied from
        the template's first control point for the first, and from its
        last control point for the rest. Use constant nominal energy
        and dose rate within each template beam. Unrecorded motion
        directions must be absent or NONE, including on the last point.
        The beam is DYNAMIC if a
        gantry, collimator, jaw, or leaf moves between written points
        with different cumulative weights. Otherwise it is STATIC.

        Positions are compared by shortest circular distance. A rotation
        direction is a separate property. For example, 179 and -179
        degrees alone could describe a 2 degree crossing or a 358 degree
        turn through zero. Export refuses that step. Supply continuous
        angles such as 179 and 181 only where the source establishes that
        path. An increasing angle is written clockwise for the gantry and
        counter-clockwise for the collimator, which DICOM views from the
        radiation source (PS3.3 C.8.8.14). Equivalent endpoints are written
        as stationary. Within a beam, these checks also apply to each
        intermediate reading during a hold, before reducing the path to
        its endpoints.
        """
        filtered = self._filter_cps()
        if fraction_group_number is None:
            fraction_group_number = self._fraction_group_number(dicom_template)

        template_beams, template_metersets = _fraction_group_beams_and_metersets(
            dicom_template, fraction_group_number
        )
        assignments = filtered._assign_to_template_beams(  # pylint: disable = protected-access
            template_beams, template_metersets, self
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

        plan = _pmp_rtplan.merge_beam_sequences(single_beam_dicoms)
        utilities.finalise_exported_plan(plan, assignments)
        return plan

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

        _require_mu(beam)
        beam_limiting_device_sequence = beam.BeamLimitingDeviceSequence
        _check_for_supported_collimation_device(beam_limiting_device_sequence)

        mlc_sequence = [
            item
            for item in beam_limiting_device_sequence
            if item.RTBeamLimitingDeviceType == "MLCX"
        ]

        mlc_limiting_device = mlc_sequence[0]

        leaf_boundaries = mlc_limiting_device.LeafPositionBoundaries
        leaf_widths = np.diff(np.asarray(leaf_boundaries, dtype=float))

        if mlc_limiting_device.NumberOfLeafJawPairs != len(leaf_widths):
            raise ValueError(
                "Expected number of leaf pairs to be the same as "
                "the length of leaf widths"
            )

        num_leaves = len(leaf_widths)

        control_points = utilities.validated_control_points(beam)
        mu = utilities.meterset_from_weights(beam, meterset)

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

        # Convert both banks before negating. A pydicom DSdecimal object
        # otherwise rounds even unary minus to the caller's precision.
        banks = np.asarray(dicom_mlcs, dtype=float)
        if banks.shape != (len(control_points), 2 * num_leaves):
            raise ValueError("Expected one position per leaf in each MLC bank.")
        mlcs = np.stack(
            (banks[:, num_leaves:][:, ::-1], -banks[:, :num_leaves][:, ::-1]), axis=-1
        )

        dicom_jaw = _pmp_rtplan.get_leaf_jaw_positions_for_type(
            beam_limiting_device_position_sequences, "ASYMY"
        )
        jaw = np.array(dicom_jaw, dtype=float)
        device = next(
            item
            for item in beam_limiting_device_sequence
            if item.RTBeamLimitingDeviceType == "ASYMY"
        )
        if device.get("NumberOfLeafJawPairs") != 1 or jaw.shape != (
            len(control_points),
            2,
        ):
            raise ValueError("Expected exactly one ASYMY jaw pair per control point.")
        jaw = jaw[:, ::-1]
        jaw[:, 1] *= -1

        utilities.check_device_motion(beam)

        gantry_angles = rotation.read_bipolar_angles(
            control_points, "GantryAngle", "GantryRotationDirection", mu
        )

        collimator_angles = rotation.read_bipolar_angles(
            control_points,
            "BeamLimitingDeviceAngle",
            "BeamLimitingDeviceRotationDirection",
            mu,
        )

        return cls(mu, gantry_angles, collimator_angles, mlcs, jaw)

    def _to_dicom_beam(self, dicom_template, beam_index, fraction_index):
        created_dicom = deepcopy(dicom_template)
        reference = created_dicom.FractionGroupSequence[
            fraction_index
        ].ReferencedBeamSequence[beam_index]
        beam = created_dicom.BeamSequence[beam_index]
        utilities.check_beam_instructions(beam, reference)
        data_converted = self._coordinate_convert()
        devices = beam.get("BeamLimitingDeviceSequence", [])
        _check_for_supported_collimation_device(devices)
        _check_control_points_that_leave_out_a_device(
            [
                point.BeamLimitingDevicePositionSequence
                for point in beam.ControlPointSequence
                if "BeamLimitingDevicePositionSequence" in point
            ],
            devices,
        )
        utilities.require_stationary_template_geometry(beam.ControlPointSequence)

        for device in devices:
            key = device.RTBeamLimitingDeviceType
            pairs = len(self.mlc[0]) if key == "MLCX" else 1
            if device.get("NumberOfLeafJawPairs") != pairs:
                raise ValueError(
                    "The delivery and template must have the same number of "
                    "leaf and jaw pairs."
                )

        # Required (Type 1C) once the control points have weights.
        if beam.get("FinalCumulativeMetersetWeight") in (None, ""):
            beam.FinalCumulativeMetersetWeight = 1

        # The scale of the weights that are written. Below the smallest
        # normal float, the weights could not be scaled at full precision.
        final_cumulative_meterset_weight = beam.FinalCumulativeMetersetWeight
        if not (
            math.isfinite(final_cumulative_meterset_weight)
            and float(final_cumulative_meterset_weight) >= sys.float_info.min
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

        if utilities.has_motion_during_irradiation(all_control_points):
            beam.BeamType = "DYNAMIC"
        else:
            beam.BeamType = "STATIC"

        utilities.finalise_control_points(all_control_points, cp_sequence)
        total = float(data_converted["monitor_units"][-1])
        beam_meterset = f"{total:.6f}"
        # Preserve the traditional spelling when the Decimal String carries
        # the same value, including after rebasing cumulative floating MU.
        precise = utilities.decimal_string(total)
        if len(beam_meterset) > 16 or float(beam_meterset) != float(precise):
            beam_meterset = precise
        _pmp_rtplan.replace_fraction_group(
            created_dicom, beam_meterset, beam_index, fraction_index
        )
        _pmp_rtplan.replace_beam_sequence(created_dicom, all_control_points, beam_index)

        return created_dicom

    def _assign_to_template_beams(self, beams, metersets, recorded):
        """Map the control points of a filtered delivery to template beams."""
        planned_beams = {
            index: beam
            for index, (beam, meterset) in enumerate(zip(beams, metersets))
            if _delivers_meterset(beam, meterset)
        }
        for beam in planned_beams.values():
            utilities.validated_control_points(beam)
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

            utilities.validated_control_points(beam)
            steps = gantry.zero_meterset_gantry_steps(beam)
            angle = gantry.static_gantry_angle(steps)
            if angle is None:
                irradiation = gantry.possible_irradiation_steps(beam, steps)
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

        if any(len(indices) > 1 for indices in beam_indices_by_angle.values()):
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom found more than one template beam at the same gantry orientation.",
            )
        try:
            gantry_tol = utilities.gantry_tol_from_gantry_angles(gantry_angles)
        except ValueError as error:
            raise self._template_assignment_error(
                gantry_angles, planned_angles, str(error)
            ) from error

        # Half the minimum circular spacing less 0.1 degree gives disjoint
        # windows, even for the 180/-180 or 360/0 boundary. Unlike a map,
        # a template supplies beam identities that cannot be interchanged.
        distances = gantry_separation(
            np.asarray(gantry_angles)[:, None], measured_angles
        )
        masks = distances <= gantry_tol + GANTRY_ANGLE_ROUND_OFF
        if not np.all(np.sum(masks, axis=0) == 1):
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom could not assign every retained control "
                "point to exactly one template beam by gantry angle.",
            )

        beam_by_control_point = np.argmax(masks, axis=0)
        mu = np.asarray(self.mu, dtype=float)
        changes = np.diff(mu)
        between_beams = np.diff(beam_by_control_point) != 0
        # A beam-local counter can restart at exactly zero in the next
        # field. No other decrease establishes a beam-off interval.
        if np.any((changes < 0) & ~(between_beams & (mu[1:] == 0))):
            raise _BeamAssignmentError(
                "Cumulative MU must not decrease except for a reset to zero "
                "at a change of beam."
            )
        if np.any((changes > 0) & between_beams):
            raise self._template_assignment_error(
                gantry_angles,
                planned_angles,
                "Delivery.to_dicom cannot write monitor units delivered between "
                "control points that match different beams of the template.",
            )

        assignments = {}
        for indices, mask in zip(beam_indices_by_angle.values(), masks, strict=True):
            if not np.any(mask):
                continue
            if np.any(np.diff(np.flatnonzero(mask)) != 1):
                raise self._template_assignment_error(
                    gantry_angles,
                    planned_angles,
                    "A field returns after a different template beam.",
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

        # Validate before comparing planned and delivered metersets. A
        # selected treatment beam can have a zero meterset in the template.
        for index in assignments:
            _require_mu(beams[index])

        if len(recorded.mu) != len(self.mu):
            try:
                rotation.refuse_lost_waypoints(recorded, beam_by_control_point)
            except ValueError as error:
                raise self._template_assignment_error(
                    gantry_angles, planned_angles, str(error)
                ) from error

        return assignments

    def _template_assignment_error(
        self,
        gantry_angles,
        planned_angles,
        message,
        *,
        additional_coverage=None,
    ):
        # Only rule out the group on geometry if even the widest supported
        # acceptance windows cannot cover the measured points and planned beams.
        measured_angles = np.asarray(self.gantry, dtype=float)
        possible = (
            gantry_separation(np.asarray(gantry_angles)[:, None], measured_angles)
            <= utilities.MAX_GANTRY_TOLERANCE + GANTRY_ANGLE_ROUND_OFF
        )
        # One window can cover several template beams at the same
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
        for position, group in enumerate(fraction_groups, start=1):
            number = group.FractionGroupNumber
            beams, metersets = _fraction_group_beams_and_metersets(
                dicom_template, number
            )
            try:
                assignments = filtered._assign_to_template_beams(  # pylint: disable = protected-access
                    beams, metersets, self
                )
            except _AmbiguousBeamAssignmentError:
                # A candidate still has to fit the total MU, even when its
                # field assignments cannot be determined. Allow each beam's
                # matching tolerance.
                planned = []
                for beam, meterset in zip(beams, metersets, strict=True):
                    if beam.get("TreatmentDeliveryType") != "SETUP":
                        if float(meterset) != 0:
                            _require_mu(beam)
                        planned.append(float(meterset))
                total_tolerance = meterset_tol * len(planned)
                if abs(sum(planned) - delivered_total) <= total_tolerance:
                    groups_with_ambiguous_beams.append(position)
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
                matches_with_omitted_beams.append(position)
            else:
                matches.append(number)

        if groups_with_ambiguous_beams:
            raise ValueError(
                "Cannot determine beam assignments in fraction group sequence positions "
                f"{groups_with_ambiguous_beams}. "
                "Please manually define the fraction group number."
            )

        # A match after dropping beams cannot identify the source group.
        if matches_with_omitted_beams:
            raise ValueError(
                "Fraction group sequence positions "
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
        rotation.refuse_collimator_half_turns(monitor_units, self.collimator)
        gantry_angle, gantry_movement = utilities.angle_dd2dcm(self.gantry, "gantry")
        collimator_angle, collimator_movement = utilities.angle_dd2dcm(
            self.collimator, "collimator"
        )

        return {
            "monitor_units": monitor_units,
            "mlc": mlc,
            "jaw": jaw,
            "gantry_angle": gantry_angle,
            "gantry_movement": gantry_movement,
            "collimator_angle": collimator_angle,
            "collimator_movement": collimator_movement,
        }
