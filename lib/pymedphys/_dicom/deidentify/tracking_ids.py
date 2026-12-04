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

"""Replace a required Tracking ID with a keyed token (D-064).

Tracking ID (0062,0020) is a text label that tracks a finding or feature,
such as a lesion, across reporting objects, and PS3.3 requires it to be
unique within the domain in which it is used. It accompanies Tracking UID
(0062,0021), and both are Type 1C in Structure Set ROI Sequence (3006,0020)
of an RT Structure Set (from DICOM 2026e) and in the Segment Description
Macro of a Segmentation or Surface Segmentation. Its supplementary rule
removes it by Type, so where the IOD requires it, D writes a dummy value.
PS3.3 Table C.8-41 says that it has the value of the Tracking Identifier
(112039, DCM) content item of a Structured Report that references the ROI,
whose Text Value (0040,A160) D writes in the same way under Clean
Structured Content
(:attr:`~pymedphys._dicom.deidentify.content_items.ContentItemPlan.tracking_labels`).

D's generic dummy value for text is one constant, which would give every
tracked finding the same label. In its place, D writes a token of the run's
key: ``TRACK-`` followed by the base32 encoding (RFC 4648) of the first 10
bytes of the label's HMAC-SHA256 in the ``"tracking-id"`` domain
(:meth:`~pymedphys._dicom.deidentify.keys.DeidKey.derive`), 22 characters
in all, each an upper-case letter, a digit from 2 to 7, or the hyphen, which
VR UT, Tracking ID's, allows.

A token is derived from the label without leading or trailing spaces, and
with its case folded (:meth:`str.casefold`). PS3.16 TID 4108, which the
general measurement templates, such as TID 300 and TID 1400, and the CAD
templates include, makes a tracking identifier's case not significant and forbids
leading and trailing spaces, so a report under it may give one finding's
label in another case; and TID 1401 and TID 1402 require such a label to
match the Tracking ID of the segment that it measures. Folding is a
function of the label, so identical labels still give identical tokens
wherever they are, and the links that DICOM requires between a structure
set or segmentation and its reports hold. A trailing NUL, which is not
UT's padding but which pydicom removes when it reads a value, is removed
too.

Folding would merge two findings whose labels differ only in case or outer
spaces, which VR UT and an RT Structure Set used without any report keep
apart. :func:`ambiguous_label` finds them where one instance has them, as
two tracked labels that fold alike and differ, each with its own tracking
UID, and the instance is sequestered rather than written with one token for
both. Labels that fold alike without two tracking UIDs to tell them apart,
such as those of a CAD report that tracks its findings by text alone, are
one finding, as TID 4108 makes them.

The token depends on the folded label and the key alone. Within a run, and
across runs under one project key, labels that fold alike always give the
same token, so an observation of a finding has the same token in every
instance that tracks it, and other labels give different tokens, unless two
of 80 bits collide, which for a million labels has a probability below one
in 10**12. Separate domains that reuse a label, such as two patients'
"Lesion 1", get the same token, as they had the same label, and an instance
cannot show whether two instances' labels name one finding, so findings are
matched by token only within the domain in which their labels are unique. A
token holds nothing of the label but its keyed digest, so tokens agree
across runs only under one project key, never under run-scoped keys
(D-004).
"""

from __future__ import annotations

import base64
from collections.abc import Iterable
from typing import TypeVar

from .keys import DeidKey

TRACKING_ID = "(0062,0020)"
TRACKING_UID = "(0062,0021)"
# The derivation domain of the tokens, one of keys.DOMAINS.
DOMAIN = "tracking-id"
TOKEN_PREFIX = "TRACK-"
# 80 bits of the derivation, written as 16 base32 characters.
TOKEN_BYTES = 10
# SPACE is UT's padding, and TID 4108 forbids leading and trailing spaces in
# a tracking identifier (PS3.5 Table 6.2-1). NUL is not UT's padding, but
# some writers pad with it, and pydicom removes a trailing one when it reads
# a value, so it is removed too: a reader's tolerance, not the standard's.
_OUTER = " \x00"

_Place = TypeVar("_Place")


def folded_label(label: str) -> str:
    """Return a label as a token compares it: without outer spaces, case folded.

    Examples
    --------
    >>> folded_label(" Lesion 1  ") == folded_label("LESION 1")
    True
    >>> folded_label("Lesion  1") == folded_label("Lesion 1")
    False
    """
    return label.strip(_OUTER).casefold()


def tracking_token(label: str, key: DeidKey) -> str | None:
    """Return the token that replaces one tracking label, or None for an empty one.

    Parameters
    ----------
    label : str
        The decoded value of a Tracking ID, or of a Tracking Identifier's
        Text Value.
    key : DeidKey
        The run's key.

    Returns
    -------
    str or None
        ``TRACK-`` and 16 base32 characters, the same for every label that
        :func:`folded_label` folds alike; None where the label is empty once
        its outer spaces are removed, which identifies no finding.

    Examples
    --------
    >>> key = DeidKey(bytes(32))
    >>> token = tracking_token("Lesion 1", key)
    >>> len(token), token.startswith("TRACK-"), token == tracking_token(" LESION 1 ", key)
    (22, True, True)
    >>> token == tracking_token("Lesion 2", key)
    False
    >>> tracking_token("  ", key) is None
    True
    """
    folded = folded_label(label)
    if not folded:
        return None
    digest = key.derive(DOMAIN, folded)[:TOKEN_BYTES]
    return TOKEN_PREFIX + base64.b32encode(digest).decode("ascii")


def ambiguous_label(
    tracked: Iterable[tuple[_Place, str | None, str | None]],
) -> _Place | None:
    """Return a place whose label would share another finding's token.

    Parameters
    ----------
    tracked : iterable of (place, str or None, str or None)
        Each tracked label of one instance, in order: its place, its
        decoded value, and the decoded value of the tracking UID beside it,
        or None for either that it does not have.

    Returns
    -------
    place or None
        The first label whose folded form another label's matches, though
        the two differ, and whose tracking UID differs from the other's:
        two findings that one token would merge. None where there is none.
        Labels without a tracking UID, or with the same one, are one finding;
        identical labels with different tracking UIDs keep the source's own
        clash, which their tokens repeat rather than make.

    Examples
    --------
    >>> ambiguous_label([("a", "Nodule", "1.2.3"), ("b", "NODULE", "1.2.4")])
    'b'
    >>> ambiguous_label([("a", "Nodule", "1.2.3"), ("b", "NODULE", "1.2.3")]) is None
    True
    >>> ambiguous_label([("a", "Nodule", None), ("b", "NODULE", None)]) is None
    True
    >>> ambiguous_label([("a", "Nodule", "1.2.3"), ("b", "Nodule", "1.2.4")]) is None
    True
    """
    seen: dict[str, list[tuple[str, str]]] = {}
    for place, label, uid in tracked:
        if label is None or uid is None:
            continue
        folded = folded_label(label)
        exact = label.rstrip(_OUTER)
        uid = uid.rstrip(_OUTER)
        if not folded or not uid:
            continue
        if any(
            other != exact and other_uid != uid
            for other, other_uid in seen.get(folded, ())
        ):
            return place
        seen.setdefault(folded, []).append((exact, uid))
    return None
