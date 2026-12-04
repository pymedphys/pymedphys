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

A token is derived from the label alone, without leading or trailing spaces
or NUL padding, and with its case folded (:meth:`str.casefold`): PS3.16
TID 4108 says that a tracking identifier's case is not significant and that
it has no leading or trailing spaces, and the attribute and the content item
have one value. So within a run a finding has the same token in every
instance that tracks it, as Tracking UID's keyed replacement does, and
different findings have different tokens, unless two of 80 bits collide,
which for a million labels has a probability below one in 10**12. A token
holds nothing of the label but its keyed digest, so tokens agree across runs
only under one project key, never under run-scoped keys (D-004).
"""

from __future__ import annotations

import base64
from collections.abc import Sequence

from .keys import DeidKey

TRACKING_ID = "(0062,0020)"
# The derivation domain of the tokens, one of keys.DOMAINS.
DOMAIN = "tracking-id"
TOKEN_PREFIX = "TRACK-"
# 80 bits of the derivation, written as 16 base32 characters.
TOKEN_BYTES = 10
# UT values may be padded with trailing spaces (PS3.5 Table 6.2-1); some
# writers pad with NUL instead. PS3.16 TID 4108 forbids leading and trailing
# spaces in a tracking identifier, so neither is part of the label.
_PADDING = " \x00"


def tracking_token(label: str, key: DeidKey) -> str | None:
    """Return the token that replaces one Tracking ID, or None for an empty one.

    Parameters
    ----------
    label : str
        One decoded value of Tracking ID.
    key : DeidKey
        The run's key.

    Returns
    -------
    str or None
        ``TRACK-`` and 16 base32 characters, the same for every spelling of
        the label that differs only in case or in leading or trailing
        padding; None where the label is empty once its padding is removed,
        which identifies no finding.

    Examples
    --------
    >>> key = DeidKey(bytes(32))
    >>> token = tracking_token("Lesion 1  ", key)
    >>> len(token), token.startswith("TRACK-"), token == tracking_token("LESION 1", key)
    (22, True, True)
    >>> token == tracking_token("Lesion 2", key)
    False
    >>> tracking_token("  ", key) is None
    True
    """
    stripped = label.strip(_PADDING)
    if not stripped:
        return None
    digest = key.derive(DOMAIN, stripped.casefold())[:TOKEN_BYTES]
    return TOKEN_PREFIX + base64.b32encode(digest).decode("ascii")


def tracking_tokens(source: Sequence[str], key: DeidKey) -> tuple[str, ...] | None:
    """Return the tokens that replace a Tracking ID's values, if each has one.

    Parameters
    ----------
    source : sequence of str
        The attribute's decoded values.
    key : DeidKey
        The run's key.

    Returns
    -------
    tuple of str or None
        A token for each value, in order; None where the attribute has no
        value, or a value that is empty once its padding is removed, so
        that D writes its generic dummy value instead.
    """
    tokens = tuple(tracking_token(str(value), key) for value in source)
    if not tokens or any(token is None for token in tokens):
        return None
    return tuple(token for token in tokens if token is not None)
