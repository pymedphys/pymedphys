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

Selecting a Monaco plan
-----------------------

When reading Monaco plan folders directly, enter the complete ID after
the ``~`` in the patient folder name. This is a separate search from the
DICOM export search below. The picker matches the suffix literally using
the platform's usual case rules. For example, ``SYN[1]`` selects a folder
ending in ``~SYN[1]``. Choose the exact relative plan name shown, and
check any earlier selections made with brackets or wildcards.

Use a stable copy of the export in an access-controlled directory. Keep
one ordinary patient folder per ID, with an ordinary ``plan`` folder
and a separate regular demographic file. For a folder named
``label~marker~suffix`` the reader still uses ``demographic.marker``.
Each time it displays a name, the picker reads and checks the demographic
file again. Links and junctions can redirect reads to another record. The picker
rejects linked patient and plan folders and checks the selected file's
resolved location. The reader refuses linked demographic files.
Use separate copies for plans and demographic files. Multiple hard links
are refused even when both names are inside the export.
Check the site, access permissions, and export layout if a record is
missing. Obtain a fresh copy if in doubt.

After replacing an export, confirm the identity against the source
before selecting a plan. Other sessions also read the latest record
when they next run the picker.

Sessions and downloads
----------------------

A new browser session reads its own experimental iCOM and iView data.
Use a new session for an updated export. Concurrent sessions can each
hold a copy of a large table in server memory. Keep the iView export
unchanged during selection. The Explorer checks XML and JPG locations
when listing them and XML again at preview. It skips files it cannot
verify and files with multiple hard links, including links within the
export. XML previews accept up to 32 MiB, using XML encoding declarations
and byte-order marks, with UTF-8 as the default. Use an approved local
viewer for larger files.

The Explorer opens a new DBF reader for each request. Check the
configured location and the expected table name if a lookup fails.
The error omits the path. If a record can't be read, check the table for
damage against the original export. The error doesn't quote the record.

Experimental MOSAIQ Claude Chat uses the operator's shared
``ANTHROPIC_API_KEY`` when configured. Otherwise enter a key for the
current session. Restart shared servers after upgrading and rotate any
key that might have been shared. Session isolation does not restrict
access to the server or its files.

The connection setting limits each session's Anthropic client. Two sessions
with the default of two connections each can open four connections using
the same server key. Allow for all sessions when choosing a limit and
check the account's request and token quotas separately.

The Mosaiq input in MetersetMap opens a separate SQL connection for
each request and keeps it through field selection and delivery reads.
Looking up a patient name for a TRF still uses the session's connection.
Check server capacity for simultaneous users. If a plan was overwritten
under the same name after **Search Monaco file export location** read
it, check which revision earlier comparisons used and repeat any
uncertain comparisons.

In DICOM Pseudonymisation, save each numbered ZIP from the sidebar
before refreshing. Each preparation has a new random identifier. A
batch closes after the file that takes the input past 50,000,000 bytes,
so a ZIP can be larger. Check all parts against the intended input and
read the app's limitations before sharing files.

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

A DICOM patient name can contain alphabetic, ideographic, and phonetic
forms separated by ``=``. MetersetMap shows the alphabetic family and
given names on the DICOM page, in the overview, and in the PNG and PDF
headers for the reference plan. For example, ``Yamada^Tarou=山田^太郎``
appears as ``YAMADA, Tarou``.

- A family name alone takes priority. ``Yamada=山田^太郎`` gives ``YAMADA``.
  An explicitly empty given name keeps the comma, as in ``Sample^^Middle``.
- MetersetMap skips forms with neither a family nor a given name.
  If it skips the alphabetic form, it prefers the first usable form
  containing ``^`` (``=山田^太郎`` gives ``山田, 太郎``). Otherwise it shows
  the first available family name in upper case. For example,
  ``=山田=^^ミドル`` gives ``山田`` because the last form has only a middle name.
- If no form has a family or given name, the label is ``(no patient name)``.

Check the patient ID against the source plan, especially if a font cannot
display the name. Recheck earlier reports whose labels mixed forms. The
label does not affect the MetersetMap or gamma calculation.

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
