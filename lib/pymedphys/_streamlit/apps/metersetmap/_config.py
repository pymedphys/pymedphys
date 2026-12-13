# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2020-2021 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import hashlib
import math
import pathlib
import tomllib

from pymedphys._imports import streamlit as st

import pymedphys
from pymedphys import _config as pmp_config
from pymedphys._gamma.calculate import legacy_option_hint
from pymedphys._streamlit.utilities import config as st_config

HERE = pathlib.Path(__file__).parent


def config_on_disk():
    return None


def config_in_current_directory():
    return HERE


def download_demo_files():
    return _extract_demo(pathlib.Path.cwd())


@st.cache_data
def _extract_demo(cwd):
    pymedphys.zip_data_paths("metersetmap-gui-e2e-data.zip", extract_directory=cwd)

    return cwd.joinpath("pymedphys-gui-demo")


CONFIG_OPTIONS = {
    "Config on Disk": config_on_disk,
    "File Upload/Download Only": config_in_current_directory,
    "Demo Data": download_demo_files,
}


# Unedited config.toml from Zenodo record 4579973. User-selected extraction
# directories retain existing files even when a new ZIP is registered.
_LEGACY_DEMO_SHA256 = "8b4d0247a93c0adddac478beedbde423777f0b63625bdbd75b09dd11f4cb85b7"


def _demo_config(path):
    content = (path / "config.toml").read_bytes()
    if hashlib.sha256(content).hexdigest() != _LEGACY_DEMO_SHA256:
        # Honour edits and redirects on every rerun, including invalid tables.
        return pmp_config.get_config(path)

    # Parse the verified bytes. Leave the file untouched and apply exactly
    # the settings of the archived example, using the current spelling.
    config = tomllib.loads(content.decode("utf-8"))
    old = config["gamma"]
    config["gamma"] = {
        "dose_criterion_percent": old["dose_percent_threshold"],
        "distance_criterion_mm": old["distance_mm_threshold"],
        "normalisation": "local" if old["local_gamma"] else "global",
        "gamma_cap": old["max_gamma"],
        "lower_dose_cutoff_percent": old["lower_percent_dose_cutoff"],
    }
    return config


def get_config(config_mode):
    path = CONFIG_OPTIONS[config_mode]()
    if config_mode == "Demo Data":
        return _demo_config(path)

    return st_config.get_config(path)


@st.cache_data
def get_dicom_export_locations(config):
    site_directories = st_config.get_site_directories(config)
    dicom_export_locations = {
        site: directories["monaco"].parent.parent.joinpath("DCMXprtFile")
        for site, directories in site_directories.items()
    }

    return dicom_export_locations


@st.cache_data
def get_icom_live_stream_directories(config):
    icom_live_stream_directories = {}
    for site in config["site"]:
        icom_live_base_directory = pathlib.Path(site["export-directories"]["icom_live"])
        for linac in site["linac"]:
            icom_live_stream_directories[linac["name"]] = str(
                icom_live_base_directory.joinpath(linac["ip"])
            )

    return icom_live_stream_directories


@st.cache_data
def get_machine_centre_map(config):
    machine_centre_map = {}
    for site in config["site"]:
        for linac in site["linac"]:
            machine_centre_map[linac["name"]] = site["name"]

    return machine_centre_map


def _get_alias_with_fallback(site_mosaiq_config):
    try:
        return site_mosaiq_config["alias"]
    except KeyError:
        pass

    try:
        port = site_mosaiq_config["port"]
    except KeyError:
        port = 1433

    return f"{site_mosaiq_config['hostname']}:{port}"


@st.cache_data
def get_mosaiq_details(config):
    mosaiq_details = {
        site["name"]: {
            "timezone": site["mosaiq"]["timezone"],
            "server": {
                "hostname": site["mosaiq"]["hostname"],
                "port": site["mosaiq"]["port"],
                "alias": _get_alias_with_fallback(site["mosaiq"]),
            },
        }
        for site in config["site"]
    }

    return mosaiq_details


@st.cache_data
def get_default_icom_directories(config):
    default_icom_directory = config["icom"]["patient_directories"]

    return default_icom_directory


# TOML represents a subset of the library inputs. In particular there is no
# Generator in a configuration file and each report has one pair of criteria.
GAMMA_OPTIONS = {
    "dose_criterion_percent",
    "distance_criterion_mm",
    "normalisation",
    "gamma_cap",
    "normalisation_dose",
    "lower_dose_cutoff_percent",
    "search_step_fraction",
    "interpolator",
    "memory_budget_bytes",
    "random_state",
    "random_subset",
    "exclude_nan_reference",
    "skip_once_passed",
}


def _validate_search_options(options):
    for key in ("skip_once_passed", "exclude_nan_reference"):
        if key in options and not isinstance(options[key], bool):
            raise ValueError(f"Set [gamma] {key} to true or false.")

    for key in ("random_subset", "random_state", "memory_budget_bytes"):
        if key not in options:
            continue
        value = options[key]
        minimum = 1 if key == "memory_budget_bytes" else 0
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ValueError(f"Set [gamma] {key} to an integer of at least {minimum}.")

    if options.get("interpolator", "scipy") not in ("scipy", "pymedphys"):
        raise ValueError('Set [gamma] interpolator to "pymedphys" or "scipy".')

    step = options.get("search_step_fraction", 1)
    if not _finite_number(step) or not 0 < step <= 1:
        raise ValueError("Set [gamma] search_step_fraction above 0 and at most 1.")

    dose = options.get("normalisation_dose", 1)
    if not _finite_number(dose) or dose <= 0:
        raise ValueError(
            "Set [gamma] normalisation_dose to a positive, finite MU value."
        )
    if not _finite_number(options.get("lower_dose_cutoff_percent", 20)):
        raise ValueError("Set [gamma] lower_dose_cutoff_percent to a finite number.")


def _validate_gamma_options(options):
    """Check the single comparison the widgets and report can represent."""
    if not isinstance(options, dict):
        raise ValueError("Add a [gamma] table to config.toml.")

    unknown = sorted(options.keys() - GAMMA_OPTIONS)
    if unknown:
        guidance = [
            legacy_option_hint(key) or f"Remove the unsupported option {key!r}."
            for key in unknown
        ]
        raise ValueError("Update [gamma] in config.toml. " + " ".join(guidance))

    for key in ("dose_criterion_percent", "distance_criterion_mm"):
        value = options.get(key)
        if not _finite_number(value) or value <= 0:
            raise ValueError(
                f"Set [gamma] {key} to one positive, finite number. "
                "Use pymedphys.gamma in Python for multiple criteria."
            )

    # Advanced mode would otherwise silently replace an invalid value
    # with global normalisation when loading the checkbox.
    if options.get("normalisation", "global") not in ("global", "local"):
        raise ValueError('Set [gamma] normalisation to "global" or "local".')

    if "gamma_cap" in options:
        cap = options["gamma_cap"]
        if not _finite_number(cap) or cap <= 1:
            raise ValueError(
                "Set [gamma] gamma_cap to a finite number greater than 1 "
                "or omit it for an uncapped comparison."
            )

    _validate_search_options(options)


def _finite_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def get_default_gamma_options(config):
    """Return the validated [gamma] table without translating any options."""
    options = config.get("gamma")
    _validate_gamma_options(options)
    return options


@st.cache_data
def get_logfile_root_dir(config):
    logfile_root_dir = pathlib.Path(config["trf_logfiles"]["root_directory"])

    return logfile_root_dir


@st.cache_data
def get_indexed_backups_directory(config):
    logfile_root_dir = get_logfile_root_dir(config)
    indexed_backups_directory = logfile_root_dir.joinpath("diagnostics/already_indexed")

    return indexed_backups_directory


@st.cache_data
def get_indexed_trf_directory(config):
    logfile_root_dir = get_logfile_root_dir(config)
    indexed_trf_directory = logfile_root_dir.joinpath("indexed")

    return indexed_trf_directory


def get_gamma_options(config, advanced_mode):
    default_gamma_options = get_default_gamma_options(config)

    if not advanced_mode:
        return default_gamma_options

    st.sidebar.markdown(
        """
        # Gamma parameters
        """
    )
    dose_criterion_percent = st.sidebar.number_input(
        "MU criterion (%)", value=default_gamma_options["dose_criterion_percent"]
    )
    distance_criterion_mm = st.sidebar.number_input(
        "Distance criterion (mm)",
        value=default_gamma_options["distance_criterion_mm"],
    )
    local_normalisation = st.sidebar.checkbox(
        "Local normalisation",
        default_gamma_options.get("normalisation", "global") == "local",
    )
    gamma_cap = st.sidebar.number_input(
        "Gamma cap", value=default_gamma_options.get("gamma_cap")
    )

    options = {
        **default_gamma_options,
        "dose_criterion_percent": dose_criterion_percent,
        "distance_criterion_mm": distance_criterion_mm,
        "normalisation": "local" if local_normalisation else "global",
    }
    if gamma_cap is None:
        options.pop("gamma_cap", None)
    else:
        options["gamma_cap"] = gamma_cap

    _validate_gamma_options(options)
    return options
