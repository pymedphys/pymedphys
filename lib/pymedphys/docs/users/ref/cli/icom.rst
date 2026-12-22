iCom listener
=============

The listener applies its ten-second socket timeout when connecting and
when reading data. If the connection fails, check the linac address and
network route. The command-line listener waits fifteen minutes before
retrying a failed connection attempt.

.. automodule:: pymedphys.cli.icom
    :no-members:

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: icom
