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

MetersetMap patient names
-------------------------

MetersetMap labels each imported plan with a patient name beside the Patient ID:
on the DICOM page, in the overview and, for the plan used as the reference, in
the header of the PDF and PNG reports. A DICOM Person Name can hold alphabetic,
ideographic and phonetic representations separated by ``=``. The label is
``LASTNAME, Firstname`` formatted from the alphabetic representation, so
``Yamada^Tarou=山田^太郎=やまだ^たろう`` is labelled ``YAMADA, Tarou``.

A plan stays loadable when that representation is missing or has only a family
name, as DICOM allows. MetersetMap then formats the label from the first
representation that contains a ``^``, so ``=山田^太郎=やまだ^たろう`` is labelled
``山田, 太郎``. If no representation contains a ``^``, it uses the first one that has
text in upper case, and ``(no patient name)`` if there is none. The name never
changes the MetersetMap or gamma results; check the label on a report against the
Patient ID.

Command line options
--------------------

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: gui
