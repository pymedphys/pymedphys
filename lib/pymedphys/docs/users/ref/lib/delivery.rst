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
hold angles from -180 to 180 degrees: an IEC angle above 180 degrees becomes
that angle less 360, so 270 becomes -90. An angle of exactly 180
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

MetersetMaps by gantry angle
----------------------------

:meth:`pymedphys.Delivery.metersetmap` calculates one MetersetMap for the
whole delivery, or one for each gantry angle given:

.. code-block:: python

    import pymedphys

    delivery = pymedphys.Delivery.from_dicom("ap_pa_plan.dcm")

    whole = delivery.metersetmap()
    anterior, posterior = delivery.metersetmap(gantry_angles=(0, 180))

Each MetersetMap by gantry angle is calculated from the control points within
``gantry_tolerance`` of its angle, 3 degrees by default, so
``gantry_angles=(0, 179)`` also selects the beam at 180 degrees. Every control
point next to a change in monitor units must be within the tolerance of exactly
one of the angles given, or ``AssertionError`` is raised. The monitor units
delivered while the gantry turns from one of those angles to another, as in an
arc, are in none of these MetersetMaps; the MetersetMap of the whole delivery
includes them.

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
written turning the long way round.

***
API
***

.. automethod:: pymedphys.Delivery.from_dicom

.. automethod:: pymedphys.Delivery.metersetmap

.. automethod:: pymedphys.Delivery.to_dicom
