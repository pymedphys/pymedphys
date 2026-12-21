import functools
import re

from . import mappings

DATE_PATTERN = re.compile(rb"\d\d\d\d-\d\d-\d\d\d\d:\d\d:\d\d")
FIELD_PREFIX = rb"[0\x00pP]"
FIELD_VALUE = rb"""[,\-'"a-zA-Z0-9 \.-]+"""
PATIENT_ID_KEY = re.compile(FIELD_PREFIX + re.escape(mappings.ICOM["Patient ID"][0]))


class InvalidPatientID(ValueError):
    """A Patient ID field is present but cannot be read in full."""


def get_data_points(data):
    date_index = [m.span() for m in DATE_PATTERN.finditer(data)]
    start_points = [span[0] - 8 for span in date_index]

    end_points = start_points[1::] + [None]

    data_points = [data[start:end] for start, end in zip(start_points, end_points)]
    return data_points


# The regular expressions below read a field as its key, the 32-bit
# little-endian length of its value, and the value. They match the length as
# any byte followed by three zero bytes, which needs re.DOTALL: without it,
# "." does not match a length of 10, the byte for a newline.


@functools.lru_cache()
def get_coll_regex(label, number):
    header = rb"0\xb8\x00DS\x00R.\x00\x00\x00" + label + b"\n"
    item = rb"0\x1c\x01DS\x00R.\x00\x00\x00(-?\d+\.\d+)"

    regex = re.compile(header + b"\n".join([item] * number), re.DOTALL)
    return regex


def extract_coll(data, label, number):
    regex = get_coll_regex(label, number)

    match = regex.search(data)
    span = match.span()

    data = data[0 : span[0]] + data[span[1] + 1 : :]
    items = [float(item) for item in match.groups()]

    return data, items


@functools.lru_cache()
def get_extraction_regex(key):
    regex = re.compile(
        FIELD_PREFIX + key + rb".\x00\x00\x00(" + FIELD_VALUE + rb")",
        re.DOTALL,
    )
    return regex


def _extract_patient_id(data):
    # A partial match could file the delivery under a different patient's ID.
    while match := PATIENT_ID_KEY.search(data):
        start = match.end() + 4
        length = int.from_bytes(data[match.end() : start], "little")
        end = start + length
        if length > 255 or end > len(data):
            raise InvalidPatientID("Unsupported or incomplete Patient ID field")

        value = data[start:end].removesuffix(b"\x00")
        data = data[: match.start()] + data[end:]
        if value in (b"", b"-32767"):
            continue
        if not re.fullmatch(FIELD_VALUE, value):
            raise InvalidPatientID("Unsupported characters in Patient ID")

        return data, value.decode("ascii")

    return data, None


def extract(data, label):
    if label == "Patient ID":
        return _extract_patient_id(data)

    key, this_type, where = mappings.ICOM[label]

    if where == "all":
        return extract_all(data, key, this_type)

    if where == "first":
        return extract_first(data, key, this_type)

    raise ValueError("Unexpected value for where")


def extract_all(data, key, this_type):
    result = []
    while True:
        data, a_result = extract_first(data, key, this_type)
        if a_result is not None:
            result.append(a_result)
        else:
            break

    return data, result


def extract_first(data, key, this_type):
    regex = get_extraction_regex(key)
    match = regex.search(data)

    try:
        span = match.span()
    except AttributeError:
        return data, None

    data = data[0 : span[0]] + data[span[1] + 1 : :]

    result = match.group(1)
    if result == b"-32767":
        data, result = extract_first(data, key, this_type)
    elif this_type is str:
        result = result.decode()
    else:
        result = this_type(result)

    return data, result
