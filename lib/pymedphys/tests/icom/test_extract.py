# Copyright (C) 2026 Marchant Van der Walt

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from pymedphys._icom import extract


def _field(key, value):
    """Return an iCOM field: its key, the 32-bit little-endian length of its
    value, and the value."""
    return key + len(value).to_bytes(4, "little") + value


def test_a_field_value_of_any_one_byte_length_is_read():
    """Values of 2 to 255 bytes, each text and a terminating NUL, are read.
    They include values of 10 bytes, whose length is the byte for a newline."""
    lengths_not_read = []
    for length in range(2, 256):
        text = "1" * (length - 1)
        data = _field(b"0 \x00LO\x00P", text.encode() + b"\x00")
        if extract.extract(data, "Patient ID")[1] != text:
            lengths_not_read.append(length)

    assert not lengths_not_read


def test_a_jaw_position_ten_bytes_long_is_read():
    """A jaw position of 10 bytes, whose length is the byte for a newline, is
    read."""
    # A field naming the jaws, then one field for each jaw position, as in
    # DICOM's RT Beam Limiting Device Type (300A,00B8) and Leaf/Jaw Positions
    # (300A,011C). b"\n0" is their group, 0x300A, in little-endian byte order.
    data = (
        b"\n0"
        + _field(b"\xb8\x00DS\x00R", b"ASYMY")
        + b"\n0"
        + _field(b"\x1c\x01DS\x00R", b"-10.123456")
        + b"\n0"
        + _field(b"\x1c\x01DS\x00R", b"10.5")
    )

    _, positions = extract.extract_coll(data, b"ASYMY", 2)

    assert positions == [-10.123456, 10.5]
