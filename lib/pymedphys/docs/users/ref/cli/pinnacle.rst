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

CT export requires original DICOM. The exporter cannot establish the
stored values and calibration from raw pixels, even for a square image
with equal pixel spacing. It checks the selected series before writing
the batch. Supply the original series from the same study and frame.
Check that every referenced slice is present and belongs to the same
patient. Resolve any warning about incomplete or inconsistent original
data before using the result. See :doc:`../lib/pinnacle`.

Use a new, empty directory. Earlier files remain in place and an error
during export can still leave an incomplete set.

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
