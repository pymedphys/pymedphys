####################
Pinnacle Export Tool
####################

*******
Summary
*******

Export DICOM objects from raw Pinnacle patient data for research workflows.
``pymedphys.pinnacle`` has been part of the public, non-experimental API since
PyMedPhys 0.40.0; see the :doc:`release notes </release-notes>`.

.. automodule:: pymedphys.pinnacle
   :no-members:

.. include:: /messages/warning-pinnacle.rst

.. seealso::

   For the command line interface, see :doc:`../cli/pinnacle`.

Image inputs
************

Use a stable, private copy of the export. Each image identifier must
fit in one filename. Keep ``ImageSet_N.ImageInfo``, ``ImageSet_N.header``,
``ImageSet_N.ImageSet``, and the ``ImageSet_N.DICOM`` folder directly
beside ``Patient``. Supply ordinary files with a single link, including
the original DICOM slices. A symbolic link, junction, multiply linked
file, or device raises ``ValueError``. Copy the actual files into place
and retry. Keep the directory and its contents unchanged while reading.

Missing metadata still produces a warning. Without the original DICOM
series, CT export fails because raw pixels alone cannot establish the
calibration. See :doc:`../cli/pinnacle` for RT-only export.

***
API
***

.. autoclass:: pymedphys.pinnacle.PinnacleExport
   :members:

.. autoclass:: pymedphys.pinnacle.PinnaclePlan
   :members:

.. autoclass:: pymedphys.pinnacle.PinnacleImage
   :members:
