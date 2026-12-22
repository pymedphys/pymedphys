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

Use a private output directory and give the exporting account permission
to create and replace files there. Check the directory access control list
on Windows. On POSIX, new and replaced CSV files are readable and writable
only by their owner under a standard umask. Check older exports separately.

Allow space for both new files alongside any previous pair. Conversion
finishes writing both temporary files before replacing either destination.
The two replacements are separate. Run one conversion at a time for a
given destination and wait for success before reading the pair. If
replacement fails, repeat the conversion and check both files.

Conversion progress can identify local files. Set
``PYMEDPHYS_REDACT_TRF_PATHS=1`` before conversion to omit paths from
progress messages. Keep the CSV files and other diagnostics private.

Before indexing logfiles
------------------------

Use stable directories that only trusted operators can change. Check
imported index paths against the configured ``indexed`` directory. Correct
any entries pointing outside it before indexing. If a diagnostic ZIP is
rejected, check the original archive and its destination. Use ordinary
nested paths, without links, navigation components, or names that Windows
would rewrite. The archive is checked before extraction, but a failure
during extraction can leave partial files.

Use one indexer at a time. A centre called ``Site/North`` now uses the
single directory ``Site%2FNorth``. Before upgrading, check whether that
directory already belongs to a centre with a literal percent sign.
Indexing stops before moving a new file if its destination is already
indexed, occupied, or reached through a redirected subdirectory.
Compare the intake file, the original archive, and the index before
retrying. Keep both records until you have resolved the conflict.

Earlier logs stay where they are. The MetersetMap search expects one
directory level for the centre and can miss earlier records in nested
folders. Check the selection against the original records and upload
the appropriate TRF directly if necessary.
