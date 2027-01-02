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


def select_deliveries(label, available, *, patient_id, key, select_only=True):
    """Choose deliveries without losing part of a selection.

    The available deliveries are found again on every rerun. Streamlit drops
    a selected option that is no longer available without saying so, which
    would leave fewer monitor units in the comparison. The selection is
    therefore also kept outside the widget, per patient and per ``key``. If
    any selected delivery has gone, the widget is emptied and an error is
    shown until the user changes the selection.

    Parameters
    ----------
    label : str
        The widget label.
    available : sequence of str or int
        The timestamps or field identifiers that are available now.
    patient_id : str
        The patient that the deliveries belong to.
    key : str
        The widget key, which differs between the reference and evaluation.
    select_only : bool, optional
        Start with a delivery selected if it is the only one available.

    Returns
    -------
    list
        The selected items. Empty if a selected delivery has gone.
    """
    intended = st.session_state.setdefault(f"{key}_intended", {})

    def confirm_selection():
        intended[patient_id] = list(st.session_state[key])

    missing = [item for item in intended.get(patient_id, ()) if item not in available]
    if missing:
        st.session_state[key] = []
        st.error(
            f"{len(missing)} of the {len(intended[patient_id])} selected "
            "deliveries can no longer be found, so the whole selection was "
            "cleared. Restore the missing delivery, or choose another complete "
            "record of the fraction, then select every part again."
        )

    selected = st.multiselect(
        label,
        available,
        # Streamlit warns about a default beside a value set just above.
        default=(
            available if select_only and len(available) == 1 and not missing else None
        ),
        key=key,
        on_change=confirm_selection,
    )

    if not missing:
        intended[patient_id] = list(selected)

    return selected


def filter_patient_names(patient_names):
    patient_names = list(set(patient_names))

    if len(patient_names) == 1:
        patient_name = patient_names[0]
    elif len(patient_names) == 0:
        patient_name = ""
    else:
        patient_name = f"Multiple Names Found: f{', '.join(patient_names)}"

    return patient_name
