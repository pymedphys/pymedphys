# Copyright (C) 2026 Matthew Jennings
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

import logging
import pathlib
import signal
import sys
import tempfile
import time
import uuid

from pymedphys._imports import pydicom, pynetdicom

from pymedphys._dicom.connect.base import DicomConnectBase
from pymedphys._dicom.constants.core import DICOM_SOP_CLASS_NAMES_MODE_PREFIXES
from pymedphys._utilities.filesystem import encode_file_name


def hierarchical_dicom_storage_directory(
    storage_directory, ds: "pydicom.dataset.Dataset"
) -> pathlib.Path:
    """Return the folder for a received object: Patient ID, then Study
    Instance UID, then Series Instance UID, inside ``storage_directory``.

    Each value becomes a single folder name (see ``encode_file_name`` in
    ``pymedphys._utilities.filesystem``), so no value can place the folder
    outside ``storage_directory``.
    """
    root = pathlib.Path(storage_directory).resolve()
    series_path = pathlib.Path(storage_directory).joinpath(
        encode_file_name(ds.PatientID),
        encode_file_name(ds.StudyInstanceUID),
        encode_file_name(ds.SeriesInstanceUID),
    )
    # Each identifier is encoded, but a pre-existing patient or study
    # directory can still be a symlink to a destination outside storage.
    if not series_path.resolve().is_relative_to(root):
        raise ValueError("DICOM storage path resolves outside the storage directory")
    return series_path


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

        logging.debug("Will store files received in: %s", self.storage_directory)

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
        dataset = event.dataset

        try:
            mode_prefix = DICOM_SOP_CLASS_NAMES_MODE_PREFIXES[dataset.SOPClassUID.name]
        except KeyError:
            mode_prefix = "UN"

        series_dir = hierarchical_dicom_storage_directory(
            self.storage_directory, dataset
        )
        # Encoded DICOM identifiers cannot escape with "..", but an
        # existing symlink within a shared receiver directory could.
        if not series_dir.resolve().is_relative_to(self.storage_directory.resolve()):
            failed = pydicom.Dataset()
            failed.Status = 0xA700
            failed.ErrorComment = "SCP internal error - Unsafe storage directory"
            return failed
        series_dir.mkdir(parents=True, exist_ok=True)
        self.association_directory = series_dir

        filename = pathlib.Path(
            "{!s}.{!s}.dcm".format(
                mode_prefix, encode_file_name(dataset.SOPInstanceUID)
            )
        )
        filepath = series_dir.joinpath(filename)

        status_ds = pydicom.Dataset()
        status_ds.Status = 0x0000

        if filepath.is_symlink():
            # Even a dangling link can redirect an incoming DICOM write.
            status_ds.ErrorComment = "SCP internal error - Unsafe storage path"
            status_ds.Status = 0xA700
            return status_ds

        if filepath.exists():
            # Do not rewrite an existing file, including an identical one.
            existing_ds = pydicom.dcmread(filepath)
            if existing_ds.to_json() == dataset.to_json():
                return status_ds

            filename = str(uuid.uuid4())
            filepath = series_dir.joinpath("orphan", filename)
            filepath.parent.mkdir(exist_ok=True)
            logging.warning(
                "DICOM file exists, storing in orphan directory: %s", filename
            )

        context = event.context
        meta = pydicom.Dataset()
        meta.MediaStorageSOPClassUID = dataset.SOPClassUID
        meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
        meta.ImplementationClassUID = pynetdicom.PYNETDICOM_IMPLEMENTATION_UID
        meta.TransferSyntaxUID = context.transfer_syntax

        # The following is not mandatory, set for convenience
        meta.ImplementationVersionName = pynetdicom.PYNETDICOM_IMPLEMENTATION_VERSION
        # The encoding given here must match the transfer syntax: save_as
        # refuses to convert between little and big endian.
        file_ds = pydicom.FileDataset(
            filepath,
            {},
            file_meta=meta,
            preamble=b"\0" * 128,
            is_implicit_VR=context.transfer_syntax.is_implicit_VR,
            is_little_endian=context.transfer_syntax.is_little_endian,
        )
        file_ds.update(dataset)

        try:
            # `enforce_file_format` ensures that a compliant File Meta
            # Information Header is written
            # Exclusive creation also rejects a link installed after the
            # earlier check; opening a path for an ordinary write would follow it.
            with filepath.open("xb") as output:
                file_ds.save_as(output, enforce_file_format=True)
            status_ds.Status = 0x0000  # Success

            logging.info("DICOM object received: %s", filepath)
        except OSError:
            logging.error("Could not write file to specified directory:")
            logging.error("    %s", filepath)
            logging.error(
                "Directory may not exist or you may not have write permission"
            )

            status_ds.ErrorComment = "SCP internal error - Unable to write file"
            status_ds.Status = 0xA700  # Failed - Out of Resources - IOError

        return status_ds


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
