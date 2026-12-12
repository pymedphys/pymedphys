.. warning::

   **Research use only.** Do not use the Pinnacle Export Tool clinically.
   Some values are hard-coded. Support and validation vary by object and
   Pinnacle version. Compare outputs with original DICOM from the same
   Pinnacle version before using them in research.

   **Check earlier exports before repeating an analysis.** A re-export can
   use the same SOP Instance UID and filename. Export to a clean directory,
   replace affected analysis inputs, clear any cached copies in your
   research tools, and check the files those tools actually load.

   * **RT Dose.** Re-export feet-first plans and grids with unequal voxel
     sizes. Earlier versions could reverse frame placement or exchange the
     in-plane spacings. Check the dose at the prescription point, the
     signed frame offsets, and the coordinates of known landmarks against
     the CT. Check every beam, particularly for points near a grid boundary.
     Resolve invalid or ambiguous prescription points in the source
     before retrying.
   * **RT Structure Set.** Re-export and verify CT references for markers
     and contours, especially for feet-first plans. They could reference
     a different slice even when the point coordinates were correct.
     Off-plane points now have no individual image reference.
   * **CT reconstructed from raw pixels.** Recheck all series created
     from ``ImageSet_N.img`` without an ``ImageSet_N.DICOM`` directory.
     Earlier versions assumed a centred field of view and could misplace
     pixels even with equal spacing. Unequal pixel sizes could also swap
     the measured distances along the two axes. For a square matrix,
     re-export and verify orientation, position, and known distances
     against original DICOM or an independent reference.
   * **Rectangular raw CT.** If Rows and Columns differ, recover the
     original DICOM CT or an independently verified replacement, even if
     the two pixel spacings are equal. Earlier versions could exchange Rows
     and Columns. This version refuses to reconstruct a rectangular raw
     matrix. When the original DICOM series is present, the exporter uses
     its existing geometry directly.

   Repeat affected contouring, dose calculation, registration,
   measurements, and comparisons only after checking the replacement data.
   Check privacy before sharing any output. Reconstructed CT now includes
   Patient's Name and Patient's Birth Date, and RT Structure Sets include
   Referring Physician's Name.
