import logging
import lzma
import os
import pathlib
import traceback

import pymedphys
from pymedphys._utilities.filesystem import encode_file_name

from . import extract, observer

# TODO: Convert logging to use lazy formatting
# see https://docs.python.org/3/howto/logging.html#optimization


class NoMUDelivered(ValueError):
    pass


class UnableToReadIcom(ValueError):
    pass


def validate_data(data_to_be_saved):
    logging.debug("Validating an iCOM dataset.")

    try:
        delivery = pymedphys.Delivery.from_icom(data_to_be_saved)
        logging.debug("iCOM dataset was found to be valid.")
    except Exception as _:
        logging.debug("Was not able to transform the iCOM dataset.")

        traceback.print_exc()
        raise UnableToReadIcom()

    if len(delivery.mu) == 0:
        logging.debug("Was able to read the iCOM dataset, but no MU was delivered.")

        raise NoMUDelivered()

    return delivery


def _read_archive(path):
    try:
        # A link can point to an identical recording outside the archive.
        # Keep an independent local copy through the collision path.
        if path.is_symlink() or not path.is_file():
            return None
        with lzma.open(path) as f:
            return f.read()
    except (OSError, EOFError, lzma.LZMAError):
        # The listener may be able to create files in a shared directory
        # without being able to read another listener's archive.
        return None


def _private_opener(path, flags):
    # open(..., "xb") supplies O_CREAT and O_EXCL. Restrict the new file
    # from the first instant, without changing an existing recording.
    return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0), 0o600)


def _write_archive(filename, data, output_dir):
    """Write ``data`` to ``filename`` without replacing a different record.

    Two sources recording the same patient in the same second share a path.
    If the existing record differs or cannot be read, the listener keeps the
    incoming record under ``output_dir / "archive_path_collision"`` and logs
    both paths. An identical record is skipped when it can be verified.
    """
    candidate = filename
    number = 0
    while True:
        try:
            with open(candidate, "xb", opener=_private_opener) as output:
                if os.name == "posix":
                    os.fchmod(output.fileno(), 0o600)
                with lzma.LZMAFile(output, mode="wb") as compressed:
                    compressed.write(data)
            return candidate
        except FileExistsError:
            pass

        existing = _read_archive(candidate)
        if existing == data:
            logging.info(
                "The record is already archived within %(candidate)s.",
                {"candidate": candidate},
            )
            return candidate

        reason = (
            "could not be read for comparison"
            if existing is None
            else "already holds a different record"
        )
        occupied = candidate
        number += 1
        collision_root = output_dir / "archive_path_collision"
        collision_root.mkdir(mode=0o700, exist_ok=True)
        collision_dir = collision_root / filename.parent.name
        collision_dir.mkdir(mode=0o700, exist_ok=True)
        candidate = collision_dir.joinpath(f"{filename.stem}_{number}{filename.suffix}")
        logging.warning(
            "%s %s. Will instead save the record within %s.",
            occupied,
            reason,
            candidate,
        )


def _delivery_patient_id(patient_data):
    """Only file a delivery under an ID that agrees across all its messages."""
    patient_id = None
    try:
        for item in patient_data:
            _, current_id = extract.extract(item, "Patient ID")
            if current_id is None:
                return None
            if patient_id is not None and current_id != patient_id:
                return None
            patient_id = current_id
    except extract.InvalidPatientID:
        return None

    return patient_id


def save_patient_data(start_timestamp, patient_data, output_dir: pathlib.Path):
    reformatted_timestamp = (
        start_timestamp.replace(":", "").replace("T", "_").replace("-", "")
    )
    data = b"".join(patient_data)
    patient_id = _delivery_patient_id(patient_data)
    output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if patient_id is None:
        error_root = output_dir / "unknown_error_in_record"
        error_root.mkdir(mode=0o700, exist_ok=True)
        directory = error_root / "invalid_patient_id"
        directory.mkdir(mode=0o700, exist_ok=True)
        filename = directory / f"{reformatted_timestamp}.xz"
        logging.warning(
            "Invalid or inconsistent Patient ID. Saving the record within %s.",
            filename,
        )
        _write_archive(filename, data, output_dir)
        return

    logging.debug(
        "When preparing patient record to be saved, the patient id was %(patient_id)s",
        {"patient_id": patient_id},
    )

    patient_name = None
    for item in patient_data:
        _, patient_name = extract.extract(item, "Patient Name")
        if patient_name is not None:
            break

    logging.debug(
        "When preparing patient record to be saved, the patient name was "
        "%(patient_name)s",
        {"patient_name": patient_name},
    )

    # Windows does not allow the double quotes that patient names can contain.
    patient_dir = output_dir.joinpath(encode_file_name(f"{patient_id}_{patient_name}"))
    patient_dir.mkdir(mode=0o700, exist_ok=True)

    logging.debug(
        "The patient archive directory to be used is %(patient_dir)s.",
        {"patient_dir": patient_dir},
    )

    filename = patient_dir.joinpath(f"{reformatted_timestamp}.xz")

    try:
        delivery = validate_data(data)
        logging.info(  # pylint: disable = logging-fstring-interpolation
            f"Delivery with a total MU of {round(delivery.mu[-1], 1)} for "
            f"{patient_name} ({patient_id}) is being saved within "
            f"{filename}."
        )
    except NoMUDelivered as _:
        logging.info(  # pylint: disable = logging-fstring-interpolation
            "No MU delivered, not saving delivery data for "
            f"{patient_name} ({patient_id})."
        )

        return

    except UnableToReadIcom as _:
        error_root = filename.parent.parent / "unknown_error_in_record"
        error_root.mkdir(mode=0o700, exist_ok=True)
        new_location = error_root.joinpath(filename.parent.name, filename.name)
        new_dir = new_location.parent
        new_dir.mkdir(mode=0o700, exist_ok=True)

        filename = new_location

        logging.warning(  # pylint: disable = logging-fstring-interpolation
            "Unknown error within the record for "
            f"{patient_name} ({patient_id}). "
            f"Will instead save the record within {str(filename)}."
        )

    _write_archive(filename, data, output_dir)


class PatientIcomData:
    def __init__(self, output_dir):
        self._data = {}
        self._usage_start = {}
        self._current_patient_data = {}
        self._output_dir = pathlib.Path(output_dir)

    def update_data(self, ip, data):
        try:
            if self._data[ip][-1][26] == data[26]:
                logging.warning("Skip this data item, duplicate of previous data item.")
                if self._data[ip][-1] != data:
                    raise ValueError("Duplicate ID, but not duplicate data!")

                return

            # Every iCOM data item has an index, this check here is
            # making sure that the currently received data item is
            # incremented by exactly one compared to the most recently
            # received data item.
            if (self._data[ip][-1][26] + 1) % 256 != data[26]:
                raise ValueError("Data stream appears to be arriving out of order")
            # Only the preceding item is needed to validate this stream's
            # sequence. Active delivery data is retained separately below.
            self._data[ip] = [data]
        except KeyError:
            self._data[ip] = [data]

        timestamp = data[8:26].decode()
        try:
            shrunk_data, patient_id = extract.extract(data, "Patient ID")
            has_patient = patient_id is not None
        except extract.InvalidPatientID:
            # An unreadable ID is not an end marker. Keep the delivery together
            # so save_patient_data can set the whole record aside.
            shrunk_data, patient_id = data, None
            has_patient = True
        shrunk_data, patient_name = extract.extract(shrunk_data, "Patient Name")
        shrunk_data, machine_id = extract.extract(shrunk_data, "Machine ID")
        logging.info(  # pylint: disable = logging-fstring-interpolation
            f"IP: {ip} | Timestamp: {timestamp} | "
            f"Patient ID: {patient_id} | "
            f"Patient Name: {patient_name} | Machine ID: {machine_id}"
        )

        try:
            usage_start = self._usage_start[ip]
        except KeyError:
            usage_start = None

        if has_patient:
            if usage_start is None:
                self._current_patient_data[ip] = []

                timestamp = data[8:26].decode()
                iso_timestamp = f"{timestamp[0:10]}T{timestamp[10::]}"
                self._usage_start[ip] = iso_timestamp

                logging.debug(
                    "Starting data collection for patient id %(patient_id)s. "
                    "Recording started at %(usage_start)s.",
                    {"usage_start": self._usage_start[ip], "patient_id": patient_id},
                )

            self._current_patient_data[ip].append(data)

            logging.debug(
                "iCOM stream appended to the data being collected for "
                "patient id %(patient_id)s.",
                {"patient_id": patient_id},
            )

        elif usage_start is not None:
            logging.debug(
                "Delivery that started at %(usage_start)s appears to have completed.",
                {"usage_start": usage_start},
            )

            try:
                save_patient_data(
                    usage_start, self._current_patient_data[ip], self._output_dir
                )
            except OSError:
                # A delivery that cannot be archived must not stop the
                # recording of the deliveries that follow it.
                logging.exception(
                    "Could not archive the delivery that started at %s.",
                    usage_start,
                )
            finally:
                self._current_patient_data[ip] = None
                self._usage_start[ip] = None

        else:
            logging.debug("No delivery is currently being recorded.")


def archive_by_patient(directories_to_watch, output_dir):
    patient_icom_data = PatientIcomData(output_dir)

    def archive_by_patient_callback(ip, data):
        patient_icom_data.update_data(ip, data)

    observer.observe_with_callback(directories_to_watch, archive_by_patient_callback)
