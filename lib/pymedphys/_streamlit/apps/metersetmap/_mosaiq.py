# Copyright (C) 2020 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from pymedphys._imports import streamlit as st

import pymedphys._mosaiq.credentials as _pp_msq_credentials
from pymedphys._mosaiq import helpers as msq_helpers
from pymedphys._streamlit.apps.metersetmap import _config, _deliveries, _utilities
from pymedphys._streamlit.utilities import misc as st_misc
from pymedphys._streamlit.utilities import mosaiq as st_mosaiq


# Patient data must be obtained for the current connection and session.
def get_patient_fields(connection, patient_id):
    return msq_helpers.get_patient_fields(connection, patient_id)


def get_patient_name(connection, patient_id):
    return msq_helpers.get_patient_name(connection, patient_id)


def mosaiq_input_method(config, patient_id="", key_namespace="", site=None, **_):
    mosaiq_details = _config.get_mosaiq_details(config)

    mosaiq_site = st_misc.site_picker(
        config, "Mosaiq Site", default=site, key=f"{key_namespace}_mosaiq_site"
    )

    server = mosaiq_details[mosaiq_site]["server"]
    alias = server["alias"]
    st.write(f"Using Mosaiq: `{alias}`")

    sql_user = _pp_msq_credentials.get_username(
        hostname=server["hostname"], port=server["port"]
    )
    st.write(f"Mosaiq SQL login being used: `{sql_user}`")

    patient_id_key = f"{key_namespace}_patient_id"
    st_misc.follow_default(patient_id_key, patient_id)
    patient_id = st.text_input("Patient ID", key=patient_id_key)
    st.write(patient_id)
    if not patient_id:
        return {}

    # Fast reruns can overlap even in one browser session. Keep the
    # connection exclusive until the last delivery query has finished.
    with st_mosaiq.get_uncached_mosaiq_connection(**server) as connection:
        return _select_fields(connection, mosaiq_site, patient_id, key_namespace)


def _select_fields(connection, mosaiq_site, patient_id, key_namespace):

    patient_name = get_patient_name(connection, patient_id)

    st.write(f"Patient Name: `{patient_name}`")

    patient_fields = get_patient_fields(connection, patient_id)

    st.write(
        """
        #### Mosaiq patient fields
        """
    )

    patient_fields = patient_fields[patient_fields["monitor_units"] != 0]
    st.write(patient_fields)

    field_ids = patient_fields["field_id"]
    field_ids = field_ids.values.tolist()

    selected_field_ids = _utilities.select_recordings(
        "Select Mosaiq field id(s)",
        {field_id: field_id for field_id in field_ids},
        patient_id=patient_id,
        key=f"{key_namespace}_mosaiq_field_id",
        noun="field",
        select_only=False,
    )

    connection_and_field_ids = [
        (connection, field_id) for field_id in selected_field_ids
    ]
    deliveries = _deliveries.cached_deliveries_loading(
        connection_and_field_ids, _deliveries.delivery_from_mosaiq
    )
    identifier = f"{mosaiq_site} Mosaiq ({', '.join([str(field_id) for field_id in selected_field_ids])})"

    return {
        "site": mosaiq_site,
        "patient_id": patient_id,
        "patient_name": patient_name,
        "data_paths": [],
        "identifier": identifier,
        "deliveries": deliveries,
    }
