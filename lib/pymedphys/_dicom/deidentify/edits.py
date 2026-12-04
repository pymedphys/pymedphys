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
# One module gives every planned element its edit, so it is long.

"""Work out what each planned element of a data set becomes.

The walker's second step takes an instance's plan
(:func:`~pymedphys._dicom.deidentify.walker.plan_instance`) and its source
evidence, decodes only the values that the plan's consumers need, and gives
each element of the data set, in file order, an :class:`Edit`:

- K keeps the element, which is to be written from its source bytes;
- X removes it, as it does each descendant of a removed sequence, whose
  values are still decoded and collected where they can be;
- Z empties it (D-021);
- D replaces it with its VR's dummy value, or the second one where the
  source value equals the first, or, for a UI value, its keyed replacement
  (:func:`~pymedphys._dicom.deidentify.dummy_values.values_for_d`); D
  replaces Person Identification Code Sequence (0040,1101), Institution Code
  Sequence (0008,0082) in an item of Interlock Resolution User Sequence
  (300A,0746), and Referenced Performed Procedure Step Sequence
  (0008,1111), whose source items are removed with them, with their
  reviewed dummy items, built from each source
  item's compared values
  (:func:`~pymedphys._dicom.deidentify.dummy_values.items_for_d`, D-021),
  and ICC Profile (0028,2000) with the source profile cleaned of everything
  but its colorimetry, or a fixed sRGB profile where it cannot be cleaned
  (:func:`~pymedphys._dicom.deidentify.dummy_values.icc_profile_outcome`);
  D keeps Verifying Observer Sequence (0040,A073) as a container, as K does,
  whose items keep only the attributes that the plan does not remove
  (:func:`~pymedphys._dicom.deidentify.walker.descends`, D-021);
- U replaces each UID that the pinned tables do not register with its keyed
  replacement, and keeps each that they do
  (:func:`~pymedphys._dicom.deidentify.uids.transform_uid`).

Patient's Name (0010,0010) and Patient ID (0010,0020) at the top level of
the data set take the subject's keyed pseudonyms under Z and D (D-005),
given the subject's identity, which the run resolves across its instances;
without one, their edits are pending. Series Number (0020,0011), wherever Z
or D applies to it, takes its rank in the numbering of the study that holds
the series it numbers, which the run gives
(:mod:`~pymedphys._dicom.deidentify.series_numbers`); a value that takes no
rank, being empty, not one number, or without a numbering or not in it, is
emptied under Z and given D's dummy value under D, and without any
numberings its edit is pending. The Observation DateTime (0040,A032) of a
Procedure Log's entries takes, under D, the dummy datetime of its rank, which
the run gives
(:func:`~pymedphys._dicom.deidentify.content_items.log_dummy_datetimes`), and
the Text Value (0040,A160) of an Imaging Agent Identifier or an implant
Component ID, or of a reference to one, the dummy value of its agent's or
component's rank
(:attr:`~pymedphys._dicom.deidentify.content_items.ContentItemPlan.dummy_texts`).
A required Tracking ID (0062,0020), and the Text Value of a Tracking
Identifier, takes under D a keyed token of its label, and an instance in
which one token would merge two findings is sequestered
(:mod:`~pymedphys._dicom.deidentify.tracking_ids`, D-064). C cleans the value
(D-009), so its edit is pending, for a later step to give.

It also collects, for the residual search
(:mod:`~pymedphys._dicom.deidentify.residuals`), each value that is removed
or replaced, with the VR and character set it was read in. A value that is
only collected and cannot be decoded is listed as not collected, with a
reason that holds no value: the transformation may proceed, but whether the
instance may be released is for the release gate to decide. Where a value
that the action needs cannot be decoded, or a Specific Character Set is not
supported (D-010), the instance is sequestered, and has no edits. Text
outside ISO 646 where no Specific Character Set applies is the exception, as
the maintainer decided on 1 October 2026: where its rule removes or replaces
it, it is read as ISO 8859-1, in which every byte is a character, to be
collected and compared, and the instance is de-identified, with its path in
:attr:`InstanceEdits.read_as_latin_1`; where it is to be cleaned, the
instance is sequestered.

Collection does not depend on the transformation succeeding. Where the plan
sequesters the instance, or editing finds that it must be, every value to
collect is still read and collected wherever it decodes, as it would be
otherwise, and each that cannot be read, such as one that the sequestering
failure itself prevents reading, is listed as not collected. Editing stops
at the first sequestration, so no partial edit can be written, but reading
carries on, and each further reason that reading finds is also returned.

A kept sequence's items are read, so that each element in them can be
written or kept; where they cannot be, the instance is sequestered. Nothing
is written to a data set here. Values are read from one fresh
data set of the source (:meth:`.SourceEvidence.dataset`), each against the
source's own bytes (:func:`~pymedphys._dicom.deidentify.elements.read_element`),
so a read never replaces the source evidence. The edits, their ``repr``, and
the reasons name paths, actions, VRs, and outcomes, never a value.
"""

from __future__ import annotations

import dataclasses
import enum
from collections.abc import Mapping

from . import elements
from .dummy_values import (
    ICC_PROFILE,
    DummyElement,
    NoDummyValueError,
    icc_profile_outcome,
    items_for_d,
    values_for_d,
)
from .elements import ElementValue, OutsideDefaultRepertoire, UndecodableElement
from .encapsulated_documents import ENCAPSULATED_DOCUMENT
from .file_layout import ElementPath
from .icc_cleaning import Refusal
from .keys import DeidKey
from .pseudonyms import SubjectIdentity, patient_pseudonym
from .residuals import SourceValue
from .retained_private import is_private
from .series_numbers import SERIES_NUMBER, SeriesNumberings, series_number
from .source import SourceEvidence
from .standard import dictionary_attribute
from .tracking_ids import TRACKING_ID, TRACKING_UID, ambiguous_label, tracking_token
from .uid_roles import UIDRole, load_uid_roles
from .uids import UIDOutcome, normalise_uid, transform_uid, well_known_uids
from .walker import (
    Consumer,
    ElementPlan,
    InstancePlan,
    SequesterReason,
    Sequestration,
    descends,
)

# The attributes that take the subject's pseudonyms under Z and D (D-005).
PSEUDONYM_TAGS = frozenset({"(0010,0010)", "(0010,0020)"})
_CHARACTER_SET = "(0008,0005)"
_FRAME_INCREMENT_POINTER = ElementPath((), "(0028,0009)")
# The consumers that need the value itself, rather than only collecting it.
_NEEDS_VALUE = frozenset(
    {Consumer.UID_REPLACEMENT, Consumer.DUMMY_COMPARISON, Consumer.CLEANING}
)


class EditKind(enum.Enum):
    """What an element becomes."""

    KEEP = "keep"
    REMOVE = "remove"
    EMPTY = "empty"
    REPLACE = "replace"
    PENDING = "pending"  # a pseudonym or cleaning to come


@dataclasses.dataclass(frozen=True, repr=False)
class Edit:
    """What one element becomes. Its ``repr`` leaves out the values.

    Attributes
    ----------
    path : ElementPath
    action : str
        The plan's action, such as ``"D"``. A Referenced Content Item
        Identifier (0040,DB73) that the plan keeps and renumbers
        (:attr:`~pymedphys._dicom.deidentify.walker.InstancePlan.renumbered`)
        keeps ``"K"``, with :attr:`EditKind.REPLACE` and its new values.
    kind : EditKind
    values : tuple of str, int, float, or bytes
        The values that replace the element's, for :attr:`EditKind.REPLACE`
        of an element other than a sequence; otherwise ``()``.
    uid_outcomes : tuple of UIDOutcome
        For U, what :func:`~pymedphys._dicom.deidentify.uids.transform_uid`
        did with each value; otherwise ``()``.
    removed_with : ElementPath or None
        The outermost sequence that removes the element, whose own edit
        covers it, or ``None``.
    items : tuple of tuple of DummyElement
        The items that replace a sequence's, each its elements in the order
        of their tags, for :attr:`EditKind.REPLACE` of a sequence, such as
        D's on Person Identification Code Sequence (0040,1101); otherwise
        ``()``. The source items are removed with the sequence.
    icc_refusal : ~pymedphys._dicom.deidentify.icc_cleaning.Refusal or None
        For the dummy value of ICC Profile (0028,2000), why the source
        profile could not be cleaned, so that the fixed sRGB profile
        replaces it; otherwise, and where the cleaned source replaces it,
        None.
    """

    path: ElementPath
    action: str
    kind: EditKind
    values: tuple[str | int | float | bytes, ...] = ()
    uid_outcomes: tuple[UIDOutcome, ...] = ()
    removed_with: ElementPath | None = None
    items: tuple[tuple[DummyElement, ...], ...] = ()
    icc_refusal: Refusal | None = None

    def __repr__(self) -> str:
        return (
            f"Edit(path={str(self.path)!r}, action={self.action!r}, "
            f"kind={self.kind.value!r})"
        )


@dataclasses.dataclass(frozen=True)
class NotCollected:
    """A value to collect for the residual search that could not be decoded.

    Attributes
    ----------
    path : ElementPath
    reason : str
        Why, naming no value.
    """

    path: ElementPath
    reason: str


@dataclasses.dataclass(frozen=True, repr=False)
class InstanceEdits:
    """What every element of one data set becomes, and the values collected.

    Its ``repr`` shows only counts.

    Attributes
    ----------
    edits : tuple of Edit
        One for each element of the plan, in file order; ``()`` if the
        instance must be sequestered.
    source_values : tuple of SourceValue
        The values collected for the residual search, in file order, whether
        or not the instance must be sequestered.
    not_collected : tuple of NotCollected
        In file order, each value to collect that could not be read,
        including one whose reading sequesters the instance.
    sequestrations : tuple of Sequestration
        Each reason found that the instance must be sequestered: the plan's,
        then those found while editing and collecting, in file order.
    read_as_latin_1 : tuple of ElementPath
        In file order, the path of each value, removed or replaced, or
        private text to clean, that was read as ISO 8859-1, being text
        outside ISO 646 where no Specific Character Set applies, so that its
        writer knows, and as evidence of
        how each collected value was read, whether or not the instance must
        be sequestered; ``()`` if there is none.
    registered_uids : tuple of ElementPath
        In file order, the path of each UI value with a UID that the pinned
        tables register, which is left out of ``source_values``, since it
        names no one and stays wherever it is kept, whether or not the
        instance must be sequestered; ``()`` if there is none.
    """

    edits: tuple[Edit, ...]
    source_values: tuple[SourceValue, ...]
    not_collected: tuple[NotCollected, ...]
    sequestrations: tuple[Sequestration, ...]
    read_as_latin_1: tuple[ElementPath, ...] = ()
    registered_uids: tuple[ElementPath, ...] = ()

    def __repr__(self) -> str:
        return (
            f"InstanceEdits(edits={len(self.edits)}, source_values="
            f"{len(self.source_values)}, not_collected={len(self.not_collected)}, "
            f"sequestrations={len(self.sequestrations)}, "
            f"read_as_latin_1={len(self.read_as_latin_1)}, "
            f"registered_uids={len(self.registered_uids)})"
        )


class _Sequester(Exception):
    """A reason to sequester the instance.

    ``not_read`` says, naming no value, why the element's value was not
    read, where reading it sequesters the instance.
    """

    def __init__(
        self, sequestration: Sequestration, not_read: str = "could not be read"
    ) -> None:
        super().__init__(sequestration)
        self.sequestration = sequestration
        self.not_read = not_read


class _Reader:
    """Read planned values against the source, through the items that hold them.

    The source is read once, and each sequence once, however many of its
    items are reached. Each data set's character set is resolved when it is
    first reached, by :meth:`check_character_set` or a read. Where it is not
    supported, the data set's structure is still followed, but its text, and
    that of each item that inherits its character set, cannot be read; an item
    with a supported character set of its own (PS3.5 Section 7.5.3) is read in
    it, so that its values can be collected even where the data set's cannot.
    """

    def __init__(self, source: SourceEvidence, plan: InstancePlan) -> None:
        self._source = source
        self._planned = {element.path: element for element in plan.elements}
        self._sequences: dict[ElementPath, ElementValue] = {}
        # Each data set by its items: it, its ancestors, and its codecs, or
        # why they cannot be resolved.
        self._holders: dict[tuple, tuple] = {}

    def check_character_set(self) -> None:
        """Resolve the data set's own character set."""
        self._codecs_at(())

    def _codecs(self, dataset, items, inherited):
        """Return a data set's codecs, or why they are not supported."""
        if isinstance(inherited, _Sequester) and 0x00080005 not in dataset:
            return inherited
        try:
            return elements.dataset_codecs(
                dataset,
                elements.DEFAULT_CODECS
                if isinstance(inherited, _Sequester)
                else inherited,
                items,
                source=self._source,
            )
        except UndecodableElement as error:
            planned = self._planned.get(error.path)
            return _Sequester(
                Sequestration(
                    error.path,
                    planned.action if planned is not None else "K",
                    "CS",
                    SequesterReason.UNSUPPORTED_CHARACTER_SET,
                ),
                "is in a data set whose Specific Character Set is not supported",
            )

    def _codecs_at(self, items: tuple) -> tuple[str, ...]:
        """Return the codecs of the data set at ``items``, if supported."""
        codecs: tuple[str, ...] | _Sequester = self._holder(items)[2]
        if isinstance(codecs, _Sequester):
            raise _Sequester(codecs.sequestration, codecs.not_read)
        return codecs

    def sequence(self, path: ElementPath) -> ElementValue:
        """Return a sequence, read once, with its items."""
        if path not in self._sequences:
            dataset, ancestors, codecs = self._holder(path.items)
            # A sequence's items are found without decoding any text in them.
            if isinstance(codecs, _Sequester):
                codecs = elements.DEFAULT_CODECS
            self._sequences[path] = elements.read_element(
                dataset, path, codecs, ancestors, source=self._source
            )
        return self._sequences[path]

    def _holder(self, items: tuple) -> tuple:
        """Return the data set at ``items``, its ancestors, and its codecs."""
        if items not in self._holders:
            if not items:
                root = self._source.dataset()
                codecs = self._codecs(root, (), elements.DEFAULT_CODECS)
                self._holders[()] = (root, (), codecs)
            else:
                dataset, ancestors, inherited = self._holder(items[:-1])
                tag, index = items[-1]
                item = self.sequence(ElementPath(items[:-1], tag)).items[index]
                self._holders[items] = (
                    item,
                    (dataset, *ancestors),
                    self._codecs(item, items, inherited),
                )
        return self._holders[items]

    def check_items(self, path: ElementPath) -> None:
        """Read a sequence's items and resolve each one's character set."""
        for index, _ in enumerate(self.sequence(path).items):
            self._codecs_at((*path.items, (path.tag, index)))

    def read(self, path: ElementPath, latin_1: bool = False) -> ElementValue:
        """Read a value against the source, in its data set's character set."""
        codecs = self._codecs_at(path.items)
        dataset, ancestors, _ = self._holder(path.items)
        return elements.read_element(
            dataset,
            path,
            codecs,
            ancestors,
            source=self._source,
            outside_repertoire_as_latin_1=latin_1,
        )


def _read_planned(
    reader: _Reader, element: ElementPlan
) -> tuple[ElementValue | None, NotCollected | None, bool]:
    """Read a planned value, or say why it is not collected.

    Text outside ISO 646 where no Specific Character Set applies is read as
    ISO 8859-1 where its rule removes or replaces it, as the maintainer
    decided on 1 October 2026; text to be cleaned cannot be decoded. The
    flag says whether the value was read as ISO 8859-1. Private text to be
    cleaned is read as removed text is, since cleaning removes it where it
    cannot be decoded, rather than sequestering the instance.
    """
    needs_value = element.consumers & _NEEDS_VALUE
    if is_private(element.path.tag):
        needs_value -= {Consumer.CLEANING}
    try:
        try:
            return reader.read(element.path), None, False
        except OutsideDefaultRepertoire:
            if Consumer.CLEANING in needs_value:
                raise
            return reader.read(element.path, latin_1=True), None, True
    except UndecodableElement as error:
        if needs_value or _takes_pseudonym(element):
            # A value that a reviewed dummy item is compared with is needed
            # by the D of the sequence that removes it.
            compared = Consumer.DUMMY_COMPARISON in element.consumers
            raise _Sequester(
                Sequestration(
                    element.path,
                    "D" if compared else element.action,
                    element.vr,
                    SequesterReason.UNDECODABLE,
                ),
                error.reason,
            ) from None
        return None, NotCollected(element.path, error.reason), False


def _text(value: ElementValue) -> str | bytes:
    """Return the value as :class:`~.residuals.SourceValue` takes it."""
    if len(value.values) == 1 and isinstance(value.values[0], bytes):
        return value.values[0]
    return "\\".join(str(each) for each in value.values)


def _within(path: ElementPath) -> tuple[str, ...]:
    """Return the tags of the sequences that enclose an element, outermost first."""
    return tuple(tag for tag, _ in path.items)


def _kept_container(element: ElementPlan, container: bool) -> bool:
    return (
        container
        and element.removed_with is None
        and descends(element.path.tag, element.action, _within(element.path))
    )


def _check_items(reader: _Reader, element: ElementPlan) -> None:
    """Sequester the instance unless a kept sequence's items can be read."""
    try:
        reader.check_items(element.path)
    except UndecodableElement:
        raise _Sequester(
            Sequestration(
                element.path, element.action, element.vr, SequesterReason.UNDECODABLE
            )
        ) from None


def _takes_pseudonym(element: ElementPlan) -> bool:
    """Return whether an element takes one of the subject's pseudonyms."""
    path = element.path
    return (
        element.removed_with is None
        and element.action in ("Z", "D")
        and not path.items
        and path.tag in PSEUDONYM_TAGS
    )


def _takes_rank(element: ElementPlan) -> bool:
    """Return whether an element takes its rank in its study's numbering."""
    return (
        element.removed_with is None
        and element.action in ("Z", "D")
        and element.path.tag == SERIES_NUMBER
    )


def _ranked(
    element: ElementPlan,
    value: ElementValue | None,
    numberings: SeriesNumberings | None,
) -> Edit | None:
    """Return a Series Number's edit, or ``None`` if its value takes no rank."""
    if numberings is None:
        return Edit(element.path, element.action, EditKind.PENDING)
    numbering = numberings.numbering(element.path)
    if numbering is None:
        return None
    number = (
        series_number(value.values[0])
        if value is not None and len(value.values) == 1
        else None
    )
    rank = numbering.rank(number)
    if rank is None:
        return None
    return Edit(element.path, element.action, EditKind.REPLACE, (str(rank),))


def _kind(element: ElementPlan, container: bool) -> EditKind:
    """Return what an element becomes, before any value is worked out.

    A sequence under K or U is kept as a container, its items edited
    element by element, as is one whose D keeps its items (D-021).
    """
    action = element.action
    if element.removed_with is not None or action == "X":
        kind = EditKind.REMOVE
    elif action == "K" or (
        container and descends(element.path.tag, action, _within(element.path))
    ):
        kind = EditKind.KEEP
    elif action == "C" or _takes_pseudonym(element):
        kind = EditKind.PENDING
    elif action == "Z":
        kind = EditKind.EMPTY
    else:
        kind = EditKind.REPLACE
    return kind


def _dummy(
    path: ElementPath,
    value: ElementValue,
    key: DeidKey,
    given: str | None = None,
    tracking_label: bool = False,
) -> Edit:
    """Return D's edit, which writes ``given``, the run's ranked value, if any.

    A required Tracking ID (0062,0020), or a Text Value that
    ``tracking_label`` says is a Tracking Identifier's, takes the keyed token
    of its label where it has one (D-064). Both are UT, which has one value.
    """
    if given is not None:
        return Edit(path, "D", EditKind.REPLACE, (given,))
    attribute = dictionary_attribute(path.tag)
    vm = attribute.vm if attribute is not None else "1"
    refusal = None
    try:
        if path.tag == ICC_PROFILE and value.vr == "OB":
            if len(value.values) != 1 or not isinstance(value.values[0], bytes):
                raise NoDummyValueError(value.vr, "ICC Profile is not one value")
            outcome = icc_profile_outcome(value.values[0])
            values: tuple[str | int | float | bytes, ...] = (outcome.profile,)
            refusal = outcome.refusal
        elif (
            (path.tag == TRACKING_ID or tracking_label)
            and len(value.values) == 1
            and (token := tracking_token(str(value.values[0]), key))
        ):
            # Each tracked finding keeps a label of its own (D-064).
            values = (token,)
        else:
            values = values_for_d(value.vr, vm, value.values, key)
    except NoDummyValueError:
        raise _Sequester(
            Sequestration(path, "D", value.vr, SequesterReason.NO_DUMMY_VALUE)
        ) from None
    return Edit(path, "D", EditKind.REPLACE, values, icc_refusal=refusal)


def _uids(path: ElementPath, value: ElementValue, key: DeidKey) -> Edit:
    attribute = dictionary_attribute(path.tag)
    # A private UID that the Retain Safe Private Option replaces has no role
    # of its own; it is replaced as an instance's UID is.
    role = (
        UIDRole.INSTANCE
        if is_private(path.tag)
        else load_uid_roles().role(attribute.tag if attribute else path.tag)
    )
    replaced = [
        transform_uid(key, role, str(uid))
        if normalise_uid(str(uid))
        else (str(uid), UIDOutcome.RETAINED)
        for uid in value.values
    ]
    return Edit(
        path,
        "U",
        EditKind.REPLACE,
        tuple(uid for uid, _ in replaced),
        tuple(outcome for _, outcome in replaced),
    )


def _pseudonym(
    path: ElementPath, action: str, key: DeidKey, identity: SubjectIdentity
) -> Edit:
    pseudonym = patient_pseudonym(key, identity)
    if path.tag == "(0010,0010)":
        value = pseudonym.patients_name
    else:
        value = pseudonym.patient_id
    return Edit(path, action, EditKind.REPLACE, (value,))


def _edit(
    element: ElementPlan,
    container: bool,
    value: ElementValue | None,
    key: DeidKey,
    identity: SubjectIdentity | None,
    numberings: SeriesNumberings | None,
    ranked_values: Mapping[ElementPath, str],
    tracking_labels: frozenset[ElementPath] = frozenset(),
) -> Edit:
    """Return the edit of an element whose needed value, if any, is read."""
    kind = _kind(element, container)
    path = element.path
    if identity is not None and _takes_pseudonym(element):
        return _pseudonym(path, element.action, key, identity)
    if (
        _takes_rank(element)
        and (ranked := _ranked(element, value, numberings)) is not None
    ):
        return ranked
    if kind is not EditKind.REPLACE:
        return Edit(
            element.path, element.action, kind, removed_with=element.removed_with
        )
    if container:  # a reviewed dummy sequence, given its items later
        return Edit(path, element.action, kind)
    assert value is not None  # every U and D leaf has a consumer that reads it
    if element.action == "D":
        # An Encapsulated PDF's document has no dummy value: under Clean Pixel
        # Data it takes its reviewed rendering, which the transform gives it,
        # and otherwise the plan sequesters it, so that a document is never
        # written unless the rendering replaces it (D-061).
        return (
            Edit(element.path, element.action, EditKind.PENDING)
            if element.path == ENCAPSULATED_DOCUMENT
            else _dummy(
                element.path,
                value,
                key,
                ranked_values.get(path),
                path in tracking_labels,
            )
        )
    return _uids(element.path, value, key)


def _frame_pointers(reader: _Reader, source: SourceEvidence) -> frozenset[str]:
    """Return the tags that Frame Increment Pointer (0028,0009) points to.

    Where it cannot be read, every tag is taken as pointed to, by a set
    holding the empty string, which :func:`_check_frame_index` reads so.
    """
    if _FRAME_INCREMENT_POINTER not in source:
        return frozenset()
    try:
        value = reader.read(_FRAME_INCREMENT_POINTER)
    except (UndecodableElement, _Sequester):
        return frozenset({""})
    if not all(isinstance(each, int) for each in value.values):
        return frozenset({""})
    return frozenset(f"({each >> 16:04X},{each & 0xFFFF:04X})" for each in value.values)


def _check_frame_index(
    edit: Edit, value: ElementValue | None, pointers: frozenset[str]
) -> None:
    """Sequester the instance where D's dummy value would no longer index
    the frames.

    An attribute that Frame Increment Pointer points to gives a value for
    each frame (PS3.3 Section C.7.6.6.1.1), as Frame Label Vector
    (0018,2002) does in a multi-frame Secondary Capture (Section C.8.6.4).
    D writes the fewest values the VM allows (D-021), which there would be
    fewer than the frames, so the instance is sequestered instead.

    >>> path = ElementPath((), "(0018,2002)")
    >>> source = ElementValue(path, "SH", ("FIRST", "SECOND"))
    >>> edit = Edit(path, "D", EditKind.REPLACE, ("DEIDENTIFIED",))
    >>> _check_frame_index(edit, source, frozenset({"(0018,2001)"}))
    >>> try:
    ...     _check_frame_index(edit, source, frozenset({"(0018,2002)"}))
    ... except _Sequester as raised:
    ...     print(raised.sequestration.reason.value)
    frame-index
    """
    if edit.action != "D" or edit.kind is not EditKind.REPLACE or edit.path.items:
        return
    if value is None or len(edit.values) >= len(value.values):
        return
    if edit.path.tag in pointers or "" in pointers:
        raise _Sequester(
            Sequestration(edit.path, "D", value.vr, SequesterReason.FRAME_INDEX)
        )


def _compared_text(element: ElementPlan, value: ElementValue) -> str:
    """Return a value that a reviewed dummy item is compared with, as text."""
    if not all(isinstance(each, str) for each in value.values):
        raise _Sequester(
            Sequestration(element.path, "D", element.vr, SequesterReason.UNDECODABLE)
        )
    return "\\".join(str(each) for each in value.values)


def _with_items(
    edit: Edit, compared: dict[int, dict[str, str]], items: int, key: DeidKey
) -> Edit:
    """Give a reviewed dummy sequence's edit its items (D-021).

    ``items`` is the number of the source sequence's items, each of which
    ``compared`` holds the compared values of, if any.
    """
    source_items = [compared.get(index, {}) for index in range(items)]
    try:
        written = items_for_d(
            edit.path.tag,
            source_items,
            key,
            within=tuple(tag for tag, _ in edit.path.items),
        )
    except NoDummyValueError:
        raise _Sequester(
            Sequestration(edit.path, "D", "SQ", SequesterReason.NO_DUMMY_VALUE)
        ) from None
    return dataclasses.replace(edit, items=written)


class _Gathered:
    """The values read for an instance's edits, and what reading them found."""

    def __init__(self) -> None:
        self.collected: list[SourceValue] = []
        self.missing: list[NotCollected] = []
        self.latin_1: list[ElementPath] = []
        self.registered: list[ElementPath] = []
        # The source values that each reviewed dummy sequence's items are
        # compared with, by item and tag.
        self.compared: dict[ElementPath, dict[int, dict[str, str]]] = {}

    def read(
        self, reader: _Reader, element: ElementPlan, compare: bool = True
    ) -> ElementValue | None:
        """Read a planned value, collect it, and keep it for comparing.

        It is collected before it is compared, so that a comparison that
        sequesters the instance leaves it collected. Where reading it
        sequesters the instance, it is listed as not collected.
        """
        try:
            value, not_read, as_latin_1 = _read_planned(reader, element)
        except _Sequester as raised:
            if Consumer.RESIDUAL_COLLECTION in element.consumers:
                self.missing.append(NotCollected(element.path, raised.not_read))
            raise
        if not_read is not None:
            self.missing.append(not_read)
        if as_latin_1:
            self.latin_1.append(element.path)
        if value is None:
            return None
        self._collect(element, value)
        if (
            compare
            and element.removed_with is not None
            and Consumer.DUMMY_COMPARISON in element.consumers
        ):
            index = element.path.items[-1][1]
            item = self.compared.setdefault(element.removed_with, {})
            item.setdefault(index, {})[element.path.tag] = _compared_text(
                element, value
            )
        return value

    def _collect(self, element: ElementPlan, value: ElementValue) -> None:
        """Collect a value for the residual search, if it is to be."""
        if Consumer.RESIDUAL_COLLECTION in element.consumers:
            searched = self._unregistered(element.path, value)
            try:
                if searched is not None:
                    self.collected.append(
                        SourceValue(
                            element.path, searched.vr, _text(searched), searched.codecs
                        )
                    )
            except ValueError:
                self.missing.append(
                    NotCollected(element.path, "could not be collected")
                )

    def _unregistered(
        self, path: ElementPath, value: ElementValue
    ) -> ElementValue | None:
        """Leave out of a UI value each UID that the pinned tables register.

        Such a UID names no one, and stays wherever it is kept, so searching
        for it would find it in every instance. The path is recorded, and
        None returned where no other UID is left to collect.
        """
        if value.vr != "UI":
            return value
        registered = well_known_uids()
        left = tuple(
            uid for uid in value.values if normalise_uid(str(uid)) not in registered
        )
        if len(left) == len(value.values):
            return value
        self.registered.append(path)
        if not any(normalise_uid(str(uid)) for uid in left):
            return None
        return dataclasses.replace(value, values=left)

    def result(
        self,
        found: list[Edit],
        reviewed: dict[ElementPath, tuple[int, int]],
        sequestrations: list[Sequestration],
        key: DeidKey,
    ) -> InstanceEdits:
        """Return the edits, each reviewed dummy sequence's with its items.

        ``reviewed`` gives each reviewed dummy sequence's position in
        ``found`` and its number of source items. There are no edits if the
        instance must be sequestered.
        """
        for path, (position, items) in reviewed.items() if not sequestrations else ():
            try:
                found[position] = _with_items(
                    found[position], self.compared.get(path, {}), items, key
                )
            except _Sequester as raised:
                _record(sequestrations, raised)
        if sequestrations:
            found = []
        return InstanceEdits(
            tuple(found),
            tuple(self.collected),
            tuple(self.missing),
            tuple(sequestrations),
            tuple(self.latin_1),
            tuple(self.registered),
        )


# The IODs whose display module requires Color Space (0028,2002) beside an
# ICC Profile (0028,2000) of a standard colour space (PS3.3 Tables C.11.27-1
# and C.11.32-1).
COLOUR_SPACE_IODS = frozenset(
    {
        "Planar MPR Volumetric Presentation State",
        "Volume Rendering Volumetric Presentation State",
    }
)
_ICC_PROFILE_PATH = ElementPath((), ICC_PROFILE)
_COLOR_SPACE_PATH = ElementPath((), "(0028,2002)")


def _check_colour_space(edit: Edit, colour_space_required: bool) -> None:
    """Sequester where D's fixed sRGB profile would require Color Space.

    In the display module of a Planar MPR or Volume Rendering Volumetric
    Presentation State, Color Space is required beside an ICC Profile of a
    standard colour space. The fixed sRGB profile that D writes in place of
    a source profile that it cannot clean is one, so Color Space would be
    required, and a code string has no dummy value: the instance is
    sequestered by Color Space, as where its source holds Color Space.
    """
    if (
        colour_space_required
        and edit.path == _ICC_PROFILE_PATH
        and edit.icc_refusal is not None
    ):
        raise _Sequester(
            Sequestration(_COLOR_SPACE_PATH, "D", "CS", SequesterReason.NO_DUMMY_VALUE)
        )


def _record(sequestrations: list[Sequestration], raised: _Sequester) -> None:
    """Record a reason to sequester, once however many reads find it."""
    if raised.sequestration not in sequestrations:
        sequestrations.append(raised.sequestration)


def edit_instance(
    source: SourceEvidence,
    plan: InstancePlan,
    key: DeidKey,
    identity: SubjectIdentity | None = None,
    series_numberings: SeriesNumberings | None = None,
    ranked_values: Mapping[ElementPath, str] | None = None,
    colour_space_required: bool = False,
    tracking_labels: frozenset[ElementPath] = frozenset(),
    tracking_uids: Mapping[ElementPath, ElementPath] | None = None,
) -> InstanceEdits:
    """Return what each element of a planned data set becomes.

    Parameters
    ----------
    source : SourceEvidence
        The source file that ``plan`` was made from.
    plan : InstancePlan
        Its plan, from :func:`~pymedphys._dicom.deidentify.walker.plan_instance`.
    key : DeidKey
        The run's key, for keyed replacement UIDs and pseudonyms.
    identity : SubjectIdentity, optional
        The subject's identity, as the run resolves it, for the pseudonyms
        of Patient's Name and Patient ID. Without one, their edits are
        pending.
    series_numberings : SeriesNumberings, optional
        The numbering of each of the instance's Series Numbers, as the run
        gives it, for the ranks that replace them. Without them, the edits
        of the Series Numbers that Z or D applies to are pending.
    ranked_values : Mapping of ElementPath to str, optional
        The value that D writes, in place of its dummy value, at each path:
        the Observation DateTime (0040,A032) of a Procedure Log's entry
        (:func:`~pymedphys._dicom.deidentify.content_items.log_dummy_datetimes`),
        and the Text Value (0040,A160) of an Imaging Agent Identifier,
        Referenced Imaging Agent Identifier, or implant Component ID
        (:attr:`~pymedphys._dicom.deidentify.content_items.ContentItemPlan.dummy_texts`).
        Defaults to none.
    colour_space_required : bool, optional
        Whether the instance's IOD requires Color Space (0028,2002) beside
        an ICC Profile (0028,2000) of a standard colour space at the top
        level, as :data:`COLOUR_SPACE_IODS` do; if so, a top-level ICC
        Profile that D replaces with the fixed sRGB profile sequesters the
        instance. Defaults to False.
    tracking_labels : frozenset of ElementPath, optional
        The Text Value (0040,A160) of each Tracking Identifier in which D
        writes the keyed token of its label, as it does in a required
        Tracking ID (0062,0020)
        (:attr:`~pymedphys._dicom.deidentify.content_items.ContentItemPlan.tracking_labels`,
        D-064). Defaults to none.
    tracking_uids : mapping of ElementPath to ElementPath, optional
        The UID (0040,A124) of the Tracking Unique Identifier beside each of
        ``tracking_labels`` that has one
        (:attr:`~pymedphys._dicom.deidentify.content_items.ContentItemPlan.tracking_uids`).
        A Tracking ID's is the Tracking UID (0062,0021) in its item.
        Defaults to none.

    Returns
    -------
    InstanceEdits
        With no edits if the plan, or reading a value it needs, sequesters
        the instance, but with every value to collect that can be read. Two
        tracked findings with different tracking UIDs whose labels differ
        only in case or outer spaces, to which D would give one token,
        sequester it (:func:`~.tracking_ids.ambiguous_label`).
    """
    sequestrations = list(plan.sequestrations)
    found: list[Edit] = []
    gathered = _Gathered()
    # Each reviewed dummy sequence's edit, by its position in ``found``, with
    # its number of source items.
    reviewed: dict[ElementPath, tuple[int, int]] = {}
    reader = _Reader(source, plan)
    # The tags that Frame Increment Pointer points to, read where first
    # needed.
    pointers: frozenset[str] | None = None
    try:
        reader.check_character_set()
    except _Sequester as raised:
        _record(sequestrations, raised)
    if not sequestrations and (
        ambiguous := _ambiguous_tracking(
            reader, source, plan, tracking_labels, tracking_uids or {}
        )
    ):
        sequestrations.append(
            Sequestration(
                ambiguous, "D", "UT", SequesterReason.AMBIGUOUS_TRACKING_LABEL
            )
        )
    for element in plan.elements:
        try:
            if sequestrations:
                # Edits stop at the first sequestration, but collection
                # carries on, so that the residual search has every value.
                if Consumer.RESIDUAL_COLLECTION in element.consumers:
                    gathered.read(reader, element, compare=False)
                continue
            items = source.element(element.path).items
            container = items is not None
            if _kept_container(element, container):
                _check_items(reader, element)
            value = gathered.read(reader, element) if element.consumers else None
            edit = _edit(
                element,
                container,
                value,
                key,
                identity,
                series_numberings,
                ranked_values or {},
                tracking_labels,
            )
            _check_colour_space(edit, colour_space_required)
            if edit.kind is EditKind.KEEP and element.path in plan.renumbered:
                # The identifier names the same item, which the items removed
                # before it move (D-047).
                edit = Edit(
                    element.path,
                    element.action,
                    EditKind.REPLACE,
                    plan.renumbered[element.path],
                )
            if not container and edit.kind is EditKind.REPLACE:
                if pointers is None:
                    pointers = _frame_pointers(reader, source)
                _check_frame_index(edit, value, pointers)
            if container and edit.kind is EditKind.REPLACE:
                reviewed[edit.path] = (len(found), items or 0)
            found.append(edit)
        except _Sequester as raised:
            _record(sequestrations, raised)
    return gathered.result(found, reviewed, sequestrations, key)


def _ambiguous_tracking(
    reader: _Reader,
    source: SourceEvidence,
    plan: InstancePlan,
    tracking_labels: frozenset[ElementPath],
    tracking_uids: Mapping[ElementPath, ElementPath],
) -> ElementPath | None:
    """Return a tracked label that would share another finding's token, if any.

    Each label to which D writes a token is read with the tracking UID
    beside it: a Tracking ID's in its item, and a Tracking Identifier's
    from ``tracking_uids`` (D-064). A value that cannot be read is left to
    the edit that reads it.
    """
    tracked = []
    for element in plan.elements:
        path = element.path
        if element.action != "D" or not (
            path.tag == TRACKING_ID or path in tracking_labels
        ):
            continue
        uid = (
            ElementPath(path.items, TRACKING_UID)
            if path.tag == TRACKING_ID
            else tracking_uids.get(path)
        )
        tracked.append(
            (
                path,
                _single_text(reader, source, path),
                _single_text(reader, source, uid),
            )
        )
    return ambiguous_label(tracked)


def _single_text(
    reader: _Reader, source: SourceEvidence, path: ElementPath | None
) -> str | None:
    """Return an element's one value as text, or None where it has no one value."""
    if path is None or path not in source:
        return None
    try:
        value = reader.read(path)
    except (UndecodableElement, _Sequester):
        return None
    return str(value.values[0]) if len(value.values) == 1 else None


def read_values(
    source: SourceEvidence, plan: InstancePlan, paths: tuple[ElementPath, ...]
) -> dict[ElementPath, ElementValue | None]:
    """Decode the values at ``paths`` as :func:`edit_instance` reads them.

    For values that the edits do not otherwise read, such as those that a
    plan keeps as they are, which D-017's review needs
    (:func:`~pymedphys._dicom.deidentify.qc_retained.retained_paths`).

    A private element that the plan reads by a reviewed safe private rule's
    VR, or a private creator that it reads as LO, because its own VR is not
    written, is read from its Value Field, which the rule's check, or the
    creator's match, has found to be printable ISO 646
    (:mod:`~pymedphys._dicom.deidentify.retained_private`), and gives the
    values that the same Value Field written with that VR gives.

    Returns
    -------
    dict of ElementPath to ElementValue or None
        Each path's value, or ``None`` where it, or an item or character set
        that holds it, cannot be decoded. Text outside ISO 646 where no
        Specific Character Set applies cannot be.
    """
    found: dict[ElementPath, ElementValue | None] = dict.fromkeys(paths)
    reader = _Reader(source, plan)
    planned = {element.path: element for element in plan.elements}
    for path in paths:
        element = planned.get(path)
        try:
            if element is not None and _read_by_private_rule(source, element):
                found[path] = _private_string(source, element)
            else:
                found[path] = reader.read(path)
        except (UndecodableElement, _Sequester):
            pass
    return found


def _read_by_private_rule(source: SourceEvidence, element: ElementPlan) -> bool:
    """Return whether a private element is read by its rule's VR, not its own."""
    written = source.element(element.path).vr
    return (
        is_private(element.path.tag)
        and written in (None, "UN")
        and element.vr not in (None, "UN")
    )


def _private_string(
    source: SourceEvidence, element: ElementPlan
) -> ElementValue | None:
    """Read a kept private creator, CS, DS, or IS from its Value Field, or None."""
    try:
        text = source.value_field(element.path).decode("ascii")
    except (UnicodeDecodeError, ValueError):
        return None
    # Padded to an even length with a space, or, as a creator can be, a NUL.
    text = text.rstrip(" \x00")
    if not text.isprintable():
        return None
    assert element.vr is not None  # _read_by_private_rule checks it
    values = tuple(text.split("\\")) if text else ()
    if element.vr in ("DS", "IS"):
        # Spaces before or after a number string's value are not significant
        # (PS3.5 Table 6.2-1), and are not read where its VR is written.
        values = tuple(value.strip(" ") for value in values)
    return ElementValue(element.path, element.vr, values)
