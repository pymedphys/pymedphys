.. warning::

   **Research use only.** The Pinnacle Export Tool is intended for research
   purposes only. Do not use it clinically. Inclusion in the public Python
   API does not imply clinical suitability or clinical validation.

   Some conversion values are hard-coded rather than taken from the source
   data. Conversion support and validation vary by DICOM object and Pinnacle
   version, and some objects may not be converted correctly. Before using the
   output in research, compare it with the corresponding DICOM objects
   exported directly by the same Pinnacle version.

   RT Dose exported with earlier versions of PyMedPhys may place the
   dose in the wrong positions for feet-first plans and for dose grids with
   unequal voxel sizes. A re-export has the same SOP Instance UID and file
   name as the earlier one: replace the earlier RT Dose in your analysis
   inputs, and check that your software has loaded the corrected geometry,
   before repeating any analysis. The experimental DICOM RT viewer reads
   the two Pixel Spacing values in the opposite order, so it displays dose
   pixels of unequal row and column spacing distorted until pull request
   #2832 corrects it.
