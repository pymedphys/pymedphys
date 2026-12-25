iCom listener
=============

Before starting the listener, choose a private directory that other
accounts cannot modify. On POSIX systems the listener requests owner
access only for new archive directories (mode 0700) and creates each
compressed recording with mode 0600. This also covers records set aside
for manual review and files saved after a name collision. Check the
account used by other tools that read these recordings. On Windows,
configure access through the directory permissions.

Use one recording account per archive root or give each account a
separate root. A directory created by one listener can prevent another
account from saving a delivery. Test each listener with synthetic data
before recording. If the listener cannot write to a directory, it logs
the failure and continues without retrying that delivery.

An identical, readable listener archive is left in place. If its name is a
symbolic link, the listener treats it as unavailable for comparison
and saves the incoming record in ``archive_path_collision``. Review
the permissions on existing directories and recordings separately.
Protect the live capture and operator logs as well.

.. automodule:: pymedphys.cli.icom
    :no-members:

For each source IP address the listener keeps the last accepted message
to recognise duplicates and check the next counter. The counter wraps
from 255 to 0. An identical repeat is ignored. The active delivery is
stored separately until it ends, so memory use can still grow during a
long recording. Restart the listener after upgrading to use the shorter
history. Existing recordings need no conversion.

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: icom
