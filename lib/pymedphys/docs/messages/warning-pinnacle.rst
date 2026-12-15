.. warning::

   **Research use only.** Do not use the Pinnacle Export Tool clinically.
   Some values are hard-coded. Support and validation vary by object and
   Pinnacle version. Compare outputs with original DICOM from the same
   Pinnacle version before using them in research.

   **Check earlier exports before repeating an analysis.** A re-export can
   use the same SOP Instance UID and filename. Export to a clean directory,
   replace affected analysis inputs, clear any cached copies in your
   research tools, and check the files those tools actually load.
   Version 0.42.0 changes generated RT identifiers to distinguish these
   corrections from historical exports. The three RT objects share a
   selection of input files, trial, and ROI filter. When filtering ROIs
   through Python, export structures first and use the same plan object
   for the plan and dose. Never mix objects from different runs without
   checking all references and source identities.

   * **RT Plan.** Recover the original vendor plan. Earlier exports could
     repeat the final aperture for an entire arc, reverse leaf banks,
     misplace jaws, use the wrong leaf geometry, and give incorrect or
     negative MU. Changing trials could reuse identifiers. Compare each
     control point, energy, machine, jaw, leaf pair, and meterset with the
     original. A plausible total does not establish correct delivery.
     Recalculate affected results. Dynamic plans and unverified beam
     models are now refused.
   * **RT Dose.** Re-export feet-first plans and grids with unequal voxel
     sizes. Earlier versions could reverse frame placement or exchange the
     in-plane spacings. Check the dose at the prescription point, the
     signed frame offsets, and the coordinates of known landmarks against
     the CT. Check every beam, particularly for points near a grid boundary.
     Resolve invalid or ambiguous prescription points at the source.
     Earlier exports could also omit beams with empty or zero-filled
     dose files and still label the result ``PLAN``. This can understate
     the total dose. Recover the full trial, verify each beam grid and
     prescription, and repeat affected analyses. Export now stops if any
     beam grid is missing, empty, or zero-filled, even when exporting
     without the RT Plan. If a reader rejected an earlier dose file,
     re-export it with the required DICOM file meta group length and
     version.
   * **RT Structure Set.** Re-export and verify CT references for markers
     and contours, especially for feet-first plans. They could reference
     a different slice even when the point coordinates were correct.
     Off-plane points now have no individual image reference.
   * **CT reconstructed from raw pixels.** Recover the original DICOM for
     every series reconstructed from an ``ImageSet_N.img`` file. Older
     exports could exchange rows and columns, displace the origin, or
     use the wrong rescale intercept. In two Pinnacle 16.0 examples every
     stored value matched the original, but all reconstructed Hounsfield
     units were 24 too low. In a 16.2 example even stored values differed.
     A single offset cannot repair these series. Check stored words,
     rescale slope and intercept, Hounsfield units, geometry, and orientation
     against the originals. Raw reconstruction is now refused.
   * **Original images.** Verify the study, series, frame, and SOP instance
     references and the patient details in both CT and RT objects. The
     original image files retain their own demographics. A matching UID
     alone cannot resolve conflicting patient details. Stop and reconcile
     discrepancies at the source. An incomplete series can leave structure
     references to unavailable slices. Recover all missing slices before
     combining the objects.

   Repeat affected contouring, dose calculation, registration,
   measurements, and comparisons only after checking the replacement data.
   Treat the output as sensitive. A CT filename now uses the SHA-256
   digest of the original instance UID. Anyone with that UID can reproduce
   the digest. Original images can contain patient information, and
   RT Plan, RT Dose, and RT Structure Set can include Referring
   Physician's Name. Keep the source directory and loaded patient
   records unchanged during export. Reload the entire backup after
   source edits and verify the complete replacement set.
