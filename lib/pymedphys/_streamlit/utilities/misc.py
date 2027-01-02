# pylint: disable = pointless-statement, pointless-string-statement
# pylint: disable = no-value-for-parameter, expression-not-assigned
# pylint: disable = too-many-lines, redefined-outer-name

from pymedphys._imports import numpy as np
from pymedphys._imports import streamlit as st

from . import config as _config

# The pixel value written for NaN, which has no place on the vmin to vmax scale.
NAN_PIXEL_VALUE = 0


def normalize_and_convert_to_uint8(data, vmin, vmax):
    """Scale data linearly to the pixel values of an 8-bit greyscale image.

    ``vmin`` is written as 0 and ``vmax`` as 255. Values between them are
    scaled linearly and rounded down to a whole number. Values below ``vmin``
    are written as 0, and values above ``vmax`` as 255.

    NaN is written as 0 (``NAN_PIXEL_VALUE``), so in the image a NaN point
    looks the same as a point at or below ``vmin``.

    Parameters
    ----------
    data : numpy.ndarray
        The values to convert, of any shape.
    vmin, vmax : float
        The values written as 0 and as 255.

    Returns
    -------
    numpy.ndarray
        The pixel values, as ``uint8`` with the shape of ``data``.
    """
    # Normalize the data so that when data = vmin, norm=0 and when data=vmax, norm=1
    norm = (data - vmin) / (vmax - vmin)
    # Scale the data to suit a uint8 image
    img = 255 * norm
    # make sure there are no out of bound values
    img = np.clip(img, 0, 255)

    # NaN passes through the clip, and C does not define the result of
    # converting NaN to an integer: the value can differ between platforms,
    # and NumPy warns of an invalid value in the cast. Give NaN its pixel
    # value while the image is still floating point. The clip has already
    # brought infinities into range, so this replaces NaN alone.
    img = np.nan_to_num(img, nan=NAN_PIXEL_VALUE)

    # Convert the data to uint8 format
    img = img.astype(np.uint8)

    return img


_NEW_DEFAULT_KEY = "selected_by_default"


def note_new_default():
    """Record that the app changed a selection, for ``take_new_default``."""
    st.session_state[_NEW_DEFAULT_KEY] = True


def take_new_default():
    """Whether the app changed a selection that the user may not have seen.

    The change can come in the same run of the app as a click on a button, or
    in a run that the click interrupted. Call this once, next to that button:
    the next run to reach it starts again.
    """
    return st.session_state.pop(_NEW_DEFAULT_KEY, False)


def follow_default(key, default, basis=None):
    """Set a widget to its default when what it was based on changes.

    Streamlit keeps the value of a widget that has a key, even when the app
    gives it another default. The patient ID of an evaluation starts as the
    reference's, for example. Without this it would stay on the patient before
    when the reference changes, without a message. A value that the user
    enters is kept until the basis changes again. ``take_new_default`` tells
    the app that the user may not have seen the new value, or could have entered
    another one in the same run.

    Call this just before the widget, and give the widget only the key, not a
    default of its own.

    Parameters
    ----------
    key : str
        The widget key.
    default
        The value to start with, and to return to when ``basis`` changes.
    basis : optional
        What the value was chosen for, such as a patient ID. The default is
        ``default`` itself.
    """
    basis = default if basis is None else basis
    basis_key = f"{key}_chosen_for"

    if key not in st.session_state or st.session_state.get(basis_key) != basis:
        if st.session_state.get(key, "") != default:
            note_new_default()
        st.session_state[key] = default
    st.session_state[basis_key] = basis


def keep_choice(label, options, *, key, basis, noun):
    """Show a radio button that never replaces the user's choice unnoticed.

    Streamlit selects the first option, without a message, if the chosen one
    goes or the widget wasn't shown in the last run.

    Parameters
    ----------
    label : str
        The widget label.
    options : list of str
        The choices. The first is the default.
    key : str
        The widget key.
    basis
        What the choice is for, such as a patient ID. Another one starts again
        with the default. See also ``take_new_default``.
    noun : str
        What the error calls a choice that is no longer available.

    Returns
    -------
    str or None
        The choice, or None until the user replaces one that has gone.
    """
    state = st.session_state.setdefault(f"{key}_confirmed", {})

    def confirm_choice():
        state["choice"] = st.session_state[key]

    if "choice" not in state or state["basis"] != basis:
        state.update(basis=basis, choice=options[0])
        note_new_default()
    if state["choice"] not in options:
        state["choice"] = None
        st.error(
            f"The {noun} that was selected is no longer available. Check the "
            "list and select one again."
        )

    st.session_state[key] = state["choice"]
    return st.radio(label, options, index=None, key=key, on_change=confirm_choice)


def site_picker(config, radio_label, default=None, key=None):
    site_directories = _config.get_site_directories(config)

    site_options = list(site_directories.keys())

    if default is None:
        default_index = 0
    else:
        default_index = site_options.index(default)

    try:
        chosen_site = st.query_params["site"]
        if chosen_site not in site_options:
            st.error(
                f"Site provided through URL `{chosen_site}`, doesn't "
                "exist within `config.toml`. Please instead provide "
                f"one of `{site_options}`"
            )
            raise ValueError()
    except (KeyError, ValueError):
        if default is None and key and st.session_state.get(key) in site_options:
            # There is nothing to follow, such as while the reference's plan is
            # missing. Keep the site, and what was chosen for it.
            return st.radio(radio_label, site_options, key=key)
        chosen_site = _select_site(radio_label, site_options, default_index, key)

    return chosen_site


def _select_site(radio_label, site_options, default_index, key):
    if key is None or not site_options:
        return st.radio(radio_label, site_options, index=default_index, key=key)

    follow_default(key, site_options[default_index])
    chosen_site = st.radio(radio_label, site_options, key=key)

    return chosen_site


def get_site_and_directory(
    config, radio_label, directory_label, default=None, key=None
):
    site_directories = _config.get_site_directories(config)

    chosen_site = site_picker(config, radio_label, default=default, key=key)
    directory = site_directories[chosen_site][directory_label]

    return chosen_site, directory
