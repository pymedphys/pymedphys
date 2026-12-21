..
   Copyright (C) 2026 Matthew Jennings
   Copyright (C) 2026 Marchant Van der Walt

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.

########
Delivery
########

*******
Summary
*******

``pymedphys.Delivery`` records cumulative monitor units (MU), gantry and
collimator angles, and MLC and jaw positions at each control point. It can
read RT Plans, Mosaiq records, Monaco TEL files, and linac log files. Use
these control points to calculate a MetersetMap or write an RT Plan template.

Gantry and collimator angles
----------------------------

:meth:`pymedphys.Delivery.from_dicom` converts IEC angles above 180 degrees
to signed angles by subtracting 360 degrees. It first reduces angles outside
-180 to 360 degrees modulo 360. For example, 270 becomes -90. The Mosaiq
and Monaco readers also convert IEC angles to signed angles. The TRF and
iCOM readers keep the recorded angles. The iCOM reader retains extra
control points during beam holds when the gantry or collimator moves.
This can change the length of the returned arrays. Use the cumulative MU
to identify irradiation intervals.

An angle of exactly 180 degrees takes the sign of the nearest control
point at another angle. It becomes -180 next to a control point at 190
degrees and stays 180 next to one at 170. It also stays 180 next to
0 or 360, which provide no sign. For example, the PA beam of an AP/PA pair
stays at 180 degrees. If equally near neighbours have different signs, as in
90, 180, 0, the conversion raises ``ValueError``.

:meth:`pymedphys.Delivery.from_monaco` applies this rule to the control
points of one dynamic run, the records of a TEL file marked ``1,1`` that
follow one another with increasing monitor units. Only points in that run
supply neighbouring angles. Each static segment, a record marked ``2,2``, is
converted on its own, so a static segment at 180 degrees is 180 whatever beams
are beside it: static segments at 90, 180 and 0 degrees, at 0, 180 and 90
degrees, and at 170, 180 and 0 degrees all read as given, and the four fields
of a box at 0, 90, 180 and 270 degrees read 0, 90, 180 and -90. A shared
conversion of such segments would raise ``ValueError``, as it still does for a
moving half turn. Since +180 and -180 degrees are one orientation, the end of a
dynamic run such as an arc from 190 to 180 degrees, which is -180, and a static
segment at 180 degrees after it are the same orientation. A dynamic run in
which an angle of 180 degrees has two equally near control points of different
signs, such as 170, 180 and 190 degrees, still raises ``ValueError``.

MetersetMaps by gantry angle
----------------------------

For a plan with static fields at 0 and 180 degrees and the default MLC
geometry of 80 leaf pairs each 5 mm wide, calculate the integrated map or
one map per requested field. For other geometries, pass the machine's
``leaf_pair_widths`` and ``max_leaf_gap`` in mm.

.. code-block:: python

    import pymedphys

    delivery = pymedphys.Delivery.from_dicom("ap_pa_plan.dcm")
    whole = delivery.metersetmap_grid()
    at_0, at_180 = delivery.metersetmap_grid(gantry_angles=(0, 180))

:meth:`pymedphys.Delivery.metersetmap_grid` and the array interface
:meth:`pymedphys.Delivery.metersetmap` use shortest circular distance.
For example, +180 and -180 degrees represent the same position. Both are
one degree from 179. A calculation without ``gantry_angles`` integrates all
intervals directly.

For separate maps, every run of increasing cumulative MU must fit one
requested angle within ``gantry_tolerance`` (3 degrees by default). Only a
zero-MU interval can separate runs. If several angles cover a whole run,
one must be strictly closest throughout. Request each field once, including
all delivered fields. Ambiguous, duplicate, missing, uncovered, or
non-consecutive assignments raise ``ValueError``. Use the integrated map for
an arc. Sparse samples near one orientation can conceal a near-complete
rotation.

Reading and writing RT Plans
----------------------------

Reading a fraction group skips SETUP beams and beams with zero Beam Meterset.
Any declared Number of Beams must count all references before those exclusions.
An unknown treatment meterset cannot be assumed to be zero. When using
``fraction_group_number="all"``, check which groups the result contains.
Groups with no delivered beam are omitted.

Check the Primary Dosimeter Unit (300A,00B3) of each treatment beam.
``Delivery`` assumes MU when this optional attribute is absent or empty.
The reader refuses a participating beam in minutes. The writer also
refuses an explicit non-MU unit on any beam receiving measured MU, even
if the template gives that beam zero meterset. If an earlier export
assigned 60 MU to a template in minutes, the plan specified 60 minutes.
Obtain a verified MU template and re-export from the original recording.
A change of unit label cannot establish the physical conversion.

Only one ASYMY jaw pair and one MLCX device are supported. An additional
jaw pair can clip the aperture. Check the beam definitions and every
control point before using an older export. Recalculate any dose based
on a plan with the wrong units or aperture.

:meth:`pymedphys.Delivery.to_dicom` matches a delivery to template beams using
their gantry positions. Give ``fraction_group_number`` explicitly if several
groups match, a group only matches after omitting beams, or the automatic
assignment is ambiguous. Each measured field needs a distinct stationary
template orientation. A stationary zero-MU treatment beam can receive MU.
A moving zero-MU beam that could also cover the delivered positions makes
the assignment ambiguous.

A collimator held at 180 degrees, as +180 or -180, is written at 180 degrees
with no rotation, including across the step from the end of a dynamic Monaco
run at -180 to a static segment at 180. Input whose collimator steps between
two different static settings in one template beam, such as separate static
segments at 190 and 180 degrees, which read -170 and 180, is refused with
``ValueError`` and is not given a direction, because the 350 degree step across
a zero-MU gap does not say which way the collimator turned.

The matching window extends half the smallest circular spacing between
candidate beams less 0.1 degree, up to 3 degrees on either side. The
minimum beam spacing is 0.2 degrees. For beams at 181 and 180 degrees, the
window extends 0.4 degree each way. A field at 180.55 degrees is outside
both windows. Check the template against the original acquisition and
resolve the beam identity before exporting. A delivery alone carries no
beam number or energy. After writing, check each beam's number, energy,
MU, device positions, and directions against the source. A correct total
MU can conceal a transfer between beams.

The writer derives Beam Type from the saved control points. A gantry,
collimator, jaw, or leaf movement between points of different cumulative
weight gives ``DYNAMIC``. Repositioning between static segments at equal
weight is compatible with ``STATIC``. Use a template with stationary
patient support, isocentre, wedge geometry, and gantry pitch. The writer
cannot reconstruct movement of these devices from a ``Delivery``.
A direction on the last template point can apply to intermediate
written intervals. Clear it only after verifying that the device was
stationary. Use constant nominal energy and dose rate within each
template beam. The recorded positions do not establish when either
of these settings changed. Fixed devices appear at the first control
point. Read their positions as inherited thereafter. Devices that move,
even only during a hold, appear at every point. Both the delivery reader
and experimental complexity reader refuse missing positions for a device
that demonstrably moves. They also refuse a STATIC beam whose jaws or
leaves move while the cumulative weight changes. Repositioning between
exposures at the same cumulative weight is allowed. If the only evidence
of motion was lost, a file can still appear stationary. Check the source
plan before relying on inherited positions.

Repeat experimental plan complexity calculations on files with omitted
devices, reordered positions, or a final cumulative weight other than one.
The beam area metric weights the aperture at each segment start by its
fraction of the beam MU. For two equal segments starting with apertures
20 and 40 mm wide and 200 mm high, the mean is 60 cm². An older reader
could reuse the first opening and report 40 cm². This experimental metric
requires Millennium 120 boundaries (40 central 5 mm pairs between two
groups of ten 10 mm pairs). It clips openings to the available X jaws
and selects rows by their centres relative to the Y jaws. Partial rows
and motion within a segment are approximations. Area and perimeter
ignore openings under 1 mm. The perimeter includes exposed jaw edges
and excludes the shared part of each adjacent pair of openings.

Recompute experimental modulation scores too. Earlier scores could
omit the final interval, count a fictitious opening to the central axis,
or treat hidden leaves differently on the two banks. The new calculation
uses all intervals and the visible banks. Check the complete sequence
and indices against the source plan. Crossed leaf pairs are unsupported,
including those behind the jaws. Confirm the beam type before using a
modulation score. An unsupported type could previously receive the
preceding beam's score. Only STATIC and DYNAMIC have defined calculations.
For dynamic beams the calculation averages
the endpoint shape factors before applying the segment MU fraction.
These research measures use geometric apertures and cannot establish
delivered dose or clinical acceptability.

A match within the assignment window need not give the same central axis.
If the gantry orientation changes, export removes the surface and external
contour entry points and distances throughout that beam. Redetermine them
from the patient geometry before sampling depth doses or profiles. Recheck
older exports for template coordinates. Export refuses to rebuild a beam
with a Beam Delivery Duration Limit. Have the responsible planning team
reassess the limit, including holds and mechanical travel. Do not bypass
the limit by deleting it.

Export also refuses to rebuild beams with a Planned Verification Image
Sequence. For example, a 20 MU acquisition in the template could exceed
the entire 5 MU of the new beam. Have the planning team review the image
exposures, timing, and geometry in earlier exports and specify suitable
acquisitions for the revised plan. Unchanged setup beams keep their
original instructions.

Rotation directions
-------------------

An increasing angle is written ``CW`` for the gantry, viewed from the
isocentre towards the gantry, and ``CC`` for the collimator, viewed from the
radiation source (DICOM PS3.3 C.8.8.14). For example, a collimator move
from 179 to 180 degrees is ``CC``.

Two angle readings can correspond to different paths. A step
from 179 to -179 degrees could describe a 2 degree crossing or a 358
degree turn through zero. Likewise, 359.9 to 0.1 could be 0.2 or 359.8
degrees. Export refuses steps over 180 degrees between distinct orientations
in the signed or unsigned ranges, including during holds, and irradiating
collimator half-turns. Supply continuous angles such as 179 and 181
only when the source establishes the trajectory.

Equivalent endpoints in angle-only data are written as stationary.
In an RT Plan, those endpoints with ``CW`` or ``CC`` specify a full
revolution. Reading refuses this case, an explicit long path that
would become a short step, and declared beam-off paths that would
change when the writer removes intermediate control points at constant MU.
For an angle-only recording, the writer rejects a recorded beam-off
reversal or rewind within one beam if keeping only its endpoints would
change the path. It checks adjacent readings before discarding intermediate
samples. For example, a hold recorded as 0, 360, and 1 degrees contains
an ambiguous step from 360 to 1. Older exports could show a one-degree
turn. Check the original recording and re-export only after establishing
the direction. There is no rotation segment between distinct beams.

***
API
***

.. automethod:: pymedphys.Delivery.from_dicom

.. automethod:: pymedphys.Delivery.from_monaco

.. automethod:: pymedphys.Delivery.to_dicom
