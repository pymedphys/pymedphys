# Copyright (C) 2019 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import pymedphys._icom.listener


def icom_cli(subparsers):
    icom_parser = subparsers.add_parser(
        "icom", help="Utilities for interfacing with Elekta's iCom protocol."
    )
    icom_subparsers = icom_parser.add_subparsers(dest="icom")

    icom_listen(icom_subparsers)

    return icom_parser


def icom_listen(icom_subparsers):
    description = (
        "Connect to an Elekta iCOM stream and archive deliveries by Patient ID "
        "and name. With a consistent Patient ID, the listener discards readable "
        "records with two or more samples and no increase in monitor units (MU). "
        "It keeps a single readable sample even at zero MU. "
        "If the ID is unreadable or changes during a "
        "delivery, the listener keeps the complete record for manual review "
        "in unknown_error_in_record/invalid_patient_id, even when no monitor "
        "units were delivered. "
        "WARNING: This listener is susceptible to the bug "
        "documented at <https://github.com/pymedphys/pymedphys/issues/849>."
    )
    parser = icom_subparsers.add_parser(
        "listen", help=description, description=description
    )

    parser.add_argument("ip", help="The IP address of the Linac.")
    parser.add_argument(
        "directory", help="The output directory to store the iCom records."
    )
    parser.set_defaults(
        func=pymedphys._icom.listener.listen_cli  # pylint: disable = protected-access
    )
