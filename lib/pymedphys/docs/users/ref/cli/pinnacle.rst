Pinnacle Export Tool
====================

.. automodule:: pymedphys.cli.pinnacle
   :no-members:

.. seealso::

   For the Python library interface, see :doc:`../lib/pinnacle`.

Selecting a plan
----------------

``--plan`` takes the name of one plan. Without it, the command exports the
first plan that the ``Patient`` file lists, and says which. If no plan has
the given name, or several do, it exports nothing and stops with status 1.
An empty name, ``--plan ""``, selects the plan whose name is written as an
empty one. It doesn't select a plan that has no name.
``--trial`` works in the same way within the selected plan. Without it, the
command exports the plan's first trial.
Write each name as ``--list`` shows it. Names are read as the export writes
them, except that ``\"`` is read as a quote and ``\\`` as one backslash.
``--list`` shows ``(no name)`` for a missing name and ``(empty name, "")``
for an empty one, and puts a name that is written like one of these in quotes.

The command reads a file only if its layout is clear. It stops if a line has two
statements, an object or a text isn't complete, an object other than a list
repeats a name with another value, or there is other content between two trials.

The plan's name becomes the label of the RT Structure Set and RT Plan. DICOM
allows these labels 16 characters, two of which the RT Plan uses for ``.0``. If
the name has more than 14 characters, is empty or missing, or contains a
backslash or a control character, the label has the number of the plan's folder,
for example ``Folder 3`` for ``Plan_3``, and a warning says so. The RT Plan Name
then holds the whole name, if it has up to 64 characters that DICOM allows
there, and so does the Structure Set Description, with up to 1,024. If the
number has more than seven characters, the command stops.

Such a label isn't always unique. Another plan can have the name ``Folder 3``, and
another patient's export can have a ``Plan_3``. If a program shows only labels,
check the patient and the whole name before you pick a plan.

The patient's comment becomes the Study Description, with up to 64 characters,
and the RT Plan Description, with up to 1,024. One that DICOM can't hold there is
left out, and a warning says so.

Other names, identifiers, and descriptions are checked by their kind. A short
one, such as the patient ID or the machine's name, can't have a backslash, a tab,
or a line break. A long one, such as a beam's description, can. Each kind has a
longest length: 16 characters for the machine's name, 64 for the patient ID, and
64 for each group of a person's name, with the ``=`` that ends it and any space
that DICOM adds. The type of a structure, such as ``Organ``, is written in
capitals. If DICOM can't hold one of these, the command stops without writing that
object, and names the DICOM attribute. Numbers aren't checked in this way.

If the birth date, or the date and time of the trial, isn't written as year,
month, and day, or is missing from the trial, it is left out, and a warning says
so. A time can leave out the seconds.

A plan can have several machines. If two records have the name and version that a
beam uses, and they differ, the RT Plan isn't written.

Listing and export check every plan identifier before loading plans,
including when you request one by name. A missing or empty identifier,
an unsafe filename character, a trailing period or space, a duplicate
identifier (ignoring case), or a linked plan directory can stop the
command with a ``ValueError``. The folder name uses the identifier exactly
as the ``Patient`` file writes it. The eight public Pinnacle exports
that were checked number their plans 0, 1, 2, and so on. Python reads such
numbers as integers, as before. Any other
unquoted spelling, such as ``010`` or ``true``, is kept as text and names a
folder spelled the same way. Use ordinary
``Plan_<id>`` directories and keep the export unchanged while reading it.
The check covers selecting the plan folder. Use a trusted export without
linked data files inside it. If the layout is uncertain, obtain a fresh
export and check the plan identity and contents against the original.

Using a TAR archive
-------------------

The command keeps a temporary copy of the extracted files during listing
or export. It removes the copy on return, early exit, or exception.
Protect the temporary directory and check for leftover copies from older
runs or abrupt termination. Keep the original archive for any repeat
export.

Selecting image series
----------------------

``--image`` selects a CT series by UID or every series with ``all``.
The default modalities include the plan's primary CT. An original
``ImageSet_N.DICOM`` directory supplies the image geometry directly.

Use a stable copy with ordinary files and directories. Links or unsafe
image set identifiers stop image discovery or export. See the input
requirements in :doc:`../lib/pinnacle`.

CT export requires original DICOM. The exporter cannot establish the
stored values and calibration from raw pixels, even for a square image
with equal pixel spacing. It checks the selected series before writing
the batch. Supply the original series from the same study and frame.
Check that every referenced slice is present and belongs to the same
patient. Resolve any warning about incomplete or inconsistent original
data before using the result. See :doc:`../lib/pinnacle`.

Check the log and the actual output even if the command succeeds.
If the primary series lacks its ``.ImageInfo`` file, the reader skips
that series. A CT-only export can then finish without writing any files.
Recover the missing metadata before repeating the export.

Use a new, empty output directory under your control. Keep it and its
parents stable. The optional ``--mrn`` flag adds an identifier from the
input to the directory name. Omit it to keep the chosen directory name
and avoid including identifying information in the path.

A symbolic link or device at an intended image name stops export.
The command can replace existing files with matching CT or RT output
names. Other files remain in place. A failure while moving the completed
files can leave an incomplete set, or mix earlier and new files. Repeat a
failed export in a new, empty directory and check every output against
its original before use.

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
80-pair MLC with 5 mm leaves. Wedges, dynamic apertures, and unsupported
modifiers require the original vendor export. Check the machine version,
calibration, and dose grid for every beam. The exporter uses the grid at
the prescription point to derive MU and the machine precision to round
it. The second DICOM control point inherits the fixed aperture.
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
