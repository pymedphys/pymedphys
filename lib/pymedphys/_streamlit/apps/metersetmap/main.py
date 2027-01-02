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


import contextlib
import functools
import os
import pathlib
import tempfile
import threading
import unicodedata
import uuid
import warnings
from datetime import datetime

from pymedphys._imports import font_manager, imageio, matplotlib
from pymedphys._imports import numpy as np
from pymedphys._imports import pandas as pd
from pymedphys._imports import plt
from pymedphys._imports import streamlit as st
from pymedphys._imports import timeago

import pymedphys
from pymedphys._streamlit.utilities import exceptions as _exceptions
from pymedphys._streamlit.utilities import misc as st_misc

from . import _config, _dicom, _icom, _monaco, _mosaiq, _trf

# pyplot has a process-wide current figure shared by Streamlit sessions.
_PLOT_LOCK = threading.RLock()

# Font metrics depend on pixel rounding. Measure the header at the same
# resolution used to write the PNG, independently of the screen settings.
_REPORT_DPI = 100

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


def _setting_text(value):
    """Keep enough digits to recover the calculation value, omitting trailing .0."""
    return str(float(value)).removesuffix(".0")


def gamma_description(settings, *, panel=False):
    """Identify the MU and distance criteria and the lower MU cutoff."""
    parts = (
        f"{settings.normalisation.capitalize()} Gamma "
        f"({_setting_text(settings.dose_criterion_percent)}% MU /",
        f"{_setting_text(settings.distance_criterion_mm)} mm,",
        f"{_setting_text(settings.lower_dose_cutoff_percent)}% MU cutoff)",
    )
    description = " ".join(parts)
    # The gamma map has half the width of the histogram. Keep each
    # criterion with its units when a long title needs multiple lines.
    if panel and len(description) > 45:
        return "\n".join(parts)
    return description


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
    maximum = float(np.max(valid_gamma))
    maximum_text = f"{maximum:.2f}"
    if maximum_text == "1.00" and maximum != 1:
        maximum_text = str(maximum)
    return (
        f"{passed}\nReported gamma mean {np.mean(valid_gamma):.2f} | "
        f"Reported gamma maximum {maximum_text}"
    )


def gamma_summary(gamma_result):
    """Use the same settings and counts on screen and in the saved reports."""
    settings = gamma_result.settings
    cap = "No gamma cap"
    if settings.gamma_cap is not None:
        cap = f"Gamma capped at {_setting_text(settings.gamma_cap)}"
    lines = [
        gamma_description(settings),
        gamma_statistics(gamma_result),
        f"Cutoff {_setting_text(settings.lower_dose_cutoff)} MU "
        f"({_setting_text(settings.lower_dose_cutoff_percent)}% of "
        f"{_setting_text(settings.normalisation_dose)} MU)",
        f"{settings.eligible} eligible points | {cap}",
    ]
    if settings.search_step_fraction is not None:
        step = _setting_text(settings.search_step_fraction)
        lines.append(f"Search step {step} × distance criterion")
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
        # Include zero and the pass boundary even for a constant field.
        # Splitting a few adjacent floats into 50 bins can give zero widths.
        plt.hist(valid_gamma, 50, range=(0, max(1, valid_gamma.max())), density=True)
    plt.title(gamma_summary(gamma_result), fontsize=10)


def _render_safely(render, *args, **kwargs):
    """Keep identifying labels out of renderer warnings and tracebacks."""
    # Backends can include the entire label in different exception types.
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("error", message="Glyph .* missing from font")
            return render(*args, **kwargs)
    except Exception:  # pylint: disable=broad-exception-caught
        pass

    # Raise outside the handler so the original exception is not chained.
    raise RuntimeError(
        "Unable to render the comparison report. A patient ID, name, or plan "
        "label might be too long for it, or use a character the font lacks."
    )


def _fit_report_header(axis, header_text, short_header):
    # Lay out the plots first. An overlong name must not resize the plots
    # or push the header off the page while we measure it.
    axis.figure.tight_layout()
    # Automatic wrapping can interpret dollar signs as maths even with
    # parse_math=False, and does not split a long single word.
    label = axis.text(
        0, 1, "", ha="left", va="top", wrap=False, parse_math=False, usetex=False
    )
    panel = axis.get_window_extent()
    for text in (header_text, short_header):
        if text is None:
            break
        label.set_text(text)
        # Keep a margin for differences between screen and PDF font metrics.
        for size in range(21, 9, -1):
            label.set_fontsize(size)
            bounds = label.get_window_extent()
            if (
                bounds.width <= 0.95 * panel.width
                and bounds.height <= 0.95 * panel.height
            ):
                return

    # A patient ID or plan label must never be cut short.
    raise ValueError("The comparison header does not fit.")


def plot_and_save_results(
    reference_metersetmap,
    evaluation_metersetmap,
    gamma_result,
    png_record_directory,
    header_text="",
    footer_text="",
    *,
    short_header=None,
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
    # A zero range cannot normalise an image. Use one MU for the display
    # scale only when every value is zero. This keeps a blank aperture
    # black and puts zero signed difference at the centre of its colour map.
    if largest_metersetmap == 0:
        largest_metersetmap = 1
    if largest_diff == 0:
        largest_diff = 1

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

    fig, axs = plt.subplots(5, 2, figsize=(10, 16), dpi=_REPORT_DPI, gridspec_kw=gs_kw)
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

    try:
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
        plt.title(gamma_description(gamma_result.settings, panel=True))

        plt.sca(ax_hist)
        plot_gamma_hist(gamma_result)
        if header_text:
            _render_safely(_fit_report_header, ax_header, header_text, short_header)
    except Exception:
        plt.close(fig)
        raise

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
    if not config.get("debug", {}).get("baseline_directory"):
        return
    st.sidebar.markdown("# Advanced Debugging")
    # Output names identify individual runs. Never infer which two runs
    # to compare from the first or most recent match.
    baseline_root = pathlib.Path(config["debug"]["baseline_directory"]) / "png"
    output_root = pathlib.Path(config["output"]["png_directory"]).expanduser()
    baseline = st.sidebar.selectbox(
        "Baseline record",
        sorted(p.parent for p in baseline_root.glob("*/report.png")),
        format_func=lambda directory: directory.name,
        index=None,
    )
    output = st.sidebar.selectbox(
        "Comparison record",
        sorted(p.parent for p in output_root.glob("comparison-*/report.png")),
        format_func=lambda directory: directory.name,
        index=None,
    )
    if st.sidebar.button(
        "Compare Baseline to Output Directory",
        disabled=baseline is None or output is None,
    ):
        # Reports include the run identifier, so compare the four data images.
        for name in ("reference.png", "evaluation.png", "diff.png", "gamma.png"):
            try:
                original = imageio.imread(baseline / name)
                current = imageio.imread(output / name)
            except FileNotFoundError:
                st.warning("A selected record is incomplete.")
                return
            agree = np.array_equal(original, current)
            st.write(f"{name} images agree: `{agree}`")


def stop_unless_deliveries_loaded(
    reference_results, evaluation_results, *, new_default=False
):
    """Stop the script, with a message, unless both sides have deliveries.

    The input methods return no deliveries until data has been selected and
    loaded without error. Also stop if the app has just changed a selection
    by itself, as the user may not have seen that change yet.
    """
    if new_default:
        st.warning(
            "MetersetMap has just changed a selection itself, such as the "
            "evaluation's patient ID or the only recording that it found. "
            "Check every selection, then click Run Calculation again."
        )
        st.stop()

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


def _fonts_can_show(text, *, fallback) -> bool:
    """Check the report's fonts directly.

    Matplotlib only warns of a missing character, and another session can
    switch that warning off while a report is rendered.
    """
    properties = font_manager.FontProperties(size=21)
    paths = {font_manager.findfont(properties)}
    if fallback:
        # Matplotlib looks for each character in every family that it finds.
        for family in properties.get_family():
            with contextlib.suppress(ValueError):
                paths.add(
                    font_manager.findfont(
                        font_manager.FontProperties(family=[family]),
                        fallback_to_default=False,
                    )
                )
    fonts = [font_manager.get_font(path) for path in paths]
    # Matplotlib draws a letter and its accents together, from one font.
    groups: list[str] = []
    for character in text:
        if character == "\n":
            groups.append("")
        elif groups and unicodedata.category(character).startswith("M"):
            groups[-1] += character
        else:
            groups.append(character)
    return all(
        any(
            all(font.get_char_index(ord(character)) for character in spelling)
            for font in fonts
            for spelling in _drawn_spellings(group)
        )
        for group in groups
    )


def _drawn_spellings(group: str) -> set[str]:
    """Return the spellings of a letter and its accents that Matplotlib can draw.

    From version 3.11, Matplotlib draws "o" and a separate acute accent with a
    font's "ó" where the font lacks the accent, and the other way round.
    """
    each = [unicodedata.normalize("NFD", character) for character in group]
    decomposed = "".join(each)
    # Matplotlib doesn't always exchange a character that stands for one other,
    # which can look different, or an accent that stands for others.
    fixed = any(
        character != parts
        and (len(parts) == 1 or unicodedata.category(character).startswith("M"))
        for character, parts in zip(group, each)
    )
    # Nor does it always reorder accents that aren't in the standard order.
    fixed = fixed or decomposed != unicodedata.normalize("NFD", group)
    if fixed or not hasattr(matplotlib.ft2font, "__libraqm_version__"):
        return {group}
    return {group} | {
        unicodedata.normalize("NFC", decomposed[:count]) + decomposed[count:]
        for count in range(len(decomposed) + 1)
    }


def _report_headers(reference, evaluation) -> tuple[str, str | None]:
    """Keep the reference ID and both plan labels in every header."""

    def header(name=None):
        name_line = "" if name is None else f"Patient Name: {name}\n"
        return (
            f"Patient ID: {reference['patient_id']}\n"
            f"{name_line}"
            f"Reference: {reference['identifier']}\n"
            f"Evaluation: {evaluation['identifier']}"
        )

    # The report must show these in full, so refuse it otherwise.
    if not _fonts_can_show(header(), fallback=True):
        raise ValueError("The report's fonts lack a character.")

    if reference.get("patient_name") is None:
        return header(), None

    # Font coverage depends on the displayed label, regardless of which
    # input supplied it. Only the DICOM reader interprets name groups.
    name = str(reference["patient_name"])
    if not _fonts_can_show(name, fallback=False):
        return header("(name unavailable in report font)"), None

    return header(name), header("(name too long for report)")


def _save_reports(fig, images, staged_pdf):
    fig.savefig(images / "report.png", dpi=_REPORT_DPI)
    # Use the same figure for both reports, without an external
    # converter. Rasterise the large cell arrays, keeping text sharp.
    for axis in fig.axes:
        for collection in axis.collections:
            collection.set_rasterized(True)
    # PDF core fonts can silently replace a supported character with '?'.
    # Embed the selected font while holding the plot lock, then restore
    # the caller's settings even if the PDF backend raises.
    with matplotlib.rc_context({"pdf.use14corefonts": False}):
        fig.savefig(staged_pdf, dpi=_REPORT_DPI)
    st.write("## Results")
    st.pyplot(fig)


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

    st.write("Creating figure...")
    # Two runs can have identical identifiers and entirely different doses.
    # Keep each complete set immutable, even across concurrent sessions.
    record = f"comparison-{uuid.uuid4().hex}"
    pdf_filepath = escan_directory / f"{record}.pdf"
    png_record_directory = png_output_directory / record
    png_filepath = png_record_directory / "report.png"

    png_output_directory.mkdir(exist_ok=True, parents=True)
    escan_directory.mkdir(exist_ok=True, parents=True)
    with contextlib.ExitStack() as stack:
        png_stage = stack.enter_context(
            tempfile.TemporaryDirectory(dir=png_output_directory)
        )
        pdf_stage = stack.enter_context(
            tempfile.TemporaryDirectory(dir=escan_directory)
        )
        stack.enter_context(_PLOT_LOCK)
        images = pathlib.Path(png_stage) / record
        images.mkdir()
        staged_pdf = pathlib.Path(pdf_stage) / pdf_filepath.name
        header, short_header = _render_safely(
            _report_headers, reference_results, evaluation_results
        )
        fig = plot_and_save_results(
            reference_metersetmap,
            evaluation_metersetmap,
            gamma_result,
            images,
            header_text=header,
            short_header=short_header,
            footer_text=f"Comparison record: {record}",
        )
        try:
            _render_safely(_save_reports, fig, images, staged_pdf)
        finally:
            plt.close(fig)

        # Each rename stays on its destination filesystem. If the second
        # fails, withdraw this new record, leaving all previous runs intact.
        images.rename(png_record_directory)
        try:
            staged_pdf.rename(pdf_filepath)
        except OSError:
            png_record_directory.rename(images)
            raise

    st.write(f"Saved:\n\n`{png_filepath}`")
    st.write(f"Created:\n\n`{pdf_filepath}`")
    st.download_button(
        "Download PDF",
        pdf_filepath.read_bytes(),
        file_name=pdf_filepath.name,
        mime="application/pdf",
        on_click="ignore",
    )


def _warn_of_different_patients(reference_results, evaluation_results):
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

    # The administrator controls both destinations. In particular, a
    # browser session must not choose a path on the Streamlit host.
    png_output_directory = (
        pathlib.Path(config["output"]["png_directory"]).expanduser().resolve()
    )
    if advanced_mode:
        st.write("### Image record")
        st.write(png_output_directory)

    st.write(
        """
        ## Calculation
        """
    )

    _warn_of_different_patients(reference_results, evaluation_results)

    new_default = st_misc.take_new_default()
    if st.button("Run Calculation", disabled=gamma_options is None):
        stop_unless_deliveries_loaded(
            reference_results, evaluation_results, new_default=new_default
        )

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
