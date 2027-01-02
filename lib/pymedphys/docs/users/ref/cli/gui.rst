Graphical apps
==============

After installing the ``user`` extra, run ``pymedphys gui`` to launch the
Streamlit app selector. See :doc:`the installation guide <../../get-started/quick-start>`
for environment setup. App-specific connections and configuration may also be
required.

Serving the apps
----------------

By default, ``pymedphys gui`` listens only on the loopback address
``127.0.0.1``, so only the computer that runs it can connect. It also restricts
the WebSocket connections used to run the apps to requests addressed to
``localhost`` or ``127.0.0.1``, protecting those connections against DNS
rebinding. It turns off Streamlit's usage statistics.

To serve other computers, for example from a department server, pass the
address to listen on with ``--address``. This serves every IPv4 interface on
port 8501:

.. code:: bash

    pymedphys gui --address 0.0.0.0 --port 8501

.. warning::

   The apps have no login and handle patient data. Anyone who can reach the
   address and port can use every app and download its outputs, and the
   connection is unencrypted HTTP. Serve on another address only on a network
   where that is acceptable.

With ``--address``, Streamlit accepts WebSocket connections addressed to any
host name. To accept only the names that clients use, set ``server.allowedHosts`` in
Streamlit's configuration file, ``.streamlit/config.toml`` in the home
directory of the user who runs the GUI:

.. code:: toml

    [server]
    allowedHosts = ["physics-server", "physics-server.example.org"]

``pymedphys gui`` passes ``server.address``, ``browser.gatherUsageStats``, and,
without ``--address``, ``server.allowedHosts`` to Streamlit on the command
line, so these settings override Streamlit's configuration files and
environment variables.

Finding MetersetMap records
---------------------------

When searching Monaco DICOM exports, iCOM archives, or indexed TRF files,
enter one full patient ID as stored before the underscore in the filename
or folder. Check the stored prefix if export or indexing changed the ID.
The search follows the platform's usual case rules. For example, on
Windows, ``pat001`` normally finds ``PAT001_plan.dcm``.

The search treats ``*``, ``?``, and brackets literally. It rejects directory
separators, a null character, and the IDs ``.`` and ``..``. Check the records
used in earlier comparisons that relied on patterns. A wildcard could
select files from several patients. Verify each selection against the
source records and repeat uncertain comparisons.

MetersetMap patient names
-------------------------

.. warning::

   Treat MetersetMap PNG and PDF reports as confidential patient records.
   They include the reference patient ID and, when available, the reference
   patient's name. The reference and evaluation labels can include plan
   names. A missing name or a font notice still leaves an identified report.
   Store and share reports only through your organisation's approved systems.

A DICOM patient name can contain alphabetic, ideographic, and phonetic
forms separated by ``=``. MetersetMap shows the alphabetic family and
given names on the DICOM page, in the overview, and in the PNG and PDF
headers for the reference plan. For example, ``Yamada^Tarou=山田^太郎``
appears as ``YAMADA, Tarou``.

- A family name alone takes priority. ``Yamada=山田^太郎`` gives ``YAMADA``.
  A comma can be part of a family name. Only ``^`` separates components,
  so ``Part, Two=Alias^Test`` gives ``PART, TWO``.
  An explicitly empty given name keeps the comma, as in ``Sample^^Middle``.
- MetersetMap skips forms with neither a family nor a given name.
  If it skips the alphabetic form, it prefers the first usable form
  containing ``^`` (``=山田^太郎`` gives ``山田, 太郎``). Otherwise it shows
  the first available family name in upper case. For example,
  ``=山田=^^ミドル`` gives ``山田`` because the last form has only a middle name.
- If no form has a family or given name, the label is ``(no patient name)``.

The report uses the same single representation as the reference plan
on screen, including a usable ideographic or phonetic form when the
alphabetic form lacks both names. It never fills in a missing component
from another form or from the evaluation patient. Dollar signs in the
header are literal text. If rendering fails, the app withholds both
report files and gives a message without the identifying labels.

The browser and the report can use different fonts. If the report's
primary font lacks a character in the name, the PNG and PDF show
``(name unavailable in report font)`` in its place. This applies to all
reference inputs, including native Monaco and MOSAIQ names. Only DICOM
names use the component groups described above.
The PDF embeds the selected font even when Matplotlib is configured
to use only the 14 core PDF fonts. Those fonts can turn different
characters into identical question marks.

The report fits the whole header on the page by reducing the text size
down to 10 points. If the name still does not fit, the PNG and PDF show
``(name too long for report)``. Both keep the patient ID and the reference
and evaluation labels. If those fields cannot fit, or the report's fonts
cannot draw them, the app stops before saving either report. A font can
lack a character, or have a letter and its accents but no positions for
them, so that the accents fall on each other or beside the letter.
STIXGeneral does this for the Vietnamese "ẫ". Ask the person responsible for the server to choose a
font that draws the label, such as DejaVu Sans, or use another label.

Check the ID and plan against the source records before filing the
report. Recheck earlier reports whose labels mixed forms, showed missing
characters, or cut off a name. The label does not affect the MetersetMap
or gamma calculation.

Exporting a Monaco archive
--------------------------

In **Anonymising Monaco Backend Files**, use a stable copy of the
selected folder. A symbolic link or a Windows junction at its root or
anywhere inside stops the copy. If a folder cannot be checked, verify
that you can read the whole tree and try again. Check that every file
belongs to the intended export.

Choose a private destination that you control. The app can create a
missing folder. On POSIX it requests mode ``0700`` for the destination
and ``0600`` for the new ZIP. Check the permissions on existing folders,
the parents of the destination, and any Windows access rules separately.
If an archive already exists, check it before choosing whether to delete
it. Wait for the app to report completion before opening the ZIP.

The app skips DICOM files by extension and replaces the demographic
file. Names and contents can still identify someone. Keep the archive
private and inspect the whole export before sharing it.

DICOM RT viewer diagnostics
---------------------------

The separate experimental DICOM RT viewer shows the entered paths.
Keep them out of shared screenshots. If loading fails, check local
access to the chosen files and the DICOM attributes named by the
viewer. An unreadable CT or RT Structure Set clears the display.
An unreadable RT Dose leaves the CT visible without a dose overlay.
A file reader's error text and filenames are omitted from these
messages. Older ``ct_volume.dat`` files are ignored and left in place.
Protect any existing copies.

Command line options
--------------------

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: gui
