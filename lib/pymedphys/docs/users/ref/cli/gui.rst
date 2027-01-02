Graphical apps
==============

After installing the ``user`` extra, run ``pymedphys gui`` to launch the
Streamlit app selector. See :doc:`the installation guide <../../get-started/quick-start>`
for environment setup. App-specific connections and configuration may also be
required.

If DICOM Explorer cannot read an upload, it stops with a generic error.
It does the same if the upload is missing the Patient ID or Patient's
Name attribute, or has more than one Patient ID. Empty values are
accepted.
The loader records only the exception class in its server warning. The
file picker can still show the filename, and successful uploads display
the original DICOM header. Keep screenshots and logs private.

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

Mosaiq logins on a shared server
--------------------------------

The GUI saves a Mosaiq login in the credential store of the operating system
account that runs it. On your own computer, that is your login. On a server,
everyone who opens the GUI uses the same login, whoever saved it.

- Let each person run the GUI on their own computer, or run a separate one
  for each person, under their own operating system account, that only they
  can reach.
- If people have to share one, let only those who may see that Mosaiq data
  reach the server.
- Use a Mosaiq account with read-only access.
- To remove a saved login, stop the GUI and delete the entries whose names
  contain ``PyMedPhys_SQLLogin_Mosaiq`` from that account's credential
  store, such as Credential Manager on Windows.

Selecting a Monaco plan
-----------------------

When reading Monaco plan folders directly, enter the complete ID after
the ``~`` in the patient folder name. This is a separate search from the
DICOM export search below. The picker matches the suffix literally using
the platform's usual case rules. For example, ``SYN[1]`` selects a folder
ending in ``~SYN[1]``. Choose the exact relative plan name shown, and
check any earlier selections made with brackets or wildcards. If the
selected plan is no longer in the folder, the picker clears the selection
and asks you to choose again. The search for exported DICOM plans does the
same.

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

If the app detects that a file can't be read, decoded, or converted, ends
partway through a row, or changed while it was read, it reports the file's
position in the selection and stops. Check access permissions, then select a
complete set of logs or another complete delivery source.

Not every incomplete file can be detected. One that is cut exactly at the
end of a row, or has lost whole rows, loads without a message. Compare the
number of parts, and the monitor units that each one delivered, with the
original delivery record, above all for a fraction that was interrupted.
The planned total alone can't show that a record is complete. Omitting part
of a fraction can change the comparison.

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
page updates. If it finds only one, it selects it. If that happens as you
click **Run Calculation**, it asks you to check the selection and click
again. If a selected recording is missing from the updated list, or its
label has changed, it clears the whole selection and shows an error until
you choose every part of the fraction again. It does the same
if a selected Mosaiq field is no longer listed with monitor units. If a file
goes just before it is read, the comparison stops. Restore the recording or
choose another complete record, then select every part again. Recordings
from the same second are listed with their paths. If you change patient and
come back, the earlier selection returns. The app can't do this after its
server restarts, so check the whole selection again then.

MetersetMap warns before the calculation if the reference and the evaluation
have different patient IDs. That can be right for a delivery recorded under
a quality assurance patient. The evaluation takes the reference's patient ID
again whenever the reference's changes, so type another ID after you choose
the reference. The report shows only the reference's patient ID.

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
