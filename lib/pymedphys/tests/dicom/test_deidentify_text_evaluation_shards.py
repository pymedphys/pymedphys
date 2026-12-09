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

"""The text detector's evaluation measured in shards merges to the run
that one runner measures. Every value is invented."""

# The planning, record, and merge tests share the stand-in run's fixtures.
# pylint: disable = too-many-lines

import copy
import dataclasses
import functools
import json
import logging
import types
import warnings

import pytest

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from pymedphys._dicom.deidentify import diagnostics
from pymedphys._dicom.deidentify import text_evaluation as evaluation
from pymedphys._dicom.deidentify import text_evaluation_command as command
from pymedphys._dicom.deidentify import text_evaluation_shards as shards
from pymedphys._dicom.deidentify import text_evaluation_sources as sources
from pymedphys._dicom.deidentify.text_evaluation_cases import cases_report
from pymedphys._dicom.deidentify.text_evaluation_criteria import (
    CHOSEN_CRITERIA,
    assess,
)
from pymedphys._dicom.deidentify.text_evaluation_detector import (
    PostProcessing,
    input_shape,
)
from pymedphys._dicom.deidentify.text_evaluation_frames import EvaluationRefused
from pymedphys._dicom.deidentify.text_evaluation_idc import OPEN_COLLECTIONS
from pymedphys._dicom.deidentify import text_evaluation_parts as evaluation_parts
from pymedphys._dicom.deidentify.text_evaluation_parts import CasePart
from pymedphys._dicom.deidentify.text_evaluation_search import VARIANTS
from pymedphys._dicom.deidentify.text_evaluation_sources import (
    DicomCase,
    Skipped,
    SkippedFiles,
)

from ._text_evaluation_stand_ins import (
    SECRET,
    SHAPE,
    Raising,
    _frame,
    _settings,
    _text,
    box_detector,
)

SUBJECT = "SUBJECT^SECRET^0815"
_OPEN, _LICENCE = next(iter(OPEN_COLLECTIONS.items()))


@dataclasses.dataclass(frozen=True)
class Case:
    """A case whose frames are given, of a subject where one is given, and
    named by public identifiers where they are given."""

    collection: str
    case: str
    frames: tuple
    subject: str | None = None
    subject_namespace: str | None = None
    public: dict | None = None

    def read(self):
        yield from self.frames


def _texts(count, contrast):
    return tuple(
        _text(2 + 12 * row, 4, 6, 10 + 6 * row, font="f", contrast=contrast)
        for row in range(count)
    )


def _public(index):
    return {
        "collection_id": _OPEN,
        "series_instance_uid": f"1.2.826.0.1.3680043.2.1125.{index}",
        "licence": _LICENCE,
        "doi": "10.1234/invented",
    }


def _case(index, *, subject=None, public=None):
    frames = (
        _frame(case=f"{SECRET}/{index}", texts=_texts(index % 4, f"{index} sigma")),
        _frame(case=f"{SECRET}/{index}"),
    )
    return Case(
        "first" if index % 2 else "second",
        f"{SECRET}/{index}",
        frames,
        subject=subject,
        subject_namespace="shared" if subject else None,
        public=public,
    )


def _cases():
    """Cases of several subjects, some sharing one, across two namespaces,
    in both parts of the split, some named by public identifiers, with a
    case that raises and one skipped."""
    found = [
        _case(
            index,
            subject=f"{SUBJECT}/{index % 5}" if index % 3 else None,
            public=_public(index) if index % 4 == 1 else None,
        )
        for index in range(14)
    ]
    found.insert(6, Raising(case=f"{SECRET}/raising"))
    found.insert(9, SkippedFiles("first", f"{SECRET}/skipped", "not-asked-for", 3))
    return found


def _points():
    return (PostProcessing(), PostProcessing(box_threshold=0.7))


def _sharded(cases, settings, count):
    owners = shards.placement(shards.case_groups(cases), count)
    records = []
    for shard in range(count):
        positions = [place for place, owner in enumerate(owners) if owner == shard]
        run = evaluation.evaluate(
            [cases[place] for place in positions], box_detector, settings
        )
        record = shards.shard_record(
            run, positions, len(cases), shard=shard, shards=count, owners=owners
        )
        # Each record reaches the merge as JSON, as a runner's artefact.
        records.append(json.loads(json.dumps(record)))
    return records


@pytest.mark.parametrize("evaluated", ["tuning", "all"])
@pytest.mark.parametrize("count", [1, 2, 3, 7])
def test_a_run_in_shards_merges_to_the_run_on_one_runner(evaluated, count):
    cases = _cases()
    settings = _settings(points=_points(), evaluated=evaluated)
    whole = evaluation.evaluate(cases, box_detector, settings)
    merged = shards.merged(_sharded(cases, settings, count), settings)
    expected = evaluation.summarise(whole, replicates=200)
    found = evaluation.summary_of(
        merged.settings, merged.detector, merged.totals, replicates=200
    )
    assert json.dumps(found) == json.dumps(expected)
    report = cases_report(merged.named, withheld=merged.withheld)
    assert json.dumps(report) == json.dumps(cases_report(whole))
    assert len(report["cases"]) == 4
    assert assess(found, CHOSEN_CRITERIA) == assess(expected, CHOSEN_CRITERIA)


def test_a_shards_record_names_no_subject_or_case():
    cases = _cases()
    settings = _settings(points=_points())
    text = json.dumps(_sharded(cases, settings, 2))
    assert SECRET not in text
    assert SUBJECT not in text
    assert "shared" not in text


def test_a_record_gives_nothing_by_a_withheld_cases_place_or_subject():
    # Cases that the report withholds, moved among their places, which
    # renumbers their subjects, leave the record as it was. (Their subjects'
    # names choose their part of the split, which the summary counts.)
    cases = _cases()
    settings = _settings(points=_points())
    withheld = [
        place
        for place, each in enumerate(cases)
        if getattr(each, "public", None) is None
    ]
    moved = list(cases)
    for place, source in zip(withheld, [*withheld[3:], *withheld[:3]]):
        moved[place] = cases[source]
    assert shards.case_groups(moved) != shards.case_groups(cases)
    assert _sharded(moved, settings, 1) == _sharded(cases, settings, 1)


def test_a_subjects_cases_are_numbered_by_order_alone_and_kept_in_one_shard():
    cases = [
        Case("c", "a", (), subject="z"),
        Case("c", "b", ()),
        Case("c", "c", (), subject="z"),
        Case("d", "d", (), subject="z"),
        Case("d", "e", (), subject="z", subject_namespace="c"),
    ]
    groups = shards.case_groups(cases)
    # The subject "z" is one in collection c, another in d, and the first
    # again where d's case names c as where its subject is named.
    assert groups == (0, 1, 0, 2, 0)
    # Unweighted, "z" of c, with three cases, fills one shard, and the
    # other two subjects the other.
    assert shards.shard_positions(groups, 0, 2) == [0, 2, 4]
    assert shards.shard_positions(groups, 1, 2) == [1, 3]
    # The numbers follow from the order alone, not from what the subjects
    # are named.
    renamed = [
        each if each.subject is None else dataclasses.replace(each, subject="y")
        for each in cases
    ]
    assert shards.case_groups(renamed) == groups


def test_subjects_go_heaviest_first_to_the_least_loaded_shard():
    # Subjects 0 to 4 weigh 2, 9, 4, 4, and 3: 9 alone, then 4 and 4 apart,
    # then 3 and 2 onto the lighter of those, then the lighter again.
    groups = (0, 1, 2, 3, 4, 0)
    weights = (1, 9, 4, 4, 3, 1)
    found = [shards.shard_positions(groups, k, 3, weights) for k in range(3)]
    assert found == [[1], [2, 4], [0, 3, 5]]
    # A subject's cases stay together where placing each case on its own
    # would part them: its cases of 5 and 1 outweigh the other's 4.
    assert shards.shard_positions((0, 1, 0), 0, 2, (5, 4, 1)) == [0, 2]
    assert shards.shard_positions((0, 1, 0), 1, 2, (5, 4, 1)) == [1]
    # Every case is in exactly one shard, for any count of shards.
    for count in range(1, 8):
        places = [
            place
            for k in range(count)
            for place in shards.shard_positions(groups, k, count, weights)
        ]
        assert sorted(places) == list(range(len(groups)))


def test_a_shard_needs_each_cases_weight():
    with pytest.raises(EvaluationRefused, match="weight"):
        shards.shard_positions((0, 1), 0, 2, (1,))


def test_a_case_without_sizes_costs_a_unit_a_frame(tmp_path):
    multiframe = tmp_path / "multiframe.dcm"
    dataset = pydicom.Dataset()
    dataset.NumberOfFrames = 7
    dataset.SOPClassUID = "1.2.840.10008.5.1.4.1.1.7"
    dataset.SOPInstanceUID = "1.2.826.0.1.3680043.2.1125.7"
    dataset.file_meta = pydicom.dataset.FileMetaDataset()
    dataset.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    dataset.file_meta.MediaStorageSOPClassUID = dataset.SOPClassUID
    dataset.file_meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
    dataset.save_as(multiframe, enforce_file_format=True)
    other = tmp_path / "other.dcm"
    other.write_bytes(b"not DICOM")
    case = DicomCase("c", "case", (str(multiframe), str(other), str(tmp_path / "gone")))
    # Seven frames without rows or columns, one for the file that is not
    # DICOM, and one for the file that is missing, each a unit.
    assert shards.case_cost(case) == shards.CaseCost(9.0, 9, 1.0)
    # A case of no files to read costs nothing.
    assert shards.case_cost(
        SkippedFiles("c", "s", "not-asked-for", 3)
    ) == shards.CaseCost(0.0, 0, 0.0)


@pytest.mark.parametrize("shard, count", [(-1, 2), (2, 2), (0, 0)])
def test_a_shard_must_be_one_of_the_runs(shard, count):
    with pytest.raises(EvaluationRefused):
        shards.shard_positions((0, 1), shard, count)


def _records():
    cases = _cases()
    settings = _settings(points=_points())
    return _sharded(cases, settings, 3), settings


def test_a_merge_refuses_a_shard_missing_or_repeated():
    records, settings = _records()
    with pytest.raises(EvaluationRefused, match="each shard"):
        shards.merged(records[:2], settings)
    with pytest.raises(EvaluationRefused, match="each shard"):
        shards.merged([*records, records[0]], settings)
    with pytest.raises(EvaluationRefused, match="shards' records"):
        shards.merged([], settings)


def test_a_merge_refuses_records_of_another_run_or_settings():
    records, settings = _records()
    for key, value in (
        ("placement", "another"),
        ("detector", {"network": "other"}),
        ("shards", 4),
        ("cases", 99),
        ("run", {"variant": "other"}),
        ("settings", {}),
    ):
        changed = [dict(records[0], **{key: value}), *records[1:]]
        with pytest.raises(EvaluationRefused, match="one run"):
            shards.merged(changed, settings)
    other = _settings(points=(PostProcessing(),))
    with pytest.raises(EvaluationRefused, match="settings given"):
        shards.merged(records, other)
    labelled = [dict(records[0], format="another/1"), *records[1:]]
    with pytest.raises(EvaluationRefused, match="shard's record"):
        shards.merged(labelled, settings)
    with pytest.raises(EvaluationRefused, match="shard's record"):
        shards.merged([{"format": shards.SHARD_FORMAT}, *records[1:]], settings)
    broken = dict(records[0], totals={"tally": {}})
    with pytest.raises(EvaluationRefused, match="shard's record"):
        shards.merged([broken, *records[1:]], settings)


def test_a_merge_refuses_a_case_missing_or_held_twice():
    records, settings = _records()
    named = next(each for each in records if each["named"])
    others = [each for each in records if each is not named]
    for changed in (
        dict(named, named=named["named"][1:]),
        dict(named, named=[*named["named"], named["named"][0]]),
        dict(named, withheld=named["withheld"] + 1),
        dict(named, named=[dict(named["named"][0], place=99)]),
    ):
        with pytest.raises(EvaluationRefused, match="each case"):
            shards.merged([changed, *others], settings)


def test_a_record_needs_each_cases_place():
    cases = _cases()
    settings = _settings(points=_points())
    run = evaluation.evaluate(cases[:2], box_detector, settings)
    with pytest.raises(EvaluationRefused, match="place"):
        shards.shard_record(
            run, [0], len(cases), shard=0, shards=1, owners=[0] * len(cases)
        )


@dataclasses.dataclass(frozen=True)
class RaisingCase(Case):
    """A case whose reading raises after its frames."""

    def read(self):
        yield from self.frames
        raise ValueError(SECRET)


def _split_run_cases():
    """The run's cases, with two more that the report names and that are
    their subjects' only cases: one of five frames, and one whose reading
    raises after three."""
    found = _cases()
    found.append(
        Case(
            "first",
            f"{SECRET}/long",
            tuple(
                _frame(case=f"{SECRET}/long", number=n, texts=_texts(n % 3, "2 sigma"))
                for n in range(5)
            ),
            public=_public(50),
        )
    )
    found.insert(
        3,
        RaisingCase(
            "second",
            f"{SECRET}/raises",
            tuple(_frame(case=f"{SECRET}/raises", number=n) for n in range(3)),
            public=_public(51),
        ),
    )
    return found


def _split_sharded(cases, settings, count, parts):
    # Each case weighs one, over at least as many frames as it has parts.
    costs = [shards.CaseCost(1.0, 16, 1.0)] * len(cases)
    owners = shards.plan(shards.case_groups(cases), count, None, parts, costs=costs)
    records = []
    for shard in range(count):
        mine = [
            (place, part)
            for place, owned in enumerate(owners)
            for part, owner in enumerate(owned)
            if owner == shard
        ]
        run = evaluation.evaluate(
            [
                cases[place]
                if parts[place] == 1
                else CasePart(cases[place], part, parts[place])
                for place, part in mine
            ],
            box_detector,
            settings,
        )
        record = shards.shard_record(
            run,
            [place for place, _ in mine],
            len(cases),
            shard=shard,
            shards=count,
            owners=owners,
        )
        records.append(json.loads(json.dumps(record)))
    return records


def _split_parts(cases, settings, count):
    heads = [evaluation.case_head(each, settings) for each in cases]
    splittable = shards.splittable_cases(shards.case_groups(cases), heads)
    return [count if each else 1 for each in splittable]


def test_only_a_named_measured_case_alone_in_its_subject_may_be_split():
    cases = _split_run_cases()
    settings = _settings(points=_points())
    heads = [evaluation.case_head(each, settings) for each in cases]
    splittable = shards.splittable_cases(shards.case_groups(cases), heads)
    # Of the named cases, the 9th is alone in its subject, as are the two
    # added; the others share theirs.
    assert [each.case for each, split in zip(cases, splittable) if split] == [
        f"{SECRET}/raises",
        f"{SECRET}/9",
        f"{SECRET}/long",
    ]
    # A case that is not measured is not split.
    unmeasured = [dataclasses.replace(each, evaluated=False) for each in heads]
    assert not any(shards.splittable_cases(shards.case_groups(cases), unmeasured))


@pytest.mark.parametrize("evaluated", ["tuning", "all"])
@pytest.mark.parametrize("count, parts", [(2, 2), (3, 2), (3, 3), (4, 3)])
def test_a_run_with_cases_split_across_shards_merges_to_the_run_on_one_runner(
    evaluated, count, parts
):
    cases = _split_run_cases()
    settings = _settings(points=_points(), evaluated=evaluated)
    split = _split_parts(cases, settings, parts)
    assert sum(each > 1 for each in split) >= 1
    whole = evaluation.evaluate(cases, box_detector, settings)
    records = _split_sharded(cases, settings, count, split)
    assert any(record["parts"] for record in records)
    merged = shards.merged(records, settings)
    expected = evaluation.summarise(whole, replicates=200)
    found = evaluation.summary_of(
        merged.settings, merged.detector, merged.totals, replicates=200
    )
    assert json.dumps(found) == json.dumps(expected)
    report = cases_report(merged.named, withheld=merged.withheld)
    assert json.dumps(report) == json.dumps(cases_report(whole))
    text = json.dumps(records)
    assert SECRET not in text and SUBJECT not in text


def test_a_record_splits_no_case_that_the_report_withholds():
    cases = _cases()
    settings = _settings(points=_points())
    withheld = next(
        place
        for place, each in enumerate(cases)
        if isinstance(each, Case) and not each.public
    )
    run = evaluation.evaluate([CasePart(cases[withheld], 0, 2)], box_detector, settings)
    with pytest.raises(EvaluationRefused, match="names"):
        shards.shard_record(
            run, [withheld], len(cases), shard=0, shards=2, owners=[0] * len(cases)
        )


def test_a_merge_refuses_a_part_missing_repeated_or_of_another_case():
    cases = _split_run_cases()
    settings = _settings(points=_points())
    records = _split_sharded(cases, settings, 3, _split_parts(cases, settings, 2))
    holder = next(each for each in records if each["parts"])
    others = [each for each in records if each is not holder]
    first = holder["parts"][0]
    for changed, message in (
        (dict(holder, parts=holder["parts"][1:]), "each case"),
        (dict(holder, parts=[*holder["parts"], first]), "each case"),
        (
            dict(holder, parts=[dict(first, parts=3), *holder["parts"][1:]]),
            "each case|one run",
        ),
        (
            dict(holder, parts=[dict(first, collection="other"), *holder["parts"][1:]]),
            "one run",
        ),
        (
            dict(holder, parts=[dict(first, place=99), *holder["parts"][1:]]),
            "each case",
        ),
    ):
        with pytest.raises(EvaluationRefused, match=message):
            shards.merged([changed, *others], settings)


def test_a_split_case_s_parts_go_to_separate_shards():
    groups = (0, 1, 2, 3, 4, 0)
    weights = (1, 9, 4, 4, 3, 1)
    # With reading free, the 9 in three parts of 3: the 4s go first, to
    # shards 0 and 1, then the subject of 3 and the parts, each to the
    # lightest, so the parts are on all three shards, and last the subject
    # of 2 to shard 2.
    costs = [_cost(w, w, 1.0) for w in weights]
    split = (1, 3, 1, 1, 1, 1)
    found = shards.plan(groups, 3, weights, split, costs=costs, reread=0)
    assert sorted(found[1]) == [0, 1, 2]
    assert found == ((2,), (2, 0, 1), (0,), (1,), (2,), (2,))
    # Each part also reads the other parts' 6, at a quarter of measuring
    # them: 4.5 a part, so the parts go first, one a shard, then the 4s to
    # shards 0 and 1, the subject of 3 to shard 2, and the subject of 2 to
    # shard 2.
    assert shards.part_weights(9, costs[1], 3) == (4.5, 4.5, 4.5)
    found = shards.plan(groups, 3, weights, split, costs=costs)
    assert found == ((2,), (0, 1, 2), (0,), (1,), (2,), (2,))
    with pytest.raises(EvaluationRefused, match="part"):
        shards.plan(groups, 3, weights, (1, 0, 1, 1, 1, 1), costs=costs)
    # A split case's parts are weighed by its cost.
    with pytest.raises(EvaluationRefused, match="cost"):
        shards.plan(groups, 3, weights, split)


def _cost(units, frames, largest):
    return shards.CaseCost(units, frames, largest)


GROUPS5 = tuple(range(5))


def test_a_case_is_split_only_where_one_runner_cannot_measure_it_in_its_share():
    weights = (40, 10, 10, 10, 10)
    costs = [_cost(w, w, 1.0) for w in weights]
    # Sixteen frames of 2.5 units each, too large to share.
    large = [_cost(40, 16, 2.5), *costs[1:]]
    every = [True] * 5
    # A case whose frames a runner's workers may share is never split,
    # however heavy: all of one runner's workers measure it.
    assert (
        shards.parts_of(GROUPS5, weights, costs, every, shards=4, workers=4) == (1,) * 5
    )
    # Its frames too large to share, one process takes it, so it is split
    # to the larger of a worker's share, 80 over 4 shards and 4 workers, 5,
    # and the large work over the shards, 10: four parts, each of 17.5 with
    # its reads, against 40 whole.
    assert shards.parts_of(GROUPS5, weights, large, every, shards=4, workers=4) == (
        4,
        1,
        1,
        1,
        1,
    )
    assert (
        shards.parts_of(GROUPS5, weights, large, every, shards=16, workers=4)[0] == 16
    )
    # With one worker a shard, its share is 20: two parts. At 16 shards,
    # the large work over the shards is 2.5: as many parts as shards.
    assert shards.parts_of(GROUPS5, weights, large, every, shards=4, workers=1)[0] == 2
    # A case no heavier than a worker's share is whole: here 40 of 80 on
    # two shards and one worker.
    assert shards.parts_of(GROUPS5, weights, large, every, shards=2, workers=1)[0] == 1
    # Not splittable, it is whole.
    assert (
        shards.parts_of(
            GROUPS5, weights, large, [False, *every[1:]], shards=4, workers=4
        )
        == (1,) * 5
    )
    # No more parts than frames, and none of a case of one frame.
    few = [_cost(40, 3, 40 / 3), *costs[1:]]
    assert shards.parts_of(GROUPS5, weights, few, every, shards=16, workers=4)[0] == 3
    one = [_cost(40, 1, 40.0), *costs[1:]]
    assert shards.parts_of(GROUPS5, weights, one, every, shards=16, workers=4)[0] == 1
    # Each case needs its weight, its cost, and whether it may be split.
    with pytest.raises(EvaluationRefused):
        shards.parts_of(GROUPS5, weights, costs[:2], every, shards=4, workers=4)


def test_a_plan_is_simulated_only_once_there_is_a_split_to_try(monkeypatch):
    weights = (40, 10, 10, 10, 10)
    costs = [_cost(w, w, 1.0) for w in weights]
    large = [_cost(40, 16, 2.5), *costs[1:]]
    every = [True] * 5
    calls = []
    simulated = shards.predicted_slowest

    def counted(*args, **kwargs):
        calls.append(tuple(args[3]))
        return simulated(*args, **kwargs)

    monkeypatch.setattr(shards, "predicted_slowest", counted)
    # No case large, none large and splittable, or none heavier than the
    # target: nothing is simulated.
    assert shards.parts_of(GROUPS5, weights, costs, every, shards=4, workers=4) == (
        (1,) * 5
    )
    assert (
        shards.parts_of(GROUPS5, weights, large, [False] * 5, shards=4, workers=4)
        == (1,) * 5
    )
    assert shards.parts_of(GROUPS5, weights, large, every, shards=2, workers=1)[0] == 1
    assert not calls
    # A split to try: the plan whole, then the split.
    assert shards.parts_of(GROUPS5, weights, large, every, shards=4, workers=4)[0] == 4
    assert calls == [(1,) * 5, (4, 1, 1, 1, 1)]


@pytest.mark.timeout(60)
def test_a_split_is_judged_in_bounded_time_whatever_a_header_s_frame_count(
    monkeypatch,
):
    # A header's frame count is not checked against its file before the
    # plan: a shared case's frames are simulated in at most a fixed number
    # of equal tasks, so the estimate is that of so many frames.
    many = 10**12
    weights = (64.0, 8.0, 8.0, 8.0)
    alone = (True,) * 4
    not_parts = (False,) * 4
    cap = evaluation_parts.SCHEDULED_FRAMES
    assert evaluation_parts.scheduled_time(
        weights, (many, 1, 1, 1), alone, not_parts, workers=4
    ) == evaluation_parts.scheduled_time(
        weights, (cap, 1, 1, 1), alone, not_parts, workers=4
    )
    # Fewer frames than that are given one a task, as before.
    monkeypatch.setattr(evaluation_parts, "SCHEDULED_FRAMES", 2)
    assert evaluation_parts.scheduled_time(
        weights, (many, 1, 1, 1), alone, not_parts, workers=4
    ) == evaluation_parts.scheduled_time(
        weights, (2, 1, 1, 1), alone, not_parts, workers=4
    )
    monkeypatch.undo()
    # And a split trial, beside a shared case whose header claims as many
    # frames, is judged as promptly.
    plan_weights = (40, 30, 10, 10, 10)
    costs = [
        _cost(40, 16, 2.5),
        _cost(30, many, 1.0),
        *(_cost(w, w, 1.0) for w in plan_weights[2:]),
    ]
    assert (
        shards.parts_of(GROUPS5, plan_weights, costs, [True] * 5, shards=4, workers=4)[
            0
        ]
        == 4
    )


def test_no_case_is_split_where_splitting_would_shorten_no_runner():
    # Four large cases alike on four shards of four workers: each runner
    # measures its large work in one process, so one case a shard is as
    # quick as any split, which would only add reads.
    big = _cost(60 * 7.74, 60, 7.74)
    weights = (big.units,) * 4
    assert (
        shards.parts_of(range(4), weights, [big] * 4, [True] * 4, shards=4, workers=4)
        == (1,) * 4
    )
    # A large case that may not be split, heavier than one that may, leaves
    # that one whole: its runner is the slowest however the other is split.
    costs = [_cost(40, 16, 2.5), _cost(50, 20, 2.5)]
    assert shards.parts_of(
        (0, 1), (40, 50), costs, [True, False], shards=4, workers=4
    ) == (
        1,
        1,
    )
    # Lighter than that, it is split.
    assert shards.parts_of(
        (0, 1),
        (40, 15),
        [costs[0], _cost(15, 6, 2.5)],
        [True, False],
        shards=4,
        workers=4,
    ) == (3, 1)


def test_a_case_stays_whole_where_a_subject_s_large_work_is_no_lighter():
    # Two large cases of 90 in one subject, which stays whole and so is
    # measured by one process, and a large singleton of 120: the subject's
    # 180 is the floor, so the singleton is whole, as splitting it would
    # leave the slowest shard at 180 and add its parts' reads.
    groups = (0, 0, 1)
    weights = (90, 90, 120)
    costs = [_cost(90, 10, 9.0), _cost(90, 10, 9.0), _cost(120, 40, 3.0)]
    heads = [True, True, True]
    large = [True] * 3
    assert shards.parts_of(groups, weights, costs, heads, shards=4, workers=4) == (
        1,
        1,
        1,
    )
    # Whole, the shards' work is 180, 120, 0, and 0; split in two, 180,
    # 75, 75, and 0: no lighter.
    assert (
        shards.predicted_slowest(
            groups, 4, weights, (1, 1, 1), large, workers=4, costs=costs
        )
        == 180
    )
    assert (
        shards.predicted_slowest(
            groups, 4, weights, (1, 1, 2), large, workers=4, costs=costs
        )
        == 180
    )
    # The subject's cases as two subjects, the floor falls to 90, and the
    # singleton is split in two, of 75 each with its reads: the slowest
    # shard is then one of 90, against 120 whole.
    apart = (0, 1, 2)
    assert shards.parts_of(apart, weights, costs, heads, shards=4, workers=4) == (
        1,
        1,
        2,
    )


def test_a_case_stays_whole_where_its_parts_would_join_a_heavier_shard():
    # A large singleton of 40 above the target of 37.5, the large work over
    # two shards, would be split in two, of 25 each with its reads; but one
    # part must share a shard with the subject of 35, two cases that stay
    # whole, giving 60 against 40 whole.
    groups = (0, 1, 1)
    weights = (40, 20, 15)
    costs = [_cost(40, 2, 20.0), _cost(20, 2, 10.0), _cost(15, 2, 7.5)]
    splittable = [True, False, False]
    large = [True] * 3
    assert shards.parts_of(groups, weights, costs, splittable, shards=2, workers=4) == (
        1,
        1,
        1,
    )
    assert (
        shards.predicted_slowest(
            groups, 2, weights, (2, 1, 1), large, workers=4, costs=costs
        )
        == 60
    )


def test_a_part_is_weighed_by_the_frames_it_measures():
    # A case of three frames of four units in two parts: part 0 measures
    # frames 0 and 2 and reads frame 1, 8 and 1; part 1 measures frame 1
    # and reads the others, 4 and 2. A frame weighs no more than the
    # largest, nor a part's frames more than the case.
    three = _cost(12, 3, 4.0)
    assert shards.part_weights(12, three, 2) == (9.0, 6.0)
    assert shards.part_weights(12, _cost(12, 3, 10.0), 2) == (14.5, 13.0)
    with pytest.raises(EvaluationRefused, match="frames"):
        shards.part_weights(12, three, 4)
    # With one large case of one frame beside it on two shards, it is split:
    # the single frame joins part 1, giving 10 against 12 whole.
    one = _cost(4, 1, 4.0)
    assert shards.parts_of(
        (0, 1), (12, 4), [three, one], [True, True], shards=2, workers=4
    ) == (2, 1)
    assert shards.plan(
        (0, 1), 2, (12, 4), (2, 1), (True, True), costs=[three, one]
    ) == ((0, 1), (1,))
    # With two such cases, one joins part 0, giving 13 against 12 whole, so
    # it is whole; an even share, 7.5 a part, would have put both parts at
    # 11.5 and split it.
    groups = (0, 1, 2)
    weights = (12, 4, 4)
    costs = [three, one, one]
    large = (True,) * 3
    assert shards.parts_of(groups, weights, costs, [True] * 3, shards=2, workers=4) == (
        1,
        1,
        1,
    )
    assert (
        shards.predicted_slowest(
            groups, 2, weights, (2, 1, 1), large, workers=4, costs=costs
        )
        == 13
    )


def test_a_split_counts_the_workers_left_to_share_frames():
    # A large case of eight four-unit frames and a shareable case of 104
    # one-unit frames on two shards of four workers. Whole, the shards take
    # 32 in one process and 104 over four workers, 26. Split, a part of 20
    # joins the shareable case, whose frames only the three other workers
    # may take: 104 frames over three, 35, against 32 whole, so it is
    # whole, though its shard's weight over four workers is only 31.
    groups = (0, 1)
    weights = (32, 104)
    costs = [_cost(32, 8, 4.0), _cost(104, 104, 1.0)]
    large = (True, False)
    assert shards.parts_of(
        groups, weights, costs, [True, True], shards=2, workers=4
    ) == (
        1,
        1,
    )
    assert (
        shards.predicted_slowest(
            groups, 2, weights, (1, 1), large, workers=4, costs=costs
        )
        == 32
    )
    assert (
        shards.predicted_slowest(
            groups, 2, weights, (2, 1), large, workers=4, costs=costs
        )
        == 35
    )
    # Shareable cases no heavier than a share of the three other workers
    # are measured whole: three at once, and the fourth after the first.
    light = (0, 1, 2, 3, 4)
    assert (
        shards.predicted_slowest(
            light,
            1,
            (32, 10, 10, 10, 10),
            (1,) * 5,
            (True,) + (False,) * 4,
            workers=4,
            costs=[costs[0]] + [_cost(10, 10, 1.0)] * 4,
        )
        == 32
    )


def test_a_split_is_judged_by_the_runner_s_own_schedule():
    # A large case of four four-unit frames, and a subject of four shareable
    # cases of 15, 10, 10, and 9, on two shards of four workers. Whole, the
    # shards take 16 in one process and 44 over four workers. Split in two
    # parts of 10 with their reads, one joins the subject: the lane takes
    # it, and the three other workers, whose share is 54 over three, share
    # no case, so take the cases of 15, 10, and 10 whole, the 9 queued
    # behind them, which ends at 19. So the case is whole.
    groups = (0, 1, 1, 1, 1)
    weights = (16, 15, 10, 10, 9)
    costs = [_cost(16, 4, 4.0)] + [_cost(w, w, 1.0) for w in weights[1:]]
    large = (True,) + (False,) * 4
    every = [True] * 5
    assert (
        shards.parts_of(groups, weights, costs, every, shards=2, workers=4) == (1,) * 5
    )
    whole = shards.predicted_slowest(
        groups, 2, weights, (1,) * 5, large, workers=4, costs=costs
    )
    split = shards.predicted_slowest(
        groups, 2, weights, (2, 1, 1, 1, 1), large, workers=4, costs=costs
    )
    assert (whole, split) == (16, 19)
    assert (
        evaluation_parts.scheduled_time(
            (10, 15, 10, 10, 9),
            (1, 15, 10, 10, 9),
            (False, True, True, True, True),
            (True, False, False, False, False),
            workers=4,
        )
        == 19
    )
    # Alone on its runner, the cases of 15, 10, 10, and 9 are 44 over four
    # workers, whose share, 11, the case of 15 exceeds: its frames are
    # shared, and the runner ends at 11.
    assert (
        evaluation_parts.scheduled_time(
            (15, 10, 10, 9), (15, 10, 10, 9), (True,) * 4, (False,) * 4, workers=4
        )
        == 11
    )
    # One worker measures every case, one after another.
    assert (
        evaluation_parts.scheduled_time(
            (10, 15), (1, 15), (False, True), (True, False), workers=1
        )
        == 25
    )


def test_a_split_allows_for_its_parts_reads():
    # A large case of 40 and one of 22 on three shards of one worker: in
    # two parts of 25, with reads at a quarter, or of 20 with reads free,
    # it lightens the slowest shard from 40, so it is split; where reading
    # costs as much as measuring, each part weighs 40, and it is whole.
    weights = (40, 22)
    costs = [_cost(40, 4, 10.0), _cost(22, 2, 11.0)]
    splittable = [True, False]
    for reread in (0, shards.REREAD):
        assert shards.parts_of(
            (0, 1), weights, costs, splittable, shards=3, workers=1, reread=reread
        ) == (2, 1)
    assert shards.part_weights(40, costs[0], 2, 1.0) == (40, 40)
    assert shards.parts_of(
        (0, 1), weights, costs, splittable, shards=3, workers=1, reread=1.0
    ) == (1, 1)
    with pytest.raises(EvaluationRefused, match="reread"):
        shards.plan((0, 1), 3, weights, (2, 1), reread=1.5)


def test_a_runner_s_large_work_is_spread_before_its_weight():
    # The subject of 55 takes shard 0; the large case of 50 then takes
    # shard 1, the lighter; and the large case of 40 goes to shard 0,
    # though heavier, since shard 1 already holds large work.
    found = shards.plan((0, 1, 2), 2, (50, 40, 55), None, (True, True, False))
    assert found == ((1,), (0,), (0,))
    assert shards.plan((0, 1, 2), 2, (50, 40, 55)) == ((1,), (1,), (0,))


def test_a_case_read_as_converted_is_never_split():
    cases = _split_run_cases()
    settings = _settings(points=_points())
    heads = [evaluation.case_head(each, settings) for each in cases]
    groups = shards.case_groups(cases)
    plain = shards.splittable_cases(groups, heads, cases)
    assert any(plain)
    converted = [types.SimpleNamespace(converted=True) for _ in cases]
    assert not any(shards.splittable_cases(groups, heads, converted))


def test_a_split_case_s_parts_go_to_separate_shards_whatever_the_loads():
    # Three subjects of 39 take three shards; the four parts of 10 would
    # each go to the fourth, the lightest, if they could share it.
    weights = (40, 39, 39, 39)
    costs = [_cost(w, 4, w / 4) for w in weights]
    found = shards.plan((0, 1, 2, 3), 4, weights, (4, 1, 1, 1), costs=costs)
    assert sorted(found[0]) == [0, 1, 2, 3]
    assert found[1:] == ((0,), (1,), (2,))
    with pytest.raises(EvaluationRefused, match="parts than shards"):
        shards.plan((0, 1, 2, 3), 3, weights, (4, 1, 1, 1), costs=costs)


def test_a_cases_cost_is_its_frames_network_input(tmp_path):
    def saved(name, rows, columns, frames):
        dataset = pydicom.Dataset()
        dataset.NumberOfFrames = frames
        dataset.Rows = rows
        dataset.Columns = columns
        dataset.PixelSpacing = [2.0, 2.0]
        dataset.SOPClassUID = "1.2.840.10008.5.1.4.1.1.7"
        dataset.SOPInstanceUID = f"1.2.826.0.1.3680043.2.1125.{rows}"
        dataset.file_meta = pydicom.dataset.FileMetaDataset()
        dataset.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
        dataset.file_meta.MediaStorageSOPClassUID = dataset.SOPClassUID
        dataset.file_meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
        path = tmp_path / name
        dataset.save_as(path, enforce_file_format=True)
        return str(path)

    # A 512 by 512 frame is one unit, scaled up to 736 by 736 as every frame
    # of that size; one of 2048 by 2048 is neither scaled up nor down, and
    # so is (2048 / 736) squared units, about 7.7.
    slices = saved("slices.dcm", 512, 512, 3)
    large = saved("large.dcm", 2048, 2048, 2)
    each = (2048 / 736) ** 2
    cost = shards.case_cost(DicomCase("c", "case", (slices, large)))
    assert cost.frames == 5
    assert cost.units == pytest.approx(3 + 2 * each)
    assert cost.largest == pytest.approx(each)
    assert not shards.shareable(cost)
    assert shards.shareable(shards.case_cost(DicomCase("c", "case", (slices,))))
    # Under a variant that scales by millimetres, a 512 by 512 frame of 2 mm
    # pixels is measured at 0.5 mm, 2048 by 2048, so may not be shared.
    by_millimetres = functools.partial(
        input_shape, variant=VARIANTS["input at 0.5 mm"], fixed=None
    )
    scaled = shards.case_cost(DicomCase("c", "case", (slices,)), by_millimetres)
    assert scaled.units == pytest.approx(3 * each)
    assert not shards.shareable(scaled)
    # The command sizes as the run's detector does, a model's fixed input
    # shape before any variant's.
    variant = VARIANTS["input at 0.5 mm"]
    model = types.SimpleNamespace(network_input=types.SimpleNamespace(fixed_shape=None))
    sizing = command.detector_sizing(functools.partial(object, variant, model))
    assert sizing((512, 512), 2.0) == (2048, 2048)
    assert sizing((512, 512), None) == (736, 736)
    model.network_input.fixed_shape = (960, 960)
    assert command.detector_sizing(functools.partial(object, variant, model))(
        (512, 512), 2.0
    ) == (960, 960)


def test_a_split_case_raises_where_its_earliest_part_raised():
    cases = _split_run_cases()
    settings = _settings(points=_points())
    records = _split_sharded(cases, settings, 3, _split_parts(cases, settings, 2))
    place = next(
        place for place, each in enumerate(cases) if each.case == f"{SECRET}/long"
    )
    # Each raised measuring an item, part 0 the fourth and part 1 the
    # third, so each read up to and including it.
    sites = {0: (7, "LaterError at a"), 1: (5, "EarlierError at b")}
    for record in records:
        for each in record["parts"]:
            if each["place"] == place:
                each["raised_at"], each["crashed"] = sites[each["part"]]
                read = each["raised_at"] // 2 + 1
                each["stream"] = ",".join(each["stream"].split(",")[:read])
    merged = shards.merged(records, settings)
    found = merged.named.results
    named = [p for p, each in enumerate(cases) if getattr(each, "public", None)]
    result = found[named.index(place)]
    assert result.crashed == "EarlierError at b"
    assert not result.tally.texts
    assert merged.totals.collections["first"]["crashed"]["EarlierError at b"] == 1


def test_a_merge_refuses_parts_that_disagree_on_a_read_that_raised():
    cases = _split_run_cases()
    settings = _settings(points=_points())
    place = next(
        place for place, each in enumerate(cases) if each.case == f"{SECRET}/long"
    )
    records = _split_sharded(cases, settings, 2, _split_parts(cases, settings, 2))
    entries = {
        each["part"]: each
        for record in records
        for each in record["parts"]
        if each["place"] == place
    }
    tokens = entries[0]["stream"].split(",")
    assert len(tokens) >= 3

    def merged(*outcomes):
        found = copy.deepcopy(records)
        for record in found:
            for each in record["parts"]:
                if each["place"] == place:
                    raised, read = outcomes[each["part"]]
                    each["raised_at"] = raised
                    each["crashed"] = None if raised is None else "MemoryError at a"
                    each["stream"] = ",".join(tokens[:read])
        return shards.merged(found, settings)

    def crashed(merge):
        named = [p for p, each in enumerate(cases) if getattr(each, "public", None)]
        return merge.named.results[named.index(place)].crashed

    # Part 0 raised reading the second item, at 2, having read one; part 1
    # read every item, or found the case ended after the first, or raised
    # reading the third, having read the second: each is refused.
    for other in ((None, len(tokens)), (None, 1), (4, 2)):
        with pytest.raises(EvaluationRefused, match="read it differently"):
            merged((2, 1), other)
    # Both raised reading the second item: the case raised there.
    assert crashed(merged((2, 1), (2, 1))) == "MemoryError at a"
    # Part 0 raised measuring the first item, at 1, having read it, so
    # stopped reading; part 1 read on: the case raised there.
    assert crashed(merged((1, 1), (None, len(tokens)))) == "MemoryError at a"
    # A part that raised reading an item must have read those before alone.
    with pytest.raises(EvaluationRefused, match="read it differently"):
        merged((2, 2), (None, len(tokens)))


def test_a_merge_refuses_the_parts_of_a_case_read_differently():
    # One shard's copy of the long case cannot read its second and third
    # frames, a two-frame instance, which it skips; the other's reads all.
    cases = _split_run_cases()
    settings = _settings(points=_points())
    place = next(
        place for place, each in enumerate(cases) if each.case == f"{SECRET}/long"
    )
    long = cases[place]
    damaged = list(cases)
    damaged[place] = dataclasses.replace(
        long,
        frames=(long.frames[0], Skipped("unreadable"), *long.frames[3:]),
    )
    split = _split_parts(cases, settings, 2)
    whole = _split_sharded(cases, settings, 2, split)
    other = _split_sharded(damaged, settings, 2, split)
    holder = next(
        shard
        for shard, record in enumerate(whole)
        if any(each["place"] == place and each["part"] == 1 for each in record["parts"])
    )
    mixed = [other[shard] if shard == holder else whole[shard] for shard in range(2)]
    # Each copy alone merges; the two together do not.
    shards.merged(whole, settings)
    shards.merged(other, settings)
    with pytest.raises(EvaluationRefused, match="read it differently"):
        shards.merged(mixed, settings)


def test_a_merge_refuses_parts_that_read_other_images_in_streams_alike():
    # Of five slices, one copy cannot read the first and the other the
    # last; each gives the skip first and numbers the rest from 0, as
    # conversion does, so their items' kinds and numbers are alike.
    cases = _split_run_cases()
    settings = _settings(points=_points())
    place = next(
        place for place, each in enumerate(cases) if each.case == f"{SECRET}/long"
    )
    long = cases[place]
    slices = [
        _frame(np.full(SHAPE, 900 + 50 * n, np.uint16), case=long.case, number=n)
        for n in range(5)
    ]

    def without(missing):
        kept = [each for n, each in enumerate(slices) if n != missing]
        frames = [dataclasses.replace(each, number=n) for n, each in enumerate(kept)]
        found = list(cases)
        found[place] = dataclasses.replace(
            long, frames=(Skipped("no-pixel-data"), *frames)
        )
        return found

    first, last = without(0), without(4)
    split = _split_parts(cases, settings, 2)
    one = _split_sharded(first, settings, 2, split)
    other = _split_sharded(last, settings, 2, split)
    holder = next(
        shard
        for shard, record in enumerate(one)
        if any(each["place"] == place and each["part"] == 1 for each in record["parts"])
    )
    mixed = [other[shard] if shard == holder else one[shard] for shard in range(2)]
    shards.merged(one, settings)
    shards.merged(other, settings)
    with pytest.raises(EvaluationRefused, match="read it differently"):
        shards.merged(mixed, settings)


def _enhanced(path, frames, per_frame, shared=None, *, declared=None):
    """An enhanced CT header of 512 by 512 frames, without pixels: the
    per-frame Pixel Spacing of each frame listed, and the shared one."""
    dataset = pydicom.Dataset()
    dataset.NumberOfFrames = frames if declared is None else declared
    dataset.Rows = 512
    dataset.Columns = 512
    dataset.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2.1"
    dataset.SOPInstanceUID = "1.2.826.0.1.3680043.2.1125.99"

    def group(spacing):
        item = pydicom.Dataset()
        measures = pydicom.Dataset()
        measures.PixelSpacing = [spacing, spacing]
        item.PixelMeasuresSequence = [measures]
        return item

    dataset.PerFrameFunctionalGroupsSequence = [
        group(each) if each is not None else pydicom.Dataset() for each in per_frame
    ]
    if shared is not None:
        dataset.SharedFunctionalGroupsSequence = [group(shared)]
    dataset.file_meta = pydicom.dataset.FileMetaDataset()
    dataset.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    dataset.file_meta.MediaStorageSOPClassUID = dataset.SOPClassUID
    dataset.file_meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
    dataset.save_as(path, enforce_file_format=True)
    return dataset


def test_a_cost_redacts_what_pydicom_reports_of_a_header(tmp_path, caplog):
    # A frame's Pixel Spacing holds an invented value that is no number,
    # which pydicom reports as it reads the header; the report never
    # gives the value or the path, and the frame is costed at the default
    # sizing, as the reader would size it.
    path = tmp_path / f"{SECRET}.dcm"
    _enhanced(path, 2, [1.0, 1.0])
    stored = path.read_bytes()
    assert stored.count(b"DS\x08\x001.0\\1.0 ") == 2
    path.write_bytes(
        stored.replace(b"DS\x08\x001.0\\1.0 ", b"DS\x08\x00" + b"VALUE\\9 ", 1)
    )
    caplog.set_level(logging.DEBUG, logger="pydicom")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        cost = shards.case_cost(DicomCase("c", "case", (str(path),)))
    assert cost == shards.CaseCost(2.0, 2, 1.0)
    assert caplog.records
    for record in caplog.records:
        assert record.getMessage() == diagnostics.SUMMARY
    assert "VALUE" not in caplog.text and SECRET not in caplog.text


def test_a_cost_of_a_header_whose_rows_are_unreadable_quotes_nothing(tmp_path, caplog):
    # Rows holds an invented value that is no number: pydicom warns as the
    # value is taken, and the file is costed as unreadable, with the warning
    # redacted, or, where warnings are raised as errors, unread.
    path = tmp_path / f"{SECRET}.dcm"
    _enhanced(path, 2, [1.0, 1.0])
    stored = path.read_bytes()
    rows = b"\x28\x00\x10\x00US\x02\x00\x00\x02"
    assert stored.count(rows) == 1
    path.write_bytes(stored.replace(rows, b"\x28\x00\x10\x00IS\x02\x00ZQ"))
    caplog.set_level(logging.DEBUG, logger="pydicom")
    case = DicomCase("c", "case", (str(path),))
    with warnings.catch_warnings(record=True) as shown:
        warnings.simplefilter("always")
        assert shards.case_cost(case) == shards.CaseCost(1.0, 1, 1.0)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert shards.case_cost(case) == shards.CaseCost(1.0, 1, 1.0)
    for text in [str(each.message) for each in shown] + [caplog.text]:
        assert "ZQ" not in text and SECRET not in text


@pytest.mark.parametrize(
    "element",
    [b"\x28\x00\x10\x00US\x02\x00\x00\x02", b"\x28\x00\x08\x00IS\x02\x002 "],
)
def test_a_cost_of_a_header_whose_dimension_is_not_finite_is_one_unit(
    tmp_path, element
):
    # Rows, or Number of Frames, holds an invented value that is not
    # finite: the file is costed as unreadable, for the reader to skip.
    path = tmp_path / "enhanced.dcm"
    _enhanced(path, 2, [1.0, 1.0])
    stored = path.read_bytes()
    assert stored.count(element) == 1
    path.write_bytes(stored.replace(element, element[:4] + b"DS\x04\x00inf "))
    case = DicomCase("c", "case", (str(path),))
    assert shards.case_cost(case) == shards.CaseCost(1.0, 1, 1.0)


def test_a_cost_reads_each_frames_spacing_as_the_reader_does(tmp_path):
    by_millimetres = functools.partial(
        input_shape, variant=VARIANTS["input at 0.5 mm"], fixed=None
    )
    path = tmp_path / "enhanced.dcm"
    # Five frames: two of 2 mm, one listed without Pixel Measures and two
    # not listed, all three at the shared 1 mm.
    dataset = _enhanced(path, 5, [2.0, None, 2.0], shared=1.0)
    listed, rest = sources.frame_spacings(dataset)
    assert [*listed, rest, rest] == [
        sources.frame_spacing(dataset, index) for index in range(5)
    ]
    assert [*listed, rest] == [2.0, 1.0, 2.0, 1.0]
    cost = shards.case_cost(DicomCase("c", "case", (str(path),)), by_millimetres)
    # 2 mm at 0.5 mm is 2048 by 2048; 1 mm, 1024 by 1024.
    big, small = (2048 / 736) ** 2, (1024 / 736) ** 2
    assert cost.frames == 5
    assert cost.units == pytest.approx(2 * big + 3 * small)
    assert cost.largest == pytest.approx(big)


def test_a_cost_counts_no_more_frames_than_the_file_could_hold(tmp_path):
    path = tmp_path / "declared.dcm"
    _enhanced(path, 2, [1.0, 1.0], declared=2**31 - 1)
    cost = shards.case_cost(DicomCase("c", "case", (str(path),)))
    assert cost.frames == path.stat().st_size
    assert cost.units == pytest.approx(cost.frames)
