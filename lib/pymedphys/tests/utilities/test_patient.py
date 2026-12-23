from pymedphys._imports import pytest

from pymedphys._monaco.patient import read_patient_name
from pymedphys._utilities.patient import (
    NO_PATIENT_NAME_LABEL,
    convert_dicom_patient_name_for_display,
    convert_patient_name,
)


def test_convert_patient_name():
    last_name = "Jones"
    first_name = "Davy"
    middle_initial = "L"
    honorific = "Dr"
    degree_suffix = "PhD"
    full_name_as_list = [
        last_name,
        first_name,
        middle_initial,
        honorific,
        degree_suffix,
    ]
    expected_patient_name = (
        f"{str(last_name).upper()}, {str(first_name).lower().capitalize()}"
    )

    # dog fooding
    resulting_patient_name = convert_patient_name(expected_patient_name)
    assert resulting_patient_name == expected_patient_name

    for separator in ["^", ", "]:
        for num_components in range(2, 6):
            single_string_name = separator.join(full_name_as_list[0:num_components])
            resulting_patient_name = convert_patient_name(single_string_name)
            assert resulting_patient_name == expected_patient_name


def test_convert_exceptional_patient_name():
    last_name = "De La Cruz"
    first_name = "Immanuel"
    full_name_as_list = [last_name, first_name]
    expected_patient_name = (
        f"{str(last_name).upper()}, {str(first_name).lower().capitalize()}"
    )
    for separator in [":", ";"]:
        single_string_name = separator.join(full_name_as_list)
        with pytest.raises(ValueError):
            resulting_patient_name = convert_patient_name(single_string_name)
            assert resulting_patient_name == expected_patient_name

    resulting_patient_name = convert_patient_name("^".join(full_name_as_list))
    assert resulting_patient_name == expected_patient_name


def test_invalid_patient_name_error_omits_identifiers():
    # An exception message may be forwarded to central logs or telemetry.
    sensitive = "SENSITIVE_PATIENT_NAME:123456789"
    with pytest.raises(ValueError, match="LASTNAME") as captured:
        convert_patient_name(sensitive)

    assert sensitive not in str(captured.value)
    assert "123456789" not in str(captured.value)


# In a DICOM Person Name, "=" separates the alphabetic, ideographic and
# phonetic component groups (DICOM PS3.5 Section 6.2.1.2), and "^" separates
# the components of each group, of which the family name and the given name
# are the first two (DICOM PS3.5 Table 6.2-1, PN).
@pytest.mark.parametrize(
    "person_name, expected_patient_name",
    [
        # DICOM PS3.5 Example H.3-1 (Japanese)
        ("Yamada^Tarou=山田^太郎=やまだ^たろう", "YAMADA, Tarou"),
        # DICOM PS3.5 Example J.3-1 (Chinese), whose phonetic group is empty
        ("Wang^XiaoDong=王^小东=", "WANG, Xiaodong"),
    ],
)
def test_convert_patient_name_uses_alphabetic_component_group(
    person_name, expected_patient_name
):
    assert convert_patient_name(person_name) == expected_patient_name


@pytest.mark.parametrize(
    "person_name",
    [
        # Any component group may be absent, including the alphabetic group
        "=山田^太郎=やまだ^たろう",
        "==やまだ^たろう",
        # An alphabetic group with a family name but no given name
        "Yamada=山田^太郎=やまだ^たろう",
    ],
)
def test_convert_patient_name_without_alphabetic_given_name(person_name):
    with pytest.raises(ValueError) as exception_info:
        convert_patient_name(person_name)

    message = str(exception_info.value)
    for name in person_name.replace("=", "^").split("^"):
        if name:
            assert name not in message


@pytest.mark.parametrize(
    "person_name, expected_label",
    [
        # An alphabetic group is formatted as before
        ("Yamada^Tarou=山田^太郎=やまだ^たろう", "YAMADA, Tarou"),
        ("Sample^^Middle=山田^太郎", "SAMPLE, "),
        # Only the first two components of each group appear in the label.
        ("=山田^太郎=やまだ^たろう", "山田, 太郎"),
        ("=山田=^^ミドル", "山田"),
        ("=山田=^たろう", ", たろう"),
        ("^^Middle=山田^太郎", "山田, 太郎"),
        ("^^Middle=山田=やまだ", "山田"),
        ("= ^ ^Middle=やまだ", "やまだ"),
        ("^^Middle=^^ミドル=^^^Dr", NO_PATIENT_NAME_LABEL),
        ("=^^Middle", NO_PATIENT_NAME_LABEL),
        # The alphabetic group has a family name only
        ("Part, Two, Three=Alias^Test", "PART, TWO, THREE"),
        ("Part, Two^Test=Alias^Check", "PART, TWO, Test"),
        ("^^Middle=Part, Two", "PART, TWO"),
        ("Sample=山田^太郎", "SAMPLE"),
        ("Sample=山田^太郎=やまだ^たろう", "SAMPLE"),
        ("Yamada=山田^太郎", "YAMADA"),
        ("Takahashi=高橋^次郎", "TAKAHASHI"),
        ("Sample^^Middle", "SAMPLE, "),
        # No group has a "^": first group with text
        ("Sample", "SAMPLE"),
        ("Sample=山田", "SAMPLE"),
        ("=山田", "山田"),
        # No text at all
        ("", NO_PATIENT_NAME_LABEL),
        ("==", NO_PATIENT_NAME_LABEL),
        ("^^=^=", NO_PATIENT_NAME_LABEL),
    ],
)
def test_dicom_patient_name_for_display_never_raises(person_name, expected_label):
    assert convert_dicom_patient_name_for_display(person_name) == expected_label


@pytest.mark.parametrize("separator", [", ", "^"])
def test_monaco_text_keeps_literal_equals_signs(tmp_path, separator):
    folder = tmp_path / "patient~synthetic"
    folder.mkdir()
    (folder / "demographic.synthetic").write_text(
        f"first\nsecond\nEXAMPLE{separator}Test=Variant\n", encoding="utf-8"
    )

    assert read_patient_name(folder) == "EXAMPLE, Test=variant"
