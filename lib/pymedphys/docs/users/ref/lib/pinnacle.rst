####################
Pinnacle Export Tool
####################

*******
Summary
*******

Export DICOM objects from raw Pinnacle patient data for research workflows.
``pymedphys.pinnacle`` has been part of the public, non-experimental API since
PyMedPhys 0.40.0; see the :doc:`release notes </release-notes>`.

.. automodule:: pymedphys.pinnacle
   :no-members:

.. include:: /messages/warning-pinnacle.rst

.. seealso::

   For the command line interface, see :doc:`../cli/pinnacle`.

**********************
Store blocks in a file
**********************

Some Pinnacle text files, such as ``plan.Trial``, contain Store blocks. A Store
block begins with a ``Store = {`` line, followed by entries such as
``At .Pm = StringKeyDict {``, and ends with the ``};`` that closes it. The
export does not use them, so it skips them and reads the rest of the file as it
would without them.

A Store block is recognised only at the start of a line, outside a quoted value
and outside a ``/* ... */`` comment, so that a line reading ``Store = {`` inside
a multiline text field, such as a patient comment, stays part of that text.
Braces inside quoted values and comments are not counted when looking for where
a block ends. A comment after the final brace must end on the same line.
Otherwise text in the comment could replace a prescription field.

The reader raises ``ValueError`` if a block has no clear end, closes at a
smaller indentation than its opening line, or ends with an unfinished
comment or quoted string. Two file boundaries also matter.

- In a file with more than one line, the first line must not open a
  multiline Store block. The reader uses repetitions of the first line
  to split trials.
- A multiline Store block must close before the last physical line of
  the file. The reader omits that line from conversion. In a trial it
  checks the line first. It may be blank or contain closing braces,
  semicolons, or comments. A field or beam opening there stops the read,
  even if the file ends without a newline.

The first trial is the default for export. A leading blank line or a
one-line Store block can leave two trials in the same section. A
comment on a trial opening line can also hide the boundary between
prescriptions. This can happen when a trial ends and the next begins
on the same line, even with a comment between them. The reader raises
``ValueError`` before selecting a trial unless every section in
``plan.Trial`` contains one top-level ``Trial`` both in the original
text and after conversion. A repeated blank line or one-line Store
can delimit a section containing only a commented-out trial.
It also refuses to split trials inside a comment, quoted field, or
nested record. Outside skipped Store blocks, an indented or trailing
comment that continues on another line can expose its contents as
trial fields. So can a quoted field whose opening line is discarded
during conversion. The reader stops on these ambiguous layouts.

A whole-line comment between beams can span several lines if it starts
in the first column. Reading resumes after the closing line. A comment
that shares a line with a beam field or header raises ``ValueError``.
Previously a comment could hide the rest of the beams in that trial.

A closing brace and the next beam must be on separate lines. If a Store
or a beam ends on the line where the next beam starts, the reader raises
``ValueError`` before selecting a trial. Otherwise it could skip a whole
beam while leaving a plausible list. The same check protects prescription
fields on closing lines.

Keep each field and record opening on its own line. If a prescription
opens on the same line as an empty property, discarding that line can
assign its fraction count to the previous prescription. The reader
rejects multiple assignments on one line and empty beam, prescription,
or trial records written on one line. A separate empty property can
still be skipped. Braces and equals signs inside quoted names are part
of the name.

Each trial needs a distinct text name. A line break in a quoted name
can become a space when the file is read. If two names then match,
the reader raises ``ValueError`` before selecting any trial, even the
default. Check the names in Pinnacle and export the plan again with
distinct names. Recheck the selected trial, its beams, their prescription
links, and the fraction count for each prescription.

In earlier versions a commented-out trial with the same name as a real
trial could supply its prescription when selected by name. Check the
trial order, beam assignments, and fraction counts against the original
plan. Obtain a fresh export with separate trial records if the
boundaries are unclear.

The synthetic tests follow the example in
`issue 1555 <https://github.com/pymedphys/pymedphys/issues/1555>`__.
Other layouts, including ``Store ={`` without a space before the brace,
are outside this rule. Check the trials, beams, and prescription against
the original plan before using an export.

***
API
***

.. autoclass:: pymedphys.pinnacle.PinnacleExport
   :members:

.. autoclass:: pymedphys.pinnacle.PinnaclePlan
   :members:

.. autoclass:: pymedphys.pinnacle.PinnacleImage
   :members:
