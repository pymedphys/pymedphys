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

# pylint: disable = too-many-lines
# One module for the report's model, whose checks span its sections.

"""The release report: a record of a de-identification run and its method.

Each de-identification run writes a release report, through
:mod:`~pymedphys._dicom.deidentify.run_report`: a record of what was done
that can be distributed with the output, so it contains no source attribute
value, original path, or key. The run writes it as ``release-report.json``,
with its human-readable form, which
:mod:`~pymedphys._dicom.deidentify.release_report_markdown` generates from
that text alone, as ``release-report.md``. These parts of it do not depend
on the instances of a run:

- ``policy``: the PS3.15 edition, the preset (None for a custom option set),
  the selected options, and whether the policy can claim conformance;
- ``method``: the method digest that each instance records in
  De-identification Method (0012,0063), with the components it is computed
  from, so that two digests can be compared component by component
  (:class:`~pymedphys._dicom.deidentify.method_digest.MethodDigestComponents`);
- ``runtime``: the PyMedPhys, Python, pydicom, and tomlkit versions that ran,
  the same values that Software Versions (0018,1020) of the de-identifying
  equipment records
  (:class:`~pymedphys._dicom.deidentify.runtime.RuntimeEnvironment`);
- ``key``: the scope of the run's key, ``"run"`` for a run-scoped key, whose
  generated values agree with no other run's, or ``"project"`` for a
  project key, with its non-secret identifier, whose generated values agree
  with every other run under it, so that its releases are linkable (D-004).

:func:`report_document` gives a report as JSON values, and :func:`to_json`
as text; each first checks every field's form, as :func:`report_document`
lists. Every field is built from the policy, the engine's own files, the
versions that run it, the keyed digests of the reviewed-names and reviewed
descriptors lists and of the reviewed region rules, the digest of the text
finder's class and description of its method, the QC pack's opaque reference, the replacement identifiers that
name released instances, the run's labels, and codes and attribute tags that
the engine defines, never from DICOM data directly, and the check is a
backstop: a field of another form, which could be a source value or a path
outside the package, is refused. A field that fails is named, never quoted.

Seventeen sections describe a run, by replacement identifiers, attribute tags,
and codes that the engine defines, never by a source value or path:

- ``qc_review``: the run's QC pack by its opaque reference, with the outcome
  of a reviewer's attestation of it (D-016) and the releaser's confirmations
  in it, each true, false, or None where not stated, that the output was
  checked for its intended use and that its residual risk was accepted, from
  :func:`~pymedphys._dicom.deidentify.qc_attestation.attestation_record`;
  None for a run that wrote no QC pack. The pack and the attestation, which
  names the reviewer, stay confidential.
- ``face_review``: under the Clean Recognizable Visual Features Option, the
  opaque reference of the earlier run's attested QC pack whose face verdicts
  the run applied, and how many series of CT instances the run defaced,
  how many of those it defaced around a target in the face block, how many
  of those it held because their eye ROIs disagree with the globes that
  their block was found from, until a reviewer confirms the block, and how
  many of those it defaced with a block that a reviewer confirmed, and how
  many it did not deface, by why
  (:class:`~pymedphys._dicom.deidentify.face_blocks.FaceBlockCounts`), and,
  of the RT Doses that it released or held with more dose in a defaced
  series' face block than it sets to zero there, how many it held without
  a reviewer's choice, and, by the choice that it applied, written as
  received or set to zero there anyway, how many it held and the output
  name of each that it released (:class:`DosesInFaceBlock`), and, of the
  instances that it released or held in a defaced series' Frame of
  Reference, naming none, or referring to a defaced slice, whose outline or
  pixel data it did not clean of the face, how many it held without a
  reviewer's verdict of their own, how many it held with one, and the
  output name of each that it released on one
  (:class:`UndefacedInstances`); None otherwise.
- ``redaction_review``: under the Clean Pixel Data Option, the opaque
  reference of the earlier run's attested QC pack whose redaction verdicts
  the run applied, how many of the source files that they approved were
  reviewed with every frame required and how many with only the flagged
  frames required, and how many frames of those files the reviewer was not
  shown, which only an instance of an IOD whose review needs only its
  flagged frames can have (D-059); None otherwise.
- ``residual_review``: the opaque reference of the earlier run's attested
  QC pack whose clearings of residual findings the run applied (D-042);
  None otherwise. ``exempted_findings`` counts the findings it cleared as
  ``reviewed``.
- ``pixel_regions``: under the Clean Pixel Data Option, how many regions
  the option blacked out in the instances that the run released or held
  without a reviewer's verdict, by what gave them: the text finder or a
  reviewed region rule, each region once in each frame that has it, as the
  QC pack lists them (:class:`PixelRegionCounts`, D-037); None otherwise.
- ``readiness``: under the ``public-release`` preset, whether the run is
  ready for release, which it is only where its three gates pass: the
  statistical gate, from the risk assessment recorded beside the earlier
  run's QC pack that the run was given (D-053), and the pixel and face
  review and human QC attestation gates, from that pack's attestation,
  each failed with the first reason that held, and each reference opaque
  (:class:`Readiness`, D-017); None under any other policy.
- ``released``: each released instance by its output name, the path below
  the release directory that
  :func:`~pymedphys._dicom.deidentify.output_names.instance_path` gives
  from its replacement Patient ID and UIDs (D-026).
- ``sequestered``: each instance that was sequestered, by a label that
  :func:`sequestration_labels` gives at random for the run, with each
  reason (D-026). A sequestered instance has no output name, and the label
  holds nothing of the instance or its place in the run; only the
  confidential QC pack maps labels to sources (D-016). The release gate's
  reasons, among them the residual search's findings, name the stage
  ``"release"``, a code, and, where the reason names one, the attribute's
  tags. A reason of scope ``"unsupported-iod"`` names the IOD, as PS3.4
  Table B.5-1 names it without "IOD" (D-010).
- ``held_for_review``: how many instances were held for review, by stage and
  reason (D-009), from :func:`held_for_review`: a ROI Name that descriptor
  cleaning held, a value that it held of an attribute that another
  option's cleaner left to the reviewed descriptors list, such as Allergies
  under Retain Patient Characteristics (D-038), why a pixel option held its
  pixel data (D-037), an
  instance that can show a face without a face verdict of absent for its
  source file and the pixel data that the run writes of it (D-046), a CT
  slice of a series with a target in its face block, an RT Structure Set,
  RT Dose, or PET instance in a defaced series' Frame of Reference, naming
  none, or referring to a defaced slice (D-050), an RT Dose with too much
  dose in a defaced series' face block to set to zero there, or one set to
  zero there anyway on a reviewer's choice whose grid as set to zero no
  reviewed QC pack has shown (D-051), or a release gate's
  reason that requires QC review, such as a person name found in standard
  text that a selected option keeps (D-042). A held
  instance has neither an output name nor a label.
- ``roi_names``: the outcome of each ROI Name of the structure sets that
  descriptor cleaning cleaned, every name counted, and how many distinct
  names it sent for review for each reason, whether they were then held or
  emptied unreviewed, from
  :meth:`~pymedphys._dicom.deidentify.reviewed_roi_names.ReviewQueue.report_counts`,
  naming none of them (D-009). Only the QC pack lists the names.
- ``descriptors``: the outcome of each value of the free-text descriptors
  that descriptor cleaning read, every value counted, how many distinct
  values, each of one attribute, it sent for review for each reason, and
  how many elements were not written with what cleaning gave their values
  and took their action without Clean Descriptors instead, from
  :meth:`~pymedphys._dicom.deidentify.reviewed_descriptors.DescriptorReviewQueue.report_counts`,
  naming none of them (D-009). Only the QC pack lists the values.
- ``annotations``: the outcome of each graphic annotation of the softcopy
  Presentation States that the Clean Graphics Option reviewed, every
  annotation counted, and how many distinct annotations it held for review
  for each reason, from
  :meth:`~pymedphys._dicom.deidentify.reviewed_annotations.AnnotationReviewQueue.report_counts`,
  with no text or digest (D-062). Only the QC pack lists the annotations.
- ``icc_profiles``: how many ICC Profiles (0028,2000) of the released and
  held instances D replaced with the source profile cleaned of everything
  but its colorimetry (``cleaned``), and how many with the fixed sRGB
  profile, by why the source could not be cleaned (``replaced``), from
  :class:`IccProfileCounts` (D-021).
- ``replaced_definitions``: how many values of each definition attribute,
  such as Coding Scheme UID (0008,010C), the released and held instances
  had replaced because the pinned tables do not register them, such as a
  local coding scheme under an institution's root or a UID that an earlier
  edition of the standard gave, from :class:`ReplacedDefinitions`, without
  the values (D-003).
- ``reference_findings``: how many instances have each kind of reference
  finding that the run reports without acting on it, such as a dangling
  reference, from :func:`reference_findings`, each instance once for each
  kind. Only the QC pack lists them by instance.
- ``pixel_risks``: how many released instances, and how many held for
  review, show each risk in their pixel data, and each indicator of it, from
  :func:`pixel_risks`, each instance once for each (D-015). Only the QC pack
  lists the instances, with the attributes that show each indicator.
- ``search_coverage``: how many source values of each attribute the
  residual search did not search, in full or in part, by reason (D-027),
  from :func:`search_coverage`. The QC pack lists each by instance and
  place.
- ``exempted_findings``: how many released instances have a residual
  finding that an exemption kept from review, such as a removed value found
  in a kept standard term or equipment name (D-032), a date that Modified
  Dates shifted (D-039), a value that an option keeps, or text in a private
  creator that the run's safe private list keeps (D-042), or a value found
  wholly inside the method digest that the run writes (D-032) or, under
  Modified Dates, the nominal UTC offset that the option writes (D-039), by
  the exemption, the source attribute, and the
  attribute in which it was found, each instance once for each, from
  :func:`exempted_findings`. The QC pack lists each finding by instance and
  place, with its excerpt.
- ``source_gaps``: how many instances' sources lack each attribute that
  their IOD unconditionally requires, by its tags and Type, from
  :func:`source_gaps`. The run reports these and never acts on them, since
  the source lacked them before de-identification (MIDI-BP-03). The QC pack
  lists each by instance and place.
- ``structural_checks``: for each of the engine's checks that its output is
  well formed and refers to itself as its source did, in the order of
  :data:`STRUCTURAL_CHECKS`, how many instances it sequestered and how many
  it reported without acting on, each once, an identical copy counting as
  the instance it copies, from :class:`StructuralCheck`. Only the QC pack
  names them.
- ``studies_with_several_patients``: what the run did with a study whose
  instances name several patients, ``"stop"``, the default, under which a
  run with one stops before anything is written, so its report never
  exists, or ``"sequester"``, the opt-in under which every instance of such
  a study is sequestered and the rest of the run goes ahead, and how many
  such studies it sequestered, from :class:`SeveralPatientStudies` (D-026).
  Only the QC pack lists their instances, by patient.
"""

from __future__ import annotations

import collections
import dataclasses
import json
import random
import re
import secrets
import types
from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath

from pymedphys._nomenclature import tg263

from . import method_digest, output_names
from .method_digest import MethodDigestComponents
from .defacing import FaceBlockProblem
from .face_blocks import FaceBlockCounts, SeriesProblem
from .file_layout import TAG_PATTERN, ElementPath, Region
from .icc_cleaning import Refusal as IccRefusal
from .iod_conformance import SourceGap
from .pixel_risk import Indicator, Risk
from .labels import LABEL_PATTERN as _LABEL_PATTERN
from .policy import CLEAN_PIXEL_DATA, PRESETS, Policy
from .preservation import PreservationReason
from .preserving_writer import WriteReason
from .qc_attestation import AttestationRecord, Outcome
from .reasons import (
    DescriptorReason,
    HeldAnnotation,
    HeldDescriptor,
    HeldPixelData,
    HeldRoiName,
    HeldVisualFeatures,
    PixelDataReason,
    ReviewReason,
    RunReason,
    StatisticalReason,
    TransformReason,
    VisualFeaturesReason,
)
from .reference_graph import FindingKind, SeveralPatients
from .release_gate import Decision, ReasonCode, ReleaseReason
from .reviewed_descriptors import DescriptorCounts
from .reviewed_descriptors import Held as DescriptorHeld
from .reviewed_descriptors import Outcome as DescriptorOutcome
from .reviewed_roi_names import Outcome as RoiNameOutcome
from .reviewed_roi_names import RoiNameCounts
from .roi_names import Reason as RoiNameReason
from .residual_exemptions import Exemption
from .residuals import Finding, NotSearched, Omission, Unsearched, UnsearchedReason
from .reviewed_annotations import AnnotationCounts
from .reviewed_annotations import Held as AnnotationHeld
from .reviewed_annotations import Outcome as AnnotationOutcome
from .runtime import RuntimeEnvironment, runtime_environment
from .safe_private import SafePrivateList
from .scope import Disposition, UnsupportedIod, unsupported_iods
from .source import SourceReason
from .standard import ALL_OPTIONS, VRS
from .uid_roles import UIDRole, load_uid_roles
from .walker import Sequestration, SequesterReason

# The format of the report document. A change to its fields takes a new label.
FORMAT = "pymedphys-deid-release-report/88"
# The modes of a redaction review, as qc_attestation.ReviewMode's values
# name them, in the order that the report gives them (D-059).
REVIEW_MODES = ("every-frame", "flagged-frames")

_DIGEST = re.compile(r"[0-9a-f]{64}")
# A key's non-secret identifier, as DeidKey.key_id gives it.
_KEY_ID = re.compile(r"[0-9a-f]{32}")
_EDITION = re.compile(r"[0-9]{4}[a-z]")
# A version, or a Python implementation's name: no space, separator, or
# other character that a path or a person's name would need.
_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+!_-]{0,63}")
# A file name within the package, which never starts with "." (so is never
# ".." or a cache), and a table, which is a JSON file of the tables' folder.
_NAME = re.compile(r"[0-9A-Za-z_][0-9A-Za-z_.-]*")
_TABLE = re.compile(r"[0-9A-Za-z_][0-9A-Za-z_.-]*\.json")
# The form of a sequestered instance's label, kept here for the modules that
# name it as the release report's.
LABEL_PATTERN = _LABEL_PATTERN
_ATTRIBUTE = re.compile(rf"{TAG_PATTERN.pattern}( > {TAG_PATTERN.pattern})*")
_ACTIONS = frozenset({"K", "X", "Z", "D", "U", "C"})
# The QC pack's opaque reference, as qc_pack gives it (D-016).
_REFERENCE = re.compile(r"A-[0-9a-f]{32}")
# A risk assessment record's opaque reference, as risk_assessment gives it
# (D-053).
_ASSESSMENT_REFERENCE = re.compile(r"R-[0-9a-f]{32}")
# The preset whose runs the readiness section describes (D-017).
PUBLIC_RELEASE = "public-release"
# The reasons of each readiness gate that rests on a reviewed QC pack, those
# that both give first.
_REVIEW_REASONS = (
    ReviewReason.NO_REVIEW,
    ReviewReason.NOT_ATTESTED,
    ReviewReason.REJECTED,
    ReviewReason.OTHER_COLLECTION,
    ReviewReason.OTHER_POLICY,
)
PIXEL_AND_FACE_REASONS = (
    *_REVIEW_REASONS,
    ReviewReason.UNREVIEWED_HIGH_RISK,
    ReviewReason.FACE_PRESENT,
    ReviewReason.NO_FACE_VERDICT,
    ReviewReason.OTHER_PIXEL_DATA,
    ReviewReason.OTHER_CONTOURS,
    ReviewReason.OTHER_GRIDS,
    ReviewReason.OTHER_SURFACES,
)
ATTESTATION_REASONS = (
    *_REVIEW_REASONS,
    ReviewReason.RESIDUAL_RISK_NOT_ACCEPTED,
    ReviewReason.UNREVIEWED_INSTANCE,
    ReviewReason.UNREVIEWED_RETAINED_STRING,
)

# The reason codes of each stage that sequesters an instance.
_SEQUESTERING = {
    "scope": frozenset(d.value for d in Disposition) - {Disposition.SUPPORTED.value},
    "admission": frozenset(r.value for r in SourceReason),
    "references": frozenset(
        {
            FindingKind.MISSING_IDENTIFIER.value,
            FindingKind.CONFLICTING_INSTANCE.value,
            FindingKind.SERIES_IN_SEVERAL_STUDIES.value,
            # only where the run is told to sequester such a study (D-026)
            FindingKind.STUDY_WITH_SEVERAL_PATIENTS.value,
        }
    ),
    "walker": frozenset(r.value for r in SequesterReason),
    # the run's own checks after the first pass
    "run": frozenset(
        r.value
        for r in (
            RunReason.UNREADABLE_SEQUENCE,
            RunReason.CHANGED_DURING_RUN,
            RunReason.INVALID_OUTPUT_NAME,
            RunReason.SHARED_OUTPUT_NAME,
            RunReason.STAGED_FILE_CHANGED,
            RunReason.INCONSISTENT_REFERENCES,
            RunReason.INVALID_REASON,
            RunReason.INTERNAL_ERROR,
        )
    ),
    "transform": frozenset(
        {*(r.value for r in TransformReason), *(r.value for r in DescriptorReason)}
    ),
    "writer": frozenset(r.value for r in WriteReason),
    "verifier": frozenset(r.value for r in PreservationReason),
    "release": frozenset(r.value for r in ReasonCode),
}
# The first pass's findings that the run acts on: those that sequester the
# inputs they name, stop the run or, where the run is told to, sequester the
# inputs they name, or have an input written once. The run reports every
# other finding without acting on it.
_ACTED_ON_FINDINGS = frozenset(
    {
        FindingKind.MISSING_IDENTIFIER,
        FindingKind.CONFLICTING_INSTANCE,
        FindingKind.SERIES_IN_SEVERAL_STUDIES,
        FindingKind.STUDY_WITH_SEVERAL_PATIENTS,
        FindingKind.DUPLICATE_INSTANCE,
    }
)
REPORTED_FINDINGS = frozenset(FindingKind) - _ACTED_ON_FINDINGS
"""The first pass's findings that a run reports without acting on them."""
_REPORTED_CODES = frozenset(kind.value for kind in REPORTED_FINDINGS)
STRUCTURAL_CHECKS = ("references", "iod-requirements", "written-references")
"""The engine's structural checks, in the order the release report gives them.

``references`` is the first pass's check of how the inputs refer to each
other, ``iod-requirements`` the transform's check that each written instance
keeps the attributes that its IOD requires where its source had them, with
the source's own gaps, and ``written-references`` the second pass's check
that what was written refers to itself as the inputs did.
"""
# The reasons, by stage and code, with which each check sequesters an instance.
_CHECK_REASONS = {
    "references": frozenset(
        ("references", code) for code in _SEQUESTERING["references"]
    ),
    "iod-requirements": frozenset(
        {("transform", TransformReason.REQUIRED_ATTRIBUTE_LOST.value)}
    ),
    "written-references": frozenset({("run", RunReason.INCONSISTENT_REFERENCES.value)}),
}
# The reason codes of each stage that holds an instance for review.
_HOLDING = {
    "roi-names": frozenset(r.value for r in RoiNameReason),
    "descriptors": frozenset(r.value for r in DescriptorHeld),
    "pixel-data": frozenset(r.value for r in PixelDataReason),
    "visual-features": frozenset(r.value for r in VisualFeaturesReason),
    "annotations": frozenset(r.value for r in AnnotationHeld),
    "release": _SEQUESTERING["release"],
}
# The dispositions of the instances whose pixel data risks are counted: those
# that reach a recipient, or may once reviewed.
PIXEL_RISK_DISPOSITIONS = ("released", "held-for-review")
_RISKS = frozenset(risk.value for risk in Risk)
_INDICATORS = frozenset(indicator.value for indicator in Indicator)
# Each enum whose members are a stage's codes, by its stage.
_STAGES = {
    Disposition: "scope",
    SourceReason: "admission",
    FindingKind: "references",
    RunReason: "run",
    TransformReason: "transform",
    DescriptorReason: "transform",
    WriteReason: "writer",
    PreservationReason: "verifier",
}


class ReleaseReportError(ValueError):
    """A release report has a field that could hold a value or a path.

    The message names the field, never its value.
    """


@dataclasses.dataclass(frozen=True)
class PolicyRecord:
    """The policy that a release report records.

    Attributes
    ----------
    preset : str or None
        The preset, such as ``"basic"``, or None for a custom option set.
    edition : str
        The edition of PS3.15 Table E.1-1, such as ``"2026d"``.
    options : tuple of str
        The selected options, in the order of
        :data:`~pymedphys._dicom.deidentify.standard.ALL_OPTIONS`.
    claims_conformance : bool
        Whether the policy can claim PS3.15 conformance, which it cannot
        when it leaves a selected option's action unapplied, as
        ``tps-import`` does.
    """

    preset: str | None
    edition: str
    options: tuple[str, ...]
    claims_conformance: bool


@dataclasses.dataclass(frozen=True)
class SequestrationReason:
    """Why an instance was sequestered, by codes that the engine defines.

    Attributes
    ----------
    stage : str
        What sequestered it: ``"scope"``, ``"admission"`` (a source file
        refused, which is set aside like any sequestered instance),
        ``"references"`` (the first pass's reference graph), ``"walker"``,
        ``"run"`` (the run's own checks of each input, of what the transform
        and gate return, and of what was written against the reference
        graph), ``"transform"`` (the transform,
        including descriptor cleaning), ``"writer"``, ``"verifier"`` (the
        check that the source is preserved), or ``"release"`` (the release
        gate).
    code : str
        The stage's reason code, such as ``"conflicting-instance"``.
    attribute : str or None
        For the walker, and for the release gate where its reason names one,
        the attribute's tags from the outermost sequence, without items,
        such as ``"(0010,1002) > (0010,0020)"``; None for every other stage.
    action : str or None
        For the walker, and only for it, the action at that place, such as
        ``"D"``.
    vr : str or None
        For the walker, the VR that the action met, if known; None for every
        other stage.
    iod : str or None
        For scope's ``"unsupported-iod"``, and only for it, the IOD, as
        PS3.4 Table B.5-1 names it without "IOD", such as
        ``"Ultrasound Image"`` (D-010).
    """

    stage: str
    code: str
    attribute: str | None = None
    action: str | None = None
    vr: str | None = None
    iod: str | None = None


@dataclasses.dataclass(frozen=True)
class SequesteredInstance:
    """An instance that was sequestered, as a release report names it (D-026).

    Attributes
    ----------
    label : str
        Its label for the run, from :func:`sequestration_labels`.
    reasons : tuple of SequestrationReason
    """

    label: str
    reasons: tuple[SequestrationReason, ...]


@dataclasses.dataclass(frozen=True)
class SearchCoverage:
    """How many source values of an attribute were not searched, and why.

    Attributes
    ----------
    attribute : str
        The attribute's tags from the outermost sequence, without items.
    reason : str
        An :class:`~pymedphys._dicom.deidentify.residuals.Omission` or an
        :class:`~pymedphys._dicom.deidentify.residuals.UnsearchedReason`, as
        its value, such as ``"too-short"``.
    count : int
    """

    attribute: str
    reason: str
    count: int


@dataclasses.dataclass(frozen=True)
class ExemptedFindings:
    """How many released instances have one kind of exempted residual finding.

    A residual finding inside the data set that an exemption explains does
    not send its instance to review or withhold it (D-032, D-039, D-042). The report counts
    the released instances that have each, by place, naming no value.

    Attributes
    ----------
    exemption : str
        An :class:`~pymedphys._dicom.deidentify.residual_exemptions.Exemption`,
        as its value, such as ``"equipment"``.
    attribute : str
        The source attribute whose value was found, by its tags from the
        outermost sequence, without items.
    found_in : str
        The written attribute in which it was found, likewise.
    count : int
        How many released instances have such a finding, each once.
    """

    exemption: str
    attribute: str
    found_in: str
    count: int


@dataclasses.dataclass(frozen=True)
class HeldForReview:
    """How many instances were held for review for one reason.

    The instances have neither an output name nor a label, and the report
    counts them by reason alone (D-009).

    Attributes
    ----------
    stage : str
        ``"roi-names"`` (descriptor cleaning held a ROI Name),
        ``"descriptors"`` (descriptor cleaning held a value of an attribute
        that another option's cleaner left to the reviewed descriptors list,
        such as Allergies under Retain Patient Characteristics),
        ``"pixel-data"`` (a pixel option held the instance's pixel data),
        ``"visual-features"`` (an instance that can show a face does not
        satisfy Clean Recognizable Visual Features, a CT slice's series has
        a target in its face block, or an RT Structure Set, RT Dose, or PET
        instance is beside a defaced CT series), ``"annotations"`` (Clean
        Graphics held a Presentation State's graphic annotation), or
        ``"release"`` (the release gate requires QC review).
    code : str
        The stage's reason code, such as ``"unmatched"``.
    count : int
        How many held instances have that reason, each once.
    """

    stage: str
    code: str
    count: int


@dataclasses.dataclass(frozen=True)
class ReferenceFindings:
    """How many instances have one kind of reported reference finding.

    The run reports these findings without acting on them, and the report
    counts the instances by kind alone; only the QC pack lists them by
    position.

    Attributes
    ----------
    kind : str
        A :class:`~pymedphys._dicom.deidentify.reference_graph.FindingKind`
        in :data:`REPORTED_FINDINGS`, as its value, such as
        ``"dangling-reference"``.
    count : int
        How many instances have a finding of that kind, each once.
    """

    kind: str
    count: int


@dataclasses.dataclass(frozen=True)
class PixelRegionCounts:
    """How many regions Clean Pixel Data blacked out, by what gave them.

    The regions are those of the instances that a run released or held
    without a reviewer's verdict, each once in each frame that has it, as
    the QC pack lists them; the regions that a verdict approved are counted
    by the release report of the run whose pack the reviewer attested.

    Attributes
    ----------
    detected : int
        How many the text finder gave.
    rule : int
        How many reviewed region rules gave. A region that both gave counts
        here.
    """

    detected: int = 0
    rule: int = 0


@dataclasses.dataclass(frozen=True)
class ReplacedDefinitions:
    """How many values of one definition attribute were replaced (D-003).

    A UID in an attribute that names a published definition, such as a
    coding scheme, is kept where the pinned tables register it, and is
    otherwise replaced like an instance's UID and reported, since it may be
    a local definition under an institution's root, or a UID that only an
    earlier edition of the standard gave. The report counts the values of
    the released and held instances by attribute, never the values; an
    identical copy of an input is the same instance, so it is not counted
    again.

    Attributes
    ----------
    attribute : str
        The attribute's tag, such as ``"(0008,010C)"``, one that the UID
        roles give the role ``definition``.
    count : int
        How many of its values were replaced.
    """

    attribute: str
    count: int


@dataclasses.dataclass(frozen=True)
class IccProfileCounts:
    """How many ICC Profiles D replaced in the released and held instances.

    An identical copy of an input is the same instance, so it is not counted
    again (D-021).

    Attributes
    ----------
    cleaned : int
        How many took the source profile cleaned of everything but its
        colorimetry.
    replaced : Mapping of Refusal to int
        How many took the fixed sRGB profile, by why the source could not be
        cleaned. Read-only.
    """

    cleaned: int = 0
    # A mapping is not hashable, so it is left out of the hash.
    replaced: Mapping[IccRefusal, int] = dataclasses.field(
        default_factory=dict, hash=False
    )

    def __post_init__(self) -> None:
        if isinstance(self.replaced, Mapping):
            counts = {k: v for k, v in dict(self.replaced).items() if v != 0}
            object.__setattr__(self, "replaced", types.MappingProxyType(counts))


@dataclasses.dataclass(frozen=True)
class PixelRiskCount:
    """How many instances of one disposition show one risk in their pixel data.

    The engine reads indicators of each risk from an instance's attributes,
    and those of a volume from its series, never from the pixel data, so an
    instance without one may still show the risk (D-015).

    Attributes
    ----------
    disposition : str
        ``"released"`` or ``"held-for-review"``.
    risk : str
        A :class:`~pymedphys._dicom.deidentify.pixel_risk.Risk`, as its
        value, such as ``"burned-in-text"``.
    indicator : str or None
        A :class:`~pymedphys._dicom.deidentify.pixel_risk.Indicator` that
        bears on the risk, as its value, such as ``"secondary-image"``, where
        the count is of the instances with that indicator; None where it is
        of the instances with any indicator of the risk. Unreadable evidence,
        ``"unreadable"``, bears on the risk it was read for.
    count : int
        How many instances, each once.
    """

    disposition: str
    risk: str
    indicator: str | None
    count: int


@dataclasses.dataclass(frozen=True)
class SourceGapCount:
    """How many instances' sources lack one attribute that their IOD requires.

    Attributes
    ----------
    attribute : str
        The attribute's tags from the outermost sequence, without items.
    type : str
        ``"1"`` or ``"2"``, the Type that requires it.
    count : int
        How many instances lack it, each once.
    """

    attribute: str
    type: str
    count: int


@dataclasses.dataclass(frozen=True)
class StructuralCheck:
    """How many instances one of the engine's structural checks acted on and reported.

    Attributes
    ----------
    check : str
        One of :data:`STRUCTURAL_CHECKS`.
    sequestered : int
        How many instances the check sequestered, each once, an identical
        copy counting as the instance it copies, from 0: those whose reasons
        :func:`sequestering_checks` gives the check for. The report refuses a
        count above that of its ``sequestered`` section, which lists a copy
        by its own label.
    reported : int
        How many instances have a finding of the check that the run
        reported without acting on it, each once, from 0.
    """

    check: str
    sequestered: int
    reported: int


def sequestering_checks(reasons: Iterable[SequestrationReason]) -> frozenset[str]:
    """Return the structural checks that sequestered an instance for these reasons.

    >>> sequestering_checks(
    ...     [sequestration_reason(TransformReason.REQUIRED_ATTRIBUTE_LOST)]
    ... )
    frozenset({'iod-requirements'})
    """
    given = {(reason.stage, reason.code) for reason in reasons}
    return frozenset(check for check, codes in _CHECK_REASONS.items() if given & codes)


def _no_checks() -> tuple[StructuralCheck, ...]:
    return tuple(StructuralCheck(check, 0, 0) for check in STRUCTURAL_CHECKS)


@dataclasses.dataclass(frozen=True)
class SeveralPatientStudies:
    """What a run did with the studies whose instances name several patients.

    Attributes
    ----------
    handling : ~pymedphys._dicom.deidentify.reference_graph.SeveralPatients
        The run's choice: :attr:`~.SeveralPatients.STOP`, the default,
        under which a run with such a study stops before anything is
        written, or :attr:`~.SeveralPatients.SEQUESTER`, under which every
        instance of each is sequestered and the rest of the run goes ahead
        (D-026).
    sequestered : int
        How many such studies the run sequestered, from 0; always 0 under
        :attr:`~.SeveralPatients.STOP`.
    """

    handling: SeveralPatients = SeveralPatients.STOP
    sequestered: int = 0


@dataclasses.dataclass(frozen=True)
class Readiness:
    """Whether a ``public-release`` run is ready for release, by its three gates.

    Each gate is passed, with no reason, or failed, with the first reason
    that held, and passing one passes no other (D-017).
    :func:`~pymedphys._dicom.deidentify.readiness.readiness` decides them.

    Attributes
    ----------
    review : str or None
        The opaque reference of the earlier run's QC pack that the run was
        given, or None without one.
    assessment : str or None
        The opaque reference of the risk assessment recorded beside it, or
        None without one.
    statistical : ~pymedphys._dicom.deidentify.reasons.StatisticalReason or None
        Why the statistical gate failed, or None where it passed.
    pixel_and_face : ~pymedphys._dicom.deidentify.reasons.ReviewReason or None
        Why the pixel and face review gate failed, one of
        :data:`PIXEL_AND_FACE_REASONS`, or None where it passed.
    attestation : ~pymedphys._dicom.deidentify.reasons.ReviewReason or None
        Why the human QC attestation gate failed, one of
        :data:`ATTESTATION_REASONS`, or None where it passed.
    """

    review: str | None
    assessment: str | None
    statistical: StatisticalReason | None
    pixel_and_face: ReviewReason | None
    attestation: ReviewReason | None

    @property
    def ready(self) -> bool:
        """Whether every gate passed."""
        return (
            self.statistical is None
            and self.pixel_and_face is None
            and self.attestation is None
        )


@dataclasses.dataclass(frozen=True)
class DosesInFaceBlock:
    """The RT Doses that a run released or held with more dose in a defaced
    series' face block than it sets to zero there, by what it did with them
    (D-051).

    An identical copy of an input is the same instance, so it is not counted
    again.

    Attributes
    ----------
    held : int
        How many it wrote as received and held, without a reviewer's choice.
    released_as_written, released_set_to_zero : tuple of pathlib.PurePosixPath
        The output name of each that it released written as received, or
        set to zero in the block beyond the fraction, as a reviewer chose.
    held_as_written, held_set_to_zero : int
        How many it held, so written, as a reviewer chose.
    """

    held: int = 0
    released_as_written: tuple[PurePosixPath, ...] = ()
    held_as_written: int = 0
    released_set_to_zero: tuple[PurePosixPath, ...] = ()
    held_set_to_zero: int = 0


@dataclasses.dataclass(frozen=True)
class UndefacedInstances:
    """The instances that a run released or held in a defaced CT series'
    Frame of Reference, naming none, or referring to a defaced slice, whose
    outline or pixel data it did not clean of the face, by whether a
    reviewer gave each a face verdict of its own (D-050).

    An identical copy of an input is the same instance, so it is not counted
    again.

    Attributes
    ----------
    held : int
        How many it held without a verdict of their own.
    released : tuple of pathlib.PurePosixPath
        The output name of each that it released on a verdict of absent of
        its own.
    held_with_own_verdict : int
        How many it held though a reviewer gave each a verdict of its own,
        since that verdict was present, its series was marked present, or
        the run writes other pixel data or contours of it than the reviewed
        run did.
    """

    held: int = 0
    released: tuple[PurePosixPath, ...] = ()
    held_with_own_verdict: int = 0


@dataclasses.dataclass(frozen=True)
class ReleaseReport:
    """A release report's record of the method, the runtime, and the run.

    Attributes
    ----------
    policy : PolicyRecord
    method : ~pymedphys._dicom.deidentify.method_digest.MethodDigestComponents
    runtime : ~pymedphys._dicom.deidentify.runtime.RuntimeEnvironment
    project_key : str or None
        The identifier of the run's project key, or None for a run-scoped
        key.
    qc_review : ~pymedphys._dicom.deidentify.qc_attestation.AttestationRecord or None
    face_review : str or None
    face_blocks : ~pymedphys._dicom.deidentify.face_blocks.FaceBlockCounts or None
    doses_in_face_block : DosesInFaceBlock or None
    undefaced_instances : UndefacedInstances or None
    redaction_review : str or None
    redaction_frames_not_shown : int or None
        With ``redaction_review``, how many frames of the source files that
        its verdicts approved the reviewer was not shown; None without it.
    redaction_review_modes : mapping of str to int or None
        With ``redaction_review``, how many of the source files that its
        verdicts approved were reviewed in each mode, by the mode's value,
        as :data:`REVIEW_MODES` names them; None without it.
    residual_review : str or None
    pixel_regions : PixelRegionCounts or None
    readiness : Readiness or None
    released : tuple of pathlib.PurePosixPath
    sequestered : tuple of SequesteredInstance
    search_coverage : tuple of SearchCoverage
    exempted_findings : tuple of ExemptedFindings
    held_for_review : tuple of HeldForReview
    roi_names : ~pymedphys._dicom.deidentify.reviewed_roi_names.RoiNameCounts
    descriptors : ~pymedphys._dicom.deidentify.reviewed_descriptors.DescriptorCounts
    annotations : ~pymedphys._dicom.deidentify.reviewed_annotations.AnnotationCounts
    icc_profiles : IccProfileCounts
    replaced_definitions : tuple of ReplacedDefinitions
    reference_findings : tuple of ReferenceFindings
    pixel_risks : tuple of PixelRiskCount
    source_gaps : tuple of SourceGapCount
    structural_checks : tuple of StructuralCheck
    several_patients : SeveralPatientStudies
    """

    policy: PolicyRecord
    method: MethodDigestComponents
    runtime: RuntimeEnvironment
    project_key: str | None = None
    qc_review: AttestationRecord | None = None
    face_review: str | None = None
    face_blocks: FaceBlockCounts | None = None
    doses_in_face_block: DosesInFaceBlock | None = None
    undefaced_instances: UndefacedInstances | None = None
    redaction_review: str | None = None
    redaction_frames_not_shown: int | None = None
    redaction_review_modes: Mapping[str, int] | None = None
    residual_review: str | None = None
    pixel_regions: PixelRegionCounts | None = None
    readiness: Readiness | None = None
    released: tuple[PurePosixPath, ...] = ()
    sequestered: tuple[SequesteredInstance, ...] = ()
    search_coverage: tuple[SearchCoverage, ...] = ()
    exempted_findings: tuple[ExemptedFindings, ...] = ()
    held_for_review: tuple[HeldForReview, ...] = ()
    roi_names: RoiNameCounts = dataclasses.field(
        default_factory=lambda: RoiNameCounts({}, {})
    )
    descriptors: DescriptorCounts = dataclasses.field(
        default_factory=lambda: DescriptorCounts({}, {})
    )
    annotations: AnnotationCounts = dataclasses.field(
        default_factory=lambda: AnnotationCounts({}, {})
    )
    icc_profiles: IccProfileCounts = dataclasses.field(default_factory=IccProfileCounts)
    replaced_definitions: tuple[ReplacedDefinitions, ...] = ()
    reference_findings: tuple[ReferenceFindings, ...] = ()
    pixel_risks: tuple[PixelRiskCount, ...] = ()
    source_gaps: tuple[SourceGapCount, ...] = ()
    structural_checks: tuple[StructuralCheck, ...] = dataclasses.field(
        default_factory=_no_checks
    )
    several_patients: SeveralPatientStudies = dataclasses.field(
        default_factory=SeveralPatientStudies
    )


def attribute_tags(path: ElementPath) -> str:
    """Return an element's tags from the outermost sequence, without items.

    >>> attribute_tags(ElementPath((("(0010,1002)", 3),), "(0010,0020)"))
    '(0010,1002) > (0010,0020)'
    """
    return " > ".join([*(tag for tag, _ in path.items), path.tag])


def sequestration_reason(
    cause: (
        Disposition
        | UnsupportedIod
        | SourceReason
        | FindingKind
        | Sequestration
        | RunReason
        | TransformReason
        | DescriptorReason
        | WriteReason
        | PreservationReason
        | ReleaseReason
    ),
) -> SequestrationReason:
    """Return the reason that a stage gives for sequestering an instance.

    Raises
    ------
    ValueError
        For a disposition or finding that does not sequester an instance:
        :attr:`~.scope.Disposition.SUPPORTED`; or a dangling reference, an
        identical duplicate, or a frame of reference mismatch, which are
        reported only. An instance missing an identifier is sequestered, as
        the run pipeline does by default, and so is each instance of a study
        with several patients, where the run is told to sequester it rather
        than stop (D-026);
        or a reason of the run that refuses an input rather than
        sequestering it, such as a symbolic link. For
        :attr:`~.scope.Disposition.UNSUPPORTED_IOD` alone, which a report
        gives only with its IOD, from an :class:`~.scope.UnsupportedIod`;
        and for an :class:`~.scope.UnsupportedIod` whose IOD is not one
        that Table B.5-1 names and the release does not support.
    TypeError
        For anything else.
    """
    if isinstance(cause, UnsupportedIod):
        if cause.code is not Disposition.UNSUPPORTED_IOD:
            raise TypeError("an UnsupportedIod must have its code")
        if _string(cause.iod) not in unsupported_iods():
            raise ValueError("an UnsupportedIod names an IOD that is not unsupported")
        return SequestrationReason("scope", cause.code.value, iod=cause.iod)
    if cause is Disposition.UNSUPPORTED_IOD:
        raise ValueError("Disposition.UNSUPPORTED_IOD is given with its IOD")
    if isinstance(cause, Sequestration):
        return SequestrationReason(
            "walker",
            cause.reason.value,
            attribute_tags(cause.path),
            cause.action,
            cause.vr,
        )
    if isinstance(cause, ReleaseReason):
        if not isinstance(cause.code, ReasonCode):
            raise TypeError("a release reason must have a ReasonCode")
        return SequestrationReason(
            "release",
            cause.code.value,
            None if cause.path is None else attribute_tags(cause.path),
        )
    stage = _STAGES.get(type(cause))  # type: ignore[arg-type]
    if stage is None:
        raise TypeError("a reason must come from a stage that sequesters instances")
    if cause.value not in _SEQUESTERING[stage]:
        raise ValueError(f"{type(cause).__name__}.{cause.name} does not sequester")
    return SequestrationReason(stage, cause.value)


def sequestration_labels(
    count: int, *, rng: random.Random | None = None
) -> tuple[str, ...]:
    """Return a label for each of ``count`` sequestered instances, at random.

    The labels are ``S-0001`` to ``S-n``, all with the same number of
    digits, at least four, given in an order drawn from ``rng``, by default the
    operating system's source of randomness, so that a label says nothing
    of an instance or of its place in the run (D-026). Only the QC pack maps
    labels to sources.
    """
    labels = _labels(count)
    (rng or secrets.SystemRandom()).shuffle(labels)
    return tuple(labels)


def _labels(count: int) -> list[str]:
    width = max(4, len(str(count)))
    return [f"S-{number:0{width}d}" for number in range(1, count + 1)]


def search_coverage(
    instances: Iterable[Iterable[NotSearched | Unsearched]],
) -> tuple[SearchCoverage, ...]:
    """Count the values not searched by attribute and reason (D-027).

    ``instances`` holds, for each instance, its records of what the
    residual search did not search. A source value counts once for each
    reason, however many of its forms or spellings that reason left out,
    since a :class:`~pymedphys._dicom.deidentify.residuals.NotSearched`
    names one form of a value at its place, and an
    :class:`~pymedphys._dicom.deidentify.residuals.Unsearched` a value
    left out in whole or, for a written constant, in part. Values at the same place in different instances count apart.
    The counts are in the order of their attributes and reasons.

    >>> from pymedphys._dicom.deidentify.residuals import (
    ...     Unsearched, UnsearchedReason)
    >>> place = ElementPath((), "(0010,0020)")
    >>> retained = Unsearched(place, UnsearchedReason.RETAINED)
    >>> search_coverage([[retained, retained], [retained]])
    (SearchCoverage(attribute='(0010,0020)', reason='retained', count=2),)
    """
    counts: collections.Counter[tuple[str, str]] = collections.Counter()
    for records in instances:
        if isinstance(records, (NotSearched, Unsearched)):
            raise TypeError("records must be given for each instance")
        places = set()
        for record in records:
            if not isinstance(record, (NotSearched, Unsearched)):
                raise TypeError("a record must be NotSearched or Unsearched")
            places.add((record.source, record.reason.value))
        for source, reason in places:
            counts[attribute_tags(source), reason] += 1
    return tuple(
        SearchCoverage(attribute, reason, count)
        for (attribute, reason), count in sorted(counts.items())
    )


def exempted_findings(
    instances: Iterable[Iterable[tuple[Finding, Exemption]]],
) -> tuple[ExemptedFindings, ...]:
    """Count the instances with each kind of exempted residual finding.

    ``instances`` holds, for each instance, its residual findings that an
    exemption kept from review, each with the exemption, as
    :attr:`~pymedphys._dicom.deidentify.release_gate.ReleaseCondition.exempted`
    gives them. An instance counts once for an exemption, source attribute,
    and attribute found in, however many of its items or values have it. The
    counts are in the order of their exemptions and attributes.

    Raises
    ------
    TypeError
        If the findings are not given for each instance, or one is not a
        :class:`~pymedphys._dicom.deidentify.residuals.Finding` with an
        :class:`~pymedphys._dicom.deidentify.residual_exemptions.Exemption`.
    ValueError
        For a finding outside a data set element, which no exemption explains.

    >>> from pymedphys._dicom.deidentify.file_layout import Location
    >>> from pymedphys._dicom.deidentify.residuals import Form, ValueKind
    >>> finding = Finding(
    ...     ElementPath((), "(0009,1012)"),
    ...     ValueKind.TEXT,
    ...     Form.VALUE,
    ...     "ascii",
    ...     Location(Region.DATA_SET, ElementPath((), "(0008,0070)"), "LO"),
    ...     200,
    ... )
    >>> exempted_findings([[(finding, Exemption.EQUIPMENT)], []])
    (ExemptedFindings(exemption='equipment', attribute='(0009,1012)', found_in='(0008,0070)', count=1),)
    """
    counts: collections.Counter[tuple[str, str, str]] = collections.Counter()
    for pairs in instances:
        if isinstance(pairs, tuple) and pairs and isinstance(pairs[0], Finding):
            raise TypeError("exempted findings must be given for each instance")
        found = set()
        for pair in pairs:
            if not (
                isinstance(pair, tuple)
                and len(pair) == 2
                and isinstance(pair[0], Finding)
                and isinstance(pair[1], Exemption)
            ):
                raise TypeError("an exempted finding must be a Finding and Exemption")
            finding, exemption = pair
            element = finding.location.element
            if finding.location.region is not Region.DATA_SET or element is None:
                raise ValueError("an exempted finding must be in a data set element")
            found.add(
                (
                    exemption.value,
                    attribute_tags(finding.source),
                    attribute_tags(element),
                )
            )
        counts.update(found)
    return tuple(
        ExemptedFindings(exemption, attribute, found_in, count)
        for (exemption, attribute, found_in), count in sorted(counts.items())
    )


def source_gaps(
    instances: Iterable[Iterable[SourceGap]],
) -> tuple[SourceGapCount, ...]:
    """Count the instances whose sources lack each required attribute.

    ``instances`` holds, for each instance, what its source lacks. An
    instance counts once for an attribute and Type, however many of its
    items lack it. The counts are in the order of their attributes and
    Types.

    >>> gap = SourceGap(ElementPath((), "(0008,0060)"), "1")
    >>> source_gaps([[gap], [gap], []])
    (SourceGapCount(attribute='(0008,0060)', type='1', count=2),)
    """
    counts: collections.Counter[tuple[str, str]] = collections.Counter()
    for gaps in instances:
        if isinstance(gaps, SourceGap):
            raise TypeError("gaps must be given for each instance")
        found = set()
        for gap in gaps:
            if not isinstance(gap, SourceGap):
                raise TypeError("a gap must be a SourceGap")
            found.add((attribute_tags(gap.path), gap.type))
        counts.update(found)
    return tuple(
        SourceGapCount(attribute, gap_type, count)
        for (attribute, gap_type), count in sorted(counts.items())
    )


def held_for_review(
    instances: Iterable[
        Iterable[
            HeldRoiName
            | HeldDescriptor
            | HeldPixelData
            | HeldVisualFeatures
            | HeldAnnotation
            | ReleaseReason
        ]
    ],
) -> tuple[HeldForReview, ...]:
    """Count the instances held for review by stage and reason (D-009).

    ``instances`` holds, for each held instance, its reasons: a ROI Name
    that descriptor cleaning held, a value of an attribute that another
    option's cleaner left to the reviewed descriptors list that descriptor
    cleaning held (D-038), why a pixel option held its pixel data
    (D-037), the reason that an instance that can show a face does not
    satisfy the Clean Recognizable Visual Features Option, a graphic
    annotation that Clean Graphics held (D-062), or a release gate's reason
    that requires QC review. An instance
    counts once for each stage and code, however many of its names or
    attributes have it. The counts are in the order of their stages and
    codes.

    Raises
    ------
    TypeError
        For a reason of another type, or a release gate's reason that does
        not require QC review.
    """
    counts: collections.Counter[tuple[str, str]] = collections.Counter()
    for reasons in instances:
        if isinstance(
            reasons,
            (
                HeldRoiName,
                HeldDescriptor,
                HeldPixelData,
                HeldVisualFeatures,
                HeldAnnotation,
                ReleaseReason,
            ),
        ):
            raise TypeError("reasons must be given for each instance")
        codes = set()
        for reason in reasons:
            if isinstance(reason, HeldRoiName):
                codes.add(("roi-names", reason.reason.value))
            elif isinstance(reason, HeldDescriptor):
                codes.add(("descriptors", reason.reason.value))
            elif isinstance(reason, HeldPixelData):
                codes.add(("pixel-data", reason.reason.value))
            elif isinstance(reason, HeldVisualFeatures):
                codes.add(("visual-features", reason.reason.value))
            elif isinstance(reason, HeldAnnotation):
                codes.add(("annotations", reason.reason.value))
            elif (
                isinstance(reason, ReleaseReason)
                and reason.decision is Decision.QC_REVIEW
                and isinstance(reason.code, ReasonCode)
            ):
                codes.add(("release", reason.code.value))
            else:
                raise TypeError(
                    "a held reason must be a HeldRoiName, a HeldDescriptor, a "
                    "HeldPixelData, a HeldVisualFeatures, a HeldAnnotation, "
                    "or a release reason that requires QC review"
                )
        counts.update(codes)
    return tuple(
        HeldForReview(stage, code, count)
        for (stage, code), count in sorted(counts.items())
    )


def reference_findings(
    instances: Iterable[Iterable[FindingKind]],
) -> tuple[ReferenceFindings, ...]:
    """Count the instances with reported reference findings, by kind.

    ``instances`` holds, for each instance with one, the kinds of its
    findings that the run reports without acting on them. An instance
    counts once for each kind, however many of its findings or groups have
    it. The counts are in the order of their kinds' values.

    >>> reference_findings(
    ...     [[FindingKind.DANGLING_REFERENCE] * 2, [FindingKind.DANGLING_REFERENCE]]
    ... )
    (ReferenceFindings(kind='dangling-reference', count=2),)

    Raises
    ------
    TypeError
        For a kind that is not a
        :class:`~pymedphys._dicom.deidentify.reference_graph.FindingKind` in
        :data:`REPORTED_FINDINGS`.
    """
    counts: collections.Counter[str] = collections.Counter()
    for kinds in instances:
        if isinstance(kinds, FindingKind):
            raise TypeError("kinds must be given for each instance")
        found = set()
        for kind in kinds:
            if kind not in REPORTED_FINDINGS:
                raise TypeError(
                    "a reference finding must be a FindingKind that the run "
                    "reports without acting on it"
                )
            found.add(kind.value)
        counts.update(found)
    return tuple(
        ReferenceFindings(kind, count) for kind, count in sorted(counts.items())
    )


def pixel_risks(
    instances: Iterable[tuple[str, Iterable[tuple[Risk, Indicator]]]],
) -> tuple[PixelRiskCount, ...]:
    """Count the instances that show each risk in their pixel data, by disposition.

    ``instances`` holds, for each released or held instance with an
    indicator, its disposition and the risk and indicator of each of its
    findings, its own and its series'. An instance counts once for each
    risk that any of its findings bears on, and once for each of that risk's
    indicators, however many of its findings have it. The counts are in the
    order of disposition, risk, and indicator, each risk's count of
    instances first.

    >>> pixel_risks(
    ...     [
    ...         (
    ...             "released",
    ...             [
    ...                 (Risk.BURNED_IN_TEXT, Indicator.SECONDARY_IMAGE),
    ...                 (Risk.BURNED_IN_TEXT, Indicator.CONVERTED_IMAGE),
    ...             ],
    ...         ),
    ...         ("released", [(Risk.BURNED_IN_TEXT, Indicator.SECONDARY_IMAGE)]),
    ...     ]
    ... )  # doctest: +NORMALIZE_WHITESPACE
    (PixelRiskCount(disposition='released', risk='burned-in-text', indicator=None, count=2),
     PixelRiskCount(disposition='released', risk='burned-in-text', indicator='converted-image', count=1),
     PixelRiskCount(disposition='released', risk='burned-in-text', indicator='secondary-image', count=2))

    Raises
    ------
    TypeError
        For a disposition other than ``"released"`` or
        ``"held-for-review"``, or a finding that is not a
        :class:`~pymedphys._dicom.deidentify.pixel_risk.Risk` and an
        :class:`~pymedphys._dicom.deidentify.pixel_risk.Indicator` that
        bears on it.
    """
    counts: collections.Counter[tuple[str, str, str]] = collections.Counter()
    for disposition, findings in instances:
        if disposition not in PIXEL_RISK_DISPOSITIONS:
            raise TypeError("a pixel risk's instance must be released or held")
        found = set()
        for risk, indicator in findings:
            if not isinstance(risk, Risk) or not isinstance(indicator, Indicator):
                raise TypeError("a pixel risk must be a Risk and an Indicator")
            if indicator.risk not in (None, risk):
                raise TypeError("an indicator must bear on its finding's risk")
            found.update(
                {
                    (disposition, risk.value, ""),
                    (disposition, risk.value, indicator.value),
                }
            )
        counts.update(found)
    return tuple(
        PixelRiskCount(disposition, risk, indicator or None, count)
        for (disposition, risk, indicator), count in sorted(
            counts.items(),
            key=lambda item: (
                PIXEL_RISK_DISPOSITIONS.index(item[0][0]),
                *item[0][1:],
            ),
        )
    )


def release_report(
    policy: Policy,
    *,
    vocabulary: tg263.Nomenclature | None,
    reviewed_roi_names: str | None,
    reviewed_descriptors: str | None = None,
    technique_vocabulary: str | None = None,
    text_finder: Mapping[str, object] | None = None,
    pixel_region_rules: str | None = None,
    reviewed_annotations: str | None = None,
    safe_private_list: SafePrivateList = SafePrivateList.REVIEWED,
    project_key: str | None = None,
    qc_review: AttestationRecord | None = None,
    face_review: str | None = None,
    face_blocks: FaceBlockCounts | None = None,
    doses_in_face_block: DosesInFaceBlock | None = None,
    undefaced_instances: UndefacedInstances | None = None,
    redaction_review: str | None = None,
    redaction_frames_not_shown: int | None = None,
    redaction_review_modes: Mapping[str, int] | None = None,
    residual_review: str | None = None,
    pixel_regions: PixelRegionCounts | None = None,
    readiness: Readiness | None = None,
    released: Iterable[PurePosixPath] = (),
    sequestered: Iterable[SequesteredInstance] = (),
    coverage: Iterable[SearchCoverage] = (),
    exempted: Iterable[ExemptedFindings] = (),
    held: Iterable[HeldForReview] = (),
    roi_names: RoiNameCounts | None = None,
    descriptors: DescriptorCounts | None = None,
    annotations: AnnotationCounts | None = None,
    icc_profiles: IccProfileCounts | None = None,
    replaced_definitions: Iterable[ReplacedDefinitions] = (),
    findings: Iterable[ReferenceFindings] = (),
    pixel: Iterable[PixelRiskCount] = (),
    gaps: Iterable[SourceGapCount] = (),
    checks: Iterable[StructuralCheck] | None = None,
    several_patients: SeveralPatientStudies | None = None,
) -> ReleaseReport:
    """Return the release report of a policy, its method, the runtime, and a run.

    Parameters
    ----------
    policy : Policy
        A validated policy, such as one from
        :func:`~pymedphys._dicom.deidentify.policy.compose_policy`.
    vocabulary : ~pymedphys._nomenclature.tg263.Nomenclature or None
        The TG-263 vocabulary that descriptor cleaning matches ROI Names
        against, or None without one. It must be given by name, and has no
        default, so that every caller states whether there is one. The
        report records only its content digest.
    reviewed_roi_names : str or None
        The keyed digest of the reviewed-names list whose decisions
        descriptor cleaning applies to ROI Names, or None without a list. It
        must be given by name, and has no default, so that every caller
        states whether there is one. The report records only this digest.
    reviewed_descriptors : str or None, optional
        The keyed digest of the reviewed descriptors list whose decisions
        descriptor cleaning applies to free-text descriptors, or None, the
        default, without a list. The report records only this digest.
    technique_vocabulary : str or None, optional
        The SHA-256 of the technique vocabulary that descriptor cleaning
        applies to technique descriptors, or None, the default, without one.
    text_finder : Mapping of str to object, or None, optional
        The class and description of the method of the text finder that the
        Clean Pixel Data Option applies, as
        :func:`~pymedphys._dicom.deidentify.pixel_cleaning.finder_description`
        gives them, or None, the default, without one. The report records
        only their digest.
    pixel_region_rules : str or None, optional
        The keyed digest of the reviewed region rules whose regions the
        Clean Pixel Data Option blacks out beside the text finder's, as
        :meth:`~pymedphys._dicom.deidentify.pixel_region_rules.PixelRegionRules.keyed_digest`
        gives it, or None, the default, without rules. The report records
        only this digest.
    reviewed_annotations : str or None, optional
        The keyed digest of the reviewed annotations list whose decisions
        the Clean Graphics Option applies to graphic annotations, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_annotations.ReviewedAnnotations.keyed_digest`
        gives it, or None, the default, without a list. The report records
        only this digest.
    safe_private_list : SafePrivateList, optional
        Under the Retain Safe Private Option, the list whose rules settle
        private attributes: the reviewed rules, the default, or TCIA's
        Private Tag Dictionary. The report records which, and nothing
        without the Option.
    project_key : str, optional
        The identifier of the project key whose subject profiles the run
        read and recorded (D-004), as
        :attr:`~pymedphys._dicom.deidentify.keys.DeidKey.key_id` gives it;
        None, the default, for a run-scoped key. The report records the
        identifier, never the key.
    qc_review : ~pymedphys._dicom.deidentify.qc_attestation.AttestationRecord, optional
        The run's QC pack by its reference, with its attestation's outcome
        and the releaser's confirmations, from
        :func:`~pymedphys._dicom.deidentify.qc_attestation.attestation_record`;
        None, the default, where the run wrote no QC pack.
    face_review : str, optional
        Under the Clean Recognizable Visual Features Option, the reference of
        the attested QC pack whose face verdicts the run applied, from
        :class:`~pymedphys._dicom.deidentify.face_review.FaceReview`; None,
        the default, otherwise.
    face_blocks : ~pymedphys._dicom.deidentify.face_blocks.FaceBlockCounts, optional
        With ``face_review``, how many series of CT Image instances the run
        defaced, and how many it did not, by why; None, the default, counts
        none.
    redaction_review : str, optional
        Under the Clean Pixel Data Option, the reference of the attested QC
        pack whose redaction verdicts the run applied, from
        :class:`~pymedphys._dicom.deidentify.redaction_review.RedactionReview`;
        None, the default, otherwise.
    redaction_frames_not_shown : int, optional
        With ``redaction_review``, and only with it, how many frames of the
        source files that its verdicts approved the reviewer was not shown
        (:attr:`~pymedphys._dicom.deidentify.redaction_review.RedactionReview.not_shown`).
    redaction_review_modes : mapping of str to int, optional
        With ``redaction_review``, and only with it, how many of the source
        files that its verdicts approved were reviewed in each mode, every
        mode that :data:`REVIEW_MODES` names given
        (:attr:`~pymedphys._dicom.deidentify.redaction_review.RedactionReview.modes`).
    residual_review : str, optional
        The reference of the attested QC pack whose clearings of residual
        findings the run applied, from
        :class:`~pymedphys._dicom.deidentify.residual_review.ResidualReview`;
        None, the default, otherwise.
    pixel_regions : PixelRegionCounts, optional
        Under the Clean Pixel Data Option, how many regions the option
        blacked out in the run's instances without a reviewer's verdict, by
        what gave them; None, the default, counts none under the option,
        and is the only value without it.
    readiness : Readiness, optional
        Under the ``public-release`` preset, whether the run is ready for
        release, from
        :func:`~pymedphys._dicom.deidentify.readiness.readiness`; None, the
        default, otherwise.
    released : iterable of pathlib.PurePosixPath, optional
        The output name of each released instance, as
        :func:`~pymedphys._dicom.deidentify.output_names.instance_path`
        gives it.
    sequestered : iterable of SequesteredInstance, optional
        The run's sequestered instances.
    coverage : iterable of SearchCoverage, optional
        How many values the run's residual search did not search, from
        :func:`search_coverage`.
    exempted : iterable of ExemptedFindings, optional
        How many of the run's released instances have each kind of residual
        finding that an exemption kept from review, from
        :func:`exempted_findings`.
    held : iterable of HeldForReview, optional
        How many of the run's instances were held for review, by reason,
        from :func:`held_for_review`.
    roi_names : ~pymedphys._dicom.deidentify.reviewed_roi_names.RoiNameCounts, optional
        What descriptor cleaning wrote for the run's ROI Names, from
        :meth:`~pymedphys._dicom.deidentify.reviewed_roi_names.ReviewQueue.report_counts`;
        None, the default, counts none.
    descriptors : ~pymedphys._dicom.deidentify.reviewed_descriptors.DescriptorCounts, optional
        What descriptor cleaning wrote for the run's free-text descriptors,
        from
        :meth:`~pymedphys._dicom.deidentify.reviewed_descriptors.DescriptorReviewQueue.report_counts`;
        None, the default, counts none.
    annotations : ~pymedphys._dicom.deidentify.reviewed_annotations.AnnotationCounts, optional
        What the Clean Graphics Option wrote for the graphic annotations of
        the run's Presentation States, from
        :meth:`~pymedphys._dicom.deidentify.reviewed_annotations.AnnotationReviewQueue.report_counts`;
        None, the default, counts none.
    icc_profiles : IccProfileCounts, optional
        What D wrote in place of the ICC Profiles of the run's released and
        held instances; None, the default, counts none.
    replaced_definitions : iterable of ReplacedDefinitions, optional
        How many values of each definition attribute of the run's released
        and held instances were replaced because the pinned tables do not
        register them; by default, none.
    findings : iterable of ReferenceFindings, optional
        How many of the run's instances have each kind of reference finding
        that the run reports without acting on it, from
        :func:`reference_findings`.
    pixel : iterable of PixelRiskCount, optional
        How many of the run's released and held instances show each risk in
        their pixel data, and each indicator of it, from :func:`pixel_risks`.
    gaps : iterable of SourceGapCount, optional
        How many of the run's instances' sources lack each attribute that
        their IOD requires, from :func:`source_gaps`.
    checks : iterable of StructuralCheck, optional
        How many instances each of :data:`STRUCTURAL_CHECKS` sequestered and
        reported without acting on them, each check once, in that order;
        None, the default, for none of each.
    several_patients : SeveralPatientStudies, optional
        What the run did with the studies whose instances name several
        patients; None, the default, for the default choice, to stop, with
        none sequestered.

    Returns
    -------
    ReleaseReport

    Raises
    ------
    TypeError, ValueError
        For any reason
        :func:`~pymedphys._dicom.deidentify.method_digest.method_digest_components`
        gives.

    Examples
    --------
    >>> from pymedphys._dicom.deidentify.policy import compose_policy
    >>> report = release_report(
    ...     compose_policy("basic"), vocabulary=None, reviewed_roi_names=None
    ... )
    >>> report.policy.preset, report.policy.options
    ('basic', ())
    >>> list(report_document(report))
    ['format', 'policy', 'method', 'runtime', 'key', 'qc_review', 'face_review', 'redaction_review', 'residual_review', 'pixel_regions', 'readiness', 'released', 'sequestered', 'held_for_review', 'roi_names', 'descriptors', 'annotations', 'icc_profiles', 'replaced_definitions', 'reference_findings', 'pixel_risks', 'search_coverage', 'exempted_findings', 'source_gaps', 'structural_checks', 'studies_with_several_patients']
    """
    if not isinstance(policy, Policy):
        raise TypeError("policy must be a Policy")
    return ReleaseReport(
        policy=PolicyRecord(
            preset=policy.preset,
            edition=policy.edition,
            options=tuple(policy.options),
            claims_conformance=policy.claims_conformance,
        ),
        method=method_digest.method_digest_components(
            policy,
            vocabulary=vocabulary,
            reviewed_roi_names=reviewed_roi_names,
            reviewed_descriptors=reviewed_descriptors,
            technique_vocabulary=technique_vocabulary,
            text_finder=text_finder,
            pixel_region_rules=pixel_region_rules,
            reviewed_annotations=reviewed_annotations,
            safe_private_list=safe_private_list,
        ),
        runtime=runtime_environment(),
        project_key=project_key,
        qc_review=qc_review,
        face_review=face_review,
        face_blocks=face_blocks,
        doses_in_face_block=(
            DosesInFaceBlock()
            if doses_in_face_block is None and face_review is not None
            else doses_in_face_block
        ),
        undefaced_instances=(
            UndefacedInstances()
            if undefaced_instances is None and face_review is not None
            else undefaced_instances
        ),
        redaction_review=redaction_review,
        redaction_frames_not_shown=redaction_frames_not_shown,
        redaction_review_modes=redaction_review_modes,
        residual_review=residual_review,
        pixel_regions=(
            PixelRegionCounts()
            if pixel_regions is None and CLEAN_PIXEL_DATA in policy.options
            else pixel_regions
        ),
        readiness=readiness,
        released=tuple(released),
        sequestered=tuple(sequestered),
        search_coverage=tuple(coverage),
        exempted_findings=tuple(exempted),
        held_for_review=tuple(held),
        roi_names=RoiNameCounts({}, {}) if roi_names is None else roi_names,
        descriptors=DescriptorCounts({}, {}) if descriptors is None else descriptors,
        annotations=AnnotationCounts({}, {}) if annotations is None else annotations,
        icc_profiles=IccProfileCounts() if icc_profiles is None else icc_profiles,
        replaced_definitions=tuple(replaced_definitions),
        reference_findings=tuple(findings),
        pixel_risks=tuple(pixel),
        source_gaps=tuple(gaps),
        structural_checks=_no_checks() if checks is None else tuple(checks),
        several_patients=(
            SeveralPatientStudies() if several_patients is None else several_patients
        ),
    )


def _refuse(field: str, problem: str) -> ReleaseReportError:
    return ReleaseReportError(f"the release report's {field} {problem}")


def _matches(pattern: re.Pattern, value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _digest(field: str, value: object) -> str:
    if not _matches(_DIGEST, value):
        raise _refuse(field, "is not 64 lowercase hexadecimal digits")
    return str(value)


def _optional_digest(field: str, value: object) -> str | None:
    return None if value is None else _digest(field, value)


def _version(field: str, value: object) -> str:
    if not _matches(_VERSION, value):
        raise _refuse(field, "is not a version")
    return str(value)


def _package_path(value: object) -> bool:
    return isinstance(value, str) and all(
        _NAME.fullmatch(part) for part in value.split("/")
    )


def _digests(field: str, value: object, name: re.Pattern | None) -> dict[str, str]:
    """Return a mapping of names or package paths to digests, sorted by name."""
    if not isinstance(value, Mapping):
        raise _refuse(field, "is not a mapping")
    for key in value:
        if not (_matches(name, key) if name else _package_path(key)):
            raise _refuse(field, "has a name that is not within the package")
    return {key: _digest(field, value[key]) for key in sorted(value)}


def _policy_section(record: PolicyRecord) -> dict:
    if record.preset is not None and not (
        isinstance(record.preset, str) and record.preset in PRESETS
    ):
        raise _refuse("preset", "is not a preset")
    if not _matches(_EDITION, record.edition):
        raise _refuse("edition", "is not an edition")
    if not isinstance(record.options, tuple) or any(
        option not in ALL_OPTIONS for option in record.options
    ):
        raise _refuse("options", "are not PS3.15 options")
    if not isinstance(record.claims_conformance, bool):
        raise _refuse("claims_conformance", "is not true or false")
    return {
        "preset": record.preset,
        "edition": record.edition,
        "options": list(record.options),
        "claims_conformance": record.claims_conformance,
    }


def _method_section(method: MethodDigestComponents) -> dict:
    if method.method_digest_format != method_digest.FORMAT:
        raise _refuse("method_digest_format", "is not the method digest's format")
    return {
        "method_digest": _digest("method_digest", method.method_digest),
        "method_digest_format": method.method_digest_format,
        "engine_version": _version("engine_version", method.engine_version),
        "table_digests": _digests("table_digests", method.table_digests, _TABLE),
        "l2_rules_digest": _digest("l2_rules_digest", method.l2_rules_digest),
        "l3_rules": _optional_digest("l3_rules", method.l3_rules),
        "vocabulary_digest": _optional_digest(
            "vocabulary_digest", method.vocabulary_digest
        ),
        "reviewed_roi_names": _optional_digest(
            "reviewed_roi_names", method.reviewed_roi_names
        ),
        "reviewed_descriptors": _optional_digest(
            "reviewed_descriptors", method.reviewed_descriptors
        ),
        "technique_vocabulary_digest": _optional_digest(
            "technique_vocabulary_digest", method.technique_vocabulary_digest
        ),
        "text_finder_digest": _optional_digest(
            "text_finder_digest", method.text_finder_digest
        ),
        "pixel_region_rules": _optional_digest(
            "pixel_region_rules", method.pixel_region_rules
        ),
        "reviewed_annotations": _optional_digest(
            "reviewed_annotations", method.reviewed_annotations
        ),
        "safe_private_list": (
            None
            if method.safe_private_list is None
            else _code(
                "safe_private_list",
                method.safe_private_list,
                (each.value for each in SafePrivateList),
            )
        ),
        "generated_values_digest": _digest(
            "generated_values_digest", method.generated_values_digest
        ),
        "engine_files": _digests("engine_files", method.engine_files, None),
    }


def _runtime_section(environment: RuntimeEnvironment) -> dict:
    return {
        field.name: _version(field.name, getattr(environment, field.name))
        for field in dataclasses.fields(environment)
    }


def _key_section(project_key: str | None) -> dict:
    """Return the section that gives the scope of the run's key (D-004)."""
    if project_key is None:
        return {"scope": "run", "key_id": None}
    if _string(project_key) is None or not _KEY_ID.fullmatch(project_key):
        raise _refuse("key", "is not a key's identifier")
    return {"scope": "project", "key_id": project_key}


def _string(value: object) -> str | None:
    # A str subclass could carry anything in its methods or attributes, so
    # only a str itself is written, as the value that was checked.
    return value if type(value) is str else None  # pylint: disable=unidiomatic-typecheck


def _code(field: str, value: object, codes: Iterable[str]) -> str:
    text = _string(value)
    if text is None or text not in frozenset(codes):
        raise _refuse(field, "is not a code that the engine defines")
    return text


def _attribute(field: str, value: object) -> str:
    text = _string(value)
    if text is None or _ATTRIBUTE.fullmatch(text) is None:
        raise _refuse(field, "is not a path of tags")
    return text


def _reason_entry(reason: object) -> dict:
    if not isinstance(reason, SequestrationReason):
        raise _refuse("sequestered reasons", "are not a tuple of reasons")
    stage = _code("sequestered stage", reason.stage, _SEQUESTERING)
    code = _code("sequestered code", reason.code, _SEQUESTERING[stage])
    if (stage, code) == ("scope", Disposition.UNSUPPORTED_IOD.value):
        if (reason.attribute, reason.action, reason.vr) != (None, None, None):
            raise _refuse("sequestered attribute", "is given for another stage")
        return {
            "stage": stage,
            "code": code,
            "iod": _code("sequestered iod", reason.iod, unsupported_iods()),
        }
    if reason.iod is not None:
        raise _refuse("sequestered iod", "is given for another reason")
    if stage == "release":
        if (reason.action, reason.vr) != (None, None):
            raise _refuse("sequestered action", "is given for another stage")
        if reason.attribute is None:
            return {"stage": stage, "code": code}
        return {
            "stage": stage,
            "code": code,
            "attribute": _attribute("sequestered attribute", reason.attribute),
        }
    if stage != "walker":
        if (reason.attribute, reason.action, reason.vr) != (None, None, None):
            raise _refuse("sequestered attribute", "is given for another stage")
        return {"stage": stage, "code": code}
    return {
        "stage": stage,
        "code": code,
        "attribute": _attribute("sequestered attribute", reason.attribute),
        "action": _code("sequestered action", reason.action, _ACTIONS),
        "vr": None if reason.vr is None else _code("sequestered vr", reason.vr, VRS),
    }


# The releaser's confirmations in an attestation, in the report's order.
_CONFIRMATIONS = ("intended_use_checked", "residual_risk_accepted")


def _qc_review_section(record: AttestationRecord | None) -> dict | None:
    if record is None:
        return None
    if not isinstance(record, AttestationRecord):
        raise _refuse("qc_review", "is not an attestation record")
    if _string(record.reference) is None or not _REFERENCE.fullmatch(record.reference):
        raise _refuse("qc_review reference", "is not a QC pack's reference")
    if type(record.outcome) is not Outcome:  # pylint: disable = unidiomatic-typecheck
        raise _refuse("qc_review outcome", "is not an attestation outcome")
    confirmations = {name: getattr(record, name) for name in _CONFIRMATIONS}
    for name, value in confirmations.items():
        if value is not None and type(value) is not bool:  # pylint: disable = unidiomatic-typecheck
            raise _refuse(f"qc_review {name}", "is not true, false, or None")
        if value is not None and record.outcome is Outcome.NOT_ATTESTED:
            raise _refuse(f"qc_review {name}", "is given without an attestation")
    return {
        "reference": record.reference,
        "outcome": record.outcome.value,
        **confirmations,
    }


def _face_review_section(
    reference: str | None,
    counts: FaceBlockCounts | None,
    doses: DosesInFaceBlock | None = None,
    released: tuple[PurePosixPath, ...] = (),
    undefaced: UndefacedInstances | None = None,
) -> dict | None:
    if reference is None:
        if counts is not None:
            raise _refuse("face_review", "counts CT series without a face review")
        if doses is not None:
            raise _refuse("face_review", "counts RT Doses without a face review")
        if undefaced is not None:
            raise _refuse(
                "face_review", "counts undefaced instances without a face review"
            )
        return None
    if _string(reference) is None or not _REFERENCE.fullmatch(reference):
        raise _refuse("face_review", "is not a QC pack's reference")
    counts = FaceBlockCounts() if counts is None else counts
    if not isinstance(counts, FaceBlockCounts):
        raise _refuse("face_review ct_series", "is not counts of CT series")
    defaced = counts.defaced
    if type(defaced) is not int:  # pylint: disable = unidiomatic-typecheck
        raise _refuse("face_review ct_series defaced", "is not a whole number")
    if defaced < 0:
        raise _refuse("face_review ct_series defaced", "is negative")
    around = counts.around_targets
    if type(around) is not int:  # pylint: disable = unidiomatic-typecheck
        raise _refuse(
            "face_review ct_series defaced_around_targets", "is not a whole number"
        )
    if not 0 <= around <= defaced:
        raise _refuse(
            "face_review ct_series defaced_around_targets",
            "is negative or more than the series defaced",
        )
    eyes = {
        "defaced_eyes_unconfirmed": counts.eyes_unconfirmed,
        "defaced_eyes_confirmed": counts.eyes_confirmed,
    }
    for name, count in eyes.items():
        if type(count) is not int:  # pylint: disable = unidiomatic-typecheck
            raise _refuse(f"face_review ct_series {name}", "is not a whole number")
        if count < 0:
            raise _refuse(f"face_review ct_series {name}", "is negative")
    if sum(eyes.values()) > defaced:
        raise _refuse(
            "face_review ct_series defaced_eyes_unconfirmed",
            "with defaced_eyes_confirmed is more than the series defaced",
        )
    return {
        "reference": reference,
        "ct_series": {
            "defaced": defaced,
            "defaced_around_targets": around,
            **eyes,
            "not_defaced": [
                {"reason": code, "count": count}
                for code, count in _code_counts(
                    "face_review ct_series reason",
                    counts.not_defaced,
                    (FaceBlockProblem, SeriesProblem),
                )
            ],
        },
        "rt_doses_in_face_block": _doses_section(
            DosesInFaceBlock() if doses is None else doses, released
        ),
        "undefaced_in_defaced_frame": _undefaced_section(
            UndefacedInstances() if undefaced is None else undefaced, released
        ),
    }


def _doses_section(
    doses: DosesInFaceBlock, released: tuple[PurePosixPath, ...]
) -> dict[str, int | list[str]]:
    """The RT Doses with too much dose in a face block, each name one that
    the report releases, and none named twice."""
    field = "face_review rt_doses_in_face_block"
    if not isinstance(doses, DosesInFaceBlock):
        raise _refuse(field, "is not counts of RT Doses")
    section: dict[str, int | list[str]] = {}
    named: list[str] = []
    for name in (
        "held",
        "released_as_written",
        "held_as_written",
        "released_set_to_zero",
        "held_set_to_zero",
    ):
        value = getattr(doses, name)
        if name.startswith("released_"):
            if not isinstance(value, tuple) or not all(
                _is_output_name(path) for path in value
            ):
                raise _refuse(f"{field} {name}", "is not a tuple of output names")
            if not set(value) <= set(released):
                raise _refuse(f"{field} {name}", "names an instance not released")
            names = sorted(str(path) for path in value)
            named.extend(names)
            section[name] = names
            continue
        if type(value) is not int:  # pylint: disable = unidiomatic-typecheck
            raise _refuse(f"{field} {name}", "is not a whole number")
        if value < 0:
            raise _refuse(f"{field} {name}", "is negative")
        section[name] = value
    if len(set(named)) != len(named):
        raise _refuse(field, "names an instance twice")
    return section


def _undefaced_section(
    undefaced: UndefacedInstances, released: tuple[PurePosixPath, ...]
) -> dict[str, int | list[str]]:
    """The instances in a defaced frame that the run did not clean, each
    name one that the report releases, and none named twice."""
    field = "face_review undefaced_in_defaced_frame"
    if not isinstance(undefaced, UndefacedInstances):
        raise _refuse(field, "is not counts of undefaced instances")
    names = undefaced.released
    if not isinstance(names, tuple) or not all(_is_output_name(path) for path in names):
        raise _refuse(f"{field} released", "is not a tuple of output names")
    if not set(names) <= set(released):
        raise _refuse(f"{field} released", "names an instance not released")
    if len(set(names)) != len(names):
        raise _refuse(field, "names an instance twice")
    for name in ("held", "held_with_own_verdict"):
        value = getattr(undefaced, name)
        if type(value) is not int:  # pylint: disable = unidiomatic-typecheck
            raise _refuse(f"{field} {name}", "is not a whole number")
        if value < 0:
            raise _refuse(f"{field} {name}", "is negative")
    return {
        "held": undefaced.held,
        "released": sorted(str(path) for path in names),
        "held_with_own_verdict": undefaced.held_with_own_verdict,
    }


def _redaction_review_section(
    reference: str | None,
    not_shown: int | None,
    modes: Mapping[str, int] | None,
) -> dict | None:
    """Return the section that names the earlier run's attested QC pack whose
    redaction verdicts the run applied, counts the source files that they
    approved by the mode of their review, and counts the frames of those
    files that the reviewer was not shown."""
    if reference is None:
        if not_shown is not None or modes is not None:
            raise _refuse(
                "redaction_review", "counts files or frames without a reference"
            )
        return None
    if _string(reference) is None or not _REFERENCE.fullmatch(reference):
        raise _refuse("redaction_review", "is not a QC pack's reference")
    if (
        not isinstance(modes, Mapping)
        or set(modes) != set(REVIEW_MODES)
        or not all(
            type(count) is int and count >= 0  # pylint: disable = unidiomatic-typecheck
            for count in modes.values()
        )
    ):
        raise _refuse(
            "redaction_review", "needs its count of files in each review mode"
        )
    if not isinstance(not_shown, int) or isinstance(not_shown, bool) or not_shown < 0:
        raise _refuse("redaction_review", "needs its count of frames not shown")
    return {
        "reference": reference,
        "review_modes": {mode: modes[mode] for mode in REVIEW_MODES},
        "frames_not_shown": not_shown,
    }


def _residual_review_section(reference: str | None) -> dict | None:
    """Return the section that names the earlier run's attested QC pack whose
    clearings of residual findings the run applied."""
    if reference is None:
        return None
    if _string(reference) is None or not _REFERENCE.fullmatch(reference):
        raise _refuse("residual_review", "is not a QC pack's reference")
    return {"reference": reference}


def _pixel_regions_section(
    counts: PixelRegionCounts | None, policy: PolicyRecord
) -> dict | None:
    """Return the section that counts the regions that Clean Pixel Data
    blacked out, by what gave them, which only a policy that selects the
    option has."""
    selected = isinstance(policy, PolicyRecord) and CLEAN_PIXEL_DATA in policy.options
    if counts is None:
        if selected:
            raise _refuse("pixel_regions", "is missing under Clean Pixel Data")
        return None
    if not selected:
        raise _refuse("pixel_regions", "is given only under Clean Pixel Data")
    if not isinstance(counts, PixelRegionCounts):
        raise _refuse("pixel_regions", "is not counts of regions")
    section = {}
    for field in ("detected", "rule"):
        count = getattr(counts, field)
        if type(count) is not int:  # pylint: disable = unidiomatic-typecheck
            raise _refuse(f"pixel_regions {field}", "is not a whole number")
        if count < 0:
            raise _refuse(f"pixel_regions {field}", "is negative")
        section[field] = count
    return section


def _readiness_section(
    readiness: Readiness | None, policy: PolicyRecord
) -> dict | None:
    """Return the section that says whether a ``public-release`` run is ready.

    A ``public-release`` report given no readiness is not ready on any gate,
    as a run given no review is, so that it never reads as having none.
    """
    public = isinstance(policy, PolicyRecord) and policy.preset == PUBLIC_RELEASE
    if readiness is None:
        if not public:
            return None
        readiness = Readiness(
            review=None,
            assessment=None,
            statistical=StatisticalReason.NO_ASSESSMENT,
            pixel_and_face=ReviewReason.NO_REVIEW,
            attestation=ReviewReason.NO_REVIEW,
        )
    if not isinstance(readiness, Readiness):
        raise _refuse("readiness", "is not a Readiness")
    if not public:
        raise _refuse("readiness", "is given for a policy other than public-release")
    review, assessment = readiness.review, readiness.assessment
    if review is not None and (
        _string(review) is None or not _REFERENCE.fullmatch(review)
    ):
        raise _refuse("readiness review", "is not a QC pack's reference")
    if assessment is not None and (
        _string(assessment) is None or not _ASSESSMENT_REFERENCE.fullmatch(assessment)
    ):
        raise _refuse("readiness assessment", "is not a risk assessment's reference")
    gates = {
        "statistical": (readiness.statistical, tuple(StatisticalReason)),
        "pixel_and_face": (readiness.pixel_and_face, PIXEL_AND_FACE_REASONS),
        "attestation": (readiness.attestation, ATTESTATION_REASONS),
    }
    for name, (reason, reasons) in gates.items():
        if reason is not None and reason not in reasons:
            raise _refuse(f"readiness {name}", "is not a reason of its gate")
    # A run given no reviewed pack has neither review nor assessment, and
    # a gate fails for the lack of one exactly where it was not given.
    if assessment is not None and review is None:
        raise _refuse("readiness assessment", "is given without a review")
    if (assessment is None) != (
        readiness.statistical is StatisticalReason.NO_ASSESSMENT
    ):
        raise _refuse("readiness statistical", "is no-assessment exactly without one")
    for name in ("pixel_and_face", "attestation"):
        if (review is None) != (getattr(readiness, name) is ReviewReason.NO_REVIEW):
            raise _refuse(f"readiness {name}", "is no-review exactly without one")
    return {
        "ready": readiness.ready,
        "review": review,
        "assessment": assessment,
        **{
            name: None if reason is None else reason.value
            for name, (reason, _) in gates.items()
        },
    }


def _is_output_name(path: object) -> bool:
    """Whether ``path`` is one that ``output_names.instance_path`` gives."""
    if type(path) is not PurePosixPath:  # pylint: disable = unidiomatic-typecheck
        return False
    if len(path.parts) != 4 or not path.name.endswith(output_names.FILE_SUFFIX):
        return False
    patient, study, series, name = path.parts
    try:
        expected = output_names.instance_path(
            patient_id=patient,
            study_instance_uid=study,
            series_instance_uid=series,
            sop_instance_uid=name[: -len(output_names.FILE_SUFFIX)],
        )
    except output_names.OutputNameError:
        return False
    return expected == path


def _released_section(released: tuple[PurePosixPath, ...]) -> list:
    if not all(_is_output_name(path) for path in released):
        raise _refuse("released", "is not a tuple of output names")
    names = sorted(str(path) for path in released)
    if len(set(names)) != len(names):
        raise _refuse("released", "names an instance twice")
    return names


def _sequestered_section(instances: tuple[SequesteredInstance, ...]) -> list:
    if not all(isinstance(each, SequesteredInstance) for each in instances):
        raise _refuse("sequestered", "is not a tuple of sequestered instances")
    labels = {_string(instance.label) for instance in instances}
    if labels != set(_labels(len(instances))):
        raise _refuse("sequestered label", "are not the labels S-0001 to S-n")
    entries = []
    for instance in sorted(instances, key=lambda each: each.label):
        if not (isinstance(instance.reasons, tuple) and instance.reasons):
            raise _refuse("sequestered reasons", "are not a tuple of reasons")
        reasons: list[dict] = []
        for reason in instance.reasons:
            entry = _reason_entry(reason)
            if entry not in reasons:
                reasons.append(entry)
        entries.append({"label": instance.label, "reasons": reasons})
    return entries


_UNSEARCHED = frozenset(
    {*(o.value for o in Omission), *(r.value for r in UnsearchedReason)}
)


def _coverage_section(coverage: tuple[SearchCoverage, ...]) -> list:
    entries = []
    for each in coverage:
        if not isinstance(each, SearchCoverage):
            raise _refuse("search_coverage", "is not a tuple of coverage counts")
        if not (isinstance(each.count, int) and not isinstance(each.count, bool)):
            raise _refuse("search_coverage count", "is not a whole number")
        if each.count < 1:
            raise _refuse("search_coverage count", "is not positive")
        entries.append(
            {
                "attribute": _attribute("search_coverage attribute", each.attribute),
                "reason": _code("search_coverage reason", each.reason, _UNSEARCHED),
                "count": each.count,
            }
        )
    return sorted(entries, key=lambda entry: (entry["attribute"], entry["reason"]))


_EXEMPTIONS = frozenset(e.value for e in Exemption)


def _exempted_section(exempted: tuple[ExemptedFindings, ...]) -> list:
    entries = []
    for each in exempted:
        if not isinstance(each, ExemptedFindings):
            raise _refuse("exempted_findings", "is not a tuple of exempted counts")
        if not (isinstance(each.count, int) and not isinstance(each.count, bool)):
            raise _refuse("exempted_findings count", "is not a whole number")
        if each.count < 1:
            raise _refuse("exempted_findings count", "is not positive")
        entries.append(
            {
                "exemption": _code(
                    "exempted_findings exemption", each.exemption, _EXEMPTIONS
                ),
                "attribute": _attribute("exempted_findings attribute", each.attribute),
                "found_in": _attribute("exempted_findings found_in", each.found_in),
                "count": each.count,
            }
        )
    return sorted(
        entries,
        key=lambda entry: (entry["exemption"], entry["attribute"], entry["found_in"]),
    )


def _held_section(held: tuple[HeldForReview, ...]) -> list:
    entries = []
    for each in held:
        if not isinstance(each, HeldForReview):
            raise _refuse("held_for_review", "is not a tuple of held counts")
        if not (isinstance(each.count, int) and not isinstance(each.count, bool)):
            raise _refuse("held_for_review count", "is not a whole number")
        if each.count < 1:
            raise _refuse("held_for_review count", "is not positive")
        stage = _code("held_for_review stage", each.stage, _HOLDING)
        entries.append(
            {
                "stage": stage,
                "code": _code("held_for_review code", each.code, _HOLDING[stage]),
                "count": each.count,
            }
        )
    return sorted(entries, key=lambda entry: (entry["stage"], entry["code"]))


def _code_counts(
    field: str,
    counts: object,
    codes: type[RoiNameOutcome]
    | type[RoiNameReason]
    | type[DescriptorOutcome]
    | type[DescriptorHeld]
    | type[AnnotationOutcome]
    | type[AnnotationHeld]
    | type[IccRefusal]
    | tuple[type[FaceBlockProblem], type[SeriesProblem]],
) -> list[tuple[str, int]]:
    """Return the counts of one kind of code, or of any of several, sorted by
    code."""
    if not isinstance(counts, Mapping):
        raise _refuse(field, "is not counts by code")
    kinds = codes if isinstance(codes, tuple) else (codes,)
    entries = []
    for code, count in counts.items():
        if type(code) not in kinds:
            raise _refuse(field, "is not a code that the engine defines")
        if type(count) is not int:  # pylint: disable = unidiomatic-typecheck
            raise _refuse(f"{field} count", "is not a whole number")
        if count < 1:
            raise _refuse(f"{field} count", "is not positive")
        entries.append((code.value, count))
    return sorted(entries)


def _roi_names_section(counts: RoiNameCounts) -> dict:
    if not isinstance(counts, RoiNameCounts):
        raise _refuse("roi_names", "is not counts of ROI Names")
    return {
        "outcomes": [
            {"outcome": code, "count": count}
            for code, count in _code_counts(
                "roi_names outcome", counts.outcomes, RoiNameOutcome
            )
        ],
        "held": [
            {"reason": code, "count": count}
            for code, count in _code_counts(
                "roi_names reason", counts.held, RoiNameReason
            )
        ],
    }


def _descriptors_section(counts: DescriptorCounts) -> dict:
    if not isinstance(counts, DescriptorCounts):
        raise _refuse("descriptors", "is not counts of descriptor values")
    fell_back = counts.fell_back
    if type(fell_back) is not int:  # pylint: disable = unidiomatic-typecheck
        raise _refuse("descriptors fell_back", "is not a whole number")
    if fell_back < 0:
        raise _refuse("descriptors fell_back", "is negative")
    return {
        "outcomes": [
            {"outcome": code, "count": count}
            for code, count in _code_counts(
                "descriptors outcome", counts.outcomes, DescriptorOutcome
            )
        ],
        "held": [
            {"reason": code, "count": count}
            for code, count in _code_counts(
                "descriptors reason", counts.held, DescriptorHeld
            )
        ],
        "fell_back": fell_back,
    }


def _annotations_section(counts: AnnotationCounts) -> dict:
    if not isinstance(counts, AnnotationCounts):
        raise _refuse("annotations", "is not counts of annotations")
    return {
        "outcomes": [
            {"outcome": code, "count": count}
            for code, count in _code_counts(
                "annotations outcome", counts.outcomes, AnnotationOutcome
            )
        ],
        "held": [
            {"reason": code, "count": count}
            for code, count in _code_counts(
                "annotations reason", counts.held, AnnotationHeld
            )
        ],
    }


def _icc_profiles_section(counts: IccProfileCounts) -> dict:
    if not isinstance(counts, IccProfileCounts):
        raise _refuse("icc_profiles", "is not counts of ICC profiles")
    cleaned = counts.cleaned
    if type(cleaned) is not int:  # pylint: disable = unidiomatic-typecheck
        raise _refuse("icc_profiles cleaned", "is not a whole number")
    if cleaned < 0:
        raise _refuse("icc_profiles cleaned", "is negative")
    return {
        "cleaned": cleaned,
        "replaced": [
            {"reason": code, "count": count}
            for code, count in _code_counts(
                "icc_profiles reason", counts.replaced, IccRefusal
            )
        ],
    }


def _replaced_definitions_section(counts: tuple[ReplacedDefinitions, ...]) -> list:
    entries = []
    for each in counts:
        if not isinstance(each, ReplacedDefinitions):
            raise _refuse(
                "replaced_definitions", "is not a tuple of replaced definition counts"
            )
        if type(each.count) is not int:  # pylint: disable = unidiomatic-typecheck
            raise _refuse("replaced_definitions count", "is not a whole number")
        if each.count < 1:
            raise _refuse("replaced_definitions count", "is not positive")
        rule = (
            load_uid_roles().rules.get(each.attribute)
            if isinstance(each.attribute, str)
            else None
        )
        if rule is None or rule.role is not UIDRole.DEFINITION:
            raise _refuse(
                "replaced_definitions attribute", "is not a definition attribute"
            )
        entries.append({"attribute": each.attribute, "count": each.count})
    attributes = [entry["attribute"] for entry in entries]
    if len(set(attributes)) != len(attributes):
        raise _refuse("replaced_definitions attribute", "is counted more than once")
    return sorted(entries, key=lambda entry: entry["attribute"])


def _reference_findings_section(found: tuple[ReferenceFindings, ...]) -> list:
    entries = []
    for each in found:
        if not isinstance(each, ReferenceFindings):
            raise _refuse("reference_findings", "is not a tuple of finding counts")
        if type(each.count) is not int:  # pylint: disable = unidiomatic-typecheck
            raise _refuse("reference_findings count", "is not a whole number")
        if each.count < 1:
            raise _refuse("reference_findings count", "is not positive")
        kind = _code("reference_findings kind", each.kind, _REPORTED_CODES)
        entries.append({"kind": kind, "count": each.count})
    kinds = [entry["kind"] for entry in entries]
    if len(set(kinds)) != len(kinds):
        raise _refuse("reference_findings kind", "is counted more than once")
    return sorted(entries, key=lambda entry: entry["kind"])


def _pixel_risk_order(entry: dict) -> tuple:
    codes = tuple(entry.values())[:-1]
    return (PIXEL_RISK_DISPOSITIONS.index(codes[0]), *codes[1:])


def _pixel_risks_section(counts: tuple[PixelRiskCount, ...]) -> dict:
    instances, indicators = [], []
    for each in counts:
        if not isinstance(each, PixelRiskCount):
            raise _refuse("pixel_risks", "is not a tuple of pixel risk counts")
        if type(each.count) is not int:  # pylint: disable = unidiomatic-typecheck
            raise _refuse("pixel_risks count", "is not a whole number")
        if each.count < 1:
            raise _refuse("pixel_risks count", "is not positive")
        disposition = _code(
            "pixel_risks disposition", each.disposition, PIXEL_RISK_DISPOSITIONS
        )
        risk = _code("pixel_risks risk", each.risk, _RISKS)
        entry = {"disposition": disposition, "risk": risk}
        if each.indicator is None:
            instances.append({**entry, "count": each.count})
            continue
        indicator = _code("pixel_risks indicator", each.indicator, _INDICATORS)
        if Indicator(indicator).risk not in (None, Risk(risk)):
            raise _refuse("pixel_risks indicator", "does not bear on its risk")
        indicators.append({**entry, "indicator": indicator, "count": each.count})
    for field, entries in (("instances", instances), ("indicators", indicators)):
        # Each entry's codes, its fields but its count, in their order.
        keys = [tuple(entry.values())[:-1] for entry in entries]
        if len(set(keys)) != len(keys):
            raise _refuse(f"pixel_risks {field}", "counts an entry more than once")
        entries.sort(key=_pixel_risk_order)
    risks = {(entry["disposition"], entry["risk"]) for entry in instances}
    if any((entry["disposition"], entry["risk"]) not in risks for entry in indicators):
        raise _refuse("pixel_risks indicators", "count a risk without its instances")
    return {"instances": instances, "indicators": indicators}


def _gaps_section(gaps: tuple[SourceGapCount, ...]) -> list:
    entries = []
    for each in gaps:
        if not isinstance(each, SourceGapCount):
            raise _refuse("source_gaps", "is not a tuple of gap counts")
        if not (isinstance(each.count, int) and not isinstance(each.count, bool)):
            raise _refuse("source_gaps count", "is not a whole number")
        if each.count < 1:
            raise _refuse("source_gaps count", "is not positive")
        entries.append(
            {
                "attribute": _attribute("source_gaps attribute", each.attribute),
                "type": _code("source_gaps type", each.type, _REQUIRED_TYPES),
                "count": each.count,
            }
        )
    return sorted(entries, key=lambda entry: (entry["attribute"], entry["type"]))


_REQUIRED_TYPES = frozenset({"1", "2"})


def _checks_section(
    checks: tuple[StructuralCheck, ...], sequestered: tuple[SequesteredInstance, ...]
) -> list:
    if not isinstance(checks, tuple) or not all(
        isinstance(each, StructuralCheck) for each in checks
    ):
        raise _refuse("structural_checks", "is not a tuple of structural checks")
    names = [
        _code("structural_checks check", each.check, STRUCTURAL_CHECKS)
        for each in checks
    ]
    if tuple(names) != STRUCTURAL_CHECKS:
        raise _refuse("structural_checks", "does not give each check once, in order")
    listed = [sequestering_checks(instance.reasons) for instance in sequestered]
    entries = []
    for each in checks:
        for field in ("sequestered", "reported"):
            count = getattr(each, field)
            if type(count) is not int or count < 0:  # pylint: disable = unidiomatic-typecheck
                raise _refuse(f"structural_checks {field}", "is not a count from 0")
        # An identical copy has its own label, so the section can list more.
        if each.sequestered > sum(each.check in checks for checks in listed):
            raise _refuse(
                "structural_checks sequestered",
                "is more than the sequestered section lists",
            )
        entries.append(
            {
                "check": each.check,
                "sequestered": each.sequestered,
                "reported": each.reported,
            }
        )
    return entries


def _several_patients_section(studies: SeveralPatientStudies) -> dict:
    if not isinstance(studies, SeveralPatientStudies):
        raise _refuse(
            "studies_with_several_patients",
            "is not what the run did with studies with several patients",
        )
    if not isinstance(studies.handling, SeveralPatients):
        raise _refuse(
            "studies_with_several_patients handling",
            "is not a code that the engine defines",
        )
    count = studies.sequestered
    if type(count) is not int or count < 0:  # pylint: disable = unidiomatic-typecheck
        raise _refuse(
            "studies_with_several_patients sequestered", "is not a count from 0"
        )
    if count and studies.handling is SeveralPatients.STOP:
        raise _refuse(
            "studies_with_several_patients sequestered",
            "is given for a run that stops at such a study",
        )
    return {"handling": studies.handling.value, "sequestered": count}


def report_document(report: ReleaseReport) -> dict:
    """Return a release report as JSON values, after checking every field.

    The document is an object with the members ``format`` (:data:`FORMAT`),
    ``policy``, ``method``, ``runtime``, ``key``, ``qc_review``, ``face_review``,
    ``redaction_review``, ``residual_review``, ``pixel_regions``, ``readiness``, ``released``, ``sequestered``, ``held_for_review``, ``roi_names``,
    ``descriptors``, ``annotations``, ``icc_profiles``,
    ``replaced_definitions``, ``reference_findings``, ``pixel_risks``, ``search_coverage``,
    ``exempted_findings``, ``source_gaps``, ``structural_checks``, and
    ``studies_with_several_patients``, in that order, each section's
    fields in the order of its class, the digests of tables and files sorted
    by name, ``key`` with its ``scope``, ``"run"`` or ``"project"``, and
    ``key_id``, null for a run-scoped key, ``qc_review`` null where the run
    wrote no QC pack,
    ``face_review`` null or an object with the reference and the CT series'
    ``ct_series`` counts, ``defaced``, ``defaced_around_targets``,
    ``defaced_eyes_unconfirmed``, ``defaced_eyes_confirmed``, and
    ``not_defaced`` by code,
    ``redaction_review`` null or an object with the reference,
    ``review_modes``, and ``frames_not_shown``,
    ``residual_review`` null or an object with the reference,
    ``pixel_regions`` null without the Clean Pixel Data Option and
    otherwise an object with the ``detected`` and ``rule`` counts,
    ``readiness`` null or an object with ``ready``, the ``review`` and
    ``assessment`` references, each null without one, and the
    ``statistical``, ``pixel_and_face``, and ``attestation`` gates' reason
    codes, each null where its gate passed, the released
    output names sorted, the sequestered instances by label, each with its
    reasons once, in the order given, the held counts by stage and code, the
    ROI Names', the descriptors', and the annotations' ``outcomes`` and
    ``held`` counts each by code, the descriptors' ``fell_back`` count of elements, the ICC
    profiles' ``cleaned`` count and ``replaced`` counts by reason, the reference
    findings' counts by kind, the pixel risks' ``instances`` counts by
    disposition and risk and ``indicators`` counts by disposition, risk, and
    indicator, the coverage by attribute and reason, the exempted findings
    by exemption, attribute, and attribute found in, the source gaps by
    attribute and Type, each structural check once, in the order of
    :data:`STRUCTURAL_CHECKS`, and the run's ``handling`` of studies with
    several patients, ``"stop"`` or ``"sequester"``, with how many it
    ``sequestered``. A walker
    reason has its stage, code, attribute, action, and VR, which is null
    where it is not known; a release gate's reason has its stage and code,
    and its attribute where it names one; and a reason from any other stage
    has only its stage and code.

    Parameters
    ----------
    report : ReleaseReport

    Returns
    -------
    dict

    Raises
    ------
    ReleaseReportError
        If a field does not have the form of a digest, a version, a known
        edition, preset, or option, the method digest's format, a key's
        identifier, a file name
        or path within the engine's package, a QC pack's reference and an
        attestation outcome, a confirmation given only with an attestation,
        a pixel regions section given exactly under the Clean Pixel Data
        Option, a readiness section given only under ``public-release``, with a
        risk assessment's reference only with a QC pack's, each gate's own
        reason codes, and a gate failed for the lack of either exactly where
        it is not given,
        an output name that
        :func:`~pymedphys._dicom.deidentify.output_names.instance_path`
        gives, listed once, one of the labels ``S-0001`` to ``S-n`` for ``n``
        sequestered instances, a path of tags, a code that the engine
        defines for its stage, a positive count, the descriptors'
        ``fell_back`` count and the ICC profiles' ``cleaned`` count from 0, a structural check's count from 0, no
        more sequestered than ``sequestered`` lists, a count from 0 of the
        studies with several patients that the run sequestered, given only
        where its handling sequesters them, or true or false, or is not of
        its class. The message names the field, never its value.
    """
    return {
        "format": FORMAT,
        "policy": _policy_section(report.policy),
        "method": _method_section(report.method),
        "runtime": _runtime_section(report.runtime),
        "key": _key_section(report.project_key),
        "qc_review": _qc_review_section(report.qc_review),
        "face_review": _face_review_section(
            report.face_review,
            report.face_blocks,
            report.doses_in_face_block,
            report.released,
            report.undefaced_instances,
        ),
        "redaction_review": _redaction_review_section(
            report.redaction_review,
            report.redaction_frames_not_shown,
            report.redaction_review_modes,
        ),
        "residual_review": _residual_review_section(report.residual_review),
        "pixel_regions": _pixel_regions_section(report.pixel_regions, report.policy),
        "readiness": _readiness_section(report.readiness, report.policy),
        "released": _released_section(report.released),
        "sequestered": _sequestered_section(report.sequestered),
        "held_for_review": _held_section(report.held_for_review),
        "roi_names": _roi_names_section(report.roi_names),
        "descriptors": _descriptors_section(report.descriptors),
        "annotations": _annotations_section(report.annotations),
        "icc_profiles": _icc_profiles_section(report.icc_profiles),
        "replaced_definitions": _replaced_definitions_section(
            report.replaced_definitions
        ),
        "reference_findings": _reference_findings_section(report.reference_findings),
        "pixel_risks": _pixel_risks_section(report.pixel_risks),
        "search_coverage": _coverage_section(report.search_coverage),
        "exempted_findings": _exempted_section(report.exempted_findings),
        "source_gaps": _gaps_section(report.source_gaps),
        "structural_checks": _checks_section(
            report.structural_checks, report.sequestered
        ),
        "studies_with_several_patients": _several_patients_section(
            report.several_patients
        ),
    }


def to_json(report: ReleaseReport) -> str:
    """Return a release report as JSON text, after checking every field.

    The text is :func:`report_document` indented by two spaces, with
    characters outside ASCII written as themselves and a final newline, so
    the same report always gives the same text.

    Parameters
    ----------
    report : ReleaseReport

    Returns
    -------
    str

    Raises
    ------
    ReleaseReportError
        For any reason :func:`report_document` gives.
    """
    return json.dumps(report_document(report), indent=2, ensure_ascii=False) + "\n"
