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
from another form or from the evaluation patient.

The browser and the report can use different fonts. If the report's
primary font lacks a character in the DICOM name, the PNG and PDF show
``(name unavailable in report font)`` in its place. The patient ID stays
visible. Check the ID and plan against the source records before filing
the report. Recheck earlier reports whose labels mixed forms or showed
missing characters. The label does not affect the MetersetMap or gamma
calculation.

Command line options
--------------------

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: gui
