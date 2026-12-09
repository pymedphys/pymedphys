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
   directions, isocentres, jaws, MLC banks and leaf order. For the Pinnacle 16.0
   test data they equal Pinnacle's own RT Plan, the jaws to its whole
   millimetres; no other machine has been compared. Step-and-shoot, static and
   Dynamic Arc beams are supported. Other beams with several control points
   raise ``ValueError``. The jaws and MLC follow the machine in
   ``plan.Pinnacle.Machines``, which must name its Right, Left, Top and Bottom
   jaws X1, X2, Y1 and Y2, and list its MLC leaf pairs from the most negative Y,
   symmetric about Y = 0. The first value of each leaf pair is the X2 bank's,
   and the second the X1 bank's. Export raises ``ValueError`` for a machine
   that does not name its four jaws, names them otherwise, or lists its leaf
   pairs in another order or off the axis, because no data here shows how those map to IEC axes. The MLC's Leaf Position Boundaries come
   from the leaf pairs of the beam's machine. Without them, export raises
   ``ValueError`` for every MLC, because the number of leaf pairs does not
   identify the model: a Varian Millennium 120 and a Varian HD120 both have 60.
   A beam whose ``UseMLC`` is 0 does not use its MLC and is written with its
   jaws only, as in Pinnacle's own RT Plan, without MLC checks; a beam whose
   ``UseMLC`` is missing or is neither 0 nor 1 raises ``ValueError``.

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
