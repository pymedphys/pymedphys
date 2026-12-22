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

Checking iCOM recordings
------------------------

For a fraction recorded in several parts, select every part in delivery
order. Check the number of recordings on the report and verify the total
monitor units against the source. If you analysed a file containing
multiple XZ streams with padding between them in 0.41.0, repeat the
comparison. The earlier reader could stop after the first stream.

MetersetMap and the experimental iCOM tools accept up to 128 MiB on disk
and 256 MiB of decompressed data per archive. The XZ decoder can use up
to 128 MiB per stream. Each MetersetMap selection can contain up to
256 MiB after decompression across all its files. Parsing, holding the
deliveries, and comparing them require additional memory.

If a recording fails to load, check the complete archive for damage and
confirm its size with the person responsible for the server. Restore
the recording from the original capture or choose a different complete
record of the fraction. Omitting a part can change the result.

Command line options
--------------------

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: gui
