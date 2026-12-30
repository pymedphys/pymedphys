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


"""Content declarations for derived RT instances."""

from __future__ import annotations

from collections.abc import Sequence

from pymedphys._imports import pydicom


def _source_terms(
    sources: Sequence[pydicom.Dataset], keyword: str, allowed: set[str]
) -> set[str | None]:
    """Collect single CS values, including absent or empty Type 3 declarations."""
    terms: set[str | None] = set()
    for source in sources:
        if keyword not in source:
            terms.add(None)
            continue
        element = source[keyword]
        value = element.value
        if element.VR != "CS" or (value is not None and not isinstance(value, str)):
            raise ValueError(f"Expected one code string for {keyword}.")
        term = value.strip(" ") if value is not None else ""
        if term and term not in allowed:
            raise ValueError(f"Unknown {keyword} declaration.")
        terms.add(term or None)
    return terms


def set_derived_qualification(
    dataset: pydicom.Dataset, sources: Sequence[pydicom.Dataset] | None
) -> None:
    """Apply PS3.3 Table C.12-1 and C.8.13.2.1.1 to a sum or a rebuilt plan."""
    contributors = [dataset] if sources is None else sources
    synthetic = _source_terms(contributors, "SyntheticData", {"YES", "NO"})
    qualifications = _source_terms(
        contributors, "ContentQualification", {"PRODUCT", "RESEARCH", "SERVICE"}
    )
    restricted = qualifications & {"RESEARCH", "SERVICE"}
    if len(restricted) > 1:
        raise ValueError("Cannot combine RESEARCH and SERVICE ContentQualification.")

    # Source approval cannot qualify the deriving software. Both attributes
    # are optional. A Delivery carries no independent synthetic status.
    if restricted:
        dataset.ContentQualification = restricted.pop()
    elif "ContentQualification" in dataset:
        del dataset.ContentQualification

    if "YES" in synthetic:
        dataset.SyntheticData = "YES"
    elif sources is not None and synthetic == {"NO"}:
        dataset.SyntheticData = "NO"
    elif "SyntheticData" in dataset:
        del dataset.SyntheticData


def set_summed_image_qualification(
    dataset: pydicom.Dataset, sources: Sequence[pydicom.Dataset]
) -> None:
    """Check image content and preserve warnings from every source (PS3.3 C.7.6.1)."""
    # Burned-in annotations can occupy pixels that would contribute to dose.
    if "YES" in _source_terms(sources, "BurnedInAnnotation", {"YES", "NO"}):
        raise ValueError("Cannot sum dose pixels with BurnedInAnnotation.")

    # Declared phantom content requires agreement across all inputs.
    control = _source_terms(sources, "QualityControlImage", {"YES", "NO", "BOTH"})
    if len(control) > 1 and control & {"YES", "BOTH"}:
        raise ValueError("Incompatible QualityControlImage declarations.")
    if None in control and "QualityControlImage" in dataset:
        del dataset.QualityControlImage

    # Uncompressed output cannot undo lossy compression of a source. Avoid
    # asserting that the new pixels are free of recognisable features.
    for keyword, warning, negative in (
        ("LossyImageCompression", "01", "00"),
        ("RecognizableVisualFeatures", "YES", "NO"),
    ):
        if warning in _source_terms(sources, keyword, {warning, negative}):
            setattr(dataset, keyword, warning)
        elif keyword in dataset:
            delattr(dataset, keyword)
