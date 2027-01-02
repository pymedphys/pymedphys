Elekta Binary Logfiles
======================

.. automodule:: pymedphys.cli.trf
    :no-members:

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: trf

Before exporting CSV files
--------------------------

The ``to-csv`` command refuses a logfile that ends within its header or
partway through a row, as an interrupted copy can. It names each file that it
can't convert, converts the others, and then exits with status 1. The status is
also 1 if a name or pattern matches no file. It can't recognise a file that is cut
exactly after the header or between rows, so compare the monitor units with the
original delivery record. Delete any CSV file that an earlier version wrote
from a logfile that is now refused, as the command leaves it in place.

Use a private output directory and give the exporting account permission
to create and replace files there. Check the directory access control list
on Windows. On POSIX, new and replaced CSV files are readable and writable
only by their owner under a standard umask. Check older exports separately.

Allow space for both new files alongside any previous pair. Conversion
finishes writing both temporary files before replacing either destination.
The two replacements are separate, with the table first. Run one
conversion at a time for a given destination and wait for success before
reading the pair. If a conversion fails, repeat it and check both files.

- If writing either file or replacing the table fails, both previous
  files remain.
- If replacing the header fails, the new table remains beside the
  previous header, or without a header.

Conversion progress can identify local files. Set
``PYMEDPHYS_REDACT_TRF_PATHS=1`` before conversion to omit paths from
progress messages. A file that can't be converted is then named by its
position instead, in the order given, with the matches of each wildcard
sorted by name. Keep the CSV files and other diagnostics private.

Before indexing logfiles
------------------------

Use stable directories that only trusted operators can change. Check
imported index paths against the configured ``indexed`` directory. Correct
any entries pointing outside it before indexing. If a diagnostic ZIP is
rejected, check the original archive and its destination. Use ordinary
nested paths, without links, navigation components, or names that Windows
would rewrite. Names that differ only in case, and a file name also used
as a folder, are rejected too. Extraction also stops if an archived ZIP
has the same name, or if a different logfile of that name is waiting in
``to_be_indexed``. The archive is checked before extraction, but a failure
during extraction can leave partial files.

Use one indexer at a time. A centre called ``Site/North`` now uses the
single directory ``Site%2FNorth``. Before upgrading, check whether that
directory already belongs to a centre with a literal percent sign.
Indexing stops before moving a new file if its destination is already
indexed, occupied, or reached through a redirected subdirectory.
Destinations that differ only in letter case count as the same one.
Before the first move, each run resolves every path in the index. This can
take longer when a large archive is on a network drive.
Compare the intake file, the original archive, and the index before
retrying. Keep both records until you have resolved the conflict.

After a failure, check what remains before you run the command again:

- **The index could not be written.** The previous index and the incoming
  logfile remain. New empty folders can remain under ``indexed``.
- **The logfile could not be moved after the index was written.** The new
  index entry points to a missing file, and the incoming logfile remains.
  Move the logfile to the path in its index entry, or remove the entry.
- **A diagnostic ZIP was rejected.** The ZIP remains in the intake folder
  and none of its logfiles are extracted. ZIPs handled before it have
  already been extracted and archived.
- **Extraction failed, or the ZIP could not be archived.** Some or all of
  its logfiles can be in ``to_be_indexed`` while the ZIP remains in the
  intake folder. Compare them with the ZIP before indexing. Delete any
  incomplete logfile before extracting again.
- **A logfile could not be set aside.** Logfiles without a field label or a
  Mosaiq record, and those that cannot be read, move to separate folders. If
  a different file with the same name is already there, both files remain.
  Rename one of them before retrying. If the same logfile is already there,
  only the incoming copy is deleted.

If the process is stopped abruptly, hidden temporary files ending in
``.tmp`` can also remain beside the index or the CSV files. On Windows
the CSV ones are inside a temporary folder. They can hold patient details.

Earlier logs stay where they are. The MetersetMap search expects one
directory level for the centre and can miss earlier records in nested
folders. Check the selection against the original records and upload
the appropriate TRF directly if necessary.
