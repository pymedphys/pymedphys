Graphical apps
==============

After installing the ``user`` extra, run ``pymedphys gui`` to launch the
Streamlit app selector. See :doc:`the installation guide <../../get-started/quick-start>`
for environment setup. App-specific connections and configuration may also be
required.

Loading TRF logfiles
--------------------

MetersetMap and the experimental TRF Explorer accept up to 512 MiB per
TRF file. This applies to uploads and to logfiles selected from the
index. Streamlit can set a lower upload limit with
``server.maxUploadSize`` (200 MB by default). It receives the upload
before the app can check it. The server also needs memory for the
decoded header and table of each selected file.

If a file cannot be loaded, the app reports its position in the
selection and stops. Check the original file, its size, and access
permissions. Select a complete set of logs or another complete
delivery source. Omitting part of a fraction can change the comparison.

Rechecking an updated delivery
------------------------------

In 0.41.0 MetersetMap could keep an earlier delivery when a file was
replaced or a Mosaiq field was corrected. Select the current records,
verify their monitor units against the source, and repeat affected
comparisons. The app now converts the supplied TRF, iCOM, Monaco TEL,
and Mosaiq inputs each time it loads them. The full TRF header and
table are read again too. Reruns may take longer. The app still caches
calculated MetersetMaps and gamma results across sessions.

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

Command line options
--------------------

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: gui
