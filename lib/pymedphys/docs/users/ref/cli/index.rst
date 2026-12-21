=============
CLI Reference
=============

The top-level help below is generated from the current CLI parser. The pages
in this section provide detailed help for selected user commands:

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :nosubcommands:

This presents what to write into the command prompt to use that CLI command.


.. toctree::
    :maxdepth: 1

    gui
    dicom
    trf
    icom
    pinnacle
    pseudonymisation


.. _cli-config-encoding:

Configuration file encoding
---------------------------

PyMedPhys reads ``~/.pymedphys/config.toml`` and every ``redirect`` target as
UTF-8, as TOML requires. Each file can start with a byte-order mark.
The GUI's Mosaiq setup saves the selected file at the end of the redirect
chain. Experimental pseudonymisation saves settings in the per-user file,
which can replace a redirect. Both write UTF-8 without a byte-order mark.

Earlier versions used Python's default encoding. On Windows this could
be a legacy code page such as Windows-1252. ASCII text is unchanged,
but names and paths saved in Windows-1252 can change in two ways.

- An invalid UTF-8 sequence stops the command or app with
  ``UnicodeDecodeError``. For example, Windows-1252 encodes ``ô`` as a
  single byte ``F4``.
- Valid UTF-8 bytes can silently change the text. The two characters
  ``Â£`` (bytes ``C2 A3``) become ``£``.

Before upgrading, convert each legacy file, even if it opens without error.

1. Open the original file and every redirect target in a text editor.
   Select the original encoding of each file, such as Windows-1252.
2. Check all site names, folder names, and paths.
3. Save each file as UTF-8. In Notepad, choose **Save as** and set
   **Encoding** to **UTF-8**.

Saving settings
---------------

Mosaiq setup and experimental pseudonymisation take turns saving settings.
Each writer reads the latest settings under a lock before updating them.
Two updates to the same Mosaiq site use the last saved connection details.
Other sites and settings survive. The first writer to create a pepper or
date offset stores the value that later callers use.

If A redirects to B and B redirects to C, Mosaiq setup through A locks
all three files. This keeps the site visible through A even if another
session saves its first pseudonymisation setting in B, replacing the
redirect there. Pseudonymisation locks its own per-user file and needs
only read access to the files it copies settings from.

Keep each lock file beside its configuration file (for example,
``.config.toml.lock``). Give Mosaiq setup permission to create and open
these files at every redirect and at the destination. The operating
system releases a lock when the writer closes the file or exits.
An editor that ignores these locks can still overwrite changes.

Both tools write a temporary file beside the destination, then replace
the destination in one operation.
If a write fails, the previous file remains intact. The account saving
the file needs permission to create and replace files in that directory.
Symbolic links still point to the updated file. A save stops if the file
has several hard links, because replacement would update only one name.

On POSIX systems a new file is private to the user. Replacing an existing
file preserves its owner, group, and ordinary permission bits or fails.
For a shared configuration, use the file owner's account for saves.
Group write access alone may be insufficient. If you use custom access
control lists, check directory inheritance and the permissions of the
replacement file. On Windows, if another program has the file open and
prevents replacement, close it and retry the save.
