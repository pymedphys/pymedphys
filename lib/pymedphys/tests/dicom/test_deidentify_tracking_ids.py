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

"""Tests for the keyed tokens that replace a required Tracking ID (D-064)."""

import copy
import io

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._dicom.deidentify import (
    conformance,
    conformance_markdown,
    keys,
    policy,
    run,
    values,
)
from pymedphys._dicom.deidentify.instance_transform import InstanceTransform
from pymedphys._dicom.deidentify.iods import load_iod_tables
from pymedphys._dicom.deidentify.references import InstanceRecord
from pymedphys._dicom.deidentify.tracking_ids import (
    TOKEN_PREFIX,
    TRACKING_ID,
    TRACKING_UID,
    tracking_token,
)
from pymedphys._dicom.deidentify.uids import replacement_uid

from . import _synthetic_head as head
from . import _synthetic_head_dicom as files
from . import _synthetic_references as synthetic
from . import _synthetic_specialised_reports as specialised
from . import _synthetic_structured_reports as reports

KEY = keys.DeidKey(bytes(range(32)))
OTHER_KEY = keys.DeidKey(bytes(range(1, 33)))
STRUCTURE_SET_ROI_SEQUENCE = "(3006,0020)"
SENTINEL = "SENTINEL"
# Two findings, each with its label and Tracking UID.
FINDINGS = (
    (f"{SENTINEL} lesion A", "1.2.826.0.1.3680043.10.190.71"),
    (f"{SENTINEL} lesion B", "1.2.826.0.1.3680043.10.190.72"),
)
# Three findings whose labels differ only in a leading space or in case,
# each with its own Tracking UID.
NEAR_FINDINGS = (
    (f"{SENTINEL} nodule", "1.2.826.0.1.3680043.10.190.73"),
    (f" {SENTINEL} nodule", "1.2.826.0.1.3680043.10.190.74"),
    (f"{SENTINEL} NODULE", "1.2.826.0.1.3680043.10.190.75"),
)


def test_a_token_is_a_valid_ut_value_that_names_nothing_of_the_label():
    token = tracking_token(f"{SENTINEL} lesion A", KEY)

    assert token is not None
    assert token.startswith("TRACK-")
    assert len(token) == 38
    assert values.value_problem("UT", token) is None
    assert SENTINEL.casefold() not in token.casefold()


def test_trailing_padding_does_not_change_a_token():
    # SPACE is UT's padding (PS3.5 Table 6.2-1); a trailing NUL is a
    # reader's tolerance, which pydicom removes when it reads a value.
    first = tracking_token("Lesion 1", KEY)

    for same in ("Lesion 1  ", "Lesion 1\x00", "Lesion 1 \x00"):
        assert first == tracking_token(same, KEY), repr(same)


@pytest.mark.parametrize("other", ["LESION 1", "lesion 1", "LeSiOn 1"])
def test_a_label_in_another_case_gives_a_token_that_differs_only_in_case(other):
    # UT makes case significant, and PS3.16 TID 4108 compares tracking
    # identifiers ignoring it.
    first = tracking_token("Lesion 1", KEY)
    token = tracking_token(other, KEY)

    assert token is not None and first is not None
    assert token != first
    assert token.casefold() == first.casefold()


@pytest.mark.parametrize(
    "other, key",
    [
        # UT makes leading spaces significant, as it does those within.
        (" Lesion 1", KEY),
        ("Lesion  1", KEY),
        ("Lesion 2", KEY),
        ("Lesion 1", OTHER_KEY),
    ],
    ids=["leading-space", "inner-space", "label", "key"],
)
def test_other_labels_and_keys_give_tokens_that_differ_ignoring_case(other, key):
    first = tracking_token("Lesion 1", KEY)
    token = tracking_token(other, key)

    assert token is not None and first is not None
    assert token.casefold() != first.casefold()


def test_every_case_of_a_label_gives_a_token_of_its_own():
    # Each of the 64 ways to write "lesion" in upper and lower case.
    labels = {
        "".join(
            letter.upper() if mask >> position & 1 else letter
            for position, letter in enumerate("lesion")
        )
        for mask in range(64)
    }
    tokens = {tracking_token(label, KEY) for label in labels}

    assert len(labels) == len(tokens) == 64
    assert len({str(token).casefold() for token in tokens}) == 1


@pytest.mark.parametrize("label", ["", "   ", " \x00"])
def test_a_label_that_is_empty_gives_no_token(label):
    assert tracking_token(label, KEY) is None


def test_the_structure_set_and_segments_require_tracking_id_with_its_uid():
    # From 2026e, Structure Set ROI Sequence carries both, Type 1C, as the
    # Segment Description Macro does.
    tables = load_iod_tables().iods
    for name, enclosing in (
        ("RT Structure Set", (STRUCTURE_SET_ROI_SEQUENCE,)),
        ("Segmentation", ("(0062,0002)",)),
    ):
        types = {
            definition.tag: definition.type
            for definition in tables[name].definitions
            if definition.path == enclosing
        }
        assert types[TRACKING_ID] == "1C", name
        assert types[TRACKING_UID] == "1C", name


def _structure_set(sop_instance, findings):
    """Return an RT Structure Set with one ROI for each finding."""
    dataset = synthetic.structure_set()
    dataset.SOPInstanceUID = sop_instance
    rois = []
    for number, (label, uid) in enumerate(findings, start=1):
        roi = synthetic.item(ROINumber=number, ROIName=f"ROI {number}")
        roi.add_new(0x00620020, "UT", label)
        roi.add_new(0x00620021, "UI", uid)
        rois.append(roi)
    dataset.StructureSetROISequence = rois
    return dataset


def _written(dataset, composed=None):
    data = synthetic.written(dataset)
    transform = InstanceTransform(
        composed or policy.compose_policy("basic"), KEY, unvalidated_policy=True
    )
    result = transform(data, InstanceRecord.from_file(data))
    assert isinstance(result, run.Transformed), result
    assert SENTINEL.encode() not in result.data.upper()
    return synthetic.read(result.data)


def _tracked(written):
    return [
        (str(roi[0x00620020].value), str(roi[0x00620021].value))
        for roi in written.StructureSetROISequence
    ]


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.deid_requirement("PS3.15-E.1.1-01")
def test_each_tracked_finding_keeps_a_label_of_its_own_through_the_writer():
    # Findings whose labels differ only in a leading space or in case, in
    # one structure set, and in one structure set each of one study, as
    # where each finding is contoured separately.
    together = _tracked(
        _written(_structure_set("1.2.826.0.1.3680043.10.190.84", NEAR_FINDINGS))
    )
    apart = [
        found
        for i, finding in enumerate(NEAR_FINDINGS)
        for found in _tracked(
            _written(_structure_set(f"1.2.826.0.1.3680043.10.190.{85 + i}", [finding]))
        )
    ]
    # A later structure set that observes the first finding again, giving
    # its label in another case.
    label, uid = NEAR_FINDINGS[0]
    (repeated,) = _tracked(
        _written(
            _structure_set("1.2.826.0.1.3680043.10.190.88", [(label.swapcase(), uid)])
        )
    )

    tokens = [token for token, _ in together]
    replaced = [uid for _, uid in together]
    assert tokens == [tracking_token(label, KEY) for label, _ in NEAR_FINDINGS]
    assert len(set(tokens)) == len(NEAR_FINDINGS)
    # Only labels that differ only in case give tokens that do.
    assert [token.casefold() == tokens[0].casefold() for token in tokens] == [
        True,
        False,
        True,
    ]
    assert len(set(replaced)) == len(NEAR_FINDINGS)
    assert not set(replaced) & {uid for _, uid in NEAR_FINDINGS}
    assert apart == together
    # The repeated observation has the token of its label, equal ignoring
    # case to the first's, and the same Tracking UID.
    assert repeated == (tracking_token(label.swapcase(), KEY), replaced[0])
    assert repeated[0].casefold() == tokens[0].casefold()


# A TEXT item whose concept no table lists, beside each Tracking Identifier,
# with the same text, which takes Text Value's own rule.
UNLISTED_NOTE = reports.Code("NOTE", "99SYNTH", "Synthetic note")
REFERENCED_SEGMENT = reports.Code("121191", "DCM", "Referenced Segment")
SOURCE_SERIES = "Source series for segmentation"
SEGMENTATION = "1.2.826.0.1.3680043.10.190.89"


def _measurement_report(findings, segmentation=None):
    """Return a measurement report with one volumetric group for each finding.

    Each group has the finding's Tracking Identifier (112039, DCM), TID 1411
    row 2, its Tracking Unique Identifier (112040, DCM), row 3, where its
    UID is not None, and an unlisted TEXT item with the same text as the
    identifier. With a Segmentation, ``segmentation``, the region of the
    group of each finding is the segment of that position in it, from 1,
    its Referenced Segment, row 7, in place of its Volume Surface, row 10;
    its Source series for segmentation, row 12, is the series from which
    ``segmentation`` was derived; and the report's Current Requested
    Procedure Evidence Sequence lists ``segmentation`` beside the image of
    its Image Library.
    """
    dataset = reports.measurement_report(("TID 1411 row 2", "TID 1411 row 3"))
    measurements = dataset.ContentSequence[-1]
    (template,) = measurements.ContentSequence
    groups = []
    for position, (label, uid) in enumerate(findings):
        group = copy.deepcopy(template)
        kept = []
        for content_item in group.ContentSequence:
            meaning = content_item.ConceptNameCodeSequence[0].CodeMeaning
            if meaning == "Tracking Identifier":
                content_item.TextValue = label
            elif meaning == "Tracking Unique Identifier":
                if uid is None:
                    continue
                content_item.UID = uid
            elif segmentation is not None and meaning == "Volume Surface":
                content_item = _referenced_segment(segmentation, position + 1)
            elif segmentation is not None and meaning == SOURCE_SERIES:
                (source,) = segmentation.ReferencedSeriesSequence
                content_item.UID = source.SeriesInstanceUID
            kept.append(content_item)
        kept.append(reports.item("CONTAINS", "TEXT", UNLISTED_NOTE, text=label))
        group.ContentSequence = kept
        groups.append(group)
    measurements.ContentSequence = groups
    if segmentation is not None:
        dataset.CurrentRequestedProcedureEvidenceSequence.append(
            _evidence(segmentation)
        )
    return dataset


def _referenced_segment(segmentation, number):
    """Return TID 1411 row 7: the segment ``number`` of ``segmentation``."""
    content_item = reports.item(
        "CONTAINS",
        "IMAGE",
        REFERENCED_SEGMENT,
        sop_class=segmentation.SOPClassUID,
        sop_instance=segmentation.SOPInstanceUID,
    )
    content_item.ReferencedSOPSequence[0].ReferencedSegmentNumber = number
    return content_item


def _evidence(instance):
    """Return an evidence item, of PS3.3 C.17.2.3, for ``instance`` alone."""
    referenced = pydicom.Dataset()
    referenced.ReferencedSOPClassUID = instance.SOPClassUID
    referenced.ReferencedSOPInstanceUID = instance.SOPInstanceUID
    in_series = pydicom.Dataset()
    in_series.SeriesInstanceUID = instance.SeriesInstanceUID
    in_series.ReferencedSOPSequence = pydicom.Sequence([referenced])
    in_study = pydicom.Dataset()
    in_study.StudyInstanceUID = instance.StudyInstanceUID
    in_study.ReferencedSeriesSequence = pydicom.Sequence([in_series])
    return in_study


def _evidenced(report):
    """Return the study, series, class, and instance UIDs of ``report``'s evidence."""
    return {
        (
            str(study.StudyInstanceUID),
            str(series.SeriesInstanceUID),
            str(instance.ReferencedSOPClassUID),
            str(instance.ReferencedSOPInstanceUID),
        )
        for study in report.CurrentRequestedProcedureEvidenceSequence
        for series in study.ReferencedSeriesSequence
        for instance in series.ReferencedSOPSequence
    }


def _report_tracked(written):
    """Return each group's tracking label and UID, or None, and its unlisted note."""
    found = []
    for group in written.ContentSequence[-1].ContentSequence:
        by_meaning = {
            content_item.ConceptNameCodeSequence[0].CodeMeaning: content_item.get(
                "TextValue", content_item.get("UID")
            )
            for content_item in group.ContentSequence
            if "ConceptNameCodeSequence" in content_item
        }
        uid = by_meaning.get("Tracking Unique Identifier")
        found.append(
            (
                str(by_meaning["Tracking Identifier"]),
                None if uid is None else str(uid),
                str(by_meaning[UNLISTED_NOTE.meaning]),
            )
        )
    return found


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.deid_requirement("PS3.15-E.1.1-01", "PS3.15-E.3.4-01")
@pytest.mark.parametrize(
    "options, retained",
    [
        ((policy.CLEAN_STRUCTURED_CONTENT,), False),
        ((policy.CLEAN_STRUCTURED_CONTENT, policy.UIDS), True),
    ],
    ids=["option", "retain-uids"],
)
def test_a_report_names_each_tracked_finding_as_its_structure_set_does(
    options, retained
):
    composed = policy.compose_custom_policy(options)
    structure_set = _tracked(
        _written(_structure_set("1.2.826.0.1.3680043.10.190.83", FINDINGS), composed)
    )
    # A report that measures each finding, giving its label in upper case,
    # then one that measures the second again, as the structure set gives it.
    first = _report_tracked(
        _written(
            _measurement_report([(label.upper(), uid) for label, uid in FINDINGS]),
            composed,
        )
    )
    second = _report_tracked(_written(_measurement_report([FINDINGS[1]]), composed))

    tokens = [token for token, _ in structure_set]
    assert tokens == [tracking_token(label, KEY) for label, _ in FINDINGS]
    assert len({token.casefold() for token in tokens}) == len(FINDINGS)
    # Under Retain UIDs, each Tracking UID, and each Tracking Unique
    # Identifier, keeps its source value, while each label takes its token.
    tracking_uids = {uid for _, uid in structure_set}
    assert (tracking_uids == {uid for _, uid in FINDINGS}) is retained
    assert len(tracking_uids) == len(FINDINGS)
    # A label in upper case gives a token equal to the structure set's when
    # case is ignored, as TID 4108 compares them.
    assert [label for label, _, _ in first] == [
        tracking_token(label.upper(), KEY) for label, _ in FINDINGS
    ]
    assert [(label.casefold(), uid) for label, uid, _ in first] == [
        (token.casefold(), uid) for token, uid in structure_set
    ]
    assert [(label, uid) for label, uid, _ in second] == [structure_set[1]]
    # Unrelated text keeps its own rule, even where it equals a label.
    notes = {note for _, _, note in (*first, *second)}
    assert len(notes) == 1
    assert not notes.pop().startswith(TOKEN_PREFIX)


def _segmentation(findings):
    """Return a Segmentation, :data:`SEGMENTATION`, with a segment for each finding."""
    scan = head.axial(spacing=10.0, thickness=10.0, extent=((-20, 20),) * 3)
    masks = []
    for number in range(len(findings)):
        mask = np.zeros((len(scan.positions), *scan.shape), bool)
        mask[number, 2, 2] = True
        masks.append(mask)
    dataset = pydicom.dcmread(
        io.BytesIO(files.segmentation(scan, masks, instance=SEGMENTATION))
    )
    for segment, (label, uid) in zip(dataset.SegmentSequence, findings):
        segment.add_new(0x00620020, "UT", label)
        segment.add_new(0x00620021, "UI", uid)
    return dataset


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.deid_requirement("PS3.15-E.1.1-01", "PS3.15-E.3.4-01")
def test_a_measurement_names_its_segment_as_the_segment_does():
    # TID 1411 rows 2 and 3 give a measurement's Tracking Identifier and
    # Tracking Unique Identifier, each optional, and require them to match
    # the Tracking ID and Tracking UID of the segment that row 7 references,
    # compared exactly, as UT compares them.
    composed = policy.compose_custom_policy((policy.CLEAN_STRUCTURED_CONTENT,))
    # Two segments whose labels differ only in case.
    findings = (NEAR_FINDINGS[0], NEAR_FINDINGS[2])
    source = _segmentation(findings)
    segmentation = _written(source, composed)
    # One measurement gives the first segment's label alone, and another the
    # second segment's label with its UID. The report lists the Segmentation
    # in its evidence, and names its source series in each measurement.
    (first_label, _), second = findings
    report = _written(
        _measurement_report([(first_label, None), second], source),
        composed,
    )

    segments = [
        (str(segment[0x00620020].value), str(segment[0x00620021].value))
        for segment in segmentation.SegmentSequence
    ]
    assert [token for token, _ in segments] == [
        tracking_token(label, KEY) for label, _ in findings
    ]
    (alone, alone_uid, _), (with_uid, written_uid, _) = _report_tracked(report)
    # Each measurement's token equals its own segment's exactly, and the
    # other's only when case is ignored, as their source labels do.
    assert (alone, alone_uid) == (segments[0][0], None)
    assert (with_uid, written_uid) == segments[1]
    assert alone != with_uid
    assert alone.casefold() == with_uid.casefold()
    # Each references its segment of the written Segmentation, which the
    # report's evidence lists, and the series from which the Segmentation
    # was derived, under that series' replaced UID.
    (derived_from,) = source.ReferencedSeriesSequence
    for number, group in enumerate(report.ContentSequence[-1].ContentSequence, 1):
        (referenced,) = [
            content_item.ReferencedSOPSequence[0]
            for content_item in group.ContentSequence
            if content_item.ValueType == "IMAGE"
        ]
        assert referenced.ReferencedSOPInstanceUID == segmentation.SOPInstanceUID
        assert referenced.ReferencedSegmentNumber == number
        (source_series,) = [
            content_item.UID
            for content_item in group.ContentSequence
            if "ConceptNameCodeSequence" in content_item
            and content_item.ConceptNameCodeSequence[0].CodeMeaning == SOURCE_SERIES
        ]
        assert source_series == replacement_uid(KEY, derived_from.SeriesInstanceUID)
    assert (
        str(segmentation.StudyInstanceUID),
        str(segmentation.SeriesInstanceUID),
        str(segmentation.SOPClassUID),
        str(segmentation.SOPInstanceUID),
    ) in _evidenced(report)


def _chest_cad_report(sop_instance, label, uid=None):
    """Return a Chest CAD SR whose one finding is tracked by ``label``.

    Its Tracking Identifier is TID 4108 row 1, with row 2's Tracking Unique
    Identifier only where ``uid`` is given, as the template allows.
    """
    rows = specialised.with_holders("TID 4108 row 1")
    if uid is not None:
        rows += specialised.with_holders("TID 4108 row 2")
    dataset = specialised.chest_cad_report(rows)
    dataset.SOPInstanceUID = sop_instance
    (tracking,) = _tracking_items(dataset, "112039")
    tracking.TextValue = label
    if uid is not None:
        (unique,) = _tracking_items(dataset, "112040")
        unique.UID = uid
    return dataset


def _tracking_items(dataset, code_value):
    """Return each content item of a report's tree with the concept ``code_value``."""
    found = []
    for content_item in dataset.get("ContentSequence", []):
        concept = content_item.get("ConceptNameCodeSequence")
        if concept and concept[0].CodeValue == code_value:
            found.append(content_item)
        found.extend(_tracking_items(content_item, code_value))
    return found


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.deid_requirement("PS3.15-E.3.4-01")
def test_chest_cad_reports_of_one_finding_give_it_tokens_equal_ignoring_case():
    composed = policy.compose_custom_policy((policy.CLEAN_STRUCTURED_CONTENT,))
    # Two reports that observe one finding, the first with its Tracking
    # Unique Identifier and the second by its label alone, in another case,
    # as TID 4108 allows, and with UT's trailing padding, and a third of
    # another.
    observed = (
        (f"{SENTINEL} NODULE 1", "1.2.826.0.1.3680043.10.190.76"),
        (f"{SENTINEL.lower()} Nodule 1  ", None),
        (f"{SENTINEL} NODULE 2", None),
    )

    tokens = []
    for i, (label, uid) in enumerate(observed):
        written = _written(
            _chest_cad_report(f"1.2.826.0.1.3680043.10.190.{93 + i}", label, uid),
            composed,
        )
        (tracking,) = _tracking_items(written, "112039")
        assert len(_tracking_items(written, "112040")) == (uid is not None)
        tokens.append(str(tracking.TextValue))

    assert tokens == [tracking_token(label, KEY) for label, _ in observed]
    assert tokens[0].casefold() == tokens[1].casefold()
    assert tokens[2].casefold() != tokens[0].casefold()


def _values_written(options):
    """Return the Values written section of a custom policy's statement."""
    lines = conformance_markdown.render_markdown(
        conformance.conformance_statement(
            policy.compose_custom_policy(options), vocabulary=None
        )
    ).splitlines()
    start = lines.index("## Values written") + 1
    end = next(i for i in range(start, len(lines)) if lines[i].startswith("## "))
    return " ".join(lines[start:end])


@pytest.mark.deid_requirement("PS3.15-E.1.3-01")
@pytest.mark.parametrize(
    "options, described",
    [((policy.CLEAN_STRUCTURED_CONTENT,), True), ((), False)],
    ids=["option", "no-option"],
)
def test_the_statement_says_how_to_compare_tokens(options, described):
    section = _values_written(options)

    # Under every option, the statement describes the token, how its tokens
    # compare, and where a token is unique.
    assert "Tracking ID (0062,0020) writes, for each value, `TRACK-`" in section
    assert (
        "values that are equal only when case is ignored give tokens that are "
        "equal only when case is ignored"
    ) in section
    assert (
        "Compare tokens as the source's labels are compared: exactly, or "
        "ignoring case only where TID 4108 gives them"
    ) in section
    assert "match findings by their tokens only within the domain" in section
    # Only where a report's tree is kept does it describe the token that a
    # Tracking Identifier takes.
    assert ("of a Tracking Identifier (112039, DCM)" in section) is described
