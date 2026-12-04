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

from pymedphys._dicom.deidentify import keys, policy, run, values
from pymedphys._dicom.deidentify.instance_transform import InstanceTransform
from pymedphys._dicom.deidentify.iods import load_iod_tables
from pymedphys._dicom.deidentify.references import InstanceRecord
from pymedphys._dicom.deidentify.tracking_ids import (
    DOMAIN,
    TOKEN_PREFIX,
    TRACKING_ID,
    tracking_token,
    tracking_tokens,
)

from . import _synthetic_references as synthetic
from . import _synthetic_structured_reports as reports

KEY = keys.DeidKey(bytes(range(32)))
OTHER_KEY = keys.DeidKey(bytes(range(1, 33)))
STRUCTURE_SET_ROI_SEQUENCE = "(3006,0020)"
TRACKING_UID = "(0062,0021)"
SENTINEL = "SENTINEL"
# Two findings, each with its label and Tracking UID.
FINDINGS = {
    f"{SENTINEL} lesion A": "1.2.826.0.1.3680043.10.190.71",
    f"{SENTINEL} lesion B": "1.2.826.0.1.3680043.10.190.72",
}


def test_the_domain_is_one_the_key_derives_in():
    assert DOMAIN in keys.DOMAINS


def test_a_token_is_a_valid_ut_value_that_names_nothing_of_the_label():
    token = tracking_token(f"{SENTINEL} lesion A", KEY)

    assert token is not None
    assert token.startswith("TRACK-")
    assert len(token) == 22
    assert values.value_problem("UT", token) is None
    # Short enough for LO too, should a later edition give it that VR.
    assert values.value_problem("LO", token) is None
    assert SENTINEL not in token


def test_padding_and_case_do_not_change_a_token():
    # PS3.16 TID 4108: a tracking identifier's case is not significant, and
    # it has no leading or trailing spaces.
    first = tracking_token("Lesion 1", KEY)

    assert first == tracking_token("Lesion 1  \x00", KEY)
    assert first == tracking_token(" Lesion 1", KEY)
    assert first == tracking_token("LESION 1", KEY)
    assert first == tracking_token("lesion 1", KEY)
    # Spaces within the label are part of it.
    assert first != tracking_token("Lesion  1", KEY)


def test_different_labels_and_keys_give_different_tokens():
    first = tracking_token("Lesion 1", KEY)

    assert first != tracking_token("Lesion 2", KEY)
    assert first != tracking_token("Lesion 1", OTHER_KEY)


@pytest.mark.parametrize("source", [[], [""], ["   "], ["Lesion 1", " "]])
def test_a_label_that_is_empty_gives_no_token(source):
    assert tracking_tokens(source, KEY) is None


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
    assert SENTINEL.encode() not in result.data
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
    (label_a, uid_a), (label_b, uid_b) = FINDINGS.items()
    first = _tracked(
        _written(
            _structure_set(
                "1.2.826.0.1.3680043.10.190.81", [(label_a, uid_a), (label_b, uid_b)]
            )
        )
    )
    # A later structure set that observes finding A again.
    second = _tracked(
        _written(_structure_set("1.2.826.0.1.3680043.10.190.82", [(label_a, uid_a)]))
    )

    (token_a, replaced_a), (token_b, replaced_b) = first
    assert token_a == tracking_token(label_a, KEY)
    assert token_b == tracking_token(label_b, KEY)
    assert token_a != token_b
    assert replaced_a != replaced_b
    assert replaced_a not in (uid_a, uid_b)
    # The repeated observation has the same label and Tracking UID.
    assert second == [(token_a, replaced_a)]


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
def test_a_report_names_each_tracked_finding_as_its_structure_set_does():
    composed = policy.compose_custom_policy((policy.CLEAN_STRUCTURED_CONTENT,))
    (label_a, uid_a), (label_b, uid_b) = FINDINGS.items()
    structure_set = _tracked(
        _written(
            _structure_set(
                "1.2.826.0.1.3680043.10.190.83", [(label_a, uid_a), (label_b, uid_b)]
            ),
            composed,
        )
    )
    # A report that measures both findings, giving their labels in upper
    # case, which TID 4108 makes not significant, then one that measures A
    # again.
    first = _report_tracked(
        _written(
            _measurement_report([(label_a.upper(), uid_a), (label_b.upper(), uid_b)]),
            composed,
        )
    )
    second = _report_tracked(
        _written(_measurement_report([(label_a, uid_a)]), composed)
    )

    (token_a, replaced_a), (token_b, _) = structure_set
    assert token_a != token_b
    assert [(label, uid) for label, uid, _ in first] == structure_set
    assert [(label, uid) for label, uid, _ in second] == [(token_a, replaced_a)]
    # Unrelated text keeps its own rule, even where it equals a label.
    notes = {note for _, _, note in (*first, *second)}
    assert len(notes) == 1
    assert not notes.pop().startswith(TOKEN_PREFIX)
