# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings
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


import base64
import functools
import os
import pathlib
import subprocess
import sys
from datetime import datetime

from pymedphys._imports import imageio
from pymedphys._imports import numpy as np
from pymedphys._imports import pandas as pd
from pymedphys._imports import plt
from pymedphys._imports import streamlit as st
from pymedphys._imports import timeago

import pymedphys
from pymedphys._streamlit.utilities import exceptions as _exceptions
from pymedphys._streamlit.utilities import misc as st_misc

from . import _config, _dicom, _icom, _monaco, _mosaiq, _trf

DATA_OPTION_LABELS = {
    "monaco": "Monaco tel.1 filepath",
    "dicom": "DICOM RTPlan file upload",
    "icom": "iCOM record timestamp",
    "trf": "Linac Backup `.trf` filepath",
    "mosaiq": "Mosaiq SQL query",
}

LEAF_PAIR_WIDTHS = (10,) + (5,) * 78 + (10,)
MAX_LEAF_GAP = 410
GRID_SPACING = 1


def sidebar_overview():
    overview_placeholder = st.sidebar.empty()

    def set_overview_data(patient_id, patient_name, total_mu):
        overview_placeholder.markdown(
            f"Patient ID: `{patient_id}`\n\n"
            f"Patient Name: `{patient_name}`\n\n"
            f"Total MU: `{total_mu}`"
        )

    return set_overview_data


def get_most_recent_file_and_print(linac_id, filepaths):
    if not isinstance(filepaths, list):
        raise ValueError("Filepaths needs to be a list")

    try:
        latest_filepath = max(filepaths, key=os.path.getmtime)
    except ValueError:
        st.sidebar.markdown(f"{linac_id}: `Never`")
        return

    most_recent = datetime.fromtimestamp(os.path.getmtime(latest_filepath))
    now = datetime.now()

    if most_recent > now:
        most_recent = now

    human_readable = timeago.format(most_recent, now)

    st.sidebar.markdown(f"{linac_id}: `{human_readable}`")


def icom_status(linac_id, icom_directory):
    filepaths = list(pathlib.Path(icom_directory).glob("*.txt"))
    get_most_recent_file_and_print(linac_id, filepaths)


def trf_status(linac_id, backup_directory):
    directory = pathlib.Path(backup_directory).joinpath(linac_id)
    filepaths = list(directory.glob("*.zip"))
    get_most_recent_file_and_print(linac_id, filepaths)


def show_status_indicators(config):
    if st.sidebar.button("Check status of iCOM and backups"):
        try:
            linac_icom_live_stream_directories = (
                _config.get_icom_live_stream_directories(config)
            )
            linac_indexed_backups_directory = _config.get_indexed_backups_directory(
                config
            )
        except KeyError:
            st.sidebar.write(
                _exceptions.ConfigMissing(
                    "iCOM and/or TRF backup configuration is missing. "
                    "Unable to show status."
                )
            )

            return

        linac_ids = list(linac_icom_live_stream_directories.keys())

        st.sidebar.markdown(
            """
            ## Last recorded iCOM stream
            """
        )

        for linac_id, icom_directory in linac_icom_live_stream_directories.items():
            icom_status(linac_id, icom_directory)

        st.sidebar.markdown(
            """
            ## Last indexed backup
            """
        )

        for linac_id in linac_ids:
            trf_status(linac_id, linac_indexed_backups_directory)


def display_deliveries(deliveries):
    if not deliveries:
        return 0

    st.write(
        """
        #### Overview of selected deliveries
        """
    )

    data = []
    for delivery in deliveries:
        num_control_points = len(delivery.mu)

        if num_control_points != 0:
            total_mu = delivery.mu[-1]
        else:
            total_mu = 0

        data.append([total_mu, num_control_points])

    columns = ["MU", "Number of Data Points"]
    df = pd.DataFrame(data=data, columns=columns)
    st.write(df)

    total_mu = round(df["MU"].sum(), 1)

    st.write(f"Total MU: `{total_mu}`")

    return total_mu


def get_input_data_ui(
    overview_updater_map,
    data_method_map,
    default_method,
    key_namespace,
    advanced_mode,
    **previous_results,
):
    if advanced_mode:
        data_method_options = list(data_method_map.keys())
        data_method = st.selectbox(
            "Data Input Method",
            data_method_options,
            index=data_method_options.index(default_method),
        )

    else:
        data_method = default_method

    results = data_method_map[data_method](  # type: ignore
        key_namespace=key_namespace,
        advanced_mode=advanced_mode,
        **previous_results,
    )

    try:
        total_mu = round(display_deliveries(results["deliveries"]), 1)
    except KeyError:
        total_mu = 0

    try:
        patient_id = results["patient_id"]
    except KeyError:
        patient_id = ""

    try:
        patient_name = results["patient_name"]
    except KeyError:
        patient_name = ""

    overview_updater_map[key_namespace](patient_id, patient_name, total_mu)

    return results


def gamma_description(settings):
    """Identify the MU and distance criteria and the lower MU cutoff."""
    return (
        f"{settings.normalisation.capitalize()} Gamma "
        f"({settings.dose_criterion_percent:g}% MU / "
        f"{settings.distance_criterion_mm:g} mm, "
        f"{settings.lower_dose_cutoff_percent:g}% MU cutoff)"
    )


def gamma_statistics(gamma_result):
    """Describe the analysed points, including any limits on reported values."""
    counts = gamma_result.counts
    if not counts.analysed:
        return "No points analysed"

    passed = (
        f"Passed {counts.percent_passed:.2f}% "
        f"({counts.passed} of {counts.analysed} analysed points)"
    )
    if gamma_result.settings.skip_once_passed:
        return passed

    values = gamma_result.values
    valid_gamma = values[~np.isnan(values)]
    return (
        f"{passed}\nReported gamma mean {np.mean(valid_gamma):.2f} | "
        f"Reported gamma maximum {np.max(valid_gamma):.2f}"
    )


def gamma_summary(gamma_result):
    """Use the same settings and counts on screen and in the saved reports."""
    settings = gamma_result.settings
    cap = (
        "No gamma cap"
        if settings.gamma_cap is None
        else f"Gamma capped at {settings.gamma_cap:g}"
    )
    lines = [
        gamma_description(settings),
        gamma_statistics(gamma_result),
        f"Cutoff {settings.lower_dose_cutoff:g} MU "
        f"({settings.lower_dose_cutoff_percent:g}% of {settings.normalisation_dose:g} MU) "
        f"| {settings.eligible} eligible points | {cap}",
    ]
    if settings.random_subset is not None:
        sampling = f"Random subset requested {settings.random_subset}"
        if settings.random_seed is not None:
            sampling += f" (seed {settings.random_seed})"
        lines.append(sampling)
    if settings.skip_once_passed:
        lines.append("Early stopping gives upper bounds for passing points.")
    return "\n".join(lines)


def plot_gamma_hist(gamma_result):
    values = gamma_result.values
    valid_gamma = values[~np.isnan(values)]

    if valid_gamma.size:
        plt.hist(valid_gamma, 50, density=True)
    plt.title(gamma_summary(gamma_result), fontsize=10)


def plot_and_save_results(
    reference_metersetmap,
    evaluation_metersetmap,
    gamma_result,
    png_record_directory,
    header_text="",
    footer_text="",
):
    gamma = gamma_result.values
    reference_filepath = png_record_directory.joinpath("reference.png")
    evaluation_filepath = png_record_directory.joinpath("evaluation.png")
    diff_filepath = png_record_directory.joinpath("diff.png")
    gamma_filepath = png_record_directory.joinpath("gamma.png")

    reference_values = reference_metersetmap.values
    evaluation_metersetmap = evaluation_metersetmap.reorder_like(reference_metersetmap)
    evaluation_values = evaluation_metersetmap.values
    diff = evaluation_values - reference_values

    largest_metersetmap = np.max([np.max(evaluation_values), np.max(reference_values)])
    largest_diff = np.max(np.abs(diff))

    imageio.imwrite(
        reference_filepath,
        st_misc.normalize_and_convert_to_uint8(
            reference_values, vmin=0, vmax=largest_metersetmap
        ),
    )
    imageio.imwrite(
        evaluation_filepath,
        st_misc.normalize_and_convert_to_uint8(
            evaluation_values, vmin=0, vmax=largest_metersetmap
        ),
    )
    imageio.imwrite(
        diff_filepath,
        st_misc.normalize_and_convert_to_uint8(
            diff, vmin=-largest_diff, vmax=largest_diff
        ),
    )
    # Gamma is NaN at the reference points that were not analysed. They are
    # written as 0, the same pixel value as a gamma of 0, whereas the gamma
    # plot in the report leaves them blank.
    imageio.imwrite(
        gamma_filepath,
        st_misc.normalize_and_convert_to_uint8(gamma, vmin=0, vmax=2),
    )

    widths = [1, 1]
    heights = [0.5, 1, 1, 1, 0.4]
    gs_kw = dict(width_ratios=widths, height_ratios=heights)

    fig, axs = plt.subplots(5, 2, figsize=(10, 16), gridspec_kw=gs_kw)
    gs = axs[0, 0].get_gridspec()

    for ax in axs[0, 0:]:
        ax.remove()

    for ax in axs[1, 0:]:
        ax.remove()

    for ax in axs[4, 0:]:
        ax.remove()

    ax_header = fig.add_subplot(gs[0, :])
    ax_hist = fig.add_subplot(gs[1, :])
    ax_footer = fig.add_subplot(gs[4, :])

    ax_header.axis("off")
    ax_footer.axis("off")

    ax_header.text(0, 0, header_text, ha="left", wrap=True, fontsize=21)
    ax_footer.text(0, 1, footer_text, ha="left", va="top", wrap=True, fontsize=6)

    plt.sca(axs[2, 0])
    pymedphys.metersetmap.display(
        reference_metersetmap, vmin=0, vmax=largest_metersetmap
    )
    axs[2, 0].set_title("Reference MetersetMap")

    plt.sca(axs[2, 1])
    pymedphys.metersetmap.display(
        evaluation_metersetmap, vmin=0, vmax=largest_metersetmap
    )
    axs[2, 1].set_title("Evaluation MetersetMap")

    plt.sca(axs[3, 0])
    diff_grid = reference_metersetmap.with_values(diff)
    pymedphys.metersetmap.display(
        diff_grid, cmap="seismic", vmin=-largest_diff, vmax=largest_diff
    )
    plt.title("Evaluation - Reference")

    plt.sca(axs[3, 1])
    pymedphys.metersetmap.display(gamma_result, cmap="coolwarm", vmin=0, vmax=2)
    plt.title(gamma_description(gamma_result.settings))

    plt.sca(ax_hist)
    plot_gamma_hist(gamma_result)

    return fig


def calculate_metersetmap(delivery):
    return _cached_metersetmap(delivery, MAX_LEAF_GAP, GRID_SPACING, LEAF_PAIR_WIDTHS)


@st.cache_data
def _cached_metersetmap(delivery, max_leaf_gap, spacing, leaf_pair_widths):
    # Let Streamlit walk the entire delivery tuple. Python's hash alone
    # can be identical for fields that differ by a millimetre.
    return delivery.metersetmap_grid(
        max_leaf_gap=max_leaf_gap, spacing=spacing, leaf_pair_widths=leaf_pair_widths
    )


def calculate_batch_metersetmap(deliveries):
    first = calculate_metersetmap(deliveries[0])
    if len(deliveries) == 1:
        return first

    total = first.values.copy()
    for delivery in deliveries[1:]:
        total += calculate_metersetmap(delivery).reorder_like(first).values

    return first.with_values(total)


def _grid_key(grid):
    # Streamlit samples large arrays. A single changed pixel can matter.
    return (
        grid.coordinate_system,
        tuple((name, coord.tobytes()) for name, coord in grid.coords.items()),
        tuple(grid.fixed_coords.items()),
        grid.dtype.str,
        grid.values.tobytes(),
    )


@st.cache_data(hash_funcs={pymedphys.Grid: _grid_key})
def calculate_gamma(reference_metersetmap, evaluation_metersetmap, gamma_options):
    return pymedphys.gamma(
        reference_metersetmap, evaluation_metersetmap, **gamma_options
    )


def advanced_debugging(config):
    st.sidebar.markdown("# Advanced Debugging")
    if st.sidebar.button("Compare Baseline to Output Directory"):
        st.write(
            """
            ## Comparing Results to Baseline
            """
        )

        baseline_directory = pathlib.Path(
            config["debug"]["baseline_directory"]
        ).resolve()

        png_baseline_directory = baseline_directory.joinpath("png")

        baseline_png_paths = [
            path for path in (png_baseline_directory.rglob("*")) if path.is_file()
        ]

        relative_png_paths = [
            path.relative_to(png_baseline_directory) for path in baseline_png_paths
        ]

        output_dir = pathlib.Path(config["output"]["png_directory"]).resolve()

        evaluation_png_paths = [
            output_dir.joinpath(path) for path in relative_png_paths
        ]

        for baseline, evaluation in zip(baseline_png_paths, evaluation_png_paths):
            st.write(f"### {baseline.parent.name}/{baseline.name}")

            st.write(f"`{baseline}`\n\n**vs**\n\n`{evaluation}`")

            baseline_image = imageio.imread(baseline)

            try:
                evaluation_image = imageio.imread(evaluation)
            except FileNotFoundError as e:
                st.write(
                    """
                    #### File was not found
                    """
                )

                st.write(e)

                st.write(
                    f"""
                    For debugging purposes, here are all the files that
                    were found within {str(output_dir)}
                    """
                )

                st.write(
                    [str(path) for path in output_dir.rglob("*") if path.is_file()]
                )

                return

            agree = np.allclose(baseline_image, evaluation_image)
            st.write(f"Images Agree: `{agree}`")


def stop_unless_deliveries_loaded(reference_results, evaluation_results):
    """Stop the script, with a message, unless both sides have deliveries.

    The input methods return no deliveries until data has been selected and
    loaded without error.
    """
    missing = [
        side
        for side, results in (
            ("reference", reference_results),
            ("evaluation", evaluation_results),
        )
        if not results.get("deliveries")
    ]

    if missing:
        st.write(
            _exceptions.InputRequired(
                f"There are no {' or '.join(missing)} deliveries to compare. "
                "Load them under 'Selection of data to compare', then press "
                "'Run Calculation' again."
            )
        )
        st.stop()


def run_calculation(
    reference_results,
    evaluation_results,
    gamma_options,
    escan_directory: pathlib.Path,
    png_output_directory: pathlib.Path,
):
    st.write("Calculating Reference MetersetMap...")
    reference_metersetmap = calculate_batch_metersetmap(reference_results["deliveries"])

    st.write("Calculating Evaluation MetersetMap...")
    evaluation_metersetmap = calculate_batch_metersetmap(
        evaluation_results["deliveries"]
    )

    st.write("Calculating Gamma...")
    gamma_result = calculate_gamma(
        reference_metersetmap, evaluation_metersetmap, gamma_options
    )
    st.write(gamma_summary(gamma_result).replace("\n", "  \n"))

    patient_id = reference_results["patient_id"]

    st.write("Creating figure...")
    output_base_filename = (
        f"{patient_id} {reference_results['identifier']} vs "
        f"{evaluation_results['identifier']}"
    )
    pdf_filepath = str(
        escan_directory.joinpath(f"{output_base_filename}.pdf").resolve()
    )
    png_record_directory = png_output_directory.joinpath(output_base_filename)
    png_record_directory.mkdir(exist_ok=True, parents=True)
    png_filepath = str(png_record_directory.joinpath("report.png").resolve())

    try:
        patient_name_text = f"Patient Name: {reference_results['patient_name']}\n"
    except KeyError:
        patient_name_text = ""

    header_text = (
        f"Patient ID: {patient_id}\n"
        f"{patient_name_text}"
        f"Reference: {reference_results['identifier']}\n"
        f"Evaluation: {evaluation_results['identifier']}\n"
    )

    reference_path_strings = "\n    ".join(
        [str(path.resolve()) for path in reference_results["data_paths"]]
    )
    evaluation_path_strings = "\n    ".join(
        [str(path.resolve()) for path in evaluation_results["data_paths"]]
    )

    footer_text = (
        f"reference path(s): {reference_path_strings}\n"
        f"evaluation path(s): {evaluation_path_strings}\n"
        f"png record: {png_filepath}"
    )

    fig = plot_and_save_results(
        reference_metersetmap,
        evaluation_metersetmap,
        gamma_result,
        png_record_directory,
        header_text=header_text,
        footer_text=footer_text,
    )

    fig.tight_layout()

    st.write("## Results")
    st.pyplot(fig)

    st.write("## Saving reports")
    st.write("### PNG")
    st.write("Saving figure as PNG...")
    plt.savefig(png_filepath, dpi=100)
    st.write(f"Saved:\n\n`{png_filepath}`")
    convert_png_to_pdf(png_filepath, pdf_filepath)


def convert_png_to_pdf(png_filepath, pdf_filepath):
    st.write("### PDF")
    st.write("Converting PNG to PDF...")

    # Argument lists rather than shell strings: the paths come from user
    # configuration and must never be interpreted by a shell. Without a
    # shell, a missing executable raises FileNotFoundError instead of
    # CalledProcessError, so both are treated as a failed conversion.
    conversion_errors = (subprocess.CalledProcessError, FileNotFoundError)
    try:
        subprocess.check_call(
            ["magick", "convert", str(png_filepath), str(pdf_filepath)]
        )
        success = True
    except conversion_errors:
        try:
            subprocess.check_call(["convert", str(png_filepath), str(pdf_filepath)])
            success = True
        except conversion_errors:
            success = False

    if success:
        st.write(f"Created:\n\n`{pdf_filepath}`")

        with open(pdf_filepath, "rb") as f:
            pdf_contents = f.read()

        pdf_filename = pathlib.Path(pdf_filepath).name

        pdf_b64 = base64.b64encode(pdf_contents).decode()
        href = f"""
            <a href="data:file/zip;base64,{pdf_b64}" download='{pdf_filename}'>
                Click to download {pdf_filename}
            </a>
        """
        st.markdown(href, unsafe_allow_html=True)

    else:
        if sys.platform == "win32":
            url_hash_parameter = "#windows"
        else:
            url_hash_parameter = ""

        download_url = (
            f"https://imagemagick.org/script/download.php{url_hash_parameter}"
        )

        st.write(
            _exceptions.UnableToCreatePDF(
                f"Please install Image Magick to create PDF reports <{download_url}>."
            )
        )


def main():
    st.write(
        """
        Tool to compare the MetersetMap between planned and delivery.
        """
    )

    st.sidebar.markdown(
        """
        # Configuration Choice
        """
    )

    config_options = list(_config.CONFIG_OPTIONS.keys())

    try:
        _config.get_config(config_options[0])
    except FileNotFoundError:
        config_options.pop(0)

    config_mode = st.sidebar.radio("Config Mode", options=config_options)
    config = _config.get_config(config_mode)

    st.sidebar.markdown(
        """
        # MetersetMap Overview
        """
    )

    st.sidebar.markdown(
        """
        ## Reference
        """
    )

    set_reference_overview = sidebar_overview()

    st.sidebar.markdown(
        """
        ## Evaluation
        """
    )

    set_evaluation_overview = sidebar_overview()

    overview_updater_map = {
        "reference": set_reference_overview,
        "evaluation": set_evaluation_overview,
    }

    st.sidebar.markdown(
        """
        # Status indicators
        """
    )

    show_status_indicators(config)

    st.sidebar.markdown(
        """
        # Advanced options

        Enable advanced functionality by ticking the below.
        """
    )
    advanced_mode = st.sidebar.checkbox("Run in Advanced Mode")

    try:
        gamma_options = _config.get_gamma_options(config, advanced_mode)
    except ValueError as error:
        st.error(str(error))
        gamma_options = None

    data_option_functions = {
        "monaco": _monaco.monaco_input_method,
        "dicom": _dicom.dicom_input_method,
        "icom": _icom.icom_input_method,
        "trf": _trf.trf_input_method,
        "mosaiq": _mosaiq.mosaiq_input_method,
    }

    default_reference_id = config["data_methods"]["default_reference"]
    default_evaluation_id = config["data_methods"]["default_evaluation"]
    available_data_methods = config["data_methods"]["available"]

    default_reference = DATA_OPTION_LABELS[default_reference_id]
    default_evaluation = DATA_OPTION_LABELS[default_evaluation_id]

    data_method_map = {}
    for method in available_data_methods:
        data_method_map[DATA_OPTION_LABELS[method]] = functools.partial(
            data_option_functions[method], config=config
        )

    st.write(
        """
        ## Selection of data to compare
        """
    )

    st.write("---")

    ref_col, eval_col = st.columns(2)

    with ref_col:
        st.write(
            """
            ### Reference
            """
        )

        reference_results = get_input_data_ui(
            overview_updater_map,
            data_method_map,
            default_reference,
            "reference",
            advanced_mode,
        )

    with eval_col:
        st.write(
            """
            ### Evaluation
            """
        )

        evaluation_results = get_input_data_ui(
            overview_updater_map,
            data_method_map,
            default_evaluation,
            "evaluation",
            advanced_mode,
            **reference_results,
        )

    st.write("---")

    st.write(
        """
        ## Output Locations
        """
    )

    st.write(
        """
        ### eSCAN Directory

        The location to save the produced pdf report.
        """
    )

    default_site = evaluation_results.get("site", None)
    if default_site is None:
        default_site = reference_results.get("site", None)

    _, escan_directory = st_misc.get_site_and_directory(
        config,
        "eScan Site",
        "escan",
        default=default_site,
        key="escan_export_site_picker",
    )

    escan_directory = pathlib.Path(os.path.expanduser(escan_directory)).resolve()

    if advanced_mode:
        st.write(escan_directory)

    default_png_output_directory = config["output"]["png_directory"]

    if advanced_mode:
        st.write(
            """
            ### Image record

            Path to save the image of the results for posterity
            """
        )

        png_output_directory = pathlib.Path(
            st.text_input("png output directory", default_png_output_directory)
        )
        st.write(png_output_directory.resolve())

    else:
        png_output_directory = pathlib.Path(default_png_output_directory)

    png_output_directory = pathlib.Path(
        os.path.expanduser(png_output_directory)
    ).resolve()

    st.write(
        """
        ## Calculation
        """
    )

    if st.button("Run Calculation", disabled=gamma_options is None):
        stop_unless_deliveries_loaded(reference_results, evaluation_results)

        st.write(
            """
            ### MetersetMap usage warning
            """
        )

        st.warning(pymedphys.metersetmap.WARNING_MESSAGE)

        st.write(
            """
            ### Calculation status
            """
        )

        run_calculation(
            reference_results,
            evaluation_results,
            gamma_options,
            escan_directory,
            png_output_directory,
        )

    if advanced_mode:
        advanced_debugging(config)
