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

Loading TRF logfiles
--------------------

MetersetMap and the experimental TRF Explorer accept up to 512 MiB per
TRF file. This applies to uploads and to logfiles selected from the
index. Streamlit can set a lower upload limit with
``server.maxUploadSize`` (200 MB by default). It receives the upload
before the app can check it. The server also needs memory for the decoded
tables of every selected file, about 15 to 40 times the size of the files.
A 30 minute recording of 32 MB needed about 1 GB. Choose files that the
server has the memory for, and lower ``server.maxUploadSize`` to suit it.

If a file cannot be loaded, is damaged, ends partway through a row, or
changes while it is read, the app reports its position in the selection and
stops. A file that is cut exactly at the end of a row, or has lost whole
rows, can't be recognised. Compare its size with the original's, and check
the monitor units against the plan. Check access permissions too. Select a complete set of logs or another
complete delivery source. Omitting part of a fraction can change the
comparison.

Rechecking an updated delivery
------------------------------

In 0.41.0 MetersetMap could keep an earlier delivery when a file was
replaced or a Mosaiq field was corrected. Select the current records,
verify their monitor units against the source, and repeat affected
comparisons. The app now converts the supplied TRF, iCOM, Monaco TEL,
and Mosaiq inputs each time it loads them. The full TRF header and
table are read again too. Reruns may take longer. The app still caches
calculated MetersetMaps and gamma results across sessions.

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

Checking iCOM recordings
------------------------

For a fraction recorded in several parts, select every part in delivery
order. Check the number of recordings on the report and verify the total
monitor units against the source.

MetersetMap looks for iCOM and indexed TRF recordings again each time the
page updates. If a selected one is missing from that list, it clears the
whole selection and shows an error until you choose again. If a file goes
just before it is read, the comparison stops. Restore the recording or choose another
complete record, then select every part again. Recordings from the same
second are listed with their paths. If you change patient and come back,
the earlier selection returns. The app can't do this after its server
restarts, so check the whole selection again then.

The iCOM listener writes each file as a single XZ stream. Files joined
from separately compressed parts can hold several streams with padding
between them, and the reader in 0.41.0 could stop at the padding.
``xz -lv recording.xz`` lists each stream and the padding after it.
Repeat comparisons that used a file with padding before its last stream.

MetersetMap and the experimental iCOM tools accept up to 128 MiB on disk
and 256 MiB of decompressed data per archive. The XZ decoder can use up
to 128 MiB per stream. Each MetersetMap selection can contain up to
256 MiB after decompression across all its files. Parsing, holding the
deliveries, and comparing them require additional memory.

If MetersetMap reports that it has no permission to read a recording,
ask the person responsible for the server to give the account that runs
PyMedPhys read access to the file. For any other failure, check the
complete archive for damage and confirm its size with them. Restore
the recording from the original capture or choose a different complete
record of the fraction. Omitting a part can change the result.

Command line options
--------------------

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: gui
