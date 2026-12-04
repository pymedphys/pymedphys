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

"""Plan each element's action, and what must read its value, before any is read.

The walker applies each element's effective action to one data set. Its first
step, here, is the plan: from a source file's
:class:`~pymedphys._dicom.deidentify.source.SourceEvidence`, the instance's
IOD, and the rule of every element
(:class:`~pymedphys._dicom.deidentify.element_rules.ElementRules`), it gives
each element of the data set, in file order:

1. its rule, at its place in the data set;
2. its action: the rule's action, with a compound action, such as X/Z/D,
   resolved from the element's Type at that place
   (:func:`~pymedphys._dicom.deidentify.compound_actions.resolve_in_iod`),
   so that X/Z on a Type 1 or 1C attribute gives D, as the maintainer
   decided on 1 October 2026; a plain D on an attribute that the IOD does
   not define at that place gives X, following Note 13 after Table E.1-1a;
   a plain Z on an attribute that is Type 1 or 1C there gives D, the
   dummy value that Table E.1-1a allows Z; and Clinical Trial Protocol
   Ethics Committee Name (0012,0081), whose Type 1C condition lapses once its
   approval number is removed, gives X
   (:func:`~pymedphys._dicom.deidentify.compound_actions.resolve_plain_in_iod`,
   D-020);
3. its consumers: what must read its value to apply the action, or to
   collect the value for the residual search.

A sequence whose action is K or U is kept as a container, and its items'
elements take their own rules: K does not keep a sequence's contents
wholesale. So is a sequence whose D a reviewed rule gives by keeping its
items (:func:`descends`). Under any other action, the sequence's
descendants go with it: they take no rule of their own, and each is planned
as removed with the outermost sequence that removes it. Removing a sequence does not waive
collecting its descendants' values.

Every element whose value is removed or replaced, a descendant of a removed
sequence included, is collected for the residual search
(:mod:`~pymedphys._dicom.deidentify.residuals`), whatever its VR: what
is searched, and what is listed as not searched, is for that search's own
contract to decide. A sequence holds no value of its own to collect. So is
each private creator that the plan keeps where it cleans private text,
since cleaning may remove a creator with the text that it was kept for;
cleaning leaves out each creator that it writes. The plan
records the VR that the element is read by, as
:attr:`~pymedphys._dicom.deidentify.file_layout.Location.vr` gives it: as
written, or, in implicit VR and in place of UN, the one VR that the pinned
data dictionary gives; where neither gives one, as for a private element in
implicit VR, it records none, for the collection to say whether the value
can be collected.

D writes a dummy value, which must differ from the source value, so the
source value is read to compare (D-021). Only the VRs of
:data:`~pymedphys._dicom.deidentify.dummy_values.DUMMY_VRS` have a generic
dummy value. Reviewed ones exist besides for Person Identification Code
Sequence (0040,1101), whose items' Code Value (0008,0100) and Code Meaning
(0008,0104) are compared, for Institution Code Sequence (0008,0082) in an
item of Interlock Resolution User Sequence (300A,0746), and only there,
whose items' are compared too, for Referenced Performed Procedure Step Sequence
(0008,1111), whose items' Referenced SOP Instance UID (0008,1155) is read
for its keyed replacement, and for ICC Profile (0028,2000) of VR OB
(D-021). D on Verifying Observer Sequence (0040,A073), and on Operator
Identification Sequence (0008,1072) directly in an item of Override Sequence
(3008,0060), keeps the sequence as a container, as K does, but each element
of its items other than the attributes that
:func:`~pymedphys._dicom.deidentify.dummy_values.kept_item_attributes` gives
it there is removed, with everything in it, whatever its own rule (D-021). A dummy
value on any other element, such as another sequence, adds a
:class:`Sequestration` to the plan, as
:func:`~pymedphys._dicom.deidentify.dummy_values.values_for_d` would refuse
it. So does an attribute of the pinned data dictionary that is not removed
but whose value the source evidence holds in a form that the dictionary does
not allow: written with a VR other than UN that the dictionary does not give
it, since the value could not be read or kept as the attribute. Admission
reads a value written as UN or in implicit VR as items only where the
dictionary gives SQ, and refuses one there that does not read as items
(:func:`~pymedphys._dicom.deidentify.source.read_source`). A plan with a
sequestration is not to be applied; every element is still planned, so that
every reason is known.

A plain X removes its attribute (D-020), but for Requested Procedure ID
(0040,1001) in a Structured Report's Referenced Request Sequence (0040,A370),
Source Manufacturer (300A,0216) in an RT Brachy Treatment Record's
Recorded Source Sequence (3008,0100), Patient Treatment Preparation Procedure
Parameter Description (300A,078E) in an RT Treatment Preparation's Patient
Treatment Preparation Procedure Sequence (300A,0790), and Prior Treatment Dose
Description (3010,0061) in an RT Physician Intent's RT Prescription Sequence
(3010,006B), which it empties
(:data:`~pymedphys._dicom.deidentify.compound_actions.EMPTIED_PLAIN_X`).
Where the IOD requires the attribute at its place,
:func:`~pymedphys._dicom.deidentify.compound_actions.resolve_plain_x_in_iod`
says what goes with it: the innermost enclosing sequence that is Type 3 at
its own place is planned X, with everything in it, before the attribute or
after; for Overlay Data (60xx,3000), so is every other attribute of its
overlay group in the same data set or item; and where neither applies, a
:class:`Sequestration` is added. Each element so removed that its own rule
would not remove names the attribute in :attr:`ElementPlan.removed_for`.
The engine's own removals, such as Encrypted Attributes Sequence
(0400,0500), apply alone, whatever the Type. So does the removal of the
Common Instance Reference Module's Type 1C sequences, Referenced Series
Sequence (0008,1115) and Studies Containing Other Referenced Instances
Sequence (0008,1200), with everything in them, where the plan keeps no other
reference to an instance, since their conditions then do not hold
(:mod:`~pymedphys._dicom.deidentify.common_instance_reference`):
:attr:`ElementPlan.lapsed` marks them. The consumers here are those
of the actions; the
inputs of options that keep or modify values, such as patient pseudonyms
and modified dates, are added with those options.

Under Clean Structured Content, each element that
:func:`~pymedphys._dicom.deidentify.content_items.content_item_actions` names,
a content-item sequence that is kept or the value of one of its content
items, takes the action that it gives in place of its rule's (D-047). Each
element of an item of Content Sequence, or of a TABLE's Cell Values
Sequence, that it removes on its own is removed with that item, whatever
its rule, and so is a nested Content Sequence that it empties, with
everything in it, whatever its Type, since its Type 1C condition lapses;
neither removal takes anything else with it.
The plan gives those items in :attr:`InstancePlan.removed_items`, and the
new values of the Referenced Content Item Identifiers (0040,DB73) that the
removals renumber, which the plan keeps, in :attr:`InstancePlan.renumbered`.

Under the Retain Safe Private Option, the C that Table E.1-1 gives each
element of a private group is settled here, by the reviewed safe private
rules (:func:`~pymedphys._dicom.deidentify.retained_private.private_actions`):
a private creator or data element is kept (K), a private UID is
replaced (U), private text is cleaned (C) where the policy also selects
Clean Descriptors, or the element is removed (X). A private sequence that a
rule keeps is kept as a container, so that each element in its items takes
its own rule. So is a private sequence that no rule lists, which E.3.10 asks
to be parsed, but the data set is planned again with it removed, with
everything in it, where nothing in its items, at any depth, is kept,
replaced, or cleaned but private creators: the sequence and its creator are
kept only for what the parsing keeps. The plan gives the key by which each
private value to clean is decided on, in :attr:`InstancePlan.private_texts`.
A private data element that a rule keeps or replaces, written without its
VR, in implicit VR or as UN, is read by the rule's VR.

Making the plan reads no value but, under the Retain Safe Private Option,
the private creators and the private values that a rule would keep, which
decide their actions: otherwise only the structure that the source evidence
has already validated, and the actions that it is given. The plan, its
``repr``, and its sequestrations name
tags, item numbers, actions, and VRs, never a value.

Examples
--------
>>> from pymedphys._dicom.deidentify.file_layout import ElementPath
>>> from pymedphys._dicom.deidentify.iods import load_iod_tables
>>> from pymedphys._dicom.deidentify.policy import compose_policy
>>> from pymedphys._dicom.deidentify.source import read_source
>>> name = b"\\x10\\x00\\x10\\x00PN\\x0e\\x00ZEBEDEE^QUILL "
>>> meta = b"\\x02\\x00\\x10\\x00UI\\x14\\x001.2.840.10008.1.2.1\\x00"
>>> evidence = read_source(bytes(128) + b"DICM" + meta + name)
>>> rules = ElementRules(compose_policy("basic"))
>>> plan = plan_instance(evidence, rules, load_iod_tables().iods["RT Plan"])
>>> (element,) = plan.elements
>>> str(element.path), element.action, element.vr
('(0010,0010)', 'Z', 'PN')
>>> sorted(consumer.value for consumer in element.consumers)
['residual-collection']
"""

from __future__ import annotations

import dataclasses
import enum
from collections.abc import Mapping, Sequence

from .common_instance_reference import (
    is_common_instance_reference,
    is_instance_reference,
)
from .content_items import NO_CONTENT_ITEMS, ContentItemPlan
from .compound_actions import (
    COMPOUND_ACTIONS,
    RemovalExtent,
    resolve_in_iod,
    resolve_plain_in_iod,
    resolve_plain_x_in_iod,
)
from .encapsulated_documents import ENCAPSULATED_DOCUMENT, releases_document
from .dummy_values import (
    DUMMY_VRS,
    ICC_PROFILE,
    kept_item_attributes,
    reviewed_within,
)
from .element_rules import ElementRule, ElementRules, RuleSource
from .file_layout import ElementPath
from .iods import IOD
from .policy import CLEAN_DESCRIPTORS
from .retained_private import PrivatePlan, is_private, is_private_creator, private_plan
from .source import SourceEvidence
from .standard import dictionary_attribute

# The actions under which a sequence is kept as a container, so that its
# items' elements take their own rules.
DESCENDED = frozenset({"K", "U"})
_REMOVED = "X"
# The sequences whose dummy value a reviewed rule gives, and the attributes
# of their items that are compared with it (D-021). Institution Code
# Sequence's rule holds only where
# :func:`~pymedphys._dicom.deidentify.dummy_values.reviewed_within` says.
REVIEWED_DUMMY_SEQUENCES = {
    "(0040,1101)": frozenset({"(0008,0100)", "(0008,0104)"}),
    "(0008,0082)": frozenset({"(0008,0100)", "(0008,0104)"}),
    "(0008,1111)": frozenset({"(0008,1155)"}),
}


def has_reviewed_items(path: ElementPath) -> bool:
    """Return whether a reviewed rule gives D's items for a sequence at its place.

    So it does for each sequence of :data:`REVIEWED_DUMMY_SEQUENCES`, where
    :func:`~pymedphys._dicom.deidentify.dummy_values.reviewed_within` holds
    for the sequences that enclose it (D-021).
    """
    return path.tag in REVIEWED_DUMMY_SEQUENCES and reviewed_within(
        path.tag, _within(path)
    )


def _within(path: ElementPath) -> tuple[str, ...]:
    """Return the tags of the sequences that enclose an element, outermost first."""
    return tuple(tag for tag, _ in path.items)


def descends(tag: str, action: str, within: Sequence[str]) -> bool:
    """Return whether a sequence under ``action`` is kept as a container.

    Its items' elements then take their own rules: under K and U, and under
    D for a sequence whose reviewed rule keeps its source items at its place
    (:func:`~pymedphys._dicom.deidentify.dummy_values.kept_item_attributes`,
    D-021), which keeps only some of their attributes. ``within`` holds the
    tags of the sequences that enclose the place, outermost first.
    """
    return action in DESCENDED or (
        action == "D" and kept_item_attributes(tag, within) is not None
    )


class Consumer(enum.Enum):
    """What must read an element's value."""

    UID_REPLACEMENT = "uid-replacement"  # U
    # a dummy value, which must differ from the source's (D-021)
    DUMMY_COMPARISON = "dummy-comparison"
    CLEANING = "cleaning"  # C
    # a value removed or replaced, or a private creator that cleaning may
    # remove, to search the output for
    RESIDUAL_COLLECTION = "residual-collection"


_ACTION_CONSUMERS = {
    "U": Consumer.UID_REPLACEMENT,
    "D": Consumer.DUMMY_COMPARISON,
    "C": Consumer.CLEANING,
}


class SequesterReason(enum.Enum):
    """Why an instance must be sequestered."""

    # a dummy value on an element whose VR has none, such as SQ
    NO_DUMMY_VALUE = "no-dummy-value"
    # written with a VR other than UN that the dictionary does not give
    VR_NOT_IN_DICTIONARY = "vr-not-in-dictionary"
    # a value that the action needs, and that cannot be decoded
    UNDECODABLE = "undecodable"
    # a Specific Character Set that is not supported, or cannot be read (D-010)
    UNSUPPORTED_CHARACTER_SET = "unsupported-character-set"
    # a plain X on an attribute that the IOD requires there, with no enclosing
    # sequence that is Type 3 at its own place to remove with it (D-020)
    REQUIRED_BY_IOD = "required-by-iod"
    # a dummy value with fewer values than its source, on an attribute that
    # Frame Increment Pointer (0028,0009) indexes the frames by, so that it
    # would no longer give a value for each frame (PS3.3 Section C.7.6.6.1.1)
    FRAME_INDEX = "frame-index"
    # a tracked finding's label whose keyed token, which ignores case and
    # outer spaces, another finding of the instance, with another tracking
    # UID, would share, as its label differs only in those (D-064)
    AMBIGUOUS_TRACKING_LABEL = "ambiguous-tracking-label"


_EXPLANATIONS = {
    SequesterReason.NO_DUMMY_VALUE: (
        "{action} on {path} needs a dummy value, which {vr} does not have "
        "and no reviewed rule gives"
    ),
    SequesterReason.VR_NOT_IN_DICTIONARY: (
        "{path} is written with {vr}, which the pinned data dictionary does not give it"
    ),
    SequesterReason.UNDECODABLE: (
        "{action} on {path} needs its value, which cannot be decoded"
    ),
    SequesterReason.UNSUPPORTED_CHARACTER_SET: (
        "{path} is not, or cannot be read as, a supported Specific Character Set"
    ),
    SequesterReason.REQUIRED_BY_IOD: (
        "{action} on {path} removes an attribute that the IOD requires there, "
        "and no enclosing sequence that the IOD makes Type 3 can be removed "
        "with it"
    ),
    SequesterReason.FRAME_INDEX: (
        "{action} on {path} writes fewer values than its source holds, and "
        "Frame Increment Pointer indexes the frames by it"
    ),
    SequesterReason.AMBIGUOUS_TRACKING_LABEL: (
        "{action} on {path} writes a token that ignores case and outer "
        "spaces, and another tracked finding of the instance, with another "
        "tracking UID, has a label that differs from it only in those"
    ),
}


@dataclasses.dataclass(frozen=True)
class Sequestration:
    """Why the instance must be sequestered, at one element.

    Attributes
    ----------
    path : ElementPath
        The element.
    action : str
        Its action, such as ``"D"``.
    vr : str or None
        Its VR as written for :attr:`SequesterReason.VR_NOT_IN_DICTIONARY`,
        and otherwise as :attr:`ElementPlan.vr` gives it.
    reason : SequesterReason
    """

    path: ElementPath
    action: str
    vr: str | None
    reason: SequesterReason

    def __str__(self) -> str:
        vr = "an unknown VR" if self.vr is None else f"VR {self.vr}"
        explanation = _EXPLANATIONS[self.reason].format(
            action=self.action, path=self.path, vr=vr
        )
        return f"{explanation}, so the instance must be sequestered"


@dataclasses.dataclass(frozen=True)
class ElementPlan:
    """One element's action, and what must read its value.

    Attributes
    ----------
    path : ElementPath
    vr : str or None
        The VR that the value is read by: as written, or, in implicit VR or
        in place of UN, the one VR that the pinned data dictionary gives, or,
        for a private element that a reviewed safe private rule keeps or
        replaces, the rule's, but for a sequence, which holds no value of
        its own. Where none gives one, it is UN as written, or ``None`` in
        implicit VR.
    rule : ElementRule or None
        The element's rule, or ``None`` if it is removed with a sequence.
    action : str
        ``"K"``, ``"X"``, ``"Z"``, ``"D"``, ``"U"``, or ``"C"``; ``"X"`` if
        it is removed with a sequence.
    removed_with : ElementPath or None
        The outermost sequence that removes it, or ``None``.
    consumers : frozenset of Consumer
    removed_for : ElementPath or None
        The attribute whose plain X, where the IOD requires that attribute,
        removes this element, which its own rule would not remove (D-020):
        the innermost enclosing sequence that is Type 3 at its own place, or
        another attribute of the overlay group of Overlay Data (60xx,3000).
        Otherwise ``None``.
    lapsed : bool
        ``True`` for a sequence of the Common Instance Reference Module that
        is removed, which its own rule would not remove, because the plan
        keeps no other reference to an instance, so its Type 1C condition
        does not hold in the output. Otherwise ``False``.
    removed_item : tuple of (str, int) or None
        Under Clean Structured Content, the item of a kept Content Sequence
        that is removed on its own and holds this element, which is removed
        with it, as a removed sequence's descendants are; ``None`` otherwise.
    """

    path: ElementPath
    vr: str | None
    rule: ElementRule | None
    action: str
    removed_with: ElementPath | None
    consumers: frozenset[Consumer]
    removed_for: ElementPath | None = None
    lapsed: bool = False
    removed_item: tuple[tuple[str, int], ...] | None = None


@dataclasses.dataclass(frozen=True)
class InstancePlan:
    """The plan of every element of one data set.

    Attributes
    ----------
    elements : tuple of ElementPlan
        In file order, nested elements included.
    sequestrations : tuple of Sequestration
        Each reason found that the instance must be sequestered, in file
        order; ``()`` if there is none.
    private_texts : mapping of ElementPath to str
        Under the Retain Safe Private Option with Clean Descriptors, the key
        (:func:`~pymedphys._dicom.deidentify.reviewed_descriptors.private_descriptor`)
        by which each private element that the plan cleans is decided on;
        empty otherwise. A plain dictionary, so that the plan pickles; it is
        not to be changed.
    private_text_vms : mapping of ElementPath to str
        The VM of the rule of each private element that the plan cleans,
        which its decoded values must meet; as ``private_texts`` otherwise.
    removed_items : frozenset of tuple of (str, int)
        Under Clean Structured Content, each item of a kept Content Sequence
        that is removed on its own, with everything in it, by the items
        tuple of a path that ends with it, in the source's numbering
        (:mod:`~pymedphys._dicom.deidentify.removed_items`); empty otherwise.
    renumbered : mapping of ElementPath to tuple of int
        Under Clean Structured Content, the new values of each Referenced
        Content Item Identifier (0040,DB73) that the plan keeps and that a
        removed item moves the target of, so that it names the same item in
        the output; empty otherwise. A plain dictionary, as
        ``private_texts`` is.
    emptied : frozenset of ElementPath
        Under Clean Structured Content, each Content Sequence that the plan
        removes because every item of it is removed on its own; empty
        otherwise. It is Type 1C, required only where its item has
        relationships (PS3.3 Table C.17-6), so its loss is allowed.
    """

    elements: tuple[ElementPlan, ...]
    sequestrations: tuple[Sequestration, ...]
    # A mapping is not hashable, so it is left out of the hash.
    private_texts: Mapping[ElementPath, str] = dataclasses.field(
        default_factory=dict, hash=False
    )
    private_text_vms: Mapping[ElementPath, str] = dataclasses.field(
        default_factory=dict, hash=False
    )
    removed_items: frozenset[tuple[tuple[str, int], ...]] = frozenset()
    renumbered: Mapping[ElementPath, tuple[int, ...]] = dataclasses.field(
        default_factory=dict, hash=False
    )
    emptied: frozenset[ElementPath] = frozenset()

    def to_decode(self) -> tuple[ElementPath, ...]:
        """Return the paths of the elements that a consumer must read, in file order."""
        return tuple(element.path for element in self.elements if element.consumers)


def _consumers(action: str, container: bool, dummy: bool) -> frozenset[Consumer]:
    if container:
        return frozenset()
    found = {_ACTION_CONSUMERS[action]} if action in _ACTION_CONSUMERS else set()
    if dummy:
        found.add(Consumer.DUMMY_COMPARISON)
    if action != "K":
        found.add(Consumer.RESIDUAL_COLLECTION)
    return frozenset(found)


def _vr_contradicts_dictionary(tag: str, written: str | None) -> bool:
    """Whether a dictionary attribute is written with a VR it is not given."""
    attribute = dictionary_attribute(tag)
    return (
        attribute is not None
        and written not in (None, "UN")
        and written not in attribute.vrs
    )


def _has_dummy(path: ElementPath, vr: str | None, container: bool, action: str) -> bool:
    """Whether a generic or reviewed dummy value exists for the element."""
    if container:
        return action == "D" and (
            has_reviewed_items(path) or descends(path.tag, action, _within(path))
        )
    return vr in DUMMY_VRS or (path.tag == ICC_PROFILE and vr == "OB")


def _removing_ancestor(
    path: ElementPath, removing: dict[ElementPath, str]
) -> ElementPath | None:
    """Return the outermost sequence in ``removing`` that holds ``path``."""
    for depth, (tag, _) in enumerate(path.items):
        container = ElementPath(path.items[:depth], tag)
        if container in removing:
            return container
    return None


def _removing_item(
    path: ElementPath, removed: frozenset[tuple[tuple[str, int], ...]]
) -> tuple[tuple[str, int], ...] | None:
    """Return the outermost removed item that holds ``path``, if any."""
    for depth in range(1, len(path.items) + 1):
        if path.items[:depth] in removed:
            return path.items[:depth]
    return None


def _left_out_of_kept_item(
    path: ElementPath, kept_items: Mapping[ElementPath, frozenset[str]]
) -> bool:
    """Whether a kept item's reviewed rule leaves this element out (D-021)."""
    if not path.items:
        return False
    tag, _ = path.items[-1]
    attributes = kept_items.get(ElementPath(path.items[:-1], tag))
    return attributes is not None and path.tag not in attributes


def _compared_in_reviewed_dummy(
    path: ElementPath, removed_with: ElementPath, action: str
) -> bool:
    """Whether a reviewed dummy sequence's rule compares this element."""
    compared = REVIEWED_DUMMY_SEQUENCES.get(removed_with.tag, frozenset())
    return (
        action == "D"
        and has_reviewed_items(removed_with)
        and len(path.items) == len(removed_with.items) + 1
        and path.tag in compared
    )


@dataclasses.dataclass
class _PlainRemovals:
    """What plain X, where the IOD requires the attribute, removes with it.

    Each removed sequence, and each overlay group, by its items' path and
    group, maps to the first attribute in file order that removes it.
    """

    sequences: dict[ElementPath, ElementPath] = dataclasses.field(default_factory=dict)
    overlay_groups: dict[tuple[tuple, str], ElementPath] = dataclasses.field(
        default_factory=dict
    )

    def removed_for(self, path: ElementPath) -> ElementPath | None:
        """Return the attribute whose plain X removes ``path``, if any."""
        found = self.sequences.get(path)
        if found is None:
            found = self.overlay_groups.get((path.items, _group(path.tag)))
        return None if found == path else found


def _group(tag: str) -> str:
    return tag[1:5]


def _plan_plain_x(
    iod: IOD,
    path: ElementPath,
    vr: str | None,
    found: _PlainRemovals,
    sequestrations: list[Sequestration],
) -> None:
    """Record what a plain X on an attribute removes with it (D-020)."""
    removal = resolve_plain_x_in_iod(iod, path.tag, tuple(t for t, _ in path.items))
    if removal.extent is RemovalExtent.SEQUENCE:
        depth = removal.sequence
        assert depth is not None  # PlainRemoval checks this
        sequence = ElementPath(path.items[:depth], path.items[depth][0])
        found.sequences.setdefault(sequence, path)
    elif removal.extent is RemovalExtent.OVERLAY_GROUP:
        found.overlay_groups.setdefault((path.items, _group(path.tag)), path)
    elif removal.extent is RemovalExtent.SEQUESTER:
        sequestrations.append(
            Sequestration(path, _REMOVED, vr, SequesterReason.REQUIRED_BY_IOD)
        )


def _resolve(iod: IOD, path: ElementPath, rule: ElementRule) -> str:
    """Resolve a rule's action from the element's Type at its place (D-020)."""
    resolve = (
        resolve_in_iod if rule.action in COMPOUND_ACTIONS else resolve_plain_in_iod
    )
    return resolve(iod, path.tag, tuple(tag for tag, _ in path.items), rule.action)


def _plan(
    source: SourceEvidence,
    rules: ElementRules,
    iod: IOD,
    forced: _PlainRemovals,
    content_items: ContentItemPlan,
    lapsed: frozenset[ElementPath] = frozenset(),
    private: PrivatePlan | None = None,
) -> tuple[InstancePlan, _PlainRemovals]:
    """Plan every element, removing what ``forced`` says plain X removes.

    An element in ``content_items`` takes the action given there in place of
    its rule's, and each element in an item that it removes, or a Content
    Sequence that it empties, is removed, whatever its Type, as the
    engine's own removals are. The sequences in ``lapsed`` are removed too. ``private`` gives
    the action of each element of a private group under the Retain Safe
    Private Option. Also return what each plain X found removes with its
    attribute.
    """
    elements: list[ElementPlan] = []
    sequestrations: list[Sequestration] = []
    found = _PlainRemovals()
    removing: dict[ElementPath, str] = {}  # each removing sequence's action
    # Each sequence whose D keeps its items, with the attributes it keeps.
    kept_items: dict[ElementPath, frozenset[str]] = {}
    for path in source.paths():
        extent = source.element(path)
        vr = extent.location.vr
        container = extent.items is not None
        removed_with = _removing_ancestor(path, removing)
        if removed_with is not None:
            consumers = _consumers(
                _REMOVED,
                container,
                _compared_in_reviewed_dummy(path, removed_with, removing[removed_with]),
            )
            elements.append(
                ElementPlan(path, vr, None, _REMOVED, removed_with, consumers)
            )
            continue
        removed_item = _removing_item(path, content_items.removed_items)
        if removed_item is not None:
            consumers = _consumers(_REMOVED, container, False)
            elements.append(
                ElementPlan(
                    path,
                    vr,
                    None,
                    _REMOVED,
                    None,
                    consumers,
                    removed_item=removed_item,
                )
            )
            continue
        rule = rules.rule(path.tag, tuple(tag for tag, _ in path.items), iod=iod)
        if path in content_items:
            rule = ElementRule(
                path.tag,
                RuleSource.ANNOTATION
                if path in content_items.annotations
                else RuleSource.CONTENT_ITEM,
                content_items[path],
                path.tag,
            )
        elif path in content_items.emptied:
            rule = ElementRule(path.tag, RuleSource.CONTENT_ITEM, _REMOVED, path.tag)
        if _left_out_of_kept_item(path, kept_items):
            rule = ElementRule(path.tag, RuleSource.ENGINE, _REMOVED, path.tag)
        if rule.source is RuleSource.PRIVATE and private is not None:
            action = private.actions.get(path, _REMOVED)
            vr = private.vrs.get(path, vr)
        else:
            action = _resolve(iod, path, rule)
        removed_for = forced.removed_for(path) if action != _REMOVED else None
        lapses = path in lapsed and action != _REMOVED
        if removed_for is not None or lapses:
            action = _REMOVED
        elif (
            action == rule.action == _REMOVED
            and rule.source is not RuleSource.ENGINE
            and path not in content_items.emptied
        ):
            # The engine's own removals apply whatever the Type, as does
            # emptying a Content Sequence, whose Type 1C condition lapses.
            _plan_plain_x(iod, path, vr, found, sequestrations)
        if action != _REMOVED and _vr_contradicts_dictionary(path.tag, extent.vr):
            sequestrations.append(
                Sequestration(
                    path, action, extent.vr, SequesterReason.VR_NOT_IN_DICTIONARY
                )
            )
        elif (
            action == "D"
            and not _has_dummy(path, vr, container, action)
            and not (
                path == ENCAPSULATED_DOCUMENT
                and vr == "OB"
                and releases_document(rules.policy.options, iod.name)
            )
        ):
            # Under Clean Pixel Data, an Encapsulated PDF's document takes
            # its reviewed rendering for D, which the edit leaves to come
            # (D-061).
            sequestrations.append(
                Sequestration(path, action, vr, SequesterReason.NO_DUMMY_VALUE)
            )
        kept = kept_item_attributes(path.tag, _within(path))
        if container and not descends(path.tag, action, _within(path)):
            removing[path] = action
        elif container and action == "D" and kept is not None:
            kept_items[path] = kept
        consumers = _consumers(action, container, False)
        elements.append(
            ElementPlan(path, vr, rule, action, None, consumers, removed_for, lapses)
        )
    texts, vms = {}, {}
    if private is not None and private.texts:
        texts = {
            element.path: private.texts[element.path]
            for element in elements
            if element.action == "C" and element.path in private.texts
        }
        vms = {path: private.text_vms[path] for path in texts}
    if texts:
        # Cleaning may remove a private creator that the plan keeps, with
        # the text that it was kept for, so each is collected; cleaning
        # leaves out each that it writes (D-027).
        elements = [
            dataclasses.replace(
                element,
                consumers=element.consumers | {Consumer.RESIDUAL_COLLECTION},
            )
            if element.action == "K" and is_private_creator(element.path.tag)
            else element
            for element in elements
        ]
    kept = {element.path for element in elements if element.action in DESCENDED}
    removed_items = frozenset(
        item
        for item in content_items.removed_items
        if ElementPath(item[:-1], item[-1][0]) in kept
    )
    renumbered = {
        element.path: content_items.renumbered[element.path]
        for element in elements
        if element.path in content_items.renumbered and element.action == "K"
    }
    emptied = frozenset(
        element.path
        for element in elements
        if element.path in content_items.emptied and element.action == "X"
    )
    plan = InstancePlan(
        tuple(elements),
        tuple(sequestrations),
        texts,
        vms,
        removed_items,
        renumbered,
        emptied,
    )
    return plan, found


def _keeps_a_reference(plan: InstancePlan, source: SourceEvidence) -> bool:
    """Return whether the plan keeps a reference to an instance.

    A reference is kept where its element keeps a value: it has one in the
    source, and is neither removed nor emptied. The dummy item that D writes
    for Referenced Performed Procedure Step Sequence (0008,1111) holds a
    replacement Referenced SOP Instance UID, so that counts too.
    """
    for element in plan.elements:
        if element.path.tag in REVIEWED_DUMMY_SEQUENCES and element.action == "D":
            if "(0008,1155)" in REVIEWED_DUMMY_SEQUENCES[element.path.tag]:
                return True
        elif (
            element.action not in (_REMOVED, "Z")
            and is_instance_reference(element.path)
            and not _source_empty(source, element.path)
        ):
            return True
    return False


def _source_empty(source: SourceEvidence, path: ElementPath) -> bool:
    """Return whether the source holds the element with a zero-length value."""
    extent = source.element(path)
    return not extent.undefined_length and extent.end == extent.value_start


def _lapsed(
    plan: InstancePlan, source: SourceEvidence, iod: IOD
) -> frozenset[ElementPath]:
    """Return the module's kept sequences, where no other reference is kept."""
    kept = frozenset(
        element.path
        for element in plan.elements
        if is_common_instance_reference(element.path, iod)
        and element.action != _REMOVED
    )
    if not kept or _keeps_a_reference(plan, source):
        return frozenset()
    return kept


def _unkept(
    plan: InstancePlan, source: SourceEvidence, parsed: frozenset[ElementPath]
) -> frozenset[ElementPath]:
    """Return the parsed private sequences that the plan keeps nothing in.

    What counts is an element kept, replaced, or, for private text, cleaned,
    at any depth, that is not a sequence, whose kept container holds no
    value of its own, or a private creator, which is kept only for what its
    block keeps.
    """
    holding: set[ElementPath] = set()
    for element in plan.elements:
        path = element.path
        if (
            (
                element.action in DESCENDED
                or (element.action == "C" and is_private(path.tag))
            )
            and source.element(path).items is None
            and not is_private_creator(path.tag)
        ):
            holding.update(
                ElementPath(path.items[:depth], tag)
                for depth, (tag, _) in enumerate(path.items)
            )
    return frozenset(
        element.path
        for element in plan.elements
        if element.path in parsed
        and element.action in DESCENDED
        and element.path not in holding
    )


def plan_instance(
    source: SourceEvidence,
    rules: ElementRules,
    iod: IOD,
    content_items: ContentItemPlan = NO_CONTENT_ITEMS,
) -> InstancePlan:
    """Return the plan of every element of a source file's data set.

    A plain X can remove a sequence that encloses its attribute, or the
    other attributes of an overlay group, some of which come before it in
    file order, so the data set is planned again where one does. Under the
    Retain Safe Private Option, it is planned again, until none is left,
    with each private sequence that no rule lists removed where the plan
    keeps nothing in it. Removing such a sequence removes no value that the
    plan keeps or replaces, only the sequence and, where its block keeps
    nothing else, its private creator, so no other decision changes. Where
    the plan then keeps no reference to an instance outside the Common
    Instance Reference Module, it is planned once more with the module's
    sequences removed, which removes no reference that the decision rests
    on.

    Parameters
    ----------
    source : SourceEvidence
        The source file, from
        :func:`~pymedphys._dicom.deidentify.source.read_source`.
    rules : ElementRules
        The rule of every element under the run's policy.
    iod : IOD
        The instance's IOD, from its SOP Class UID
        (:func:`~pymedphys._dicom.deidentify.scope.classify`).
    content_items : ContentItemPlan, optional
        Under Clean Structured Content, the action of each content-item
        sequence that is kept, K, and of the value of each content item in
        it whose concept name Table E.3.4-1 or a supplementary row lists, in
        place of its rule's, with the items of a Content Sequence that it
        removes on their own, the nested Content Sequences that it empties,
        and the identifiers that it renumbers
        (:func:`~pymedphys._dicom.deidentify.content_items.content_item_actions`,
        D-047). Its rule's source is then
        :attr:`~pymedphys._dicom.deidentify.element_rules.RuleSource.CONTENT_ITEM`.
        Defaults to none.

    Returns
    -------
    InstancePlan
    """
    clean_text = CLEAN_DESCRIPTORS in rules.policy.options
    private = (
        None
        if rules.safe_private is None
        else private_plan(source, rules.safe_private, clean_text=clean_text)
    )
    plan, removals = _plan(
        source, rules, iod, _PlainRemovals(), content_items, private=private
    )
    if removals.sequences or removals.overlay_groups:
        # Planning again only removes more, so it finds nothing new to force.
        plan, _ = _plan(source, rules, iod, removals, content_items, private=private)
    unkept: frozenset[ElementPath] = frozenset()
    while private is not None and rules.safe_private is not None:
        found = _unkept(plan, source, private.parsed)
        if not found:
            break
        # Each pass removes at least one more sequence, so the passes end.
        unkept |= found
        private = private_plan(
            source, rules.safe_private, unkept, clean_text=clean_text
        )
        plan, _ = _plan(source, rules, iod, removals, content_items, private=private)
    lapsed = _lapsed(plan, source, iod)
    if lapsed:
        plan, _ = _plan(
            source, rules, iod, removals, content_items, lapsed, private=private
        )
    return plan
