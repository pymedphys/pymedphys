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

from pymedphys._imports import pytest

from pymedphys._dicom.deidentify import (
    conformance,
    conformance_markdown,
    keys,
    policy,
    run,
    values,
)
from pymedphys._dicom.deidentify.file_layout import ElementPath
from pymedphys._dicom.deidentify.instance_transform import InstanceTransform
from pymedphys._dicom.deidentify.iods import load_iod_tables
from pymedphys._dicom.deidentify.references import InstanceRecord
from pymedphys._dicom.deidentify.tracking_ids import (
    TOKEN_PREFIX,
    TRACKING_ID,
    TRACKING_UID,
    ambiguous_label,
    tracking_token,
)
from pymedphys._dicom.deidentify.walker import SequesterReason, Sequestration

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
# which one token would merge.
NEAR_FINDINGS = (
    (f"{SENTINEL} nodule", "1.2.826.0.1.3680043.10.190.73"),
    (f" {SENTINEL} nodule", "1.2.826.0.1.3680043.10.190.74"),
    (f"{SENTINEL} NODULE", "1.2.826.0.1.3680043.10.190.75"),
)


def test_a_token_is_a_valid_ut_value_that_names_nothing_of_the_label():
    token = tracking_token(f"{SENTINEL} lesion A", KEY)

    assert token is not None
    assert token.startswith("TRACK-")
    assert len(token) == 22
    assert values.value_problem("UT", token) is None
    assert SENTINEL not in token


def test_case_and_outer_spaces_do_not_change_a_token():
    # PS3.16 TID 4108 compares tracking identifiers ignoring case, and
    # forbids leading and trailing spaces; a trailing NUL is a reader's
    # tolerance, which pydicom removes when it reads a value.
    first = tracking_token("Lesion 1", KEY)

    for same in ("LESION 1", "lesion 1", " Lesion 1", "Lesion 1  ", "Lesion 1\x00"):
        assert first == tracking_token(same, KEY), same
    # Spaces within the label are part of it.
    assert first != tracking_token("Lesion  1", KEY)


def test_different_labels_and_keys_give_different_tokens():
    first = tracking_token("Lesion 1", KEY)

    assert first != tracking_token("Lesion 2", KEY)
    assert first != tracking_token("Lesion 1", OTHER_KEY)


@pytest.mark.parametrize("label", ["", "   ", " \x00"])
def test_a_label_that_is_empty_gives_no_token(label):
    assert tracking_token(label, KEY) is None


@pytest.mark.parametrize(
    "tracked, ambiguous",
    [
        # Labels that differ only in case or outer spaces, with their own
        # tracking UIDs: one token would merge two findings.
        ((("a", "Nodule", "1.2.3"), ("b", "NODULE", "1.2.4")), "b"),
        ((("a", "Nodule", "1.2.3"), ("b", " Nodule", "1.2.4")), "b"),
        (
            (
                ("a", "Lesion", "1.2.2"),
                ("b", "Nodule", "1.2.3"),
                ("c", "nodule", "1.2.4"),
            ),
            "c",
        ),
        # One finding, by its tracking UID, or without one to tell them apart.
        ((("a", "Nodule", "1.2.3"), ("b", "NODULE", "1.2.3")), None),
        ((("a", "Nodule", "1.2.3"), ("b", "NODULE", None)), None),
        ((("a", "Nodule", None), ("b", "NODULE", None)), None),
        # Trailing padding is not part of a label, and the source's own clash
        # of identical labels is kept rather than made.
        ((("a", "Nodule", "1.2.3"), ("b", "Nodule ", "1.2.4")), None),
        # Different labels, and a label that cannot be read.
        ((("a", "Nodule 1", "1.2.3"), ("b", "NODULE 2", "1.2.4")), None),
        ((("a", "Nodule", "1.2.3"), ("b", None, "1.2.4")), None),
    ],
)
def test_only_findings_that_one_token_would_merge_are_ambiguous(tracked, ambiguous):
    assert ambiguous_label(tracked) == ambiguous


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


def _transformed(dataset, composed=None):
    data = synthetic.written(dataset)
    transform = InstanceTransform(
        composed or policy.compose_policy("basic"), KEY, unvalidated_policy=True
    )
    return transform(data, InstanceRecord.from_file(data))


def _written(dataset, composed=None):
    result = _transformed(dataset, composed)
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
    first = _tracked(
        _written(_structure_set("1.2.826.0.1.3680043.10.190.81", FINDINGS))
    )
    # A later structure set that observes the second finding again, giving
    # its label in another case.
    label, uid = FINDINGS[1]
    second = _tracked(
        _written(
            _structure_set("1.2.826.0.1.3680043.10.190.82", [(label.upper(), uid)])
        )
    )

    tokens = [token for token, _ in first]
    replaced = [uid for _, uid in first]
    assert tokens == [tracking_token(label, KEY) for label, _ in FINDINGS]
    assert len(set(tokens)) == len(FINDINGS)
    assert len(set(replaced)) == len(FINDINGS)
    assert not set(replaced) & {uid for _, uid in FINDINGS}
    # The repeated observation has the same label and Tracking UID.
    assert second == [first[1]]


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.deid_requirement("PS3.15-E.1.1-01")
@pytest.mark.parametrize(
    "findings, ambiguous",
    [
        (NEAR_FINDINGS[:2], 1),
        (NEAR_FINDINGS[::2], 1),
        (NEAR_FINDINGS, 1),
        # Two observations of one finding, by its Tracking UID.
        (((NEAR_FINDINGS[0][0], NEAR_FINDINGS[0][1]),) * 2, None),
    ],
    ids=["leading-space", "case", "three", "same-uid"],
)
def test_findings_that_one_token_would_merge_sequester_the_structure_set(
    findings, ambiguous
):
    dataset = _structure_set("1.2.826.0.1.3680043.10.190.84", findings)
    if ambiguous is None:
        (first, second) = _tracked(_written(dataset))
        assert first == second
        return

    result = _transformed(dataset)

    assert isinstance(result, run.Sequestered), result
    assert result.reasons == (
        Sequestration(
            ElementPath(((STRUCTURE_SET_ROI_SEQUENCE, ambiguous),), TRACKING_ID),
            "D",
            "UT",
            SequesterReason.AMBIGUOUS_TRACKING_LABEL,
        ),
    )
    assert SENTINEL not in str(result.reasons[0])


# A TEXT item whose concept no table lists, beside each Tracking Identifier,
# with the same text, which takes Text Value's own rule.
UNLISTED_NOTE = reports.Code("NOTE", "99SYNTH", "Synthetic note")


def _measurement_report(findings):
    """Return a measurement report with one volumetric group for each finding.

    Each group has the finding's Tracking Identifier (112039, DCM) and
    Tracking Unique Identifier (112040, DCM), TID 1411 rows 2 and 3, and an
    unlisted TEXT item with the same text as the identifier.
    """
    dataset = reports.measurement_report(("TID 1411 row 2", "TID 1411 row 3"))
    measurements = dataset.ContentSequence[-1]
    (template,) = measurements.ContentSequence
    groups = []
    for label, uid in findings:
        group = copy.deepcopy(template)
        for content_item in group.ContentSequence:
            meaning = content_item.ConceptNameCodeSequence[0].CodeMeaning
            if meaning == "Tracking Identifier":
                content_item.TextValue = label
            elif meaning == "Tracking Unique Identifier":
                content_item.UID = uid
        group.ContentSequence.append(
            reports.item("CONTAINS", "TEXT", UNLISTED_NOTE, text=label)
        )
        groups.append(group)
    measurements.ContentSequence = groups
    return dataset


def _report_tracked(written):
    """Return each group's tracking label and UID, and its unlisted note."""
    found = []
    for group in written.ContentSequence[-1].ContentSequence:
        by_meaning = {
            content_item.ConceptNameCodeSequence[0].CodeMeaning: content_item.get(
                "TextValue", content_item.get("UID")
            )
            for content_item in group.ContentSequence
            if "ConceptNameCodeSequence" in content_item
        }
        found.append(
            (
                str(by_meaning["Tracking Identifier"]),
                str(by_meaning["Tracking Unique Identifier"]),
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
    # then one that measures the second again.
    first = _report_tracked(
        _written(
            _measurement_report([(label.upper(), uid) for label, uid in FINDINGS]),
            composed,
        )
    )
    second = _report_tracked(_written(_measurement_report([FINDINGS[1]]), composed))

    tokens = [token for token, _ in structure_set]
    assert tokens == [tracking_token(label, KEY) for label, _ in FINDINGS]
    assert len(set(tokens)) == len(FINDINGS)
    # Under Retain UIDs, each Tracking UID, and each Tracking Unique
    # Identifier, keeps its source value, while each label takes its token.
    tracking_uids = {uid for _, uid in structure_set}
    assert (tracking_uids == {uid for _, uid in FINDINGS}) is retained
    assert len(tracking_uids) == len(FINDINGS)
    assert [(label, uid) for label, uid, _ in first] == structure_set
    assert [(label, uid) for label, uid, _ in second] == [structure_set[1]]
    # Unrelated text keeps its own rule, even where it equals a label.
    notes = {note for _, _, note in (*first, *second)}
    assert len(notes) == 1
    assert not notes.pop().startswith(TOKEN_PREFIX)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.deid_requirement("PS3.15-E.3.4-01")
def test_findings_that_one_token_would_merge_sequester_the_report():
    composed = policy.compose_custom_policy((policy.CLEAN_STRUCTURED_CONTENT,))

    result = _transformed(_measurement_report(NEAR_FINDINGS[::2]), composed)

    assert isinstance(result, run.Sequestered), result
    ((sequestration),) = result.reasons
    assert sequestration.reason is SequesterReason.AMBIGUOUS_TRACKING_LABEL
    assert sequestration.path.tag == "(0040,A160)"
    # The second group's Tracking Identifier.
    assert sequestration.path.items[-2:] == (
        ("(0040,A730)", 1),
        ("(0040,A730)", 0),
    )


def _chest_cad_report(label):
    """Return a Chest CAD SR whose one finding is tracked by ``label`` alone.

    Its Tracking Identifier is TID 4108 row 1, without row 2's Tracking
    Unique Identifier, as the template allows.
    """
    dataset = specialised.chest_cad_report(specialised.with_holders("TID 4108 row 1"))
    (tracking,) = _tracking_identifiers(dataset)
    tracking.TextValue = label
    return dataset


def _tracking_identifiers(dataset):
    """Return each Tracking Identifier content item of a report's tree."""
    found = []
    for content_item in dataset.get("ContentSequence", []):
        concept = content_item.get("ConceptNameCodeSequence")
        if concept and concept[0].CodeValue == "112039":
            found.append(content_item)
        found.extend(_tracking_identifiers(content_item))
    return found


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.deid_requirement("PS3.15-E.3.4-01")
def test_chest_cad_reports_that_track_a_finding_by_text_alone_share_its_token():
    composed = policy.compose_custom_policy((policy.CLEAN_STRUCTURED_CONTENT,))
    # One finding observed three times, its label once in another case and
    # with trailing spaces, as TID 4108 allows, and another finding.
    labels = (
        f"{SENTINEL} NODULE 1",
        f"{SENTINEL.lower()} Nodule 1  ",
        f"{SENTINEL} NODULE 1",
        f"{SENTINEL} NODULE 2",
    )

    tokens = []
    for label in labels:
        (tracking,) = _tracking_identifiers(
            _written(_chest_cad_report(label), composed)
        )
        assert "UID" not in tracking
        tokens.append(str(tracking.TextValue))

    assert tokens[0] == tokens[1] == tokens[2] == tracking_token(labels[0], KEY)
    assert tokens[3] != tokens[0]
    assert tokens[3] == tracking_token(labels[3], KEY)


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
def test_the_statement_scopes_a_tokens_uniqueness_to_its_domain(options, described):
    section = _values_written(options)

    # Under every option, the statement describes the token, how it folds
    # the label, when it sequesters, and tells recipients where it is unique.
    assert "Tracking ID (0062,0020) writes, for each value, `TRACK-`" in section
    assert "without leading or trailing spaces and with its case folded" in section
    assert (
        "two tracked findings with different tracking UIDs have labels that "
        "differ only in case or in outer spaces is sequestered"
    ) in section
    assert "Separate domains that reuse a label" in section
    assert "match findings by their tokens only within the domain" in section
    assert "different findings have different tokens" not in section
    # Only where a report's tree is kept does it describe the token that a
    # Tracking Identifier takes.
    assert ("of a Tracking Identifier (112039, DCM)" in section) is described
