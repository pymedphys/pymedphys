# pylint: disable = pointless-statement, pointless-string-statement
# pylint: disable = no-value-for-parameter, expression-not-assigned
# pylint: disable = too-many-lines, redefined-outer-name

import os
import pathlib
from typing import List, Optional, TypedDict

from pymedphys._imports import streamlit as st

from pymedphys._monaco import patient as mnc_patient

from . import exceptions, misc


class TelFilePickerResults(TypedDict, total=False):
    patient_id: str
    patient_name: str
    monaco_site: str
    monaco_directory: pathlib.Path
    selected_monaco_plan: Optional[str]
    tel_paths: List[pathlib.Path]


def monaco_tel_files_picker(
    config: dict,
    patient_id: str = "",
    key_namespace: str = "",
    advanced_mode: bool = False,
    site: Optional[str] = None,
    plan_selection_text: str = "",
) -> TelFilePickerResults:
    """A Streamlit widget for selecting a Monaco plan tel file.

    Parameters
    ----------
    config : dict
        The user's configuration
    patient_id : str, optional
        A patient ID to default to, by default ""
    key_namespace : str, optional
        A string to prepend to all Streamlit widget keys, by default ""
    advanced_mode : bool, optional
        Whether or not to display information and options intended for
        advanced users, by default False
    site : str, optional
        A site to default to, by default None
    plan_selection_text : str, optional
        Text to display to the user before the plan selection radio
        button, by default ""

    Returns
    -------
    results : TelFilePickerResults (dict)

    """
    (
        monaco_site,
        monaco_directory,
        patient_id,
        plan_directory,
        patient_directory,
    ) = monaco_patient_directory_picker(
        config, patient_id, key_namespace, advanced_mode, site
    )

    patient_name = read_monaco_patient_name(str(patient_directory))

    st.write(f"Patient Name: `{patient_name}`")

    try:
        paths = sorted(
            plan_directory.glob("**/*tel.1"), key=os.path.getmtime, reverse=True
        )
    except OSError:
        st.error("Unable to list Monaco plans. Check the selected site and access.")
        st.stop()

    plans = {str(path.relative_to(plan_directory)): path for path in paths}
    if not plans:
        st.write(exceptions.NoRecordsFound("No Monaco plans found for this ID"))
        return {"patient_id": patient_id}

    if plan_selection_text != "":
        st.write(plan_selection_text)

    plans_key = f"{key_namespace}_monaco_plans"
    misc.follow_default(plans_key, next(iter(plans)), basis=str(patient_directory))
    if st.session_state[plans_key] not in plans:
        # Streamlit would select the newest plan without saying so.
        st.session_state[plans_key] = None
        st.error(
            "The Monaco plan that was selected is no longer in the patient's "
            "folder. Check the list and select a plan again."
        )
    selected_monaco_plan = st.radio(
        "Select a Monaco plan", list(plans), index=None, key=plans_key
    )

    tel_paths = []

    if selected_monaco_plan is not None:
        # Check and return the same resolved file from the choices shown.
        try:
            selected = plans[selected_monaco_plan].resolve(strict=True)
            if (
                not selected.is_relative_to(plan_directory.resolve(strict=True))
                or not selected.is_file()
                or selected.stat().st_nlink > 1
            ):
                raise ValueError("Unsafe Monaco plan file")
        except (KeyError, OSError, RuntimeError, ValueError):
            st.error("Select a regular file inside the Monaco plan folder.")
            st.stop()
        tel_paths.append(selected)

    return {
        "monaco_site": monaco_site,
        "monaco_directory": monaco_directory.resolve(),
        "patient_id": patient_id,
        "patient_name": patient_name,
        "selected_monaco_plan": selected_monaco_plan,
        "tel_paths": tel_paths,
    }


def monaco_patient_directory_picker(
    config, patient_id="", key_namespace="", advanced_mode=False, site=None
):
    monaco_site, monaco_directory = misc.get_site_and_directory(
        config,
        "Monaco Plan Location",
        "monaco",
        default=site,
        key=f"{key_namespace}_monaco_site",
    )

    if advanced_mode:
        st.write(monaco_directory)

    patient_id_key = f"{key_namespace}_patient_id"
    misc.follow_default(patient_id_key, patient_id)
    patient_id = st.text_input("Patient ID", key=patient_id_key)
    if advanced_mode:
        st.write(patient_id)

    if patient_id == "":
        st.stop()

    try:
        plan_directories = find_monaco_patient_plans(monaco_directory, patient_id)
    except (OSError, RuntimeError):
        st.error(
            "Unable to read the Monaco location. Check the selected site and access."
        )
        st.stop()
    if not plan_directories:
        st.write(
            exceptions.NoRecordsFound("No Monaco plan directories found for this ID")
        )
        st.stop()
    if len(plan_directories) > 1:
        st.error(
            "More than one plan directory matches this ID. Check the selected site."
        )
        st.stop()

    plan_directory = plan_directories[0]
    patient_directory = pathlib.Path(plan_directory).parent

    return monaco_site, monaco_directory, patient_id, plan_directory, patient_directory


def find_monaco_patient_plans(monaco_directory, patient_id):
    """Return plan folders for the exact Monaco patient ID, never a glob."""
    root = pathlib.Path(monaco_directory)
    suffix = os.path.normcase(f"~{patient_id}")
    return sorted(
        folder / "plan"
        for folder in root.iterdir()
        if os.path.normcase(folder.name).endswith(suffix)
        and _ordinary_directory(folder)
        and _ordinary_directory(folder / "plan")
    )


def _ordinary_directory(path):
    return not path.is_symlink() and not path.is_junction() and path.is_dir()


def read_monaco_patient_name(monaco_patient_directory):
    """Check the demographic file again each time the picker displays a name."""
    return mnc_patient.read_patient_name(monaco_patient_directory)
