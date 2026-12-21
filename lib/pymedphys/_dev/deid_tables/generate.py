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

"""Generate the de-identification rule tables from the pinned edition.

``pymedphys dev deid-tables`` runs :func:`generate`. Every source file is
checked against the SHA-256 digest pinned here before it is parsed, and each
generated file records the edition, the source digests, a digest of its rows,
and the attribution of its part and edition: its acknowledgement, such as
"DICOM PS3.15 <edition>, © NEMA", a link to the DICOM Standard, and NEMA's
trademark notice. The tables' notice file, which the package lists among its
licence files, is generated with them and names each table's attribution.
"""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import pathlib
import re
import sys
import tempfile
import textwrap
import urllib.error
from collections.abc import Callable, Mapping

from pymedphys._data.download import download_with_progress
from pymedphys._dicom.deidentify import attribution
from pymedphys._dicom.deidentify.codes import (
    ANATOMIC_REGIONS_TABLE,
    CODE_TABLES,
    SNOMED_ID_TABLE,
)
from pymedphys._dicom.deidentify.iods import IOD_MODULES_TABLE, MODULE_ATTRIBUTES_TABLE
from pymedphys._dicom.deidentify.loinc_terms import load_loinc_terms
from pymedphys._dicom.deidentify.requirements import PARAGRAPHS_FILE, PARAGRAPHS_TABLE
from pymedphys._dicom.deidentify.residual_exemptions import (
    BODY_PART_TERMS_TABLE,
    DEFINED_TERMS_TABLE,
)
from pymedphys._dicom.deidentify.sop_classes import STORAGE_SOP_CLASS_TABLE
from pymedphys._dicom.deidentify.standard import SCHEMA, STANDARD_DIR, content_sha256
from pymedphys._dicom.deidentify.structured_content import (
    FILE as STRUCTURED_CONTENT_FILE,
)
from pymedphys._dicom.deidentify.uid_registry import UID_TABLES

from . import annex_e, chtml, ps3_3, ps3_3_terms, ps3_4, ps3_6, ps3_16
from .sources import SourceDigestError, read_verified_source

# NEMA serves the current edition only under "current". Superseded editions
# are served from their own directory, apparently unchanged (the archived 2026c
# pages keep their original modification dates). Either location is accepted,
# provided the file matches its pinned digest.
_SOURCE_URLS = (
    "https://dicom.nema.org/medical/dicom/{edition}/output/{path}",
    "https://dicom.nema.org/medical/dicom/current/output/{path}",
)

DEFAULT_OUTPUT_DIR = STANDARD_DIR


@dataclasses.dataclass(frozen=True)
class PinnedSource:
    """A page of the published standard and its SHA-256 digest.

    Attributes
    ----------
    path : str
        The page's path below ``output/``: below ``chtml/`` for a page of one
        section, such as ``"chtml/part15/chapter_E.html"``, or below
        ``html/`` for a whole part on one page, such as
        ``"html/part03.html"``. A local source directory uses the same
        layout.
    sha256 : str
        The digest of the page as NEMA publishes it.
    """

    path: str
    sha256: str


@dataclasses.dataclass(frozen=True)
class Pin:
    """The edition the tables are generated from, and what is read from it.

    Attributes
    ----------
    edition : str
        The edition, such as ``"2026d"``.
    sources : tuple of PinnedSource
        Its source pages.
    left_out_iods : tuple of LeftOutIOD
        Each IOD of PS3.3 Annex A whose Types are not generated, because a
        table it reaches gives an attribute that the generated data
        dictionary, PS3.6 Table 6-1, does not define: the label of its "IOD
        Modules" table, its name, and that attribute's tag, such as
        ``LeftOutIOD("Table A.34.11-1", "Real-Time Audio Waveform",
        "(0006,0001)")``. The Types of every other IOD in Annex A are
        generated. Labels can change between editions, so generation checks
        each name, and fails if a named IOD can be generated, or if the first
        attribute it gives that the data dictionary lacks is not the one
        named with it.
    shared_functional_groups : tuple of (str, str)
        The name of each IOD whose Functional Group Macros PS3.3 gives in its
        text as those of another IOD's table, and the name of that IOD, such
        as ``("Enhanced MR Color Image", "Enhanced MR Image")``. Every other
        IOD whose modules include Functional Group Macros has a table of them
        titled with its own name.
    corrections : tuple of Correction
        Corrections to errors in the edition's PS3.3 tables. Generation fails
        if one no longer applies.
    structured_content_schemes : tuple of str
        The coding schemes, by designator, whose rows of Table E.3.4-1 are
        generated, such as ``"DCM"``. Generation fails if a generated LOINC
        (``"LN"``) row's code is not one that
        :func:`~pymedphys._dicom.deidentify.loinc_terms.load_loinc_terms`
        names.
    left_out_structured_content_schemes : tuple of str
        The coding schemes whose rows of Table E.3.4-1 are left out, because
        their terms have not been accepted for bundling. Generation fails if
        a row's scheme is in neither tuple, or a scheme in them has no row.
    repeated_snomed_ids : tuple of (str, str)
        The Concept ID and SNOMED ID of each row of PS3.16 Table O-1 that the
        edition publishes twice, the same both times, of which one is
        generated. Generation fails if such a row is not published exactly
        twice, the same both times, or if any other Concept ID or SNOMED ID
        repeats.
    """

    edition: str
    sources: tuple[PinnedSource, ...]
    left_out_iods: tuple[ps3_3.LeftOutIOD, ...]
    shared_functional_groups: tuple[tuple[str, str], ...]
    corrections: tuple[ps3_3.Correction, ...]
    structured_content_schemes: tuple[str, ...]
    left_out_structured_content_schemes: tuple[str, ...]
    repeated_snomed_ids: tuple[tuple[str, str], ...]


# To move to a new edition, update the edition and every digest, regenerate,
# and review the changes to the generated tables.
PIN = Pin(
    edition="2026e",
    sources=(
        PinnedSource(
            "chtml/part15/chapter_E.html",
            "81d76c4a5954168f862945dd025e242fdac6394fd0a5c52f8a3f93a2a35e1813",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.4.html",
            "d115cceeb57f618b4cbb9247ef88f6770a6a305c6c8989b0c89f7d33eae3b943",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.10.html",
            "fbe78a642090a1c68099ce4fb31d1498167a1cc2078875e4951b0cbb24ebfb53",
        ),
        # The other pages of Annex E, which publish only paragraphs.
        PinnedSource(
            "chtml/part15/sect_E.2.html",
            "6e0ebdb98494190ce84b3329aa29aaeca65bd46957f876f390e369e9d520470b",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.html",
            "8e4709d0317409469ea6375e05ab4b2143be2270c31a83b1ecce18a4f8715218",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.2.html",
            "5fb0258310d7c45e48253cae8f0a54c4d52c383d95823b5737a7e337fddac0e8",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.3.html",
            "c6d6f70c6010b8506476c676b931d7bde5b3c8ed904e8861c2ff9b7a82d1120c",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.5.html",
            "a39cf73920304e20b6ea06ae53d9b7e3c6f0549b364e0683a8f4420fdb62cff9",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.6.html",
            "3b606f39d8e949f3b048033d68ef6e236e67e6792999be647bed6cf4676152ec",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.7.html",
            "37718f150d643828becad903e2a2d310284460eb5a20697871af7afb0fe17b38",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.8.html",
            "1d2f6b4ddeef5b562bba137bbe61bf353c6044f6b9b94bc79b1d5323e9178a08",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.9.html",
            "8eb5aee83e04dd98b3f02078c10aa1fb89256364fe43206240cbd25895404d2b",
        ),
        PinnedSource(
            "chtml/part15/sect_E.3.11.html",
            "91cb360446283a7ab5a39a82a0272d9f989fc315e602397572dcd77a16fcc2e0",
        ),
        PinnedSource(
            "chtml/part06/chapter_6.html",
            "2f516938a5c65e5185890ee05fb1949af24c2799c871fc554614bcd99ede1b9b",
        ),
        PinnedSource(
            "chtml/part06/chapter_A.html",
            "1c6607a84cdd486c7bd7576a4e522e0984daae13ea2e2cf6a1d1412f03ee76a3",
        ),
        PinnedSource(
            "chtml/part16/chapter_8.html",
            "379801bd7f320d301de2477e2d248bd03fa189fd3823c26cfb57612a491476af",
        ),
        PinnedSource(
            "chtml/part16/sect_CID_7050.html",
            "866962325b6c93d62db1fa784c196066d81ee949c09df2ccc561f8dd995f9614",
        ),
        PinnedSource(
            "chtml/part16/sect_CID_7005.html",
            "d16f7c8c493621a3b09b3496e7046b9bac5f0e077c1603a99b60329b386d8849",
        ),
        PinnedSource(
            "chtml/part16/chapter_L.html",
            "51d37d009ccde8af9f605b4ee3f9fcf19ca6a59b7887f6c7ecfa35bc3118865b",
        ),
        # Annex O, the SNOMED IDs of the retired SNOMED designators.
        PinnedSource(
            "chtml/part16/chapter_O.html",
            "653dd25dfae0d234d59c112aa98b44c162f676614f4029c4bb16ab39ba864bce",
        ),
        PinnedSource(
            "chtml/part04/sect_B.5.html",
            "a01b69473fba9ca8c7bff16c93ed03ee693d39f7f0fde5288706a659d06cb024",
        ),
        # PS3.3 on one page: its module and macro tables span dozens of chtml
        # pages.
        PinnedSource(
            "html/part03.html",
            "46e420b06932fae3bb0359e08327a42a313b6065a97274c9260a86987ad0fa67",
        ),
    ),
    # The real-time IODs' Current Frame Functional Groups Module gives Current
    # Frame Functional Groups Sequence (0006,0001), which PS3.6 defines in
    # Table 9-1, Registry of DICOM Dynamic RTP Payload Elements, not in Table
    # 6-1.
    left_out_iods=(
        ps3_3.LeftOutIOD(
            "Table A.32.9-1", "Real-Time Video Endoscopic Image", "(0006,0001)"
        ),
        ps3_3.LeftOutIOD(
            "Table A.32.10-1", "Real-Time Video Photographic Image", "(0006,0001)"
        ),
        ps3_3.LeftOutIOD("Table A.34.11-1", "Real-Time Audio Waveform", "(0006,0001)"),
    ),
    # Section A.36.4.4: "Table A.36-2 specifies the use of the Functional
    # Group Macros used in the Multi-frame Functional Groups Module for the
    # Enhanced MR Color Image IOD."
    shared_functional_groups=(("Enhanced MR Color Image", "Enhanced MR Image"),),
    corrections=(
        # A usage code separated from its condition by an en dash, by a
        # hyphen without a space, or by nothing, rather than " - ". The two
        # Plane macros of Table A.75-2 have the same usage.
        ps3_3.Correction("Table A.29.3-1", "C – ", "C - "),
        ps3_3.Correction("Table A.50-1", "C – ", "C - "),
        ps3_3.Correction("Table A.80.2.3-1", "C Required", "C - Required"),
        ps3_3.Correction("Table A.54-2", "M- May", "M - May"),
        ps3_3.Correction("Table A.55-2", "U – May", "U - May"),
        ps3_3.Correction("Table A.75-2", "C – Required", "C - Required", rows=2),
        ps3_3.Correction("Table A.86.1.15-2", "M The units", "M - The units"),
        ps3_3.Correction("Table A.86.1.16-2", "M The units", "M - The units"),
        # The Implant Template Group Module's table is in C.29.3.1, below the
        # section the IOD cites; the Enhanced Contrast/Bolus Module is C.7.6.4b,
        # not the Contrast/Bolus Module's C.7.6.4.
        ps3_3.Correction("Table A.63-1", "C.29.3", "C.29.3.1"),
        ps3_3.Correction("Table A.66.3-1", "C.7.6.4", "C.7.6.4b"),
        # Module tables whose titles differ from "<module> Module Attributes".
        ps3_3.Correction("Table C.8-13", "Multi-Gated", "Multi-gated"),
        ps3_3.Correction("Table C.8-62", "Multi-Gated", "Multi-gated"),
        ps3_3.Correction("Table C.8.19.2-1", "Module Table", "Module Attributes"),
        ps3_3.Correction(
            "Table C.39.1-1", "Relationship Module", "Relationship Module Attributes"
        ),
        # A macro table titled differently from its section, "Frame VOI LUT
        # With LUT Macro", and from the Functional Group Macros tables that
        # list it.
        ps3_3.Correction(
            "Table C.7.6.16-11b", "Frame VOI LUT with LUT", "Frame VOI LUT With LUT"
        ),
        # A name column headed "Attribute name", and an Include row with a
        # space after its ">" characters.
        ps3_3.Correction("Table C.11.5-1", "Attribute name", "Attribute Name"),
        ps3_3.Correction("Table C.11.25-1", ">> Include", ">>Include"),
        # The X-Ray Grid Macro's Include of the X-Ray Grid Description Macro,
        # published at the top level, outside the macro's Functional Group
        # Sequence, X-Ray Grid Sequence (0018,9555), whose Grid (0018,1166) it
        # describes. The X-Ray Filter Macro nests its description in its
        # sequence, and each Functional Group is one sequence (C.7.6.16.1.1).
        ps3_3.Correction(
            "Table C.8.31.7-1", "Include Table C.8-36b", ">Include Table C.8-36b"
        ),
    ),
    # DICOM's own codes; the SNOMED CT codes of the subset DICOM publishes
    # (PS3.16 Section 2.19), which head_and_neck_regions.toml also bundles;
    # and the LOINC codes, each of which loinc_terms.toml names, under the
    # notice in _loinc/LICENSE-LOINC.txt. The NCDR, NCIt, and UMLS codes
    # carry their own terms, which have not been accepted for bundling, so
    # their rows are left out and a content item they name takes its
    # sequence's Basic Profile action.
    structured_content_schemes=("DCM", "LN", "SCT"),
    left_out_structured_content_schemes=("NCDR", "NCIt", "UMLS"),
    # Table O-1 publishes Immunohistochemistry procedure twice.
    repeated_snomed_ids=(("117617002", "P3-44150"),),
)


def _download_verified(
    source: PinnedSource, edition: str, work_dir: pathlib.Path
) -> bytes:
    """Download ``source`` from the first location that matches its digest."""
    attempts: list[str] = []
    for template in _SOURCE_URLS:
        url = template.format(edition=edition, path=source.path)
        destination = work_dir / f"{len(attempts)}.html"
        try:
            download_with_progress(url, destination)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            attempts.append(f"{url}: not found")
            continue
        try:
            return read_verified_source(destination, source.sha256)
        except SourceDigestError as error:
            attempts.append(f"{url}: {error}")
    raise SourceDigestError(
        f"no download of {source.path} matches the pinned digest for {edition}: "
        + "; ".join(attempts)
    )


def _read_sources(pin: Pin, source_dir: pathlib.Path | None) -> dict[str, bytes]:
    if source_dir is not None:
        return {
            source.path: read_verified_source(source_dir / source.path, source.sha256)
            for source in pin.sources
        }
    with tempfile.TemporaryDirectory() as work_dir:
        return {
            source.path: _download_verified(source, pin.edition, pathlib.Path(work_dir))
            for source in pin.sources
        }


# The Coding Scheme Designator of LOINC (PS3.16 Table 8-1).
LOINC = "LN"
_CHAPTER_E = "chtml/part15/chapter_E.html"
_SECTION_E3_4 = "chtml/part15/sect_E.3.4.html"
_SECTION_E3_10 = "chtml/part15/sect_E.3.10.html"
_CHAPTER_6 = "chtml/part06/chapter_6.html"
_CHAPTER_A = "chtml/part06/chapter_A.html"
# The page that publishes each PS3.16 table.
_CODE_TABLE_PAGES = {
    "Table 8-1": "chtml/part16/chapter_8.html",
    "Table 8-2": "chtml/part16/chapter_8.html",
    "Table CID 7050": "chtml/part16/sect_CID_7050.html",
    "Table CID 7005": "chtml/part16/sect_CID_7005.html",
}
_ANNEX_L = "chtml/part16/chapter_L.html"
_ANNEX_O = "chtml/part16/chapter_O.html"
_SECTION_B_5 = "chtml/part04/sect_B.5.html"
_PS3_3 = "html/part03.html"
_PART = re.compile(r"part([0-9]{2})")
_ANNEX_E_PAGE = re.compile(r"chtml/part15/(?:chapter_E|sect_E(?:\.[0-9]+)+)\.html")


@functools.lru_cache(maxsize=8)
def _tables(page: bytes, expand_spans: bool) -> tuple[chtml.HtmlTable, ...]:
    """Return a page's tables, extracting them once for every table they serve."""
    return tuple(chtml.extract_tables(page.decode("utf-8"), expand_spans=expand_spans))


def _select(pages: Mapping[str, bytes], source: str, label: str) -> chtml.HtmlTable:
    return chtml.select_table(_tables(pages[source], False), label)


def _document(
    pin: Pin,
    source: str | tuple[str, ...],
    label: str,
    rows: list[dict[str, object]],
) -> dict[str, object]:
    """Return a table's document, recording only the pages it came from."""
    digests = {pinned.path: pinned.sha256 for pinned in pin.sources}
    sources = (source,) if isinstance(source, str) else source
    # The first page's path names the part, as in "chtml/part06/chapter_6.html"
    # or "html/part03.html".
    match = _PART.search(sources[0])
    if match is None:
        raise ValueError(f"{sources[0]} does not name a part of the standard")
    part = f"PS3.{int(match[1])}"
    return {
        "schema": SCHEMA,
        "table": f"{part} {label}",
        "edition": pin.edition,
        **attribution.fields(part, pin.edition),
        "sources": [{"path": path, "sha256": digests[path]} for path in sources],
        "content_sha256": content_sha256(rows),
        "rows": rows,
    }


def _table_e1_1(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    attributes = annex_e.parse_table_e1_1(
        _select(pages, _CHAPTER_E, annex_e.TABLE_E1_1)
    )
    rows: list[dict[str, object]] = [
        {
            "name": attribute.name,
            "tag": attribute.tag,
            "retired": attribute.retired,
            "in_standard_iod": attribute.in_standard_iod,
            "basic_profile": attribute.basic_profile,
            "options": dict(attribute.options),
        }
        for attribute in attributes
    ]
    return _document(pin, _CHAPTER_E, annex_e.TABLE_E1_1, rows)


def _table_e1_1a(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    codes = annex_e.parse_table_e1_1a(_select(pages, _CHAPTER_E, annex_e.TABLE_E1_1A))
    rows: list[dict[str, object]] = [
        {"code": action.code, "description": action.description} for action in codes
    ]
    return _document(pin, _CHAPTER_E, annex_e.TABLE_E1_1A, rows)


def _table_e3_4_1(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    concepts = annex_e.parse_table_e3_4_1(
        _select(pages, _SECTION_E3_4, annex_e.TABLE_E3_4_1),
        frozenset(pin.structured_content_schemes),
        frozenset(pin.left_out_structured_content_schemes),
    )
    named = load_loinc_terms().terms
    unnamed = sorted(
        concept.code_value
        for concept in concepts
        if concept.scheme_designator == LOINC and concept.code_value not in named
    )
    if unnamed:
        raise chtml.TableFormatError(
            f"{annex_e.TABLE_E3_4_1} has LOINC rows whose codes loinc_terms.toml "
            "does not name: " + ", ".join(unnamed)
        )
    rows: list[dict[str, object]] = [
        {
            "code_meaning": concept.code_meaning,
            "code_value": concept.code_value,
            "scheme_designator": concept.scheme_designator,
            "scheme_version": concept.scheme_version,
            "value_type": concept.value_type,
            "retired": concept.retired,
            "in_standard_template": concept.in_standard_template,
            "basic_profile": concept.basic_profile,
            "options": dict(concept.options),
        }
        for concept in concepts
    ]
    return _document(pin, _SECTION_E3_4, annex_e.TABLE_E3_4_1, rows)


def _table_e3_10_1(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    attributes = annex_e.parse_table_e3_10_1(
        _select(pages, _SECTION_E3_10, annex_e.TABLE_E3_10_1)
    )
    rows: list[dict[str, object]] = [
        {
            "tag": attribute.tag,
            "private_creator": attribute.private_creator,
            "vr": attribute.vr,
            "vm": attribute.vm,
            "meaning": attribute.meaning,
        }
        for attribute in attributes
    ]
    return _document(pin, _SECTION_E3_10, annex_e.TABLE_E3_10_1, rows)


def _annex_e_paragraphs(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    """Return the paragraphs of Annex E that contain "shall", from every page."""
    pinned = [
        source.path for source in pin.sources if _ANNEX_E_PAGE.fullmatch(source.path)
    ]
    paragraphs, read = annex_e.parse_annex_e_paragraphs(pages, pinned)
    rows = [dataclasses.asdict(paragraph) for paragraph in paragraphs]
    return _document(pin, read, PARAGRAPHS_TABLE.removeprefix("PS3.15 "), rows)


def _data_dictionary(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    attributes = ps3_6.parse_table_6_1(_select(pages, _CHAPTER_6, ps3_6.TABLE_6_1))
    rows: list[dict[str, object]] = [
        {
            "tag": attribute.tag,
            "name": attribute.name,
            "keyword": attribute.keyword,
            "vr": attribute.vr,
            "vm": attribute.vm,
            "status": attribute.status,
        }
        for attribute in attributes
    ]
    return _document(pin, _CHAPTER_6, ps3_6.TABLE_6_1, rows)


def _storage_sop_classes(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    sop_classes = ps3_4.parse_table_b_5_1(
        _select(pages, _SECTION_B_5, ps3_4.TABLE_B_5_1)
    )
    rows = [dataclasses.asdict(sop_class) for sop_class in sop_classes]
    return _document(pin, _SECTION_B_5, ps3_4.TABLE_B_5_1, rows)


def _ps3_3(
    pin: Pin, pages: Mapping[str, bytes]
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Return the IOD modules tables and the attribute tables they reach."""
    dictionary = {
        attribute.tag: attribute.vr
        for attribute in ps3_6.parse_table_6_1(
            _select(pages, _CHAPTER_6, ps3_6.TABLE_6_1)
        )
    }
    tables = ps3_3.correct(_tables(pages[_PS3_3], True), pin.corrections)
    return ps3_3.collect(
        tables, dictionary, pin.left_out_iods, pin.shared_functional_groups
    )


def _iod_modules(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    return _document(
        pin, _PS3_3, IOD_MODULES_TABLE.removeprefix("PS3.3 "), _ps3_3(pin, pages)[0]
    )


def _module_attributes(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    return _document(
        pin,
        _PS3_3,
        MODULE_ATTRIBUTES_TABLE.removeprefix("PS3.3 "),
        _ps3_3(pin, pages)[1],
    )


def _defined_terms(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    """Return the Enumerated Values and Defined Terms of the CS attributes."""
    dictionary = {
        attribute.tag: attribute.vr
        for attribute in ps3_6.parse_table_6_1(
            _select(pages, _CHAPTER_6, ps3_6.TABLE_6_1)
        )
    }
    rows = ps3_3_terms.parse_terms(pages[_PS3_3].decode("utf-8"), dictionary)
    return _document(pin, _PS3_3, ps3_3_terms.TERMS_LABEL, list(rows))


def _body_part_terms(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    """Return the Defined Terms of Body Part Examined, which PS3.16 lists."""
    tables = {
        label: _select(pages, _ANNEX_L, label) for label in ps3_16.BODY_PART_TABLES
    }
    rows = ps3_16.parse_body_part_terms(tables)
    return _document(pin, _ANNEX_L, ps3_16.BODY_PART_LABEL, list(rows))


def _anatomic_regions(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    """Return the anatomic region code of each Body Part Examined term."""
    tables = {
        label: _select(pages, _ANNEX_L, label) for label in ps3_16.BODY_PART_TABLES
    }
    rows = ps3_16.parse_anatomic_regions(tables)
    return _document(pin, _ANNEX_L, ps3_16.ANATOMIC_REGION_LABEL, list(rows))


def _snomed_ids(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
    """Return Table O-1's Concept IDs and SNOMED IDs, without their names."""
    rows = ps3_16.parse_table_o_1(
        _select(pages, _ANNEX_O, ps3_16.SNOMED_ID_LABEL), pin.repeated_snomed_ids
    )
    return _document(
        pin,
        _ANNEX_O,
        ps3_16.SNOMED_ID_LABEL,
        [dataclasses.asdict(row) for row in rows],
    )


def _registry_table(
    source: str, label: str, parse: Callable[[str, chtml.HtmlTable], tuple]
) -> Callable[[Pin, Mapping[str, bytes]], dict[str, object]]:
    """Return the function that builds the document for a registry table."""

    def build(pin: Pin, pages: Mapping[str, bytes]) -> dict[str, object]:
        rows = parse(label, _select(pages, source, label))
        return _document(pin, source, label, [dataclasses.asdict(row) for row in rows])

    return build


# Each generated file and the function that builds its document.
_OUTPUTS: dict[str, Callable[[Pin, Mapping[str, bytes]], dict[str, object]]] = {
    "e1_1.json": _table_e1_1,
    "e1_1a.json": _table_e1_1a,
    STRUCTURED_CONTENT_FILE: _table_e3_4_1,
    "e3_10_1.json": _table_e3_10_1,
    PARAGRAPHS_FILE: _annex_e_paragraphs,
    "data_dictionary.json": _data_dictionary,
    "iod_modules.json": _iod_modules,
    "module_attributes.json": _module_attributes,
    DEFINED_TERMS_TABLE.file: _defined_terms,
    BODY_PART_TERMS_TABLE.file: _body_part_terms,
    ANATOMIC_REGIONS_TABLE.file: _anatomic_regions,
    SNOMED_ID_TABLE.file: _snomed_ids,
    STORAGE_SOP_CLASS_TABLE.file: _storage_sop_classes,
    **{
        spec.file: _registry_table(_CHAPTER_A, label, ps3_6.parse_uid_table)
        for label, spec in UID_TABLES.items()
    },
    **{
        spec.file: _registry_table(
            _CODE_TABLE_PAGES[label], label, ps3_16.parse_code_table
        )
        for label, spec in CODE_TABLES.items()
    },
}


def _render(document: Mapping[str, object]) -> str:
    return json.dumps(document, indent=1, ensure_ascii=False) + "\n"


def _paragraph(text: str) -> str:
    return textwrap.fill(text, width=79, break_on_hyphens=False)


def _notice(edition: str, documents: Mapping[str, Mapping[str, object]]) -> str:
    """Return the notice file of the tables, naming each one's attribution."""
    parts = sorted(
        {str(document["table"]).split(" ", 1)[0] for document in documents.values()},
        key=lambda part: int(part.removeprefix("PS3.")),
    )
    lines = [
        "DICOM Standard",
        "",
        _paragraph(
            "The JSON files in this directory hold tables generated from the "
            f"DICOM Standard, edition {edition}: "
            + "; ".join(attribution.acknowledgement(part, edition) for part in parts)
            + ". The National Electrical Manufacturers Association (NEMA) "
            f"publishes the DICOM Standard at {attribution.LINK}. The tables "
            "are generated by pymedphys dev deid-tables, never edited by hand, "
            "and regenerated for each new edition of the DICOM Standard."
        ),
        "",
        _paragraph(attribution.DISCLAIMER),
        "",
        _paragraph(attribution.NOTICE),
        "",
        "Each file, the table it holds, and its attribution:",
    ]
    for name in sorted(documents):
        document = documents[name]
        lines += [
            "",
            name,
            f"  {document['table']}",
            f"  {document['acknowledgement']}, {document['link']}",
        ]
    return "\n".join(lines) + "\n"


def _write_atomically(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".part"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        pathlib.Path(temporary).unlink(missing_ok=True)
        raise


def generate(
    pin: Pin,
    output_dir: pathlib.Path,
    source_dir: pathlib.Path | None = None,
    check: bool = False,
) -> int:
    """Generate the rule tables, or check that the written ones are current.

    Parameters
    ----------
    pin : Pin
        The edition and the digests of its source pages.
    output_dir : pathlib.Path
        Where the generated tables are written or checked.
    source_dir : pathlib.Path, optional
        A directory holding the source pages at their paths below
        ``output/``. If omitted, the pages are downloaded from NEMA.
    check : bool, optional
        Compare the generated tables, and their notice file,
        :data:`~pymedphys._dicom.deidentify.attribution.NOTICE_FILE`, with
        those in ``output_dir`` instead of writing them.

    Returns
    -------
    int
        0 on success; 1 if ``check`` found a table missing or different, in
        which case the differences are listed on standard error.

    Raises
    ------
    SourceDigestError
        If a source page does not match its pinned digest. Nothing is written.
    TableFormatError
        If a table does not have the expected structure or values. Nothing is
        written.
    """
    pages = _read_sources(pin, source_dir)
    documents = {name: build(pin, pages) for name, build in _OUTPUTS.items()}
    rendered = {name: _render(document) for name, document in documents.items()}
    rendered[attribution.NOTICE_FILE] = _notice(pin.edition, documents)

    if check:
        problems = []
        for name, text in rendered.items():
            path = output_dir / name
            if not path.exists():
                problems.append(f"{name} is missing")
            elif path.read_text(encoding="utf-8") != text:
                problems.append(
                    f"{name} differs from the tables generated from {pin.edition}"
                )
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1 if problems else 0

    for name, text in rendered.items():
        _write_atomically(output_dir / name, text)
    return 0


def deid_tables_cli(args) -> None:
    """Run ``pymedphys dev deid-tables``."""
    status = generate(
        PIN,
        pathlib.Path(args.output_dir),
        source_dir=pathlib.Path(args.source_dir) if args.source_dir else None,
        check=args.check,
    )
    if status:
        raise SystemExit(status)
