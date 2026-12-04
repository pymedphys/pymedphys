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

"""Replace a required Tracking ID with a keyed token of its finding (D-064).

Tracking ID (0062,0020) is a text label that tracks a finding or feature,
such as a lesion, across reporting objects, and PS3.3 requires it to be
unique within the domain in which it is used. It accompanies Tracking UID
(0062,0021): in Structure Set ROI Sequence (3006,0020) of an RT Structure
Set (from DICOM 2026e) and in the Segment Description Macro of a
Segmentation or Surface Segmentation, each is Type 1C, required if the
other is present. Its supplementary rule removes it by Type, so where the
IOD requires it, D writes a dummy value. PS3.3 Table C.8-41 says that it
has the value of the Tracking Identifier (112039, DCM) content item of a
Structured Report that references the ROI, whose Text Value (0040,A160) D
writes in the same way under Clean Structured Content
(:attr:`~pymedphys._dicom.deidentify.content_items.ContentItemPlan.tracking_labels`),
beside the UID (0040,A124) of a Tracking Unique Identifier (112040, DCM)
where the report has one
(:attr:`~pymedphys._dicom.deidentify.content_items.ContentItemPlan.tracking_uids`).

D's generic dummy value for text is one constant, which would give every
tracked finding the same label. In its place, D writes a token of the run's
key: ``TRACK-`` followed by the base32 encoding (RFC 4648) of the first 10
bytes of an HMAC-SHA256 in the ``"tracking-id"`` domain
(:meth:`~pymedphys._dicom.deidentify.keys.DeidKey.derive`), 22 characters
in all, each an upper-case letter, a digit from 2 to 7, or the hyphen, which
VR UT, Tracking ID's, allows.

The token is derived from the label's tracking UID where it has one, which
every Tracking ID that its IOD requires has, so it tells findings apart, and
matches observations of one finding, exactly as their tracking UIDs do:
labels that differ only in case or spaces, which may name different
findings in a structure set, in one instance or in several, never share a
token, and a finding whose label a later object gives in another case keeps
its token. A Tracking Identifier may have no Tracking Unique Identifier,
since PS3.16 TID 4108, which the general measurement templates, such as TID
300 and TID 1400, and the CAD templates include, needs only one of the two,
and makes a tracking identifier's case not significant. Such a label takes a
token of its text without trailing spaces, with its case folded, so that
text-only observations of one finding share a token whatever their case;
leading spaces, which VR UT makes significant and TID 4108 forbids, are
kept. The two derivations have different inputs, so a label's token never
equals a tracking UID's, and a text-only observation is not linked by its
token to observations that carry the UID.

SPACE is UT's padding (PS3.5 Table 6.2-1). NUL is not, but some writers pad
with it, and pydicom removes a trailing one when it reads a value, so it is
removed too: a reader's tolerance, not the standard's. A UID's trailing NUL
is its padding.

Within a run, and across runs under one project key, one tracking UID, or
one text-only label, always gives the same token, and different ones give
different tokens, unless two of 80 bits collide, which for a million
findings has a probability below one in 10**12. Text-only labels have no UID
to tell domains apart, so two patients' text-only "Lesion 1" share a token,
as they shared the label. A token holds nothing of the label or the UID but
its keyed digest, so tokens agree across runs only under one project key,
never under run-scoped keys (D-004).
"""

from __future__ import annotations

import base64

from .keys import DeidKey

TRACKING_ID = "(0062,0020)"
TRACKING_UID = "(0062,0021)"
# The derivation domain of the tokens, one of keys.DOMAINS.
DOMAIN = "tracking-id"
TOKEN_PREFIX = "TRACK-"
# 80 bits of the derivation, written as 16 base32 characters.
TOKEN_BYTES = 10
# SPACE is UT's padding (PS3.5 Table 6.2-1). NUL is not, but some writers
# pad with it, and pydicom removes a trailing one when it reads a value, so
# it is removed too: a reader's tolerance, not the standard's. A UI value's
# padding is NUL.
_TRAILING = " \x00"
# What each derivation's message starts with, so that a label's never
# equals a UID's.
_FROM_UID = "uid:"
_FROM_LABEL = "label:"


def folded_label(label: str) -> str:
    """Return a text-only label as its token compares it.

    Trailing padding is removed and case folded (:meth:`str.casefold`), as
    PS3.16 TID 4108 compares tracking identifiers; leading spaces are kept,
    since VR UT makes them significant.

    Examples
    --------
    >>> folded_label("Lesion 1  ") == folded_label("LESION 1")
    True
    >>> folded_label(" Lesion 1") == folded_label("Lesion 1")
    False
    """
    return label.rstrip(_TRAILING).casefold()


def tracking_token(label: str, key: DeidKey, uid: str | None = None) -> str | None:
    """Return the token that replaces one tracking label, or None for an empty one.

    Parameters
    ----------
    label : str
        The decoded value of a Tracking ID, or of a Tracking Identifier's
        Text Value.
    key : DeidKey
        The run's key.
    uid : str, optional
        The decoded value of the tracking UID beside it, if any: a Tracking
        ID's Tracking UID, or the UID of a Tracking Identifier's Tracking
        Unique Identifier.

    Returns
    -------
    str or None
        ``TRACK-`` and 16 base32 characters: of the tracking UID where there
        is one, and otherwise of the label as :func:`folded_label` folds it.
        None where the label is empty once its padding is removed, which
        identifies no finding.

    Examples
    --------
    >>> key = DeidKey(bytes(32))
    >>> token = tracking_token("Lesion 1", key, "1.2.3")
    >>> len(token), token.startswith("TRACK-"), token == tracking_token("LESION 1", key, "1.2.3")
    (22, True, True)
    >>> token == tracking_token("Lesion 1", key, "1.2.4")
    False
    >>> tracking_token("Lesion 1", key) == tracking_token("lesion 1  ", key) != token
    True
    >>> tracking_token("  ", key, "1.2.3") is None
    True
    """
    folded = folded_label(label)
    if not folded:
        return None
    tracked = (uid or "").rstrip(_TRAILING)
    message = _FROM_UID + tracked if tracked else _FROM_LABEL + folded
    digest = key.derive(DOMAIN, message)[:TOKEN_BYTES]
    return TOKEN_PREFIX + base64.b32encode(digest).decode("ascii")
