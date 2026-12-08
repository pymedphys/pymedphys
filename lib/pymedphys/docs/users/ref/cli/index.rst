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

PyMedPhys reads ``~/.pymedphys/config.toml``, and any file that it
``redirect`` s to, as UTF-8, as the TOML format requires. A byte-order mark at
the start of a file is accepted. The command line (which reads the file before
running most commands), the graphical apps and the experimental
pseudonymisation tool also write it as UTF-8.

Earlier versions read the file in Python's default text encoding, which on
Windows is the ANSI code page, such as cp1252, unless Python's UTF-8 mode is
on. A file that holds only ASCII characters is read the same way by both. A
file with non-ASCII characters, such as accented letters in a site name or a
folder name, is read in one of two ways by this version:

- A byte sequence that is not valid UTF-8, which is what an accented letter
  saved in the ANSI code page usually gives, stops the command or app with
  ``UnicodeDecodeError``.
- A byte sequence that is valid UTF-8 is read without an error as the
  character that UTF-8 gives it. A file saved in the ANSI code page that
  contains the two characters ``Â£`` (bytes ``C2 A3``) is read as ``£``.
  Names and paths in such a file change with no error.

To convert a file that was saved in the ANSI code page:

1. Open the original file, and each file that it redirects to, in a text
   editor that lets you choose the encoding used to read the file, and choose
   the ANSI code page that it was saved in, such as Windows-1252.
2. Check that every site name, folder name and path with a non-ASCII
   character reads correctly.
3. Save the file as UTF-8: in Notepad, **Save as** with **Encoding** set to
   **UTF-8**.

Do this for every ``config.toml`` that holds non-ASCII text, including the
files that a ``redirect`` points to, even when no error is shown.
