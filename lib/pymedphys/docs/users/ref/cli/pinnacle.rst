Pinnacle Export Tool
====================

.. automodule:: pymedphys.cli.pinnacle
   :no-members:

.. seealso::

   For the Python library interface, see :doc:`../lib/pinnacle`.

Selecting image series
----------------------

``--image`` selects a CT series by UID or every series with ``all``.
The default modalities include the plan's primary CT. An original
``ImageSet_N.DICOM`` directory supplies the image geometry directly.

Without that directory, reconstruction supports square matrices of
little-endian 16-bit CT pixels (``byte_order = 0``) in HFS, HFP, FFS, or
FFP orientation.
The X and Y pixel sizes may differ. The exporter uses
``x_start_dicom``, ``y_start_dicom``, and each slice's ``TablePosition``
to locate the pixel centres. If either DICOM start is missing, recover
the original DICOM series. The other header starts may include shifts.

The command checks the selected raw series for supported geometry and
file length before writing any CT or RT objects. An unsupported raw
series raises ``ValueError``. Files left by earlier attempts remain, and
other errors during export can still leave an incomplete set. Use an
empty directory and check the expected series and objects afterwards.

To export only RT objects while recovering the original CT, omit
``--image`` and explicitly select all three RT modalities. For example::

   pymedphys pinnacle export DATA -o OUTPUT -m RTSTRUCT -m RTPLAN -m RTDOSE

RT objects still require an associated primary image in the Pinnacle data.

Command options
---------------

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: pinnacle
