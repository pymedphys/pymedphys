# Copyright (C) 2025-2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2016-2021 Matthew Jennings and Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Shared RT Dose decoding, scaling and quantity declarations."""

import copy
from functools import cache
from typing import NamedTuple

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from .compat import ensure_transfer_syntax
from .deidentify.codes import load_coding_schemes
from .utilities.derived import standard_sequence


def _dose_snapshot(dataset):
    """Isolate lazy DICOM decoding without copying a cached pixel array."""
    # Slicing loads deferred elements into the original FileDataset. Keep
    # its backing file on the copy instead, so only the copy reads them.
    for tag in dataset.keys():
        raw = dataset.get_item(tag, keep_deferred=True)
        if (
            isinstance(raw, pydicom.dataelem.RawDataElement)
            and raw.length
            and raw.value is None
        ):
            return copy.deepcopy(dataset)
    snapshot = copy.deepcopy(dataset[:])
    if hasattr(dataset, "file_meta"):
        snapshot.file_meta = copy.deepcopy(dataset.file_meta)
    return snapshot


def _check_dose_encoding(ds):
    # PS3.3 C.7.5.1.1.2 defines padding in the unscaled pixel domain.
    # It represents no measured dose. A common high sentinel can determine
    # the gamma normalisation and pass while excluding every real sample.
    if "PixelPaddingValue" in ds or "PixelPaddingRangeLimit" in ds:
        raise ValueError(
            "RT Dose with PixelPaddingValue or PixelPaddingRangeLimit is unsupported. "
            "Obtain a dose grid without padding from the source system."
        )
    # PS3.5 8.2 stores the least significant 16-bit word first in OW.
    # A decoder treating Big Endian words as a single 32-bit integer can
    # therefore change a value of 65536 to 1. Refuse before decoding.
    ensure_transfer_syntax(ds)
    if not ds.file_meta.TransferSyntaxUID.is_little_endian:
        raise ValueError("Big Endian RT Dose pixel data are not supported.")


def dose_from_dataset(ds, *, as_float=False):
    """Scale stored RT Dose samples, preserving decimal mode."""
    _check_dose_encoding(ds)
    if as_float:
        return ds.pixel_array.astype(np.float64) * float(ds.DoseGridScaling)
    return ds.pixel_array * ds.DoseGridScaling


class _DoseCode(NamedTuple):
    """An immutable DICOM code, independent of the source dataset."""

    value: str
    scheme: str | None
    version: str | None
    meaning: str | None


def _term(item, keyword: str) -> str | None:
    value = getattr(item, keyword, None)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Expected a single text value for {keyword}.")
    return value.strip() or None


def _code(item) -> _DoseCode:
    values = [
        value
        for name in ("CodeValue", "LongCodeValue", "URNCodeValue")
        if (value := _term(item, name))
    ]
    if len(values) != 1:
        raise ValueError("Expected one code value in an RT Dose code sequence.")
    # Basic Code Sequence Macro, PS3.3 Table 8.8-1a. Only URN Code
    # Value may omit the scheme. A translation of the meaning must not
    # affect the identity of a code.
    scheme = _term(item, "CodingSchemeDesignator")
    version = _term(item, "CodingSchemeVersion")
    meaning = _term(item, "CodeMeaning")
    if not scheme and (not _term(item, "URNCodeValue") or version):
        raise ValueError("Expected a coding scheme for the RT Dose code.")
    if not meaning:
        raise ValueError("Expected CodeMeaning for the RT Dose code.")
    return _DoseCode(values[0], scheme, version, meaning)


def _code_sequence(dataset, tag: int, encodings: list[str]):
    """Decode known SQ tags missing from older dictionaries (PS3.3 C.8.8.3)."""
    if tag not in dataset:
        return None
    items = standard_sequence(dataset, tag, encodings)
    if items is None:
        raise ValueError("Expected an RT Dose code sequence.")
    return items


def _single_item(dataset, tag: int, encodings: list[str]):
    items = _code_sequence(dataset, tag, encodings)
    if items is None:
        return None
    if len(items) != 1:
        raise ValueError("Expected one item in the RT Dose code sequence.")
    return items[0]


class _Scheme(NamedTuple):
    designator: str
    version: str | None
    uid: str | None
    registry: str | None
    external_id: str | None


@cache
def _standard_schemes():
    return {s.designator: s.uid for s in load_coding_schemes().rows if s.uid}


def _coding_schemes(ds):
    """Read the instance-wide dictionary in PS3.3 Table C.12-1."""
    definitions = {}
    for entry in ds.get("CodingSchemeIdentificationSequence", ()):
        name = _term(entry, "CodingSchemeDesignator")
        uid = _term(entry, "CodingSchemeUID")
        if not name:
            raise ValueError("Missing coding scheme designator.")
        if uid and not pydicom.uid.UID(uid).is_valid:
            raise ValueError("Invalid coding scheme UID.")
        if name in _standard_schemes() and uid != _standard_schemes()[name]:
            raise ValueError("Explicit coding scheme conflicts with DICOM PS3.16.")
        # A registered UID identifies the scheme even when only one
        # source provides the optional registry details.
        scheme = _Scheme(
            name,
            _term(entry, "CodingSchemeVersion"),
            uid,
            None if uid else _term(entry, "CodingSchemeRegistry"),
            None if uid else _term(entry, "CodingSchemeExternalID"),
        )
        if name in definitions and definitions[name][0] != scheme:
            raise ValueError("Conflicting coding scheme definitions.")
        definitions[name] = (scheme, entry)
    return definitions


def _local_scheme(definitions, code):
    if code.scheme not in definitions:
        return None
    scheme, _ = definitions[code.scheme]
    if scheme.version and code.version and scheme.version != code.version:
        raise ValueError("Conflicting coding scheme versions.")
    if not scheme.uid and not (scheme.registry and scheme.external_id):
        raise ValueError("Cannot verify the referenced local coding scheme.")
    if scheme.designator in _standard_schemes():
        return None
    return scheme


def _used_schemes(ds, codes):
    # Preserve the public four-field code tuple. Keep only immutable
    # identities for the dictionaries actually used by this quantity.
    definitions = _coding_schemes(ds)
    return frozenset(
        scheme
        for code in codes
        if code is not None and (scheme := _local_scheme(definitions, code)) is not None
    )


# A coded entry is the primary code followed by its optional equivalents.
# Keep the association per item, particularly for multi-item modifiers.
_Entry = tuple[_DoseCode, ...]


def _entry(item) -> _Entry:
    """Read PS3.3 Tables 8.8-1, 8.8-1a and 8.8-1b, ignoring context labels."""
    if item is None:
        return ()
    primary = _code(item)
    if "EquivalentCodeSequence" not in item:
        return (primary,)
    equivalents = item["EquivalentCodeSequence"]
    if equivalents.VR != "SQ" or not equivalents.value:
        raise ValueError("Expected one or more equivalent codes.")
    # An equivalent uses the Basic Coded Entry, not another full macro.
    if any("EquivalentCodeSequence" in other for other in equivalents.value):
        raise ValueError("Unexpected nested Equivalent Code Sequence.")
    return (primary, *map(_code, equivalents.value))


def _identity(entry: _Entry):
    # Display text may differ, including translations of the same code.
    return frozenset((c.scheme, c.version, c.value) for c in entry)


def _primary(entry: _Entry) -> _DoseCode | None:
    return entry[0] if entry else None


_GRAY = {"Gy", "cGy", "mGy", "uGy"}
_ABSOLUTE_UNITS = _GRAY | {"Gy/s", "W/kg", "keV/um"}
# PS3.16 CIDs 9586 and 9587. An unknown extension has no inferred scale.
_QUANTITIES: dict[tuple[str | None, str], set[str]] = {
    ("DCM", "131400"): _GRAY,
    ("DCM", "131401"): {"Gy/s"},
    ("DCM", "131402"): {"W/kg"},
    ("MSH", "D018499"): {"keV/um"},
    ("MSH", "D012062"): {"1", "%"},
}


class _DoseMetadata(NamedTuple):
    units: str | None
    kind: str | None
    summation: str | None
    source_unit: _Entry
    interpreted_type: _Entry
    modifier_entries: tuple[_Entry, ...]
    intended_use: _Entry
    schemes: frozenset[_Scheme]
    normalisation_dose: float | None = None
    normalisation_units: str | None = None

    @property
    def units_code(self) -> _DoseCode | None:
        return _primary(self.source_unit) if self.normalisation_dose is None else None

    @property
    def normalisation_units_code(self) -> _DoseCode | None:
        return (
            _primary(self.source_unit) if self.normalisation_dose is not None else None
        )

    @property
    def type_code(self) -> _DoseCode | None:
        return _primary(self.interpreted_type)

    @property
    def modifiers(self) -> tuple[_DoseCode, ...]:
        return tuple(entry[0] for entry in self.modifier_entries)

    @property
    def intent(self) -> _DoseCode | None:
        return _primary(self.intended_use)

    @property
    def modifier_identities(self):
        return frozenset(map(_identity, self.modifier_entries))

    @property
    def ucum(self):
        return next((c for c in self.source_unit if c.scheme == "UCUM"), None)

    @property
    def unit_identity(self):
        versions = frozenset(
            (c.scheme, c.version) for c in self.source_unit if c.version
        )
        return self._scale(), versions

    def _scale(self):
        # A direct UCUM declaration and its explicit synonym mean the same
        # scale. Local scheme definitions are checked separately.
        code = self.ucum
        if code and self.normalisation_dose is not None and code.value in _GRAY:
            return ("GY", None)
        units = self.normalisation_units or self.units
        if units == "GY":
            return ("GY", None)
        return units, _identity((code,) if code else self.source_unit)


def _dose_metadata(dataset) -> _DoseMetadata:
    encodings = pydicom.charset.convert_encodings(dataset.get("SpecificCharacterSet"))
    units = _entry(_single_item(dataset, 0x30040020, encodings))
    kind = _single_item(dataset, 0x30040021, encodings)
    interpreted_type = _entry(kind)
    intent = _entry(_single_item(dataset, 0x30040024, encodings))
    modifiers: tuple[_Entry, ...] = ()
    if kind is not None and 0x30040022 in kind:
        items = _code_sequence(kind, 0x30040022, encodings)
        if not items:
            raise ValueError("Expected at least one RT Dose type modifier.")
        modifiers = tuple(_entry(item) for item in items)
    entries = (units, interpreted_type, intent, *modifiers)
    metadata = _DoseMetadata(
        _term(dataset, "DoseUnits"),
        _term(dataset, "DoseType"),
        _term(dataset, "DoseSummationType"),
        units,
        interpreted_type,
        modifiers,
        intent,
        _used_schemes(dataset, (code for entry in entries for code in entry)),
    )
    _validate_quantity(metadata)
    return metadata


def _validate_quantity(metadata: _DoseMetadata):
    # Validate each declaration independently before any normalisation.
    if metadata.units not in (None, "GY", "RELATIVE", "CODED"):
        raise ValueError("Expected DoseUnits GY, RELATIVE, or CODED.")
    unit = metadata.units_code
    if metadata.units == "GY" and unit and (unit.scheme, unit.value) != ("UCUM", "Gy"):
        raise ValueError("DoseUnits GY requires Gy in UCUM when a code is present.")
    if metadata.units == "CODED" and unit is None:
        raise ValueError("DoseUnits CODED requires a unit code.")
    if metadata.kind == "CODED":
        if metadata.type_code is None:
            raise ValueError("DoseType CODED requires an interpreted type code.")
        if metadata.intent is None:
            raise ValueError("DoseType CODED requires an intent code.")

    scales = {(c.value, c.version) for c in metadata.source_unit if c.scheme == "UCUM"}
    if len(scales) > 1:
        raise ValueError("Conflicting UCUM codes for DoseUnits.")
    scale = metadata.ucum.value if metadata.ucum else None
    if metadata.units == "RELATIVE" and scale in _ABSOLUTE_UNITS:
        raise ValueError("DoseUnits RELATIVE conflicts with an absolute unit.")
    kinds = {
        (c.scheme, c.value) for c in metadata.interpreted_type
    } & _QUANTITIES.keys()
    if len(kinds) > 1:
        raise ValueError("Conflicting interpreted DoseType codes.")
    if kinds:
        allowed = _QUANTITIES[kinds.pop()]
        if (
            metadata.kind in ("PHYSICAL", "EFFECTIVE") or metadata.units == "GY"
        ) and allowed != _GRAY:
            raise ValueError("DoseType conflicts with the interpreted type code.")
        if scale in _ABSOLUTE_UNITS and scale not in allowed:
            raise ValueError("DoseType conflicts with the declared DoseUnits.")
