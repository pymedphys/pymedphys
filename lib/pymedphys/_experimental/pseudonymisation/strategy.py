# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2020 Stuart Swerdloff, Simon Biggs
# Copyright (C) 2018 Matthew Jennings, Simon Biggs
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import base64
import datetime
import functools
import hashlib
import logging
import random
import secrets
from decimal import Decimal

from pymedphys._imports import pydicom, toml

from pymedphys._config import get_config, get_config_dir
from pymedphys._dicom.anonymise import get_baseline_keyword_vr_dict
from pymedphys._dicom.uid import PYMEDPHYS_ROOT_UID

EPOCH_START = "20000101"
DEFAULT_EARLIEST_STUDY_DATE = "20040415"
DICOM_DATE_FORMAT_STR = "%Y%m%d"
DICOM_DATETIME_FORMAT_STR = "%Y%m%d%H%M%S.%f"


@functools.lru_cache()
def _get_pepper():
    """
    pepper is seasoning for a hash, but isn't quite salt because the pepper is not
    going to be stored along with the hashed value (as is done with passwords).
    We store the pepper in the user's pymedphys configuration data so it is consistent
    between runs of pseudonymisation, but it's not available with the pseudonymised data.
    The value of pepper (or salt) is to make the hashed data less susceptible to a rainbow table attack.

    Look for pseudo_pepper value in the .pymedphys configuration file
    If not present, generate a pseudorandom pepper value, attempt to save it to the config file
    provide back either the value previously stored or just generated.

    Returns
    -------
    Bytes representing the pepper (which were stored as ASCII)

    """
    pepper = b"mynotveryprotectivepeppertest"

    _config = None
    try:
        _config = get_config()
        pseudo_config = _config["pseudo"]
        pepper = pseudo_config["pepper"].encode("ASCII")
    except (KeyError, OSError):
        pepper = secrets.token_urlsafe(32).encode("ASCII")
        _config_dir = get_config_dir()
        config_path = _config_dir.joinpath("config.toml")
        if _config is None:
            _config = dict()

        if "pseudo" in _config:
            pseudo_config = _config["pseudo"]
        else:
            pseudo_config = dict()
            _config["pseudo"] = pseudo_config

        if "pepper" not in pseudo_config:
            pseudo_config["pepper"] = pepper.decode("ASCII")

        with open(config_path, "w", encoding="utf-8") as f:
            toml.dump(_config, f)

    return pepper


@functools.lru_cache()
def _get_epoch_jitter():
    """
    A value from 0 to 1000 days used to make it harder for an attacker to directly determine
    the original dates in the pseudonymised object
    First attempt to read it from the pymedphys configuration file
    Otherwise generate a random integer between 0 and 1000, write that to the config file
    provide back either the value read or the value generated

    Returns
    -------
        a value from 0 to 1000
    """
    epoch_jitter = 0
    _config = None
    try:
        _config = get_config()
        pseudo_config = _config["pseudo"]
        epoch_jitter = pseudo_config["epoch_jitter"]
    except (KeyError, OSError):
        random.seed()
        epoch_jitter = random.randrange(0, 1000)
        _config_dir = get_config_dir()
        config_path = _config_dir.joinpath("config.toml")
        if _config is None:
            _config = dict()

        if "pseudo" in _config:
            pseudo_config = _config["pseudo"]
        else:
            pseudo_config = dict()
            _config["pseudo"] = pseudo_config

        if "epoch_jitter" not in pseudo_config:
            pseudo_config["epoch_jitter"] = epoch_jitter

        with open(config_path, "w", encoding="utf-8") as f:
            toml.dump(_config, f)

    return epoch_jitter


def get_pseudonymous_replacement_value(keyword, value):
    """
    Get an appropriate value for a DICOM element based on its VR
    that ensures consistent one way mapping to a replacement value
    which will not reveal Private Health Information

    Parameters
    ----------
    keyword : A text string representing which DICOM attribute is to have it's value replaced

    value:  The current value of the DICOM element


    Returns
    -------
    An appropriate value for a DICOM element based on its VR.
    Strings are hashed.  Dates are shifted. Ages are jittered.
    A KeyError will be raised if the VR of the attribute is not addressed by the dispatch table

    """
    vr = get_baseline_keyword_vr_dict()[keyword]
    replacement_value = pseudonymisation_dispatch[vr](value)

    return replacement_value


def _pseudonymise_plaintext(value):
    """
    Appropriate for DICOM VR that are unstructured text, e.g. SH, AE, LO
    Not appropriate for Numeric Strings (DS, IS)
    Not appropriate for DateTime (DA, TM, DT)

    Parameters
    ----------
    value : String
        the DICOM element value for an element of type SH, AE, LO.

    Returns
    -------
    The base64 text representation of the hashed input value

    """
    try:
        encoded_value = value.encode("ASCII")
    except AttributeError:
        encoded_value = str(value).encode("ASCII")

    my_hash_func = hashlib.new("sha3_256")
    my_hash_func.update(encoded_value)
    my_hash_func.update(_get_pepper())
    my_digest = my_hash_func.digest()
    # my_hex_digest = HASH3_256.hexdigest()
    # print ( "Hex: " + my_hex_digest )
    # print ( "Base64: " + str(base64.standard_b64encode(my_digest)) )
    my_pseudonym = base64.standard_b64encode(my_digest)
    text_pseudonym = my_pseudonym.decode("ASCII")
    # eliminate trailing '='
    pseudonym_length = len(text_pseudonym)
    if text_pseudonym[pseudonym_length - 1] == "=":
        text_pseudonym = text_pseudonym[: pseudonym_length - 1]
    return text_pseudonym


def _strip_plus_slash_from_base64(value):
    if value is None:
        return None
    return value.replace("+", "").replace("/", "")


def _pseudonymise_AE(value):
    my_pseudonym = _pseudonymise_plaintext(value)
    my_sliced_pseudonym = my_pseudonym[:16]
    return my_sliced_pseudonym


def _pseudonymise_AS(value):
    """
    Attempt to provide an Age that is similar but not a match
    Round down to 80 if over 80
    Round down to decade if 20 to 80
    Add a pseudo-random value from -2 to 2 if 10 to 20
    If less than 10, switch to smaller unit Y->M->W->D and add a
    pseudo-random value from -2 to 2 to the value after converting to the
    smaller unit.

    Parameters
    ----------
    value : string conforming to DICOM AS VR
        DESCRIPTION.

    Returns
    -------
    somewhat pseudonymised equivalent of the age as DICOM VR AS

    """
    random.seed()
    increment = random.randrange(-2, 2)
    numeric = int(value[0:3])
    unit = value[3]
    pseudo_unit = unit
    if numeric > 20:
        pseudo_numeric = numeric - (numeric % 10)
        if numeric > 80:
            pseudo_numeric = 80  # very old people are rare, too rare to avoid id
    elif numeric > 10:
        pseudo_numeric = numeric + increment
    else:  # highly problematic if the value is too small
        if unit == "Y":
            pseudo_numeric = 12 * numeric + increment
            pseudo_unit = "M"
        elif unit == "M":
            pseudo_numeric = 4 * numeric + increment
            pseudo_unit = "W"
        elif unit == "W":
            pseudo_numeric = 7 * numeric + increment
            pseudo_unit = "D"

    pseudo_age = str(pseudo_numeric).zfill(3) + pseudo_unit
    return pseudo_age


def _pseudonymise_CS(value):
    my_pseudonym = _pseudonymise_plaintext(value)
    # In addition to changing to upper case, remove or replace base64 characters that
    # are not in: alphanumeric, the space character, or the underscore character
    my_upper_pseudonym = str(my_pseudonym.upper().replace("+", "").replace("/", "_"))
    my_sliced_pseudonym = my_upper_pseudonym[:15]
    return my_sliced_pseudonym


def _add_tzinfo(d: datetime.datetime, tz: datetime.timezone) -> datetime.datetime:
    return datetime.datetime.combine(d.date(), d.time(), tz)


def _pseudonymise_DA(
    value, format_str=DICOM_DATE_FORMAT_STR, earliest_study=DEFAULT_EARLIEST_STUDY_DATE
):
    epoch_start = EPOCH_START
    # earliest_study = DEFAULT_EARLIEST_STUDY_DATE
    # format_str = DICOM_DATE_FORMAT_STR

    # let pydicom do the heavy lifting on parsing the datetime values
    my_datetime_obj = pydicom.valuerep.DT(value)
    earliest_study_datetime_obj = pydicom.valuerep.DT(earliest_study)
    epoch_start_datetime_obj = pydicom.valuerep.DT(epoch_start)

    # convert to pure datetime.datetime for date arithmetic
    earliest_study_datetime_obj = _add_tzinfo(
        earliest_study_datetime_obj, my_datetime_obj.tzinfo
    )
    epoch_start_datetime_obj = _add_tzinfo(
        epoch_start_datetime_obj, my_datetime_obj.tzinfo
    )
    epoch_jitter_delta = datetime.timedelta(days=_get_epoch_jitter())

    epoch_start_datetime_obj = epoch_start_datetime_obj + epoch_jitter_delta

    my_datetime_obj = _add_tzinfo(my_datetime_obj, my_datetime_obj.tzinfo)

    time_delta = my_datetime_obj - earliest_study_datetime_obj
    # this failed when using type DT instead of datetime.datetime
    my_new_date = epoch_start_datetime_obj + time_delta

    my_pseudonym_date = my_new_date.strftime(format_str)
    return my_pseudonym_date


def _pseudonymise_DS(value):
    """
    Keep sign and exponent, but hash the digits and then convert the
    same number of digits from the hash back in to the decimal digits

    Parameters
    ----------
    value : decimal string
        A decimal string meeting the spec from DICOM

    Returns
    -------
    str
        a decimal string of the same sign and exponent.

    """
    # must call string on value because it is actually of type DSfloat
    # so to get the original string, invoke __str__(), see class DSfloat in pydicom
    # str(value) invokes value.__str__()
    original_DS_value = str(value)
    my_decimal = Decimal(original_DS_value)
    as_tuple = my_decimal.as_tuple()
    digits = as_tuple.digits
    # print ("digits :" + str(digits))
    count_digits = len(digits)
    my_hash_func = hashlib.new("sha3_256")
    encoded_value = original_DS_value.encode("ASCII")
    my_hash_func.update(encoded_value)

    my_hex_digest = my_hash_func.hexdigest()

    sliced_digest = my_hex_digest[:count_digits]
    # convert the hex digest values to a base ten integer
    my_integer = int(sliced_digest, 16)
    my_integer_string = str(my_integer)

    new_digits = list()
    for i in range(0, count_digits):
        new_digits.append(int(my_integer_string[i : i + 1]))
    # print("new digits : " + str(new_digits))
    new_decimal_tuple = tuple((as_tuple.sign, tuple(new_digits), as_tuple.exponent))
    new_decimal = Decimal(new_decimal_tuple)
    return str(new_decimal)


def _pseudonymize_DT(value):
    return _pseudonymise_DA(value, format_str=DICOM_DATETIME_FORMAT_STR)


def _pseudonymise_LO(value):
    my_pseudonym = _pseudonymise_plaintext(value)
    my_sliced_pseudonym = my_pseudonym[:64]
    return my_sliced_pseudonym


def _pseudonymise_LT(value):
    my_pseudonym = _pseudonymise_plaintext(value)
    my_sliced_pseudonym = my_pseudonym[:10240]
    return my_sliced_pseudonym


def _pseudonymise_unchanged(value):
    return value


def _pseudonymise_OB(value):
    return _pseudonymise_unchanged(value)


def _pseudonymise_OW(value):
    return _pseudonymise_unchanged(value)


def _pseudonymise_OB_or_OW(value):
    return _pseudonymise_unchanged(value)


# DICOM PS3.5 Table 6.2-1 allows at most 64 characters per PN component group,
# delimiters included.
_PN_COMPONENT_GROUP_MAX_LENGTH = 64
# The family, given, and middle names and the four "^" delimiters must fit.
_PN_NAME_MAX_LENGTH = (_PN_COMPONENT_GROUP_MAX_LENGTH - 4) // 3


def _pseudonymise_PN(
    value, max_component_length=20, strip_name_prefix=True, strip_name_suffix=True
):
    """Create a pseudonym from a person's name.

    The family, given, and middle names of the alphabetic component group are
    each replaced with the start of a hash, and empty ones stay empty. Other
    component groups are dropped. Names containing non-ASCII characters are
    not supported.

    Parameters
    ----------
    value : str
        The Person Name (PN) value.
    max_component_length : int, optional
        Number of hash characters kept for each non-empty family, given, and
        middle name, from 1 to 20. The default of 20 keeps the three names and
        the four ``^`` delimiters within the 64 characters that DICOM PS3.5
        Table 6.2-1 allows per PN component group. Earlier versions wrote each
        name as the whole hash, so their output can be linked by truncating
        its non-empty names to this length.
    strip_name_prefix : bool, optional
        Empty the name prefix. The default is True. If False, the original
        prefix is kept, cut to the room left in the component group.
    strip_name_suffix : bool, optional
        Empty the name suffix. The default is True. If False, the original
        suffix is kept, cut to the room left after the prefix.

    Returns
    -------
    str
        The pseudonymised value, ``family^given^middle^prefix^suffix``, of at
        most 64 characters.

    Raises
    ------
    ValueError
        If ``max_component_length`` is not between 1 and 20.
    """
    if not 1 <= max_component_length <= _PN_NAME_MAX_LENGTH:
        raise ValueError(
            f"max_component_length must be between 1 and {_PN_NAME_MAX_LENGTH}, "
            "so that the name fits one PN component group"
        )
    persons_name_three = pydicom.valuerep.PersonName(value)

    pseudo_names = []
    for name in (
        persons_name_three.family_name,
        persons_name_three.given_name,
        persons_name_three.middle_name,
    ):
        # An empty name stays empty.
        pseudo_name = (
            _strip_plus_slash_from_base64(_pseudonymise_plaintext(name))
            if name
            else None
        )
        pseudo_names.append((pseudo_name or "")[:max_component_length])

    room = _PN_COMPONENT_GROUP_MAX_LENGTH - 4 - sum(map(len, pseudo_names))
    prefix = "" if strip_name_prefix else persons_name_three.name_prefix[:room]
    room -= len(prefix)
    suffix = "" if strip_name_suffix else persons_name_three.name_suffix[:room]

    return "^".join([*pseudo_names, prefix, suffix])


def _pseudonymise_SH(value):
    return _pseudonymise_plaintext(value)[:16]


def _pseudonymise_SQ(_value):
    # returning an empty sequence addresses issue #1034,
    # should the programmer choose to include a sequence
    # in the list of identifying keywords.
    # But the default list of identifying keywords from
    # pseudonymisation has had sequences removed
    # so that the contents will be pseudonymised rather
    # than the sequences themselves
    # The value is not logged because it may identify the patient.
    logging.warning(
        "Recommend against using identifying keywords that are Sequences in pseudonymisation"
    )
    return [pydicom.Dataset()]


def _pseudonymise_ST(value):
    return _pseudonymise_plaintext(value)[:1024]


def _pseudonymise_TM(value):
    return _pseudonymise_unchanged(value)


def _pseudonymise_UI(value):
    encoded_value = value.encode("ASCII")
    my_hash_func = hashlib.new("sha3_256")
    my_hash_func.update(encoded_value)
    # my_digest = HASH3_256.digest()
    my_hex_digest = my_hash_func.hexdigest()
    chars_available = 63 - len(PYMEDPHYS_ROOT_UID)  # 64 less '.'
    big_int = int(my_hex_digest[:chars_available], 16)
    pseudonymous_ui = PYMEDPHYS_ROOT_UID + "." + str(big_int)[:chars_available]
    return pseudonymous_ui


def _pseudonymise_US(value):
    return _pseudonymise_unchanged(value)


pseudonymisation_dispatch = dict(
    {
        "AE": _pseudonymise_AE,
        "AS": _pseudonymise_AS,
        "CS": _pseudonymise_CS,
        "DA": _pseudonymise_DA,
        "DS": _pseudonymise_DS,
        "DT": _pseudonymize_DT,
        "LO": _pseudonymise_LO,
        "LT": _pseudonymise_LT,
        "OB": _pseudonymise_OB,
        "OB or OW": _pseudonymise_OB_or_OW,
        "OW": _pseudonymise_OW,
        "PN": _pseudonymise_PN,
        "SH": _pseudonymise_SH,
        "ST": _pseudonymise_ST,
        "SQ": _pseudonymise_SQ,
        "TM": _pseudonymise_TM,
        "UI": _pseudonymise_UI,
        "US": _pseudonymise_US,
    }
)
