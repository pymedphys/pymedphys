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

# pylint: disable = too-many-lines
# One module for a case's measure and the summary of the measures, whose
# counts and their keys the summary reads.

"""Measure the text detector's sensitivity and false positives (D-056).

:func:`evaluate` gives each frame of each case
(:class:`~.text_evaluation_sources.CaseSource`) to a detector
(:class:`~.text_evaluation_detector.MeasuredDetector`) once for each pass,
which gives the boxes of every point: for a model that gives probability
maps (:class:`~.text_evaluation_detector.EvaluationDetector`), every point of
a post-processing grid from one pass of the network
(:func:`~.text_evaluation_detector.grid_boxes`); for one that gives boxes
(:class:`~.text_evaluation_detector.BoxModelDetector`), each of the model's
own settings. It counts, for every point:

sensitivity
    for each piece of text in a frame
    (:class:`~.text_evaluation_frames.BurnedText`), whether the boxes cover
    every pixel of its ink, the pixels whose coverage is more than half
    (**fully covered**, the headline, since any uncovered ink can leak);
    whether they cover every pixel with any coverage; and the share of its
    ink covered;
false positives
    for each frame without text, whether it has a region, how many, the
    share of its pixels blacked out, the share of its tissue
    (:func:`~.text_evaluation_frames.tissue_mask`) blacked out, the share
    of the blacked-out pixels over tissue, and where its regions lie
    (:func:`~.text_evaluation_injection.zone_of`): corners and edges, where
    annotations sit, or the centre;
away from text
    the same for frames with text, counting only the boxes that meet no
    text's zone (:meth:`~.text_evaluation_frames.BurnedText.zone`);
where text is unknown
    the same for frames whose text as read is unknown
    (:data:`~.text_evaluation_frames.KNOWN_TEXT`), such as a clinic's RT
    Images, as they are and away from the text injected into them: their
    regions may be text, so they are counted apart, never as false
    positives.

Each frame is measured as it is read (where frames without text are
measured, or it holds text, such as text that an answer key or annotation
marks) and, where an :class:`~.text_evaluation_injection.InjectionPlan` is
given, again with the plan's text burned in clear of any text it holds;
that pass counts only the injected text, which the first counted.

Each count is kept overall and by **strata**: the frame's collection, IOD,
modality, slice size, spacing, photometric interpretation, phantom, and what
is known of its text, and each text's truth (injected or annotated), font,
height in pixels and in millimetres, contrast, polarity, style,
orientation, position, content, and zone, singly and in the crosses
that the acceptance criteria need (IOD by contrast by height). Each share
has a Wilson interval; overall and for each IOD, a percentile interval from
a bootstrap that resamples subjects, since frames of one subject are
correlated: a case's subject (:func:`subject_of`) is its patient, where its
source knows it, and otherwise the case itself.

Cases are split (:func:`split_of`) by a rule fixed here: about two-thirds
for tuning and one-third held out, by a SHA-256 of the collection and the
case's subject, so that the split needs no list of cases and names none,
and no subject is in both parts; a collection can be held out whole. A run
evaluates one part, or both.

:func:`summarise` gives the counts, and nothing else, for JSON
(:data:`FORMAT`);
:func:`~.text_evaluation_criteria.assess` checks a summary against
acceptance criteria, which are parameters, set before tuning; none are
built in. A case whose frames raise is counted by the
exception's type and place, never its message, and its frames are dropped.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import importlib.metadata
import platform
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from pymedphys._imports import numpy as np

from .face_validation import PIXEL_SPACING, SHARE, Bins, crash_site
from .pixel_text_validation import SLICE_SIDE
from .text_detection import TextBox
from .text_evaluation_detector import (
    MeasuredDetector,
    PostProcessing,
)
from .text_evaluation_frames import (
    BurnedText,
    EvaluationFrame,
    EvaluationRefused,
    tissue_mask,
)
from .text_evaluation_injection import InjectionPlan, inject, zone_of
from .text_evaluation_intervals import cluster_bootstrap, seed_of, wilson
from .text_evaluation_benchmarks import tier_of
from .text_evaluation_models import BoxPoint
from .text_evaluation_parts import (
    CaseMeasures,
    CasePart,
    PartOf,
    check_workers,
    measured_in_workers,
    measured_part,
)
from .text_evaluation_sources import CaseSource, Skipped

FORMAT = "pymedphys-deid-text-detector-evaluation/3"
SPLITS = ("tuning", "held-out")
EVALUATED = (*SPLITS, "all")
SPLIT_SALT = "pymedphys-text-detector-evaluation-split/1"
# Seeds the bootstrap's resampling, apart from FORMAT, so that a new label
# for the summary's layout leaves every interval where it was; the label the
# first summaries were seeded with.
BOOTSTRAP_SALT = "pymedphys-deid-text-detector-evaluation/1"
SPLIT_RULE = (
    "A case is held out where its collection is held out whole, or where the "
    f"first 8 bytes of the SHA-256 of '{SPLIT_SALT}', its subject's namespace "
    "(shared by collections sharing patients, else its collection), and its "
    "subject (its patient, else the case), joined by NUL and read as a big-endian "
    "integer, are a multiple of 3; else it is for tuning. Bootstrap units are subjects."
)
FRAME_DIMENSIONS = (
    "collection",
    "iod",
    "modality",
    "slice_side",
    "pixel_spacing",
    "photometric",
    "background",
    "known_text",
    "tier",
)
TEXT_DIMENSIONS = (
    "truth",
    "font",
    "height",
    "height_px",
    "height_mm",
    "contrast",
    "contrast_drawn",
    "polarity",
    "style",
    "orientation",
    "position",
    "content",
    "zone",
)
# The crosses of strata that the acceptance criteria read: sensitivity by
# IOD, contrast, and height in frame pixels, however the height was drawn;
# false positives by IOD and slice size; and texts missed by tier and truth.
CROSSES = (
    ("iod", "contrast", "height_px"),
    ("iod", "slice_side"),
    ("tier", "truth"),
)
# A text's ink is its pixels of more coverage than this.
INK_LEVEL = 0.5
HEIGHT_MM = Bins("mm", (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 7.5, 10.0, 15.0))
# A text's cap height in frame pixels, with an edge at the criteria's floor
# of 7 pixels.
HEIGHT_PX = Bins("px", (0.0, 3.0, 5.0, 7.0, 10.0, 14.0, 20.0, 28.0, 40.0))
FRAME_AREA = Bins(
    "share of the frame",
    (0.0, 0.0005, 0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2),
)
# Each case's counts that the bootstrap resamples, by position.
_CLUSTER_FIELDS = (
    "texts",
    "fully_covered",
    "frames",
    "frames_with_a_region",
    "tissue",
    "tissue_blacked_out",
)
# The kinds of frame measure, by their names in the summary.
_KINDS = {
    "negative": "false_positives",
    "away": "away_from_text",
    "unknown": "text_unknown",
    "unknown-away": "text_unknown_away_from_injected",
}


def subject_of(source: object) -> str:
    """The subject that a case's frames are of, which the split keeps in
    one part and the bootstrap resamples whole: the source's ``subject``
    where it gives one, a private key of its patient that no summary or
    report names, and otherwise its case."""
    subject = getattr(source, "subject", None)
    if subject is None:
        return str(getattr(source, "case"))
    if not isinstance(subject, str) or not subject:
        raise EvaluationRefused("A case's subject must be a name.")
    return subject


def namespace_of(source: object) -> str:
    """Where a case's subject is named, by which the split and the bootstrap
    key it: the source's ``subject_namespace``, which collections that hold
    the same patients share, or else its collection."""
    namespace = getattr(source, "subject_namespace", None)
    if namespace is None:
        return str(getattr(source, "collection"))
    if not isinstance(namespace, str) or not namespace:
        raise EvaluationRefused("A case's subject namespace must be a name.")
    return namespace


def split_of(
    collection: str,
    case: str,
    held_out_collections: Iterable[str] = (),
    *,
    namespace: str | None = None,
) -> str:
    """The part of the split that a case belongs to, by :data:`SPLIT_RULE`,
    for a case's subject (:func:`subject_of`) as ``case``, named in
    ``namespace`` (:func:`namespace_of`), its collection by default."""
    if collection in set(held_out_collections):
        return "held-out"
    named = collection if namespace is None else namespace
    digest = hashlib.sha256("\0".join((SPLIT_SALT, named, case)).encode()).digest()
    return "held-out" if int.from_bytes(digest[:8], "big") % 3 == 0 else "tuning"


@dataclasses.dataclass(frozen=True)
class EvaluationSettings:
    """What :func:`evaluate` measures.

    Attributes
    ----------
    points : tuple of PostProcessing or of BoxPoint
        The grid, or a box model's settings
        (:class:`~.text_evaluation_models.BoxPoint`), all of one class; the
        first point is the baseline that the criteria compare others with,
        by default.
    plan : InjectionPlan or None
        The text to burn into frames without text; None burns none.
    negatives : bool
        Whether frames without text are also measured as they are.
    evaluated : str
        ``"tuning"``, ``"held-out"``, or ``"all"``: which part of the split
        is evaluated.
    held_out_collections : tuple of str
        Collections held out whole.
    crosses : tuple of tuple of str
        Crosses of strata to count, beside each stratum singly.
    """

    points: tuple[PostProcessing, ...] | tuple[BoxPoint, ...]
    plan: InjectionPlan | None = None
    negatives: bool = True
    evaluated: str = "tuning"
    held_out_collections: tuple[str, ...] = ()
    crosses: tuple[tuple[str, ...], ...] = CROSSES

    def __post_init__(self):
        if not self.points:
            raise EvaluationRefused("The grid must have a point.")
        if len({type(point) for point in self.points}) != 1:
            raise EvaluationRefused("The points must all be of one class.")
        if self.evaluated not in EVALUATED:
            raise EvaluationRefused("The part evaluated must be a known one.")
        known = set(FRAME_DIMENSIONS) | set(TEXT_DIMENSIONS)
        if not all(cross and set(cross) <= known for cross in self.crosses):
            raise EvaluationRefused("A cross must be of known strata.")
        if not (self.negatives or self.plan is not None):
            raise EvaluationRefused("Something must be measured.")

    @property
    def dimensions(self) -> tuple[tuple[str, ...], ...]:
        """Every grouping counted: overall, each stratum, and the crosses."""
        singles = tuple((each,) for each in (*FRAME_DIMENSIONS, *TEXT_DIMENSIONS))
        return ((), *singles, *self.crosses)


@dataclasses.dataclass
class Tally:
    """Counts, which merge by adding; for :func:`summarise` alone.

    Keys of ``texts`` are a point's index, a grouping, and its values; of
    ``frames``, also the kind, a key of :data:`_KINDS`. Each value of
    ``texts`` is the texts, those fully covered, those fully covered with
    any coverage, those missed, with none of their ink covered, then the
    texts in each bin of :data:`SHARE` by the share of ink covered; of ``frames``, the frames, those with a region, the
    regions, the pixels, those blacked out, the tissue, the tissue blacked
    out, then the frames with a region in each bin of :data:`FRAME_AREA`.
    """

    texts: dict[tuple, list[int]] = dataclasses.field(default_factory=dict)
    frames: dict[tuple, list[int]] = dataclasses.field(default_factory=dict)
    zones: dict[tuple, int] = dataclasses.field(default_factory=dict)
    counts: dict[tuple, int] = dataclasses.field(default_factory=dict)

    def add(self, other: Tally) -> None:
        for mine, theirs in (
            (self.texts, other.texts),
            (self.frames, other.frames),
        ):
            for key, values in theirs.items():
                if key in mine:
                    mine[key] = [a + b for a, b in zip(mine[key], values)]
                else:
                    mine[key] = list(values)
        for mine_counts, their_counts in (
            (self.zones, other.zones),
            (self.counts, other.counts),
        ):
            for key, value in their_counts.items():
                mine_counts[key] = mine_counts.get(key, 0) + value

    def count(self, *key: str, by: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + by


@dataclasses.dataclass
class CaseResult:
    """One case's counts, with no name of it but a public one.

    Attributes
    ----------
    collection : str
    split : str
    evaluated : bool
        Whether its part of the split was evaluated.
    tally : Tally
    clusters : dict
        By ``(point, grouping, value)``, for every point overall, by IOD,
        and by each cross, the counts of :data:`_CLUSTER_FIELDS`, for the
        bootstrap.
    crashed : str or None
        Where its frames raised, if they did.
    public : dict or None
        For a case of a public collection that names it by public
        identifiers, those and its licence and DOI, for the per-case report
        (:mod:`~.text_evaluation_cases`); the summary never reads them.
    subject : str
        Its subject (:func:`subject_of`), whose cases' clusters the
        bootstrap resamples as one; no summary or report names it.
    namespace : str
        Where its subject is named (:func:`namespace_of`).
    part : PartOf or None
        For a part of a case split across shards, which part, and where it
        raised (:mod:`~.text_evaluation_parts`).
    """

    collection: str
    split: str
    evaluated: bool
    tally: Tally = dataclasses.field(default_factory=Tally)
    clusters: dict[tuple, list[int]] = dataclasses.field(default_factory=dict)
    crashed: str | None = None
    public: dict[str, str] | None = None
    subject: str = dataclasses.field(default="", repr=False)
    namespace: str = dataclasses.field(default="", repr=False)
    part: PartOf | None = None


@dataclasses.dataclass
class Evaluation:
    """Every case's results, in the order of the cases, and what made them."""

    settings: EvaluationSettings
    detector: Mapping[str, object]
    results: list[CaseResult]


def evaluate(
    cases: Sequence[CaseSource],
    detector: Callable[[], MeasuredDetector],
    settings: EvaluationSettings,
    *,
    workers: int = 1,
    weights: Sequence[float] | None = None,
    shareable: Sequence[bool] | None = None,
) -> Evaluation:
    """Measure the cases, as the module describes.

    Parameters
    ----------
    cases : sequence of CaseSource
        Picklable where ``workers`` is more than one.
    detector : callable
        Makes the detector; called once in each worker, so picklable where
        ``workers`` is more than one, as a class or a
        :func:`functools.partial` of one is.
    settings : EvaluationSettings
    workers : int
        Processes that measure the cases; one measures them here.
    weights : sequence of float, optional
        About how long each case takes, with which workers share the frames
        of a large case (:mod:`~.text_evaluation_parts`), to the same results.
    shareable : sequence of bool, optional
        Whether each case's frames may be shared, where it is large; all
        may be where None.
    """
    check_workers(len(cases), workers, weights, shareable)
    made = detector()
    if workers == 1:
        results = [_case(each, made, settings) for each in cases]
    else:
        measures = CaseMeasures(_case, _head, _frame, _crashed)
        results = measured_in_workers(
            cases,
            detector,
            settings,
            measures,
            workers=workers,
            weights=weights,
            shareable=shareable,
        )
    return Evaluation(settings, dict(made.method), results)


def _case(
    source: CaseSource, detector: MeasuredDetector, settings: EvaluationSettings
) -> CaseResult:
    if isinstance(source, CasePart):
        measures = CaseMeasures(_case, _head, _frame, _crashed)
        return measured_part(source, detector, settings, measures)
    result = _head(source, settings)
    if not result.evaluated:
        return result
    try:
        for item in source.read():
            if isinstance(item, Skipped):
                result.tally.count("skipped", item.reason)
                continue
            _frame(item, detector, settings, result)
    # A case that raises is counted by where, and its counts dropped; the
    # message, which could quote a value, is never kept.
    except Exception as error:  # pylint: disable = broad-exception-caught
        return _crashed(result, crash_site(error))
    return result


def case_head(source: CaseSource, settings: EvaluationSettings) -> CaseResult:
    """A case's result before any of its items is counted: its collection,
    its part of the split, and whether that part is measured."""
    return _head(source, settings)


def _head(source: CaseSource, settings: EvaluationSettings) -> CaseResult:
    """A case's result before any of its items is counted."""
    subject = subject_of(source)
    namespace = namespace_of(source)
    split = split_of(
        source.collection,
        subject,
        settings.held_out_collections,
        namespace=namespace,
    )
    public = getattr(source, "public", None)
    public = (
        {str(key): str(value) for key, value in public.items()}
        if isinstance(public, Mapping)
        else None
    )
    return CaseResult(
        source.collection,
        split,
        settings.evaluated in ("all", split),
        public=public,
        subject=subject,
        namespace=namespace,
    )


def _crashed(head: CaseResult, site: str) -> CaseResult:
    """The result of a case that raised at ``site``, without its counts."""
    return CaseResult(
        head.collection,
        head.split,
        head.evaluated,
        crashed=site,
        public=head.public,
        subject=head.subject,
    )


def _frame(
    frame: EvaluationFrame,
    detector: MeasuredDetector,
    settings: EvaluationSettings,
    result: CaseResult,
) -> None:
    tally = result.tally
    strata = frame_strata(frame)
    tally.count("frames", strata["iod"])
    tissue = tissue_mask(frame)
    unknown = frame.known_text == "unknown"
    measure = functools.partial(
        _measure,
        detector=detector,
        tissue=tissue,
        strata=strata,
        settings=settings,
        result=result,
    )
    if frame.texts or settings.negatives:
        kind = "unknown" if unknown else ("away" if frame.texts else "negative")
        measure(frame, kind=kind, first=0)
    if settings.plan is None:
        return
    if frame.rgb:
        tally.count("not-injected", "rgb")
        return
    injected = inject(frame, settings.plan)
    for reason, count in injected.not_placed.items():
        tally.count("not-placed", reason, by=count)
    if len(injected.frame.texts) > len(frame.texts):
        kind = "unknown-away" if unknown else "away"
        measure(injected.frame, kind=kind, first=len(frame.texts))


def frame_strata(frame: EvaluationFrame) -> dict[str, str]:
    """A frame's strata, as the module lists them, never a value of it."""
    return {
        "collection": frame.collection,
        "iod": frame.iod,
        "modality": frame.modality,
        "slice_side": _label(SLICE_SIDE, max(frame.shape)),
        "pixel_spacing": (
            "unknown"
            if frame.pixel_spacing is None
            else _label(PIXEL_SPACING, frame.pixel_spacing)
        ),
        "photometric": frame.photometric,
        "background": frame.background or "none",
        "known_text": frame.known_text,
        "tier": frame.tier,
    }


def _label(bins: Bins, value: float) -> str:
    edges = bins.counts(())["bins"][bins.index(value)]
    low, high = edges["from"], edges["to"]
    if low is None:
        return f"below {high:g} {bins.unit}"
    if high is None:
        return f"{low:g} {bins.unit} or more"
    return f"{low:g} to under {high:g} {bins.unit}"


@dataclasses.dataclass(frozen=True)
class _Covered:
    """What one set of boxes blacks out of a frame."""

    texts: tuple[tuple[bool, bool, float], ...]
    regions: int
    blacked_out: int
    tissue_blacked_out: int
    zones: tuple[str, ...]


def _measure(
    frame: EvaluationFrame,
    *,
    detector: MeasuredDetector,
    tissue: np.ndarray,
    strata: Mapping[str, str],
    settings: EvaluationSettings,
    result: CaseResult,
    kind: str,
    first: int,
) -> None:
    """Count one pass over a frame, as the module describes: its texts from
    ``first`` for sensitivity, and its regions clear of every text's zone as
    ``kind``."""
    boxes_of_points = detector.boxes_of_points(frame, settings.points)
    shape = frame.shape
    inks = [(text.ink(shape, INK_LEVEL), text.ink(shape, 0.0)) for text in frame.texts]
    zones = np.zeros(shape, bool)
    zone_boxes = [text.zone(shape) for text in frame.texts]
    for zone in zone_boxes:
        zones[zone.top : zone.bottom, zone.left : zone.right] = True
    text_strata = [_text_strata(text, frame, strata) for text in frame.texts]
    pixels = shape[0] * shape[1]
    tissue_pixels = int(np.count_nonzero(tissue))
    groupings = settings.dimensions
    measured: dict[tuple[TextBox, ...], _Covered] = {}
    tally = result.tally
    for index, boxes in enumerate(boxes_of_points):
        if boxes not in measured:
            measured[boxes] = _covered(boxes, inks, zone_boxes, zones, tissue)
        covered = measured[boxes]
        for each, (full, full_any, share) in zip(
            text_strata[first:], covered.texts[first:]
        ):
            row = [1, int(full), int(full_any), int(share == 0.0)]
            row += [0] * len(SHARE.edges)
            row[4 + SHARE.index(share)] = 1
            for grouping in groupings:
                key = (
                    index,
                    grouping,
                    tuple(each.get(name, "none") for name in grouping),
                )
                _added(tally.texts, key, row)
            _cluster(result, index, each, settings, [1, int(full), 0, 0, 0, 0])
        area = covered.blacked_out / pixels
        row = [
            1,
            int(covered.regions > 0),
            covered.regions,
            pixels,
            covered.blacked_out,
            tissue_pixels,
            covered.tissue_blacked_out,
        ] + [0] * len(FRAME_AREA.edges)
        if covered.regions:
            row[7 + FRAME_AREA.index(area)] = 1
        for grouping in groupings:
            if any(name in TEXT_DIMENSIONS for name in grouping):
                continue
            key = (index, kind, grouping, tuple(strata[name] for name in grouping))
            _added(tally.frames, key, row)
        if kind == "negative":
            _cluster(
                result,
                index,
                strata,
                settings,
                [
                    0,
                    0,
                    1,
                    int(covered.regions > 0),
                    tissue_pixels,
                    covered.tissue_blacked_out,
                ],
            )
        for zone in covered.zones:
            key = (index, kind, zone)
            tally.zones[key] = tally.zones.get(key, 0) + 1


def _added(table: dict[tuple, list[int]], key: tuple, row: Sequence[int]) -> None:
    existing = table.get(key)
    if existing is None:
        table[key] = list(row)
    else:
        for position, value in enumerate(row):
            existing[position] += value


def _cluster(
    result: CaseResult,
    point: int,
    strata: Mapping[str, str],
    settings: EvaluationSettings,
    row: Sequence[int],
) -> None:
    """Add a text's or a frame's counts to its case's, overall, by IOD, and
    by each cross that its strata give."""
    for grouping in _bootstrapped(settings):
        if not all(name in strata for name in grouping):
            continue
        value = tuple(strata[name] for name in grouping)
        _added(result.clusters, (point, grouping, value), row)


def _bootstrapped(settings: EvaluationSettings) -> tuple[tuple[str, ...], ...]:
    """The groupings whose shares get the bootstrap's intervals."""
    return ((), ("iod",), *settings.crosses)


def _text_strata(
    text: BurnedText, frame: EvaluationFrame, strata: Mapping[str, str]
) -> dict[str, str]:
    found = {**strata, **{name: "none" for name in TEXT_DIMENSIONS}}
    found.update(
        {key: value for key, value in text.strata.items() if key in TEXT_DIMENSIONS}
    )
    found["height_px"] = _label(HEIGHT_PX, text.height)
    if frame.pixel_spacing is not None:
        found["height_mm"] = _label(HEIGHT_MM, text.height * frame.pixel_spacing)
    else:
        found["height_mm"] = "unknown"
    if found["zone"] == "none":
        found["zone"] = zone_of(text.extent, frame.shape)
    return found


def _covered(
    boxes: Sequence[TextBox],
    inks: Sequence[tuple[np.ndarray, np.ndarray]],
    zone_boxes: Sequence[TextBox],
    zones: np.ndarray,
    tissue: np.ndarray,
) -> _Covered:
    shape = tissue.shape
    covered = np.zeros(shape, bool)
    for box in boxes:
        covered[box.top : box.bottom, box.left : box.right] = True
    texts = []
    for core, any_ink in inks:
        ink = core if core.any() else any_ink
        hits = covered[ink]
        texts.append(
            (
                bool(hits.all()),
                bool(covered[any_ink].all()),
                float(hits.mean()) if hits.size else 0.0,
            )
        )
    away = [box for box in boxes if not any(_meet(box, zone) for zone in zone_boxes)]
    blacked = np.zeros(shape, bool)
    for box in away:
        blacked[box.top : box.bottom, box.left : box.right] = True
    blacked &= ~zones
    return _Covered(
        texts=tuple(texts),
        regions=len(away),
        blacked_out=int(np.count_nonzero(blacked)),
        tissue_blacked_out=int(np.count_nonzero(blacked & tissue)),
        zones=tuple(zone_of(box, shape) for box in away),
    )


def _meet(first: TextBox, second: TextBox) -> bool:
    return (
        first.top < second.bottom
        and second.top < first.bottom
        and first.left < second.right
        and second.left < first.right
    )


def summarise(evaluation: Evaluation, *, replicates: int = 2000) -> dict[str, Any]:
    """Return the evaluation's counts, as the module describes, for JSON.

    Every point's counts are given by every stratum and cross, since the
    acceptance criteria compare each point with the baseline in every
    stratum (:func:`~.text_evaluation_criteria.assess`); the page
    (:func:`~.text_evaluation_markdown.markdown`) may show fewer.

    Parameters
    ----------
    evaluation : Evaluation
    replicates : int
        The bootstrap's replicates.
    """
    return summary_of(
        evaluation.settings,
        evaluation.detector,
        totals(evaluation.results),
        replicates=replicates,
    )


@dataclasses.dataclass
class Totals:
    """What a summary takes from the cases, none of it by their order: the
    evaluated cases' tally; the bootstrap's clusters (:func:`_by_subject`),
    in any order; each collection's cases, those evaluated, and those that
    raised, by where; and the cases in each part of the split."""

    tally: Tally
    clusters: list[dict[tuple, list[int]]]
    collections: dict[str, dict[str, Any]]
    parts: dict[str, int]


def totals(results: Sequence[CaseResult]) -> Totals:
    """The totals of the cases' results."""
    tally = Tally()
    evaluated = [each for each in results if each.evaluated]
    for each in evaluated:
        tally.add(each.tally)
    return Totals(
        tally,
        _by_subject(each for each in evaluated if each.crashed is None),
        _collections(results),
        {part: sum(each.split == part for each in results) for part in SPLITS},
    )


def summary_of(
    settings: EvaluationSettings,
    detector: Mapping[str, object],
    found: Totals,
    *,
    replicates: int = 2000,
) -> dict[str, Any]:
    """The summary (:func:`summarise`) of the cases whose totals are given."""
    tally = found.tally
    return {
        "format": FORMAT,
        "software": _software(),
        "detector": _plain(detector),
        "tier": tier_of(detector),
        "plan": None if settings.plan is None else settings.plan.described(),
        "negatives": settings.negatives,
        "split": {
            "rule": SPLIT_RULE,
            "evaluated": settings.evaluated,
            "held_out_collections": sorted(settings.held_out_collections),
            "cases": {part: found.parts.get(part, 0) for part in SPLITS},
        },
        "collections": {
            name: {**entry, "crashed": dict(sorted(entry["crashed"].items()))}
            for name, entry in sorted(found.collections.items())
        },
        "frames": _counted(tally, "frames"),
        "skipped": _counted(tally, "skipped"),
        "not_placed": _counted(tally, "not-placed"),
        "not_injected": _counted(tally, "not-injected"),
        "points": [
            _point(index, point, tally, found.clusters, settings, replicates)
            for index, point in enumerate(settings.points)
        ],
    }


def _by_subject(results: Iterable[CaseResult]) -> list[dict[tuple, list[int]]]:
    """The bootstrap's clusters: the counts of each subject's cases, added,
    in the order that each subject first appears."""
    found: dict[tuple[str, str], dict[tuple, list[int]]] = {}
    for result in results:
        namespace = result.namespace or result.collection
        merged = found.setdefault((namespace, result.subject), {})
        for key, row in result.clusters.items():
            _added(merged, key, row)
    return list(found.values())


def _collections(results: Sequence[CaseResult]) -> dict[str, Any]:
    found: dict[str, dict[str, Any]] = {}
    for each in results:
        entry = found.setdefault(
            each.collection,
            {"cases": 0, "evaluated": 0, "crashed": {}},
        )
        entry["cases"] += 1
        entry["evaluated"] += int(each.evaluated and each.crashed is None)
        if each.crashed is not None:
            entry["crashed"][each.crashed] = entry["crashed"].get(each.crashed, 0) + 1
    return {name: found[name] for name in sorted(found)}


def _counted(tally: Tally, kind: str) -> dict[str, int]:
    return dict(
        sorted((key[1], value) for key, value in tally.counts.items() if key[0] == kind)
    )


def _point(
    index: int,
    point: PostProcessing | BoxPoint,
    tally: Tally,
    clusters: Sequence[Mapping[tuple, list[int]]],
    settings: EvaluationSettings,
    replicates: int,
) -> dict[str, Any]:
    groupings = [grouping for grouping in settings.dimensions if grouping]
    entry: dict[str, Any] = {
        "index": index,
        "post_processing": point.described(),
        **_measures(index, (), (), tally),
        "zones": {
            kind: {
                zone: tally.zones.get((index, kind, zone), 0)
                for zone in ("corner", "edge", "centre")
            }
            for kind in _KINDS
        },
        "by": {},
    }
    _intervals(entry, index, (), (), clusters, replicates)
    for grouping in groupings:
        values = sorted(
            {key[2] for key in tally.texts if key[0] == index and key[1] == grouping}
            | {
                key[3] for key in tally.frames if key[0] == index and key[2] == grouping
            },
            key=_in_order,
        )
        # A frame has no text dimension, so a grouping with one counts only
        # texts; its frames' measures would be empty, not zero.
        per_text = any(name in TEXT_DIMENSIONS for name in grouping)
        rows = []
        for value in values:
            row = {
                "value": dict(zip(grouping, value)),
                **_measures(index, grouping, value, tally),
            }
            if per_text:
                for name in _KINDS.values():
                    del row[name]
            if grouping in _bootstrapped(settings):
                _intervals(row, index, grouping, value, clusters, replicates)
            rows.append(row)
        entry["by"]["+".join(grouping)] = rows
    return entry


_NUMBER = re.compile(r"(\d+(?:\.\d+)?)")


def _in_order(value: tuple) -> tuple:
    """Order a stratum's labels by the numbers in them, so that bins of
    contrast, height, or spacing read from low to high."""
    return tuple(
        tuple(
            (0, float(part), "") if position % 2 else (1, 0.0, part)
            for position, part in enumerate(_NUMBER.split(str(each)))
        )
        for each in value
    )


def _measures(
    index: int, grouping: tuple[str, ...], value: tuple, tally: Tally
) -> dict[str, Any]:
    texts = tally.texts.get((index, grouping, value))
    found: dict[str, Any] = {"sensitivity": _sensitivity(texts)}
    for kind, name in _KINDS.items():
        found[name] = _false_positives(tally.frames.get((index, kind, grouping, value)))
    return found


def _sensitivity(row: Sequence[int] | None) -> dict[str, Any]:
    row = list(row) if row is not None else [0] * (4 + len(SHARE.edges))
    texts, full, full_any, missed = row[:4]
    bins = SHARE.counts(())
    for position, each in enumerate(bins["bins"]):
        each["count"] = row[4 + position]
    return {
        "texts": texts,
        "fully_covered": full,
        "share": full / texts if texts else None,
        "wilson": _pair(wilson(full, texts)),
        "fully_covered_any_ink": full_any,
        "partly_covered": texts - full - missed,
        "missed": missed,
        "ink_covered": bins,
    }


def _false_positives(row: Sequence[int] | None) -> dict[str, Any]:
    row = list(row) if row is not None else [0] * (7 + len(FRAME_AREA.edges))
    frames, with_region, regions, pixels, blacked, tissue, tissue_blacked = row[:7]
    bins = FRAME_AREA.counts(())
    for position, each in enumerate(bins["bins"]):
        each["count"] = row[7 + position]
    return {
        "frames": frames,
        "with_a_region": with_region,
        "share": with_region / frames if frames else None,
        "wilson": _pair(wilson(with_region, frames)),
        "regions": regions,
        "pixels_blacked_out": blacked / pixels if pixels else None,
        "tissue_blacked_out": tissue_blacked / tissue if tissue else None,
        "blacked_out_over_tissue": tissue_blacked / blacked if blacked else None,
        "area_of_frames_with_a_region": bins,
    }


def _intervals(
    entry: dict[str, Any],
    index: int,
    grouping: tuple[str, ...],
    value: tuple,
    clusters: Sequence[Mapping[tuple, list[int]]],
    replicates: int,
) -> None:
    """Add the bootstrap's intervals over cases to an entry's shares: its
    sensitivity's, and, where it counts frames, its false positives'."""
    key = (index, grouping, value)
    rows = np.array(
        [each.get(key, [0] * len(_CLUSTER_FIELDS)) for each in clusters],
        dtype=np.float64,
    ).reshape(-1, len(_CLUSTER_FIELDS))
    seed = seed_of(BOOTSTRAP_SALT, index, "+".join(grouping), *value)
    entry["sensitivity"]["bootstrap"] = _pair(
        cluster_bootstrap(rows[:, 1], rows[:, 0], replicates=replicates, seed=seed)
    )
    if "false_positives" not in entry:
        return
    entry["false_positives"]["bootstrap"] = _pair(
        cluster_bootstrap(rows[:, 3], rows[:, 2], replicates=replicates, seed=seed + 1)
    )
    entry["false_positives"]["tissue_blacked_out_bootstrap"] = _pair(
        cluster_bootstrap(rows[:, 5], rows[:, 4], replicates=replicates, seed=seed + 2)
    )


def _pair(interval: tuple[float, float] | None) -> list[float] | None:
    return None if interval is None else [interval[0], interval[1]]


def _software() -> dict[str, str]:
    versions = {"python": platform.python_version()}
    for package in ("pymedphys", "numpy", "scipy", "pydicom", "onnxruntime", "pillow"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = "unknown"
    return versions


def _plain(value: object) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain(each) for key, each in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(each) for each in value]
    return value
