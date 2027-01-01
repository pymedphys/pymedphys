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
Even when exporting a plan or dose alone, supply at least one image
reference. Every slice must have the same valid study and frame of
reference identifiers. If either varies, recover the correct references
from the source before retrying. Reordering the slices cannot resolve
the conflict.

Supported RT Plans
------------------

Plan export is limited to static photon beams with one native control
point per beam, symmetric jaws, and either an open field or the supported
80-pair MLC with 5 mm leaves, and to the one Dynamic Arc that has been
compared with a native DICOM plan: a counterclockwise 6 MV arc of machine
``Acc9_1`` in the HFS position with a fixed collimator and couch, as in the
Pinnacle 16.0 test data. For the arc, every control point has its gantry
angle, jaws and MLC leaves. Jaws are rounded to the nearest millimetre with
ties to even, and the cumulative meterset weights are rounded to six
significant digits. Source to Surface Distance is omitted. Any other
arc, such as a clockwise one, raises ``ValueError``. Wedges, other dynamic
apertures, and unsupported modifiers require the original vendor export. Check the machine version,
calibration, and dose grid for every beam. The exporter uses the grid at
the prescription point to derive MU and the machine precision to round
it. In a static beam the second DICOM control point inherits the fixed
aperture.
The RT Structure Set retains the prescription marker at its patient
coordinates. The RT Plan omits the retired Beam Dose Specification Point.
A normalisation point alone cannot establish a target volume. Verify the
marker, beam MU, dose, and structure references together against the
original export. These plans are unapproved.

If the plan is unsupported, recover the native objects. For research on
the dose and contours alone, select only those modalities::

   pymedphys pinnacle export DATA -o OUTPUT -m RTSTRUCT -m RTDOSE

An RT Dose can then reference a plan instance that is absent. Check each
referenced SOP Instance UID against the files you actually recovered.
Do not substitute a similarly named vendor plan. An incomplete or
mismatched set cannot establish a valid treatment.

An RT Dose labelled ``PLAN`` must include every beam in the trial.
Even without ``RTPLAN``, a missing, empty, zero-filled, or truncated
beam grid stops the export. An all-zero grid cannot establish the dose
per monitor unit at the prescription point. Restore the complete trial
from the source and retry in a clean directory. Check the exit status
and compare the dose with the original vendor export.


Command options
---------------

.. argparse::
   :ref: pymedphys.cli.define_parser
   :prog: pymedphys
   :path: pinnacle
