##################
Coordinate Systems
##################

.. py:module:: pymedphys.coordinate_systems

*******
Summary
*******

:mod:`pymedphys.coordinate_systems` converts positions between three
coordinate systems: "DICOM patient", "IEC patient", and "IEC fixed".
:func:`~pymedphys.coordinate_systems.convert_points` converts points, and
:func:`~pymedphys.coordinate_systems.transform` gives the 4 by 4 matrix of a
conversion. The names are compared exactly, and the module holds them as
constants:

.. code-block:: python

    from pymedphys import coordinate_systems as cs

    cs.DICOM_PATIENT  # "DICOM patient"
    cs.IEC_PATIENT  # "IEC patient"
    cs.IEC_FIXED  # "IEC fixed"

    points = [[10.0, -20.0, 80.0]]  # (x, y, z) in mm, one point per row

    # The two patient systems move with the patient: no setup is needed.
    in_iec_patient = cs.convert_points(points, cs.DICOM_PATIENT, cs.IEC_PATIENT)

    # "IEC fixed" is fixed in the room: say where the patient is.
    setup = cs.PatientSetup(
        patient_position="HFS",  # Patient Position (0018,5100)
        isocentre=(10.0, -20.0, 30.0),  # Isocenter Position (300A,012C), mm
        patient_support_angle=0.0,  # Patient Support Angle (300A,0122), degrees
    )
    in_room = cs.convert_points(points, cs.DICOM_PATIENT, cs.IEC_FIXED, setup=setup)
    # [[0.0, 50.0, 0.0]]: 50 mm from the isocentre toward the gantry

Points have (x, y, z) along their last dimension, and any number of leading
dimensions. They are a NumPy array (a ``numpy.ndarray``, a ``numpy.memmap``, or
a ``numpy.ma.MaskedArray`` of either with no value masked), or a list or a
tuple of real numbers, of NumPy arrays, or of such lists or tuples. A real
number is a Python ``int`` or ``float``, or a NumPy integer or real
floating-point scalar. Each of these types is accepted itself, not a subclass
of it, and a masked array's mask is read as numpy.ma keeps it, so that no code
of the caller's runs while the points are checked and converted, and the values
checked are the values converted. Among other values, a masked array must have
a dimension. Anything else is refused, such as a pydicom ``MultiValue``, a
structured array, a pandas DataFrame, or a buffer: some can give NumPy their
values in a way that drops a mask, and which of their values is x, y, or z is
the caller's to know. Find which of its values give each point's x, y, and z in
mm, by name where it names them, as a structured array's fields and a
DataFrame's columns may be stored in another order than x, y, and z; deal with
any masked or missing values; and give them in that order, as floats or as a
NumPy array of floats. Convert a value such as pydicom's ``DSfloat`` or ``IS``,
or a Decimal, such as pydicom gives with its ``use_DS_decimal`` option, in mm,
with :func:`float`. The examples in the API section below run as tests.

Three preconditions apply, each to some conversions. First, by the module's
convention, "IEC patient" has the origin of "DICOM patient", so coordinates
in an IEC patient frame centred elsewhere need an offset: the frame's origin,
converted to "IEC patient", added before converting them, or subtracted to
express converted points in that frame. Second, a conversion between
"IEC fixed" and either patient system takes the setup's isocentre to the
origin of "IEC fixed", so the points and the isocentre must be in the same
patient frame, and the setup must be that of the beam and control point the
points are wanted for. Third, such a conversion gives the planned pose only
when the patient's axes lie along the table top's, as one of the eight
Patient Positions says; a patient turned relative to the table top by other
angles, such as on a pitched or rolled fixation device, needs a verified
mapping of the patient to the room instead. `Origins`_ says more on each.

The definitions on this page come from DICOM PS3.3 (2026e) where it states
them. The points that DICOM's text does not settle were checked against
IEC 61217:2011, which defines the IEC systems, as far as the copies available
allowed. `Checks against IEC 61217`_ says what each point rests on, and which
are not verified.

*****************
The three systems
*****************

.. list-table::
    :header-rows: 1
    :widths: 14 12 16 16 16 12 14

    * - System
      - Moves with
      - x increases toward
      - y increases toward
      - z increases toward
      - Origin
      - Source
    * - "DICOM patient"
      - The patient
      - The patient's left
      - The patient's posterior
      - The patient's head
      - Set by the image's frame of reference
      - PS3.3 C.7.6.2.1.1
    * - "IEC patient"
      - The patient
      - The patient's left
      - The patient's head
      - The patient's anterior
      - That of "DICOM patient", by the module's convention (see `Origins`_)
      - PS3.3 C.8.8, note; IEC 61217:2011 3.11 and Annex B, read in its Russian adoption (item 5)
    * - "IEC fixed"
      - The treatment room
      - The right of an observer who faces the gantry
      - The gantry
      - Up
      - The isocentre, for isocentric equipment
      - IEC 61217:2011 3.2 a) and 3.3 (item 1); PS3.3 C.8.8.25.6.1

The patient axes are those of DICOM's biped convention, which PS3.3
C.7.6.2.1.1 gives for an Anatomical Orientation Type (0010,2210) that is
absent or BIPED. The module receives bare coordinates, so it cannot tell a
QUADRUPED frame, whose axes differ, from a biped one.

"DICOM patient" and "IEC patient" are related by the equation of the note to
PS3.3 C.8.8,
:math:`(X, Y, Z)_{\mathrm{DICOM}} = (X, -Z, Y)_{\mathrm{IEC}}`.

Origins
=======

The note to PS3.3 C.8.8 relates the two patient systems by a rotation alone:
"Rotating the IEC PATIENT Coordinate System described in IEC 62C/269/CDV
(1999) by 90 degrees counter-clockwise (in the negative direction) about the
x-axis yields the DICOM Patient-Based Coordinate System", with
:math:`(X, Y, Z)_{\mathrm{DICOM}} = (X, -Z, Y)_{\mathrm{IEC}}` and no offset.
Read literally, that equation makes the two origins coincide, and the module
takes that as its convention: its "IEC patient" has the origin of
"DICOM patient", and a conversion between the two turns the axes and moves no
point. IEC 61217:2011, read in its Russian adoption, leaves the origin to be
chosen: clause 3.11 makes it a point of the patient's anatomy chosen for
convenience, which need not lie in or on the patient, and Annex B notes that
translations are needed where the IEC and DICOM origins differ (item 5 of
`Checks against IEC 61217`_). The module's convention takes the DICOM origin
as that point, which the standard does not rule out, and the offset below
handles any other.

Coordinates in an IEC patient frame whose origin is elsewhere, such as a
point chosen when the data were exported, are not in the module's
"IEC patient" until that origin is accounted for. With the frame's origin
known in "DICOM patient" coordinates, convert the origin to "IEC patient" as
a point, as ``shift``. Subtract ``shift`` after converting points to express
them in the frame, and add it to the frame's coordinates before converting
them:

.. code-block:: python

    origin = [10.0, -20.0, 30.0]  # the frame's origin in "DICOM patient", mm
    shift = cs.convert_points(origin, cs.DICOM_PATIENT, cs.IEC_PATIENT)

    # From "DICOM patient" to the frame: the origin itself becomes (0, 0, 0).
    in_frame = cs.convert_points(points, cs.DICOM_PATIENT, cs.IEC_PATIENT) - shift

    # From the frame to "DICOM patient", or with a setup to "IEC fixed".
    in_dicom = cs.convert_points(in_frame + shift, cs.IEC_PATIENT, cs.DICOM_PATIENT)

Equally, the module does not relate one Frame of Reference (0020,0052) to
another (PS3.3 C.7.4.1.1.1). "DICOM patient" points from a different frame of
reference than the isocentre's must first be registered to it.

The module assumes isocentric equipment in the nominal pose that the setup
describes. For isocentric equipment, "IEC fixed" has its origin at the
isocentre (IEC 61217:2011 3.3), and a conversion between it and either
patient system takes the setup's isocentre to that origin. So:

- the points and the isocentre must be in the same patient frame: the same
  frame of reference for "DICOM patient" points, and the module's
  "IEC patient", whose origin is that of "DICOM patient", for "IEC patient"
  points;
- the isocentre and the angles must be those of the beam and control point
  that the points are wanted for;
- the patient's axes must lie along the table top's, as one of the eight
  Patient Positions says (the table in `The conversion to "IEC fixed"`_);
  and
- the result then places the patient as the plan does, with the planned
  isocentre at the machine's isocentre and the patient lying as the Patient
  Position says.

A plan can turn the patient relative to the table top while the table top
itself is level, for example on a fixation device that is pitched or rolled.
DICOM gives a fixation device's angles apart from the table top's: Fixation
Device Pitch Angle (300A,0199) and Fixation Device Roll Angle (300A,019A),
each optional (Type 3), give the orientation of the device, its pitch relative
to the IEC patient support system and its roll relative to the pitched device
(PS3.3 C.8.8.12). IEC 61217:2011 gives the patient system rotations of its own
relative to the table top (clause 3.11, read in its Russian adoption), of
which the eight positions are whole quarter turns. A
:class:`~pymedphys.coordinate_systems.PatientSetup` has no place for a
fixation device's angles, nor for other angles of those rotations, and a
device's angles give the device's orientation, not necessarily the patient's.
Where the patient's axes are not along the table top's as one of the eight
positions says, the result is not the planned pose: convert such points with a
verified mapping of the patient to the room instead.

The reverse conversion, from "IEC fixed", gives patient points in the frame
of the supplied isocentre.

What each conversion needs
==========================

Between "DICOM patient" and "IEC patient" the relation is fixed, and a
:class:`~pymedphys.coordinate_systems.PatientSetup` given to that conversion,
or to a conversion from a system to itself, is refused. A conversion between
"IEC fixed" and either patient system needs one, because where the patient is
in the room depends on:

- the Patient Position (0018,5100), which says how the patient lies on the
  table top, with the patient's axes along the table top's (see `Origins`_);
- the isocentre, in "DICOM patient" coordinates as Isocenter Position
  (300A,012C) gives it, which becomes the origin of "IEC fixed", and must be
  known;
- the Patient Support Angle (300A,0122), Table Top Pitch Angle (300A,0140),
  and Table Top Roll Angle (300A,0144), which turn the table top in the room;
- the Table Top Eccentric Angle (300A,0125), whose supported domain is zero
  or a whole number of turns. Other values are refused (see item 4 of
  `Checks against IEC 61217`_).

In an RT Plan, the Patient Position is in an item of the Patient Setup
Sequence (300A,0180). It is Type 1C there: an item may give only Patient
Additional Position (300A,0184), a user-defined description, and the defined
term must then be found another way (PS3.3 C.8.8.12). A beam names its item
with Referenced Patient Setup Number (300C,006A), which is optional (Type 3),
so a beam may name none, and its setup must then be identified another way,
for example as the plan's only item. The same item can list fixation devices
in its Fixation Device Sequence (300A,0190). A pitched or rolled device may
turn the patient relative to the table top, as other causes may. Where the
patient is so turned, the patient's axes are not along the table top's as
the Patient Position says, and the conversion does not give the planned pose
(see `Origins`_).

The points must be in the same frame of reference as the plan's isocentre;
points from another frame of reference must first be registered to it (see
`Origins`_).

The isocentre and the angles are in the beam's control points. All applicable
values are given at control point 0, and a value that changes at any control
point of the beam is given at every control point (PS3.3 C.8.8.14.5). A value
absent from a later control point is therefore unchanged from control point 0,
not zero. The Table Top Pitch Angle and Table Top Roll Angle are present only
if the treatment delivery device requires them (PS3.3 C.8.8.14), so their
absence does not by itself say that they are zero. The defaults of
:class:`~pymedphys.coordinate_systems.PatientSetup`, by contrast, state that
each angle is zero.

Isocenter Position is Type 2C in the control points (PS3.3 C.8.8.14). It is
required at control point 0, and at every control point if it changes during
the beam, but where required it may be empty, with no value, when the value
is unknown (PS3.5 7.4.3 and 7.4.4). An empty value at control point 0 leaves
nothing for a later control point to inherit. A conversion between
"IEC fixed" and either patient system needs the isocentre of the beam and
control point to be known, as three coordinates in the same frame of
reference as the points. Where the plan leaves it unknown, take it from a
verified source in that frame, or do not make the conversion. Do not put the
DICOM origin in its place, which would move every converted point by the
isocentre's distance from that origin. pydicom reads an empty Isocenter
Position as None, which :class:`~pymedphys.coordinate_systems.PatientSetup`
refuses.

The gantry and collimator angles are not needed, because none of the three
systems turns with the gantry or the collimator. The table's lateral,
longitudinal, and vertical positions are not needed either, because the plan
states the isocentre in patient coordinates, and the rotations fix the
orientation whatever point they turn about.

The conversion to "IEC fixed"
=============================

With :math:`R_{pp}` the patient's axes on the table top for the stated
position, :math:`\theta_s` the patient support angle, :math:`\psi` the table
top pitch angle, :math:`\varphi` the table top roll angle, and :math:`R_x`,
:math:`R_y`, and :math:`R_z` right-handed rotations about each axis:

.. math::

    \mathbf{p}_{\mathrm{IEC\ fixed}} = R_z(\theta_s)\, R_x(\psi)\,
    R_y(\varphi)\, R_{pp}\, \left(\mathbf{p}_{\mathrm{DICOM}}
    - \mathbf{p}_{\mathrm{isocentre}}\right)

The columns of :math:`R_{pp}` say where the patient's left, posterior, and
head point on the table top at zero angles. Each is written from the words of
the defined term in PS3.3 C.7.3.1.1.2, where head first (HF) puts the head
toward the gantry and feet first (FF) the feet; supine (S) is face up, prone
(P) face down, decubitus right (DR) right side down, and decubitus left (DL)
left side down:

.. list-table::
    :header-rows: 1

    * - Patient Position
      - Patient's left
      - Patient's posterior
      - Patient's head
    * - HFS
      - +x
      - −z
      - +y
    * - HFP
      - −x
      - +z
      - +y
    * - FFS
      - −x
      - −z
      - −y
    * - FFP
      - +x
      - +z
      - −y
    * - HFDR
      - +z
      - +x
      - +y
    * - HFDL
      - −z
      - −x
      - +y
    * - FFDR
      - +z
      - −x
      - −y
    * - FFDL
      - −z
      - +x
      - −y

The senses of the angles:

- The Patient Support Angle increases counter-clockwise, seen from above. At
  90 degrees, the head of a head first patient points to −x. This is read from
  example c of PS3.3 C.8.8.14.8, in which a "Table Angle" that moves
  counter-clockwise from 170 to 160 degrees turns by 350 degrees, so that a
  counter-clockwise turn increases the angle; the rotation direction of the
  Patient Support Angle is seen from above (300A,0123). The example names a
  "Table Angle", not the Patient Support Angle, and refers the direction of
  increase to IEC 61217, whose clause 3.8, read in its Russian adoption,
  gives the same sense, though the adoption's clause 7.6 gives the opposite
  (item 3 of `Checks against IEC 61217`_).
- The Table Top Pitch Angle increases clockwise as seen from the table top's
  origin looking along its +x axis, which raises the table top's +y end, the
  end toward the gantry when the Patient Support Angle is 0. The Table Top Roll
  Angle increases clockwise as seen from the origin looking along +y, which
  lowers the table top's +x side (PS3.3 C.8.8.14.12). Clause 3.10 of
  IEC 61217:2011, read in its Russian adoption, defines both senses as DICOM
  does. Both are therefore right-handed rotations.
- Pitch and roll turn the table top about its own axes, which turn with the
  patient support (PS3.3 C.8.8.14.12).
- Pitch is applied before roll, and roll turns about the table top's y axis
  as pitch has left it. PS3.3 C.8.8.14.12 states that "The Pitch Angle
  rotation is applied before the Roll Angle rotation". The rationale of DICOM
  correction proposal CP-1966, which added that sentence, says that in its
  figure of the roll angle "the roll is applied to the Y’ axis where Y’
  already contains the pitch applied to X axis". IEC 61217:2011 agrees: its
  clause 3.2 g) applies rotations in "the sequence in which these rotations
  are described in Clause 3 of this standard", each "about one particular
  axis of its own system" (clause 3.2 f) 2)), and clause 3.10, read in the
  Russian adoption, describes pitch about Xt before roll about Yt.

DICOM places no limit on the range of these angles (PS3.3 C.8.8.14.13), so any
finite angle is accepted. Rotations by whole quarter turns are exact: for the
eight positions with every angle a multiple of 90 degrees, the conversion
takes axes to axes with no round-off.

************************
Checks against IEC 61217
************************

These are the points that DICOM's text does not settle. They were checked
against IEC 61217:2011 (edition 2.0) as far as two copies allowed: a free
preview of the English text, which ends within clause 3.6, and
GOST R IEC 61217-2013, the Russian national standard that adopts
IEC 61217:2011 as identical (IDT), for the later clauses and the annexes.
Where the two copies overlap, the adoption is not word for word: it omits the
last sentence of clause 3.3, which item 1 quotes, and departs in places from
clauses 3.2 and 3.6. Quotations of IEC 61217 are of its English text. What is
given from the Russian adoption is translated for this page, and is not a
reading of the English text.

Items 1 and 2 bear on every conversion to or from "IEC fixed", item 3 on
each such conversion with a Patient Support Angle that is not a multiple of
180 degrees, and item 5 on every conversion to or from "IEC patient". Item 4
bears on no conversion that the module performs. Item 1 is checked against
the English text; items 3, 4, and 5 against the Russian adoption only, which
contradicts itself on item 3; and neither copy of IEC 61217 settles item 2.
Check items 2 and 3 against the equipment, or item 3 against the English
text, before relying on a conversion that they bear on.

1. **The handedness and origin of "IEC fixed": checked against the English
   text.** Clause 3.2 a) states that "All coordinate systems are Cartesian
   right-handed". Clause 3.3 defines "a horizontal coordinate axis Yf
   directed from the ISOCENTRE toward the GANTRY", "a coordinate axis Zf
   directed vertically upward", and "a coordinate axis Xf, normal to Yf and
   Zf and directed to the viewer's right when facing the GANTRY", and states
   that "For ISOCENTRIC EQUIPMENT the origin If is the ISOCENTRE Io". These
   are the axes and the origin of the module's "IEC fixed", and the module's
   assumption of isocentric equipment is the condition of that sentence.
2. **Head first means the head toward the gantry: not settled by either
   copy of IEC 61217.** DICOM defines head first as "the patient's head being
   positioned toward the front of the imaging equipment"
   (PS3.3 C.7.3.1.1.2). Neither copy of IEC 61217 defines head first or
   feet first. The reading agrees with clauses 3.10 and 3.11 of the Russian
   adoption, by which, with every angle zero, the axes of IEC's patient
   system are parallel to those of "IEC fixed", with Yp toward the patient's
   head and so toward the gantry. Those clauses describe IEC's patient
   system, though, not DICOM's terms.
3. **The sense of the Patient Support Angle: checked against the Russian
   adoption, which contradicts itself.** Clause 3.8 of the adoption states
   that θs increases with a counter-clockwise rotation of the patient support
   seen from above, and its Figure 9, which draws θs = 345°, agrees. That is
   the right-handed sense about the upward axis Zs, which the English text's
   general rules lead one to expect: clause 3.2 a) refers the positive
   directions of angular movements to Figure 2, a right-handed system, and
   clause 3.1 says that in the figures an arrow around an axis "always shows
   clockwise rotation of that coordinate system about that axis when viewed
   from its origin and in the positive direction", noting that
   counter-clockwise rotations are "sometimes described in which the axis of
   rotation is not viewed from the origin". Clause 3.9 of the adoption agrees
   too: a rotation θs of the patient support with an eccentric rotation of
   360° − θs moves the table top parallel to itself, which holds only if θs
   increases in the same sense as θe, counter-clockwise seen from above (item
   4); and its Annex A (informative) combines the two rotations into one by
   θe + θs (A.3.2). But the adoption's clause 7.6, on the scale of the patient
   support's isocentric rotation, says that the reading increases with
   clockwise rotation seen from above. Its clause 7.4 likewise gives the wedge
   filter's scale the sense opposite to that of clause 3.6, which in both
   copies has the angle increase counter-clockwise as viewed from the
   radiation source. The English clauses 3.8 and 7.6 were not available. The
   module follows clause 3.8, as do example c of PS3.3 C.8.8.14.8 and the
   report of AAPM Task Group 11, `Information transfer from beam data
   acquisition systems <https://www.aapm.org/pubs/reports/or_01.pdf>`__,
   which, summarising IEC 1217 (1996), says that the patient support rotation
   "increases from 0° to 359° with counter-clockwise rotation as viewed from
   above".
4. **The sense of the Table Top Eccentric Angle: checked against the Russian
   adoption.** Clause 3.9 states that θe increases with a counter-clockwise
   rotation of the table top about the eccentric axis Ze, seen from above, and
   clause 7.7 gives its scale the same sense, which is also that of clause 3.8
   for the Patient Support Angle; Annex A combines the two rotations by θe +
   θs (A.3.2). DICOM states only that the rotation direction is seen from
   above. The module's supported domain remains zero or a whole number of
   turns, the same orientation whatever the sense, and a conversion between
   "IEC fixed" and either patient system refuses other values as outside it.
5. **The definition of "IEC patient": checked against the Russian
   adoption.** The note to PS3.3 C.8.8 relates DICOM's system to the
   IEC PATIENT system of a 1999 draft amendment to IEC 61217
   (IEC 62C/269/CDV), and adds "Refer to the latest IEC documentation for
   the current definition of the IEC PATIENT Coordinate System". Clause 3.11
   of the adoption defines the patient system "p", whose mother system is
   the table top's, with Xp positive toward the patient's left, Yp toward
   the head, and Zp toward the anterior: the axes of the 1999 draft, and of
   the module. Its origin Ip is a point of the patient's anatomy chosen for
   convenience, which need not lie in or on the patient. Annex B
   (informative) converts the IEC patient system to DICOM's by a rotation of
   90 degrees in the negative direction about the x axis, the relation of
   the note to PS3.3 C.8.8, and notes that if the origins of the two systems
   differ, translations are also needed. The module's convention, with the
   offset in `Origins`_, follows that.

The Patient Position is nominal. DICOM says of it: "This Attribute is intended
for annotation purposes only. It does not provide an exact mathematical
relationship of the patient to the imaging equipment" (PS3.3 C.7.3.1.1.2). A
conversion that uses it is exact for a patient who lies exactly as the term
says, and no more.

***********
Not covered
***********

- **Grids.** The module converts points. The positions of a grid's voxels can
  be converted as points, but the module does not relabel or resample a grid.
- **Other systems.** The IEC gantry, beam limiting device, wedge filter,
  X-ray image receptor, patient support, and table top systems are not names
  the module accepts.
- **Other positions.** Only the eight recumbent head first and feet first
  positions are accepted. Vertical, inverted, left first, right first,
  anterior first, and posterior first positions, and the RT position SITTING,
  are refused, with the eight listed.
- **A measured position.** The module takes the nominal Patient Position
  only, not a measured registration of the patient to the room.
- **A patient turned on the table top.** The patient's axes are taken to lie
  along the table top's, as one of the eight Patient Positions says. A
  patient turned relative to the table top by other angles, such as on a
  pitched or rolled fixation device (PS3.3 C.8.8.12), or by other angles of
  the patient system's own rotations of IEC 61217:2011 clause 3.11, read in
  its Russian adoption, needs a verified mapping of the patient to the room.
- **Quadrupeds.** The patient axes are DICOM's biped axes. A frame whose
  Anatomical Orientation Type (0010,2210) is QUADRUPED is not covered.

***
API
***

.. py:data:: DICOM_PATIENT
    :value: "DICOM patient"

.. py:data:: IEC_PATIENT
    :value: "IEC patient"

.. py:data:: IEC_FIXED
    :value: "IEC fixed"

.. py:data:: PatientPosition

    The type of the eight supported Patient Position (0018,5100) terms,
    ``Literal["HFS", "HFP", "FFS", "FFP", "HFDR", "HFDL", "FFDR", "FFDL"]``.

.. autoclass:: pymedphys.coordinate_systems.PatientSetup()

.. autofunction:: pymedphys.coordinate_systems.transform

.. autofunction:: pymedphys.coordinate_systems.convert_points
