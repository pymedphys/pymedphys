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
  Supply one explicitly declared ``CLOSED_PLANAR`` polygon on each
  consecutive included slice. A keyhole contour connects the outer
  boundary to a hole by a narrow channel. The mask accepts a simple
  polygon with a positive-width channel and rejects a zero-width
  channel that retraces the same line.
  Masks include voxel centres on edges and vertices, with 1e-9 mm
  allowed for numerical round-off. Earlier masks could include six or
  two centres on reversing a rectangle around nine centres. Recompute
  affected volume and dose statistics. Resolve open, XOR, multiple,
  self-intersecting, or retraced contours in a validated tool. Check
  the hole and its boundary before using the resulting mask.
  The cumulative DVH counts equal-volume voxels at or above each threshold.
  It rejects unequal slice spacing and does no partial-volume correction.
* Verify the viewer against an independent decoder. Check the physical hover
  value, orientation, and matching CT plane. A 32-bit Big Endian OW encoding
  could show 1/65,536 of the dose. Re-export in a supported transfer syntax
  from the original data. Changing the transfer syntax label alone corrupts
  the interpretation. The viewer draws contours only for ROIs whose
  frame identifier matches every CT slice. Check for missing overlays
  and verify registration independently. A dose without a known frame
  can still be displayed with a warning. Check CT Rescale Type before
  interpreting a value as HU. A relative electron density of 1.125 was
  previously labelled as HU. The viewer now rejects unsupported units
  and masks stored padding before rescaling. Recheck the window limits
  and hover values on the measured pixels.

If you used the private CT extension helper, check the added planes
against the last two original z positions at each end. For example,
−120.7, −119.9, and −119.1 mm give a step of 0.8 mm. One additional
plane at each end should give −121.5 and −118.3 mm. Low Decimal
precision could move these planes. A fractional step could also
produce an overlong DICOM value. Regenerate affected stacks from the
original images and check the positions after saving and reopening.

Use ``ImagePositionPatient`` for geometry. The optional ``SliceLocation``
can use a different origin. If the three original locations are 0, 0.8,
and 1.6 mm, the added locations should be −0.8 and 2.4 mm. The helper
checks that every original plane has the same offset from patient z.
It omits the optional field on added planes if any source value is
missing or inconsistent, or if the relative value would need rounding
to fit the 16-byte limit.

If you used the development gamma counting functions with masked arrays
inside lists or tuples, recover the original masks and recount. A hidden
pass of 0.5 beside a visible failure of 2 should give 0 of 1. Earlier
code could report 1 of 2. A lost mask cannot be inferred from the
numbers. Recompute if necessary. With every point masked or NaN, both
counts are zero and the percentage is undefined.

Summed dose and privacy
-----------------------

The experimental **Sum Coincident DICOM Doses** app accepts absolute
PLAN doses in Gy. Verify patient identity, frame, plan references, grid
alignment, physical medium, and calculation model. Check warnings before
saving. Even when declarations match, confirm that summing the prescriptions
is appropriate and that no course is counted twice. Read back each saved
sum in a separate viewer. Check the source references, new instance UID,
and dose at landmarks against the sum of independently scaled inputs.

For each multi-frame input check that Number of Frames, the frame offsets,
and the decoded planes agree. Earlier sums could contain an extra plane
without a position. Obtain a consistent export from the source system
and recompute. Do not guess the position. The sum also drops the
retrieval history of frames extracted from an earlier instance.

Before comparing doses or adding relative doses, verify local coding
schemes with the source systems. The same designator can name different
dictionaries. PyMedPhys checks explicit identities by UID or by registry
and external identifier. A local definition on just one side cannot
establish equivalence. If both omit definitions, verify their common
meaning independently. No conversion between local units is inferred.
Repeat any comparison or sum that assumed equivalence without this check.

Inspect Equivalent Code Sequence (0008,0121), including units, dose
type, modifiers, and intent. Check coding scheme versions and definitions
against the original files. A translated Code Meaning alone establishes
no scale. Repeat comparisons made with development dose grids. For
example, identical values of 100 in Gy and cGy represent 100 Gy and
1 Gy. With a common reference of 100 Gy, call ``relative_to(100)`` on
the Gy grid and ``relative_to(10000)`` on the cGy grid. For constant
coincident grids at 3% global and 2 mm, uncapped gamma is 33 everywhere.
Rebuild relative sums if one input used fractions and another percentages.
Obtain inputs on a verified common scale before adding them.

Check retained diagnoses, procedures, and calculation codes against each
source after reopening a downloaded sum. An earlier development build could
assign a later file's local dictionary to an unrelated code in an implicit
VR sequence. A valid file structure cannot establish the code's meaning.
Obtain consistent dictionaries, regenerate affected sums from the original
files, and verify sensitivity codes and their definitions too.

An older sum can have two incompatible calibrations. A count of 30,678
at the new grid scale can represent about 0.001 Gy while an inherited
0.01 Gy/count mapping gives 306.78 Gy. Regenerate these files. The new
sum uses Dose Grid Scaling and drops the old Real World Value Mapping
and optional Common Instance Reference hierarchy. Verify the direct
plan and dose links, including across studies. The new series identifies
PyMedPhys as its creator.

Check all contributing files for Synthetic Data, Content Qualification,
and sensitivity categories. A previous sum could say NO and PRODUCT
when a later contribution was synthetic and restricted to research.
Recreate these sums, inspect the downloaded file, and notify recipients
under local policy. A single YES takes precedence. NO needs unanimous
evidence. RESEARCH or SERVICE carries over, and mixing them is refused.
Source PRODUCT status cannot qualify the new calculation. Positive
sensitivity categories carry over with their coding schemes. A negative
assessment (DCM 131390) applies only to the assessed source. Use one character set across the sources if
any declare such categories. Reassess the result under local rules,
including any unlabelled content.

For both plans and doses made with development versions, re-export files
with incomplete Part 10 headers or residual digital signatures. Confirm
the media and data set identifiers agree. The new writer removes signature
and MAC parameter sequences throughout decoded items, including standard
sequences missing from the reader's dictionary. Opaque private bytes are
outside this check. Review them separately with the vendor. Reassess
approval and any need for signing after checking the derived file.

The summed dose omits the source Image Type and DVH module, including
its structure reference. Recompute DVHs and plan summaries from the new
dose. If any source has an instance identifier, every source needs a
valid, distinct one. Results without any source identifiers are only
suitable for in-memory calculations.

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

Treat every previous delivery export as unapproved, even if its template
was approved. Compare its SOP Instance UID and file meta information with
the template. Keep the original separate and reconcile duplicate identities
under local procedures. Each new export has its own identity. It removes
review data, signatures, previous dose links, and calculated beam doses
and verification points for rewritten beams. Recalculate dose and obtain
a new review. Check short MU intervals after encoding. Weights rounded to
a millionth of the final weight could coincide for different MU values,
turning irradiation into a hold. The exporter retries with additional
precision and rejects any interval it still cannot distinguish.

If a caller used low decimal precision, check extended angles and
negative jaw and leaf positions against the original file. For example,
719.51° should wrap to 359.51°. Repeat affected exports and sampling.
With pydicom decimal mode, rebuild dose grids and repeat gamma if the
caller changed decimal precision. Grid scaling now uses float64. The
legacy writable array reader retains its decimal behaviour.

Check the surface intersection and distances against the actual gantry
path. A 4 mm shift on a 0.05 Gy/mm gradient changes the sampled dose by
0.20 Gy. Reconstruct the geometry independently before repeating affected
profiles or depth doses. Earlier development versions could move the
entrance when only a setup beam lacked coordinates. The sampler requires
vertical treatment beams with no tilt and refuses contradictory source
distances. Use a separately validated beam transform for tilted geometry.
Review any planned image exposure against the new MU. A 20 MU exposure
cannot be retained when only 5 MU will be delivered. Verify the recorded direction of crossings at
zero and at 180 degrees, including during holds. Have the planning team
reassess any beam time limit. A 3 s limit would interrupt 120 MU at
600 MU/min even before accounting for any holds.

Repeat **unselected** maps too if the recorded angles fell outside
±500 degrees and assertions were off or their status is unknown. With
``python -O``, two identical fields at 0 and 540 degrees delivering
40 MU each could give 40 MU at the centre instead of 80 MU. Check both
fields separately against the treatment record, and regenerate any
comparisons and reports that used the partial map.

Compare the declared count and the complete sequence of control point
indices with the original treatment plan. A missing middle point in a
20 MU beam could change 10 MU at a cell to zero and leave an apparently
STATIC export. Reacquire the full sequence, including holds, and repeat
delivery import, complexity scoring, map calculation, and export.
Repeat profiles and depth doses too. Losing an intermediate point
can hide a change in the surface position. Geometry-only inputs with
neither count nor indices cannot establish that a trajectory is complete.
The readers require at least two points per participating beam and check
the count, zero-based index order, and cumulative weights. A file with
points removed and the count and indices rewritten consistently can still
pass. Compare positions and weights with the planning system. Check
short intervals across beam boundaries and any assignment involving
a moving zero-MU template beam. Rounding could turn exposure into a
hold. Use the original decimal strings when checking the source. Digits
already lost to rounded input cannot be recovered.

Check the Final Cumulative Meterset Weight (300A,010E) before reusing a
delivery or complexity score. Below ``sys.float_info.min`` (about
2.2 × 10⁻³⁰⁸), rounding can change the proportion of MU in each interval
even when every interval stays positive. For example, ``7e-324`` out of
``1e-323`` represents 70 MU out of 100, but can read as 50 MU. Obtain
a fresh export from the planning system with all weights on a common
scale, such as a final weight of 1. Check each control point against
the original record and repeat the affected calculations.

Regenerate maps from the source control points. Check each beam number,
energy, meterset, jaw and leaf position, and rotation direction after
writing and reading back the plan. A correct total can conceal a transfer
of 60 MU from a 15 MV field to a 6 MV field. Check the angular wrap and
beam-off boundaries. Recalculate mixed-width leaf banks, independently
closed jaw and leaf pairs, and integer sweeps. A linear 200 mm sweep over
100 MU exposes the centre for 50 MU. Clear previously cached app results
and repeat comparisons generated in a shared session.

Reconcile earlier MetersetMap reports with the original list of recordings.
A report naming the first recording could include several. If uncertain,
repeat the comparison. New iCOM and TRF labels include the count and the
first 16 hexadecimal digits of SHA-256 over the ordered concatenation of
the binary SHA-256 digests of the uncompressed iCOM streams or TRF files.
Keep a secure record of the selected inputs. The short fingerprint helps
identify a selection and can link reports. It cannot authenticate the
recordings or make the report anonymous.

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

A missing PROFILER reading can shift an auxiliary channel into the last
Y position. Use a complete TYPE row or a full detector declaration with
the auxiliary count. For MapCHECK, verify unique coordinates and consecutive
row numbers. Recover damaged records from the measuring system.

If you used the experimental ``pymedphys._experimental.paulking.profile.Profile``,
recalculate flatness, symmetry, and the umbra, penumbra, shoulder, and
tail slices for off-axis fields. With gradient extrema at 0 and 10 cm,
the central 80% runs from 1 to 9 cm. In 0.41.0 it ran from 0 to 8 cm
and could include a steep dose fall-off.

Check symmetry again for centred fields too, especially with integer
doses or uneven spacing. The calculation pairs each selected position
with its reflection about the field centre, interpolating between samples.
It divides the largest absolute difference by the absolute mean of the
selected doses. Flatness divides their range by their mean. Both are
fractions. Each sample has equal weight. Check the detected edges and
the samples at both limits, since rounding can change which points
contribute. Verify the measurement convention for your machine.

A symmetric field can still appear asymmetric. Each detected edge is a
sample position, so the field centre can be wrong. In tests with evenly
spaced samples, no noise, and both edges well inside the scan, the error
was at most half the sample spacing. An edge near the end of the scan,
uneven spacing, several samples that share the steepest gradient, or
other steep gradients can make it larger. In synthetic
symmetric flat fields with a penumbra of about 5 mm (20% to 80%), the
worst false symmetry value for a 5 cm field was 3.3% at 1 mm spacing and
8.6% at 2.5 mm. For a 10 cm field it was below 0.2% at both spacings.
Use finely and evenly spaced samples, and do not compare small-field
results with a tolerance of a few per cent.

Repeat results from profiles given positions in a small or unsigned
integer type, such as ``int8`` or ``uint8``, either when they were created
or by setting ``x`` later. In 0.41.0, shifts,
interpolated doses, and the sample spacing could be wrong.

For Pinnacle, follow the :doc:`export guidance </users/ref/cli/pinnacle>`
and verify CT, structure, and dose landmarks together before repeating any
analysis. Retain the original source when an export cannot establish the
geometry. Verify every prescribed beam against its original dose grid.
A previous PLAN export could omit a contribution without warning the
recipient. Restore every missing or damaged grid, export to a fresh
directory, and repeat dependent calculations.

MetersetMap demo and reports
----------------------------

Select **Demo Data** in a fresh directory to use the current settings from
`Zenodo record 25195154 <https://doi.org/10.5281/zenodo.25195154>`_.
In an existing directory, the app translates the unedited configuration
from record 4579973 in memory and leaves the files untouched.
For a customised extraction,
back up the entire directory. Update just the ``[gamma]`` table in
``pymedphys-gui-demo/config.toml`` with your verified criteria and remove
``quiet``. The original example uses these values.

.. code-block:: toml

    [gamma]
    dose_criterion_percent = 2
    distance_criterion_mm = 0.5
    normalisation = "local"
    gamma_cap = 5
    lower_dose_cutoff_percent = 20

Start in a clean directory to recover the unedited demo. Check the
criteria in Advanced Mode and compare the reported numerator and
denominator with the saved report. Other configuration modes require
current keys. A disabled calculation button means the settings need
attention.

The on-screen summary, PNG, and PDF preserve the dose and distance
criteria, cutoff, normalisation dose, gamma cap, and search step. For example,
a 2 MU difference at 100 MU passes a global 2%
criterion and fails at 1.999999% for coincident uniform fields. The
absolute cutoff can include extra digits because it rounds upwards to
a representable threshold. Check the original configuration and repeat
the comparison if a rounded label in an earlier report leaves the
criterion or the eligible points uncertain.

The search step is a fraction of the distance criterion. With a 1 mm
criterion, a fraction of 0.1 gives a 0.1 mm step. A finer search can
find a passing point between samples. When comparing pass counts,
check the step in both reports or consult the original configuration
for older reports.

Configure the image directory with the server's ``output.png_directory``
setting. Advanced Mode displays the configured path. Browser sessions
can no longer enter an arbitrary directory on the server.

Each comparison creates a separate ``comparison-<id>`` directory of
images and a PDF with the same identifier. Update import scripts that
expect names based on patient or field information. Check the identifier
before pairing files across destinations. Protect both directories and
manage retention under local procedures. Regenerate earlier reports if
a plot failed or the component images may come from another calculation.
