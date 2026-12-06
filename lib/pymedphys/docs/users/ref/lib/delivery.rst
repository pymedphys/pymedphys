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
hold angles from -180 to 180 degrees: an IEC angle from 0 to 360 degrees that
is above 180 becomes that angle less 360, once, so 270 becomes -90. An angle
outside 0 to 360 degrees, which DICOM permits as an equivalent encoding, is not
wrapped into that range. An angle of exactly 180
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

:meth:`pymedphys.Delivery.from_monaco` applies the rule above to the control
points of one dynamic run, the records of a TEL file marked ``1,1`` that follow
one another with increasing monitor units. Only points in that run supply
neighbouring angles. Each static segment, a record marked ``2,2``, is converted
on its own, so a static segment at 180 degrees is 180 whatever beams are beside
it: three static segments at 90, 180 and 0 degrees read 90, 180 and 0, and the
four fields of a box at 0, 90, 180 and 270 read 0, 90, 180 and -90. The sign of
an angle of 180 degrees that is the end of a dynamic run, such as an arc from
190 to 180 degrees, which is -180, can therefore differ from that of a static
segment at 180 degrees after it. A dynamic run in which an angle of 180 degrees
has two equally near control points of different signs, such as 170, 180 and
190 degrees, still raises ``ValueError``.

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
the gantry angles of the delivery show. Each angle given needs control points
within the tolerance: if one has none, as for ``gantry_angles=(0, 180, 90)`` in
a delivery of beams at 0 and 180 degrees, ``ValueError`` is raised. Every
control point next to a change in monitor units must be within the tolerance of
exactly one of the angles given, or ``AssertionError`` is raised. The monitor
units delivered while the gantry turns from one of those angles to another, as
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
It writes each direction of rotation from the sign of the change in angle, so a
collimator that turns across 180 degrees, such as from 179 to -179 degrees, is
written turning the long way round. A change of 360 degrees, as between the two
signed forms of 180 degrees, is no rotation and is written as ``NONE``. So a
collimator held at 180 degrees, whether read as 180 or -180, is written at 180
degrees with no rotation, including across the step between the end of a
dynamic Monaco run at -180 and a static segment at 180.

***
API
***

.. automethod:: pymedphys.Delivery.from_dicom

.. automethod:: pymedphys.Delivery.from_monaco

.. automethod:: pymedphys.Delivery.metersetmap

.. automethod:: pymedphys.Delivery.to_dicom
