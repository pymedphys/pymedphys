# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2026-2027 Matthew Jennings
# Copyright (C) 2020 University of New South Wales & Ingham Institute
# Copyright (C) 2020 Stuart Swerdloff and Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import copy
import logging
import os
import pathlib
import signal
import sys
import tempfile
import time
import uuid
import zlib

from pymedphys._imports import pydicom, pynetdicom

from pymedphys._dicom.anonymise.diagnostics import redacted_pydicom_diagnostics
from pymedphys._dicom.connect.base import DicomConnectBase, _storage_connection_handler
from pymedphys._dicom.connect.diagnostics import transfer_command_diagnostics
from pymedphys._dicom.constants.core import DICOM_SOP_CLASS_NAMES_MODE_PREFIXES
from pymedphys._utilities.filesystem import encode_file_name


def hierarchical_dicom_storage_directory(
    storage_directory, ds: "pydicom.dataset.Dataset"
) -> pathlib.Path:
    """Return the folder for a received object: Patient ID, then Study
    Instance UID, then Series Instance UID, inside ``storage_directory``.

    Each value becomes a single folder name (see ``encode_file_name`` in
    ``pymedphys._utilities.filesystem``), so no value can place the folder
    outside ``storage_directory``. An empty value adds no folder.
    """
    folder = pathlib.Path(storage_directory)
    root = folder.resolve()
    for identifier in (ds.PatientID, ds.StudyInstanceUID, ds.SeriesInstanceUID):
        folder = folder / encode_file_name(identifier)
        # Each identifier is encoded, but an existing folder can still be a
        # link to a destination outside storage. Resolve only what exists: on
        # Windows, resolving a path while another transfer creates it can
        # return it in a different form, which would not compare as inside.
        if os.path.lexists(folder) and not _resolves_inside(folder, root):
            raise ValueError(
                "DICOM storage path resolves outside the storage directory"
            )
    return folder


def _resolves_inside(folder: pathlib.Path, root: pathlib.Path) -> bool:
    """Whether an existing folder is inside ``root`` once links are followed.

    Without ``strict``, a path that can't be resolved in full is returned in
    part, so the comparison could pass for a folder that is elsewhere.
    """
    try:
        return folder.resolve(strict=True).is_relative_to(root)
    except (OSError, RuntimeError):
        return False


class DicomListener(DicomConnectBase):
    """Class which provides SCP functionality to listen for incoming DICOM objects"""

    def __init__(self, storage_directory=None, on_released_callback=None, **kwargs):
        """Create and instance of a DICOM Listener

        Parameters
        ----------
        storage_directory : pathlib.Path or str, optional
            The directory in which to store incoming DICOM objects, by default a
            temporary directory will be created
        on_released_callback : function, optional
            Called when an association is released, the directory in which the incoming
            data was stored is returned, by default None
        """
        super().__init__(**kwargs)

        # If no storage directory is set, create a temporary directory
        if storage_directory is None:
            storage_directory = tempfile.mkdtemp()

        # The directory where incoming data will be stored
        self.storage_directory = pathlib.Path(storage_directory)

        # Callback when association is released called with path to the directory where
        # data from that association was stored
        self.on_released_callback = on_released_callback

        # Keep track of the directory where data for the current association is stored
        self.association_directory = None

        # The application entity
        self.ae = None
        logging.debug("DICOM listener storage directory configured")

    def start(self):
        """Start the listener.

        With ``port=0``, the operating system reserves an available port and
        ``self.port`` exposes it after startup. An unavailable explicit port
        raises ``OSError``.
        """

        # Initialise the Application Entity
        self.ae = pynetdicom.AE(ae_title=self.ae_title)

        # pynetdicom 2.0 changed attributes for Verification/C-ECHO in pynetdicom.sop_classes
        # The Verification SOP Class UID is a single well known constant
        # https://dicom.nema.org/medical/dicom/current/output/html/part04.html#chapter_A
        # section A.4 Verification SOP Class

        verification_sop_class = "1.2.840.10008.1.1"

        # Add the supported presentation context
        self.ae.add_supported_context(verification_sop_class)

        for context in pynetdicom.StoragePresentationContexts:
            self.ae.add_supported_context(context.abstract_syntax)

        handlers = [
            _storage_connection_handler(),
            (pynetdicom.evt.EVT_C_STORE, self.on_c_store),
            (pynetdicom.evt.EVT_C_ECHO, self.on_c_echo),
            (pynetdicom.evt.EVT_ACCEPTED, self.on_association_accepted),
            (pynetdicom.evt.EVT_RELEASED, self.on_association_released),
        ]

        # Start listening for incoming association requests
        server = self.ae.start_server(
            (self.host, self.port), evt_handlers=handlers, block=False
        )
        self.port = server.server_address[1]

    def stop(self):
        """Stop the DICOM listener"""

        if self.ae:
            self.ae.shutdown()

    def on_c_echo(self, _):
        """Respond to a C-ECHO service request."""
        logging.debug("C-ECHO!")
        return 0x0000

    def on_association_accepted(self, _):
        self.association_directory = None

    def on_association_released(self, _):
        if self.on_released_callback:
            self.on_released_callback(self.association_directory)

    def on_c_store(self, event):
        status = pydicom.Dataset()
        try:
            with redacted_pydicom_diagnostics():
                self._store(event)
        except (
            OSError,
            ValueError,
            RuntimeError,
            zlib.error,  # A damaged deflated file already at the destination.
            pydicom.errors.InvalidDicomError,
        ):
            # Do not pass a filesystem exception with its path to pynetdicom.
            logging.error("Could not store DICOM object. Check the storage directory.")
            status.ErrorComment = "SCP internal error - Unable to store file"
            status.Status = 0xA700
        # An object that can't be decoded, or lacks an identifier, can raise
        # almost anything. Left to pynetdicom, the error would be logged with
        # the values it quotes. 0xC211 is the status pynetdicom gives it.
        except Exception as error:  # pylint: disable = broad-exception-caught
            logging.error(
                "Could not store DICOM object. Its data could not be used (%s).",
                type(error).__name__,
            )
            status.ErrorComment = "Unable to use the received object"
            status.Status = 0xC211
        else:
            logging.info("DICOM object received")
            status.Status = 0x0000
        return status

    def _store(self, event):
        received = event.dataset
        # Reading an identifier decodes it, and a decoded element is encoded
        # again when it's written. Read them from a copy, which shares the
        # received bytes, so that the file holds what arrived.
        dataset = copy.deepcopy(received)

        try:
            mode_prefix = DICOM_SOP_CLASS_NAMES_MODE_PREFIXES[dataset.SOPClassUID.name]
        except KeyError:
            mode_prefix = "UN"

        self.storage_directory.mkdir(parents=True, exist_ok=True)
        series_dir = hierarchical_dicom_storage_directory(
            self.storage_directory, dataset
        )
        series_dir.mkdir(parents=True, exist_ok=True)
        self.association_directory = series_dir

        filename = pathlib.Path(
            "{!s}.{!s}.dcm".format(
                mode_prefix, encode_file_name(dataset.SOPInstanceUID)
            )
        )
        target = series_dir.joinpath(filename)
        transfer_syntax = event.context.transfer_syntax
        filepath = self._destination(target, dataset, transfer_syntax)
        if filepath is None:
            return

        meta = pydicom.Dataset()
        meta.MediaStorageSOPClassUID = dataset.SOPClassUID
        meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
        meta.ImplementationClassUID = pynetdicom.PYNETDICOM_IMPLEMENTATION_UID
        meta.TransferSyntaxUID = transfer_syntax

        # The following is not mandatory, set for convenience
        meta.ImplementationVersionName = pynetdicom.PYNETDICOM_IMPLEMENTATION_VERSION
        # The encoding given here must match the transfer syntax: save_as
        # refuses to convert between little and big endian.
        # Elements that haven't been decoded are taken as they are. Assigning
        # a private one to another dataset would decode it.
        file_ds = pydicom.FileDataset(
            filepath,
            {tag: received.get_item(tag) for tag in received.keys()},
            file_meta=meta,
            preamble=b"\0" * 128,
            is_implicit_VR=transfer_syntax.is_implicit_VR,
            is_little_endian=transfer_syntax.is_little_endian,
        )
        # Write undecoded elements as they arrived. Encoding them again would
        # replace any text that the character set can't decode.
        file_ds.set_original_encoding(
            transfer_syntax.is_implicit_VR,
            transfer_syntax.is_little_endian,
            received.original_character_set,
        )

        # Close a complete private file before making it visible at its
        # destination. The context removes the staging name even on failure.
        # Resolve links before tempfile can collapse a following ".." and
        # select a different directory from the one used for installation.
        with tempfile.NamedTemporaryFile(
            dir=filepath.parent.resolve(strict=True),
            prefix=".pymedphys-",
            delete_on_close=False,
        ) as output:
            file_ds.save_as(output, enforce_file_format=True)
            output.close()
            staged = pathlib.Path(output.name)
            try:
                _install_stored_object(staged, filepath)
            except FileExistsError:
                if filepath != target:
                    raise
                # Another association installed a complete file first.
                # Compare it just as we would on a later retransmission.
                retry = self._destination(target, dataset, transfer_syntax)
                if retry is not None:
                    _install_stored_object(staged, retry)

    def _destination(
        self,
        filepath: pathlib.Path,
        dataset: "pydicom.dataset.Dataset",
        transfer_syntax: str,
    ) -> pathlib.Path | None:
        """Choose the storage path, or return None for a valid duplicate."""
        if filepath.is_symlink():
            raise ValueError("Unsafe DICOM storage path.")

        if filepath.exists():
            if not filepath.is_file():
                raise ValueError("Expected a regular DICOM file.")
            existing_ds = pydicom.dcmread(filepath)
            existing_json = existing_ds.to_json()
            # Comparing decodes every element, and a decoded element is written
            # back as it was decoded. Keep the received bytes for storage.
            received_json = copy.deepcopy(dataset).to_json()
            # Text that its character set can't decode reads as U+FFFD, which
            # JSON escapes. Two different texts could then look the same.
            if (
                existing_json == received_json
                and r"\ufffd" not in existing_json.lower()
            ):
                stored_meta = existing_ds.file_meta
                if (
                    stored_meta.get("MediaStorageSOPClassUID") != dataset.SOPClassUID
                    or stored_meta.get("MediaStorageSOPInstanceUID")
                    != dataset.SOPInstanceUID
                ):
                    raise ValueError("Inconsistent stored DICOM file metadata.")
                # Dataset JSON omits the transfer syntax and keeps the raw
                # bytes of OW values. A byte-order change can change the dose.
                if _same_native_byte_order(
                    stored_meta.get("TransferSyntaxUID"), transfer_syntax
                ):
                    return None

            orphan = filepath.parent / "orphan"
            if (
                orphan.is_symlink()
                or orphan.is_junction()
                or not _resolves_inside(
                    filepath.parent, self.storage_directory.resolve()
                )
            ):
                raise ValueError("Unsafe DICOM conflict directory.")
            orphan.mkdir(exist_ok=True)
            filepath = orphan / str(uuid.uuid4())
            logging.warning(
                "Storing a conflicting DICOM object in the orphan directory"
            )

        return filepath


def _same_native_byte_order(stored: str | None, incoming: str) -> bool:
    """Compare only the native encodings negotiated by this listener."""
    little_endian = (
        pydicom.uid.ImplicitVRLittleEndian,
        pydicom.uid.ExplicitVRLittleEndian,
        pydicom.uid.DeflatedExplicitVRLittleEndian,
    )
    return (stored in little_endian and incoming in little_endian) or (
        stored == incoming == pydicom.uid.ExplicitVRBigEndian
    )


def _install_stored_object(staged: pathlib.Path, destination: pathlib.Path) -> None:
    """Install a complete object without replacing a competing file or link."""
    if os.name == "nt":
        # On Windows rename fails when the destination exists.
        staged.rename(destination)
    else:
        # POSIX rename can replace an existing destination.
        destination.hardlink_to(staged)


@transfer_command_diagnostics()
def listen_cli(args):
    """Start a DICOM listener from the command line interface"""

    # Start the listener
    dicom_listener = DicomListener(
        host=args.host,
        port=args.port,
        ae_title=args.aetitle,
        storage_directory=args.storage_directory,
    )

    logging.info("Starting DICOM listener")
    logging.info("IP: %s", args.host)
    logging.info("Port: %s", args.port)
    logging.info("AE Title: %s", args.aetitle)
    dicom_listener.start()
    logging.info("Listener Ready on port %s", dicom_listener.port)

    # Run until the process is stopped
    def handler_stop_signals(*_):
        logging.info("Shutting down listener")
        dicom_listener.stop()
        sys.exit()

    signal.signal(signal.SIGINT, handler_stop_signals)
    signal.signal(signal.SIGTERM, handler_stop_signals)

    while True:
        time.sleep(1)
