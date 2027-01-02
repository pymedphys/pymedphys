# Copyright (C) 2027 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""iView frames from XML documents keep their own series, time, and image."""

import datetime
import pathlib
import xml.etree.ElementTree as ET

from pymedphys._imports import pytest

import pymedphys

# The private iView reader uses Streamlit for caching, pandas for frame
# tables, dbfread for the tables, and xmltodict for the frame metadata.
pytest.importorskip("xmltodict")
dbfread = pytest.importorskip("dbfread")
testing = pytest.importorskip("streamlit.testing.v1")
pd = pytest.importorskip("pandas")

NOON = datetime.datetime(2026, 1, 1, 12)
SERIES_APP = """
import streamlit as st
from pymedphys._experimental.streamlit.utilities.iview import _frames

st.session_state["table"] = _frames.xml_frame_based_database(
    st.session_state["root"], st.session_state["selection"]
)
"""
EXPORT_APP = """
import streamlit as st
from pymedphys._experimental.streamlit.utilities.iview import _dbf, ui

root = st.session_state["root"]
selection = _dbf.load_and_merge_dbfs(root, True)
selection = selection.loc[selection["DICOM_UID"] == st.session_state["uid"]]
if len(selection):
    st.session_state["table"] = ui.load_image_frame_database(
        root, selection, True, False
    )
"""


def _rows(table):
    times = [timestamp.to_pydatetime() for timestamp in table["datetime"]]
    assert [time.time() for time in times] == table["time"].tolist()
    return list(zip(times, table["filepath"], table["patient_id"]))


@pytest.mark.parametrize("frames_reversed", [False, True])
@pytest.mark.parametrize("series_reversed", [False, True])
def test_two_series_keep_their_own_frames(tmp_path, frames_reversed, series_reversed):
    # Each series has frames 10 and 20 ms after its own start.
    series = [("P1", "1.2.3", 23, NOON), ("P2", "1.2.4", 7, NOON.replace(hour=13))]
    expected = []
    for patient, uid, sequence, start in series:
        frames = []
        for offset in (10, 20):
            number = sequence + offset // 20
            frames.append(
                f"<Frame><Seq>{number}</Seq><DeltaMs>{offset}</DeltaMs></Frame>"
            )
            folder = f"patient_{patient}/MV_IMAGES/img_{uid}"
            time = start.replace(microsecond=offset * 1000)
            expected.append((time, f"{folder}/{number:05d}.{uid}.jpg", patient))
        path = tmp_path / folder / "_Frame.xml"
        path.parent.mkdir(parents=True)
        path.write_text(
            f"<ProjectionSet><Image><DicomUID>{uid}</DicomUID></Image><Frames>"
            + "".join(frames[::-1] if frames_reversed else frames)
            + "</Frames></ProjectionSet>",
            encoding="utf-8",
        )
    selection = pd.DataFrame(
        [
            {"patient_id": patient, "DICOM_UID": uid, "datetime": pd.Timestamp(start)}
            for patient, uid, _, start in series
        ]
    ).assign(machine_id="A", treatment="T", port="B", PIMG_DBID=1)
    selection = selection.assign(LAST_NAME="Synthetic", FIRST_NAME="Test")

    app = testing.AppTest.from_string(SERIES_APP, default_timeout=45)
    app.session_state["root"] = tmp_path
    app.session_state["selection"] = selection[::-1] if series_reversed else selection
    app.run()

    assert not app.exception
    # The latest frame comes first.
    assert _rows(app.session_state["table"]) == sorted(expected, reverse=True)


@pytest.mark.slow
def test_native_export_with_xml_frames():
    """A phantom series that iView exported, from Zenodo record 3593492.

    The expected times and names come from the export with other readers.
    """
    paths = pymedphys.zip_data_paths("iviewDB_examples.zip")
    (document,) = [path for path in map(pathlib.Path, paths) if path.suffix == ".xml"]
    root = document.parents[3]
    assert not (root / "FRAME.DBF").exists()
    parsed = ET.parse(document).getroot()
    uid = parsed.findtext("Image/DicomUID")
    (image,) = [
        row for row in dbfread.DBF(root / "PATIMG.DBF") if row["DICOM_UID"] == uid
    ]
    # IMG_TIME holds hours, minutes, seconds, and milliseconds.
    start = datetime.datetime.strptime(
        f"{image['IMG_DATE']}{image['IMG_TIME']}000", "%Y%m%d%H%M%S%f"
    )
    folder = document.parent.relative_to(root).as_posix()
    expected = [
        (
            start + datetime.timedelta(milliseconds=int(frame.findtext("DeltaMs"))),
            f"{folder}/{int(frame.findtext('Seq')):05d}.{uid}.jpg",
            "WL Arc",
        )
        for frame in parsed.iter("Frame")
    ]
    assert len(expected) == 157

    app = testing.AppTest.from_string(EXPORT_APP, default_timeout=60)
    app.session_state["root"], app.session_state["uid"] = root, uid
    app.run()
    app.selectbox[0].set_value(start.date()).run()

    assert not app.exception
    rows = _rows(app.session_state["table"])
    assert rows == sorted(expected, reverse=True)
    # The public example keeps only the first image.
    assert [name for _, name, _ in rows if (root / name).exists()] == [rows[-1][1]]
