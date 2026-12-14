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

"""Validate and compose DICOM PLAN doses without resampling."""

import copy
import warnings
from typing import Sequence

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from .compat import format_decimal_string
from .coords import _COORDINATE_ACCEPTANCE_TOLERANCE_MM, dose_grid_alignment
from .dose_io import (
    _check_dose_encoding,
    _code,
    _coding_schemes,
    _code_identity,
    _code_sequence,
    _dose_metadata,
    _local_scheme,
    _used_schemes,
    dose_from_dataset,
)
from .header import patient_ids_in_datasets_are_equal
from .utilities.derived import identify_derived_instance
from .utilities.qualification import set_summed_image_qualification


def _plan_references(datasets):
    """Identify every source plan, or none for legacy in-memory arithmetic."""
    if all("ReferencedRTPlanSequence" not in ds for ds in datasets):
        return []

    references = []
    seen = set()
    for ds in datasets:
        items = ds.get("ReferencedRTPlanSequence")
        if not items or len(items) != 1:
            raise ValueError(
                "Each PLAN dose must have one item in ReferencedRTPlanSequence."
            )
        source = items[0]
        uid = source.get("ReferencedSOPInstanceUID")
        sop_class = source.get("ReferencedSOPClassUID")
        if (
            not isinstance(uid, pydicom.uid.UID)
            or not uid.is_valid
            or sop_class
            not in (
                pydicom.uid.RTPlanStorage,
                pydicom.uid.RTIonPlanStorage,
            )
        ):
            raise ValueError("Each PLAN dose must identify an RT Plan or RT Ion Plan.")
        if uid in seen:
            raise ValueError("The PLAN doses must refer to distinct plans.")
        seen.add(uid)
        # The optional plan overviews and their indices belong together.
        # Rebuild only the required references (PS3.3 C.8.8.3).
        reference = pydicom.Dataset()
        reference.ReferencedSOPClassUID = sop_class
        reference.ReferencedSOPInstanceUID = uid
        references.append(reference)

    return references


def _dose_medium(ds):
    # Older pydicom dictionaries lack (3004,0084). Implicit VR stores
    # this CS as raw bytes, possibly with one trailing space.
    element = ds.get_item(0x30040084)
    if element is None:
        return None
    if element.VR != "CS" and not (
        element.VR in (None, "UN") and ds.original_encoding == (True, True)
    ):
        raise ValueError("Invalid dose calculation medium.")
    medium = element.value
    if isinstance(medium, bytes):
        try:
            medium = medium.decode("ascii").strip()
        except UnicodeDecodeError:
            raise ValueError("Invalid dose calculation medium.") from None
    if medium not in ("DOSE_TO_WATER", "DOSE_TO_MEDIUM"):
        raise ValueError("Unknown dose calculation medium.")
    return medium


def _calculation_models(ds, encodings):
    """Decode PS3.3 C.36.2.5 before comparing models or removing signatures."""
    models = _code_sequence(ds, 0x30040080, encodings)
    if models is None or ds.original_encoding != (True, True):
        return models

    # Older dictionaries also lack the nested algorithm and parameter
    # sequences, model name, and commissioning status. Never alter an input
    # when exposing these elements for comparison with an explicit VR model.
    models = copy.deepcopy(models)
    for model in models:
        for tag in (0x30040081, 0x30040083):
            items = _code_sequence(model, tag, encodings)
            if items is not None:
                model.add_new(tag, "SQ", items)
        for tag, vr in ((0x3004007F, "LO"), (0x30040082, "CS")):
            element = model.get_item(tag)
            if element is None or element.VR not in (None, "UN"):
                continue
            raw = element.value
            if isinstance(raw, bytes):
                text = (
                    pydicom.values.convert_text(raw, encodings, vr)
                    if vr == "LO"
                    else pydicom.values.convert_string(raw, True)
                )
                model.add_new(tag, vr, text)
    return models


def _nested_codes(items):
    for item in items or ():
        if "CodingSchemeDesignator" in item:
            yield _code(item)
        for element in item:
            if element.VR == "SQ":
                yield from _nested_codes(element.value)


def _calculation_context(ds):
    """Require matching declarations before retaining any of them on a sum."""
    info = _dose_metadata(ds)
    encodings = pydicom.charset.convert_encodings(ds.get("SpecificCharacterSet"))
    models = _calculation_models(ds, encodings)
    interpretation = _code_sequence(ds, 0x30040023, encodings)
    codes = (*_nested_codes(models), *_nested_codes(interpretation))
    return {
        "coding scheme": info.schemes | _used_schemes(ds, codes),
        "dose calculation medium": _dose_medium(ds),
        "dose calculation model": models,
        "radiobiological interpretation": interpretation,
        "tissue heterogeneity correction": ds.get("TissueHeterogeneityCorrection"),
        "spatial transform": ds.get("SpatialTransformOfDose"),
        "spatial registration": ds.get("ReferencedSpatialRegistrationSequence"),
        "relative units": _code_identity(info.units_code)
        if info.units == "RELATIVE"
        else None,
        "interpreted type": _code_identity(info.type_code),
        "modifiers": {_code_identity(code) for code in info.modifiers},
        "intent": _code_identity(info.intent),
    }


def _validate_doses(datasets):
    if not datasets:
        raise ValueError("Supply at least one PLAN dose.")

    for ds in datasets:
        # The coordinate check also decodes pixels to verify the stored shape.
        _check_dose_encoding(ds)
        if (
            ds.get("Modality") != "RTDOSE"
            or ds.get("SOPClassUID", pydicom.uid.RTDoseStorage)
            != pydicom.uid.RTDoseStorage
        ):
            raise ValueError("Supply only DICOM RT Dose datasets.")
        if ds.get("DoseSummationType") != "PLAN":
            raise ValueError("Only PLAN doses are supported.")
        if ds.get("DoseUnits") not in ("GY", "RELATIVE"):
            raise ValueError("Summation requires GY or RELATIVE dose units.")
        if ds.get("DoseType") not in ("PHYSICAL", "EFFECTIVE"):
            raise ValueError("Only PHYSICAL and EFFECTIVE DoseTypes are supported.")
        scaling = ds.get("DoseGridScaling")
        if scaling is None or not np.isfinite(float(scaling)) or float(scaling) <= 0:
            raise ValueError("Each DoseGridScaling must be positive and finite.")

    if not all(
        ds.get("PatientID") for ds in datasets
    ) or not patient_ids_in_datasets_are_equal(datasets):
        raise ValueError("Patient ID must match for all datasets.")
    first = datasets[0]
    for key in ("IssuerOfPatientID", "FrameOfReferenceUID"):
        if any(ds.get(key) != first.get(key) for ds in datasets):
            raise ValueError(f"{key} must match for all datasets.")
    if any(ds.DoseUnits != first.DoseUnits for ds in datasets):
        raise ValueError("All doses must have the same units.")

    plans = _plan_references(datasets)
    if any(ds.DoseType != first.DoseType for ds in datasets):
        raise ValueError("Summation requires matching DoseTypes.")

    # Distinct plans cannot make two copies of the same RT Dose instance
    # independent sources. Datasets for arithmetic may lack instance UIDs.
    identifiers = [
        ds.get("SOPInstanceUID") for ds in datasets if "SOPInstanceUID" in ds
    ]
    if identifiers and (
        len(identifiers) != len(datasets)
        or any(
            not isinstance(uid, pydicom.uid.UID) or not uid.is_valid
            for uid in identifiers
        )
    ):
        raise ValueError("Each identified source dose requires a valid SOPInstanceUID.")
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("The source RT Dose instances must be distinct.")
    expected = _calculation_context(first)
    for ds in datasets[1:]:
        for key, value in _calculation_context(ds).items():
            if expected[key] != value:
                raise ValueError(f"All doses must have matching {key} declarations.")

    accepted, diagnostic = dose_grid_alignment(datasets)
    if not accepted:
        raise ValueError(
            "All dose grids must have coincident coordinates. Corresponding voxel "
            f"centres must agree within {_COORDINATE_ACCEPTANCE_TOLERANCE_MM} mm."
        )
    return plans, diagnostic


def _dcm_code(value, meaning):
    code = pydicom.Dataset()
    code.CodingSchemeDesignator = "DCM"
    code.CodeValue = value
    code.CodeMeaning = meaning
    return code


def _decode_implicit_dose_metadata(ds):
    """Expose retained dose sequences before removing nested signatures.

    Older readers leave newer implicit VR attributes as raw bytes. Decode
    the same attributes checked in the source calculation context, on the
    derived copy only. Include the interpreted type modifiers and the
    model's algorithm and parameter sequences (PS3.3 C.8.8.3 and C.36.2.5).
    """
    if ds.original_encoding != (True, True):
        return
    encodings = pydicom.charset.convert_encodings(ds.get("SpecificCharacterSet"))
    for tag in (0x30040020, 0x30040021, 0x30040023, 0x30040024):
        items = _code_sequence(ds, tag, encodings)
        if items is None:
            continue
        ds.add_new(tag, "SQ", items)
        if tag == 0x30040021:
            for item in items:
                modifiers = _code_sequence(item, 0x30040022, encodings)
                if modifiers is not None:
                    item.add_new(0x30040022, "SQ", modifiers)
    models = _calculation_models(ds, encodings)
    if models is not None:
        ds.add_new(0x30040080, "SQ", models)
    medium = _dose_medium(ds)
    if medium is not None:
        ds.add_new(0x30040084, "CS", medium)


def _import_code_definitions(result, codes, dictionaries):
    # A designator has a single meaning throughout the instance. Never
    # bind an existing local code to a newly imported dictionary.
    retained = _coding_schemes(result)
    for code, source in codes:
        name = code.scheme
        identity = _local_scheme(source, code)
        if any(
            name in other and _local_scheme(other, code) != identity
            for other in dictionaries
        ):
            raise ValueError("Conflicting coding scheme for sensitive content.")
        if identity is None or name in retained:
            continue
        if any(e.tag == 0x00080102 and e.value == name for e in result.iterall()):
            raise ValueError("Cannot redefine an existing local coding scheme.")
        retained[name] = source[name]
    if retained:
        result.CodingSchemeIdentificationSequence = [
            copy.deepcopy(entry) for _, entry in retained.values()
        ]


def _combine_sensitivity(result, datasets):
    # PS3.3 C.12.1.1.11. A negative assessment of one source cannot
    # qualify a new instance. Keep positive categories and their mappings.
    tag = 0x0008001D
    if not any(tag in ds for ds in datasets):
        return
    encodings = pydicom.charset.convert_encodings(result.get("SpecificCharacterSet"))
    if any(
        pydicom.charset.convert_encodings(ds.get("SpecificCharacterSet")) != encodings
        for ds in datasets
    ):
        raise ValueError("Use a common character set for sensitive content codes.")

    dictionaries = [_coding_schemes(ds) for ds in datasets]
    imported = []
    items = []
    identifying = False
    for ds, definitions in zip(datasets, dictionaries, strict=True):
        for item in _code_sequence(ds, tag, encodings) or ():
            # PS3.3 Table 8.8-1 permits equivalent codes inside the item.
            codes = [_code(item), *map(_code, item.get("EquivalentCodeSequence", ()))]
            dcm = {c.value for c in codes if c.scheme == "DCM"}
            if "131390" in dcm:
                if len(dcm) > 1:
                    raise ValueError("Conflicting sensitive content assessments.")
                continue
            identifying |= "131393" in dcm
            imported.extend((code, definitions) for code in codes)
            if item not in items:
                items.append(copy.deepcopy(item))
    _import_code_definitions(result, imported, dictionaries)
    if result.get("RecognizableVisualFeatures") == "YES" and not identifying:
        items.append(_dcm_code("131393", "Identifying Content"))
    if items:
        result.add_new(tag, "SQ", items)
    elif tag in result:
        del result[tag]


def _derived_dose(datasets, plans):
    """Keep patient geometry, replace source-only identity and derived data."""
    result = copy.deepcopy(datasets[0])
    result.SOPClassUID = pydicom.uid.RTDoseStorage
    result.DoseSummationType = "PLAN" if len(datasets) == 1 else "MULTI_PLAN"
    result.DoseComment = "Summed Dose"
    set_summed_image_qualification(result, datasets)

    # The new distribution has its own source references. Histograms,
    # isodose levels, point doses, and normalisations require recalculation.
    for key in (
        "ContentDate",
        "ContentTime",
        "ImageComments",
        "FrameExtractionSequence",
        "BurnedInAnnotation",
        "LossyImageCompressionMethod",
        "LossyImageCompressionRatio",
        # Omit optional source Image Type (PS3.3 C.7.6.1.1.2). The
        # composition is described by the new derivation and source codes.
        "ImageType",
        # Both Type 1 attributes of the optional RT DVH module (C.8.8.4).
        "ReferencedStructureSetSequence",
        "DVHSequence",
        "DVHNormalizationPoint",
        "DVHNormalizationDoseValue",
        "NormalizationPoint",
        "RTDoseROISequence",
        "ROIContourSequence",
        "PlanOverviewSequence",
        "EntityLongLabel",
        "SmallestImagePixelValue",
        "LargestImagePixelValue",
        # The sum has new stored counts and its own Dose Grid Scaling.
        "RealWorldValueMappingSequence",
    ):
        if key in result:
            delattr(result, key)
    if 0x30040016 in result:
        del result[0x30040016]  # Recommended Isodose Level Sequence
    if plans:
        result.ReferencedRTPlanSequence = plans
    _decode_implicit_dose_metadata(result)
    _combine_sensitivity(result, datasets)
    identify_derived_instance(result, "PyMedPhys summed dose", sources=datasets)

    # PS3.16 CIDs 7220 and 7221. Never attribute a sum to just its first dose.
    result.DerivationCodeSequence = [_dcm_code("121370", "Composed from prior doses")]
    if all(ds.get("SOPInstanceUID") for ds in datasets):
        sources = []
        for ds in datasets:
            source = pydicom.Dataset()
            source.ReferencedSOPClassUID = pydicom.uid.RTDoseStorage
            source.ReferencedSOPInstanceUID = ds.SOPInstanceUID
            source.PurposeOfReferenceCodeSequence = [
                _dcm_code("121372", "Source dose for composing current dose")
            ]
            sources.append(source)
        result.ReferencedInstanceSequence = sources
    return result


def _write_pixels(result, values):
    """Quantise against the exact DS that will be written (PS3.5 6.2)."""
    if not np.isfinite(values).all():
        raise ValueError("The summed dose must be finite.")
    if np.min(values) < 0:
        raise ValueError("Unsigned pixel data cannot store a negative summed dose.")
    peak = float(np.max(values))
    # Preserve the established 2**31 target with room for DS rounding.
    # Zero has an exact representation with any positive scale.
    scale = peak / 2**31 if peak else 1.0
    if scale == 0:
        raise ValueError("The summed dose is too small to encode with DoseGridScaling.")
    result.DoseGridScaling = format_decimal_string(scale)
    pixels = np.rint(values / float(result.DoseGridScaling)).astype("<u4")

    result.BitsAllocated = 32
    result.BitsStored = 32
    result.HighBit = 31
    result.PixelRepresentation = 0
    # PS3.5 8.2. The new native pixels replace any encapsulated stream.
    if result.file_meta.TransferSyntaxUID.is_encapsulated:
        result.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    for tag in (0x7FE00001, 0x7FE00002, 0x7FE00003):
        if tag in result:
            del result[tag]
    result.PixelData = pixels.tobytes()
    result["PixelData"].VR = "OW"
    result["PixelData"].is_undefined_length = False


def sum_doses_in_datasets(
    datasets: Sequence["pydicom.dataset.Dataset"],
) -> "pydicom.dataset.Dataset":
    """Sum PLAN doses at corresponding voxel centres without resampling.

    Parameters
    ----------
    datasets : sequence of pydicom.dataset.Dataset
        PLAN doses for one patient in a common frame. Each dose must reference
        a distinct plan. Check registration, fractionation, relative scales,
        and biological additivity independently before summation.

        For legacy arithmetic, frame, dose instance, or plan identifiers
        may be omitted throughout. Such incomplete results are unsuitable for export.
        PHYSICAL and EFFECTIVE doses cannot be combined, even for
        in-memory calculations.

    Returns
    -------
    pydicom.dataset.Dataset
        A new instance and series identifying PyMedPhys as the creator, with
        unsigned 32-bit native pixels. One input retains
        PLAN. Multiple inputs produce MULTI_PLAN in the source plan order.
        Encapsulated input becomes Explicit VR Little Endian. The new dose
        omits source signatures, Image Type, the Common Instance Reference
        module, and the RT DVH module, including its structure reference.
        Read the new counts with Dose Grid Scaling. The source Real World
        Value Mapping Sequence is omitted. Recalculate histograms for this dose.

        Any synthetic contribution sets Synthetic Data to YES. NO requires
        unanimous declarations. RESEARCH or SERVICE restrictions carry over
        to the sum. Source PRODUCT status cannot qualify the new operation.
        The sum retains warnings about lossy compression and recognisable
        features without asserting that the new pixels are free of them.

    Raises
    ------
    ValueError
        If doses have incompatible quantities, calculation metadata or
        coordinates, use Big Endian, or yield a negative or non-finite sum.
        Also for invalid content labels, mixed RESEARCH and SERVICE doses,
        burned-in annotation, or disagreement about declared phantom content.
    """
    result, diagnostic = sum_with_alignment(datasets)
    if diagnostic:
        warnings.warn(diagnostic, UserWarning, stacklevel=2)
    return result


def sum_with_alignment(datasets):
    """Calculate the dose and return only the associated alignment diagnostic."""
    plans, diagnostic = _validate_doses(datasets)
    try:
        with np.errstate(over="raise", invalid="raise"):
            values = dose_from_dataset(datasets[0], as_float=True)
            for ds in datasets[1:]:
                values += dose_from_dataset(ds, as_float=True)
    except FloatingPointError:
        raise ValueError("The summed dose must be finite.") from None
    result = _derived_dose(datasets, plans)
    _write_pixels(result, values)
    return result, diagnostic
