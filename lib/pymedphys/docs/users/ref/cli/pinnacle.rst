Pinnacle Export Tool
====================

.. automodule:: pymedphys.cli.pinnacle
   :no-members:

.. seealso::

   For the Python library interface, see :doc:`../lib/pinnacle`.

By default the command exports CT, RTSTRUCT, RTPLAN and then RTDOSE. An RT Plan
that cannot be exported, such as one with a beam of several control points that
is neither step-and-shoot nor a Dynamic Arc, stops the command with an error
before RTDOSE, after the CT and structure set have been written. To export
those two without the RT Plan, select them with ``--modality``, for example
``--modality RTSTRUCT --modality RTDOSE``. See :doc:`../lib/pinnacle` for what
to check before replacing earlier RT Plan exports.

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: pinnacle
