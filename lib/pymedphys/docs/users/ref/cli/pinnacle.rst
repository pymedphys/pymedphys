Pinnacle Export Tool
====================

.. automodule:: pymedphys.cli.pinnacle
   :no-members:

.. seealso::

   For the Python library interface, see :doc:`../lib/pinnacle`.

.. note::

   ``--image`` exports the CT files of the selected image series, or of every
   series with ``all``, before any modality given with ``-m``. For an image set
   without DICOM files that has different X and Y dimensions, the export
   raises ``ValueError``, writes none of that image set's CT files and stops.
   CT files written for earlier image sets remain, and no RTSTRUCT, RTPLAN or
   RTDOSE file is written. To export only the RT objects, run the command
   again without ``--image`` and with ``-m RTSTRUCT -m RTPLAN -m RTDOSE``;
   leaving out ``-m`` or giving ``-m CT`` also exports the plan's primary
   image.

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: pinnacle
