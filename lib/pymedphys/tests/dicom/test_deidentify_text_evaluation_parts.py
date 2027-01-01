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

"""The text detector evaluation's large cases, read once and their frames
shared among workers, to the same results as one process.

Detectors here are stand-ins whose boxes are known. Every value is
invented."""

import concurrent.futures
import dataclasses

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys._dicom.deidentify import text_evaluation as evaluation
from pymedphys._dicom.deidentify import text_evaluation_injection as injection
from pymedphys._dicom.deidentify import text_evaluation_parts as parts
from pymedphys._dicom.deidentify import text_evaluation_sources as sources
from pymedphys._dicom.deidentify.text_evaluation_cases import cases_report
from pymedphys._dicom.deidentify.text_evaluation_frames import EvaluationRefused

from ._text_evaluation_stand_ins import (
    SECRET,
    SHAPE,
    BoxDetector,
    ProcessNotingDetector,
    box_detector,
    Frames,
    Raising,
    _frame,
    _text,
    _settings,
)

# A frame this wide, or this tall, makes the picky detector raise, each
# where the other does not.
WIDE = (SHAPE[0], SHAPE[1] + 2)
TALL = (SHAPE[0] + 2, SHAPE[1])


class PickyDetector(BoxDetector):
    """A stand-in detector that raises on a frame of the shape ``WIDE`` or
    ``TALL``."""

    def probabilities(self, frame):
        if frame.shape[:2] == WIDE:
            raise ValueError(SECRET)
        if frame.shape[:2] == TALL:
            raise TypeError(SECRET)
        return super().probabilities(frame)


def picky_detector():
    """Makes a :class:`PickyDetector`, picklable for worker processes."""
    return PickyDetector()


@dataclasses.dataclass(frozen=True)
class RaisingAfter:
    """A case that gives its items, then raises on reading the next."""

    collection: str
    case: str
    items: tuple

    def read(self):
        yield from self.items
        raise ValueError(SECRET)


@dataclasses.dataclass(frozen=True)
class RaisingAtOnce:
    """A case whose reading raises before it gives an item, as a reader
    that is not a generator would."""

    collection: str
    case: str

    def read(self):
        raise ValueError(SECRET)


# Each read of a counted case, in this process.
READS: list[str] = []


@dataclasses.dataclass(frozen=True)
class Counted:
    """A case that notes each time it is read."""

    collection: str
    case: str
    items: tuple

    def read(self):
        READS.append(self.case)
        yield from self.items


def test_only_a_case_heavier_than_a_fair_share_is_shared():
    # The fair share of 22 over 4 workers is 5.5.
    assert parts.heavy_cases((1, 9, 4, 4, 3, 1), 4) == [1]
    assert parts.heavy_cases((100, 1, 1, 1, 1), 4) == [0]
    # Over four workers, both cases of two equal ones are heavy, the
    # earlier first; over two, neither is.
    assert parts.heavy_cases((5, 5), 4) == [0, 1]
    assert parts.heavy_cases((5, 7), 4) == [1, 0]
    assert parts.heavy_cases((5, 5), 2) == []
    assert parts.heavy_cases((0, 0), 2) == []


def _many_frames(case):
    """A case of seven frames, two not read, with text on some, so that
    every part of it counts something different."""
    items = []
    for number in range(7):
        texts = (_text(9 + number, 10, 6, 28),) if number % 3 else ()
        items.append(_frame(case=case, number=number, texts=texts))
        if number in (2, 5):
            items.append(sources.Skipped("not-read"))
    return Frames("c", case, tuple(items))


def test_a_shared_case_gives_the_same_results_as_one_process():
    # The fair share of 41 over 3 workers is under 14, so the first and the
    # last case are read here and their frames shared.
    cases = [_many_frames("a"), Frames("c", "b", (_frame(case="b"),)), Raising()]
    settings = _settings(plan=injection.InjectionPlan(texts=2))
    one = evaluation.evaluate(cases, box_detector, settings)
    shared = evaluation.evaluate(
        cases, box_detector, settings, workers=3, weights=(20, 1, 20)
    )
    assert [each.crashed for each in shared.results] == [
        each.crashed for each in one.results
    ]
    assert cases_report(shared) == cases_report(one)
    first = evaluation.summarise(one, replicates=200)
    second = evaluation.summarise(shared, replicates=200)
    del first["software"], second["software"]
    assert first == second


def test_a_shared_case_raises_where_one_process_would_first_meet_it():
    wide = _frame(np.full(WIDE, 1024, np.uint16), case="x", number=1)
    good = [_frame(case="x", number=number) for number in (0, 2)]
    measured_first = RaisingAfter("c", "x", (good[0], wide, good[1]))
    read_first = RaisingAfter("c", "x", tuple(good))
    skipped_then_wide = Frames(
        "c", "x", (good[0], sources.Skipped("not-read"), wide, good[1])
    )
    tall = _frame(np.full(TALL, 1024, np.uint16), case="x", number=3)
    wide_then_tall = RaisingAfter("c", "x", (wide, good[0], tall))
    light = Frames("c", "y", (_frame(case="y"),))
    sites = []
    at_once = RaisingAtOnce("c", "x")
    for case in (
        measured_first,
        read_first,
        skipped_then_wide,
        wide_then_tall,
        at_once,
    ):
        cases = [case, light]
        one = evaluation.evaluate(cases, picky_detector, _settings())
        shared = evaluation.evaluate(
            cases, picky_detector, _settings(), workers=2, weights=(10, 1)
        )
        assert shared.results[0].crashed == one.results[0].crashed
        assert shared.results[0].crashed is not None
        assert shared.results[1] == one.results[1]
        sites.append(shared.results[0].crashed)
    # Measuring the wide frame raises before reading past the last does.
    assert "probabilities" in sites[0] and "read" in sites[1]
    assert sites[2] == sites[0]
    assert sites[3] == sites[0]
    assert "read" in sites[4]


def test_a_shared_case_is_read_once():
    READS.clear()
    items = tuple(_frame(case="x", number=number) for number in range(5))
    cases = [Counted("c", "x", items), Frames("c", "y", (_frame(case="y"),))]
    run = evaluation.evaluate(
        cases, box_detector, _settings(), workers=2, weights=(10, 1)
    )
    assert READS == ["x"]
    assert (
        run.results[0].tally
        == evaluation.evaluate(cases[:1], box_detector, _settings()).results[0].tally
    )


def test_every_case_needs_a_weight_and_there_must_be_a_worker():
    for workers in (1, 2):
        with pytest.raises(EvaluationRefused):
            evaluation.evaluate(
                [Raising()], box_detector, _settings(), workers=workers, weights=(1, 2)
            )
    with pytest.raises(EvaluationRefused):
        parts.heavy_cases((1,), 0)


def test_a_case_whose_frames_may_not_be_shared_is_never_heavy():
    # The fair share of 14 over 4 workers is 3.5: the heaviest case may not
    # be shared, so only the next is.
    assert parts.heavy_cases((1, 9, 4), 4, (True, False, True)) == [2]
    assert parts.heavy_cases((1, 9, 4), 4, (True, True, True)) == [1, 2]
    assert parts.heavy_cases((1, 9, 4), 4, (True, False, False)) == []
    with pytest.raises(EvaluationRefused):
        parts.heavy_cases((1, 9), 4, (True,))


def _added(results):
    """One result of a case's parts' counts, added."""
    whole = dataclasses.replace(results[0], tally=type(results[0].tally)(), part=None)
    whole.clusters = {}
    for each in results:
        parts._add(whole, each)  # pylint: disable = protected-access
    return whole


def _chain(case):
    tokens = []
    for item in case.read():
        tokens.append(parts.stream_token(tokens[-1] if tokens else "", item))
    return tokens


@pytest.mark.parametrize("count", [2, 3, 7])
def test_a_case_s_parts_add_to_the_case(count):
    case = _many_frames("a")
    settings = _settings(plan=injection.InjectionPlan(texts=2))
    (whole,) = evaluation.evaluate([case], box_detector, settings).results
    pieces = evaluation.evaluate(
        [parts.CasePart(case, each, count) for each in range(count)],
        box_detector,
        settings,
    ).results
    assert [(each.part.part, each.part.parts) for each in pieces] == [
        (each, count) for each in range(count)
    ]
    assert all(each.part.raised_at is None for each in pieces)
    # Every part reads the case alike, and records a digest for each of the
    # nine items it read, seven frames and two skipped, each standing for
    # all the items up to it.
    (stream,) = {each.part.stream for each in pieces}
    assert stream.split(",") == _chain(case)
    # No part counts all the case.
    assert all(each.tally != whole.tally for each in pieces)
    added = _added(pieces)
    assert added.tally == whole.tally
    assert added.clusters == whole.clusters


def test_parts_measured_in_workers_add_to_the_case():
    case = _many_frames("a")
    settings = _settings(plan=injection.InjectionPlan(texts=2))
    (whole,) = evaluation.evaluate([case], box_detector, settings).results
    # A part is never shared, however heavy.
    pieces = evaluation.evaluate(
        [parts.CasePart(case, each, 2) for each in range(2)],
        box_detector,
        settings,
        workers=2,
        weights=(90, 10),
    ).results
    added = _added(pieces)
    assert added.tally == whole.tally
    assert added.clusters == whole.clusters


def _earliest(pieces):
    raised = [each for each in pieces if each.part.raised_at is not None]
    return min(raised, key=lambda each: each.part.raised_at).crashed


@pytest.mark.parametrize("count", [1, 2, 3])
@pytest.mark.parametrize(
    "case",
    [
        # Reading raises after four frames.
        RaisingAfter(
            "c", "after", tuple(_frame(case="after", number=n) for n in range(4))
        ),
        # Measuring raises on the third frame, and differently on the fifth.
        Frames(
            "c",
            "picky",
            (
                _frame(case="picky", number=0),
                _frame(case="picky", number=1),
                _frame(np.full(WIDE, 1024, np.uint16), case="picky", number=2),
                _frame(case="picky", number=3),
                _frame(np.full(TALL, 1024, np.uint16), case="picky", number=4),
            ),
        ),
        # Measuring raises on the second frame, before reading raises.
        RaisingAfter(
            "c",
            "both",
            (
                _frame(case="both", number=0),
                _frame(np.full(TALL, 1024, np.uint16), case="both", number=1),
            ),
        ),
        # Reading raises before it gives an item.
        RaisingAtOnce("c", "at-once"),
    ],
    ids=["reading", "measuring", "measuring-first", "reading-at-once"],
)
def test_a_case_s_parts_raise_where_one_process_first_meets_it(case, count):
    settings = _settings()
    (whole,) = evaluation.evaluate([case], picky_detector, settings).results
    assert whole.crashed is not None
    pieces = evaluation.evaluate(
        [parts.CasePart(case, each, count) for each in range(count)],
        picky_detector,
        settings,
    ).results
    assert _earliest(pieces) == whole.crashed
    assert SECRET not in repr(pieces)


def test_a_part_must_be_one_of_its_case_s_parts():
    for part, count in ((2, 2), (-1, 2), (0, 0)):
        with pytest.raises(EvaluationRefused):
            parts.CasePart(_many_frames("a"), part, count)


def test_a_stream_token_stands_for_the_images_read_not_only_their_numbers():
    def frame(value, number):
        return _frame(np.full(SHAPE, value, np.uint16), case="x", number=number)

    token = parts.stream_token
    assert token("", frame(1, 0)) == token("", frame(1, 0))
    # The same number, other stored values or other counting, differ.
    assert token("", frame(1, 0)) != token("", frame(2, 0))
    assert token("", frame(1, 0)) != token(
        "", _frame(np.full(SHAPE, 1, np.uint16), case="x", number=0, modality="MR")
    )
    assert token("", frame(1, 0)) != token(
        "", _frame(np.full(SHAPE, 1, np.uint16), case="x", texts=(_text(1, 1, 4, 4),))
    )
    # Each token stands for every item before it.
    assert token(token("", frame(1, 0)), frame(1, 1)) != token(
        token("", frame(2, 0)), frame(1, 1)
    )
    assert token("", sources.Skipped("a")) != token("", sources.Skipped("b"))
    assert all(
        len(each) == 16 and int(each, 16) >= 0
        for each in (token("", frame(1, 0)), token("", sources.Skipped("a")))
    )


class _Given:
    """A pool that finishes each task as it is given, noting which cases
    were given to it, and which others the schedule still held."""

    def __init__(self, log, name):
        self.schedule = None
        self.log = log
        self.name = name

    def submit(self, function, source, *arguments):
        del function, arguments
        held = [place for place, _ in self.schedule.given.values()]
        self.log.append((self.name, source, held))
        future = concurrent.futures.Future()
        future.set_result(source)
        return future


def test_every_case_whose_frames_may_not_be_shared_goes_to_its_own_process():
    # Large cases among the heaviest and at the end, by weight.
    cases = list(range(6))
    large = [True, True, False, False, True, False]
    log = []
    pool, lane = _Given(log, "pool"), _Given(log, "lane")
    # The scheduler is the module's own, tested here without processes.
    # pylint: disable-next = protected-access
    schedule = parts._Schedule(pool, cases, None, None, 3, large=large, lane=lane)
    pool.schedule = lane.schedule = schedule
    assert schedule.run(list(range(6)), []) == cases
    # Every large case goes to the lane, in order, never with another large
    # case held; the pool takes only the others; and the lane takes the rest
    # once no large case is left.
    given = {
        name: [source for each, source, _ in log if each == name]
        for name in ("pool", "lane")
    }
    assert [each for each in given["lane"] if large[each]] == [0, 1, 4]
    assert not any(large[each] for each in given["pool"])
    for name, source, held in log:
        if large[source]:
            assert not any(large[place] for place in held)
    assert sorted(given["pool"] + given["lane"]) == cases
    assert schedule.lane_future is None
    # A large case needs the lane.
    with pytest.raises(EvaluationRefused):
        # pylint: disable-next = protected-access
        parts._Schedule(pool, cases, None, None, 3, large=large)


def test_each_large_case_is_measured_by_a_process_of_its_own(tmp_path):
    # The lane's process ends after each case it measures, so that the
    # memory one large case's detector session took is not carried into
    # the next, whose frames may be of another shape.
    noted = tmp_path / "processes.txt"
    cases = [_many_frames("a"), _many_frames("b")]
    run = evaluation.evaluate(
        cases,
        ProcessNotingDetector(str(noted)),
        _settings(),
        workers=2,
        weights=(7.0, 7.0),
        shareable=(False, False),
    )
    assert [result.evaluated for result in run.results] == [True, True]
    processes = noted.read_text(encoding="utf-8").split()
    # Seven frames of each case, and two processes, one a case.
    assert len(processes) == 14
    assert len(set(processes)) == 2
    assert len(set(processes[:7])) == len(set(processes[7:])) == 1


def test_the_cases_and_parts_whose_frames_may_not_be_shared_are_large(monkeypatch):
    found = []

    # pylint: disable-next = protected-access
    class Recorded(parts._Schedule):
        def __init__(self, *arguments, **options):
            super().__init__(*arguments, **options)
            found.append((self.large, self.workers, self.lane is not None))

    monkeypatch.setattr(parts, "_Schedule", Recorded)
    cases = [
        parts.CasePart(_many_frames("a"), 0, 2),
        _many_frames("b"),
        Frames("c", "c", (_frame(case="c"),)),
    ]
    one = evaluation.evaluate(cases, box_detector, _settings())
    for shareable, expected in (
        ((False, False, True), ([True, True, False], 2, True)),
        ((True, True, True), ([False, False, False], 3, False)),
    ):
        found.clear()
        run = evaluation.evaluate(
            cases,
            box_detector,
            _settings(),
            workers=3,
            weights=(5, 5, 1),
            shareable=shareable,
        )
        # With a large case, one of the three processes is its own.
        assert found == [expected]
        assert run.results == one.results


@dataclasses.dataclass(frozen=True)
class _Converted(Frames):
    """A case read as converted, as the stand-in reader gives it."""

    converted: bool = True


def test_a_case_read_as_converted_is_never_read_beside_the_workers(monkeypatch):
    # Of three shareable cases of 30, 12, and 10 on two workers, the case
    # of 30 is heavier than a worker's share, so is read here and its
    # frames shared; read as converted, every case is measured whole by a
    # worker, so that no more conversions run at once than the workers.
    found = []

    # pylint: disable-next = protected-access
    class Recorded(parts._Schedule):
        def run(self, light, heavy):
            found.append(list(heavy))
            return super().run(light, heavy)

    monkeypatch.setattr(parts, "_Schedule", Recorded)
    plain = [_many_frames(name) for name in ("a", "b", "c")]
    converted = [_Converted(each.collection, each.case, each.frames) for each in plain]
    assert parts.read_as_converted(converted[0])
    assert not parts.read_as_converted(plain[0])
    for cases, heavy in ((plain, [0]), (converted, [])):
        found.clear()
        one = evaluation.evaluate(cases, box_detector, _settings())
        run = evaluation.evaluate(
            cases, box_detector, _settings(), workers=2, weights=(30, 12, 10)
        )
        assert found == [heavy]
        assert run.results == one.results
