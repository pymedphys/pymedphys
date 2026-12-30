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

"""Replace a required Tracking ID with a keyed token of its label (D-064).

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
(:attr:`~pymedphys._dicom.deidentify.content_items.ContentItemPlan.tracking_labels`).

D's generic dummy value for text is one constant, which would give every
tracked finding the same label. In its place, D writes a token of the run's
key: ``TRACK-`` followed by 32 letters from ``A`` to ``P``, each in upper or
lower case, 38 characters in all, which VR UT, Tracking ID's, allows.

DICOM compares tracking labels in two ways. UT makes case and leading
spaces significant, so an RT Structure Set or Segmentation may track two
findings whose labels differ only in case, and so do the PS3.16 templates
that give a Tracking Identifier directly, such as TID 1411, which requires
it, where given, to match the Tracking ID of the segment that it measures.
TID 4108, which the general measurement templates, such as TID 300, TID
1401, and TID 1402, and the CAD templates include, makes a tracking
identifier's case not significant; TID 1401 and TID 1402 too require it to
match the Tracking ID of the segment measured. Either may give the
identifier alone, without a Tracking Unique Identifier. A token keeps both
comparisons. Its letters, in upper case, encode the first 128 bits of the
label's HMAC-SHA256, with its case folded (:meth:`str.casefold`), in the
``"tracking-id"`` domain
(:meth:`~pymedphys._dicom.deidentify.keys.DeidKey.derive`), and 32 bits of
the HMAC-SHA256 of the label as it is decide which of them are in lower
case. So labels that are equal give equal tokens, labels that are equal
only when case is ignored give tokens that are equal only when case is
ignored, and other labels give tokens that differ, however they are
compared: a recipient that compares tokens as the source's labels are
compared, exactly, or ignoring case only where TID 4108 gives them, finds
the matches that the source's labels have, and, but for a chance collision
of digests (below), no others.

Trailing SPACE is UT's padding (PS3.5 Table 6.2-1), so it is not part of
the label. NUL is not UT's padding, but some writers pad with it, and
pydicom removes a trailing one when it reads a value, so it is removed too:
a reader's tolerance, not the standard's. Leading spaces, which UT makes
significant and TID 4108 forbids, are kept.

Labels that differ when case is ignored give tokens that differ when case
is ignored unless two digests of 128 bits collide, which for a million
labels has a probability below one in 10**26. Labels that differ only in
case give different tokens unless two digests of 32 bits collide, a
probability of one in 2**32 for each pair of such labels, which are rare.

The token depends on the label and the key alone. Within a run, and across
runs under one project key, a label always gives the same token, so an
observation of a finding has the same token in every instance that tracks
it, whichever object it is in, and whether or not it has a tracking UID.
Separate domains that reuse a label, such as two patients' "Lesion 1", get
the same token, as they had the same label, so findings are matched by
token only within the domain in which their labels are unique, as in the
source. A token holds nothing of the label but its keyed digests, so tokens
agree across runs only under one project key, never under run-scoped keys
(D-004).
"""

from __future__ import annotations

from .keys import DeidKey

TRACKING_ID = "(0062,0020)"
TRACKING_UID = "(0062,0021)"
# The derivation domain of the tokens, one of keys.DOMAINS.
DOMAIN = "tracking-id"
TOKEN_PREFIX = "TRACK-"
# Each letter of a token writes 4 bits of the folded label's derivation, and
# its case 1 bit of the label's own.
TOKEN_LETTERS = 32
_LETTERS = "ABCDEFGHIJKLMNOP"
# SPACE is UT's padding (PS3.5 Table 6.2-1). NUL is not, but some writers
# pad with it, and pydicom removes a trailing one when it reads a value, so
# it is removed too: a reader's tolerance, not the standard's.
_TRAILING = " \x00"


def tracking_token(label: str, key: DeidKey) -> str | None:
    """Return the keyed token that D writes in place of a tracking label.

    Parameters
    ----------
    label : str
        The source label of a Tracking ID (0062,0020), or the Text Value of
        a Tracking Identifier (112039, DCM).
    key : DeidKey
        The run's key.

    Returns
    -------
    str or None
        ``TRACK-`` and 32 letters, or None for a label that is empty once
        its trailing padding is removed, for which D writes its constant.

    Examples
    --------
    >>> from pymedphys._dicom.deidentify.keys import DeidKey
    >>> key = DeidKey(bytes(32))
    >>> token = tracking_token("Lesion 1", key)
    >>> len(token), token.startswith("TRACK-")
    (38, True)
    >>> tracking_token("Lesion 1  ", key) == token
    True
    >>> other_case = tracking_token("LESION 1", key)
    >>> other_case == token, other_case.casefold() == token.casefold()
    (False, True)
    >>> tracking_token(" Lesion 1", key).casefold() == token.casefold()
    False
    >>> tracking_token("   ", key) is None
    True
    """
    exact = label.rstrip(_TRAILING)
    if not exact:
        return None
    folded = key.derive(DOMAIN, "folded", exact.casefold())[: TOKEN_LETTERS // 2]
    case = int.from_bytes(
        key.derive(DOMAIN, "exact", exact)[: TOKEN_LETTERS // 8], "big"
    )
    letters = "".join(_LETTERS[byte >> 4] + _LETTERS[byte & 0xF] for byte in folded)
    return TOKEN_PREFIX + "".join(
        letter.lower() if case >> position & 1 else letter
        for position, letter in enumerate(letters)
    )
