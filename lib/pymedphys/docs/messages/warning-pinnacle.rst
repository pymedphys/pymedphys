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
   RT Structure Sets include
   Referring Physician's Name.
