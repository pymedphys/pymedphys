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
can identify people. The listener refuses a linked destination file, a
patient, study, or series directory that resolves outside storage or can't
be resolved, or a symbolic link or junction at the conflict directory, even
if the target is inside storage. It follows a patient, study, or series link
that stays inside storage. Keep the directory tree stable during transfers.
The listener can't detect a folder that changes while it stores a file.

The listener writes a temporary file in the destination directory and closes
it before installing it without replacing another file. On POSIX the storage
filesystem must support hard links and the new file is private to its owner.
On Windows, check directory permissions. If the process stops abruptly,
check for leftover ``.pymedphys-`` temporary files after stopping all writers.

The listener checks for duplicates at the destination it builds from the
patient, study, series, SOP class prefix, and SOP instance. It does not
search other folders or prefixes for a reused SOP Instance UID. Check the
source if an instance arrives under different identifiers.

When pydicom's dataset JSON matches, the listener checks the stored media
storage SOP class and instance UIDs. It refuses the transfer if either is
missing or inconsistent. Check the stored file before retrying.

The listener writes each value that it hasn't decoded as it arrived. It
still writes its own file header, and can change padding or the order of
elements, so the file isn't a copy of the whole byte stream. It decodes
values to compare an object with a stored one. If the character set can't
decode some text, the two objects never match, even if they are identical.
Values that pydicom keeps as bytes, such as private ones that it doesn't
recognise, match if their bytes do. Decimal strings that differ only
beyond double precision, in about the sixteenth digit, are.

The listener keeps one copy when the datasets match and both transfer
syntaxes use the same known native byte order. For example, a retransmission
with explicit VR can keep the original implicit VR little-endian file.
Changing byte order can change a dose even when the pixel bytes match.
The listener therefore saves a separate file in the series' ``orphan``
folder when the byte order changes, the encoding cannot be compared, or
the datasets differ. It does not convert pixels to decide whether two
images are equivalent. Each conflicting transfer creates a new file,
including a retry. Check this folder and available space before resending.

The sender attempts to release an established connection on failure.
Earlier objects may already have been stored. Check what arrived before
retrying a batch.

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: dicom
