# Copyright (C) 2026 Matthew Jennings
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


"""Check that every load runs its delivery converter with the given inputs."""

from unittest.mock import Mock, call

import pytest

from pymedphys._streamlit.apps.metersetmap import _deliveries


@pytest.mark.parametrize(
    "load, converter, args",
    [
        (_deliveries.delivery_from_trf, "_from_pandas", ("synthetic-table",)),
        (_deliveries.delivery_from_icom, "from_icom", (b"synthetic-icom",)),
        (_deliveries.delivery_from_tel, "from_monaco", ("synthetic.TEL",)),
        (_deliveries.delivery_from_mosaiq, "from_mosaiq", (object(), 17)),
    ],
)
def test_delivery_loader_recomputes_each_request(monkeypatch, load, converter, args):
    # Streamlit may return a new object on a cache hit. Count calls and
    # change the result each time the converter actually runs.
    delivery = Mock()
    convert = getattr(delivery, converter)
    convert.side_effect = [100, 105]
    monkeypatch.setattr(_deliveries.pymedphys, "Delivery", delivery)
    source = args[0] if len(args) == 1 else args

    assert load(source) == 100
    assert load(source) == 105
    assert convert.call_args_list == [call(*args), call(*args)]
