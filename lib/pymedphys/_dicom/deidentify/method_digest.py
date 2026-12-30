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

# pylint: disable = too-many-lines
# One module for the digest's canonical form, its inputs, and its components.

"""The de-identification method digest of a policy and the engine that applies it.

Every preset will add the digest to De-identification Method (0012,0063) of
each instance it de-identifies, as exactly 64 lowercase hexadecimal digits, so
that a file can be traced to the de-identification method that produced it:
the policy, and the PyMedPhys implementation and resources that apply it.
:func:`method_digest` gives the SHA-256 of a canonical form
(:func:`canonical_bytes`) of the policy and of everything the engine could
apply, whether or not the policy's options use it:

- PyMedPhys's version;
- the content digest of every generated table in ``_standard/``, which must
  match the digest the table records;
- every supplementary (L2) rule: the UID roles, the temporal roles, the
  supplementary actions, and the action for a text attribute that no rule
  covers;
- every validated user (L3) rule. There are none yet, so the canonical form
  records their absence, and adding them will change every digest;
- the content digest of the entries of the TG-263 vocabulary that descriptor
  cleaning matches ROI Names against, which the vocabulary file also records,
  or the absence of a vocabulary;
- the keyed digest of the reviewed-names list whose decisions descriptor
  cleaning applies to ROI Names, or the absence of a list. The list holds
  source ROI Names, so it contributes the HMAC-SHA-256 of its canonical form
  under the run's key, which
  :meth:`~pymedphys._dicom.deidentify.reviewed_roi_names.ReviewedNames.keyed_digest`
  gives, never the list or an unkeyed digest of it;
- the keyed digest of the reviewed descriptors list whose decisions
  descriptor cleaning applies to free-text descriptors, or the absence of a
  list, in the same way, as
  :meth:`~pymedphys._dicom.deidentify.reviewed_descriptors.ReviewedDescriptors.keyed_digest`
  gives it;
- the SHA-256 of the effective technique vocabulary whose words keep the
  technique descriptors that the list does not cover, which
  :attr:`~pymedphys._dicom.deidentify.technique_descriptors.TechniqueVocabulary.sha256`
  gives, or the absence of one. The bundled vocabulary's files are also
  among the engine's files below, but a run can apply another vocabulary or
  none;
- what decides the regions that the Clean Pixel Data Option blacks out: the
  text finder's class and its own description of its method, as
  :func:`~pymedphys._dicom.deidentify.pixel_cleaning.finder_description`
  gives them, which for the text detector is the SHA-256 of its model, the
  versions of ONNX Runtime, NumPy, and SciPy that run it, its detection
  parameters, and its renderings, or the absence of a finder;
- the keyed digest of the reviewed region rules whose regions the Clean
  Pixel Data Option blacks out beside the finder's, or the absence of
  rules, in the same way as the reviewed-names list, as
  :meth:`~pymedphys._dicom.deidentify.pixel_region_rules.PixelRegionRules.keyed_digest`
  gives it, since the rules hold manufacturers' and model names;
- the keyed digest of the reviewed annotations list whose decisions the
  Clean Graphics Option applies to Presentation States' graphic annotations,
  or the absence of a list, in the same way, as
  :meth:`~pymedphys._dicom.deidentify.reviewed_annotations.ReviewedAnnotations.keyed_digest`
  gives it (D-062);
- under the Retain Safe Private Option, the list whose rules settle private
  attributes: the reviewed rules or TCIA's Private Tag Dictionary (D-035),
  or the absence of a list without the Option. Both lists are also among the
  engine's files below, but a run applies only one;
- the parameters of generated values: the derivation version and domains of
  keyed values, the root and namespace of replacement UIDs, the prefix, family
  name, and code length of patient pseudonyms, the prefix and length of the
  tokens that replace AE titles, the range of date offsets and the nominal UTC
  offset, and the constants of dummy values;
- the engine's source and rule files: every ``.py``, ``.toml``, ``.json``,
  ``.csv``, ``.txt``, ``.html``, ``.css``, and ``.js`` file of this package,
  at any depth. These are its modules; its rule files, and the requirements
  register beside them; its generated tables; TCIA's Private Tag Dictionary
  and its notice; and the redaction review app's page (D-059). Each
  is read as bytes, with CRLF line endings normalised to LF, so a Windows
  checkout gives each file the same digest. ``__pycache__`` and names that
  start with ``.`` within the package, such as the caches that tools write,
  are left out. The digest is refused if none of these files can be found,
  or if they do not include this module's own source. Development builds
  and editable installs share a version across commits, so these files
  identify their code where the version cannot. They and the generated
  tables are read once per process, when the first digest is computed, and
  stand for the engine as read then, not as imported. An edit after the
  first digest is not seen until the process restarts, so every instance of
  a run carries the same digest; an edit between importing the engine and
  the first digest can give the old code the new files' digest. Editing or
  reloading the engine's modules in a running process, for example with
  ``importlib.reload`` or Jupyter's autoreload, is not supported, and the
  digest is then not guaranteed to match the code that runs. The engine is
  to compute the digest before it processes anything, so that the digest
  stands for the code that runs;
- the source files of PyMedPhys's modules outside this package that its
  modules import, directly or through one another, such as
  ``pymedphys._geometry``, which clips contours, and
  ``pymedphys._nomenclature.roi_list``, which matches ROI names. They are
  listed by their paths within PyMedPhys in :data:`OUTSIDE_MODULES`, a
  package's directory standing for each of its files of a covered type at
  any depth. A test scans the imports, and fails if the engine imports a
  module that the list leaves out, or the list names one that it does not
  import. Each is read as the engine's files are, once per process, and named
  ``pymedphys/`` and its path within PyMedPhys, such as
  ``pymedphys/_geometry/polygons.py``. The digest is refused if one cannot
  be found. A package's ``__init__.py`` that runs only because one of its
  modules is imported is left out, as is ``pymedphys/__init__.py``, which
  imports PyMedPhys's public API, none of which the engine calls.

The digest therefore also changes when something the policy does not use
changes, which is harmless; it never stays the same when one of these inputs
changes, with the files and tables as read at the first digest in the
process.

The runtime environment is not an input, apart from the text finder's
runtime. The Python implementation and version, and the versions of pydicom,
tomlkit, and other libraries, run the method but are not part of it, so the
same inputs give the same digest in every environment. A text finder's
regions are what the method writes, and neither ONNX Runtime nor NumPy and
SciPy promise the same output from one version to the next, so the text
detector's description includes their versions. The engine records the
Python implementation and version and the versions of pydicom and tomlkit
separately, as provenance of each run; other libraries' versions reach the
release report only through the digest of a text finder's description.
Runtime software
can affect execution, so equal digests show that these inputs are equal, not
that two runs executed identically or wrote the same output; reproducing or
auditing a run also needs its recorded runtime environment.

:func:`method_digest_components` gives the digest with the components it is
computed from, which a release report records so that two digests can be
compared component by component: the format, PyMedPhys's version, each
table's content digest, the SHA-256 of the canonical bytes of the
``l2_rules``, ``l3_rules`` (None while there are none), and
``generated_values`` members, the vocabulary's content digest, the
reviewed-names list's keyed digest, the SHA-256 of the canonical bytes of
the ``text_finder`` member (None without a text finder), the region rules'
keyed digest, the reviewed annotations list's keyed digest, the safe
private list, and each source and rule file's
digest.
"""

from __future__ import annotations

import dataclasses
import enum
import functools
import hashlib
import json
import pathlib
import re
import types
import uuid
from collections.abc import Callable, Mapping
from typing import Any, cast

from pymedphys import _version
from pymedphys._nomenclature import tg263

from . import (
    ae_titles,
    dates,
    dummy_values,
    keys,
    pseudonyms,
    standard,
    supplementary_actions,
    temporal_roles,
    uid_roles,
    uids,
)
from .policy import SAFE_PRIVATE, Policy
from .safe_private import SafePrivateList

# The format of the canonical form. A change to the form takes a new label.
FORMAT = "pymedphys-deid-method-digest/8"
# The engine's package, whose source and rule files the digest covers.
PACKAGE_DIR = pathlib.Path(__file__).resolve().parent
COVERED_SUFFIXES = frozenset(
    {".py", ".toml", ".json", ".csv", ".txt", ".html", ".css", ".js"}
)
# PyMedPhys's own package, within which the engine's outside modules lie.
PYMEDPHYS_DIR = PACKAGE_DIR.parents[1]
# PyMedPhys's modules outside the engine's package that its modules import,
# directly or through one another, by their paths within PyMedPhys. A
# directory stands for each of its files of a covered type at any depth. A
# test fails if this leaves out a module the engine imports, or names one it
# does not.
OUTSIDE_MODULES = (
    "_config.py",
    "_data/download.py",
    "_data/retry.py",
    "_data/zenodo.py",
    "_dev/paths.py",
    "_dicom/uid.py",
    "_extras.py",
    "_geometry",
    "_imports",
    "_nomenclature/roi_list.py",
    "_nomenclature/tg263.py",
    "_nomenclature/tg263_published.py",
    "_utilities/filehash",
    "_utilities/filesystem.py",
    "_vendor/apipkg",
    "_version.py",
)
# A keyed digest, as 64 lowercase hexadecimal digits.
_DIGEST = re.compile(r"[0-9a-f]{64}")
# The parameters of generated values, by module, which the digest names as
# "<module>.<name>", such as "dates.MIN_OFFSET_WEEKS".
GENERATED_VALUE_PARAMETERS: tuple[tuple[types.ModuleType, tuple[str, ...]], ...] = (
    (keys, ("DERIVATION_VERSION", "DOMAINS")),
    (uids, ("UID_ROOT", "UID_NAMESPACE")),
    (pseudonyms, ("PATIENT_ID_PREFIX", "FAMILY_NAME", "CODE_BYTES")),
    (ae_titles, ("TOKEN_PREFIX", "TOKEN_CHARACTERS")),
    (dates, ("MIN_OFFSET_WEEKS", "MAX_OFFSET_WEEKS", "NOMINAL_UTC_OFFSET")),
    (dummy_values, ("CONSTANTS",)),
)

# How a scalar parameter of generated values is written: its type's tag, and
# its value as JSON. A boolean, which Python counts as an integer, has none.
_SCALARS: tuple[tuple[type, str, Callable[[Any], str | int]], ...] = (
    (str, "str", str),
    (int, "int", int),
    (float, "float", float.hex),
    (bytes, "bytes", bytes.hex),
    (uuid.UUID, "uuid", str),
)


class MethodDigestError(RuntimeError):
    """The engine's files cannot be found, so the method digest cannot cover them."""


@dataclasses.dataclass(frozen=True)
class MethodDigestInputs:
    """Everything the method digest covers apart from the policy.

    :func:`digest_inputs` gathers them from the engine.

    Attributes
    ----------
    engine_version : str
        PyMedPhys's version, such as ``"0.42.0"``.
    tables : Mapping of str to str
        The content digest of each generated table, by file name, such as
        ``"e1_1.json"``.
    l2_rules : Mapping of str to object
        Each supplementary rule file as loaded, by file name, such as
        ``"uid_roles.toml"``, and the action for a text attribute that no
        rule covers, as ``"supplementary_actions.UNCOVERED_TEXT_ACTION"``.
    vocabulary : str or None
        The content digest of the vocabulary's entries, or None without a
        vocabulary.
    reviewed_roi_names : str or None
        The keyed digest of the reviewed-names list, or None without a list.
    reviewed_descriptors : str or None
        The keyed digest of the reviewed descriptors list, or None without a
        list.
    technique_vocabulary : str or None
        The SHA-256 of the effective technique vocabulary, or None without
        one.
    text_finder : Mapping of str to object, or None
        The text finder's class and description of its method, as
        :func:`~pymedphys._dicom.deidentify.pixel_cleaning.finder_description`
        gives them, or None without a text finder.
    pixel_region_rules : str or None
        The keyed digest of the reviewed region rules, or None without
        rules.
    reviewed_annotations : str or None
        The keyed digest of the reviewed annotations list, or None without
        a list.
    safe_private_list : SafePrivateList
        The list whose rules settle private attributes under the Retain Safe
        Private Option, which the canonical form records only for a policy
        that selects the Option.
    generated_values : Mapping of str to object
        Each parameter of generated values, by module and name, such as
        ``"dates.MIN_OFFSET_WEEKS"``.
    files : Mapping of str to str
        The SHA-256 of each source and rule file, with CRLF line endings read
        as LF, by its path within the package, such as ``"policy.py"`` or
        ``"_standard/e1_1.json"``, and of each source file of an outside
        module, by ``pymedphys/`` and its path within PyMedPhys, such as
        ``"pymedphys/_geometry/polygons.py"``.
    """

    engine_version: str
    # Mappings are not hashable, so they are left out of the hash.
    tables: Mapping[str, str] = dataclasses.field(hash=False)
    l2_rules: Mapping[str, object] = dataclasses.field(hash=False)
    vocabulary: str | None
    reviewed_roi_names: str | None
    reviewed_descriptors: str | None
    technique_vocabulary: str | None
    text_finder: Mapping[str, object] | None = dataclasses.field(hash=False)
    pixel_region_rules: str | None
    reviewed_annotations: str | None
    safe_private_list: SafePrivateList
    generated_values: Mapping[str, object] = dataclasses.field(hash=False)
    files: Mapping[str, str] = dataclasses.field(hash=False)


@dataclasses.dataclass(frozen=True)
class MethodDigestComponents:
    """The method digest with the components it is computed from.

    A release report records these as structured fields, so that two digests
    can be compared component by component to show which input differs.
    :func:`method_digest_components` gives them for a policy, and
    :func:`digest_components` for given inputs. Like the digest, they hold
    no key, source identifier, source value, or patient data: only digests,
    PyMedPhys's version, the format label, and file names and paths within
    the package.

    Attributes
    ----------
    method_digest : str
        The method digest, as 64 lowercase hexadecimal digits.
    method_digest_format : str
        The format of its canonical form, :data:`FORMAT`.
    engine_version : str
        PyMedPhys's version, such as ``"0.42.0"``.
    table_digests : Mapping of str to str
        The content digest of each generated table, by file name, such as
        ``"e1_1.json"``. Read-only.
    l2_rules_digest : str
        The SHA-256 of the canonical bytes of the ``l2_rules`` member of the
        canonical form.
    l3_rules : str or None
        The SHA-256 of the canonical bytes of the ``l3_rules`` member, or
        None while there are no user rules, which is always so for now.
    vocabulary_digest : str or None
        The content digest of the vocabulary's entries, or None without a
        vocabulary.
    reviewed_roi_names : str or None
        The keyed digest of the reviewed-names list, or None without a list.
    reviewed_descriptors : str or None
        The keyed digest of the reviewed descriptors list, or None without a
        list.
    technique_vocabulary_digest : str or None
        The SHA-256 of the effective technique vocabulary, or None without
        one.
    text_finder_digest : str or None
        The SHA-256 of the canonical bytes of the ``text_finder`` member, or
        None without a text finder.
    pixel_region_rules : str or None
        The keyed digest of the reviewed region rules, or None without
        rules.
    reviewed_annotations : str or None
        The keyed digest of the reviewed annotations list, or None without
        a list.
    safe_private_list : str or None
        The list whose rules settle private attributes under the Retain Safe
        Private Option, ``"reviewed"`` or ``"tcia"``, or None without the
        Option.
    generated_values_digest : str
        The SHA-256 of the canonical bytes of the ``generated_values``
        member, in which each parameter is a ``[type, value]`` pair.
    engine_files : Mapping of str to str
        The SHA-256 of each source and rule file, with CRLF line endings read
        as LF, by its path within the package, such as ``"policy.py"`` or
        ``"_standard/e1_1.json"``, and of each source file of an outside
        module, by ``pymedphys/`` and its path within PyMedPhys, such as
        ``"pymedphys/_geometry/polygons.py"``. Read-only.
    """

    method_digest: str
    method_digest_format: str
    engine_version: str
    # Mappings are not hashable, so they are left out of the hash.
    table_digests: Mapping[str, str] = dataclasses.field(hash=False)
    l2_rules_digest: str
    l3_rules: str | None
    vocabulary_digest: str | None
    reviewed_roi_names: str | None
    reviewed_descriptors: str | None
    technique_vocabulary_digest: str | None
    text_finder_digest: str | None
    pixel_region_rules: str | None
    reviewed_annotations: str | None
    safe_private_list: str | None
    generated_values_digest: str
    engine_files: Mapping[str, str] = dataclasses.field(hash=False)


def _encode(value: object) -> bytes:
    """Return ``value`` as canonical JSON, without quoting text it cannot encode."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(
            "an input of the method digest has text that cannot be encoded as UTF-8"
        ) from None


def _key(key: object) -> str:
    if not isinstance(key, str):
        raise TypeError("a mapping in the method digest has a key that is not text")
    return key


def _no_form(value: object) -> TypeError:
    return TypeError(f"a {type(value).__name__} has no canonical form")


def _plain(value: object) -> object:
    """Return ``value`` as JSON values, rejecting a type without a canonical form.

    A dataclass becomes an object of its fields, a mapping an object, a tuple
    or list an array in its order, and an enumeration member its value. Text,
    integers, booleans, and None are kept.
    """
    if isinstance(value, enum.Enum):
        return _plain(value.value)
    if value is None or isinstance(value, (str, int)):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {_key(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    raise _no_form(value)


def _typed(value: object) -> list:
    """Return a parameter of generated values as a ``[type, value]`` pair.

    Parameters have different types, such as ``"0"``, ``0``, and ``0.0`` for
    the dummy values of DS, US, and FL, so each value carries its type.
    """
    if not isinstance(value, bool):
        for kind, tag, text in _SCALARS:
            if isinstance(value, kind):
                return [tag, text(value)]
    if isinstance(value, Mapping):
        return ["map", {_key(key): _typed(item) for key, item in value.items()}]
    if isinstance(value, (tuple, list)):
        return ["list", [_typed(item) for item in value]]
    if isinstance(value, (set, frozenset)):
        return ["set", sorted((_typed(item) for item in value), key=_encode)]
    raise _no_form(value)


def _check_policy(policy: object) -> None:
    if not isinstance(policy, Policy):
        raise TypeError("policy must be a Policy")


def _safe_private_list(policy: Policy, inputs: MethodDigestInputs) -> str | None:
    """Return the safe private list that the canonical form records, or None."""
    if not isinstance(inputs.safe_private_list, SafePrivateList):
        raise TypeError("safe_private_list must be a SafePrivateList")
    if SAFE_PRIVATE in policy.options:
        return inputs.safe_private_list.value
    if inputs.safe_private_list is not SafePrivateList.REVIEWED:
        raise ValueError(
            "a safe private list can be chosen only under the Retain Safe "
            "Private Option"
        )
    return None


def _document(policy: Policy, inputs: MethodDigestInputs) -> dict:
    """Return the canonical form of a policy and its inputs as JSON values."""
    _check_policy(policy)
    generated = {_key(n): _typed(v) for n, v in inputs.generated_values.items()}
    finder = None
    if inputs.text_finder is not None:
        finder = {_key(n): _typed(v) for n, v in inputs.text_finder.items()}
    document = {
        "format": FORMAT,
        "engine_version": inputs.engine_version,
        "policy": policy,
        "tables": inputs.tables,
        "l2_rules": inputs.l2_rules,
        "l3_rules": None,
        "vocabulary": inputs.vocabulary,
        "reviewed_roi_names": inputs.reviewed_roi_names,
        "reviewed_descriptors": inputs.reviewed_descriptors,
        "technique_vocabulary": inputs.technique_vocabulary,
        # Already JSON values, which _plain keeps as they are.
        "text_finder": finder,
        "pixel_region_rules": inputs.pixel_region_rules,
        "reviewed_annotations": inputs.reviewed_annotations,
        "safe_private_list": _safe_private_list(policy, inputs),
        "generated_values": generated,
        "files": inputs.files,
    }
    return cast(dict, _plain(document))


def canonical_bytes(policy: Policy, inputs: MethodDigestInputs) -> bytes:
    """Return the canonical form of a policy and the inputs of its digest.

    The form is one JSON object (RFC 8259), with the members ``format``
    (:data:`FORMAT`), ``engine_version``, ``policy``, ``tables``,
    ``l2_rules``, ``l3_rules``, ``vocabulary``, ``reviewed_roi_names``,
    ``reviewed_descriptors``, ``technique_vocabulary``, ``text_finder``,
    ``pixel_region_rules``, ``reviewed_annotations``, ``safe_private_list``,
    ``generated_values``, and ``files``. ``l3_rules`` is ``null``, since
    there are no user rules yet, and so are ``vocabulary``,
    ``reviewed_roi_names``, ``reviewed_descriptors``,
    ``technique_vocabulary``, ``text_finder``, ``pixel_region_rules``,
    ``reviewed_annotations``, and ``safe_private_list`` without a
    vocabulary, a reviewed-names list, a reviewed descriptors list, a
    technique vocabulary, a text finder, region rules, a reviewed
    annotations list, or the Retain Safe Private Option, under which ``safe_private_list`` is ``"reviewed"`` or
    ``"tcia"``. It
    is encoded so that the same inputs give the same bytes on every platform
    and Python version:

    - as UTF-8, with every character other than ``"``, ``\\``, and the
      control characters U+0000 to U+001F written as itself; those are
      written as ``\\"``, ``\\\\``, ``\\b``, ``\\f``, ``\\n``, ``\\r``,
      ``\\t``, or ``\\u00xx`` in lowercase hexadecimal;
    - with each object's members sorted by key, compared by code point, and
      no whitespace outside text;
    - with integers in decimal, and ``true``, ``false``, and ``null``.

    A dataclass, such as the policy, is an object of its fields; a mapping
    is an object; a tuple or list is an array in its own order; and an
    enumeration member is its value. Each parameter of generated values, and
    each member of the text finder's description, whose types differ, is a
    pair ``[type, value]``: ``["str", text]``,
    ``["int", integer]``, ``["float", float.hex()]``, ``["bytes", lowercase
    hexadecimal]``, ``["uuid", hyphenated lowercase hexadecimal]``, ``["map",
    object of pairs]``, ``["list", array of pairs]``, or ``["set", array of
    pairs sorted by their canonical bytes]``.

    Parameters
    ----------
    policy : Policy
        A validated policy, such as one from
        :func:`~pymedphys._dicom.deidentify.policy.compose_policy`.
    inputs : MethodDigestInputs

    Returns
    -------
    bytes

    Raises
    ------
    TypeError
        If ``policy`` is not a :class:`~pymedphys._dicom.deidentify.policy.Policy`,
        or if an input has a type the form does not define, such as a float
        outside the parameters of generated values and the text finder's
        description, or a mapping key that is not text. The message names
        the type, never the value.
    ValueError
        If an input has text that cannot be encoded as UTF-8, such as a lone
        surrogate. The message does not quote it.
    """
    return _encode(_document(policy, inputs))


def _sha256(value: object) -> str:
    return hashlib.sha256(_encode(value)).hexdigest()


def _read_only(mapping: Mapping[str, str]) -> Mapping[str, str]:
    return types.MappingProxyType(dict(mapping))


def digest_components(
    policy: Policy, inputs: MethodDigestInputs
) -> MethodDigestComponents:
    """Return the method digest of a policy and its inputs, with its components.

    The digest is the SHA-256 of :func:`canonical_bytes`, and each member
    digest is the SHA-256 of that member of the canonical form, encoded in
    the same way.

    Parameters
    ----------
    policy : Policy
        A validated policy, such as one from
        :func:`~pymedphys._dicom.deidentify.policy.compose_policy`.
    inputs : MethodDigestInputs

    Returns
    -------
    MethodDigestComponents

    Raises
    ------
    TypeError, ValueError
        For any reason :func:`canonical_bytes` gives.
    """
    document = _document(policy, inputs)
    l3_rules = document["l3_rules"]
    finder = document["text_finder"]
    return MethodDigestComponents(
        method_digest=_sha256(document),
        method_digest_format=FORMAT,
        engine_version=inputs.engine_version,
        table_digests=_read_only(inputs.tables),
        l2_rules_digest=_sha256(document["l2_rules"]),
        l3_rules=None if l3_rules is None else _sha256(l3_rules),
        vocabulary_digest=inputs.vocabulary,
        reviewed_roi_names=inputs.reviewed_roi_names,
        reviewed_descriptors=inputs.reviewed_descriptors,
        technique_vocabulary_digest=inputs.technique_vocabulary,
        text_finder_digest=None if finder is None else _sha256(finder),
        pixel_region_rules=inputs.pixel_region_rules,
        reviewed_annotations=inputs.reviewed_annotations,
        safe_private_list=document["safe_private_list"],
        generated_values_digest=_sha256(document["generated_values"]),
        engine_files=_read_only(inputs.files),
    )


@functools.lru_cache(maxsize=None)
def _table_digests(directory: pathlib.Path) -> Mapping[str, str]:
    """Return each generated table's content digest, checked against its record.

    Each directory is read once and cached, keyed by its resolved path.
    """
    digests = {}
    for path in sorted(directory.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            digest = standard.content_sha256(document["rows"])
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise standard.StandardTableError(
                f"{path.name} could not be read"
            ) from error
        if digest != document.get("content_sha256"):
            raise standard.StandardTableError(
                f"{path.name} rows do not match their recorded digest; "
                "regenerate the tables with pymedphys dev deid-tables"
            )
        digests[path.name] = digest
    return types.MappingProxyType(digests)


@functools.lru_cache(maxsize=None)
def _file_digests(directory: pathlib.Path) -> Mapping[str, str]:
    """Return the SHA-256 of each source and rule file, with CRLF read as LF.

    Each directory is read once and cached, keyed by its resolved path. A
    directory without this module's own source is refused, since its files
    cannot be the engine's.
    """
    digests = _covered_files(directory)
    if not digests:
        raise MethodDigestError(
            "the method digest found no source or rule files of the engine"
        )
    if "method_digest.py" not in digests:
        raise MethodDigestError(
            "the files that the method digest found do not include "
            "method_digest.py, so they are not the engine's"
        )
    return types.MappingProxyType(digests)


def _covered_files(directory: pathlib.Path) -> dict[str, str]:
    """Return the SHA-256 of each file of a covered type in a directory, at
    any depth, with CRLF read as LF, by its path within it, leaving out
    ``__pycache__`` and names that start with ``.``."""
    digests = {}
    for path in directory.rglob("*"):
        relative = path.relative_to(directory)
        cached = any(p == "__pycache__" or p.startswith(".") for p in relative.parts)
        if path.suffix in COVERED_SUFFIXES and not cached and path.is_file():
            data = path.read_bytes().replace(b"\r\n", b"\n")
            digests[relative.as_posix()] = hashlib.sha256(data).hexdigest()
    return digests


@functools.lru_cache(maxsize=None)
def _outside_digests(
    directory: pathlib.Path, modules: tuple[str, ...]
) -> Mapping[str, str]:
    """Return the SHA-256 of each source file of the engine's outside modules,
    with CRLF read as LF, by ``pymedphys/`` and its path within PyMedPhys.

    ``directory`` is PyMedPhys's own, and ``modules`` the modules' paths
    within it, as :data:`OUTSIDE_MODULES` gives them. Each directory and list
    is read once and cached. A module that cannot be found is refused, since
    the digest could not cover it.
    """
    digests = {}
    for module in modules:
        path = directory / module
        if path.is_dir():
            found = {f"{module}/{name}": d for name, d in _covered_files(path).items()}
        elif path.suffix in COVERED_SUFFIXES and path.is_file():
            data = path.read_bytes().replace(b"\r\n", b"\n")
            found = {module: hashlib.sha256(data).hexdigest()}
        else:
            found = {}
        if not found:
            raise MethodDigestError(
                f"the method digest cannot find PyMedPhys's module {module}"
            )
        digests.update({f"pymedphys/{name}": d for name, d in found.items()})
    return types.MappingProxyType(digests)


def digest_inputs(
    *,
    vocabulary: tg263.Nomenclature | None,
    reviewed_roi_names: str | None,
    reviewed_descriptors: str | None = None,
    technique_vocabulary: str | None = None,
    text_finder: Mapping[str, object] | None = None,
    pixel_region_rules: str | None = None,
    reviewed_annotations: str | None = None,
    safe_private_list: SafePrivateList = SafePrivateList.REVIEWED,
) -> MethodDigestInputs:
    """Gather everything the method digest covers apart from the policy.

    Reads the engine's own files once per process, at the first call: the
    generated tables, the supplementary rule files, the package's source
    and rule files, and the source files of its outside modules.

    Parameters
    ----------
    vocabulary : ~pymedphys._nomenclature.tg263.Nomenclature or None
        The TG-263 vocabulary that descriptor cleaning matches ROI Names
        against, or None without one. It must be given by name, and has no
        default, so that every caller states whether there is one.
    reviewed_roi_names : str or None
        The keyed digest of the reviewed-names list whose decisions
        descriptor cleaning applies to ROI Names, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_roi_names.ReviewedNames.keyed_digest`
        gives it, or None without a list. It must be given by name, and has
        no default, so that every caller states whether there is one.
    reviewed_descriptors : str or None, optional
        The keyed digest of the reviewed descriptors list whose decisions
        descriptor cleaning applies to free-text descriptors, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_descriptors.ReviewedDescriptors.keyed_digest`
        gives it, or None, the default, without a list.
    technique_vocabulary : str or None, optional
        The SHA-256 of the technique vocabulary that descriptor cleaning
        applies to technique descriptors, as
        :attr:`~pymedphys._dicom.deidentify.technique_descriptors.TechniqueVocabulary.sha256`
        gives it, or None, the default, without one.
    text_finder : Mapping of str to object, or None, optional
        The class and description of the method of the text finder that the
        Clean Pixel Data Option applies, as
        :func:`~pymedphys._dicom.deidentify.pixel_cleaning.finder_description`
        gives them, or None, the default, without one.
    pixel_region_rules : str or None, optional
        The keyed digest of the reviewed region rules whose regions the
        Clean Pixel Data Option blacks out beside the text finder's, as
        :meth:`~pymedphys._dicom.deidentify.pixel_region_rules.PixelRegionRules.keyed_digest`
        gives it, or None, the default, without rules.
    reviewed_annotations : str or None, optional
        The keyed digest of the reviewed annotations list whose decisions
        the Clean Graphics Option applies to graphic annotations, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_annotations.ReviewedAnnotations.keyed_digest`
        gives it, or None, the default, without a list.
    safe_private_list : SafePrivateList, optional
        Under the Retain Safe Private Option, the list whose rules settle
        private attributes: the reviewed rules, the default, or TCIA's
        Private Tag Dictionary. Only a policy that selects the Option can
        choose TCIA's.

    Returns
    -------
    MethodDigestInputs

    Raises
    ------
    TypeError
        If ``vocabulary`` is not a TG-263 nomenclature or None, or
        ``reviewed_roi_names``, ``reviewed_descriptors``,
        ``technique_vocabulary``, ``pixel_region_rules``, or
        ``reviewed_annotations`` is not text or None, or ``text_finder`` is not a mapping or None.
    ValueError
        If the vocabulary's entries have text that cannot be encoded as
        UTF-8, or ``reviewed_roi_names``, ``reviewed_descriptors``,
        ``technique_vocabulary``, ``pixel_region_rules``, or
        ``reviewed_annotations`` is not 64 lowercase hexadecimal digits. The
        message does not quote any.
    ~pymedphys._dicom.deidentify.standard.StandardTableError
        If a generated table cannot be read, or its rows do not match the
        digest it records.
    MethodDigestError
        If the package's source and rule files cannot be found, or do not
        include this module's own source, ``method_digest.py``, or an
        outside module cannot be found.
    """
    if vocabulary is not None and not isinstance(vocabulary, tg263.Nomenclature):
        raise TypeError("vocabulary must be a TG-263 Nomenclature or None")
    for name, digest in (
        ("reviewed_roi_names", reviewed_roi_names),
        ("reviewed_descriptors", reviewed_descriptors),
        ("technique_vocabulary", technique_vocabulary),
        ("pixel_region_rules", pixel_region_rules),
        ("reviewed_annotations", reviewed_annotations),
    ):
        if digest is None:
            continue
        if not isinstance(digest, str):
            raise TypeError(f"{name} must be a digest or None")
        if not _DIGEST.fullmatch(digest):
            raise ValueError(f"{name} must be 64 lowercase hexadecimal digits")
    if text_finder is not None and not isinstance(text_finder, Mapping):
        raise TypeError("text_finder must be a mapping or None")
    entries = None
    if vocabulary is not None:
        structures = [dataclasses.asdict(s) for s in vocabulary.structures]
        try:
            entries = tg263.content_sha256(structures)
        except UnicodeEncodeError:
            raise ValueError(
                "the vocabulary has an entry that cannot be encoded as UTF-8"
            ) from None
    return MethodDigestInputs(
        engine_version=_version.__version__,
        tables=_table_digests(standard.STANDARD_DIR.resolve()),
        l2_rules={
            uid_roles.UID_ROLES_PATH.name: uid_roles.load_uid_roles(),
            temporal_roles.TEMPORAL_ROLES_PATH.name: temporal_roles.load_temporal_roles(),
            supplementary_actions.SUPPLEMENTARY_ACTIONS_PATH.name: (
                supplementary_actions.load_supplementary_actions()
            ),
            "supplementary_actions.UNCOVERED_TEXT_ACTION": (
                supplementary_actions.UNCOVERED_TEXT_ACTION
            ),
        },
        vocabulary=entries,
        reviewed_roi_names=reviewed_roi_names,
        reviewed_descriptors=reviewed_descriptors,
        technique_vocabulary=technique_vocabulary,
        text_finder=(
            None if text_finder is None else types.MappingProxyType(dict(text_finder))
        ),
        pixel_region_rules=pixel_region_rules,
        reviewed_annotations=reviewed_annotations,
        safe_private_list=safe_private_list,
        generated_values={
            f"{module.__name__.rpartition('.')[2]}.{name}": getattr(module, name)
            for module, names in GENERATED_VALUE_PARAMETERS
            for name in names
        },
        files=types.MappingProxyType(
            {
                **_file_digests(PACKAGE_DIR.resolve()),
                **_outside_digests(PYMEDPHYS_DIR.resolve(), OUTSIDE_MODULES),
            }
        ),
    )


def method_digest(
    policy: Policy,
    *,
    vocabulary: tg263.Nomenclature | None,
    reviewed_roi_names: str | None,
    reviewed_descriptors: str | None = None,
    technique_vocabulary: str | None = None,
    text_finder: Mapping[str, object] | None = None,
    pixel_region_rules: str | None = None,
    reviewed_annotations: str | None = None,
    safe_private_list: SafePrivateList = SafePrivateList.REVIEWED,
) -> str:
    """Return the method digest of a policy, as 64 lowercase hexadecimal digits.

    The digest is the SHA-256 of :func:`canonical_bytes` of the policy and
    :func:`digest_inputs`, so it changes whenever the policy changes, or
    anything the engine could apply, whether or not the policy's options use
    it. The versions of Python and of the libraries that run the engine do
    not change it. It fits one value of De-identification Method
    (0012,0063), an LO.

    Parameters
    ----------
    policy : Policy
        A validated policy, such as one from
        :func:`~pymedphys._dicom.deidentify.policy.compose_policy`.
    vocabulary : ~pymedphys._nomenclature.tg263.Nomenclature or None
        The TG-263 vocabulary that descriptor cleaning matches ROI Names
        against, or None without one. It must be given by name, and has no
        default, so that every caller states whether there is one.
    reviewed_roi_names : str or None
        The keyed digest of the reviewed-names list whose decisions
        descriptor cleaning applies to ROI Names, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_roi_names.ReviewedNames.keyed_digest`
        gives it, or None without a list. It must be given by name, and has
        no default, so that every caller states whether there is one.
    reviewed_descriptors : str or None, optional
        The keyed digest of the reviewed descriptors list whose decisions
        descriptor cleaning applies to free-text descriptors, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_descriptors.ReviewedDescriptors.keyed_digest`
        gives it, or None, the default, without a list.
    technique_vocabulary : str or None, optional
        The SHA-256 of the technique vocabulary that descriptor cleaning
        applies to technique descriptors, as
        :attr:`~pymedphys._dicom.deidentify.technique_descriptors.TechniqueVocabulary.sha256`
        gives it, or None, the default, without one.
    text_finder : Mapping of str to object, or None, optional
        The class and description of the method of the text finder that the
        Clean Pixel Data Option applies, as
        :func:`~pymedphys._dicom.deidentify.pixel_cleaning.finder_description`
        gives them, or None, the default, without one.
    pixel_region_rules : str or None, optional
        The keyed digest of the reviewed region rules whose regions the
        Clean Pixel Data Option blacks out beside the text finder's, as
        :meth:`~pymedphys._dicom.deidentify.pixel_region_rules.PixelRegionRules.keyed_digest`
        gives it, or None, the default, without rules.
    reviewed_annotations : str or None, optional
        The keyed digest of the reviewed annotations list whose decisions
        the Clean Graphics Option applies to graphic annotations, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_annotations.ReviewedAnnotations.keyed_digest`
        gives it, or None, the default, without a list.
    safe_private_list : SafePrivateList, optional
        Under the Retain Safe Private Option, the list whose rules settle
        private attributes: the reviewed rules, the default, or TCIA's
        Private Tag Dictionary. Only a policy that selects the Option can
        choose TCIA's.

    Returns
    -------
    str

    Raises
    ------
    TypeError, ValueError
        For any reason :func:`digest_inputs` or :func:`canonical_bytes` gives.
    ~pymedphys._dicom.deidentify.standard.StandardTableError, MethodDigestError
        For any reason :func:`digest_inputs` gives.

    Examples
    --------
    >>> from pymedphys._dicom.deidentify.policy import compose_policy
    >>> digest = method_digest(
    ...     compose_policy("basic"), vocabulary=None, reviewed_roi_names=None
    ... )
    >>> len(digest), digest == digest.lower(), int(digest, 16) >= 0
    (64, True, True)
    """
    _check_policy(policy)
    return hashlib.sha256(
        canonical_bytes(
            policy,
            digest_inputs(
                vocabulary=vocabulary,
                reviewed_roi_names=reviewed_roi_names,
                reviewed_descriptors=reviewed_descriptors,
                technique_vocabulary=technique_vocabulary,
                text_finder=text_finder,
                pixel_region_rules=pixel_region_rules,
                reviewed_annotations=reviewed_annotations,
                safe_private_list=safe_private_list,
            ),
        )
    ).hexdigest()


def method_digest_components(
    policy: Policy,
    *,
    vocabulary: tg263.Nomenclature | None,
    reviewed_roi_names: str | None,
    reviewed_descriptors: str | None = None,
    technique_vocabulary: str | None = None,
    text_finder: Mapping[str, object] | None = None,
    pixel_region_rules: str | None = None,
    reviewed_annotations: str | None = None,
    safe_private_list: SafePrivateList = SafePrivateList.REVIEWED,
) -> MethodDigestComponents:
    """Return the method digest of a policy with the components it is computed from.

    The components are those a release report records: the digest and its
    format, PyMedPhys's version, the content digest of each generated table,
    the digests of the supplementary and user rules, the vocabulary's
    content digest, the keyed digests of the reviewed-names and reviewed
    descriptors lists, the technique vocabulary's digest, the digest of
    the text finder's class and description, the keyed digest of the region
    rules, the digest of the parameters of
    generated values, and the digest of each source and rule file. They come
    from one call of :func:`digest_inputs`, so the digest is the one
    :func:`method_digest` gives for the same policy, vocabularies, reviewed
    lists, text finder, and region rules in the same
    process.

    Parameters
    ----------
    policy : Policy
        A validated policy, such as one from
        :func:`~pymedphys._dicom.deidentify.policy.compose_policy`.
    vocabulary : ~pymedphys._nomenclature.tg263.Nomenclature or None
        The TG-263 vocabulary that descriptor cleaning matches ROI Names
        against, or None without one. It must be given by name, and has no
        default, so that every caller states whether there is one.
    reviewed_roi_names : str or None
        The keyed digest of the reviewed-names list whose decisions
        descriptor cleaning applies to ROI Names, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_roi_names.ReviewedNames.keyed_digest`
        gives it, or None without a list. It must be given by name, and has
        no default, so that every caller states whether there is one.
    reviewed_descriptors : str or None, optional
        The keyed digest of the reviewed descriptors list whose decisions
        descriptor cleaning applies to free-text descriptors, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_descriptors.ReviewedDescriptors.keyed_digest`
        gives it, or None, the default, without a list.
    technique_vocabulary : str or None, optional
        The SHA-256 of the technique vocabulary that descriptor cleaning
        applies to technique descriptors, as
        :attr:`~pymedphys._dicom.deidentify.technique_descriptors.TechniqueVocabulary.sha256`
        gives it, or None, the default, without one.
    text_finder : Mapping of str to object, or None, optional
        The class and description of the method of the text finder that the
        Clean Pixel Data Option applies, as
        :func:`~pymedphys._dicom.deidentify.pixel_cleaning.finder_description`
        gives them, or None, the default, without one.
    pixel_region_rules : str or None, optional
        The keyed digest of the reviewed region rules whose regions the
        Clean Pixel Data Option blacks out beside the text finder's, as
        :meth:`~pymedphys._dicom.deidentify.pixel_region_rules.PixelRegionRules.keyed_digest`
        gives it, or None, the default, without rules.
    reviewed_annotations : str or None, optional
        The keyed digest of the reviewed annotations list whose decisions
        the Clean Graphics Option applies to graphic annotations, as
        :meth:`~pymedphys._dicom.deidentify.reviewed_annotations.ReviewedAnnotations.keyed_digest`
        gives it, or None, the default, without a list.
    safe_private_list : SafePrivateList, optional
        Under the Retain Safe Private Option, the list whose rules settle
        private attributes: the reviewed rules, the default, or TCIA's
        Private Tag Dictionary. Only a policy that selects the Option can
        choose TCIA's.

    Returns
    -------
    MethodDigestComponents

    Raises
    ------
    TypeError, ValueError
        For any reason :func:`digest_inputs` or :func:`canonical_bytes` gives.
    ~pymedphys._dicom.deidentify.standard.StandardTableError, MethodDigestError
        For any reason :func:`digest_inputs` gives.

    Examples
    --------
    >>> from pymedphys._dicom.deidentify.policy import compose_policy
    >>> basic = compose_policy("basic")
    >>> components = method_digest_components(
    ...     basic, vocabulary=None, reviewed_roi_names=None
    ... )
    >>> components.method_digest == method_digest(
    ...     basic, vocabulary=None, reviewed_roi_names=None
    ... )
    True
    >>> components.method_digest_format, components.l3_rules
    ('pymedphys-deid-method-digest/8', None)
    """
    _check_policy(policy)
    return digest_components(
        policy,
        digest_inputs(
            vocabulary=vocabulary,
            reviewed_roi_names=reviewed_roi_names,
            reviewed_descriptors=reviewed_descriptors,
            technique_vocabulary=technique_vocabulary,
            text_finder=text_finder,
            pixel_region_rules=pixel_region_rules,
            reviewed_annotations=reviewed_annotations,
            safe_private_list=safe_private_list,
        ),
    )
