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

"""Tests of the MIDI benchmark under a custom option set, and its flip check (D-018).

Every DICOM file and answer key is synthetic, as in
``test_deidentify_midi_benchmark``.
"""

import csv
import json
import sqlite3
import types

from pymedphys._imports import pydicom, pytest

from pymedphys._dicom.deidentify import (
    dicom_validation,
    dicom_validation_command,
    dicom_validators,
    instance_transform,
)
from pymedphys._dicom.deidentify.defacing import FaceBlockProblem
from pymedphys._dicom.deidentify.face_blocks import FaceBlockCounts, SeriesProblem
from pymedphys._dicom.deidentify import midi_benchmark as benchmark
from pymedphys._dicom.deidentify import midi_benchmark_command, midi_script_results
from pymedphys._dicom.deidentify import midi_benchmark_flips as flips
from pymedphys._dicom.deidentify import midi_benchmark_text
from pymedphys._dicom.deidentify.keys import DeidKey, read_key_file
from pymedphys._dicom.deidentify.midi_answer_key import (
    AnswerInstance,
    AnswerKey,
    parse_check,
    read_answer_key,
)
from pymedphys._dicom.deidentify.policy import (
    CLEAN_RECOGNIZABLE_VISUAL_FEATURES,
    SAFE_PRIVATE,
    PolicyError,
    compose_custom_policy,
    compose_policy,
)
from pymedphys._dicom.deidentify.pseudonyms import (
    FAMILY_NAME,
    PATIENT_ID_PREFIX,
    SubjectIdentity,
    patient_pseudonym,
)
from pymedphys._dicom.deidentify.safe_private import SafePrivateList
from pymedphys._dicom.deidentify.text_detection import TextDetectionError
from pymedphys._dicom.deidentify.uids import replacement_uid

from . import _synthetic_references as synthetic
from .corpus_runs.clean_pixel_data import RUN as CLEAN_PIXEL_DATA_RUN
from .test_deidentify_midi_benchmark_graphics import (
    add_curve,
    add_graphic_annotation,
    add_overlay,
)
from .test_deidentify_midi_benchmark import (
    _answer_key,
    _benchmark_key,
    _check,
    _row,
    _source,
)

# An invented TG-263 edition, for a preset with Clean Descriptors.
from .test_deidentify_midi_benchmark_presets import (  # noqa: F401  # pylint: disable = unused-import
    _edition,
)

# A run needs a base directory short enough for Windows' output path limit.
from .test_deidentify_run import (  # noqa: F401  # pylint: disable = unused-import
    _short_tmp_path,
)

UIDS = "retain_uids"
# A synthetic Frame of Reference UID.
FRAME = "2.25.706"


def _run(tmp_path, name, **policy):
    work = tmp_path / name
    document = benchmark.run_benchmark(
        _source(tmp_path / f"{name}-source"),
        _benchmark_key(tmp_path / f"{name}-source"),
        work,
        **policy,
    ).document
    return work, document


@pytest.fixture(name="sources")
def _sources(tmp_path):
    for name in ("basic", "option"):
        (tmp_path / f"{name}-source").mkdir()
    return tmp_path


def test_a_custom_option_set_is_run_and_recorded(sources):
    work, document = _run(sources, "option", options=[UIDS])

    assert document["format"] == "pymedphys-deid-midi-benchmark/5"
    assert document["versions"]["preset"] is None
    assert document["versions"]["options"] == [UIDS]
    assert "| options | retain_uids |" in (work / "benchmark.md").read_text()
    # Retain UIDs keeps the RT Dose's SOP Instance UID, which the answer key
    # asks to be changed.
    (uid_changed,) = [
        row for row in document["findings"] if row["action"] == "uid_changed"
    ]
    assert uid_changed["attribute"] == "(0008,0018)"


def test_a_preset_records_its_options(sources):
    _, document = _run(sources, "basic")
    assert document["versions"]["preset"] == "basic"
    assert document["versions"]["options"] == []


def test_the_mapping_files_name_the_uids_a_kept_uid_file_holds(sources):
    # Under Retain UIDs, a file is named by its UIDs' keyed replacements but
    # holds its source's UIDs, which the validation script compares.
    work, document = _run(sources, "option", options=[UIDS])

    with open(work / "validation-script" / "uid_mapping.csv", newline="") as file:
        mapped = dict(list(csv.reader(file))[1:])
    assert mapped[synthetic.CT_SERIES] == synthetic.CT_SERIES
    assert mapped[synthetic.STUDY] == synthetic.STUDY
    (consistent,) = [
        row for row in document["categories"] if row["code"] == "DICOM-P15-BASIC-U"
    ]
    assert consistent["passed"] == 1 and consistent["failed"] == 0


@pytest.mark.parametrize("options", [None, [UIDS]])
def test_a_consistent_uid_check_of_any_uid_that_the_release_holds_is_scored(
    tmp_path, options
):
    # NCI's script fails a consistent-UID check of a UID that its mapping file
    # lacks, so the mapping covers each UID that a released file holds in
    # place of its source's, such as a Frame of Reference UID: its keyed
    # replacement, or the UID itself under Retain UIDs.
    datasets = synthetic.collection()
    synthetic.set_frames(datasets, {0: FRAME, 1: FRAME, 2: FRAME, 5: FRAME}, FRAME, [])
    source = tmp_path / "source"
    source.mkdir()
    for position, dataset in enumerate(datasets):
        (source / f"{position}.dcm").write_bytes(synthetic.written(dataset))
    checks = [_check("uid_consistent", "<(0020,0052)>", value=FRAME)]
    answer_key = _answer_key(
        tmp_path / "key.db", [_row(slice_, checks) for slice_ in synthetic.CT_SLICES]
    )
    key = DeidKey(bytes(32))
    work = tmp_path / "work"

    document = benchmark.run_benchmark(
        source,
        answer_key,
        work,
        deid_key=key,
        **({} if options is None else {"options": options}),
    ).document

    with open(work / "validation-script" / "uid_mapping.csv", newline="") as file:
        mapped = dict(list(csv.reader(file))[1:])
    assert mapped[FRAME] == (FRAME if options else replacement_uid(key, FRAME))
    (consistent,) = document["categories"]
    assert consistent["code"] == "DICOM-P15-BASIC-U"
    assert (consistent["passed"], consistent["not_evaluated"]) == (3, 0)


@pytest.mark.parametrize("policy", [{}, {"options": [UIDS]}])
def test_the_released_answer_key_takes_each_released_files_rows(sources, policy):
    # The mapping that a run writes, and its release, prepare the answer key
    # for NCI's script, under Retain UIDs as under basic.
    work, document = _run(sources, "option", **policy)
    out = sources / "released.db"

    counts = midi_script_results.write_released_answer_key(
        sources / "option-source" / "key.db",
        work / "release",
        work / "validation-script" / "uid_mapping.csv",
        out,
    )

    released = document["coverage"]["instances"]["released"]
    assert counts["released_instances"] == len(list((work / "release").rglob("*.dcm")))
    assert counts["answer_key_instances"] == released
    connection = sqlite3.connect(out)
    try:
        uids = {
            row[0]
            for row in connection.execute("SELECT SOPInstanceUID FROM answer_data")
        }
    finally:
        connection.close()
    assert len(uids) == released
    assert uids <= {synthetic.CT_SLICES[0], synthetic.DOSE}


@pytest.mark.parametrize("policy", [{}, {"options": [UIDS]}])
def test_the_dicom_comparison_pairs_each_released_file(sources, policy):
    # The mapping that a run writes pairs each released file with its input
    # for the DICOM validators, under Retain UIDs as under basic.
    work, _ = _run(sources, "option", **policy)

    source = sources / "option-source" / "source"
    pairs, unpaired = dicom_validation.pairs_from_uid_mapping(
        source, work / "release", work / "validation-script" / "uid_mapping.csv"
    )

    released = len(list((work / "release").rglob("*.dcm")))
    assert len(pairs) == released > 0
    assert unpaired == len(list(source.glob("*.dcm"))) - released


def test_the_dicom_validation_command_reaches_the_comparison(sources, monkeypatch):
    # Under Retain UIDs, the validators' own pairing used to refuse the run.
    work, _ = _run(sources, "option", options=[UIDS])
    compared = []

    def compare(pairs, toolset, *, unpaired, workers):
        del toolset, workers
        compared.append(pairs)
        versions = dicom_validators.Versions(None, None, None, {})
        return dicom_validation.Comparison(
            versions, (), len(pairs), unpaired, {}, {}, ()
        )

    monkeypatch.setattr(dicom_validation.Toolset, "find", lambda *_: None)
    monkeypatch.setattr(dicom_validation, "compare", compare)

    status = dicom_validation_command.main(
        [
            "midi",
            "--source",
            str(sources / "option-source" / "source"),
            "--work",
            str(work),
            "--out",
            str(sources / "validation"),
        ]
    )

    assert status != dicom_validation_command.USAGE_ERROR
    assert len(compared[0]) == len(list((work / "release").rglob("*.dcm"))) > 0


def test_a_preset_and_options_together_are_refused(tmp_path):
    with pytest.raises(benchmark.BenchmarkError, match="not both"):
        benchmark.run_benchmark(
            _source(tmp_path),
            _benchmark_key(tmp_path),
            tmp_path / "work",
            preset="basic",
            options=[UIDS],
        )
    assert not (tmp_path / "work").exists()


def test_an_option_set_that_cannot_be_composed_is_refused(tmp_path):
    with pytest.raises(PolicyError):
        benchmark.run_benchmark(
            _source(tmp_path),
            _benchmark_key(tmp_path),
            tmp_path / "work",
            options=["retain_device_identity", "retain_longitudinal_modified_dates"],
        )
    assert not (tmp_path / "work").exists()


def test_under_clean_recognizable_visual_features_each_face_is_held(sources):
    # No reviewer has seen a benchmark's previews, so the run has no face
    # verdicts, and holds each instance that can show a face.
    work, document = _run(
        sources, "option", options=[CLEAN_RECOGNIZABLE_VISUAL_FEATURES]
    )
    _, basic = _run(sources, "basic")

    assert document["versions"]["face_verdicts"] == "none"
    assert basic["versions"]["face_verdicts"] is None
    released = {
        str(pydicom.dcmread(path).SOPInstanceUID)
        for path in (work / "release").rglob("*.dcm")
    }
    assert released and not released & {*synthetic.CT_SLICES, synthetic.DOSE}
    withheld = document["coverage"]["instances"]["withheld"]
    assert withheld > basic["coverage"]["instances"]["withheld"]
    # What the run found to deface is counted, though every face is held;
    # the synthetic CT series is one that defacing cannot read.
    assert document["coverage"]["defacing"] == {
        "ct_series_defaced": 0,
        "ct_series_not_defaced": {"unreadable": 1},
        "dose_block_frames": 0,
    }
    assert basic["coverage"]["defacing"] is None
    assert "What the run found to deface" in (work / "benchmark.md").read_text()


def test_defacing_is_counted_by_series_and_frame():
    counts = FaceBlockCounts()
    counts.defaced = 2
    counts.not_defaced = {
        SeriesProblem.UNREADABLE: 1,
        FaceBlockProblem.NO_EYES: 3,
    }
    transform = types.SimpleNamespace(face_block_counts=counts, dose_block_frames=1)

    assert benchmark.defacing_counts(transform) == {
        "ct_series_defaced": 2,
        "ct_series_not_defaced": {"unreadable": 1, "no-eyes": 3},
        "dose_block_frames": 1,
    }
    unreviewed = types.SimpleNamespace(face_block_counts=None, dose_block_frames=0)
    assert benchmark.defacing_counts(unreviewed) is None


def test_the_run_prepares_the_transform_before_any_instance(sources, monkeypatch):
    # The run's records reach InstanceTransform.prepare through the error
    # recorder's wrapper; without them tps-import has no synthetic birth
    # dates, and Clean Recognizable Visual Features finds no face block.
    prepared = []
    original = instance_transform.InstanceTransform.prepare

    def recording(self, records, read):
        prepared.append(len(records))
        original(self, records, read)

    monkeypatch.setattr(instance_transform.InstanceTransform, "prepare", recording)
    _run(sources, "option", options=[CLEAN_RECOGNIZABLE_VISUAL_FEATURES])

    assert len(prepared) == 1 and prepared[0] > 0


def test_public_release_runs_with_clean_recognizable_visual_features(sources, edition):
    assert (
        CLEAN_RECOGNIZABLE_VISUAL_FEATURES in compose_policy("public-release").options
    )
    _, document = _run(
        sources,
        "option",
        preset="public-release",
        tg263_spreadsheet=sources / "edition.xls",
    )

    assert edition == [((), {"spreadsheet": sources / "edition.xls"})]
    versions = document["versions"]
    assert versions["preset"] == "public-release"
    assert versions["options"] == list(compose_policy("public-release").options)
    assert versions["face_verdicts"] == "none"


def test_a_policy_without_retain_safe_private_records_no_list(sources):
    _, document = _run(sources, "option", preset="basic")

    assert document["versions"]["safe_private_list"] is None


@pytest.mark.parametrize("chosen", list(SafePrivateList))
def test_the_safe_private_list_is_chosen_and_recorded(sources, chosen):
    _, document = _run(
        sources, "option", options=[SAFE_PRIVATE], safe_private_list=chosen
    )

    assert document["versions"]["safe_private_list"] == chosen.value


def test_tcias_dictionary_without_retain_safe_private_is_refused(tmp_path):
    with pytest.raises(PolicyError, match="Retain Safe Private"):
        benchmark.run_benchmark(
            _source(tmp_path),
            _benchmark_key(tmp_path),
            tmp_path / "work",
            options=[UIDS],
            safe_private_list=SafePrivateList.TCIA,
        )


def test_the_command_passes_the_safe_private_list(sources):
    status = midi_benchmark_command.main(
        [
            "run",
            "--source",
            str(_source(sources / "option-source")),
            "--answer-key",
            str(_benchmark_key(sources / "option-source")),
            "--work",
            str(sources / "option"),
            "--option",
            SAFE_PRIVATE,
            "--safe-private-list",
            "tcia",
        ]
    )

    assert status == 0
    document = json.loads((sources / "option" / "benchmark.json").read_text())
    assert document["versions"]["safe_private_list"] == "tcia"


def test_clean_pixel_data_runs_the_text_detector(sources, monkeypatch):
    made = []

    def detector():
        made.append(True)
        return CLEAN_PIXEL_DATA_RUN.finder

    monkeypatch.setattr(benchmark, "TextDetector", detector)
    work, document = _run(sources, "option", options=["clean_pixel_data"])

    assert made == [True]
    # The finder marks every frame, and no reviewer attests a benchmark's
    # regions, so the CT slice is held for review.
    assert document["coverage"]["withheld_reasons"] == {
        "pixel-data: text-blacked-out": 1
    }
    (ct,) = document["coverage"]["text_detection"].values()
    assert {name: ct[name] for name in midi_benchmark_text.COUNTED} == {
        "instances": 1,
        "instances_with_a_region": 1,
        "frames": 1,
        "frames_with_a_region": 1,
        "regions": 1,
    }
    assert ct["frames_by_regions"]["1 to under 2"] == 1
    assert list(document["coverage"]["text_detection"]) == ["CT Image Storage"]
    markdown = (work / "benchmark.md").read_text()
    assert "| CT Image Storage | 1 | 1 | 1 | 1 | 1 |" in markdown
    assert "| CT Image Storage | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |" in markdown


class _NoTextFinder:
    """Finds no text in any frame."""

    method = {"finder": "none"}

    def find(self, frame):
        del frame
        return ()


def test_a_frame_without_text_is_counted_and_still_held(sources, monkeypatch):
    monkeypatch.setattr(benchmark, "TextDetector", _NoTextFinder)
    _, document = _run(sources, "option", options=["clean_pixel_data"])

    # Clean Pixel Data holds an instance whose detector found no text, too,
    # for a reviewer to look for text that it missed.
    assert document["coverage"]["withheld_reasons"] == {"pixel-data: no-text-found": 1}
    (ct,) = document["coverage"]["text_detection"].values()
    assert (ct["instances"], ct["instances_with_a_region"]) == (1, 0)
    assert (ct["frames"], ct["frames_with_a_region"], ct["regions"]) == (1, 0, 0)
    assert ct["frames_by_regions"]["0 to under 1"] == 1


def test_without_clean_pixel_data_nothing_is_searched(sources):
    _, document = _run(sources, "basic")

    assert document["coverage"]["text_detection"] is None


def _graphics_source(tmp_path):
    """Write :func:`_source`'s instances, the CT slices with graphics: an
    overlay with comments, a curve, and a Graphic Annotation Sequence."""
    source = _source(tmp_path)
    for position, add in enumerate(
        (
            lambda dataset: add_overlay(dataset, comments=True),
            add_curve,
            add_graphic_annotation,
        )
    ):
        path = source / f"{position}.dcm"
        dataset = pydicom.dcmread(path)
        assert dataset.SOPClassUID == synthetic.CT_IMAGE_STORAGE
        add(dataset)
        path.write_bytes(synthetic.written(dataset))
    return source


def test_clean_graphics_counts_what_it_removes(sources):
    work = sources / "option"
    document = benchmark.run_benchmark(
        _graphics_source(sources / "option-source"),
        _benchmark_key(sources / "option-source"),
        work,
        options=["clean_graphics"],
    ).document

    counts = document["coverage"]["graphics"]
    # The engine removes each graphic (D-041), so no written file holds one.
    assert counts["CT Image Storage"] == {
        "instances": 3,
        "instances_with_graphics": 3,
        "curve_data": 1,
        "overlay_data": 1,
        "overlay_comments": 1,
        "graphic_annotation_sequence": 1,
        "overlay_in_pixel_data": 0,
        "written": 3,
        "written_with_graphics_before": 3,
        "written_with_graphics_after": 0,
    }
    assert all(
        each["instances_with_graphics"] == each["written_with_graphics_after"] == 0
        for name, each in counts.items()
        if name != "CT Image Storage"
    )
    assert list(counts) == sorted(counts)
    markdown = (work / "benchmark.md").read_text()
    assert "| CT Image Storage | 3 | 3 | 1 | 1 | 1 | 1 | 0 | 3 | 3 | 0 |" in markdown
    assert "| All | " in markdown


def test_without_clean_graphics_nothing_is_counted(sources):
    _, document = _run(sources, "basic")

    assert document["coverage"]["graphics"] is None


def test_an_unloadable_text_detector_is_refused(tmp_path, monkeypatch):
    def detector():
        raise TextDetectionError("SYNTHETIC-SECRET-PATH")

    monkeypatch.setattr(benchmark, "TextDetector", detector)
    with pytest.raises(benchmark.BenchmarkError) as raised:
        benchmark.run_benchmark(
            _source(tmp_path),
            _benchmark_key(tmp_path),
            tmp_path / "work",
            options=["clean_pixel_data"],
        )
    assert str(raised.value) == "the pinned text detector could not be loaded"


def test_each_run_writes_each_checks_outcome_in_the_keys_order(sources):
    work, document = _run(sources, "basic")

    outcomes = flips.read_check_outcomes(work / flips.CHECK_OUTCOMES)
    key = read_answer_key(sources / "basic-source" / "key.db")
    assert outcomes.answer_key_sha256 == key.sha256
    assert (outcomes.preset, outcomes.options) == ("basic", ())
    assert len(outcomes.codes) == document["headline"]["checks"]
    letters = outcomes.codes.decode("ascii")
    headline = document["headline"]
    for name in ("passed", "failed", "deliberate", "withheld", "not_in_input"):
        assert letters.count(flips.outcome_code(name).decode()) == headline[name]
    # The CT slice's checks come first, as the key lists them: its Study
    # Description is a deliberate difference, and its Study Date passes.
    assert letters[:2] == "DP"


def test_a_flip_check_of_two_runs_finds_only_the_options_rows_changed(sources):
    basic, _ = _run(sources, "basic")
    option, _ = _run(sources, "option", options=[UIDS])
    # The two keys are the same synthetic key, written twice.
    key = read_answer_key(sources / "basic-source" / "key.db")
    assert read_answer_key(sources / "option-source" / "key.db").sha256 == key.sha256

    document = flips.flip_check(
        key,
        flips.read_check_outcomes(basic / flips.CHECK_OUTCOMES),
        flips.read_check_outcomes(option / flips.CHECK_OUTCOMES),
        UIDS,
    )

    assert document["verdict"] == flips.PASSED
    assert document["checks"]["ungoverned_changed"] == 0
    assert document["changes"] == [
        {
            "governed": True,
            "category": "hipaa HIPAA-R",
            "action": "uid_changed",
            "attribute": "(0008,0018)",
            "reference": "passed",
            "option": "failed",
            "checks": 1,
        }
    ]
    assert document["instances"]["released_in_neither"] == 2
    json.dumps(document)
    assert "| yes | hipaa HIPAA-R | uid_changed | (0008,0018) |" in (
        flips.render_markdown(document)
    )


def _code(deid_key):
    """The keyed code of the synthetic patient's pseudonyms under a key."""
    identity = SubjectIdentity.from_patient_id(synthetic.PATIENT_ID)
    return patient_pseudonym(deid_key, identity).patient_id[len(PATIENT_ID_PREFIX) :]


def test_a_flip_checks_runs_share_a_key_so_no_pseudonym_changes_a_check(tmp_path):
    # A removed-text check fails wherever the release holds one of its
    # words, inside another word or not, as compare_text compares them. So a
    # short word, such as a two-letter name, can be held by chance in the
    # keyed code of the patient's pseudonymous name under one key and not
    # another.
    holding = DeidKey(bytes(range(32)))
    other = DeidKey(bytes(range(1, 33)))
    word = "QN"
    assert word in _code(holding)
    assert word not in _code(other)
    assert word not in FAMILY_NAME

    # The UID check also looks for a substring. A random replacement can
    # start with the original UID, hiding the effect of retaining UIDs.
    assert synthetic.DOSE not in replacement_uid(holding, synthetic.DOSE)

    path = _answer_key(
        tmp_path / "key.db",
        [
            _row(
                synthetic.CT_SLICES[0],
                [
                    _check(
                        "text_removed", "<(0010,0010)>", text=word, hipaa_m="TEST-NAME"
                    )
                ],
            ),
            _row(
                synthetic.DOSE,
                [_check("uid_changed", "<(0008,0018)>", value=synthetic.DOSE)],
                series=synthetic.DOSE_SERIES,
                sop_class=synthetic.RT_DOSE_STORAGE,
                modality="RTDOSE",
            ),
        ],
    )

    def outcomes(name, deid_key, **policy):
        (tmp_path / name).mkdir()
        work = tmp_path / name / "work"
        benchmark.run_benchmark(
            _source(tmp_path / name), path, work, deid_key=deid_key, **policy
        )
        return work, flips.read_check_outcomes(work / flips.CHECK_OUTCOMES)

    work, reference = outcomes("basic", holding)
    mapping = work / benchmark.SCRIPT_INPUTS / midi_script_results.PATIENT_ID_MAPPING
    # The run took the key given, whose pseudonym holds the word.
    assert f"{synthetic.PATIENT_ID},{PATIENT_ID_PREFIX}{_code(holding)}\n" in (
        mapping.read_text()
    )
    key = read_answer_key(path)
    _, apart = outcomes("apart", other, options=[UIDS])
    # Under another key the check changes, although the option does not
    # govern Patient's Name.
    changes = flips.flip_check(key, reference, apart, UIDS)["changes"]
    assert [row for row in changes if not row["governed"]] == [
        {
            "governed": False,
            "category": "hipaa TEST-NAME",
            "action": "text_removed",
            "attribute": "(0010,0010)",
            "reference": "replacement_match",
            "option": "passed",
            "checks": 1,
        }
    ]

    _, shared = outcomes("shared", holding, options=[UIDS])
    document = flips.flip_check(key, reference, shared, UIDS)

    assert document["verdict"] == flips.PASSED
    assert document["checks"]["ungoverned_changed"] == 0


# Unit tests of the comparison, over a key built in memory.


def _key(*instances):
    return AnswerKey(
        tuple(
            AnswerInstance(
                patient_id=None,
                study_instance_uid=None,
                series_instance_uid=None,
                sop_instance_uid=f"2.25.{number}",
                sop_class_uid=None,
                modality="CT",
                scope=None,
                checks=tuple(
                    parse_check(
                        {
                            "action": f"<{action}>",
                            "tag_ds": place,
                            "answer_category_v2": {"tcia": {"p15": "TEST-CODE"}},
                        }
                    )
                    for action, place in checks
                ),
            )
            for number, checks in enumerate(instances)
        ),
        "0" * 64,
    )


def _outcomes(codes, preset=None, options=(UIDS,), sha256="0" * 64):
    return flips.CheckOutcomes(sha256, preset, tuple(options), codes.encode())


def _basic(codes, **fields):
    return _outcomes(codes, preset="basic", options=(), **fields)


# Study Instance UID is on Retain UIDs' rows; Study Description is not.
_UID = ("uid_changed", "<(0020,000D)>")
_DESCRIPTION = ("text_retained", "<(0008,1030)>")


def test_a_change_off_the_options_rows_fails_the_check():
    key = _key([_UID, _DESCRIPTION])
    document = flips.flip_check(key, _basic("PD"), _outcomes("FP"), UIDS)
    assert document["verdict"] == flips.FAILED
    assert not flips.passed(document)
    assert document["checks"]["ungoverned_changed"] == 1
    # Ungoverned changes come first.
    assert document["changes"][0]["governed"] is False
    assert document["changes"][0]["attribute"] == "(0008,1030)"


def test_an_option_that_changes_none_of_its_checks_has_no_effect():
    key = _key([_UID, _DESCRIPTION])
    document = flips.flip_check(key, _basic("PD"), _outcomes("PD"), UIDS)
    assert document["verdict"] == flips.NO_EFFECT
    assert not flips.passed(document)


def test_an_option_whose_rows_are_not_checked_is_not_exercised():
    key = _key([_DESCRIPTION])
    document = flips.flip_check(key, _basic("D"), _outcomes("D"), UIDS)
    assert document["verdict"] == flips.NOT_EXERCISED
    assert flips.passed(document)


def test_only_instances_that_both_runs_released_are_compared():
    key = _key([_UID, _DESCRIPTION], [_DESCRIPTION], [_UID], [_UID])
    document = flips.flip_check(key, _basic("PDPWW"), _outcomes("FPWPO"), UIDS)
    assert document["instances"] == {
        "released_in_both": 1,
        "released_in_reference_only": 1,
        "released_with_option_only": 1,
        "released_in_neither": 1,
    }
    assert document["checks"]["compared"] == 2
    assert document["checks"]["released_in_reference_only"] == 1
    assert document["checks"]["released_with_option_only"] == 1
    # The description changed only in the instance that both released.
    assert document["checks"]["ungoverned_changed"] == 1


@pytest.mark.parametrize(
    "place",
    [
        # A marker that records the options.
        "<(0012,0064)>[<0000>]<(0008,0100)>",
        # A sequence on the option's rows holds the attribute.
        "<(0008,1140)>[<0000>]<(0008,1150)>",
        # A row that gives the option an action.
        "<(0008,0018)>",
    ],
)
def test_a_check_is_governed_by_its_place(place):
    key = _key([("text_retained", place)])
    document = flips.flip_check(key, _basic("D"), _outcomes("P"), UIDS)
    assert document["verdict"] == flips.PASSED


def test_retain_safe_private_governs_private_attributes():
    key = _key([("text_retained", '<(0019,"SYNTHETIC CREATOR",93)>')])
    document = flips.flip_check(
        key,
        _basic("D"),
        _outcomes("P", options=("retain_safe_private",)),
        "retain_safe_private",
    )
    assert document["verdict"] == flips.PASSED
    assert "(gggg,eeee) where gggg is odd" in flips.governed_entries(
        "retain_safe_private"
    )


def test_supplementary_rules_that_name_the_option_are_governed():
    rules = flips.load_supplementary_actions().rules
    dated = {
        tag
        for tag, rule in rules.items()
        if "retain_longitudinal_full_dates" in rule.options
    }
    assert dated and dated <= flips.governed_entries("retain_longitudinal_full_dates")


@pytest.mark.parametrize(
    "reference, compared, option, message",
    [
        (_outcomes("P"), _outcomes("P"), UIDS, "reference run"),
        (_basic("P"), _basic("P"), UIDS, "compared run"),
        (_basic("P"), _outcomes("P"), "clean_graphics", "Retain options"),
        (_basic("PP"), _outcomes("PP"), UIDS, "not of this answer key"),
        (_basic("P", sha256="1" * 64), _outcomes("P"), UIDS, "not of this answer key"),
    ],
)
def test_runs_that_cannot_be_compared_are_refused(reference, compared, option, message):
    with pytest.raises(flips.FlipCheckError, match=message):
        flips.flip_check(_key([_UID]), reference, compared, option)


def test_check_outcomes_round_trip_and_reject_another_file(tmp_path):
    path = tmp_path / flips.CHECK_OUTCOMES
    flips.write_check_outcomes(path, "0" * 64, compose_custom_policy([UIDS]), b"PFW")
    assert flips.read_check_outcomes(path) == _outcomes("PFW")
    flips.write_check_outcomes(path, "0" * 64, compose_policy("basic"), b"PX")
    with pytest.raises(flips.FlipCheckError, match="not a run's check outcomes"):
        flips.read_check_outcomes(path)
    path.write_bytes(b"not json\nP")
    with pytest.raises(flips.FlipCheckError, match="could not be read"):
        flips.read_check_outcomes(path)


def _flip_command(tmp_path, reference, compared, out):
    key = tmp_path / "key.db"
    if not key.exists():
        key.write_bytes(b"")
    return [
        "flip-check",
        str(key),
        "--reference",
        str(reference),
        "--compared",
        str(compared),
        "--option",
        UIDS,
        "--out",
        str(out),
    ]


def test_the_command_runs_with_an_option_and_compares_two_runs(sources, capsys):
    key = _benchmark_key(sources)
    for name, policy in (
        ("basic", ["--preset", "basic"]),
        ("option", ["--option", UIDS]),
    ):
        assert (
            midi_benchmark_command.main(
                [
                    "run",
                    "--source",
                    str(_source(sources / f"{name}-source")),
                    "--answer-key",
                    str(key),
                    "--work",
                    str(sources / name),
                    *policy,
                ]
            )
            == 0
        )
    capsys.readouterr()
    arguments = [
        "flip-check",
        str(key),
        "--reference",
        str(sources / "basic" / flips.CHECK_OUTCOMES),
        "--compared",
        str(sources / "option" / flips.CHECK_OUTCOMES),
        "--option",
        UIDS,
        "--out",
        str(sources / "flips.json"),
    ]
    assert midi_benchmark_command.main(arguments) == 0
    assert "Verdict: **passed**" in capsys.readouterr().out
    assert json.loads((sources / "flips.json").read_text())["verdict"] == "passed"
    with pytest.raises(SystemExit, match="must not exist"):
        midi_benchmark_command.main(arguments)


def test_runs_given_one_key_file_share_its_key(tmp_path, capsys):
    key_file = tmp_path / "run-key.json"
    assert midi_benchmark_command.main(["new-key", str(key_file)]) == 0
    assert capsys.readouterr().out == ""
    answer_key = _benchmark_key(tmp_path)

    def run_with(name, key_file):
        (tmp_path / name).mkdir()
        work = tmp_path / name / "work"
        status = midi_benchmark_command.main(
            [
                "run",
                "--source",
                str(_source(tmp_path / name)),
                "--answer-key",
                str(answer_key),
                "--work",
                str(work),
                "--key-file",
                str(key_file),
            ]
        )
        return (
            status,
            work / benchmark.SCRIPT_INPUTS / midi_script_results.PATIENT_ID_MAPPING,
        )

    mappings = [run_with(name, key_file) for name in ("first", "second")]

    assert [status for status, _ in mappings] == [0, 0]
    first, second = (mapping.read_text() for _, mapping in mappings)
    # One key gives each patient the same pseudonym in both runs.
    assert first == second
    assert f"{PATIENT_ID_PREFIX}{_code(read_key_file(key_file))}" in first
    with pytest.raises(SystemExit, match="already exists"):
        midi_benchmark_command.main(["new-key", str(key_file)])
    other = tmp_path / "other.json"
    other.write_text("{}")
    with pytest.raises(SystemExit, match="is not a pymedphys-deid-key/1 file"):
        run_with("third", other)
    assert not (tmp_path / "third" / "work").exists()


def test_the_command_exits_with_one_where_the_check_fails(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(
        midi_benchmark_command,
        "read_answer_key",
        lambda path: _key([_UID, _DESCRIPTION]),
    )
    reference = tmp_path / "basic.txt"
    compared = tmp_path / "option.txt"
    flips.write_check_outcomes(reference, "0" * 64, compose_policy("basic"), b"PD")
    flips.write_check_outcomes(compared, "0" * 64, compose_custom_policy([UIDS]), b"FP")

    status = midi_benchmark_command.main(
        _flip_command(tmp_path, reference, compared, tmp_path / "out.json")
    )

    assert status == 1
    assert "Verdict: **failed**" in capsys.readouterr().out


def test_the_command_refuses_a_preset_and_an_option_together(tmp_path):
    with pytest.raises(SystemExit):
        midi_benchmark_command.main(
            [
                "run",
                "--source",
                str(tmp_path),
                "--answer-key",
                str(tmp_path / "key.db"),
                "--work",
                str(tmp_path / "work"),
                "--preset",
                "basic",
                "--option",
                UIDS,
            ]
        )
