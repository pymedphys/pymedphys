DICOM Files
===========

.. automodule:: pymedphys.cli.dicom
    :no-members:

The ``anonymise`` subcommand is a legacy interface. It prints a notice of its
limitations on standard error when it runs. Read its limitations in
:doc:`../../background/dicom-deidentification` before sharing output.

The ``dicom listen`` command accepts connections from the local computer only by
default (``127.0.0.1``). To receive data from another computer on a
trusted network, explicitly provide ``--host`` with the interface address,
or ``--host 0.0.0.0`` to listen on all interfaces. The listener does not
provide authentication and must not be exposed to the public internet.

The listener waits in the foreground while a background server handles
requests. Control access to the storage directory. File and folder names
can identify people. The listener refuses a linked destination file or a
series or conflict directory that resolves outside storage. It creates
each new file exclusively. Keep the directory tree stable during transfers.

A repeated object with the same dataset keeps the existing file and its
transfer syntax. A different dataset for the same instance goes into
the series' ``orphan`` folder. Check this folder and investigate storage
failures before resending. An interrupted write may leave a partial file.

The ``dicom send`` command checks communication with C-ECHO on a
separate connection before reading the files. If verification fails,
check the host, port, and AE title and confirm that the peer accepts
C-ECHO. Only status ``0x0000`` allows the command to proceed. Check
the log and the receiver even if the process exits normally. A successful
echo does not authenticate the destination or guarantee storage. Python
calls to ``DicomSender.send`` still negotiate storage directly.

The sender attempts to release an established connection on failure.
Earlier objects may already have been stored. Check what arrived before
retrying a batch.

For ``dicom send`` and ``dicom listen``, the standard C-STORE debug
messages no longer display instance identifiers. The sender reports
the input position and status code. Use ``--verbose`` before ``dicom``
to see successful transfers. Keep track of the order of your input
files. An invalid input is identified by its position, and the command
summarises file-reader warnings. Protect logs and check them before
sharing. Other tools, custom handlers, and the receiving system can
still record identifiers.

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: dicom
