# Copyright (C) 2026-2027 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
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

import contextlib
import logging
import pathlib
import socket
import sys

from pymedphys._imports import pydicom, pynetdicom

from pymedphys._dicom.anonymise.diagnostics import (
    redacted_pydicom_diagnostics,
    report_errors_by_type,
)
from pymedphys._dicom.connect.base import DicomConnectBase, _storage_connection_handler
from pymedphys._dicom.connect.diagnostics import transfer_command_diagnostics


@contextlib.contextmanager
def _release_after_operation(association):
    """Preserve a failed operation even if its release also fails."""
    try:
        yield
    except BaseException:
        try:
            association.release()
        except Exception:  # pylint: disable=broad-exception-caught
            # The transfer error is primary. A peer's error may contain source data.
            logging.error("Could not release DICOM association after an error")
        raise
    association.release()


class DicomSender(DicomConnectBase):
    """Class which provides SCU functionality to send DICOM objects"""

    def verify(self):
        """Check application communication on a separate association.

        Only a C-ECHO response with status 0x0000 is successful (DICOM
        PS3.7, 9.1.5.1.4). This does not authenticate a peer or test
        storage. Exceptions raised by the transport propagate to the caller.

        Returns
        -------
        bool
            False if negotiation fails or the response lacks the success code.
        """

        ae = pynetdicom.AE(ae_title=self.ae_title)
        ae.requested_contexts = pynetdicom.VerificationPresentationContexts

        # Associate with a peer DICOM AE
        assoc = ae.associate(self.host, self.port, ae_title=self.ae_title)

        if not assoc.is_established:
            return False

        with _release_after_operation(assoc):
            status = assoc.send_c_echo()
            # A response with a failure Status is not successful verification.
            return status is not None and getattr(status, "Status", None) == 0x0000

    def send(self, dcm_files):
        """Send each DICOM object to the configured DICOM location.

        Negotiate storage directly, without calling ``verify``. If a read
        or transfer fails, release is attempted before the error propagates.
        Earlier objects may already have arrived. A status other than
        0x0000 is logged as a warning and returned, and doesn't raise.
        After a response without a status, nothing more is sent.

        pynetdicom's own log records can hold an object's identifiers. Only
        the ``pymedphys dicom send`` command removes them.

        Parameters
        ----------
        dcm_files : list
            list of str, pathlib.Path or pydicom.Dataset to send

        Returns
        -------
        list
            List containing status objects for each DICOM file sent

        Raises
        ------
        TypeError
            Raised if any of the dcm_files are not of type str, pathlib.Path or
            pydicom.Dataset
        RuntimeError
            Raised if the association ends, or a response has no status,
            before every object is sent.
        """
        transfer_syntax = [pydicom.uid.ImplicitVRLittleEndian]

        ae = pynetdicom.AE()

        for context in pynetdicom.StoragePresentationContexts:
            ae.add_requested_context(context.abstract_syntax, transfer_syntax)

        assoc = ae.associate(
            self.host,
            self.port,
            ae_title=self.ae_title,
            evt_handlers=[_storage_connection_handler()],
        )

        statuses = []
        answered = True
        if assoc.is_established:
            with _release_after_operation(assoc):
                for number, dataset in enumerate(dcm_files, 1):
                    if not isinstance(dataset, (pydicom.Dataset, pathlib.Path, str)):
                        raise TypeError(
                            "dcm_files must be  str, pathlib.Path or pydicom.Dataset"
                        )

                    # A response without a status can come before the
                    # association shows that it has ended.
                    if not (answered and assoc.is_established):
                        logging.error(
                            "The transfer stopped early, so DICOM object %d and any "
                            "after it were not sent. Check the receiver before you "
                            "send an earlier one again.",
                            number,
                        )
                        raise RuntimeError(
                            "The DICOM transfer stopped before every object was sent."
                        )
                    logging.debug("Sending DICOM object %d", number)
                    with redacted_pydicom_diagnostics():
                        if not isinstance(dataset, pydicom.Dataset):
                            dataset = pydicom.dcmread(dataset)
                        response = assoc.send_c_store(dataset)
                    statuses.append(response)
                    answered = getattr(response, "Status", None) is not None
                    _log_storage(number, response)

        return statuses


@report_errors_by_type
@transfer_command_diagnostics()
def send_cli(args):
    """Send files from the command line to the DICOM location"""

    # Start the listener
    dicom_sender = DicomSender(host=args.host, port=args.port, ae_title=args.aetitle)

    # Check we can contact the listener
    try:
        if not 0 < args.port < 65536:
            raise ValueError("The port must be from 1 to 65535.")
        verified = dicom_sender.verify()
    except (socket.gaierror, ValueError) as error:
        # No file has been read, so this can only quote the host, port, or AE
        # title. It's the only explanation of a mistake in them.
        logging.error("Could not connect to the DICOM receiver: %s", error)
        raise
    if not verified:
        logging.error(
            "DICOM verification failed. No files were sent. Check the host, port, "
            "and AE title, and that the receiver accepts C-ECHO."
        )
        sys.exit(1)

    # Prepare the DICOM file (check that all files are valid DICOM)
    dcm_file_paths = []
    for number, dcm_file in enumerate(args.dcmfiles, 1):
        dcm_file_path = pathlib.Path(dcm_file)
        try:
            pydicom.dcmread(dcm_file_path)
        except pydicom.errors.InvalidDicomError:
            logging.error(
                "Invalid DICOM file provided at position %d. No files were sent.",
                number,
            )
            sys.exit(1)

        dcm_file_paths.append(dcm_file_path)

    # Send the files
    statuses = dicom_sender.send(dcm_file_paths)
    if dcm_file_paths and not statuses:
        logging.error(
            "Could not establish a DICOM storage association. No files were sent."
        )
        sys.exit(1)
    # Without a known final status, the receiver may have stored the object.
    stored = [_was_stored(response) for response in statuses]
    if False in stored:
        logging.error(
            "%d of %d files were not stored.", stored.count(False), len(stored)
        )
    if None in stored:
        logging.error(
            "Storage was not confirmed for %d of %d files. The receiver may have "
            "stored them.",
            stored.count(None),
            len(stored),
        )
    if not all(stored):
        logging.error("Check the receiver before you send a file again.")
        sys.exit(1)


def _log_storage(number, response):
    status = getattr(response, "Status", None)
    if not isinstance(status, int):
        logging.warning(
            "No C-STORE status for DICOM object %d: storage not confirmed", number
        )
        return

    # Only 0x0000 is unqualified success (PS3.4, B.2.3).
    level = logging.INFO if status == 0x0000 else logging.WARNING
    outcome = {True: "stored", False: "not stored", None: "storage not confirmed"}[
        _was_stored(response)
    ]
    if outcome == "stored" and status != 0x0000:
        outcome = "stored with a warning"
    logging.log(
        level, "DICOM object %d C-STORE status 0x%04X: %s", number, status, outcome
    )


def _was_stored(response) -> bool | None:
    """Return None if the response doesn't say whether the object was stored.

    A warning status, such as 0xB000, still means that it was.
    """
    status = getattr(response, "Status", None)
    if not isinstance(status, int):
        return None
    if status == 0x0000:
        return True
    category = pynetdicom.status.code_to_category(status)
    return {"Warning": True, "Failure": False}.get(category)
