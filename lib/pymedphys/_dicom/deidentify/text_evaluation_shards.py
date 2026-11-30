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

"""The text detector's evaluation (D-056) split across runners in shards,
whose records merge into the run that one runner would have measured.

A run's cases are listed in a fixed order, and each case's subject
(:func:`~.text_evaluation.subject_of`, within its namespace,
:func:`~.text_evaluation.namespace_of`) is numbered by where it first
appears in that list (:func:`case_groups`). Each subject goes to one
shard, so that its cases, which the bootstrap resamples together, are
measured together: the subjects are taken from the heaviest down, by the
network input of the frames that their cases' files hold
(:func:`case_cost`), each to the shard least loaded so far (:func:`plan`),
so that the shards' measurements take about as long as each other. The
frames are read from the files' headers alone, which every shard reads
alike, so every shard of a run places every subject in the same shard;
each record carries a digest of the whole placement, which :func:`merged`
checks is the same in every record, so that shards that placed the cases
differently, and might have measured a case twice and another not at all,
are never merged.

A case whose frames a runner's workers may not share may be split into
parts on different shards (:class:`~.text_evaluation_parts.CasePart`),
each measuring every ``parts``-th of the items its reader yields, where
the plan estimates that the slowest shard then finishes earlier
(:func:`parts_of`), with the headers' frame counts standing in for those
items; but only a
case that the per-case report names, that is its subject's only case, and
that is read as stored (:func:`splittable_cases`), so that its parts'
clusters are its subject's. A record gives each part's counts by its
case's place, as the report gives the case's, with fingerprints of the
items it read, for checking that the parts read alike, and :func:`merged`
refuses parts that read the case differently and adds the others into the
case before the totals, so that the merged run is the one that one runner
measures: shown with stand-in detectors. With the PP-OCRv6 medium model
on the tuning part, a run split across 16 shards (46351143062, at
f431b8e9) merged to result files byte-identical to those of a run of
whole cases on 8 shards (46149123271, at dee1f262), each case on one
runner: a comparison of split with whole cases, not with one process.

A shard's record (:func:`shard_record`, labelled :data:`SHARD_FORMAT`)
holds what :func:`~.text_evaluation.summary_of` and
:func:`~.text_evaluation_cases.cases_report` read, and no subject or
path. Of the cases that the per-case report names
(:func:`~.text_evaluation_cases.reported`), it gives each one's place in
the list, its counts, and the public identifiers the report gives it, and
of a part, the fingerprints of the items it read, which only check that
the parts read alike; since a fingerprint could confirm a guessed item,
a record stays in plain text only on its runner, and the workflow
encrypts it before upload. Of every other
case, which the report only counts as withheld, it gives nothing case by
case: only the shard's totals (:class:`~.text_evaluation.Totals`), its
subjects' clusters among them, each table in the order of its own keys and
the clusters in the order of their own counts, and the number withheld; so
nothing in it follows from such a case's place in the list or its
subject, and reordering or renaming those cases leaves the record as it
is. The bootstrap takes no order from its clusters, so the summary of the
merged totals is the one that measuring every case on one runner gives.
:func:`merged` checks that the records are of one run and hold every case
once.
"""

from __future__ import annotations

import collections
import dataclasses
import hashlib
import json
import math
import pathlib
import struct
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from pymedphys._imports import pydicom

from .text_evaluation import (
    SPLITS,
    CaseResult,
    Evaluation,
    EvaluationSettings,
    Tally,
    Totals,
    namespace_of,
    subject_of,
    totals,
)
from .diagnostics import redacted_diagnostics
from .text_detection import DetectionParameters, network_shape
from .text_evaluation_cases import reported
from .text_evaluation_converted import ConvertedCase
from .text_evaluation_frames import EvaluationRefused
from .text_evaluation_idc import IdcSeriesCase
from .text_evaluation_parts import LARGE_FRAME, read_as_converted, scheduled_time
from .text_evaluation_sources import DicomCase, frame_spacings

SHARD_FORMAT = "pymedphys-deid-text-detector-shard/3"

# The network input of a 512 by 512 slice, at the detector's own scaling:
# one unit of a case's cost.
_UNIT = math.prod(network_shape((512, 512), DetectionParameters()))


@dataclasses.dataclass(frozen=True)
class CaseCost:
    """About how much a case takes to measure, from its files' headers.

    Attributes
    ----------
    units : float
        Its frames' network input, in units of a 512 by 512 slice's; a
        frame of unknown size, or a file that is not DICOM, one unit.
    frames : int
    largest : float
        Its largest frame's units.
    """

    units: float
    frames: int
    largest: float


@dataclasses.dataclass
class Merged:
    """A run measured in shards, merged.

    Attributes
    ----------
    settings : EvaluationSettings
    detector : mapping
        The detector's method.
    totals : Totals
        Of every case.
    named : Evaluation
        Of the cases that the per-case report names, in their order.
    withheld : int
        The other cases.
    """

    settings: EvaluationSettings
    detector: Mapping[str, object]
    totals: Totals
    named: Evaluation
    withheld: int


def case_groups(cases: Sequence[object]) -> tuple[int, ...]:
    """Each case's subject's number: its place, counting from zero, among
    the run's subjects in the order that each first appears."""
    numbers: dict[tuple[str, str], int] = {}
    return tuple(
        numbers.setdefault((namespace_of(each), subject_of(each)), len(numbers))
        for each in cases
    )


def shard_positions(
    groups: Sequence[int],
    shard: int,
    shards: int,
    weights: Sequence[float] | None = None,
) -> list[int]:
    """The places in the list of the cases that shard ``shard`` of
    ``shards`` measures, by :func:`placement`."""
    if not 0 <= shard < shards:
        raise EvaluationRefused("A shard must be one of the run's shards.")
    owners = placement(groups, shards, weights)
    return [place for place, owner in enumerate(owners) if owner == shard]


def placement(
    groups: Sequence[int], shards: int, weights: Sequence[float] | None = None
) -> tuple[int, ...]:
    """Each case's shard, by :func:`plan` with no case split."""
    return tuple(owned[0] for owned in plan(groups, shards, weights))


# The share of measuring a frame that a part of a split case is allowed for
# reading each frame it does not count. Reading decodes and fingerprints a
# frame but runs no network, which measuring it runs once or twice at the
# frame's network input, so this is an assumed upper allowance, not a
# measurement.
REREAD = 0.25


def plan(
    groups: Sequence[int],
    shards: int,
    weights: Sequence[float] | None = None,
    parts: Sequence[int] | None = None,
    large: Sequence[bool] | None = None,
    *,
    costs: Sequence[CaseCost] | None = None,
    reread: float = REREAD,
) -> tuple[tuple[int, ...], ...]:
    """Each case's shards, one for each of its parts (one part a case where
    ``parts`` is None); a split case needs its cost (``costs``).

    Each subject, with the weights of its unsplit cases summed (one a case
    where ``weights`` is None), and each part of a split case, is taken
    from the heaviest down, subjects before parts among equals and then the
    lowest numbered, and goes to the shard of least weight so far, the
    lowest numbered first among equals, but never to a shard that holds
    another part of its case. A part weighs the frames it measures and
    ``reread`` of those it reads but does not count (:func:`part_weights`).
    A part of a large case, or a subject that holds
    one (``large``), whose large work a runner measures one after another,
    goes first to the shard of least such work so far, and then of least
    weight.
    """
    return _placed(groups, shards, weights, parts, large, costs, reread)[0]


def part_weights(
    weight: float, cost: CaseCost, parts: int, reread: float = REREAD
) -> tuple[float, ...]:
    """What each of ``parts`` parts of a case of ``weight`` and ``cost``
    costs its runner, at most: part ``k`` measures the case's items
    ``k``, ``k + parts``, and so on, and reads the rest, each at ``reread``
    of measuring it. A part's frames weigh no more than the case's largest
    frame each, nor more than the case together, so a part of a case whose
    frames are alike weighs its frames exactly, and one of unlike frames
    no less than its frames could."""
    if parts < 1 or cost.frames < parts:
        raise EvaluationRefused("A case has no more parts than frames.")
    found = []
    for part in range(parts):
        own = len(range(part, cost.frames, parts))
        measured = min(weight, own * cost.largest)
        rest = min(weight, (cost.frames - own) * cost.largest)
        found.append(measured + reread * rest)
    return tuple(found)


def predicted_slowest(
    groups: Sequence[int],
    shards: int,
    weights: Sequence[float],
    parts: Sequence[int],
    large: Sequence[bool],
    *,
    workers: int,
    costs: Sequence[CaseCost],
    reread: float = REREAD,
) -> float:
    """The weight of the slowest shard's work, as :func:`plan` places it
    and as each shard's run schedules it
    (:func:`~.text_evaluation_parts.scheduled_time`).

    Each shard's run is given its cases and parts in the order of their
    places, as the command gives them, a whole case at its weight and its
    frames at an equal share of it, and a part at :func:`part_weights` and
    large. A run measured as converted splits nothing, so is never
    estimated."""
    if workers < 1:
        raise EvaluationRefused("A shard must be one of the run's shards.")
    if len(costs) != len(groups):
        raise EvaluationRefused("A shard needs each case's weight.")
    placed, _, _ = _placed(groups, shards, weights, parts, large, costs, reread)
    # Each shard's items: weight, frames, large, and whether a part.
    held: list[list[tuple[float, int, bool, bool]]] = [[] for _ in range(shards)]
    for place, owned in enumerate(placed):
        if len(owned) == 1:
            held[owned[0]].append(
                (weights[place], costs[place].frames, large[place], False)
            )
        else:
            for owner, each in zip(
                owned, part_weights(weights[place], costs[place], len(owned), reread)
            ):
                held[owner].append((each, 1, True, True))
    return max(
        scheduled_time(
            [each[0] for each in mine],
            [each[1] for each in mine],
            [not each[2] for each in mine],
            [each[3] for each in mine],
            workers=workers,
        )
        for mine in held
    )


def _placed(
    groups: Sequence[int],
    shards: int,
    weights: Sequence[float] | None,
    parts: Sequence[int] | None,
    large: Sequence[bool] | None,
    costs: Sequence[CaseCost] | None,
    reread: float,
) -> tuple[tuple[tuple[int, ...], ...], list[float], list[float]]:
    if shards < 1:
        raise EvaluationRefused("A shard must be one of the run's shards.")
    if weights is None:
        weights = [1] * len(groups)
    if parts is None:
        parts = [1] * len(groups)
    if large is None:
        large = [False] * len(groups)
    if not len(weights) == len(parts) == len(large) == len(groups):
        raise EvaluationRefused("A shard needs each case's weight.")
    if any(each < 1 for each in parts):
        raise EvaluationRefused("A case has at least one part.")
    if not 0 <= reread <= 1:
        raise EvaluationRefused("A reread costs no more than measuring.")
    items: dict[tuple[int, int, int], float] = {}
    # The large work of each item: its large cases' weight.
    heavy: dict[tuple[int, int, int], float] = {}
    for place, (group, weight, count, big) in enumerate(
        zip(groups, weights, parts, large)
    ):
        if count == 1:
            items[(0, group, 0)] = items.get((0, group, 0), 0) + weight
            heavy[(0, group, 0)] = heavy.get((0, group, 0), 0) + (weight if big else 0)
        else:
            if costs is None or len(costs) != len(groups):
                raise EvaluationRefused("A split case needs its cost.")
            for part, each in enumerate(
                part_weights(weight, costs[place], count, reread)
            ):
                items[(1, place, part)] = each
                heavy[(1, place, part)] = each if big else 0
    if any(count > shards for count in parts):
        raise EvaluationRefused("A case has no more parts than shards.")
    loads: list[float] = [0] * shards
    serial: list[float] = [0] * shards
    owners: dict[tuple[int, int, int], int] = {}
    # The shards that hold a part of each split case, which no other part of
    # it may join, so that its parts never share a runner.
    holding: dict[int, set[int]] = {}
    for key in sorted(items, key=lambda each: (-items[each], each)):
        taken = holding.setdefault(key[1], set()) if key[0] == 1 else set()
        if heavy[key]:
            lightest = min(
                (each for each in range(shards) if each not in taken),
                key=lambda each: (serial[each], loads[each], each),
            )
        else:
            lightest = min(
                (each for each in range(shards) if each not in taken),
                key=lambda each: (loads[each], each),
            )
        owners[key] = lightest
        loads[lightest] += items[key]
        serial[lightest] += heavy[key]
        taken.add(lightest)
    placed = tuple(
        (
            (owners[(0, group, 0)],)
            if count == 1
            else tuple(owners[(1, place, part)] for part in range(count))
        )
        for place, (group, count) in enumerate(zip(groups, parts))
    )
    return placed, loads, serial


def parts_of(
    groups: Sequence[int],
    weights: Sequence[float],
    costs: Sequence[CaseCost],
    splittable: Sequence[bool],
    *,
    shards: int,
    workers: int,
    reread: float = REREAD,
) -> tuple[int, ...]:
    """Each case's parts: one, or, for a case that may be split, whose
    frames a runner's workers may not share (:func:`shareable`), and that
    is heavier than the target, the number of parts the target suggests
    (its weight over the target, rounded up, at most one a shard and one a
    frame by its header), where the estimate of the slowest runner's finish
    is then earlier.

    Every case whose frames may not be shared, a large case, is measured on
    its runner by one process, one after another, so a runner takes at
    least the large work of each subject it holds. The target is the most
    that splitting could bring the slowest runner to: the larger of one
    worker's share of the run (the run's weight over the shards and the
    workers), the large cases' weight over the shards, and the large work
    of the heaviest subject that stays whole, which a case that shares its
    subject always does. A case no heavier is whole.
    A heavier one, taken from the heaviest down, is split only where
    :func:`predicted_slowest`, each runner's own schedule of its cases and
    parts, each part weighed by the frames it measures and reads
    (:func:`part_weights`), has the slowest runner finish earlier than
    with the case whole; that estimate is first made only once there is
    such a split to try. The header's frame count stands in for the items
    the reader yields: the reader gives each part every ``parts``-th item,
    skipped or not. Four large
    cases alike on four shards stay one a shard, and so does a case whose
    parts would join a subject's large work no lighter than it. A case
    whose frames the workers may share is never split: on one runner all
    its workers measure it, where each of its parts would have one.
    """
    if not len(groups) == len(weights) == len(costs) == len(splittable):
        raise EvaluationRefused("A shard needs each case's weight.")
    if shards < 1 or workers < 1:
        raise EvaluationRefused("A shard must be one of the run's shards.")
    large = [not shareable(cost) for cost in costs]
    # A case that shares its subject is never split, whatever ``splittable``
    # says: its subject's cases are measured together.
    counts = collections.Counter(groups)
    candidates = {
        place
        for place, (group, big, split, cost) in enumerate(
            zip(groups, large, splittable, costs)
        )
        if big and split and cost.frames > 1 and counts[group] == 1
    }
    whole: dict[int, float] = collections.defaultdict(float)
    for place, (group, weight, big) in enumerate(zip(groups, weights, large)):
        if big and place not in candidates:
            whole[group] += weight
    target = max(
        sum(weights) / shards / workers,
        sum(w for w, big in zip(weights, large) if big) / shards,
        max(whole.values(), default=0.0),
    )
    found = [1] * len(groups)

    def slowest(parts: Sequence[int]) -> float:
        return predicted_slowest(
            groups,
            shards,
            weights,
            parts,
            large,
            workers=workers,
            costs=costs,
            reread=reread,
        )

    # The whole plan is only simulated once there is a split to compare it
    # with, so a run that splits nothing plans as before.
    best: float | None = None
    for place in sorted(candidates, key=lambda each: (-weights[each], each)):
        weight = weights[place]
        if not 0 < target < weight:
            continue
        trial = list(found)
        trial[place] = min(shards, costs[place].frames, math.ceil(weight / target))
        if trial[place] == 1:
            continue
        if best is None:
            best = slowest(found)
        predicted = slowest(trial)
        if predicted < best:
            found, best = trial, predicted
    return tuple(found)


def shareable(cost: CaseCost) -> bool:
    """Whether a runner's workers may share a case's frames: none of them
    larger than :data:`~.text_evaluation_parts.LARGE_FRAME` units."""
    return cost.largest <= LARGE_FRAME


def splittable_cases(
    groups: Sequence[int],
    heads: Sequence[CaseResult],
    cases: Sequence[object] | None = None,
) -> list[bool]:
    """Whether each case may be split: measured, named by the per-case
    report, its subject's only case, and read as stored, never as
    converted. Only the reading as stored is split, so that the comparison
    of split and whole cases with the real detector need cover that reading
    alone; a converted case is measured whole."""
    counts = collections.Counter(groups)
    if cases is None:
        cases = [None] * len(groups)
    return [
        head.evaluated
        and counts[group] == 1
        and reported(head.public) is not None
        and not read_as_converted(case)
        for group, head, case in zip(groups, heads, cases)
    ]


# How a run sizes a frame's network input, from its rows and columns and
# its pixel spacing in millimetres, if known.
Sizing = Callable[[tuple[int, int], float | None], tuple[int, int]]


def default_sizing(shape: tuple[int, int], spacing: float | None) -> tuple[int, int]:
    """Today's detector's network input for a frame of this shape."""
    del spacing
    return network_shape(shape, DetectionParameters())


def case_cost(case: object, sizing: Sizing = default_sizing) -> CaseCost:
    """A case's cost, from its files' headers alone, its frames sized as the
    run sizes them (:func:`~.text_evaluation_detector.input_shape`)."""
    units = 0.0
    frames = 0
    largest = 0.0
    for path in _files(case):
        cost = _file_cost(path, sizing)
        units += cost.units
        frames += cost.frames
        largest = max(largest, cost.largest)
    return CaseCost(units, frames, largest)


def _files(case: object) -> Iterable[pathlib.Path]:
    if isinstance(case, ConvertedCase):
        case = case.source
    if isinstance(case, DicomCase):
        return [pathlib.Path(path) for path in case.paths]
    if isinstance(case, IdcSeriesCase):
        found = pathlib.Path(case.folder) / case.series.crdc_series_uuid
        if not found.is_dir():
            return []
        return sorted(path for path in found.rglob("*") if path.is_file())
    return []


def _file_cost(path: pathlib.Path, sizing: Sizing) -> CaseCost:
    """A file's frames' cost, by its rows, columns, and spacing: a unit for
    a file that cannot be read, and a unit a frame where its rows or
    columns are not known.

    The work is bounded by what the file holds, not by what it declares:
    the per-frame functional groups are traversed once, every frame after
    them costs alike, and no more frames are counted than the file has
    bytes, since every frame takes at least one. pydicom's warnings and log
    records while the header is read and its values are taken are redacted
    (:func:`~.diagnostics.redacted_diagnostics`), as they can quote a file's
    path or values; a warning raised as an error leaves the file costed as
    unreadable, its message unread."""
    with redacted_diagnostics():
        return _file_cost_of(path, sizing)


def _file_cost_of(path: pathlib.Path, sizing: Sizing) -> CaseCost:
    try:
        size = path.stat().st_size
        found = pydicom.dcmread(path, stop_before_pixels=True)
        count = max(1, min(int(found.get("NumberOfFrames", 1) or 1), size))
        rows = int(found.get("Rows", 0) or 0)
        columns = int(found.get("Columns", 0) or 0)
        if rows < 1 or columns < 1:
            return CaseCost(float(count), count, 1.0)
        listed, rest = frame_spacings(found)
        sizes: dict[float | None, float] = {}

        def units(spacing: float | None) -> float:
            if spacing not in sizes:
                sizes[spacing] = math.prod(sizing((rows, columns), spacing)) / _UNIT
            return sizes[spacing]

        each = [units(spacing) for spacing in listed[:count]]
        after = count - len(each)
        total = sum(each) + (after * units(rest) if after else 0.0)
        largest = max(each + ([units(rest)] if after else []))
        return CaseCost(total, count, largest)
    except (
        OSError,
        EOFError,
        ValueError,
        TypeError,
        AttributeError,
        # A dimension or frame count that is not finite.
        OverflowError,
        struct.error,
        pydicom.errors.InvalidDicomError,
        # A warning raised as an error, which redaction cannot reach, and
        # whose message could quote a value: the file is unreadable here.
        Warning,
    ):
        return CaseCost(1.0, 1, 1.0)


def shard_record(
    evaluation: Evaluation,
    positions: Sequence[int],
    cases: int,
    *,
    shard: int,
    shards: int,
    owners: Sequence[object],
    run: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    """The record of one shard's evaluation, for JSON, as the module
    describes.

    Parameters
    ----------
    evaluation : Evaluation
        Of the shard's cases, in the order of ``positions``.
    positions : sequence of int
        Each case's place in the run's list (:func:`shard_positions`).
    cases : int
        The cases in the run's list.
    shard, shards : int
    run : mapping, optional
        What else names the run, such as the arguments that chose its
        detector and cases, which every record of it must share.
    owners : sequence
        Each case's shard, or shards, in the run (:func:`placement`,
        :func:`plan`), of which the record keeps a digest alone.

    Raises
    ------
    EvaluationRefused
        Where a part of a split case is of a case that the per-case report
        does not name.
    """
    if len(positions) != len(evaluation.results):
        raise EvaluationRefused("A shard's record needs each case's place.")
    whole = [
        (place, result)
        for place, result in zip(positions, evaluation.results)
        if result.part is None
    ]
    parts = [
        (place, result)
        for place, result in zip(positions, evaluation.results)
        if result.part is not None
    ]
    if any(reported(result.public) is None for _, result in parts):
        raise EvaluationRefused("Only a case that the report names is split.")
    named = [
        (place, result)
        for place, result in whole
        if reported(result.public) is not None
    ]
    return {
        "format": SHARD_FORMAT,
        "shard": shard,
        "shards": shards,
        "cases": cases,
        "run": _plain(run or {}),
        "placement": _digest(list(owners)),
        "detector": _plain(evaluation.detector),
        "settings": _settings_of(evaluation.settings),
        "totals": _totals_out(totals([result for _, result in whole])),
        "named": [_named_out(result, place) for place, result in named],
        "parts": [_part_out(result, place) for place, result in parts],
        "withheld": len(whole) - len(named),
    }


def merged(
    records: Sequence[Mapping[str, Any]], settings: EvaluationSettings
) -> Merged:
    """Every shard's record of a run, merged, as the module describes.

    Raises
    ------
    EvaluationRefused
        Unless the records are one of each shard of one run, of the
        settings given, and together hold every case of it once.
    """
    if not records:
        raise EvaluationRefused("A sharded run needs its shards' records.")
    try:
        return _merged(records, settings)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        raise EvaluationRefused("Each record must be a shard's record.") from None


def _merged(
    records: Sequence[Mapping[str, Any]], settings: EvaluationSettings
) -> Merged:
    first = records[0]
    for record in records:
        if record.get("format") != SHARD_FORMAT:
            raise EvaluationRefused("Each record must be a shard's record.")
        for key in ("shards", "cases", "run", "placement", "detector", "settings"):
            if record[key] != first[key]:
                raise EvaluationRefused("The records must be of one run.")
    if first["settings"] != _settings_of(settings):
        raise EvaluationRefused("The records must be of the settings given.")
    if sorted(record["shard"] for record in records) != list(range(first["shards"])):
        raise EvaluationRefused("A sharded run needs one record of each shard.")
    entries = [
        (int(each["place"]), _named_in(each))
        for record in records
        for each in record["named"]
    ]
    split = _split_cases([each for record in records for each in record["parts"]])
    places = [place for place, _ in entries] + list(split)
    withheld = sum(int(record["withheld"]) for record in records)
    if (
        len(set(places)) != len(places)
        or not all(0 <= place < first["cases"] for place in places)
        or len(places) + withheld != first["cases"]
    ):
        raise EvaluationRefused("The records must hold each case of the run once.")
    found = Totals(Tally(), [], {}, dict.fromkeys(SPLITS, 0))
    for record in records:
        _add(found, _totals_in(record["totals"]))
    _add(found, totals(list(split.values())))
    entries += split.items()
    detector = dict(first["detector"])
    named = Evaluation(
        settings, detector, [result for _, result in sorted(entries, key=_first)]
    )
    return Merged(settings, detector, found, named, withheld)


def _first(entry: tuple[int, CaseResult]) -> int:
    return entry[0]


def _split_cases(entries: Sequence[Mapping[str, Any]]) -> dict[int, CaseResult]:
    """Each split case's result, by its place, from its parts' entries:
    their counts added, or, where any part raised, the case's result as one
    process measuring it would have counted it, raised where the earliest
    did."""
    by_place: dict[int, list[Mapping[str, Any]]] = {}
    for each in entries:
        by_place.setdefault(int(each["place"]), []).append(each)
    found = {}
    for place, parts in by_place.items():
        count = int(parts[0]["parts"])
        if count < 2 or sorted(int(each["part"]) for each in parts) != list(
            range(count)
        ):
            raise EvaluationRefused("The records must hold each case of the run once.")
        if any(
            int(each["parts"]) != count
            or {key: each[key] for key in _HEAD}
            != {key: parts[0][key] for key in _HEAD}
            for each in parts
        ):
            raise EvaluationRefused("The records must be of one run.")
        _check_streams(parts)
        head = parts[0]
        # A part of its own subject, as the case is its subject's only one,
        # whose name no record gives.
        result = CaseResult(
            collection=head["collection"],
            split=head["split"],
            evaluated=head["evaluated"],
            public=dict(head["public"]),
            subject=str(place),
            namespace="split cases",
        )
        raised = sorted(
            (int(each["raised_at"]), str(each["crashed"]))
            for each in parts
            if each["raised_at"] is not None
        )
        if raised:
            result.crashed = raised[0][1]
        else:
            for each in parts:
                result.tally.add(_tally_in(each["tally"]))
                for key, row in _table_in(each["clusters"], list).items():
                    mine = result.clusters.setdefault(key, [0] * len(row))
                    for position, value in enumerate(row):
                        mine[position] += value
        found[place] = result
    return found


def _check_streams(parts: Sequence[Mapping[str, Any]]) -> None:
    """Refuse the parts of a split case unless each read the case alike:
    every part that finished read the same items, in the same order, and
    every part that raised read the same items up to where it stopped; and
    a part that raised reading an item (at an even place in one process's
    order, :func:`~.text_evaluation_parts.measured_part`) has no other part
    that read that item or found the case ended before it, since a reader
    that fails where another does not, as for want of memory, would drop
    the case's counts that the other could give. A part that raised
    measuring an item stopped reading there, so the others may read on.
    Each part takes its own items by their places in what it read, so parts
    that read differently, as where a runner could not decode an instance
    that another could, would count some frames twice and others not at
    all."""
    streams = [
        (
            None if each["raised_at"] is None else int(each["raised_at"]),
            _tokens(str(each["stream"])),
        )
        for each in parts
    ]
    longest = max((stream for _, stream in streams), key=len)
    differently = EvaluationRefused(
        "The parts of a split case read it differently, so the run was not merged."
    )
    for raised, stream in streams:
        if stream != longest[: len(stream)] or (raised is None and stream != longest):
            raise differently
        if raised is None or raised % 2:
            continue
        # Raised reading item ``raised // 2``, after reading those before.
        failed = raised // 2
        if len(stream) != failed or any(
            len(other) > failed or (len(other) == failed and finished is None)
            for finished, other in streams
        ):
            raise differently


def _tokens(stream: str) -> list[str]:
    return stream.split(",") if stream else []


# What every part of a split case gives alike.
_HEAD = ("collection", "split", "evaluated", "public")


def _add(found: Totals, other: Totals) -> None:
    found.tally.add(other.tally)
    found.clusters += other.clusters
    for name, entry in other.collections.items():
        mine = found.collections.setdefault(
            name, {"cases": 0, "evaluated": 0, "crashed": {}}
        )
        mine["cases"] += entry["cases"]
        mine["evaluated"] += entry["evaluated"]
        for site, count in entry["crashed"].items():
            mine["crashed"][site] = mine["crashed"].get(site, 0) + count
    for part, count in other.parts.items():
        found.parts[part] = found.parts.get(part, 0) + count


def _settings_of(settings: EvaluationSettings) -> dict[str, Any]:
    """What a summary takes from the settings, by which records of one run
    are known."""
    return _plain(
        {
            "points": [dataclasses.asdict(point) for point in settings.points],
            "plan": None if settings.plan is None else settings.plan.described(),
            "negatives": settings.negatives,
            "evaluated": settings.evaluated,
            "held_out_collections": sorted(settings.held_out_collections),
            "crosses": settings.crosses,
        }
    )


def _totals_out(found: Totals) -> dict[str, Any]:
    clusters = [_table_out(each) for each in found.clusters]
    return {
        "tally": _tally_out(found.tally),
        "clusters": sorted(clusters, key=_canonical),
        "collections": {
            name: {
                "cases": entry["cases"],
                "evaluated": entry["evaluated"],
                "crashed": dict(sorted(entry["crashed"].items())),
            }
            for name, entry in sorted(found.collections.items())
        },
        "parts": {part: found.parts.get(part, 0) for part in SPLITS},
    }


def _totals_in(entry: Mapping[str, Any]) -> Totals:
    return Totals(
        _tally_in(entry["tally"]),
        [_table_in(each, list) for each in entry["clusters"]],
        {
            str(name): {
                "cases": int(each["cases"]),
                "evaluated": int(each["evaluated"]),
                "crashed": {str(site): int(n) for site, n in each["crashed"].items()},
            }
            for name, each in entry["collections"].items()
        },
        {str(part): int(count) for part, count in entry["parts"].items()},
    )


def _named_out(result: CaseResult, place: int) -> dict[str, Any]:
    return {
        "place": place,
        "collection": result.collection,
        "split": result.split,
        "evaluated": result.evaluated,
        "crashed": result.crashed,
        "public": result.public,
        "tally": _tally_out(result.tally),
    }


def _part_out(result: CaseResult, place: int) -> dict[str, Any]:
    part = result.part
    if part is None:
        raise EvaluationRefused("A part's record needs its part.")
    return {
        **_named_out(result, place),
        "part": part.part,
        "parts": part.parts,
        "raised_at": part.raised_at,
        "stream": part.stream,
        "clusters": _table_out(result.clusters),
    }


def _named_in(entry: Mapping[str, Any]) -> CaseResult:
    return CaseResult(
        collection=entry["collection"],
        split=entry["split"],
        evaluated=entry["evaluated"],
        tally=_tally_in(entry["tally"]),
        crashed=entry["crashed"],
        public=dict(entry["public"]),
    )


def _tally_out(tally: Tally) -> dict[str, Any]:
    return {
        "texts": _table_out(tally.texts),
        "frames": _table_out(tally.frames),
        "zones": _table_out(tally.zones),
        "counts": _table_out(tally.counts),
    }


def _tally_in(entry: Mapping[str, Any]) -> Tally:
    return Tally(
        texts=_table_in(entry["texts"], list),
        frames=_table_in(entry["frames"], list),
        zones=_table_in(entry["zones"], int),
        counts=_table_in(entry["counts"], int),
    )


def _table_out(table: Mapping[tuple, Any]) -> list[list[Any]]:
    """A table's rows, in the order of their keys alone."""
    rows = [[_plain(key), _plain(value)] for key, value in table.items()]
    return sorted(rows, key=lambda row: _canonical(row[0]))


def _table_in(rows: Sequence[Sequence[Any]], kind: type) -> dict[tuple, Any]:
    return {_tuple(key): kind(value) for key, value in rows}


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _tuple(value: Any) -> Any:
    if isinstance(value, list):
        return tuple(_tuple(each) for each in value)
    return value


def _plain(value: object) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain(each) for key, each in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(each) for each in value]
    return value
