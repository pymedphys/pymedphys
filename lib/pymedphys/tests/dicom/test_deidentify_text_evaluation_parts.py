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


# Each read of a counted case, in this process.
READS = []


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
    for case in (measured_first, read_first, skipped_then_wide, wide_then_tall):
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
