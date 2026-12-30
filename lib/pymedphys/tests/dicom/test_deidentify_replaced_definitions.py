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

"""The release report counts the definition UIDs that U replaced (D-003).

A UID in an attribute that names a published definition, such as Coding
Scheme UID (0008,010C), is kept where the pinned tables register it, and
otherwise replaced and reported, since it may be a local definition under an
institution's root, or a UID that only an earlier edition gave. PS3.16 Table
8-1 gave ISO3166_1 the Coding Scheme UID 2.16.1 up to 2026d, and gives it
1.0.3166.1.2.2 from 2026e, so an older object's 2.16.1 is now one of them.
"""

import json

from pymedphys._imports import pydicom, pytest

from pymedphys._dicom.deidentify import (
    instance_transform,
    release_report,
    run,
    run_report,
)
from pymedphys._dicom.deidentify.edits import Edit, EditKind
from pymedphys._dicom.deidentify.file_layout import ElementPath
from pymedphys._dicom.deidentify.instance_transform import (
    InstanceTransform,
    ReleaseGate,
)
from pymedphys._dicom.deidentify.keys import DeidKey
from pymedphys._dicom.deidentify.policy import compose_policy
from pymedphys._dicom.deidentify.release_report_markdown import to_markdown
from pymedphys._dicom.deidentify.run_qc import ReplacedDefinitionMaterial
from pymedphys._dicom.deidentify.run_report import (
    RELEASE_REPORT,
    RELEASE_REPORT_MARKDOWN,
)
from pymedphys._dicom.deidentify.uids import UIDOutcome

from . import _synthetic_references as synthetic

# The run module's fixture, for a base directory short enough for Windows.
from .test_deidentify_run import (  # noqa: F401  # pylint: disable = unused-import
    _short_tmp_path,
)

KEY = DeidKey(bytes(range(32)))
CODING_SCHEME_IDENTIFICATION = "(0008,0110)"
CODING_SCHEME_UID = "(0008,010C)"
SOP_CLASS_UID = "(0008,0016)"
# ISO3166_1's Coding Scheme UID up to 2026d, and from 2026e.
OLD_ISO_3166_1 = "2.16.1"
NEW_ISO_3166_1 = "1.0.3166.1.2.2"
# A local coding scheme under an invented root.
LOCAL_SCHEME = "1.2.826.0.1.3680043.10.190.99"
DCM = "1.2.840.10008.2.16.4"
PATH = ElementPath(((CODING_SCHEME_IDENTIFICATION, 0),), CODING_SCHEME_UID)


def _report(counts):
    return release_report.release_report(
        compose_policy("basic"),
        vocabulary=None,
        reviewed_roi_names=None,
        replaced_definitions=counts,
    )


def _uid_edit(path, outcomes):
    return Edit(
        path,
        "U",
        EditKind.REPLACE,
        tuple("2.25.1" for _ in outcomes),
        tuple(outcomes),
    )


def _edits(*edits):
    return instance_transform.InstanceEdits(
        edits=edits, source_values=(), not_collected=(), sequestrations=()
    )


def test_material_counts_each_elements_replaced_definitions():
    other = ElementPath(((CODING_SCHEME_IDENTIFICATION, 1),), CODING_SCHEME_UID)
    instance = ElementPath((), "(0008,0018)")
    edits = _edits(
        _uid_edit(PATH, (UIDOutcome.REPLACED_UNREGISTERED_DEFINITION,)),
        # A registered definition is retained, and an instance's UID is
        # replaced without a report.
        _uid_edit(other, (UIDOutcome.RETAINED,)),
        _uid_edit(instance, (UIDOutcome.REPLACED,)),
        Edit(ElementPath((), "(0008,103E)"), "D", EditKind.REPLACE, ("X",)),
    )
    several = ElementPath((), "(0008,001A)")
    multiple = _edits(
        _uid_edit(
            several,
            (
                UIDOutcome.REPLACED_UNREGISTERED_DEFINITION,
                UIDOutcome.RETAINED,
                UIDOutcome.REPLACED_UNREGISTERED_DEFINITION,
            ),
        )
    )

    # Each item's Coding Scheme UID is an element of its own, with its own
    # record.
    nested = _edits(
        _uid_edit(PATH, (UIDOutcome.REPLACED_UNREGISTERED_DEFINITION,)),
        _uid_edit(other, (UIDOutcome.REPLACED_UNREGISTERED_DEFINITION,)),
    )

    assert instance_transform.replaced_definitions_of(edits) == (
        ReplacedDefinitionMaterial(CODING_SCHEME_UID, 1),
    )
    assert instance_transform.replaced_definitions_of(multiple) == (
        ReplacedDefinitionMaterial("(0008,001A)", 2),
    )
    assert instance_transform.replaced_definitions_of(nested) == (
        ReplacedDefinitionMaterial(CODING_SCHEME_UID, 1),
        ReplacedDefinitionMaterial(CODING_SCHEME_UID, 1),
    )


def test_the_run_counts_released_and_held_instances_once_each_by_attribute():
    outcomes = [
        run.Outcome(0, run.Status.RELEASED),
        run.Outcome(1, run.Status.HELD_FOR_REVIEW),
        # Not written, and a copy of a counted instance.
        run.Outcome(2, run.Status.SEQUESTERED),
        run.Outcome(3, run.Status.DUPLICATE, duplicate_of=0),
    ]
    material = {
        # Two elements of one attribute, as in two items, each counted.
        0: (
            ReplacedDefinitionMaterial(CODING_SCHEME_UID, 1),
            ReplacedDefinitionMaterial(CODING_SCHEME_UID, 1),
            ReplacedDefinitionMaterial(SOP_CLASS_UID, 1),
        ),
        1: (ReplacedDefinitionMaterial(CODING_SCHEME_UID, 2),),
        2: (ReplacedDefinitionMaterial(CODING_SCHEME_UID, 5),),
        3: (ReplacedDefinitionMaterial(CODING_SCHEME_UID, 7),),
    }

    assert run_report.replaced_definition_counts(outcomes, material) == (
        release_report.ReplacedDefinitions(SOP_CLASS_UID, 1),
        release_report.ReplacedDefinitions(CODING_SCHEME_UID, 4),
    )


def test_the_report_counts_by_attribute_after_the_icc_profiles():
    report = _report(
        (
            release_report.ReplacedDefinitions(CODING_SCHEME_UID, 3),
            release_report.ReplacedDefinitions(SOP_CLASS_UID, 1),
        )
    )

    document = json.loads(release_report.to_json(report))

    assert document["replaced_definitions"] == [
        {"attribute": SOP_CLASS_UID, "count": 1},
        {"attribute": CODING_SCHEME_UID, "count": 3},
    ]
    sections = list(document)
    assert sections.index("replaced_definitions") == (
        sections.index("icc_profiles") + 1
    )
    markdown = to_markdown(release_report.to_json(report))
    section = markdown.split("## Replaced definition UIDs", 1)[1].split("\n## ", 1)[0]
    assert [line for line in section.splitlines() if line.startswith("| ")] == [
        "| Attribute | UIDs |",
        "| --- | --- |",
        "| `(0008,0016)` | `1` |",
        "| `(0008,010C)` | `3` |",
    ]


def test_a_report_without_replaced_definitions_counts_none():
    text = release_report.to_json(_report(()))

    assert json.loads(text)["replaced_definitions"] == []
    section = to_markdown(text).split("## Replaced definition UIDs", 1)[1]
    assert section.split("\n## ", 1)[0].strip().endswith("None.")


@pytest.mark.parametrize(
    "counts, field",
    [
        (
            (release_report.ReplacedDefinitions(CODING_SCHEME_UID, 0),),
            "replaced_definitions count",
        ),
        (
            (release_report.ReplacedDefinitions(CODING_SCHEME_UID, True),),
            "replaced_definitions count",
        ),
        (
            (release_report.ReplacedDefinitions(CODING_SCHEME_UID, 1.0),),
            "replaced_definitions count",
        ),
        # An instance's UID, a text attribute, and a value in place of a tag.
        (
            (release_report.ReplacedDefinitions("(0008,0018)", 1),),
            "replaced_definitions attribute",
        ),
        (
            (release_report.ReplacedDefinitions("(0010,0010)", 1),),
            "replaced_definitions attribute",
        ),
        (
            (release_report.ReplacedDefinitions(OLD_ISO_3166_1, 1),),
            "replaced_definitions attribute",
        ),
        (
            (
                release_report.ReplacedDefinitions(CODING_SCHEME_UID, 1),
                release_report.ReplacedDefinitions(CODING_SCHEME_UID, 2),
            ),
            "replaced_definitions attribute",
        ),
        (({"attribute": CODING_SCHEME_UID, "count": 1},), "replaced_definitions"),
    ],
)
def test_the_report_refuses_counts_of_another_form(counts, field):
    with pytest.raises(release_report.ReleaseReportError, match=field) as raised:
        release_report.to_json(_report(counts))

    assert OLD_ISO_3166_1 not in str(raised.value)


def _scheme(designator, uid):
    item = synthetic.item(CodingSchemeDesignator=designator)
    synthetic.uid(item, "CodingSchemeUID", uid)
    return item


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.deid_requirement("PS3.15-E.1.1-01")
def test_a_run_reports_the_old_iso_3166_1_uid_and_a_local_scheme_by_count_alone(
    tmp_path,
):
    source = tmp_path / "source"
    source.mkdir()
    for number in range(3):
        dataset = synthetic.ct_slice(number)
        dataset.CodingSchemeIdentificationSequence = [
            _scheme("ISO3166_1", OLD_ISO_3166_1),
            _scheme("ISO3166_1", NEW_ISO_3166_1),
            _scheme("DCM", DCM),
            # Only the first slice has a local scheme too.
            *([_scheme("99LOCAL", LOCAL_SCHEME)] if number == 0 else []),
        ]
        (source / f"{number}.dcm").write_bytes(synthetic.written(dataset))
    transform = InstanceTransform(compose_policy("basic"), KEY, unvalidated_policy=True)

    result = run.run(
        run.discover(source),
        tmp_path / "release",
        transform,
        ReleaseGate(),
        qc_destination=tmp_path / "qc",
        reporter=transform.reporter,
        written_check=transform.written_check,
    )

    assert [outcome.status for outcome in result.outcomes] == [run.Status.RELEASED] * 3
    text = (result.release / RELEASE_REPORT).read_text(encoding="utf-8")
    report = json.loads(text)
    # The old UID in each slice, and the local scheme in one.
    assert report["replaced_definitions"] == [
        {"attribute": CODING_SCHEME_UID, "count": 4}
    ]
    markdown = (result.release / RELEASE_REPORT_MARKDOWN).read_text(encoding="utf-8")
    assert "| `(0008,010C)` | `4` |" in markdown
    for value in (OLD_ISO_3166_1, LOCAL_SCHEME):
        assert value not in text
        assert value not in markdown
    for path in sorted((tmp_path / "release").rglob("*.dcm")):
        written = [
            str(item.CodingSchemeUID)
            for item in pydicom.dcmread(path).CodingSchemeIdentificationSequence
        ]
        # The registered UIDs are kept, and the others replaced.
        assert written[1:3] == [NEW_ISO_3166_1, DCM]
        assert written[0] not in (OLD_ISO_3166_1, NEW_ISO_3166_1)
        assert LOCAL_SCHEME not in written
