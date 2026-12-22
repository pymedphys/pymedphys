iCom listener
=============

.. automodule:: pymedphys.cli.icom
    :no-members:

For each source IP address the listener keeps the last accepted message
to recognise duplicates and check the next counter. The counter wraps
from 255 to 0. An identical repeat is ignored. The active delivery is
stored separately until it ends, so memory use can still grow during a
long recording. Restart the listener after upgrading to use the shorter
history. Existing recordings need no conversion.

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: icom
