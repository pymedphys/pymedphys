iCom listener
=============

.. automodule:: pymedphys.cli.icom
    :no-members:

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: icom

When the listener has yet to find a complete timestamp, it keeps the
last 25 bytes between reads. This preserves a header split between
reads while limiting the memory used by data with no timestamp.
Once it finds a timestamp, the listener retains the message until
the next header. There is no size limit on that pending message.
If the listener receives data without writing messages, check the
iCOM source and connection.
