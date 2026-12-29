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
a block ends, and a comment after a closing brace is allowed.

The reader refuses a file, with a ``ValueError``, rather than guess, when:

- the end of a Store block cannot be found, for example because the file ends
  inside it, or because it closes at a smaller indentation than the line that
  opened it;
- a Store block opens on the first line of a file that holds several trials, as
  the file is split at each copy of its first line;
- a Store block closes on the last line of the file. The reader leaves out the
  last line of every file, so give such a file a line after the block or
  remove the block.

These rules come from the layout of the Store blocks that the tests use, which
follow the example in `issue 1555 <https://github.com/pymedphys/pymedphys/issues/1555>`__. A layout beyond that, for example a Store
block whose lines are not indented as in that example, is not covered, and an
export of such a file should be checked.

***
API
***

.. autoclass:: pymedphys.pinnacle.PinnacleExport
   :members:

.. autoclass:: pymedphys.pinnacle.PinnaclePlan
   :members:

.. autoclass:: pymedphys.pinnacle.PinnacleImage
   :members:
