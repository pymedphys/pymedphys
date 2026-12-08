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

.. warning::

   **RT Plan export.** Before replacing earlier RT Plan exports, compare the new
   export with an RT Plan that the same Pinnacle version exported for the same
   plan: the beams, control point counts, cumulative weights, gantry angles and
   directions, and isocentres. The exported apertures, meaning the jaws and the
   MLC banks and their leaf order, are rotated 180 degrees about the beam axis
   relative to Pinnacle's own RT Plan, so do not use them in an analysis that
   depends on their orientation. Step-and-shoot, static and Dynamic Arc beams
   are supported. Other beams with several control points raise ``ValueError``.
   The MLC's Leaf Position Boundaries come from the leaf pairs of the beam's
   machine in ``plan.Pinnacle.Machines``, which must be listed from the most
   negative Y and be symmetric about Y = 0; other layouts raise
   ``ValueError``. Without them, export raises ``ValueError`` for every MLC,
   because the number of leaf pairs does not identify the model: a Varian
   Millennium 120 and a Varian HD120 both have 60. A beam whose ``UseMLC`` is
   0 does not use its MLC and is written with its jaws only, as in Pinnacle's
   own RT Plan, without MLC checks; a beam whose ``UseMLC`` is missing or is
   neither 0 nor 1 raises ``ValueError``.

.. seealso::

   For the command line interface, see :doc:`../cli/pinnacle`.

***
API
***

.. autoclass:: pymedphys.pinnacle.PinnacleExport
   :members:

.. autoclass:: pymedphys.pinnacle.PinnaclePlan
   :members:

.. autoclass:: pymedphys.pinnacle.PinnacleImage
   :members:
