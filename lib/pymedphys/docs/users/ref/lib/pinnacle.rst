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
beside ``Patient``. ``N`` is the ``ImageSetID`` in ``Patient``, read as
YAML. An unquoted ``01`` is the number 1 and selects ``ImageSet_1``. An
unquoted ``010`` is the octal number 8 and selects ``ImageSet_8``. A
quoted ``"01"`` selects ``ImageSet_01``. Check the selected series if the
identifiers in your export have leading zeros. Supply ordinary files with a single link, including
the original DICOM slices. A symbolic link, junction, multiply linked
file, or device raises ``ValueError``. Copy the actual files into place
and retry. Keep the directory and its contents unchanged while reading.

A missing ``.ImageInfo`` file produces a warning and the reader skips
that image set. Check the discovered series against the original export.
For a selected CT series, a missing directory of DICOM originals raises
``ValueError``. Raw pixels alone cannot establish the calibration.
See :doc:`../cli/pinnacle` for RT-only export.

Image outputs
*************

Use an empty, private output directory and keep its parents stable.
Allow space for a complete series. The exporter stages the original
bytes before replacing any existing regular image files by name.
Other hard links to earlier files keep the old contents. A symbolic
link or device at an image name raises ``ValueError``.

A failure to copy or to replace files raises ``OSError``. If copying
fails, files from an earlier export are unchanged. If replacement fails,
the directory can mix earlier and new files, so counting them is not
enough. Retry in a new, empty directory after either failure. Then check
that every SOP Instance UID in the original series is present and that
each file matches its original.

***
API
***

.. autoclass:: pymedphys.pinnacle.PinnacleExport
   :members:

.. autoclass:: pymedphys.pinnacle.PinnaclePlan
   :members:

.. autoclass:: pymedphys.pinnacle.PinnacleImage
   :members:
