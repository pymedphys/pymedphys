# Copyright (C) 2026-2027 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Reject iView frame XML/JPG paths derived from unsafe clinical identifiers."""

import datetime
import inspect
from pathlib import Path

from pymedphys._imports import pytest

# The private iView reader uses Streamlit for caching, pandas for frame
# tables, and xmltodict to parse the frame metadata.
pytest.importorskip("streamlit")
pytest.importorskip("xmltodict")
pd = pytest.importorskip("pandas")

from pymedphys._experimental.streamlit.utilities.iview import _frames  # noqa: E402


# These unit tests exercise the private path builders independently of
# the Streamlit runtime. The loader test below also runs inside a session.
# pylint: disable=protected-access
@pytest.fixture
def uncached(monkeypatch):
    for name in (
        "_load_xml",
        "_load_frames",
        "_data_from_doc",
        "_calc_xml_filepaths",
        "_calc_xml_based_jpg_filepaths",
    ):
        monkeypatch.setattr(_frames, name, inspect.unwrap(getattr(_frames, name)))


@pytest.mark.usefixtures("uncached")
@pytest.mark.parametrize(
    "column, identifier",
    [
        ("patient_id", "other/../../private"),
        ("patient_id", r"other\..\private"),
        ("DICOM_UID", "1.2/../../../escape"),
        ("DICOM_UID", "1.2\x00private"),
        ("sequence", "001/../../outside"),
        ("sequence", "a:b"),
        ("sequence", ".."),
        ("patient_id", None),
        ("DICOM_UID", pd.NA),
        ("patient_id", "trailing."),
        ("patient_id", "trailing "),
        ("patient_id", "x?"),
        ("DICOM_UID", "1.2\n"),
    ],
)
def test_frame_paths_reject_untrusted_metadata(column, identifier):
    row = {"patient_id": "123", "DICOM_UID": "1.2.3", "sequence": "1"}
    row[column] = identifier
    table = pd.DataFrame([row])
    with pytest.raises(ValueError, match="path component"):
        _frames._calc_xml_based_jpg_filepaths(table)
    if column != "sequence":
        with pytest.raises(ValueError, match="path component"):
            _frames._calc_xml_filepaths(table)


@pytest.mark.usefixtures("uncached")
def test_normal_frame_path_layout_is_preserved():
    table = pd.DataFrame(
        [{"patient_id": "P123", "DICOM_UID": "1.2.3", "sequence": "23"}]
    )
    assert _frames._calc_xml_filepaths(table).iloc[0] == (
        "patient_P123/MV_IMAGES/img_1.2.3/_Frame.xml"
    )
    assert _frames._calc_xml_based_jpg_filepaths(table).iloc[0] == (
        "patient_P123/MV_IMAGES/img_1.2.3/00023.1.2.3.jpg"
    )


def test_iview_frame_loader_rejects_symlink_outside_database(tmp_path):
    root = tmp_path / "iview"
    root.mkdir()
    outside = tmp_path / "private.xml"
    outside.write_text("<private />", encoding="utf-8")
    link = root / "frame.xml"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks unavailable")
    with pytest.raises(ValueError, match="database directory"):
        _frames._safe_iview_xml_path(root, "frame.xml")
    (root / "safe.xml").touch()
    assert (
        _frames._safe_iview_xml_path(root, "safe.xml") == (root / "safe.xml").resolve()
    )


def _selection():
    return pd.DataFrame(
        [
            {
                "patient_id": "P123",
                "DICOM_UID": "1.2.3",
                "machine_id": "A",
                "treatment": "T",
                "port": "B",
                "PIMG_DBID": 123,
                "LAST_NAME": "Synthetic",
                "FIRST_NAME": "Test",
                "datetime": pd.Timestamp("2026-01-01 12:00:00"),
            }
        ]
    )


def _frame_path(root):
    path = root / "patient_P123/MV_IMAGES/img_1.2.3/_Frame.xml"
    path.parent.mkdir(parents=True)
    return path


_XML = (
    "<ProjectionSet><Image><DicomUID>1.2.3</DicomUID></Image><Frames>"
    "<Frame><Seq>23</Seq><DeltaMs>10</DeltaMs></Frame>"
    "<Frame><Seq/><DeltaMs>20</DeltaMs></Frame>"
    "</Frames></ProjectionSet>"
)


def _assert_selection(table):
    assert table["time"].tolist() == [
        datetime.time(12, 0, 0, 20000),
        datetime.time(12, 0, 0, 10000),
    ]
    assert pd.isna(table["filepath"].iloc[0])
    assert (
        table["filepath"].iloc[1] == "patient_P123/MV_IMAGES/img_1.2.3/00023.1.2.3.jpg"
    )


@pytest.mark.usefixtures("uncached")
@pytest.mark.parametrize("inside", [True, False])
def test_reject_frame_xml_with_another_hard_link(tmp_path, inside):
    root = tmp_path / "database"
    frame = _frame_path(root)
    source = (root if inside else tmp_path) / "other.xml"
    source.write_text(_XML, encoding="utf-8")
    try:
        frame.hardlink_to(source)
    except (OSError, NotImplementedError):
        pytest.skip("Hard links unavailable")

    with pytest.raises(ValueError, match="database directory"):
        _frames.xml_frame_based_database(root, _selection())


@pytest.mark.usefixtures("uncached")
def test_in_root_xml_link_may_point_to_another_extension(tmp_path):
    target = tmp_path / "frames.dat"
    target.write_text(_XML, encoding="utf-8")
    try:
        _frame_path(tmp_path).symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks unavailable")
    _assert_selection(_frames.xml_frame_based_database(tmp_path, _selection()))


def test_mixed_sequences_in_a_streamlit_session(tmp_path):
    # The alignment utility first looks for FRAME.DBF with dbfread.
    pytest.importorskip("dbfread")
    testing = pytest.importorskip("streamlit.testing.v1")
    _frame_path(tmp_path).write_text(_XML, encoding="utf-8")
    app = testing.AppTest.from_string(
        """
import streamlit as st
from pymedphys._experimental.streamlit.utilities.iview import ui
st.session_state["table"] = ui.load_image_frame_database(
    st.session_state["root"], st.session_state["selection"], True, False
)
""",
        default_timeout=45,
    )
    app.session_state["root"] = tmp_path
    app.session_state["selection"] = _selection()
    app.run()
    assert not app.exception
    _assert_selection(app.session_state["table"])


@pytest.mark.usefixtures("uncached")
def test_all_missing_sequences_stay_missing():
    table = _selection()
    table["sequence"] = None
    assert pd.isna(_frames._calc_xml_based_jpg_filepaths(table).iloc[0])


@pytest.mark.usefixtures("uncached")
@pytest.mark.parametrize("fail_root", [True, False])
def test_incomplete_resolution_stops_before_read(tmp_path, monkeypatch, fail_root):
    xml = _frame_path(tmp_path)
    xml.write_text(_XML, encoding="utf-8")
    original = Path.resolve
    blocked = tmp_path if fail_root else xml.resolve()

    def resolve(path, strict=False):
        if path == blocked:
            assert strict
            raise PermissionError("SYNTHETIC-PRIVATE")
        return original(path, strict=strict)

    def unexpected_read(_path):
        pytest.fail("Unresolved paths must never reach the XML reader")

    monkeypatch.setattr(_frames, "_load_xml", unexpected_read)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "resolve", resolve)
        with pytest.raises(ValueError, match="database directory") as error:
            _frames.xml_frame_based_database(tmp_path, _selection())
    assert "SYNTHETIC-PRIVATE" not in str(error.value)
    assert error.value.__context__ is None


@pytest.mark.usefixtures("uncached")
def test_invalid_xml_has_a_generic_error(tmp_path):
    xml = _frame_path(tmp_path)
    xml.write_text("<SYNTHETIC-PRIVATE>", encoding="utf-8")
    with pytest.raises(ValueError, match="^Cannot read iView frame XML$") as error:
        _frames.xml_frame_based_database(tmp_path, _selection())
    assert error.value.__suppress_context__


@pytest.mark.usefixtures("uncached")
@pytest.mark.parametrize("both_selected", [True, False])
def test_document_from_another_series_stops_the_selection(tmp_path, both_selected):
    # 1.2.4's folder holds a copy of 1.2.3's document.
    for uid in ("1.2.3", "1.2.4"):
        path = tmp_path / f"patient_P123/MV_IMAGES/img_{uid}/_Frame.xml"
        path.parent.mkdir(parents=True)
        path.write_text(_XML, encoding="utf-8")
    other = _selection().assign(DICOM_UID="1.2.4")
    table = pd.concat([_selection(), other]) if both_selected else other
    with pytest.raises(ValueError, match="^An iView frame XML belongs to another"):
        _frames.xml_frame_based_database(tmp_path, table)


@pytest.mark.usefixtures("uncached")
@pytest.mark.parametrize(
    "before, after",
    [
        ("<DeltaMs>10<", "<DeltaMs>SYNTHETIC-PRIVATE<"),
        ("<DeltaMs>10<", "<DeltaMs>100000000000000000<"),
        ("<DeltaMs>10<", "<DeltaMs>1234567890123456789012345<"),
        ("DeltaMs>", "PRIVATE>"),
        ("DicomUID>", "PRIVATE>"),
        ("Frames>", "PRIVATE>"),
    ],
)
def test_unexpected_xml_content_is_not_quoted(tmp_path, before, after):
    _frame_path(tmp_path).write_text(_XML.replace(before, after), encoding="utf-8")
    with pytest.raises(ValueError, match="^Unexpected content in iView") as error:
        _frames.xml_frame_based_database(tmp_path, _selection())
    assert error.value.__suppress_context__


@pytest.mark.parametrize("directory", [True, False])
def test_frame_must_be_an_existing_regular_file(tmp_path, directory):
    if directory:
        (tmp_path / "_Frame.xml").mkdir()
    with pytest.raises(ValueError, match="database directory"):
        _frames._safe_iview_xml_path(tmp_path, "_Frame.xml")


@pytest.mark.usefixtures("uncached")
def test_two_patients_with_one_series_uid_stop_the_selection(tmp_path):
    for patient in ("P123", "P456"):
        path = tmp_path / f"patient_{patient}/MV_IMAGES/img_1.2.3/_Frame.xml"
        path.parent.mkdir(parents=True)
        path.write_text(_XML, encoding="utf-8")
    table = pd.concat([_selection(), _selection().assign(patient_id="P456")])
    with pytest.raises(ValueError, match="^Two selected iView series have the same"):
        _frames.xml_frame_based_database(tmp_path, table)


@pytest.mark.usefixtures("uncached")
@pytest.mark.parametrize("depth", [300, 1000, 5000])
def test_deeply_nested_xml_has_a_generic_error(tmp_path, depth):
    _frame_path(tmp_path).write_text("<a>" * depth + "</a>" * depth, encoding="utf-8")
    with pytest.raises(ValueError, match="iView frame XML$"):
        _frames.xml_frame_based_database(tmp_path, _selection())
