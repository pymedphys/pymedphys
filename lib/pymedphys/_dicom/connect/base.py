# Copyright (C) 2026 Matthew Jennings
# Copyright 2020 University of New South Wales, Ingham Institute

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

from pymedphys._imports import pynetdicom


def _storage_connection_handler():
    """Remove only pynetdicom's standard DIMSE dumps on this connection.

    The C-STORE dumps include instance UIDs. Resolve the standard handlers
    before opening the socket because pynetdicom logs and ignores errors
    in notification callbacks. Custom handlers remain the caller's concern.
    """
    received = pynetdicom.association.standard_dimse_recv_handler
    sent = pynetdicom.association.standard_dimse_sent_handler

    def on_open(event):
        event.assoc.unbind(pynetdicom.evt.EVT_DIMSE_RECV, received)
        event.assoc.unbind(pynetdicom.evt.EVT_DIMSE_SENT, sent)

    return pynetdicom.evt.EVT_CONN_OPEN, on_open


class DicomConnectBase:
    """Base class for DICOM connect module"""

    def __init__(self, host="127.0.0.1", port=8888, ae_title="PYMEDPHYSCONNECT"):
        """Create instance of a DicomConnect class

        Parameters
        ----------
        host : str, optional
            Host name or IP to connect to, by default "127.0.0.1"
        port : int, optional
            Port to connect to/listen on, by default 8888
        ae_title : str, optional
            AETitle of the calling/called application, by default "PYMEDPHYSCONNECT"
        """

        self.host = host
        self.port = port
        self.ae_title = ae_title

        logging.debug(
            "DicomConnect host: %s, port: %d, AE Title: %s",
            self.host,
            self.port,
            self.ae_title,
        )
