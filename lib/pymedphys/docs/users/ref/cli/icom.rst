iCom listener
=============

Before starting the listener, choose a private directory that other
accounts cannot modify. On POSIX systems the listener requests owner
access only for new archive directories (mode 0700) and creates each
compressed recording with mode 0600. This also covers records set aside
for manual review and files saved after a name collision. Check the
account used by other tools that read these recordings. On Windows,
configure access through the directory permissions.

An identical, readable archive is left in place. If its name is a
symbolic link, the listener treats it as unavailable for comparison
and saves the incoming record in ``archive_path_collision``. Review
the permissions on existing directories and recordings separately.
Protect the live capture and operator logs as well.

.. automodule:: pymedphys.cli.icom
    :no-members:

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: icom
