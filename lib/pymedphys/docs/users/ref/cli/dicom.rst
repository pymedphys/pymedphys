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
recognise, match if their bytes do. Two different decimal strings match if
they round to the same double-precision number, which takes a difference in
about the sixteenth digit.

The listener keeps one copy when the datasets match and both transfer
syntaxes use the same known native byte order. For example, a retransmission
with explicit VR can keep the original implicit VR little-endian file.
Changing byte order can change a dose even when the pixel bytes match.
The listener therefore saves a separate file in the series' ``orphan``
folder when the byte order changes, the encoding cannot be compared, or
the datasets differ. It does not convert pixels to decide whether two
images are equivalent. Each conflicting transfer creates a new file,
including a retry. Check this folder and available space before resending.

The ``dicom send`` command needs at least one file. It checks communication
with C-ECHO on a separate connection before reading the files. If
verification fails, check the host, port, and AE title and confirm that the peer accepts
C-ECHO. Only status ``0x0000`` allows the command to proceed. The command
exits with status 1 if verification fails, an input isn't a DICOM file, the
storage connection can't be made or ends early, or the receiver refuses an
object or doesn't confirm that it stored it. After a response without a
status, it sends nothing more. Check the receiver even if the command succeeds. A successful
echo does not authenticate the destination or guarantee storage. Python
calls to ``DicomSender.send`` still negotiate storage directly.

The sender attempts to release an established connection on failure.
Earlier objects may already have been stored. Check what arrived before
retrying a batch.

The sender reports each object by its input position and status code, so
keep track of the order of your input files. A status such as ``0xB000``
means that the receiver stored the object with a warning, for example after
changing a value. A status such as ``0xA700`` means that it didn't store the
object. Without a final response, or with a status that isn't a success, a
warning, or a failure, the object may have arrived, and the log says ``storage not
confirmed``. Look for it at the receiver before sending it again. Use
``--verbose`` before ``dicom`` to see successful transfers too. A file that isn't DICOM is identified by its
position. Any other error ends the command and is reported by its type
alone. The listener refuses an object that lacks an identifier it needs, with
status ``0xC211``. It stores a malformed value as it arrived, and can refuse
to compare a repeat of that object with the stored one.

The ``dicom send`` and ``dicom listen`` commands leave an object's
identifiers and other values out of their own messages, and out of those
from pydicom and pynetdicom. Connection problems are still explained, such
as an unknown host, a refused connection, or a rejected AE title. With
``--debug``, the log lists the AE titles, addresses, and SOP classes that
each side proposes, without any user name or password. Python code that uses ``DicomSender`` or
``DicomListener`` still receives pynetdicom's messages, which can hold
identifiers. Protect logs and check them before sharing. Other tools and
the receiving system can still record identifiers.

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: dicom
