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


import collections

from pymedphys._imports import pandas as pd
from pymedphys._imports import streamlit as st

from pymedphys._streamlit.utilities import misc


def label_recordings(raw_timestamps, paths, timestamp_format):
    """Give each recording its own label, newest first.

    The label is the recording's date and time. Recordings from the same
    second also show their path, so that one can't stand in for another.
    """
    timestamps = [
        timestamp.strftime("%Y-%m-%d %H:%M:%S")
        for timestamp in pd.to_datetime(raw_timestamps, format=timestamp_format)
    ]
    count = collections.Counter(timestamps)
    recordings = {
        timestamp if count[timestamp] == 1 else f"{timestamp} ({path})": path
        for timestamp, path in zip(timestamps, paths)
    }
    return dict(sorted(recordings.items(), reverse=True))


def select_recordings(
    label, recordings, *, patient_id, key, noun="recording", select_only=True
):
    """Choose delivery recordings without changing a selection unnoticed.

    The available recordings are found again on every rerun. Streamlit drops
    a selected option that is no longer available without saying so, and keeps
    an option with the same label when the patient changes. Either could
    change the monitor units in a comparison. The confirmed selection is
    therefore also kept outside the widget for each patient, as the path of
    each recording. If a selected path has gone, the whole selection is
    cleared and an error stays until the user chooses again. Returning to a
    patient restores their complete selection.

    Parameters
    ----------
    label : str
        The widget label.
    recordings : dict
        The path of each recording that is available now, by its label. For
        Mosaiq fields, the field identifier is both.
    patient_id : str
        The patient that the recordings belong to.
    key : str
        The widget key, which differs between the reference and evaluation.
    noun : str, optional
        What the error calls one of the recordings.
    select_only : bool, optional
        Start with a recording selected if it is the only one available.
        See also ``misc.take_new_default``.

    Returns
    -------
    list
        The labels of the selected recordings. Empty if the selection
        no longer matches the list.
    """
    state = st.session_state.setdefault(
        f"{key}_confirmed", {"paths": {}, "lost": set()}
    )
    confirmed, lost = state["paths"], state["lost"]
    labels = {path: item for item, path in recordings.items()}

    def confirm_selection():
        chosen = st.session_state[key]
        # The browser can still show a label that has since changed.
        if any(item not in recordings for item in chosen):
            confirmed[patient_id] = []
            lost.add(patient_id)
            return
        confirmed[patient_id] = [recordings[item] for item in chosen]
        lost.discard(patient_id)

    # Record an empty choice too. Otherwise a file that goes later could leave
    # one recording, which would be selected although nobody chose it.
    if patient_id not in confirmed and recordings:
        confirmed[patient_id] = []
        if select_only and len(recordings) == 1:
            confirmed[patient_id] = list(labels)
            misc.note_new_default()

    if any(path not in labels for path in confirmed.get(patient_id, ())):
        lost.add(patient_id)
    if patient_id in lost:
        confirmed[patient_id] = []
        st.error(
            f"The {noun} selection no longer matches the current list, so the "
            "whole selection was cleared. Check the list and choose every part "
            "of the fraction again. "
            "If a part is missing, restore it or choose another complete record."
        )

    if not recordings:
        return []

    # The widget differs from the confirmed selection after a loss, a change of
    # patient, or a new label, and when the widget wasn't shown last time.
    selected = [labels[path] for path in confirmed.get(patient_id, ())]
    if st.session_state.get(key) != selected:
        st.session_state[key] = selected

    return st.multiselect(label, list(recordings), key=key, on_change=confirm_selection)


def warn_of_different_patients(reference_results, evaluation_results):
    """Show when each side belongs to a different patient.

    The patient ID of the evaluation follows the reference until the user types
    another one. A difference isn't refused, as a delivery can be recorded
    under another ID on purpose.
    """
    reference_id, evaluation_id = (
        str(results.get("patient_id") or "").strip()
        for results in (reference_results, evaluation_results)
    )
    if reference_id and evaluation_id and reference_id != evaluation_id:
        st.warning(
            f"The reference has patient ID `{reference_id}`, but the evaluation "
            f"has patient ID `{evaluation_id}`. Check that this is intended "
            "before running the calculation. The report shows only the "
            "reference's patient ID."
        )


def filter_patient_names(patient_names):
    patient_names = list(set(patient_names))

    if len(patient_names) == 1:
        patient_name = patient_names[0]
    elif len(patient_names) == 0:
        patient_name = ""
    else:
        patient_name = f"Multiple Names Found: f{', '.join(patient_names)}"

    return patient_name
