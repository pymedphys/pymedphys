# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Large untrusted iView XML exports must be rejected before parsing."""

from unittest.mock import Mock, mock_open

from pymedphys._imports import pytest

pytest.importorskip("streamlit")
pytest.importorskip("xmltodict")

from pymedphys._experimental.streamlit.apps import iviewdb  # noqa: E402


def test_iview_xml_reader_parses_small_xml(tmp_path, monkeypatch):
    monkeypatch.setattr(iviewdb, "MAX_XML_BYTES", 64)
    xml = tmp_path / "small.xml"
    xml.write_text("<study><id>test</id></study>", encoding="utf-8")
    assert iviewdb.read_iview_xml(xml) == {"study": {"id": "test"}}


def test_iview_xml_reader_checks_the_limit_before_parsing(monkeypatch):
    monkeypatch.setattr(iviewdb, "MAX_XML_BYTES", 4)
    source = mock_open(read_data=b"<x/> ")
    parser = Mock()
    monkeypatch.setattr(iviewdb, "open", source, raising=False)
    monkeypatch.setattr(iviewdb.xmltodict, "parse", parser)
    with pytest.raises(ValueError, match="permitted size"):
        iviewdb.read_iview_xml("oversize.xml")
    source.return_value.read.assert_called_once_with(5)
    parser.assert_not_called()


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16", "ISO-8859-1"])
def test_preview_decodes_nested_xml_at_exact_limit(tmp_path, monkeypatch, encoding):
    content = f'<?xml version="1.0" encoding="{encoding}"?><study><label>café</label></study>'.encode(
        encoding
    )
    xml = tmp_path / "metadata.xml"
    xml.write_bytes(content)
    monkeypatch.setattr(iviewdb, "MAX_XML_BYTES", len(content))
    ui = Mock()
    monkeypatch.setattr(iviewdb, "st", ui)
    iviewdb.display_iview_xml(tmp_path, xml.name)
    ui.write.assert_called_once_with({"study": {"label": "café"}})
    ui.error.assert_not_called()


def test_preview_rejects_undeclared_non_utf8(tmp_path, monkeypatch):
    xml = tmp_path / "metadata.xml"
    xml.write_bytes("<label>café</label>".encode("cp1252"))
    ui = Mock()
    monkeypatch.setattr(iviewdb, "st", ui)
    iviewdb.display_iview_xml(tmp_path, xml.name)
    ui.error.assert_called_once()
    ui.write.assert_not_called()
