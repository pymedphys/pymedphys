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

from functools import cache
from typing import NamedTuple

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from .compat import ensure_transfer_syntax
from .deidentify.codes import load_coding_schemes
from .utilities.derived import decode_implicit_sequence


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
    element = dataset.get_item(tag)
    if element is None:
        return None
    # A defined-length implicit sequence may still be raw or may already
    # have been exposed as UN. Never modify pydicom's global dictionary.
    if element.VR == "UN" or (
        element.VR is None and dataset.original_encoding == (True, True)
    ):
        return decode_implicit_sequence(element.value, tag, encodings)
    element = dataset[tag]
    if element.VR != "SQ":
        raise ValueError("Expected an RT Dose code sequence.")
    return element.value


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


class _DoseMetadata(NamedTuple):
    units: str | None
    kind: str | None
    summation: str | None
    units_code: _DoseCode | None
    type_code: _DoseCode | None
    modifiers: tuple[_DoseCode, ...]
    intent: _DoseCode | None
    normalisation_dose: float | None = None
    normalisation_units: str | None = None
    normalisation_units_code: _DoseCode | None = None
    schemes: frozenset[_Scheme] = frozenset()


def _is_gray_unit(code: _DoseCode | None) -> bool:
    """Recognise the UCUM scales of gray supported for normalisation."""
    return (
        code is not None
        and code.scheme == "UCUM"
        and code.value in {"Gy", "cGy", "mGy", "uGy"}
    )


def _dose_metadata(dataset) -> _DoseMetadata:
    encodings = pydicom.charset.convert_encodings(dataset.get("SpecificCharacterSet"))
    units = _single_item(dataset, 0x30040020, encodings)
    kind = _single_item(dataset, 0x30040021, encodings)
    intent = _single_item(dataset, 0x30040024, encodings)
    modifiers = ()
    if kind is not None and 0x30040022 in kind:
        items = _code_sequence(kind, 0x30040022, encodings)
        if not items:
            raise ValueError("Expected at least one RT Dose type modifier.")
        modifiers = tuple(_code(item) for item in items)
    metadata = _DoseMetadata(
        _term(dataset, "DoseUnits"),
        _term(dataset, "DoseType"),
        _term(dataset, "DoseSummationType"),
        _code(units) if units is not None else None,
        _code(kind) if kind is not None else None,
        modifiers,
        _code(intent) if intent is not None else None,
    )
    # Validate each declaration independently, before normalisation or a
    # comparison with a dose lacking the optional code (PS3.3 C.8.8.3).
    if metadata.units not in (None, "GY", "RELATIVE", "CODED"):
        raise ValueError("Expected DoseUnits GY, RELATIVE, or CODED.")
    unit = metadata.units_code
    if metadata.units == "GY" and unit and (unit.scheme, unit.value) != ("UCUM", "Gy"):
        raise ValueError("DoseUnits GY requires Gy in UCUM when a code is present.")
    if metadata.units == "CODED" and unit is None:
        raise ValueError("DoseUnits CODED requires a unit code.")
    kind_code = metadata.type_code
    # PS3.16 CID 9587 distinguishes radiation dose from dose rate,
    # specific absorption rate, LET and RBE. These last four cannot be
    # measured in Gy or describe an ordinary physical or effective dose.
    if (
        kind_code
        and (
            metadata.units == "GY"
            or _is_gray_unit(unit)
            or metadata.kind in ("PHYSICAL", "EFFECTIVE")
        )
        and (kind_code.scheme, kind_code.value)
        in {
            ("DCM", "131401"),
            ("DCM", "131402"),
            ("MSH", "D018499"),
            ("MSH", "D012062"),
        }
    ):
        raise ValueError(
            "DoseType or DoseUnits conflicts with the interpreted type code."
        )
    if metadata.kind == "CODED":
        if metadata.type_code is None:
            raise ValueError("DoseType CODED requires an interpreted type code.")
        if metadata.intent is None:
            raise ValueError("DoseType CODED requires an intent code.")
    codes = (metadata.units_code, metadata.type_code, metadata.intent, *modifiers)
    return metadata._replace(schemes=_used_schemes(dataset, codes))


def _code_identity(code: _DoseCode | None):
    # Display text may differ, including translations of the same code.
    if code is None:
        return None
    return code.scheme, code.version, code.value
