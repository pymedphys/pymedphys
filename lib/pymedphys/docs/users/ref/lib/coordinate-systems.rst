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
dimensions. They are a NumPy array, or a sequence, such as a list or a tuple,
of real numbers, of NumPy arrays, or of such sequences. Convert other
array-likes to a NumPy array of floats first, such as a pandas DataFrame with
``.to_numpy(dtype=float)``, after dealing with any missing values: some can
give NumPy their values in a way that drops a mask. Convert a Decimal, such as
pydicom gives with its ``use_DS_decimal`` option, with :func:`float`. The
examples in the API section below run as tests.

Two preconditions apply, each to some conversions. First, by the module's
convention, "IEC patient" has the origin of "DICOM patient", so coordinates
in an IEC patient frame centred elsewhere need an offset: the frame's origin,
converted to "IEC patient", added before converting them, or subtracted to
express converted points in that frame. Second, a conversion between
"IEC fixed" and either patient system takes the setup's isocentre to the
origin of "IEC fixed", so the points and the isocentre must be in the same
patient frame, and the setup must be that of the beam and control point the
points are wanted for. `Origins`_ says how to meet both.

The definitions on this page come from DICOM PS3.3 (2026e) where it states
them. IEC 61217, which defines the IEC systems, was not available when the
module was written. The points that DICOM's text does not settle are listed
under `Not yet verified against IEC 61217`_.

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
      - PS3.3 C.8.8, note; the current IEC definition not verified (item 5)
    * - "IEC fixed"
      - The treatment room
      - The right of an observer who faces the gantry
      - The gantry
      - Up
      - The isocentre
      - PS3.3 C.8.8.25.6.1 for y and z; the rest not verified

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
That places the IEC PATIENT origin of the 1999 draft at the DICOM origin, and
the module takes it as its convention: its "IEC patient" has the origin of
"DICOM patient", and a conversion between the two turns the axes and moves no
point. Whether the current IEC 61217 definition places the origin there, or
lets it be chosen, is among the points `Not yet verified against IEC 61217`_.
The convention holds either way, through the offset below.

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
describes. "IEC fixed" has its origin at the isocentre (item 1 of
`Not yet verified against IEC 61217`_), and a conversion between it and either
patient system takes the setup's isocentre to that origin. So:

- the points and the isocentre must be in the same patient frame: the same
  frame of reference for "DICOM patient" points, and the module's
  "IEC patient", whose origin is that of "DICOM patient", for "IEC patient"
  points;
- the isocentre and the angles must be those of the beam and control point
  that the points are wanted for; and
- the result places the patient as the plan does, with the planned isocentre
  at the machine's isocentre and the patient lying as the Patient Position
  says.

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
  table top;
- the isocentre, in "DICOM patient" coordinates as Isocenter Position
  (300A,012C) gives it, which becomes the origin of "IEC fixed";
- the Patient Support Angle (300A,0122), Table Top Pitch Angle (300A,0140),
  and Table Top Roll Angle (300A,0144), which turn the table top in the room;
- the Table Top Eccentric Angle (300A,0125), whose supported domain is zero
  or a whole number of turns. Other values are refused (see
  `Not yet verified against IEC 61217`_).

In an RT Plan, the Patient Position is in an item of the Patient Setup
Sequence (300A,0180). It is Type 1C there: an item may give only Patient
Additional Position (300A,0184), a user-defined description, and the defined
term must then be found another way (PS3.3 C.8.8.12). A beam names its item
with Referenced Patient Setup Number (300C,006A), which is optional (Type 3),
so a beam may name none, and its setup must then be identified another way,
for example as the plan's only item.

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
  increase to IEC 61217 (see `Not yet verified against IEC 61217`_).
- The Table Top Pitch Angle increases clockwise as seen from the table top's
  origin looking along its +x axis, which raises the table top's +y end, the
  end toward the gantry when the Patient Support Angle is 0. The Table Top Roll
  Angle increases clockwise as seen from the origin looking along +y, which
  lowers the table top's +x side (PS3.3 C.8.8.14.12). Both are therefore
  right-handed rotations.
- Pitch and roll turn the table top about its own axes, which turn with the
  patient support (PS3.3 C.8.8.14.12).
- Pitch is applied before roll, and roll turns about the table top's y axis
  as pitch has left it. PS3.3 C.8.8.14.12 states that "The Pitch Angle
  rotation is applied before the Roll Angle rotation". The rationale of DICOM
  correction proposal CP-1966, which added that sentence, says that in its
  figure of the roll angle "the roll is applied to the Y’ axis where Y’
  already contains the pitch applied to X axis".

DICOM places no limit on the range of these angles (PS3.3 C.8.8.14.13), so any
finite angle is accepted. Rotations by whole quarter turns are exact: for the
eight positions with every angle a multiple of 90 degrees, the conversion
takes axes to axes with no round-off.

**********************************
Not yet verified against IEC 61217
**********************************

These points rest on DICOM's text, are inferred from it, or take IEC 61217's
definitions without its text, and have not been checked against the text of
IEC 61217. Items 1 and 2 bear on every conversion to or from "IEC fixed",
item 3 on each such conversion with a Patient Support Angle that is not a
multiple of 180 degrees, and item 5 on every conversion to or from
"IEC patient". Check them against IEC 61217, or against the equipment, before
relying on such a conversion. Item 4 bears on no conversion that the module
performs, because conversions between "IEC fixed" and either patient system
support a Table Top Eccentric Angle of zero or a whole number of turns only.

1. **The handedness and origin of "IEC fixed".** PS3.3 C.8.8.25.6.1 gives its
   y axis toward the gantry and its z axis upwards, and says that "With Y and
   Z-axes defined, the X-axis of IEC FIXED is also given". That x points to
   the right of an observer who faces the gantry assumes a right-handed
   system. That the origin is the isocentre is IEC 61217's definition, not
   stated in the text read. Two sources agree, without settling it: DICOM's
   Figure C.8.8.25-2b, a view from above, draws +x to the right of an
   observer who faces the gantry, as read from the drawing; and the report of
   AAPM Task Group 11, `Information transfer from beam data acquisition
   systems <https://www.aapm.org/pubs/reports/or_01.pdf>`__, summarising
   IEC 1217 (1996), says that all its coordinate systems "are right-handed
   Cartesian systems", with Xf "directed to the viewer’s right when facing
   the gantry", Yf "from the isocenter toward the gantry", and Zf "upwards
   from the isocenter".
2. **Head first means the head toward the gantry.** DICOM defines head first
   as "the patient's head being positioned toward the front of the imaging
   equipment".
3. **The sense of the Patient Support Angle.** It is read from example c of
   PS3.3 C.8.8.14.8, which names a "Table Angle" and refers the direction of
   increase to IEC 61217. It matters for every Patient Support Angle that is
   not a multiple of 180 degrees. Two sources agree, without settling it:
   DICOM's Figure C.8.8.25-2b draws the angle from the fixed y axis to the
   patient support's, with the patient support's x axis turned toward the
   fixed y axis, which is counter-clockwise seen from above; and the AAPM
   Task Group 11 report cited in item 1 says that the patient support
   rotation "increases from 0° to 359° with counter-clockwise rotation as
   viewed from above".
4. **The sense of the Table Top Eccentric Angle.** DICOM states that its
   rotation direction, like the Patient Support Angle's, is seen from above,
   and no example or definition says in which sense it increases. The
   supported domain is therefore zero or a whole number of turns, which is
   the same orientation whatever the sense. A conversion between
   "IEC fixed" and either patient system refuses other values as outside it.
5. **The current definition of "IEC patient".** The note to PS3.3 C.8.8
   relates DICOM's system to the IEC PATIENT system of a 1999 draft amendment
   to IEC 61217 (IEC 62C/269/CDV), and adds "Refer to the latest IEC
   documentation for the current definition of the IEC PATIENT Coordinate
   System". The module's axes are those of the 1999 draft. Whether the
   current definition keeps them is not settled by the text read here. Nor
   is where it places the origin, which the module's convention leaves to
   the caller's offset (see `Origins`_).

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
