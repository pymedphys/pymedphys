..
   Copyright (C) 2026 Matthew Jennings

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.

Rechecking results after upgrading to 0.42
==========================================

Keep a copy of the original inputs, software versions, configuration, and
reported results under your site's data protection procedures. Reproduce
the original comparison first. Change one assumption at a time, record
both counts and all exclusions, and have the revised interpretation
checked before relying on it.

Dose and gamma
--------------

* Confirm the physical frame before comparing points. Matching grid
  labels do not register images. Check the Frame of Reference UIDs, the
  registration if needed, dose units, quantity, medium, and normalisation.
  Use a common physical reference when the absolute difference matters.
* Re-read both files. Compare a landmark and the centres of the first and
  last stored voxels in patient coordinates. For each frame, start at Image
  Position (Patient). Add the column index times the second Pixel Spacing
  along the first orientation triplet, the row index times the first
  spacing along the second triplet, and the relative frame offset along
  their cross product. For legacy axial absolute offsets, subtract the
  initial patient z first. Compare the corresponding stored pixel times
  the dose scaling. Check decubitus images and descending frames explicitly.
* Recompute comparisons close to the lower dose cutoff or gamma of one.
  With a 3% criterion relative to 100, the constant evaluation value 103
  gives gamma exactly one. A calculation on a development revision passed
  only 938 of 1,600 interior points. One representable step above 103, it
  passed 638 points where none should pass. Use a full calculation without
  clipping or early termination to compare distributions. Retain the
  sampled physical positions if exact reproduction matters.
* Rebuild masks after any coordinate change. With an axial origin at z = 5 mm
  and absolute offsets 5, 10, and 15 mm, adding the origin twice incorrectly
  put the first plane at 10 mm. A contour at 10 mm belongs on the second
  plane. Even a contour with an exact match can therefore move. The matching
  rule preserves unambiguous exact matches only on unchanged coordinates.
  Supply one closed planar polygon on each consecutive included slice.
  Split or resolve open, XOR, and multiple contours in a validated tool.
  The cumulative DVH counts equal-volume voxels at or above each threshold.
  It rejects unequal slice spacing and does no partial-volume correction.
* Verify the viewer against an independent decoder. Check the physical hover
  value, orientation, and matching CT plane. A 32-bit Big Endian OW encoding
  could show 1/65,536 of the dose. Re-export in a supported transfer syntax
  from the original data. Changing the transfer syntax label alone corrupts
  the interpretation.

Summed dose and privacy
-----------------------

The experimental **Sum Coincident DICOM Doses** app accepts absolute
PLAN doses in Gy. Verify patient identity, frame, plan references, grid
alignment, physical medium, and calculation model. Check warnings before
saving. Even when declarations match, confirm that summing the prescriptions
is appropriate and that no course is counted twice. Read back each saved
sum in a separate viewer. Check the source references, new instance UID,
and dose at landmarks against the sum of independently scaled inputs.
Recompute DVHs and plan summaries from the new dose.

Use **Download** to save the prepared DICOM in an approved location.
The app keeps the payload in memory. The file still contains patient
information. Restrict the service and its download links to authorised
users. A filename digest is no access control.

On every older host, container image, and persistent volume, restrict access
before investigating historical copies. Locate the installed Streamlit
package in the environment that ran the app and check
``static/downloads/RD.Summed.dcm`` beneath it. Check reverse proxy caches,
backups, and browser downloads too. Follow local incident, evidence
preservation, and retention procedures. Review who could retrieve the
file, secure or remove copies under the applicable policy, invalidate
cached responses, and verify that the previous URL no longer serves a
file. Upgrading does not remove previous copies.

Older upload errors could expose patient names or identifiers from
filenames. Review retained logs, screenshots, and support reports under
the same procedures. Restrict access, assess disclosure, and notify the
responsible privacy team if indicated. Use non-identifying filenames even
where the application now omits them from diagnostics.

Delivery and measured data
--------------------------

Regenerate maps from the source control points. Check each beam number,
energy, meterset, jaw and leaf position, and rotation direction after
writing and reading back the plan. A correct total can conceal a transfer
of 60 MU from a 15 MV field to a 6 MV field. Check the angular wrap and
beam-off boundaries. Recalculate mixed-width leaf banks, independently
closed jaw and leaf pairs, and integer sweeps. A linear 200 mm sweep over
100 MU exposes the centre for 50 MU. Clear previously cached app results
and repeat comparisons generated in a shared session.

For the supported single-frame PROFILER 2 export, verify the 57 X and
83 Y detector positions against the calibration and central axis. Check
the original MapCHECK Dose Interpolated table for missing fields, and
match each row and column to its reported coordinate. Convert positions
from centimetres to millimetres before supplying a distance criterion in
millimetres. Confirm the dose scale separately.

.. code-block:: python

    measured = pymedphys.Grid(
        table.dose, {"x": 10 * table.x, "y": 10 * table.y}
    )

For Pinnacle, follow the :doc:`export guidance </users/ref/cli/pinnacle>`
and verify CT, structure, and dose landmarks together before repeating any
analysis. Retain the original source when an export cannot establish the
geometry.
