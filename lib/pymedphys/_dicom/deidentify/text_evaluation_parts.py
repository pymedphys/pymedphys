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

"""The text detector's evaluation (D-056) in worker processes, a large
case's frames shared among them.

Each worker measures one task at a time. A case is one task, so a case much
larger than the rest would keep one worker busy long after the others had
finished. Given each case's weight, about how long it takes to measure
(:func:`~.text_evaluation_shards.case_cost`), a case heavier than the
workers' fair share of the whole (:func:`heavy_cases`) is instead read
once, here, and each of its frames is a task of its own; every other case is
one task, measured whole by a worker. Reading a case's frames again in each
worker would decode each of its files once for each worker; reading it once
decodes each file once.

A case any of whose frames is large (:data:`LARGE_FRAME`) is never shared
this way, since each worker measuring one of its frames would need as much
memory as the network's input for it takes, which on a hosted runner four
such workers at once may not have; it is measured whole, by one worker.

Such a case too heavy for one worker in its runner's share of the run is
instead split across runners (:mod:`~.text_evaluation_shards`): each of
its parts (:class:`CasePart`) reads the whole case and measures only every
``parts``-th item from its own (:func:`measured_part`), recording the items
it read, and the shards' merge adds the parts once it has checked that
every part read the same items.

A frame's measure depends on its case and number alone, not on the frames
measured before it (:func:`~.text_evaluation_injection.frame_rng`), and
every count adds, so the frames' counts, added, are the case's. A case that
raises is counted by where one process measuring it whole would first have
raised: on reading an item, or on measuring a frame read before it.
"""

from __future__ import annotations

import collections
import concurrent.futures
import contextlib
import dataclasses
import hashlib
import multiprocessing
from collections.abc import Callable, Iterator, Sequence
from typing import TYPE_CHECKING, Any

from pymedphys._imports import numpy as np

from .face_validation import crash_site
from .text_evaluation_converted import ConvertedCase
from .text_evaluation_frames import EvaluationFrame, EvaluationRefused
from .text_evaluation_sources import Skipped

# Above this many units of network input a frame (as
# :func:`~.text_evaluation_shards.case_cost` counts them, a 512 by 512 slice's
# being one), a case is measured by one worker alone.
LARGE_FRAME = 2.0

# The most tasks :func:`scheduled_time` gives for one shared case's frames.
# A header's frame count is not checked against the file until it is read,
# so beyond this the frames are given in this many equal groups, which
# bounds planning's work without changing the estimate for any case of
# fewer frames.
SCHEDULED_FRAMES = 4096

if TYPE_CHECKING:
    from .text_evaluation import CaseResult, EvaluationSettings, MeasuredDetector
    from .text_evaluation_sources import CaseSource


@dataclasses.dataclass(frozen=True)
class CaseMeasures:
    """How :mod:`~.text_evaluation` measures a case, each picklable.

    Attributes
    ----------
    whole : callable
        A case's result, from its source, a detector, and the settings.
    head : callable
        A case's result before any item is counted, from its source and the
        settings.
    frame : callable
        Counts a frame, given a detector and the settings, into a result.
    crashed : callable
        The result of a case, from its head, that raised at a site.
    """

    whole: Callable[
        [CaseSource | CasePart, MeasuredDetector, EvaluationSettings], CaseResult
    ]
    head: Callable[[CaseSource, EvaluationSettings], CaseResult]
    frame: Callable[
        [EvaluationFrame, MeasuredDetector, EvaluationSettings, CaseResult], None
    ]
    crashed: Callable[[CaseResult, str], CaseResult]


@dataclasses.dataclass(frozen=True)
class PartOf:
    """Which part of a split case a result counts; where, if anywhere, the
    part first raised, by the order of one measure of the whole case:
    ``2 * i`` reading the item at place ``i``, and that plus one measuring
    it; and the items it read, in order (:func:`stream_token`), by which the
    merge checks that every part read the case alike."""

    part: int
    parts: int
    raised_at: int | None = None
    stream: str = ""


def stream_token(previous: str, item: EvaluationFrame | Skipped) -> str:
    """An item as a part's stream records it: a digest of 64 bits of the
    token before it and of the item, so that each token stands for every
    item read up to it. A frame's digest takes its stored values and all
    that the evaluation counts it by; an item not read, why. Parts that
    read different images, even in streams of the same length, as where
    a runner could not decode a slice that another could and conversion
    renumbered the rest, give different tokens. A token is for that check
    alone: it cannot be reversed, but, being deterministic, it could
    confirm a guess at an item whose other inputs are known, so a record
    holding tokens stays on its runner until the workflow encrypts it."""
    digest = hashlib.blake2b(previous.encode("ascii"), digest_size=8)
    if isinstance(item, Skipped):
        digest.update(b"\x00skipped\x00" + item.reason.encode("utf-8"))
        return digest.hexdigest()
    stored = np.ascontiguousarray(item.stored)
    described = repr(
        (
            item.number,
            stored.dtype.str,
            stored.shape,
            item.iod,
            item.modality,
            item.pixel_spacing,
            item.slope,
            item.intercept,
            item.stored_range,
            item.photometric,
            item.background,
            [
                (text.top, text.left, text.height, sorted(text.strata.items()))
                for text in item.texts
            ],
            item.known_text,
            item.tier,
        )
    )
    digest.update(b"\x00frame\x00" + described.encode("utf-8") + b"\x00")
    digest.update(memoryview(stored).cast("B"))
    for text in item.texts:
        coverage = np.ascontiguousarray(text.coverage)
        digest.update(repr((coverage.dtype.str, coverage.shape)).encode("ascii"))
        digest.update(memoryview(coverage).cast("B"))
    return digest.hexdigest()


@dataclasses.dataclass(frozen=True)
class CasePart:
    """Part ``part`` of ``parts`` of a case: every item of it whose place,
    counting from zero, leaves ``part`` when divided by ``parts``."""

    source: CaseSource
    part: int
    parts: int

    def __post_init__(self) -> None:
        if not 0 <= self.part < self.parts:
            raise EvaluationRefused("A part must be one of its case's parts.")


def check_workers(
    cases: int,
    workers: int,
    weights: Sequence[float] | None,
    shareable: Sequence[bool] | None = None,
) -> None:
    """Refuse fewer than one worker, or weights or shareable flags that are
    not one a case."""
    if workers < 1:
        raise EvaluationRefused("There must be at least one worker.")
    if weights is not None and len(weights) != cases:
        raise EvaluationRefused("Every case needs a weight.")
    if shareable is not None and len(shareable) != cases:
        raise EvaluationRefused("Every case needs to be shareable or not.")


def read_as_converted(case: object) -> bool:
    """Whether a case is read as converted
    (:class:`~.text_evaluation_converted.ConvertedCase`, or a case that
    says so)."""
    return isinstance(case, ConvertedCase) or bool(getattr(case, "converted", False))


def heavy_cases(
    weights: Sequence[float],
    workers: int,
    shareable: Sequence[bool] | None = None,
) -> list[int]:
    """The places of the cases heavier than the workers' fair share of the
    whole that may be shared (all, where ``shareable`` is None), the
    heaviest first, and among equals the earlier."""
    check_workers(len(weights), workers, weights, shareable)
    share = sum(weights) / workers
    heavy = [
        place
        for place, weight in enumerate(weights)
        if 0 < share < weight and (shareable is None or shareable[place])
    ]
    return sorted(heavy, key=lambda place: (-weights[place], place))


def scheduled_time(
    weights: Sequence[float],
    frames: Sequence[int],
    shareable: Sequence[bool],
    parts: Sequence[bool],
    *,
    workers: int,
) -> float:
    """When the last of a runner's cases is measured, with each case's
    weight its time, as :func:`measured_in_workers`
    schedules them, reading taking no time: the same processes, the pool
    and, where a case may not be shared and there is more than one worker,
    the lane; the same cases' frames shared (:func:`heavy_cases`, of the
    cases that may be shared and are not parts), each frame an equal share
    of its case's weight; and the same order of giving, each process taking
    its tasks first given first. A case of more than
    :data:`SCHEDULED_FRAMES` frames is given as that many equal tasks."""
    if not len(weights) == len(frames) == len(shareable) == len(parts):
        raise EvaluationRefused("A shard needs each case's weight.")
    if workers < 1:
        raise EvaluationRefused("A shard must be one of the run's shards.")
    lane_needed = workers > 1 and not all(shareable)
    pooled = workers - 1 if lane_needed else workers
    # Without the lane, as with one worker, a large case is measured as
    # any other.
    large = [lane_needed and not each for each in shareable]
    may_share = [each and not part for each, part in zip(shareable, parts)]
    heavy = (
        [] if pooled == 1 or not weights else heavy_cases(weights, pooled, may_share)
    )
    light = sorted(
        (place for place in range(len(weights)) if place not in set(heavy)),
        key=lambda place: (-weights[place], place),
    )
    waiting = collections.deque(place for place in light if not large[place])
    held = collections.deque(place for place in light if large[place])
    unread = collections.deque(heavy)
    now = 0.0
    # The pool's processes' ends, and its tasks given but not yet begun,
    # each as its time and the case whose frame it is, if any.
    running: list[tuple[float, int | None]] = []
    queued: collections.deque[tuple[float, int | None]] = collections.deque()
    lane_end: float | None = None
    # The heavy case being read: its frames still to give, and those given
    # but not yet measured.
    reading: int | None = None
    to_give = 0
    measuring = 0

    def tasks(case: int) -> int:
        return min(SCHEDULED_FRAMES, max(1, frames[case]))

    def give(time: float, case: int | None) -> None:
        if len(running) < pooled:
            running.append((now + time, case))
        else:
            queued.append((time, case))

    while True:
        if lane_needed and lane_end is None and (held or waiting):
            lane_end = now + weights[(held or waiting).popleft()]
        while len(running) + len(queued) < 2 * pooled:
            if waiting and len(running) + len(queued) < pooled:
                give(weights[waiting.popleft()], None)
                continue
            if reading is None and unread:
                reading = unread.popleft()
                to_give = tasks(reading)
                measuring = 0
            if reading is not None and to_give:
                give(weights[reading] / tasks(reading), reading)
                to_give -= 1
                measuring += 1
                continue
            if reading is not None and not measuring:
                reading = None
                continue
            if waiting:
                give(weights[waiting.popleft()], None)
                continue
            break
        ends = [end for end, _ in running] + (
            [lane_end] if lane_end is not None else []
        )
        if not ends:
            return now
        now = min(ends)
        if lane_end is not None and lane_end <= now:
            lane_end = None
        done = [each for each in running if each[0] <= now]
        running[:] = [each for each in running if each[0] > now]
        for _, case in done:
            if case is not None and case == reading:
                measuring -= 1
            if queued:
                time, queued_case = queued.popleft()
                running.append((now + time, queued_case))


def measured_part(
    source: CasePart,
    detector: MeasuredDetector,
    settings: EvaluationSettings,
    measures: CaseMeasures,
) -> CaseResult:
    """A part's result: its case's head, the counts of the part's own items,
    and, where it raised, where (:class:`PartOf`). Every item is read, as
    one process would read it, but only the part's own are counted, so the
    parts' counts, added, are the case's."""
    head = measures.head(source.source, settings)
    part = PartOf(source.part, source.parts)
    result = dataclasses.replace(head, part=part)
    if not head.evaluated:
        return result
    tokens: list[str] = []
    place = 0
    # Where it raised is kept, never the message, which could quote a value.
    try:
        items = iter(source.source.read())
    except Exception as error:  # pylint: disable = broad-exception-caught
        return _part_crashed(result, measures, part, (0, crash_site(error)), tokens)
    while True:
        try:
            item = next(items)
        except StopIteration:
            return dataclasses.replace(
                result, part=dataclasses.replace(part, stream=",".join(tokens))
            )
        except Exception as error:  # pylint: disable = broad-exception-caught
            raised = (2 * place, crash_site(error))
            return _part_crashed(result, measures, part, raised, tokens)
        tokens.append(stream_token(tokens[-1] if tokens else "", item))
        own = place % source.parts == source.part
        place += 1
        if not own:
            continue
        if isinstance(item, Skipped):
            result.tally.count("skipped", item.reason)
            continue
        try:
            measures.frame(item, detector, settings, result)
        except Exception as error:  # pylint: disable = broad-exception-caught
            raised = (2 * place - 1, crash_site(error))
            return _part_crashed(result, measures, part, raised, tokens)


def _part_crashed(
    result: CaseResult,
    measures: CaseMeasures,
    part: PartOf,
    raised: tuple[int, str],
    tokens: Sequence[str],
) -> CaseResult:
    at, site = raised
    crashed = measures.crashed(result, site)
    return dataclasses.replace(
        crashed,
        namespace=result.namespace,
        part=dataclasses.replace(part, raised_at=at, stream=",".join(tokens)),
    )


def measured_in_workers(
    cases: Sequence[CaseSource | CasePart],
    detector: Callable[[], MeasuredDetector],
    settings: EvaluationSettings,
    measures: CaseMeasures,
    *,
    workers: int,
    weights: Sequence[float] | None,
    shareable: Sequence[bool] | None = None,
) -> list[CaseResult]:
    """Every case's result, in the order of the cases, measured in this many
    worker processes: each case whole, or, with weights, each heavy case
    (:func:`heavy_cases`) that may be shared, and is not a part of a split
    case, read here and its frames shared."""
    check_workers(len(cases), workers, weights, shareable)
    if shareable is None:
        shareable = [True] * len(cases)
    # A case, or a part, whose frames may not be shared needs much memory
    # for each frame a worker measures: in its detector's session, which
    # keeps what it took. Such cases and parts are all measured, one at a
    # time, by the lane, a process of their own, so that no other process
    # grows to their size, and each in a fresh one, so that none grows by
    # more than one of them; the lane measures other cases whole once none
    # is left.
    large = [not each for each in shareable]
    lane_needed = workers > 1 and any(large)
    pooled = workers - 1 if lane_needed else workers
    # Nor are the frames of a part shared, nor of a case read as converted:
    # its reader holds the series and its converted instance at once, so
    # reading it here, beside the workers, would hold one more of each than
    # the workers the run was given.
    shareable = [
        each and not isinstance(case, CasePart) and not read_as_converted(case)
        for each, case in zip(shareable, cases)
    ]
    heavy = (
        []
        if weights is None or pooled == 1
        else heavy_cases(weights, pooled, shareable)
    )
    shared = set(heavy)
    light = [place for place in range(len(cases)) if place not in shared]
    if weights is not None:
        light.sort(key=lambda place: (-weights[place], place))

    def executor(
        count: int, tasks: int | None = None
    ) -> concurrent.futures.ProcessPoolExecutor:
        return concurrent.futures.ProcessPoolExecutor(
            max_workers=count,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_start_worker,
            initargs=(detector, measures),
            max_tasks_per_child=tasks,
        )

    with contextlib.ExitStack() as stack:
        pool = stack.enter_context(executor(pooled))
        # The lane's process ends after each task, so that the memory that
        # one large case's detector session took, which ONNX Runtime keeps,
        # is not carried into the next, whose frames may be of another shape.
        lane = stack.enter_context(executor(1, 1)) if lane_needed else None
        schedule = _Schedule(
            pool, cases, settings, measures, pooled, large=large, lane=lane
        )
        return schedule.run(light, heavy)


@dataclasses.dataclass
class _Reading:
    """A heavy case being read here: its head, its items still to read, the
    counts of those measured, its frames still being measured, and where it
    first raised, by the order of one measure of the whole case: ``2 * i``
    reading the item at place ``i``, and that plus one measuring it."""

    place: int
    head: CaseResult
    items: Iterator[EvaluationFrame | Skipped] | None
    read: int = 0
    measuring: int = 0
    raised: tuple[int, str] | None = None

    def raise_at(self, at: int, site: str) -> None:
        if self.raised is None or at < self.raised[0]:
            self.raised = (at, site)
        # Nothing after where it raised is counted, so nothing more is read.
        self.items = None


class _Schedule:
    """Keeps every worker of the pool busy and at most as many tasks again
    waiting: a heavy case's frames first, as they are read, and a light
    case where fewer tasks are given than there are workers, so that the
    workers measure light cases while a heavy case is read. Every large
    case or part (``large``) goes to the lane, a pool of one process, which
    the caller makes anew for each task, one at a time, and never to the
    pool; the lane takes light cases whole once no large one is left."""

    def __init__(
        self,
        pool: concurrent.futures.Executor,
        cases: Sequence[CaseSource | CasePart],
        settings: EvaluationSettings,
        measures: CaseMeasures,
        workers: int,
        *,
        large: Sequence[bool] | None = None,
        lane: concurrent.futures.Executor | None = None,
    ) -> None:
        self.pool = pool
        self.lane = lane
        self.large = list(large) if large is not None else [False] * len(cases)
        if any(self.large) and lane is None:
            raise EvaluationRefused("A large case needs a process of its own.")
        self.lane_future: concurrent.futures.Future | None = None
        self.cases = cases
        self.settings = settings
        self.measures = measures
        self.workers = workers
        self.results: list[CaseResult | None] = [None] * len(cases)
        self.given: dict[concurrent.futures.Future, tuple[int, _Reading | None]] = {}

    def run(self, light: list[int], heavy: list[int]) -> list[CaseResult]:
        waiting = collections.deque(place for place in light if not self.large[place])
        held = collections.deque(place for place in light if self.large[place])
        unread = collections.deque(heavy)
        reading: _Reading | None = None
        while True:
            if self.lane is not None and self.lane_future is None and (held or waiting):
                self._give_whole((held or waiting).popleft(), lane=True)
            while self._pooled() < 2 * self.workers:
                if waiting and self._pooled() < self.workers:
                    self._give_whole(waiting.popleft())
                    continue
                if reading is None and unread:
                    reading = self._start(unread.popleft())
                if reading is not None and reading.items is not None:
                    self._read_one(reading)
                    continue
                if reading is not None and not reading.measuring:
                    self._finish(reading)
                    reading = None
                    continue
                if waiting:
                    self._give_whole(waiting.popleft())
                    continue
                break
            if not self.given:
                break
            done, _ = concurrent.futures.wait(
                self.given, return_when=concurrent.futures.FIRST_COMPLETED
            )
            for future in done:
                self._done(future)
        found = [result for result in self.results if result is not None]
        if len(found) != len(self.results):
            raise RuntimeError("A case was left unmeasured.")
        return found

    def _pooled(self) -> int:
        """The tasks given to the pool, not the lane."""
        return len(self.given) - (self.lane_future is not None)

    def _give_whole(self, place: int, lane: bool = False) -> None:
        executor = self.lane if lane else self.pool
        assert executor is not None
        future = executor.submit(_whole_in_worker, self.cases[place], self.settings)
        self.given[future] = (place, None)
        if lane:
            self.lane_future = future

    def _start(self, place: int) -> _Reading:
        source = self.cases[place]
        # A part is never shared (measured_in_workers), so is never read here.
        assert not isinstance(source, CasePart)
        head = self.measures.head(source, self.settings)
        reading = _Reading(place, head, None)
        if head.evaluated:
            # Where it raised is kept, never the message, which could quote
            # a value.
            try:
                reading.items = iter(source.read())
            except Exception as error:  # pylint: disable = broad-exception-caught
                reading.raise_at(0, crash_site(error))
        return reading

    def _read_one(self, reading: _Reading) -> None:
        if reading.items is None:
            return
        place = reading.read
        try:
            item = next(reading.items)
        except StopIteration:
            reading.items = None
            return
        # Where reading raised is kept, never the message, which could
        # quote a value.
        except Exception as error:  # pylint: disable = broad-exception-caught
            reading.raise_at(2 * place, crash_site(error))
            return
        reading.read += 1
        if isinstance(item, Skipped):
            reading.head.tally.count("skipped", item.reason)
            return
        future = self.pool.submit(
            _frame_in_worker, item, self.settings, _blank(reading.head)
        )
        self.given[future] = (2 * place + 1, reading)
        reading.measuring += 1

    def _finish(self, reading: _Reading) -> None:
        self.results[reading.place] = (
            reading.head
            if reading.raised is None
            else self.measures.crashed(reading.head, reading.raised[1])
        )

    def _done(self, future: concurrent.futures.Future) -> None:
        key, reading = self.given.pop(future)
        if reading is None:
            if future is self.lane_future:
                self.lane_future = None
            self.results[key] = future.result()
            return
        reading.measuring -= 1
        counted, site = future.result()
        if site is not None:
            reading.raise_at(key, site)
        elif counted is not None:
            _add(reading.head, counted)


def _blank(head: CaseResult) -> CaseResult:
    return dataclasses.replace(head, tally=type(head.tally)(), clusters={})


def _add(whole: CaseResult, part: CaseResult) -> None:
    whole.tally.add(part.tally)
    for key, row in part.clusters.items():
        existing = whole.clusters.setdefault(key, [0] * len(row))
        for position, value in enumerate(row):
            existing[position] += value


_WORKER: dict[str, Any] = {}


def _start_worker(
    detector: Callable[[], MeasuredDetector], measures: CaseMeasures
) -> None:
    _WORKER["detector"] = detector()
    _WORKER["measures"] = measures


def _whole_in_worker(
    source: CaseSource | CasePart, settings: EvaluationSettings
) -> CaseResult:
    measures: CaseMeasures = _WORKER["measures"]
    return measures.whole(source, _WORKER["detector"], settings)


def _frame_in_worker(
    frame: EvaluationFrame, settings: EvaluationSettings, blank: CaseResult
) -> tuple[CaseResult | None, str | None]:
    """A frame's counts, in a blank result of its case, or where measuring
    it raised, never the message, which could quote a value."""
    try:
        _WORKER["measures"].frame(frame, _WORKER["detector"], settings, blank)
    except Exception as error:  # pylint: disable = broad-exception-caught
        return None, crash_site(error)
    return blank, None
