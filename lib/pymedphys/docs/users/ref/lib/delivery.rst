..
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

``pymedphys.Delivery`` holds the control points of a delivery: the cumulative
monitor units, the gantry and collimator angles, and the MLC and jaw positions
at each. It reads them from an RT Plan, a Mosaiq record, a Monaco TEL file or a
linac logfile, calculates MetersetMaps from them, and writes them into an RT
Plan template.

Gantry and collimator angles
----------------------------

:meth:`pymedphys.Delivery.from_dicom`, ``from_mosaiq`` and ``from_monaco``
convert IEC angles to the signed range from -180 to 180 degrees by subtracting
360 once from angles above 180. For example, 270 becomes -90. Before that
conversion, the DICOM reader reduces collimator angles at or below -180 degrees
or above 360 degrees modulo 360. The encodings -181, 179, and 539 degrees then
have the same collimator orientation. Extended DICOM gantry encodings can
remain outside the signed range after conversion. An angle of exactly 180
degrees takes the sign of the nearest control point at another angle, so it
becomes -180 next to a control point at 190 degrees and stays 180 next to one
at 170. Where that control point is at 0 or 360 degrees, which gives no sign,
it stays 180, so the PA beam of an AP/PA pair is at 180 degrees and its AP beam
at 0. Where the two nearest control points at other angles are equally near and
do not have the same sign, as in 90, 180, 0, where 0 has none, reading the
delivery raises ``ValueError``. The angles alone do not show the direction of
rotation, so a half arc from 0 to 180 degrees ends at 180, whichever way the
gantry turned. ``from_trf`` and ``from_icom`` keep the angles as the logfile or
the iCOM stream records them.

An RT Plan that specifies a gantry or collimator rotation direction between
two equivalent orientations encodes a full revolution. ``from_dicom`` raises
``ValueError`` for that segment because ``Delivery`` stores angles alone.

MetersetMaps by gantry angle
----------------------------

:meth:`pymedphys.Delivery.metersetmap` calculates one MetersetMap for the
whole delivery, or one for each gantry angle given. In the example, the plan
holds two static beams at gantry angles 0 and 180 degrees, as for a supine
patient with the couch at zero an anterior and a posterior beam, and its MLC
has the default geometry of 80 leaf pairs, each 5 mm wide; pass
``leaf_pair_widths`` and ``max_leaf_gap`` for any other MLC:

.. code-block:: python

    import pymedphys

    delivery = pymedphys.Delivery.from_dicom("ap_pa_plan.dcm")

    whole = delivery.metersetmap()
    at_0, at_180 = delivery.metersetmap(gantry_angles=(0, 180))

Each MetersetMap by gantry angle is calculated from the control points within
``gantry_tolerance`` of its angle, 3 degrees by default. The angles are
compared as they are held, from -180 to 180 degrees, without wrapping round at
180 degrees: a control point held at -180 degrees is 359 degrees from 179 and
is not selected by ``gantry_angles=(0, 179)``, whereas one held at 180 is. To
select a beam at 180 degrees, give the angle that the delivery holds, which
the gantry angles of the delivery show. Every control point next to a change
in monitor units must match exactly one requested angle within the tolerance,
or ``AssertionError`` is raised. If that check passes, a requested angle with
no matching control points raises ``ValueError``, as for
``gantry_angles=(0, 180, 90)`` in a delivery of beams at 0 and 180 degrees.
The monitor units delivered while the gantry turns from one of those angles to another, as
in an arc, are in none of these MetersetMaps; the MetersetMap of the whole
delivery includes them.

Writing an RT Plan
------------------

:meth:`pymedphys.Delivery.to_dicom` writes a delivery into an RT Plan template
whose beams each have one gantry angle, giving each beam the control points at
its angle. It refuses, with ``ValueError``, two kinds of delivery that it cannot
write as delivered: one with monitor units delivered between control points
that match different beams of the template, as in an arc from one beam's gantry
angle to another's, and one whose collimator turns by 180 degrees while monitor
units are delivered, because the angles do not tell the direction of that turn.
The writer also refuses a step of more than 180 degrees between unequal
orientations in the signed range from -180 to 180 degrees. For example, 179
and -179 degrees alone could describe either a 2 degree crossing or a 358
degree turn through zero. When the source establishes the path, continuous
collimator angles such as 179 and 181 degrees let the writer encode the short
crossing. The gantry still has to fit its template beam's signed matching
window. An increasing angle is written ``CW`` for the
gantry, viewed from the isocentre towards the gantry, and ``CC`` for the
collimator, which DICOM views from the radiation source (PS3.3 C.8.8.14).
Equivalent orientations such as +180 and -180 degrees are written as
``NONE`` for angle-only data.

An RT Plan can specify a long collimator rotation even when its signed
angles are close together. For example, 177 to 179 degrees with a ``CW`` tag
encodes 358 degrees. ``from_dicom`` raises ``ValueError`` when the source
explicitly selects the long path and the stored signed angles would describe
the short path.

Between irradiating intervals, the writer can remove intermediate
control points recorded at the same cumulative MU. ``from_dicom`` refuses
a declared beam-off collimator path that the retained angles would change.
For example, a 0 to 180 degree move with ``CC`` can round-trip while the
same endpoints with ``CW`` raise ``ValueError`` on import.
The check also applies when the writer would emit ``NONE`` because the
retained endpoints denote one orientation, as with +180 and -180 degrees.

***
API
***

.. automethod:: pymedphys.Delivery.from_dicom

.. automethod:: pymedphys.Delivery.metersetmap

.. automethod:: pymedphys.Delivery.to_dicom
