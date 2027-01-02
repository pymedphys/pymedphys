<!-- markdownlint-disable MD024 MD039 -->

# Release Notes

All notable changes are documented here. Older entries describe the project
at the time of that release; references to former hosted apps, discussion
forums, and CI services may no longer be available. For current setup and
usage, see the [documentation](https://docs.pymedphys.com/en/latest/).

This project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

### Before upgrading from 0.41.0

**Some 0.41.0 calculations returned incorrect results without a warning.
Check the following inputs before reusing a result. The examples give the
scale of individual changes.**

- **[Security]** **Mosaiq logins on a shared server.** A Mosaiq login saved
  by the PyMedPhys GUI belongs to the server, not to one person. Everyone who
  opens the GUI there uses it, in 0.41.0 and in this release. If several
  people can reach your server, let each person run the GUI on their own
  computer instead, or let only people who may see that Mosaiq data reach
  the server. Use a Mosaiq account with read-only access. The guide
  says how to remove a saved login.
  [PR #2911](https://github.com/pymedphys/pymedphys/pull/2911)
- **CT extension.** If you used the private CT extension helper, verify
  the added planes against the original end spacing. With pydicom's
  Decimal reader at precision 3, extending a 0.8 mm stack could place a
  plane at −122 mm instead of −121.5 mm. Check the optional `SliceLocation`
  separately. Added planes could use patient z even when the original
  series measured from the first plane. Regenerate affected stacks from
  the original images.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **RT Plan identity.** Treat earlier `Delivery.to_dicom` exports as
  unapproved. A change from 20 to 60 MU could keep the original instance
  identifier, approval, and beam dose. Separate the original and derived
  plans, recalculate dose, and obtain a new review. Check that short
  irradiation intervals survived rounding. Export now retries with
  additional precision and refuses remaining collapsed intervals.
  Each derived plan or summed dose has a separate series identifying
  PyMedPhys as its creator. The treatment machine stays with the beam.
  Re-export development files with missing Part 10 fields or residual
  signatures in standard sequences. Inspect private payloads separately.
  Review every source of a summed dose for synthetic, research, service,
  or sensitive content. Earlier sums could retain only the first file's
  labels. Rebuild affected sums and verify the downloaded labels.
  A sum combining RESEARCH and SERVICE is refused.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **Dose comparisons and sums.** Repeat comparisons that used local
  codes with different or unverified dictionaries. Equal spellings could
  hide physically different units. Verify the definitions with each
  source. Check every saved plane against its physical position and
  regenerate sums with missing positions, stale frame extraction history,
  or contradictory sensitive content labels. A negative assessment of a
  source cannot certify the new sum. With development builds, check
  equivalent codes as well as primary codes. Two values of 100 labelled
  Gy and cGy through equivalent codes could give 60 of 60 passes.
  Recompute on a common physical scale. Check fractions versus percentages
  before adding relative doses. Reopen downloaded sums and verify retained
  diagnoses and procedures against the source dictionaries. Rebuild any
  sum that assigned an imported dictionary to an unrelated local code.
- **Masked gamma results.** Recover masks before recounting nested lists
  or tuples from development builds. One hidden pass and one visible
  failure could give 50% instead of 0%. With no analysed points the
  percentage is undefined.
- **Decimal precision.** If the application reduced Python's decimal
  precision, recheck extended angles, device positions, and treatment
  entrance coordinates. Recalculate dose grids and gamma comparisons
  read with pydicom decimal mode. A 3% comparison of 1.0451 Gy against
  1.0800 Gy could pass after rounding. The corrected comparison fails.
- **Electron inserts.** Repeat every insert width, equivalent length, and
  predicted factor from `pymedphys.electronfactors.parameterise_insert`
  or the experimental Electrons app, starting from the original outline.
  The random search for the largest circle inside the insert could stop
  early and return a width that was too small, without a warning. In
  20 runs, an L-shaped insert with a true width of 2.34 cm gave
  2.00 to 2.34 cm. A rectangle 20 cm long, tapering from 4.0 to 3.5 cm,
  gave 3.83 to 3.95 cm instead of 3.95 cm. Openings that are close to a
  circle can be affected too: an egg-shaped opening 6.85 cm by 6 cm gave
  5.74 to 5.97 cm instead of 5.97 cm. The exact circles, ellipses, and
  plain rectangles that were tested gave the right width. In the
  Electrons app's demo plan the width rises from 2.85 to 3.10 cm, the
  length falls from 9.18 to 8.45 cm, and the predicted factor falls from
  1.0618 to 1.0571.
  [PR #2527](https://github.com/pymedphys/pymedphys/pull/2527),
  [PR #2914](https://github.com/pymedphys/pymedphys/pull/2914),
  [issue #2346](https://github.com/pymedphys/pymedphys/issues/2346)
- **Delivery and apertures.** Re-read plans with setup or zero-MU
  beams. Recheck records that crossed 0° or ±180°, moved during a hold, or
  changed device direction. For a collimator moving from 179° to 180°,
  a saved plan could say CW instead of CC. Check the direction of each
  device, the beam energy, the positions, and the MU at every control
  point after readback. In one development revision a plan with 40 MU
  at 6 MV and 60 MU at 15 MV assigned all 100 MU to 6 MV. A total alone
  cannot detect this error. Inspect intermediate rotations even during
  holds. Verify the treatment entrance independently of setup beams.
  Repeat earlier depth doses and profiles if the geometry was incomplete
  or tilted. The vertical sampler now rejects tilt and conflicting
  descriptions of the entrance.
- **iCOM archives.** Repeat MetersetMap comparisons and experimental
  iCOM analyses that used an XZ file with padding between streams.
  In 0.41.0 the reader could stop at the padding and silently omit
  the rest of the recording. For example, it could report 10 of 15 MU.
  The PyMedPhys listener writes a single stream, so check files that were
  joined from separately compressed parts. Look for padding before the
  last stream in `xz -lv`.
  Check the total and each part of the fraction against the original
  delivery record. [PR #2778](https://github.com/pymedphys/pymedphys/pull/2778)
- **Cut-off TRF logfiles.** Check the monitor units of earlier results
  from TRF files: comparisons in the MetersetMap app, `pymedphys.trf.read`,
  `Delivery.from_trf`, and `pymedphys trf to-csv`. If a file ended partway
  through a row, as an interrupted copy can, 0.41.0 could read the part that
  was there, without a message. One public recording of 426.6 MU, cut short,
  gave 191.5 MU. All four now refuse such a file, and one cut within its
  header. `to-csv` names it, converts the other files, and exits with status 1,
  as it now does if a name or pattern matches no file.
  None of them can recognise a file that is cut exactly between rows, so
  compare each part with the original delivery record.
  [PR #2900](https://github.com/pymedphys/pymedphys/pull/2900),
  [PR #2911](https://github.com/pymedphys/pymedphys/pull/2911)
- **MetersetMap selections.** In 0.41.0 the iCOM and indexed TRF
  selectors could lose part of a selection, or swap a recording for
  another from the same second, without a message. This could happen if
  a file was moved, deleted, or replaced before the calculation. The
  comparison then used different monitor units. Check the files listed at
  the foot of earlier reports, and load them again to check the total.
  MetersetMap now keeps each patient's selection. If a selected file has
  gone, or a selected Mosaiq field is no longer listed, it clears the
  selection and asks you to choose again. It does the same for a Monaco
  plan, or a DICOM plan in the Monaco export folder, where 0.41.0 selected
  another one instead. It also warns when the
  reference and the evaluation have different patient IDs.
  [PR #2899](https://github.com/pymedphys/pymedphys/pull/2899),
  [PR #2911](https://github.com/pymedphys/pymedphys/pull/2911)
- **TRF couch angles.** Decode the original logfiles again if you used
  isocentric table angles from `pymedphys.trf.read` or `pymedphys trf to-csv`
  in v0.40.0 or v0.41.0. A recorded 359° could appear as 358°. Regenerate
  affected table CSV files too.
  [PR #2830](https://github.com/pymedphys/pymedphys/pull/2830)
- **Updated delivery records.** Repeat MetersetMap comparisons if
  someone replaced a file at the same path or corrected a Mosaiq
  field after it was first loaded. In 0.41.0 cached data could still
  describe the earlier delivery. For example, a TRF step dose could
  stay at 1.5 MU after a change to 2 MU. Check the selected revision
  and monitor units against the source.
  [PR #2789](https://github.com/pymedphys/pymedphys/pull/2789),
  [PR #2794](https://github.com/pymedphys/pymedphys/pull/2794)
- **Very small meterset scales.** Check the original Final Cumulative
  Meterset Weight (300A,010E). Below about 2.2 × 10⁻³⁰⁸, rounding could
  turn 70 MU into 50 MU at an intermediate control point and 65 MU
  into 75 MU at a map cell in a synthetic 100 MU beam. Obtain a fresh
  export on a normal scale and repeat delivery and complexity calculations.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **Incomplete device positions.** Check original plans if a moving
  device was absent at any control point or a STATIC beam changed
  aperture during exposure. The delivery and experimental complexity
  readers now reject these inputs. Repeat calculations from complete
  plans. Fixed devices may still be omitted after their initial position.
  Compare the declared control point count, indices, and weights with
  the planning system. A missing middle point could change 10 MU to zero
  at a cell and leave a STATIC export. Recover the original sequence
  before repeating delivery, complexity, map, and export calculations.
  Recheck profiles and depth doses too. Missing points could hide
  disagreement about the surface position.
- **Experimental plan complexity.** Repeat calculations with sparse or
  reordered positions and non-unit final weights. Two equal segments
  could give 40 cm² instead of 60 cm². Recheck the final interval,
  hidden leaves, off-axis apertures, and jaw edges when interpreting
  earlier modulation scores or irregularity. An unknown beam type could
  reuse the preceding score. Check beam types and control point order
  against the original plan. The supported geometry requires Millennium
  120 leaf boundaries.
- **Plan and field selection.** Verify the records used in earlier
  MetersetMap comparisons, electron insert calculations, and Monaco
  exports if IDs or plan names contained brackets or wildcards. A
  pattern could select another record. Recheck comparisons made after
  a DICOM plan was replaced at the same path or a Mosaiq field list
  changed. An earlier revision could still appear. The difference in
  results depends on the deliveries. Repeat uncertain cases with the
  intended inputs.
  [PR #2787](https://github.com/pymedphys/pymedphys/pull/2787),
  [PR #2771](https://github.com/pymedphys/pymedphys/pull/2771),
  [PR #2792](https://github.com/pymedphys/pymedphys/pull/2792),
  [PR #2793](https://github.com/pymedphys/pymedphys/pull/2793)
- **MetersetMaps.** Recompute integer sweeps, crossed apertures, and
  unequal-width leaf banks. A 200 mm sweep over 100 MU could give
  100 MU at the centre instead of 50 MU. Its corrected integral is
  20,000 MU mm². Two crossed devices could transmit 0.16 MU where both
  were closed. An unequal-width strip could lose 7.5 MU. Repeat cached
  app reports too. Different apertures with direct sums of 400 and 300
  could both display 400. Reconcile reports naming only the first
  recording with the original selection. Repeat uncertain comparisons.
  New iCOM and TRF labels include a count and a short fingerprint of all
  recordings in selection order.
- **MetersetMap report names.** Check the patient ID and reference
  plan before filing earlier PNG or PDF reports for names with
  multiple representations. A label could mix two forms, for example
  `YAMADA, Tarou=山田`. Regenerate reports with misleading labels.
  The label does not affect the MetersetMap or gamma calculation.
  [PR #2829](https://github.com/pymedphys/pymedphys/pull/2829)
- **iCOM.** Check for missing deliveries, unexpected folder names, and
  shortened Patient IDs. Verify suspect records against the original ID.
  A 10-byte ID could prevent archiving, and an unsupported character could
  shorten `1234+56` to `1234`. Copy complete raw captures from `live` promptly,
  including the messages that delimit the delivery. Only the latest 256
  messages per linac are kept. See "iCOM fields 10 bytes long" below.
  [PR #2826](https://github.com/pymedphys/pymedphys/pull/2826)
- **iView and iCOM alignments.** If you aligned images from an export
  without `FRAME.DBF`, check that each frame belongs to its series. Frames
  could be listed under two series, given to the wrong one, or dropped if
  two selected series shared a DICOM UID or a `_Frame.xml` was copied
  between series. Two series with one UID and one frame each, for example,
  gave four rows. This also affects tables from the experimental
  `xml_frame_based_database`. Repeat the alignment from an export where each
  series has its own UID and frame document.
  [PR #2782](https://github.com/pymedphys/pymedphys/pull/2782),
  [PR #2897](https://github.com/pymedphys/pymedphys/pull/2897)
- **Pinnacle.** Re-export CT, RT Dose, and RT Structure Set together.
  Check the prescription point, the first and last planes, and referenced
  CT instances against original images. Recheck unequal spacing,
  feet-first cases, and even square raw CT images. A feet-first marker
  2 cm from the origin could reference a slice 40 mm away. Recover
  every raw reconstruction from the original DICOM. Earlier exports
  could be 24 HU too low at every voxel. Other series also had different
  stored values, so a single offset cannot repair them. Check source byte
  order and instance identifiers. Replace
  previous exports with reused UIDs under local procedures. Do not infer
  missing geometry from the old export. Check every beam contribution
  against the original trial. A PLAN dose could omit a beam with an
  empty or zero-filled grid. In a two-beam example this reduced the
  peak from 32.10 to 22.16 Gy. Recover all grids and repeat the export
  in a clean directory. New dose files include the required Part 10
  file meta information group length and version.
- **Pinnacle structures.** Check earlier exports for missing or garbled
  accents and `?` in ROI names. Verify the image header and try saved
  filters on a test export. A changed name can omit a wanted structure
  or include one you meant to skip. Check for names that now coincide
  and regenerate affected linked files together.
  [PR #2796](https://github.com/pymedphys/pymedphys/pull/2796)
- **Pinnacle plan selection.** Check which plan each earlier export holds
  if the `Patient` file has an unquoted plan identifier with leading zeros,
  two plans with one identifier or name, two trials in a plan with one name,
  or a linked `Plan_<id>` folder. Check too if you gave an empty plan or
  trial name, or if a name contains ` = `, a brace, or a backslash. Without
  a message, PyMedPhys could read another plan's folder, export the last of
  several plans or the first of several trials with the requested name, or
  take an empty trial name to mean the first one. If no plan matched an
  empty plan name, it took the first and only logged a warning. It could
  also change such a name, so that the command refused the right one and
  accepted another spelling. Names are now read as written, whatever the
  spacing around the equals sign. Otherwise,
  plans numbered 0, 1, 2, and so on aren't affected.
  [PR #2804](https://github.com/pymedphys/pymedphys/pull/2804),
  [PR #2895](https://github.com/pymedphys/pymedphys/pull/2895)
- **Pinnacle RT Plans.** Compare every earlier export with the native
  plan before reuse. The last aperture could replace the entire arc.
  Static exports could place leaves on the wrong bank, encode the wrong
  jaw signs, or assign incorrect MU. A missing machine calibration could
  even produce negative MU. Treat affected calculations as invalid.
  Recover native DICOM for dynamic beams and unsupported machines.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **TomoTherapy BIN sinograms.** Repeat analyses of files that
  `read_bin_file` accepted in 0.41.0, including modulation factors
  and histograms. For complete files with an even projection count
  it combined adjacent leaves and returned half the rows, for example
  400 instead of 800. Retry complete odd-count files, which raised
  `ValueError`. RayStation CSV files are unaffected.
  [PR #2836](https://github.com/pymedphys/pymedphys/pull/2836)
- **Measured fields.** Re-read native PROFILER 2 and MapCHECK exports
  before gamma comparison. In `read_prs`, X positions were 5.2 cm too low
  and Y positions 5.2 cm too high. The last 26 Y detectors were missing.
  Check field centres, symmetry, field sizes, and penumbrae. The corrected
  positions leave the central dose unchanged. In the example MapCHECK Dose Interpolated
  table, 1,802 values were at the wrong position. Against the original
  table, global 3%/3 mm with a 10% cutoff passed 216 of 661 points
  instead of all 661. Convert detector coordinates from cm to mm.
- **Experimental beam profiles.** Recalculate `Profile.get_flatness`,
  `get_symmetry`, and the profile slices for off-axis fields. In a
  symmetric test field spanning 0 to 10 cm, flatness changed from
  51.26% to 1.80% and symmetry from 51.23% to zero. Repeat symmetry
  for centred fields with unpaired samples or integer doses too.
  For nine central unsigned byte values from 96 to 104 in steps of
  one, the reported difference fell from 254% to 8% of the mean.
  [PR #2838](https://github.com/pymedphys/pymedphys/pull/2838)
- **Scaled or shifted beam profiles.** If you scaled an experimental
  `Profile` with `*`, repeat later results from `interp`, `get_y`,
  `get_x`, `slice_segment`, `slice_penumbra`, `slice_shoulders`,
  `slice_tails`, `resample_x`, `resample_y`, `make_normal_y`, and
  `make_symmetric`. In 0.41.0 these still read the unscaled doses. For
  example, doubling a profile and then normalising it to 1 gave 2.
  Repeat the same results, and any `align_to` that used the profile as
  its target, if you kept using a profile after subtracting a shift from
  it or calling `make_centered` on it. Its positions moved but its
  interpolated doses did not. Its edges and central region were also
  reported at the shifted positions. The profile that those two returned
  was correct. Scaling and shifting now return a new profile and leave
  the original unchanged.
  [PR #2905](https://github.com/pymedphys/pymedphys/pull/2905)
- **Beam profiles with integer positions.** Repeat results from an
  experimental `Profile` given positions in a small or unsigned integer
  type, such as `int8` or `uint8`, either when it was created or by
  setting `x` later. In 0.41.0 sums and differences of positions could
  wrap. For example, shifting `uint8` positions 0, 1, and 2 by −1 gave
  255, 0, and 1. Both ways now store integer positions as floating
  point.
  [PR #2905](https://github.com/pymedphys/pymedphys/pull/2905),
  [PR #2911](https://github.com/pymedphys/pymedphys/pull/2911)
- **Grid queries.** Subtract a common integer origin before building a
  grid or querying it when positions exceed the exact range of float64.
  `sel`, `sample`, and `interp` reject integer or extended-precision queries
  that would round, such as `2**53 + 1` rounding onto the endpoint `2**53`. Grid construction
  still stores coordinates as float64. Check signed interpolations near
  zero and values close to the float64 limits. The grid methods now
  recompute sums at risk of cancellation or overflow from the endpoints
  along each dimension. For integer fields that would lose precision on
  conversion, interpolation keeps exact intermediate values at extra
  computational cost. Signed cancellation can still give 0.25 instead
  of 0.5 at the centre of `[[2**53, 1], [-2**53, 1]]`. Check small
  residuals with higher precision.
- **Summed dose, overlays, and structures.** Recompute earlier sums
  from the source plans. Verify units, source references, instance
  identity, scaling, and medium. A source Real World Value Mapping
  could report 306.78 Gy for a summed voxel close to 0.001 Gy. Sums
  now omit that mapping and the source study and series hierarchy.
  Check direct plan and dose references and read the new counts with
  Dose Grid Scaling. Re-export padded dose grids from the
  original system without padding. In a 1 Gy versus 2 Gy comparison,
  one common padding value of 65,535 at 0.01 Gy per count raised
  normalisation to 655.35 Gy. Only that point was analysed, giving
  100% passed when every physical point failed. Deleting padding
  attributes leaves those counts in the dose. Check the viewer against an independent
  reader. Big Endian 32-bit OW could be interpreted as 1 instead of
  65,536. Regenerate masks on corrected coordinates and recompute DVHs.
  For 99 zero-dose voxels and one at 10 Gy, 1% receive at least 0.05 Gy.
  A histogram based on bin centres could report 100%. A contour reversal
  could select two centres instead of six. The closed rectangle now includes
  all nine centres on or inside its edges. Recheck registered overlays
  and the frame of each structure, even when coordinates coincide.
- **DICOM originals.** If you used trailing `-d` for debug output when
  anonymising or pseudonymising files, check that the originals still
  exist. Earlier versions treated that flag as permission to delete them.
  Recover missing originals from a verified backup.
  Directory names containing brackets or wildcards could select other
  files. Check earlier output, sources, and backups. The writer now takes
  the directory literally, still skips dot-prefixed entries, and still
  follows directory links. Check the tree before enabling deletion.
  [PR #2648](https://github.com/pymedphys/pymedphys/pull/2648),
  [PR #2770](https://github.com/pymedphys/pymedphys/pull/2770)
- **DICOM listener.** Compare repeated RT Dose transfers to the same
  destination with the original files. In 0.41.0 with pydicom 2.4.4,
  a change of byte order could silently replace the first dose. For an
  unsigned 16-bit pixel at 0.01 Gy per count, the bytes `01 00` mean
  0.01 Gy in little endian and 2.56 Gy in big endian. Recover any
  missing dose from the original. For new conflicts, check `orphan`.
  [PR #2744](https://github.com/pymedphys/pymedphys/pull/2744)
- **Patient files.** Restrict access to old Streamlit hosts. Check each
  installed Streamlit package for `static/downloads/RD.Summed.dcm`,
  cached URLs, backups, and copies. Review previous errors and logs for
  patient filenames. Follow local incident and retention procedures.
  The upgrade leaves historical copies in place. The experimental app
  now prepares a DICOM download in memory and omits filenames in errors.
  Save it only to an approved location. See the
  [recovery checklist](https://docs.pymedphys.com/en/latest/users/ref/lib/rechecking.html).

- **RT Plans.** `Delivery.to_dicom` could write 100 times too few MU for
  percentage weights and interchange jaws and leaves if MLCX came first.
  Re-export affected plans and recalculate derived doses. [PR #2616](https://github.com/pymedphys/pymedphys/pull/2616)
- **RT Dose.** Recheck `zyx_and_dose_from_dataset` and calculations based
  on its coordinates for non-HFS orientations and absolute slice offsets.
  Adding the origin twice displaced every slice by the origin's z coordinate.
  For decubitus data, rows and columns could be interchanged on a square
  grid. Recalculate affected structure masks and DVHs. [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- **Gamma.** Repeat `pymedphys.gamma` for single-slice evaluation grids
  (3.0 could be 0.3), capped searches missing the evaluation grid (failures
  omitted from the denominator), and lists of distance criteria (99.2% fell
  to 90.4% in one 0.2%/4 mm comparison). Recheck lists with
  `skip_once_passed=True` and decisions near gamma 1. Even the default
  search step can sample different positions, changing 1.55 to 0.239 in
  one example. [PR #2126](https://github.com/pymedphys/pymedphys/pull/2126), [PR #2119](https://github.com/pymedphys/pymedphys/pull/2119), [PR #2657](https://github.com/pymedphys/pymedphys/pull/2657), [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661), [PR #2865](https://github.com/pymedphys/pymedphys/pull/2865)
- **Interpolation.** Recheck `pymedphys.interpolate.interp`, the three
  `interp_linear_*` functions, and default gamma for uneven or nearly
  uniform spacing, float32 coordinates, integer coordinates beyond `2**53`,
  non-finite neighbours, or extreme scales. Uneven spacing gave 110 in
  place of 90 in one example and had no general error bound. With float16,
  float32, or extended-precision reference doses, recheck the cutoff and
  pass decisions. Gamma changed by up to 0.0049 for float16 in the tests
  below. Recheck low-precision dose percentages too. [PR #2848](https://github.com/pymedphys/pymedphys/pull/2848), [PR #2850](https://github.com/pymedphys/pymedphys/pull/2850)
- **MetersetMaps.** Recalculate `metersetmap.calculate` and
  `Delivery.metersetmap` maps made with mixed leaf widths or gantry-angle
  groups. Also recalculate integrated maps made without an angle selection
  if readings fell outside ±500° and assertions were disabled (for example,
  `python -O`). A field at 540° could be silently lost, leaving 40 MU of
  80 MU at the centre. [PR #2765](https://github.com/pymedphys/pymedphys/pull/2765)
  One row could lose the entire 10 MU of a 10 MU field. A split
  could omit all the MU delivered across the angle boundary. [PR #2864](https://github.com/pymedphys/pymedphys/pull/2864)
- **Configuration files.** Open the original `~/.pymedphys/config.toml`
  and each redirect target in its original encoding. Check the site names
  and paths, then save each file as UTF-8. Legacy text can change even
  when the file opens. See the [conversion instructions](https://docs.pymedphys.com/en/latest/users/ref/cli/index.html#configuration-file-encoding).
  [PR #2827](https://github.com/pymedphys/pymedphys/pull/2827)
- **Mosaiq.** Recheck session counts and offsets, including treatments
  exactly three hours apart. Two same-day treatments at 08:00 and 11:00
  now form one session at the default interval, previously two. [PR #2430](https://github.com/pymedphys/pymedphys/pull/2430)
- **Mosaiq mean offsets.** Recalculate site means if any session had a
  recorded offset of (0, 0, 0). The private `mean_session_offset_for_site`
  helper averaged (2, 0, 0) and (0, 0, 0) as (2, 0, 0). It now gives
  (1, 0, 0). Use `session_offsets_for_site` to check the individual offsets.
  [PR #2823](https://github.com/pymedphys/pymedphys/pull/2823)

**Update every gamma call.** Supply two named grids and read the
`GammaGrid` through `result.values`, `result.coords`, and `result.counts`.
The [migration examples](https://docs.pymedphys.com/en/latest/users/ref/lib/gamma.html#moving-from-versions-before-0-42-0)
show how to replace the separate coordinates and dose arguments. [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661), [PR #2865](https://github.com/pymedphys/pymedphys/pull/2865) The migration errors explain each removed option and name invalid samples through `reference.values` or `evaluation.values`. [PR #2871](https://github.com/pymedphys/pymedphys/pull/2871)

**Check the environment.** The minimum versions are Python 3.12, NumPy 2.0, pandas 2.2.2, and pydicom 3.0.2 for installations using these dependencies. [PR #2098](https://github.com/pymedphys/pymedphys/pull/2098), [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408), [PR #2067](https://github.com/pymedphys/pymedphys/pull/2067), [PR #2195](https://github.com/pymedphys/pymedphys/pull/2195)

### RT Plans written by `Delivery.to_dicom`

`pymedphys.Delivery.to_dicom` wrote wrong monitor units, without an error, when a template beam's Final Cumulative Meterset Weight (300A,010E) was not 1. It wrote Cumulative Meterset Weights ending at 1 but kept the template's final weight, so every control point's meterset was divided by that final weight: 100 times too small for a template that gives the weights as percentages. When a template's control points listed the MLCX before the ASYMY jaws, it swapped the jaw and leaf positions. The weights now keep the template beam's scale, each to within a millionth of its Final Cumulative Meterset Weight, whatever that weight is, and the last equals it as a decimal number. Positions go to the item of their device type. **Re-export plans written from such templates, and recalculate any dose computed from them**, for example plans made from TRF logfiles. Check weights and positions against the recording after re-export, even for a final weight of 1. Written control points after the first no longer copy the Cumulative Dose Reference Coefficients of the template's last control point, which gave each of them the beam's full dose to the reference. They keep the template's Referenced Dose Reference Sequence with those coefficients left empty, because the coefficients come from the dose calculated for the template. Templates whose later control points list only the devices that move, or none, as PS3.3 specifies, now work instead of raising `IndexError` or `AttributeError`. A template beam without a Final Cumulative Meterset Weight is given one of 1. A template beam that does not define exactly one ASYMY and one MLCX device and no other limiting device raises `ValueError`, and so does one whose Final Cumulative Meterset Weight is not a positive, finite number or is below `sys.float_info.min` (about 2.2e-308), where a float no longer has full precision. `pymedphys.Delivery.from_dicom` now divides each Cumulative Meterset Weight by the Final Cumulative Meterset Weight before multiplying by the Beam Meterset, so a plan whose Beam Meterset times a weight would pass the largest float, such as one with a final weight of 1E308, no longer reads back as non-finite monitor units; for a final weight of 1 its monitor units are unchanged. [PR #2616](https://github.com/pymedphys/pymedphys/pull/2616)

Use a verified MU template. An explicit non-MU Primary Dosimeter Unit on
a participating beam now raises an error. Assigning 60 MU to a MINUTE
template could otherwise write 60 minutes. A missing or empty unit is
assumed to mean MU for compatibility. Recheck any such assumption.
The writer derives STATIC or DYNAMIC from motion during irradiation
and rejects unsupported motion of the patient support, isocentre,
gantry pitch, or wedge. Check the last control point as well. Its
rotation settings can be copied to intermediate points. Use a template
with constant nominal energy and dose rate within each beam. The recorded
delivery cannot reconstruct changes in those settings. A stationary gap between exposures and movement
during a beam hold do not count as irradiation. Device positions must
be finite. Decimal strings fit the 16-byte DICOM limit, including when
the source is single precision.

The first control point gives all device positions. Subsequent points
give only the devices that move anywhere in that beam. Supply a verified
continuous trajectory for ambiguous steps such as 359.9° to 0.1°, even
during a hold. A changed gantry path invalidates the template surface
and external contour intersections and distances. Re-establish these
before repeating depth doses or profiles. The exporter refuses to rebuild
beams with a Beam Delivery Duration Limit or planned verification images.
Have the planning team reassess the protective limit and any acquisition
instructions. A 20 MU exposure can outlast a revised 5 MU beam.

### Flatness and symmetry of experimental profiles

In 0.41.0, `Profile` in `pymedphys._experimental.paulking.profile`
selected 0 to 8 cm for a field with edges at 0 and 10 cm. The central
80% runs from 1 to 9 cm. Including the steep edge could make a
symmetric field appear asymmetric. **Recalculate flatness, symmetry,
and the umbra, penumbra, shoulder, and tail slices for off-axis fields.**

**Recalculate symmetry for centred fields too** if samples lack mirror
partners or doses use integers. Symmetry now compares each selected
dose with the dose at the same distance across the field centre, using
linear interpolation between samples. Previously, subtracting unsigned
doses could turn a small difference into a large one. Check the selected
positions. Rounding at the limits can still change the largest difference
and the mean.
[PR #2838](https://github.com/pymedphys/pymedphys/pull/2838)

**A symmetric field can still appear asymmetric.** Each detected edge is
a sample position, so the field centre can be wrong. In tests with evenly
spaced samples, no noise, and both edges well inside the scan, the error
was at most half the sample spacing. An edge near the end of the scan,
uneven spacing, several samples that share the steepest gradient, or
other steep gradients can make it larger. In synthetic
symmetric flat fields with a penumbra of about 5 mm (20% to 80%), the
worst false symmetry value for a 5 cm field was 3.3% at 1 mm spacing and
8.6% at 2.5 mm. For a 10 cm field it was below 0.2% at both spacings.
0.41.0 gave the same values for these fields. The error is largest in
small fields, where the central 80% reaches into the penumbra. Use
finely and evenly spaced samples, and do not compare small-field results
with a tolerance of a few per cent.
[PR #2905](https://github.com/pymedphys/pymedphys/pull/2905)

### TRF isocentric table angles

`pymedphys.trf.read` and `pymedphys trf to-csv` again return
`Table Isocentric/Scaled Actual (deg)` as recorded in the logfile.
Since v0.40.0 they returned a value one degree smaller in magnitude for
118 of the 360 whole-degree angles from 0° to 359°. For example, 3° became
2°, 12° became 11°, and 359° became 358°. A negative angle of -3° became
-2°. Multiples of 10°, such as 0°, 90°, and 270°, were unaffected.
This correction affects only the couch angle column.
`pymedphys.Delivery.from_trf` does not use this column, so correcting it
leaves deliveries and their MetersetMaps unchanged.
[PR #2830](https://github.com/pymedphys/pymedphys/pull/2830)

### Corrected DICOM RT Dose coordinates

Corrected patient coordinates and dose ordering for non-HFS orientations and
absolute slice offsets. **Review earlier calculations that used affected
coordinates and recalculate where necessary.** Standard HFS grids with increasing
relative slice offsets retain their geometry. Returned dose arrays may be
reordered; always use their matching returned axes.

For decubitus (HFDL, HFDR, FFDL, FFDR) grids, the private structure-mask
helpers in `pymedphys._dicom.dose` and `DicomDose.coords` swapped rows and
columns. On square grids they returned transposed masks, doses, DVHs and
coordinates without an error. **Recalculate any such results**; see the bug
fix below.

The [illustrated guide](https://docs.pymedphys.com/en/latest/contrib/info/dicom-coordinates-illustrated.html)
explains affected cases, retrospective checks and plotting. The
[validation record](https://docs.pymedphys.com/en/latest/contrib/info/dicom-coordinate-validation.html)
documents the independent evidence and remaining limitations.
[PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)

### `pymedphys.gamma` takes two grids and returns a `GammaGrid`

`pymedphys.gamma(reference, evaluation, ...)` compares two named
`Grid` inputs and returns a `GammaGrid` on the reference grid. Read the array
from `result.values` and named coordinates from `result.coords`.
The result retains its criteria and search settings in `result.settings`
and package versions in `result.provenance`. The whole-run eligible count
is `result.settings.eligible`. Read `result.counts` once
for the counts and percentage of the current selection. Gamma includes
the physical positions fixed by `isel`. When both inputs are DICOM dose
grids, it rejects missing or incompatible dose units and types. Check
that both doses use the same physical frame and relative scale.

A pass means gamma ≤ 1, with no numerical allowance. Both interpolators
preserve constant cells. With a reference of 100, normalisation of 100,
and 3%, a constant evaluation dose of 103 gives gamma exactly one.
An uneven-grid development example passed 938/1,600 at 103 and
638/1,600 one representable value above it. The corrected counts are
1,600 and zero. Cutoffs include equality. A 7% cutoff relative to 100
includes 7, excluding the representable value just below. Very small
search steps that cannot advance or exceed the shell memory budget
raise an error. Check units, step size, and budget before repeating.

For a random subset, the settings record an integer seed when supplied.
With a generator or NumPy's global state, they record only the source.
Gamma samples eligible points in a common physical order. Reversing or
transposing a grid preserves the sample for the same seed, subset size,
eligible points, dimension names, and NumPy version. Both
`np.asarray(result)` and `np.array(result)` raise `TypeError`. Use
`result.values` for NumPy operations. [PR #2859](https://github.com/pymedphys/pymedphys/pull/2859), [PR #2865](https://github.com/pymedphys/pymedphys/pull/2865)

Replaying a 0.41 seed can change the physical sample. For example, use
an all-100 field with dimensions `("x", "y")`, coordinates `[0, 1]`
and `[0, 1, 2]`, `np.random.seed(42)`, and `random_subset=2`.
With the same global seed the old call selected (0, 0) and (0, 1).
The new call selects (0, 0) and (1, 0). Save the sampled positions when
auditing earlier comparisons. For new work supply an integer
`random_state` and record the NumPy version.

**Every gamma call needs changing when upgrading from v0.41.0.**

- Construct a `Grid` with each array and its coordinate vectors in that
  array's dimension order. For DICOM dose or MetersetMap, use the grid
  producers. Establish a common physical frame and use matching dose units.
- Read `counts = result.counts`. Report `counts.percent_passed` with
  `counts.passed` and `counts.analysed` when `counts.analysed` is positive.
  Use `result.values.copy()` for an editable array.
- Sort any unordered coordinates with their values before constructing the
  grid, and resolve repeated coordinates explicitly. `Grid` refuses masked
  arrays. Fill excluded reference doses with NaN and set
  `exclude_nan_reference=True`. Crop the evaluation grid to valid dose data.
- A list for either criterion returns a tuple of results in place of a dict keyed by `(dose, distance)`: one result for each combination, in the order given, with the dose criteria varying slowest. Each result names its own criteria in `result.settings`. A list always returns a tuple, including a list of one value; in v0.41.0 the return depended on how many distinct combinations the lists produced. All pairs share one random sample. Use the same integer seed to repeat it in separate calls.
- Pass the options after the two criteria by keyword, under their new names. The old names are not accepted.

| v0.41.0 | Now |
| --- | --- |
| `dose_percent_threshold` | `dose_criterion_percent` |
| `distance_mm_threshold` | `distance_criterion_mm` |
| `lower_percent_dose_cutoff` | `lower_dose_cutoff_percent` |
| `local_gamma=False` or `True` | `normalisation="global"` or `"local"` |
| `global_normalisation` | `normalisation_dose` |
| `interp_fraction=10` | `search_step_fraction=0.1`: one divided by the old value |
| `interp_algo` | `interpolator` |
| `max_gamma` | `gamma_cap` |
| `ram_available` | `memory_budget_bytes` |
| `quiet` | Removed. It had no effect; configure `logging` to see progress messages. |

```python
# v0.41.0
gamma = pymedphys.gamma(
    axes_reference, dose_reference, axes_evaluation, dose_evaluation, 3, 2,
    lower_percent_dose_cutoff=10, local_gamma=True, max_gamma=2,
)
valid = gamma[~np.isnan(gamma)]
print(f"{100 * np.count_nonzero(valid <= 1) / valid.size:.1f}%")

# Now, for arrays indexed [z, y, x]
dims = ("z", "y", "x")
reference = pymedphys.Grid(dose_reference, dict(zip(dims, axes_reference, strict=True)))
evaluation = pymedphys.Grid(dose_evaluation, dict(zip(dims, axes_evaluation, strict=True)))
result = pymedphys.gamma(
    reference, evaluation, 3, 2,
    lower_dose_cutoff_percent=10, normalisation="local", gamma_cap=2,
)
gamma = result.values
coords = result.coords
counts = result.counts
if counts.analysed:
    print(f"{counts.percent_passed:.1f}% ({counts.passed} of {counts.analysed} analysed points)")
print(f"{result.settings.eligible} eligible points before sampling")
```

Calls that ran in v0.41.0 also change in these ways:

- Criteria must be finite and greater than zero, and a list of criteria must not be empty or repeat a value. `random_subset` must be a whole number that is not negative; `-1` used to analyse all but one eligible point. `random_state` must be a whole-number seed or a `numpy.random.Generator`. `search_step_fraction` must be greater than 0 and at most 1. Each raises `ValueError` or `TypeError` before the search starts.
- With unevenly spaced evaluation axes, a call that leaves `interpolator` out uses the SciPy interpolator and records it in `result.settings.interpolator`. `interpolator="pymedphys"` with such axes raises `ValueError`.
- A calculation that analyses no reference point warns, because the lower dose cutoff, the normalisation dose, or `random_subset` usually needs changing. Its passing and analysed counts are zero, and `result.counts.percent_passed` raises `ValueError`. There can still be eligible points, for example with `random_subset=0`.
- Gamma's log messages say "criterion" where they said "threshold", and "normalisation dose" where they said "global normalisation".

The search step is now the distance criterion multiplied by `search_step_fraction`, where v0.41.0 divided it by `interp_fraction`. The two can round differently: `3 * 0.1` is `0.30000000000000004`, not `0.3`. The number of points on a search shell depends on the step, so rounding can also change how many points a shell samples and where. **Gamma values and pass counts can therefore change beyond their last digits, including with the default step.** In a constructed 2D example at 1%/3 mm with the default step, one point's gamma fell from 1.55 to 0.239, so it passed instead of failing; its exact minimum is 0.2387. In 809 test calculations on 1D, 2D, and 3D grids, the largest change was about 3e-13 and no pass count changed; these results describe only that set of calculations. To check a result, compare the percentage passed at several smaller values of `search_step_fraction`, and look at points with gamma near 1: the points sampled change with the step, so the same percentage passed at two steps does not show that it is right. **Recheck results near the pass threshold when the previous search used a different dimension order.** Both grids are now searched in ascending z, y, x order where those names are present, followed by the other names alphabetically. In the layout example in the contributor guide, the former x, y search reported 0.999612, while the fixed y, x search gives 1.000764. SciPy now takes the same interpolation path for writable and read-only arrays. Rounding differences can change pass counts at gamma equal to 1. A seeded subset also draws points in the new working order. The [gamma reference](https://docs.pymedphys.com/en/latest/users/ref/lib/gamma.html) describes the result classes, what is stable from this release, and how to choose the search step. It also gives a bound on how far the search can overestimate gamma where the minimum lies well inside the evaluation grid, and shows that nearer the grid's edge a passing point can be reported as failing. [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661), [PR #2849](https://github.com/pymedphys/pymedphys/pull/2849), [Issue #2129](https://github.com/pymedphys/pymedphys/issues/2129) · [PR #2865](https://github.com/pymedphys/pymedphys/pull/2865)

### Gamma with single-slice evaluation doses

`pymedphys.gamma` gave wrong, origin-dependent results when an evaluation axis had a single value: a single-slice evaluation dose such as a single-frame RT Dose read by `pymedphys.dicom.zyx_and_dose_from_dataset` (shape `(1, rows, columns)`), or any evaluation grid that is a plane, line or point. The search met such a zero-thickness grid only where rounding happened to land on it. For the same comparison, gamma could be 3.0 with the plane at z = 0 mm and 0.3 at z = 300 mm, where 0.3 is correct. **Recalculate gamma and pass rates for single-slice evaluation doses** computed with `interp_algo="scipy"`; the default interpolator rejected these grids. Gamma now searches within the plane, line or point and adds each reference point's perpendicular distance from it, so separated-plane and volume-to-plane comparisons also give correct values. Results for evaluation grids without single-value axes are unchanged. [PR #2126](https://github.com/pymedphys/pymedphys/pull/2126)

### Gamma no longer drops points it cannot reach

`pymedphys.gamma` returned NaN, which pass rates exclude, for analysed reference points whose search never sampled the evaluation grid. This happened for points more than `max_gamma` times the distance threshold from the evaluation grid, for evaluation grids narrower than one search step (the distance threshold divided by `interp_fraction`), and for points beside a singleton evaluation plane. So setting `max_gamma` could raise a pass rate. Each analysed reference point is now also compared with the nearest point of the evaluation grid's extent, so it always gets a value, and the cap, now named `gamma_cap`, only caps values that already fail. NaN marks a reference point excluded from analysis, including a NaN reference dose excluded with `exclude_nan_reference=True`.

**Recheck capped comparisons where the reference grid extends beyond the evaluation grid**, for example a planning-system plane compared with a smaller measured array. Previously omitted failing points now count towards the denominator. A new warning gives the number of analysed reference points more than one search step outside the evaluation grid; crop the reference grid to the region the evaluation grid covers to analyse that region alone. Results for points inside the evaluation grid are unchanged, and points outside it that the search did reach can now get a slightly lower, more accurate value. [PR #2119](https://github.com/pymedphys/pymedphys/pull/2119)

### Gamma for lists of criteria

Given lists of dose and distance criteria, `pymedphys.gamma` returns gamma for each combination. The values for a combination depended on the other criteria in the call. The combinations were searched together, at steps set by the smallest distance criterion still being searched and at every listed distance criterion, so a combination was searched at other distances than in a call of its own, more finely for a larger distance criterion, and with `skip_once_passed=True` a combination that had already passed kept being lowered while the others were searched. Each distance criterion now has a search at its own step, the distance criterion times `search_step_fraction`, and a combination is left alone once its search has stopped. A list call therefore returns exactly what separate calls return.

**Recalculate gamma that was computed with a list of distance criteria, or with any list of criteria and `skip_once_passed=True`.** Gamma for the affected combinations changes to the values a call with that pair alone gives. The earlier and current searches sample different distances, so these values and their pass rates can move in either direction. On the published 0.25 mm test images of Agnew and McGarry, with local normalisation and the default search step, 1%/4 mm listed with 1 mm went from 99.8% to 99.4%, and 0.2%/4 mm from 99.2% to 90.4%. A search four times finer, `search_step_fraction=0.025`, gives 99.9% and 99.6% for these two, so lower `search_step_fraction` where a large distance criterion is combined with a tight dose criterion. This list-search correction applies to calls with multiple criteria. For a list of dose criteria with one distance criterion, it changes results only with `skip_once_passed=True`, and then only in the gamma values of passing points, not in which points pass. [PR #2657](https://github.com/pymedphys/pymedphys/pull/2657)

### Linear interpolation on axes whose spacing varies

`pymedphys.interpolate.interp`, `interp_linear_1d`, `interp_linear_2d`, and `interp_linear_3d`, and `pymedphys.gamma` with its default interpolator, which share one compiled interpolator, gave wrong values on axes whose cells differ in width and at extreme scales. They now interpolate linearly between the coordinates given: `interp_linear_1d`, `interp_linear_2d`, and `interp_linear_3d`, which allow uneven spacing, on any finite, strictly ascending float64 axes of two or more coordinates whose spacings float64 can hold, and `interp` and `gamma`'s default interpolator on such axes that also pass the even-spacing test described below, which `gamma` applies after reversing a descending evaluation axis. Beside NaN or infinite values their results also change, even on axes whose cells are equal in width, where v0.41.0 multiplied such a value by a weight of 0 or its arithmetic gave NaN beside an infinite value, as described below. This correction does not change gamma calculated with the SciPy interpolator, `interp_algo="scipy"` in v0.41.0, apart from a new check, described at the end of this section, that rejects an evaluation axis whose spacing overflows float64 with either interpolator. Recalculate the following; the paragraphs after this list give the reasons and examples.

- **Values that `interp_linear_1d`, `interp_linear_2d`, `interp_linear_3d`, or `interp` with `skip_checks=True` interpolated on unevenly spaced axes, on float32 axes, or on integer axes with a coordinate of the axes or of the points beyond `2**53` in magnitude, and gamma that v0.41.0 calculated with its default interpolator on such evaluation axes, counting as points the positions its search sampled, which lie within its search distance of the reference points, whatever the spacing.**
- **Values interpolated on nearly evenly spaced axes with spacings below 1e-3 in the units of their coordinates, and gamma calculated with the default interpolator on such evaluation axes.**
- **Where a pass or fail matters, gamma from the default interpolator that lies within `(E + 1e-14 * M) / D + 1e-14` of 1 on any other evaluation axes whose stored coordinates pass the even-spacing test, evenly spaced or not, with `E`, `R`, `M`, and `D` as defined below, when the historical and corrected calculations use the same sample positions and dose criterion, and both evaluate the dose criterion and dose differences in float64 precision or wider.**
- **Where a pass or fail matters, recalculate v0.41.0 default gamma for float16 or float32 reference doses or dose percentages, including percentages supplied in arrays. Recalculate whenever you cannot verify the assumptions of the recheck band.** The historical reference dtype could round the relative dose difference, and the percentage dtype could round the dose criterion itself.
- **Values from these functions within one cell of a NaN or infinite value, and gamma from the default interpolator wherever its search could reach a cell with a masked NaN or infinite value of the evaluation dose at a corner.**
- **Values from these functions, and gamma from the default interpolator, at extreme scales: where a value is not 0 but below about 1e-290 in magnitude; where a value, or a value times the largest spacing of an axis in the units of its coordinates, exceeds about 1e300 in magnitude; where a value that is not 0, times the smallest spacing of an axis, is below about 1e-300 in magnitude; or where an axis's spacing is about 5.6e-309 or less.**

These functions found each point's cell from the coordinates given, but weighted the point within the cell by the spacing between the axis's two lowest coordinates instead of the cell's own width. For each axis, let `r` be the largest difference between a cell's width and that spacing, as a fraction of that spacing, computed in float64 from the coordinates as stored, in ascending order. Along one such axis, the values departed from linear interpolation between the coordinates by up to `r` times the range of the values at the cell's corners, and jumped by as much at grid points. With more than one such axis, the departure was at most `E = R * ((1 + 2 * r_1) * (1 + 2 * r_2) * (1 + 2 * r_3) - 1) / 2`, with one factor for each axis and `R` the range of the values at the cell's corners, apart from rounding and from the extreme scales described below. `E` is about `(r_1 + r_2 + r_3) * R` where each `r` is small, and grows faster than that where `r` is large. On a float32 axis, v0.41.0's `gamma`, `interp` with `skip_checks=True`, and the `interp_linear_*` functions formed the first spacing in float32, whose rounding could add to the departure beyond these bounds, even on an axis of one cell, since `r` does not count it. On an integer axis they formed it in integer arithmetic, and at an integer point also the point's offset within its cell and its comparison with the axis's ends, as `gamma`'s search did in one dimension where a reference coordinate was an integer, at that coordinate and at integer distances from it. Where every coordinate of the axis and of the points is at most `2**53` in magnitude, this gives the values that float64 axes and points give, but not beyond that: there the integer spacing can differ from the spacing of the coordinates rounded to float64, from which `r` is computed, and a point can lie on the grid or off it according to whether it is rounded, so the departure could exceed these bounds too. Use exactly representable known coordinates and queries. Subtract a common integer origin before conversion when needed. At the same sampled positions, a gamma value moved by at most the largest departure in the evaluation dose at those positions divided by `D`, in either direction, plus rounding, with `D` the dose criterion as a positive dose: the dose percentage of the normalisation dose, or with local normalisation, of the magnitude of the point's reference dose. So, apart from values below 1 with `skip_once_passed=True`, a point could change between pass and fail only where its gamma was within that amount of 1. With `skip_once_passed=True` the correction can also change where the search stops, so a value below 1, which is only an upper bound on what the search would otherwise return, could move anywhere below 1, but such a point could change between pass and fail only where its reported value was within the same amount of 1. These bounds cover only the interpolation: other changes to `gamma` in this release, described above, can change which positions are sampled. The recheck applies where the historical and corrected calculations use the same positive dose criterion and evaluate both the criterion and relative dose differences in float64 precision or wider.

For the recheck, form the inputs in float64, as `gamma` does. Compute each evaluation axis's `r` from `numpy.asarray(axis, dtype=numpy.float64)` in ascending order, and leave out of `E` any axis with one coordinate, along which `gamma` does not interpolate. For a retrospective check use the whole 0.41.0 evaluation grid. The examples below with masked inputs compare the earlier calculation with interpolation of the underlying finite values. For a new calculation, resolve the mask before constructing a `Grid`. Crop the evaluation to valid data and exclude missing reference points explicitly. Take `R` as the range and `M` as the largest magnitude of the finite values of `numpy.asarray(numpy.ma.getdata(dose), dtype=numpy.float64)`, including finite values under any mask. Computed in the dose's own dtype, `R` and `M` can overflow: with evaluation doses of 100, -32768, 100, and 100 stored as int16, the -32768 masked, at 0, 1, 2.000009, and 3.000009 mm, `numpy.ptp(numpy.ma.getdata(dose))` gives -32668, where `R` is 32868, and the band at 1%/1 mm with a normalisation dose of 100 is about 0.296; gamma at 2.000009 mm against a reference dose of 101.1 was 0.804188 in v0.41.0, a pass, and is now 1.1, a fail. The band does not cover gamma that v0.41.0 calculated on float32 evaluation axes, which the first item above says to recalculate: with evaluation coordinates of -1 and 2**-25 mm stored as float32, whose difference float32 rounds to 1, and doses of 99 and 100, gamma at 2**-25 mm at 1%/1 mm, against a reference dose of 101.00000001 and a normalisation dose of 100, was 0.9999999802, a pass, and is now 1.00000001, a fail, though the axis has one cell, so `r` is 0. Nor does it cover gamma that v0.41.0 calculated on integer evaluation axes with a coordinate beyond `2**53` in magnitude, which the first item also lists: with int64 evaluation coordinates of `2**53` plus 0, 999999, and 2000002 mm, which float64 rounds to cells 1000000 and 1000002 mm wide, so `r` is 2e-6, and doses of 99, 99, and 100, v0.41.0 used the integer spacing of 999999 mm, so against a reference dose of 101.0000005 at the last coordinate, given as float64, and a normalisation dose of 100, it interpolated 100.000003 there, where the dose is 100, and gamma at 1%/0.25 mm was 0.9999975, a pass; with the coordinate given as int64, it also formed the offset of 1000003 mm in integer arithmetic, interpolated 100.000004, and gave 0.9999965. Gamma there is now 1.0000005, a fail, though the band is about 2.0e-6. 2e-5 is a safe value for each `r` on axes with spacings of 1e-3 or more. `1e-14 * M / D` allows for rounding in the interpolation, which changed interpolated values by less than 1e-15 of `M` in tests, and `1e-14` for rounding in gamma's own arithmetic, in which a change in the dose of one float64 step can move gamma by one step of float64 near 1, about 2.2e-16, however small the dose. That allowance holds where gamma held its relative dose differences in float64 or a wider type, as this release does for every dose. v0.41.0 held each reference point's smallest relative dose difference in the reference dose's dtype where that was a floating-point one, so for a reference dose stored as float32 or float16, a change of one float64 step in the interpolated dose could move that difference to the neighbouring float32 or float16 value, and gamma by the corresponding amount, which can far exceed the band however small `E` is. With a float32 reference dose of 98 at 0.08 mm and an evaluation dose of 99.00000002421439 at 0, 1, 2, and 3 mm, gamma at 1%/1 mm with a normalisation dose of 100 was 0.9999999776 in v0.41.0, a pass, and is now 1.0000000242, a fail, though `R` is 0 and the band about 1e-12; this correction alone, with v0.41.0's float32 rounding, gives 1.0000000708. With a float16 reference dose of 98 at 0.005 mm, an evaluation dose of 98.00000298023224 at 0 and 0.0625 mm, and a dose criterion of `100 * 2**-25` percent of a normalisation dose of 100, gamma was 0 in v0.41.0 and is now 1.0000000048. A float16 or float32 percentage can also round the historical dose criterion. For example, v0.41.0 used 2.9998779296875 Gy for `numpy.float16(3)`% of 100 Gy. With float64 evaluation coordinates of 0, 1, and 1.999991 mm, doses of 99, 99, and 100 Gy, and a reference dose of 102.9998779296875 Gy at the last node, it gave gamma 1.000003000122077 at 3%/1 mm. Correcting just the interpolation gave 1.0. The historical result lies outside the band computed with an assumed criterion of 3 Gy. Values under a mask can make both terms larger than the unmasked values suggest. With evaluation doses of 1e20, which is `numpy.ma`'s default fill value for float64, masked, then 50, 0, 0, and 0, at 0 to 4 mm, v0.41.0 interpolated 0 at 1 mm, so gamma there at 1%/1 mm, against a reference dose of 50 and a normalisation dose of 100, was 5.001, a fail, where the exact value is 0. And with evaluation doses of 100, 99, 100, and 100 at 0, 1, 2.000009, and 3.000009 mm and the 99 masked, the unmasked doses are all 100, yet gamma at 2.000009 mm at 1%/1 mm, against a reference dose of 101.000005 and a normalisation dose of 100, was 0.999996, a pass, and is now 1.000005, a fail.

`interp` and `gamma` treat an axis as evenly spaced when each of its stored spacings matches the spacing between its two lowest coordinates within the default tolerances of `numpy.allclose`, relative 1e-5 and absolute 1e-8. On axes whose spacing varies by more than those tolerances, `r` has no limit, and neither had the error. `interp` rejects such axes, but `interp_linear_1d`, `interp_linear_2d`, and `interp_linear_3d` allow uneven spacing. In v0.41.0, `interp` with `skip_checks=True` also allowed it. Gamma used that path by default. For example, with evaluation coordinates of 0, 1, 4, 5, and 6 mm and doses of 80, 80, 100, 100, and 100, v0.41.0 interpolated 110 at 2.5 mm, where linear interpolation gives 90, so against a reference dose of 90 there and a normalisation dose of 100, its gamma at 1%/0.5 mm was 2.0, a fail, where the exact value is 0. `interp` now rejects these axes with `skip_checks=True` too, and `gamma` uses the SciPy interpolator for them where `interpolator` is left out, and raises `ValueError` where `interpolator="pymedphys"`, as described in "`pymedphys.gamma` takes two grids and returns a `GammaGrid`" above.

Every function named above also used the wrong weights on axes that pass that test, which are evenly spaced only within those tolerances, with `r` up to 1e-5 plus 1e-8 divided by the spacing, in the units of the coordinates. For spacings of 1e-3 or more, such as 0.1 mm or more given in millimetres, or 1 mm or more given in metres, `r` is at most 2e-5, and the departure was at most about 6e-5 of the range of the values at a cell's corners, even with three such axes. At finer spacings it was larger: at a spacing of 1e-6 it could reach 1% of that range along each axis, and at 1e-8 the whole range or more. On coarser axes the change in dose is negligible, but gamma can still change between pass and fail. For example, with evaluation coordinates of 0, 1, 2.000009, and 3.000009 mm and doses of 98, 99, 100, and 100, the dose at 2.000009 mm was 100.000009, and gamma there at 1%/1 mm, against a reference dose of 101.000005 and a normalisation dose of 100, was 0.999996, a pass, where the exact value is 1.000005, a fail.

Axes made to be evenly spaced, such as those from `numpy.linspace` or `numpy.arange`, are judged by their stored coordinates, which are rounded. Rounding can make such an axis fail the test: the stored spacings of `numpy.linspace(2.0**52, 2.0**52 + 4, 4)` are 1, 2, and 1, so it is unevenly spaced in the sense above, and `interp` rejects it. Where the stored coordinates pass the test, their cells still differ in width by the rounding, so `r` is small but need not be 0, and grows with the coordinates' distance from zero in spacings. Along three copies of an axis whose stored coordinates are 1024.1675000004088, 1024.2700000004088, and 1024.3725000004092 mm, three consecutive values of an axis made with `numpy.linspace` at a spacing of 0.1025 mm, `r` is 4.4e-12. With doses alternating between 1 and 100 from one grid point to the next, v0.41.0 interpolated 100.0000000013 at the highest corner, whose dose is 100, so gamma there at 1%/1 mm, against a reference dose of `101 + 2**-35` and a normalisation dose of 100, was 0.9999999987, a pass, where the exact value is 1.0000000000291, a fail. Such an `r` comes from rounding the coordinates, so it is a small multiple of the spacing of float64 values near the largest coordinate divided by the axis's spacing, and grows with the coordinates' distance from zero in spacings: on another axis made with `numpy.linspace`, about 1e4 spacings from zero, `r` is 5.5e-12, and the departure reached 1.66e-11 of the range of the values in three dimensions. These are observations; `E`, computed from the stored axes, gives the bound. Rounding also changed values, by up to 5.8e-16 of their largest magnitude in tests where they were offset far from zero. Constant-cell interpolation now preserves the stored dose exactly in both gamma backends. Close to the threshold, rounding of non-constant fields and the search positions can still affect a decision.

Two changes apply on any axis, to these functions and `gamma`'s default interpolator only. A value whose weight is 0 no longer takes part in the result, so a grid point gets its own value, and a point on a line or plane of the grid is interpolated from the values on it alone, whatever the values beside them. v0.41.0 multiplied a value by its weight of 0 at some points within a cell of it: at points on the next coordinate above it along an axis, and at points on an axis's lowest coordinate, whose values it read twice, once with a weight of 0. So a NaN or infinite value given to `interp` or the `interp_linear_*` functions made NaN of some points where its weight is 0, and an infinite value on an axis's lowest coordinate made NaN of the points on that coordinate where its weight is not 0, its own grid point included. These functions now return NaN or an infinite value only where such a value has a weight that is not 0. In the cells next to an infinite value that lie above it along the last axis, the only axis in one dimension, y in two, and z in three, v0.41.0 also returned NaN, where these functions now return that infinite value, as linear interpolation does. In v0.41.0 the gamma search could read a NaN or infinity under an evaluation mask. With doses of 10 at 0 to 4 mm except for a masked NaN or infinity at 2 mm, gamma at 1%/0.5 mm against 10 at 3 mm was NaN. Recheck those comparisons with a finite evaluation grid. A `Grid` rejects masked arrays, and `gamma` rejects non-finite evaluation doses.

At extreme scales v0.41.0's arithmetic overflowed or underflowed, even at grid points on evenly spaced axes, where these functions and `gamma`'s default interpolator now interpolate linearly. It returned plus or minus infinity, or a wrong value, where the difference between neighbouring values, or that difference times a point's distance from the lower end of its cell, overflowed float64 or was not 0 but below about 2.2e-308, and where its weights, which exceeded 1 in cells wider than the first spacing, took a value near the largest float64 beyond it. For example, with values of 1e308 and -1e308 at neighbouring coordinates, it returned plus or minus infinity between them and at the upper one; with values of 0 and 1e308 at 0 and 10, it returned infinity at 5 and 10; and with values of 1e-300, 2e-300, and 3e-300 at 0, 1e-100, and 2e-100, it returned 1e-300 at 1e-100. In two and three dimensions it rounded each share of a value below about 2.2e-308 on its own, so at the centre of a cell whose corners all held 4.9e-324, the smallest positive float64, it returned 0, where these functions now return 4.9e-324. On an axis whose spacing is about 5.6e-309 or less, whose reciprocal overflows float64, it returned NaN at the lowest coordinate and infinite or NaN values elsewhere.

`interp` now raises `ValueError` for an axis whose spacing overflows float64, and `gamma`, with either interpolator, for such an evaluation axis, which needs a coordinate beyond about 9e307 in magnitude. `interp_linear_1d`, `interp_linear_2d`, and `interp_linear_3d` also reject these inputs before the compiled calculation. [PR #2873](https://github.com/pymedphys/pymedphys/pull/2873) On such axes v0.41.0 returned NaN or wrong values, and its gamma could report a false pass with either `interp_algo`: with evaluation doses of 20 and 21.7 at -1e308 and 1e308 mm, it interpolated 20 at 0 mm, where linear interpolation gives 20.85, and its gamma there at 1%/1 mm, against a reference dose of 20 and a normalisation dose of 10, was 0, a pass, where the exact value is 8.5. [PR #2850](https://github.com/pymedphys/pymedphys/pull/2850)

### Gamma is calculated in float64 whatever the dtype of either dose

**`pymedphys.gamma` results can change for reference doses stored as float32, float16, or, where `numpy.longdouble` is wider than float64, extended precision: in the comparisons below, gamma changed by up to 5.5e-07 for float32 and 4.9e-03 for float16. A point can change between pass and fail where its gamma is that close to 1, and between analysed and not where its reference dose is within rounding of the lower dose cutoff. Re-check such points.** In v0.41.0, the reference's dtype could round the comparison of each reference dose with the lower dose cutoff, and the smallest relative dose difference held for each reference point during the search. Both doses are now cast to float64 before any value is read from them, so a result is the one for the same values cast to float64.

In 240 comparisons of smooth 2D fields in v0.41.0, with 186,858 analysed points at 3%/3 mm to 1%/1 mm and global and local normalisation, gamma for a float32 reference differed from gamma for the same values cast to float64 by at most 5.5e-07 (5.7e-08 relative), and no pass, fail, or analysed count differed. For a float16 reference every gamma value differed, by up to 4.9e-03 (1.9% relative), and the analysed count differed in 48 of the 240; no point analysed in both differed between pass and fail. For an extended-precision reference gamma differed by at most 3.1e-16 relative. These figures describe those fields only. A float32 reference of 100 against an evaluation of 101.000000001 at 1%/1 mm gave 0.99999998, a pass, and now gives 1.000000001, a fail. A float32 reference of `[1.4, 7.0]` analysed both points at the default 20% cutoff, although float32 holds 1.4 as 1.39999998, below 20% of 7.0, and now analyses the second only. Float64, integer, and bool reference doses were already calculated in float64, so this change leaves their results as they were. RT Dose read by `pymedphys.dicom.zyx_and_dose_from_dataset` is float64. The reference is copied as float64, 8 bytes a point: twice the memory of a float32 reference and four or eight times that of a 16-bit or 8-bit one, for example 600 MiB for 512 × 512 × 300 points.

An evaluation dose of any real dtype is calculated in float64 too. In v0.41.0, the default interpolator raised errors from Numba for float16 and extended-precision evaluation doses, which are now accepted. With the SciPy interpolator, gamma for an evaluation dose stored as float32, float16, or extended precision differed from gamma for its float64 cast by up to 2.4e-13 relative in the same comparisons.

`pymedphys.gamma` raises `TypeError`, naming the dose and its dtype, for a dose that does not hold bool, integer, or real floating-point values, such as complex, object, or text values. v0.41.0 accepted a complex reference dose and, with the SciPy interpolator, complex, object, text, and bytes evaluation doses holding numbers. A complex dose is refused even when its imaginary parts are zero; pass `dose.real` where that is intended. A dose in extended precision holding a value beyond the range of float64, such as 1e400, raises the `ValueError` for infinite doses during calculation. A grid requires the caller to resolve a dose mask explicitly before calculation. [PR #2848](https://github.com/pymedphys/pymedphys/pull/2848)

### iCOM fields 10 bytes long

Earlier versions skipped fields whose length byte was 10, the byte for a
newline. `pymedphys icom listen`, `pymedphys.Delivery.from_icom`, and the apps
that use iCOM records now read these fields. The upgrade leaves existing
archives unchanged. A complete raw capture can be recovered offline.

- The listener missed deliveries with a 10-byte Patient ID and used
  `<Patient ID>_None` for a 10-byte Patient Name. IDs and names of 9 or 10
  characters can be affected, depending on whether the length includes a
  terminating NUL. Later deliveries with a recovered name go to
  `<Patient ID>_<Patient Name>`. MetersetMap finds both folders.
- `Delivery.from_icom` silently returned `None` for 10-byte gantry and
  collimator angles. It raised an error for 10-byte meterset, leaf, and jaw
  values, so the listener kept these records under `unknown_error_in_record`.
  It now archives readable deliveries in the patient's folder.

The listener checks the entire Patient ID at every supported length. If the
ID is unreadable or changes within a delivery, the listener warns and keeps
the whole record in `unknown_error_in_record/invalid_patient_id` for manual
review, even when no monitor units (MU) were delivered.

With a consistent Patient ID, the listener discards readable records with
two or more samples and no increase in MU. It keeps a single readable sample
even at zero MU. One reading alone cannot show how much was delivered.

Two linacs can record the same patient in the same second. If the existing
archive differs or cannot be read for comparison, the listener keeps the
incoming record in `archive_path_collision/<patient folder>` and logs both
paths. Check for duplicates when comparison was impossible. MetersetMap
only searches the patient folders. Check both of these separate locations
when investigating a missing delivery.
[PR #2826](https://github.com/pymedphys/pymedphys/pull/2826)

### Mosaiq treatment sessions follow Mosaiq's rule

The private Mosaiq session helpers in `pymedphys._mosaiq.sessions` now group
treatments into sessions the way Mosaiq numbers them. A session lasts at most
the department's treatment session interval (`Config.Tx_Interval_Time`, 3 hours
by default) from its first treatment, including a treatment exactly one
interval later, and ends at midnight. QA-mode deliveries are excluded. Before,
treatments joined a session whenever they were less than 3 hours after the
previous treatment, so closely spaced treatments chained into one long session,
QA-mode deliveries joined or added sessions, and the department setting was
ignored. **Recalculate session counts and session offsets from
`sessions_for_site`, `session_offsets_for_site`, and
`mean_session_offset_for_site`** for sites with treatments exactly 3 hours
apart, treatments less than 3 hours apart over a span longer than 3 hours,
treatments across midnight, QA-mode deliveries, or a department interval
other than 3 hours. Sites treated once a day at the default interval give
the same sessions. [PR #2430](https://github.com/pymedphys/pymedphys/pull/2430)

### Mosaiq mean session offsets include zero offsets

The private `pymedphys._mosaiq.sessions.mean_session_offset_for_site` previously
left zero vectors out of the mean. Changes to the offset search window can
select a different record for the same session. Recalculate the mean from
the individual offsets unless both versions selected the same offset records.

With the same records, if n of N complete offsets are zero and `0 < n < N`,
multiply the previous mean by (N - n)/N to get the corrected mean. A
component that was already zero because opposite shifts cancelled stays
zero. If all complete offsets are zero, the result is now (0, 0, 0)
instead of `None`.

Sessions without an offset or with any translation missing from the selected
record are excluded. A partly missing vector with a non-zero component
previously raised `TypeError`. The function returns `None` when no complete
offsets remain. It treats SQL NULL as missing and a stored zero as known.
Check how your Mosaiq installation stores blank translations, as blanks
stored as zeros count towards the mean.
[PR #2823](https://github.com/pymedphys/pymedphys/pull/2823)

### (Potentially) breaking changes

- The experimental `Profile` class can report different flatness and
  symmetry. The umbra, penumbra, shoulder, and tail slices can each
  contain a different number of samples. Recheck off-axis profiles,
  and repeat centred symmetry calculations with unpaired samples or
  integer doses. See “Flatness and symmetry of experimental profiles”.
  [PR #2838](https://github.com/pymedphys/pymedphys/pull/2838)
- **Scaling and shifting beam profiles.** `*`, `-`, and `make_centered`
  on the experimental `Profile` no longer change the original. Assign
  the result, for example `profile = profile.make_centered()`. With `*=`
  and `-=`, the variable now refers to a new profile, and any other
  variable that held the old one keeps the original values.
  [PR #2905](https://github.com/pymedphys/pymedphys/pull/2905)
- **TomoTherapy BIN sinograms.** The experimental `read_bin_file` in
  `pymedphys._experimental.paulking.sinogram` now reads 64 little-endian
  four-byte leaf-open fractions per projection. The returned `float64`
  array has shape `(number_of_projections, 64)`. Rows follow projection
  order and columns follow leaf order in the file. Allow at least 512
  bytes per projection for the result. Complete files with even counts
  now return twice as many rows with corrected values.
  Complete files with odd counts now load. A partial 256-byte projection
  raises `ValueError`. Recover the complete file before retrying.
  [PR #2836](https://github.com/pymedphys/pymedphys/pull/2836)
- **DICOM sender verification.** A refusal could previously let
  `pymedphys dicom send` try to send files. The command now requires
  a C-ECHO success response (`0x0000`) before reading the files.
  Check the host, port, AE title, and support for C-ECHO at the
  receiver. The command now exits with status 1, not 0, if verification
  fails, an input isn't a DICOM file, or the receiver refuses an object or
  doesn't confirm that it stored it. It exits with status 2 if you give no
  file. Scripts that ignored a failure can now stop. Confirm storage at the destination even
  when the command succeeds. Verification uses a separate connection and
  cannot authenticate the receiver. Direct Python calls to
  `DicomSender.send` still negotiate storage without an echo.
  [PR #2761](https://github.com/pymedphys/pymedphys/pull/2761),
  [PR #2896](https://github.com/pymedphys/pymedphys/pull/2896)
- **DICOM deletion.** `pymedphys dicom anonymise`,
  `pymedphys experimental dicom anonymise`, and
  `pymedphys experimental dicom pseudonymise` reject trailing `-d`
  before processing. For debug logging, put `-d` immediately after
  `pymedphys`. To delete originals deliberately, replace trailing `-d`
  with `--delete_original_files`. By default the commands keep originals.
  [PR #2648](https://github.com/pymedphys/pymedphys/pull/2648)
- **Legacy DICOM directory checks.** Repeat earlier checks of paths
  containing brackets or wildcards. `is_anonymised_directory` now checks
  the literal directory, including dot-prefixed entries. Linked child
  directories, linked DICOM files, and inaccessible trees can give
  `False`. A missing DICOM file header now gives `False` instead of
  raising `InvalidDicomError`. An accessible tree with no matches still
  gives `True`.
  Check the actual files before sharing.
  [PR #2776](https://github.com/pymedphys/pymedphys/pull/2776)
- **DICOM file permissions.** On POSIX, `DicomBase.to_file` and wrappers
  such as `DicomDose` now stage files privately before replacement.
  Check create and rename permissions on the directory and access for
  other accounts after writing. Replacement changes permissions and
  replaces a final symlink. Windows paths and open streams keep direct
  writes. Check incomplete output after a failure there.
  [PR #2780](https://github.com/pymedphys/pymedphys/pull/2780)
- **RT Plan control points.** Delivery and experimental complexity now
  require complete participating sequences of at least two points with
  matching counts and consecutive indices from zero. Both readers
  require a final weight of at least `sys.float_info.min`. Individual
  intermediate weights may be smaller. Delivery refuses
  unrepresentable MU intervals and ambiguous moving beam assignments.
  Check short intervals across beams. Rounding could turn exposure into
  a hold or assign the wrong field. Genuine holds and fixed device
  inheritance remain supported. Delivery skips unused setup beams.
  Experimental complexity evaluates every supplied beam. `depth_dose`
  and `profile` check declared control point sequences while retaining
  geometry-only inputs without counts or indices. They require exact
  agreement between `SurfaceEntryPoint` and the entrance derived from
  the isocentre and source distances. If independent rounding
  causes a mismatch, verify the entrance in the planning system and
  obtain a consistent export.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **Electron inserts.** `pymedphys.electronfactors.parameterise_insert`
  returns larger widths and shorter lengths for some outlines, and the
  same result on every run. Predicted factors change with them. In the
  Electrons app's demo plan the width rises by 2.5 mm, the length falls by
  7.3 mm, and the predicted factor falls from 1.0618 to 1.0571. See
  "Electron inserts" under "Before upgrading from 0.41.0". The function
  calls `callback` once, with the final centre, minus the radius, and
  `True`, and ignores what the callback returns. Code that used it to
  report progress or stop the search early no longer does so. The
  `dicom`, `user`, `cli`, `tests`, and `all` extras now require Shapely 2.1
  or later. 0.41.0 accepted 1.7.
  [PR #2527](https://github.com/pymedphys/pymedphys/pull/2527),
  [PR #2914](https://github.com/pymedphys/pymedphys/pull/2914)
- **Development dose grids and counts.** Gamma and relative addition
  check equivalent dose codes. Raw Gy and cGy differ even under a common
  local code. Summation refuses to redefine retained codes, including
  those in implicit VR standard sequences. Calculation parameters can
  share a measurement unit in memory without losing its code meaning
  during comparison. Nested masked arrays now exclude hidden samples
  from both gamma counts. MetersetMap report
  labels identify the complete ordered iCOM or TRF selection.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **iCOM archives.** MetersetMap and the experimental iCOM tools read
  all streams separated by valid XZ padding. They reject incomplete
  streams, invalid padding, and files exceeding 128 MiB on disk, 128 MiB
  of decoder memory, or 256 MiB after decompression. Each MetersetMap
  selection also has a 256 MiB total after decompression. Check the
  archive or use another complete source if a selection fails. Keep
  all parts of a fraction together.
  [PR #2778](https://github.com/pymedphys/pymedphys/pull/2778)
- **Compatibility period.** Use `dicom.dose_grid`, named `Grid.interp`
  for Cartesian products, `Grid.sample` for paired positions, and
  `Delivery.metersetmap_grid(spacing=...)` for new work. Retain the old
  DICOM tuple reader and interpolation helper, coordinate keywords,
  array MetersetMap functions, and `grid_resolution` throughout 0.42.
  Reassess deprecation in 0.43. No removal date has been agreed.
  Selecting a plane retains its physical coordinate. Drop it explicitly
  only for an in-plane comparison. Replacing values, interpolation of
  gamma, and reductions can discard specialised metadata. Use counts
  on a selected `GammaGrid` before deriving other fields.
  [PR #2870](https://github.com/pymedphys/pymedphys/pull/2870),
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **Delivery imports.** MetersetMap and the experimental TRF Explorer
  accept up to 512 MiB per uploaded or indexed TRF file. Streamlit can
  set a lower upload limit. If a file is refused, check its size and
  select a complete record of the fraction. MetersetMap now refuses a TRF
  that ends partway through a row; see “Cut-off TRF logfiles” above. Both
  apps read TRF headers
  and tables again. MetersetMap converts the supplied TRF, iCOM, Monaco
  TEL, and Mosaiq inputs again on each load. Reruns can take longer.
  MetersetMap and gamma calculations still use shared caches.
  [PR #2789](https://github.com/pymedphys/pymedphys/pull/2789),
  [PR #2794](https://github.com/pymedphys/pymedphys/pull/2794)
- **Angles and assignment.** Supply distinct spatial targets. Signed
  ±180° denote one spatial position. Selection uses shortest circular
  distance and keeps a whole positive-MU run together. Splits require
  a beam-off boundary. Missing, duplicate, uncovered, and ambiguous
  assignments fail. Omitting angles includes every control point directly.
  The iCOM reader retains additional angular samples during holds.
  A declared beam count is checked before filtering. Recalculate maps and
  re-export affected plans. [#2813](https://github.com/pymedphys/pymedphys/pull/2813),
  [#2765](https://github.com/pymedphys/pymedphys/pull/2765),
  [#2843](https://github.com/pymedphys/pymedphys/pull/2843),
  [#2815](https://github.com/pymedphys/pymedphys/pull/2815)
- **Patient names.** MetersetMap takes the family and given name from one
  representation of a DICOM name. It keeps an alphabetic surname that
  stands alone (`Sample=Example^Test` gives `SAMPLE`), with any commas in
  it. If the alphabetic form has neither a family nor a given name, the app
  uses another form (`=山田=^^ミドル` gives `山田`) or shows
  `(no patient name)`. Names in native Monaco files keep literal equals
  signs. The private `convert_patient_name` still reads only the part before
  the first `=`, and raises `ValueError` if that has no recognised separator.
  [PR #2829](https://github.com/pymedphys/pymedphys/pull/2829),
  [PR #2884](https://github.com/pymedphys/pymedphys/pull/2884)
- **MetersetMap report headers.** If the report's primary font lacks a
  character in the patient's name, the PNG and PDF show
  `(name unavailable in report font)`. The PDF embeds the selected font, so
  that distinct characters stay visible even when `pdf.use14corefonts` is
  enabled. Dollar signs are literal. The report reduces the text size or
  shows `(name too long for report)` instead of cutting off a name. If the
  patient ID or plan labels can't fit, or use a character that the report's
  fonts lack, neither report is saved. That includes a letter whose accents
  would be drawn over each other, over the letter, or beside it. A letter and its accents
  have several equal spellings, and the report uses one that its fonts can
  draw. Rendering failures no longer expose the label in the error.
  [PR #2884](https://github.com/pymedphys/pymedphys/pull/2884)
- **Monaco static segments.** `Delivery.from_monaco` now converts each
  static segment independently. A four-field box at 0°, 90°, 180°, and
  270° now loads instead of raising `ValueError`. Neighbouring beams could
  make a static segment or a dynamic beam held at 180° read as -180°.
  Both now read as +180°. Only angles of exactly 180° change. Within a
  dynamic run, equally near neighbours with different signs still cause
  `ValueError`, as in 170°, 180°, and 190°.
  `Delivery.to_dicom` treats -180° and +180° as the same collimator
  position and writes no rotation between them. For distinct static
  collimator orientations in one template beam, export raises `ValueError`
  if the signed angles differ by more than 180°. For example, 190° and
  180° read as -170° and +180°, a difference of 350°. During a beam
  hold, changing the sign of 180° can reverse the written direction of
  an exact collimator half-turn. Check that direction against the source
  before using the exported plan.
  Recalculate maps that select control points by gantry angle from
  affected Monaco deliveries.
  [PR #2842](https://github.com/pymedphys/pymedphys/pull/2842)
- **Pinnacle plan folders.** Listing and export now check every plan
  identifier before loading any plans. Invalid names, including names
  ending in a space or period, duplicate identifiers, and linked
  `Plan_<id>` directories can stop processing. The folder name keeps the
  identifier exactly as the patient file writes it. An ordinary whole
  number is still an integer in `plan_info["PlanID"]`. Another unquoted
  spelling, such as `010`, is now text. Use a complete, trusted copy with
  ordinary plan directories. `pymedphys pinnacle export --plan` now stops
  when several plans have the given name; it exported the last of them
  without saying so. `--trial` stops in the same way; it exported the first.
  An empty name is now a request like any other. The command gives status 1,
  not 0, when it finds no plan or trial of the given name. `--list` tells a
  missing name from an empty one. An RT Structure Set or RT Plan whose plan
  name can't be a DICOM label, because it has more than 14 characters, is empty
  or missing, or contains a backslash or a tab, takes its folder's number, such
  as `Folder 3`. The RT Plan Name and the Structure Set Description then hold
  the whole name, where DICOM allows it. A patient's comment that is too long
  for a description is left out with a warning. Another text that DICOM can't
  hold, such as a patient ID with a tab or a machine name of more than 16
  characters, stops the export. A birth date without the year first, such as
  `31/12/1950`, is left out with a warning; it was saved as `31121950`. So is
  a trial's date and time that can't be read. A file is refused if a line has two statements,
  an object isn't complete, an object repeats a name with another value, or
  there is other content between two trials; some content was lost before. An
  RT Plan from a plan with several machines takes each beam's own, and is
  refused if two records of that machine differ. If an earlier
  export used an unexpected folder, verify the selected plan against the
  original before reusing it.
  [PR #2804](https://github.com/pymedphys/pymedphys/pull/2804),
  [PR #2895](https://github.com/pymedphys/pymedphys/pull/2895)
- `pymedphys.trf.read` and `pymedphys trf to-csv` return the recorded couch
  angle for values previously reported one degree too small in magnitude.
  See "TRF isocentric table angles" above.
  [PR #2830](https://github.com/pymedphys/pymedphys/pull/2830)
- **Monaco plan folders.** The MetersetMap, Electrons, and Monaco
  anonymisation apps now match literal folder suffixes using platform
  case rules. The plan picker rereads the demographic file each time
  it displays a name. Recheck previous selections if a record changed.
  Select the full ID and the exact plan name. Use a stable
  export with ordinary patient and plan folders. Linked folders, plans
  resolving outside the plan tree, plans with multiple hard links,
  and linked demographic files can stop selection. Obtain a fresh
  copy if the layout is uncertain.
  [PR #2771](https://github.com/pymedphys/pymedphys/pull/2771),
  [PR #2803](https://github.com/pymedphys/pymedphys/pull/2803)
- **MetersetMap inputs.** Search Monaco file export location now
  rereads the RT Plan when you select a previously used path. Check
  which revision earlier comparisons used. The Mosaiq input reads names,
  fields, and deliveries on a separate connection for each request.
  TRF lookups still use the current session's connection. Allow
  for additional connections and recheck selections if records changed.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880),
  [PR #2792](https://github.com/pymedphys/pymedphys/pull/2792),
  [PR #2793](https://github.com/pymedphys/pymedphys/pull/2793)
- **iView/iCOM alignment.** This changes the experimental
  `xml_frame_based_database`, which the alignment utility uses when
  `FRAME.DBF` is missing. One unsafe patient ID, DICOM UID, or frame
  sequence can stop the whole selection. Check that each `_Frame.xml` resolves to a readable file inside the
  database. Replace multiple hard links with separate copies.
  A file over 16 MiB stops the selection before parsing, with
  a `ValueError` that omits the filename and contents. Exactly 16 MiB
  goes to the parser. Check the export size and XML encoding locally.
  This PyMedPhys limit applies to each raw document. An empty sequence
  still leaves the frame's JPG path missing. The selection now also stops
  if a document names a different series from the one that lists it, or if
  two selected series share a DICOM UID. Before, the misnamed document's
  frames went to the series that it names, or were dropped, and each frame of
  two series with one UID was listed under both of them. Neither gave a
  message. Verify the earlier series and image selection before reusing an
  alignment if identifiers contained path separators or were repeated, links
  led outside the export, or a frame document was copied between series.
  [PR #2782](https://github.com/pymedphys/pymedphys/pull/2782),
  [PR #2783](https://github.com/pymedphys/pymedphys/pull/2783)
- **iView table lookups.** The experimental DBF reader now opens
  headers afresh on each call. Its cache could fail on a valid table with
  the package versions in this release. A missing table raises `FileNotFoundError`
  without the source path. Check the configured directory and table
  name. The Explorer's file lists and the alignment utility's parsed
  tables still have separate caches within each session. An error in
  either app for a damaged record no longer quotes it.
  [PR #2791](https://github.com/pymedphys/pymedphys/pull/2791),
  [PR #2897](https://github.com/pymedphys/pymedphys/pull/2897)
- **iView Database Explorer.** The experimental Explorer skips XML
  and JPG files it cannot verify inside the export, including files with
  multiple hard links. Use separate copies and keep that tree stable
  while viewing. The XML preview rechecks the selection, reads
  up to 32 MiB plus one byte to detect larger files, and uses XML
  encoding rules. Use an approved local viewer for larger exports.
  Check the encoding declaration if text no longer displays.
  [PR #2772](https://github.com/pymedphys/pymedphys/pull/2772),
  [PR #2773](https://github.com/pymedphys/pymedphys/pull/2773)
- **Apertures.** The named and array interfaces now use the same
  floating-point motion, cumulative leaf boundaries, and independent
  jaw and leaf clipping. Check crossings against device-specific
  limits. [#2824](https://github.com/pymedphys/pymedphys/pull/2824),
  [#2825](https://github.com/pymedphys/pymedphys/pull/2825),
  [#2874](https://github.com/pymedphys/pymedphys/pull/2874)
- **CT extension.** The private helper now extrapolates the requested
  number of planes at each end independently of the caller's Decimal
  precision. Zero adds no planes. Added planes preserve a consistent
  offset between `SliceLocation` and the z component of `ImagePositionPatient`.
  The helper omits `SliceLocation` on added planes if the offset is
  uncertain or the relative value would need rounding to fit 16 bytes.
  Check older extended stacks as described above.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **DICOM.** Contradictory dose unit codes and unsupported 32-bit Big
  Endian OW encoding are rejected. RT Dose with
  `PixelPaddingValue` or `PixelPaddingRangeLimit` is refused before scaling. The experimental summation app
  requires identified PLAN doses in Gy with distinct source instances
  and plans, compatible medium, type, and clinical context, and a shared
  frame. Mixing PHYSICAL and EFFECTIVE fails. The writer creates a new
  instance and records source plans and doses. It drops stale plan
  overviews and histograms and scales pixels with the stored decimal.
  The viewer requires unique CT-plane matches and displays dose in
  the declared units. Verify registration and course coverage separately.
  [#2828](https://github.com/pymedphys/pymedphys/pull/2828),
  [#2877](https://github.com/pymedphys/pymedphys/pull/2877),
  [#2746](https://github.com/pymedphys/pymedphys/pull/2746),
  [#2751](https://github.com/pymedphys/pymedphys/pull/2751),
  [#2832](https://github.com/pymedphys/pymedphys/pull/2832),
  [#2878](https://github.com/pymedphys/pymedphys/pull/2878)
- **Contours and DVHs.** Supply a unique structure name and one simple
  polygon explicitly marked `CLOSED_PLANAR` per consecutive selected
  plane. Masks include boundary centres. Keyhole contours need a
  channel of positive width. Resolve retraced zero-width channels and
  self-intersections in a validated tool before recalculating DVHs.
  Points, open curves, XOR, non-coplanar data, multiple contours per
  plane, and ambiguous slice matches are refused. An exact match can
  move if coordinates change. For axial origin z = 5 mm and absolute
  offsets [5, 10, 15] mm, an earlier z = 10 mm match to frame zero now
  belongs to frame one. The cumulative DVH counts voxels at or above each
  dose and drops after the maximum. Use finite non-negative physical or
  effective Gy and equal-volume voxels. Unequal slice spacing is refused.
  [#2820](https://github.com/pymedphys/pymedphys/pull/2820),
  [#2879](https://github.com/pymedphys/pymedphys/pull/2879),
  [#2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **Measured data.** The supported single-frame PROFILER 2 reader gives
  57 X and 83 Y samples at 0.4 cm spacing, centred at X29 and Y42.
  Earlier versions returned 57 points for each axis. Recheck the positions
  and the additional Y samples from 6.4 cm to 16.4 cm.
  The MapCHECK Dose Interpolated table returns `dose[i, j]` at
  `(x[i], y[j])` with shape `(len(x), len(y))`. Use
  `pymedphys.Grid(t.dose, {"x": 10*t.x, "y": 10*t.y})` and verify dose
  units. Missing and malformed entries in a dose row now raise an error.
  [#2834](https://github.com/pymedphys/pymedphys/pull/2834),
  [#2835](https://github.com/pymedphys/pymedphys/pull/2835)
- **Plan and dose exports.** `Delivery.to_dicom` gives each export a new
  SOP Instance UID, marks it unapproved, and drops inherited signatures,
  review data, QA assertions, and invalidated dose results. Summed doses omit source
  Image Type and DVH metadata. Partially identified sources and coded
  dose rates in gray raise an error. The viewer skips structures
  without a verified common CT frame.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- **Pinnacle text.** Image headers and `plan.roi` now use ISO 8859-1
  (Latin-1) on every platform. A Latin-1 `é` survives export. UTF-8
  `é` reads as `Ã©`. In ROI names bytes `0x80` to `0x9F` become `?`
  before filtering, with a warning for each affected exported ROI.
  Match a literal question mark with `[?]` in `--roiskip` or
  `PinnacleExport.export_struct`’s `skip_pattern`.
  [PR #2796](https://github.com/pymedphys/pymedphys/pull/2796)
- **Pinnacle image files.** In 0.41.0 an image identifier or link
  could send a read or write outside the selected directory. Use a
  stable copy of the export with ordinary, singly linked files. Unsafe
  identifiers, linked inputs, and symbolic links or devices at output
  names stop conversion. Export to an empty, private directory with
  space for the whole series. Repeating an export replaces each regular
  image file by name. Other links keep the old contents. Check for an
  incomplete set if a move fails.
  [PR #2805](https://github.com/pymedphys/pymedphys/pull/2805),
  [#2806](https://github.com/pymedphys/pymedphys/pull/2806)
- **Pinnacle.** CT export requires original DICOM images and uses opaque
  filenames. Confirm demographics and recover missing planes before
  using the output. CT reconstruction from raw pixels is unsupported.
  Generated RT identifiers change. Re-export each linked set together.
  Even standalone plan and dose exports require image references from
  one study and frame. Recover missing or conflicting identifiers from
  the source before retrying.
  Plan export now requires a supported static photon aperture, matching
  machine calibration, and a usable dose grid for every beam. The CLI
  stages conversions before moving files into the output directory.
  Check the re-export instructions above.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880),
  [#2817](https://github.com/pymedphys/pymedphys/pull/2817),
  [#2819](https://github.com/pymedphys/pymedphys/pull/2819)
- **Experimental Monaco archives.** In 0.41.0 the app could follow
  symbolic links in the selected folder, write outside the export
  directories, or leave a ZIP readable by other local accounts. Use
  a stable source without symbolic links or junctions. The app checks
  the tree before copying and refuses an ID that puts a file outside
  its directory. It creates a new ZIP exclusively and requests
  owner-only access on POSIX. Check permissions on the destination.
  The archive name and contents can still identify someone. Review
  them before sharing.
  [PR #2146](https://github.com/pymedphys/pymedphys/pull/2146),
  [#2749](https://github.com/pymedphys/pymedphys/pull/2749),
  [#2753](https://github.com/pymedphys/pymedphys/pull/2753)
- **Patient ID searches.** MetersetMap matches one full ID literally in
  Monaco DICOM exports, iCOM archives, and indexed TRF files. `*`, `?`,
  and brackets no longer expand patterns. Directory separators, NUL,
  `.`, and `..` as standalone components are refused. Use the stored
  prefix if export or indexing changed the ID. Platform case rules still
  apply. [PR #2673](https://github.com/pymedphys/pymedphys/pull/2673),
  [PR #2787](https://github.com/pymedphys/pymedphys/pull/2787)
- **MetersetMap app.** The app identifies which deliveries are missing
  before starting a comparison. Load both to continue. An empty comparison has
  no pass percentage. Reports identify the sample, clipping, and early
  stopping. On-screen and saved reports preserve the criteria, cutoff,
  normalisation dose, gamma cap, and effective search step fraction.
  Check the original settings if earlier reports had rounded labels
  or omitted the search step. Each run saves a separate image directory
  and a matching PDF by comparison identifier. Update scripts that used
  patient-based names. Set the image directory in the server configuration.
  Regenerate any report interrupted by a plotting failure.
  Demo Data now downloads [Zenodo record 25195154](https://doi.org/10.5281/zenodo.25195154)
  with the current gamma settings. Existing files stay intact. The app
  translates the unedited settings from record 4579973 in memory.
  Migrate edited settings using the
  [recovery checklist](https://docs.pymedphys.com/en/latest/users/ref/lib/rechecking.html).
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880),
  [#2818](https://github.com/pymedphys/pymedphys/pull/2818),
  [#2857](https://github.com/pymedphys/pymedphys/pull/2857)

- `pymedphys.interpolate.interp` with `bounds_error=True` raises `ValueError` for out-of-bounds coordinates in batches where a NaN previously hid them. Use `bounds_error=False` to receive the fill value for out-of-bounds points. [PR #2816](https://github.com/pymedphys/pymedphys/pull/2816)
- `pymedphys.Delivery.to_dicom` writes different Cumulative Meterset Weights and jaw and leaf positions for some templates, leaves the Cumulative Dose Reference Coefficients of control points after the first empty, and raises `ValueError` for a template beam that does not define exactly one ASYMY and one MLCX device and no other limiting device, or whose Final Cumulative Meterset Weight is not a positive, finite number of at least `sys.float_info.min` (about 2.2e-308); see "RT Plans written by `Delivery.to_dicom`" above. [PR #2616](https://github.com/pymedphys/pymedphys/pull/2616)
- The private `pymedphys._mosaiq.sessions` helpers return different sessions for some sites; see "Mosaiq treatment sessions follow Mosaiq's rule" above. Session numbers count one site's sessions, so they differ from the Treatment Chart's per-patient numbers when several sites are treated in the same visit. [PR #2430](https://github.com/pymedphys/pymedphys/pull/2430)
- The private `pymedphys._mosaiq.sessions.mean_session_offset_for_site` counts
  complete zero offsets in the mean. It returns (0, 0, 0) instead of `None`
  if all complete offsets are zero and skips records with any missing
  translation. See "Mosaiq mean session offsets include zero offsets" above.
  [PR #2823](https://github.com/pymedphys/pymedphys/pull/2823)
- `pymedphys gui` now serves only the computer that runs it. It listens on `127.0.0.1` instead of every network interface, and accepts the WebSocket connections that run the apps only when they are addressed to `localhost` or `127.0.0.1`, which protects those connections against DNS rebinding. To serve other computers, for example from a department server, pass the address to listen on with the new `--address` option, such as `pymedphys gui --address 0.0.0.0`. The apps have no login and handle patient data, so anyone who can reach that address and port can use them, over unencrypted HTTP. The GUI also turns off Streamlit's usage statistics. It passes these settings to Streamlit on the command line, so they override Streamlit's configuration files and environment variables: a `server.address` set there no longer takes effect; use `--address` instead. See [Graphical apps](https://docs.pymedphys.com/en/latest/users/ref/cli/gui.html). [PR #2166](https://github.com/pymedphys/pymedphys/pull/2166), [PR #2167](https://github.com/pymedphys/pymedphys/pull/2167)
- `pymedphys[mosaiq]` no longer installs attrs, scikit-learn, SQLAlchemy, or toml. Install `pymedphys[trf,mosaiq]` to identify TRF files against Mosaiq, and `pymedphys[user]` for everything else. [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)
- PyMedPhys 0.42.0 drops the `comparables`, `dev`, `docs`, `doctests`, and
  `propagate` extras. Install `flashgamma` separately if you used
  `comparables`. Install `pymedphys[tests]` to run the test suite. Contributors
  get linters, type checkers, and documentation tools with `uv sync` in a
  source checkout. These tools moved to development dependency groups. [PR #1961](https://github.com/pymedphys/pymedphys/pull/1961), [PR #2009](https://github.com/pymedphys/pymedphys/pull/2009), [PR #2013](https://github.com/pymedphys/pymedphys/pull/2013), [PR #2138](https://github.com/pymedphys/pymedphys/pull/2138), [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)
- A plain install now needs only `tomlkit`. The base package drops
  `setuptools` and `typing-extensions`, and `user` and `all` drop direct
  requirements for `anyio`, `dicompyler-core`, `packaging`, and
  `trio-asyncio`. Declare any packages your own applications use, even
  when another dependency still installs them. [PR #2138](https://github.com/pymedphys/pymedphys/pull/2138), [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)
- `pymedphys.gamma` takes two named grids and two criteria. The six-argument call raises `TypeError`. The result is a `GammaGrid` in the reference layout, or a tuple for lists of criteria. Use `result.values` for NumPy operations. Nine options have new names and `quiet` is removed. The search order and step rounding can change pass counts even at the default step. [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661), [PR #2865](https://github.com/pymedphys/pymedphys/pull/2865)
- `metersetmap.calculate` and `Delivery.metersetmap` use physical leaf edges. The array and grid APIs require one width per leaf pair and compatible positive spacing. Splitting an interval with delivered MU across angle groups raises `ValueError`. Recheck maps made with mixed widths and comparisons of split deliveries. [PR #2864](https://github.com/pymedphys/pymedphys/pull/2864)
- The three `interp_linear_*` functions now reject invalid shapes, unsupported dtypes, and invalid known coordinates before the compiled calculation. Previously these could give incorrect values or read past an array. Use ascending coordinates that convert losslessly to float64, with finite positive spacings, which can vary. The high-level `interp` requires even spacing and now checks array shapes even with `skip_checks=True`. [PR #2873](https://github.com/pymedphys/pymedphys/pull/2873)
- `depth_dose` and `profile` now sample named positions. Pass one-dimensional vectors of finite real distances in mm. Masked positions and Boolean flags that could previously lose their meaning during conversion now raise an error. The samples keep the requested order and a one-point result has shape `()`. [PR #2875](https://github.com/pymedphys/pymedphys/pull/2875)
- Each MetersetMap report requires a single positive number for each criterion. Use Python for lists. The app passes the `[gamma]` table of its configuration to `pymedphys.gamma` as written, so the table must use the option names of this release. In an existing `config.toml`, rename `dose_percent_threshold` to `dose_criterion_percent`, `distance_mm_threshold` to `distance_criterion_mm`, `lower_percent_dose_cutoff` to `lower_dose_cutoff_percent`, and `max_gamma` to `gamma_cap`; replace `local_gamma = true` with `normalisation = "local"` and `local_gamma = false` with `normalisation = "global"`; and delete `quiet`. The table under "`pymedphys.gamma` takes two grids and returns a `GammaGrid`" above lists every renamed option. [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661), [PR #2872](https://github.com/pymedphys/pymedphys/pull/2872)
- `pymedphys.gamma` results can change for reference doses stored as float32, float16, or extended precision, which are now calculated in float64, and it raises `TypeError` for doses of complex, object, or text values, which v0.41.0 accepted for a complex reference dose and, with the SciPy interpolator, for such evaluation doses, and `ValueError` for infinite doses; see "Gamma is calculated in float64 whatever the dtype of either dose" above. [PR #2848](https://github.com/pymedphys/pymedphys/pull/2848)
- `pymedphys.gamma` results change for evaluation grids with a single-value axis, such as single-slice evaluation doses; see "Gamma with single-slice evaluation doses" above. The earlier values depended on the coordinate origin and could be several times too high. The default interpolator now accepts such grids instead of raising `ValueError`. [PR #2126](https://github.com/pymedphys/pymedphys/pull/2126)
- `pymedphys.interpolate.interp`, `interp_linear_1d`, `interp_linear_2d`, and `interp_linear_3d`, and `pymedphys.gamma` with its default interpolator, return different values on axes whose cells differ in width, including axes that are evenly spaced only within the tolerances of `numpy.allclose` and axes made to be evenly spaced whose stored coordinates are rounded; on float32 axes, and integer axes with a coordinate of the axes or of the points beyond `2**53` in magnitude, that v0.41.0 passed to its compiled interpolator as they were, through `gamma`, `interp` with `skip_checks=True`, and the `interp_linear_*` functions; and at extreme scales. The earlier values were wrong, and on unevenly spaced axes without limit. Beside NaN or infinite values, interpolation now ignores corners with zero weight. Resolve masks before constructing grids and supply only finite evaluation doses to gamma. `interp` now raises `ValueError` for an axis whose spacing overflows float64, and `gamma`, with either interpolator, for such an evaluation axis. Which results to recalculate, the bound `E` on the change on axes that pass the even-spacing test, and its exceptions are given in "Linear interpolation on axes whose spacing varies" above. [PR #2850](https://github.com/pymedphys/pymedphys/pull/2850)
- `pymedphys.gamma` results change for calls that list several distance criteria, and for calls that list several criteria with `skip_once_passed=True`; see "Gamma for lists of criteria" above. A list call now returns what separate calls return. [PR #2657](https://github.com/pymedphys/pymedphys/pull/2657)
- With the default normalisation in 0.41.0, one reference NaN could make every gamma value NaN. Supplying `global_normalisation=100` for a reference of `[NaN, 100, 100]` and matching finite doses of 100 gave `[NaN, 0, 0]`. Evaluation NaNs affected nearby points. Now `pymedphys.gamma` raises `ValueError` for reference NaNs unless `exclude_nan_reference=True`. Infinite doses and evaluation NaNs always raise `ValueError`. [PR #2119](https://github.com/pymedphys/pymedphys/pull/2119), [PR #2124](https://github.com/pymedphys/pymedphys/pull/2124)
- `pymedphys.gamma` raises `ValueError` for a `gamma_cap` of 1 or less, which could turn failures into passes, and for a non-positive or non-finite normalisation dose, including the default for an all-zero reference. Local normalisation at an analysed point with zero dose also raises `ValueError`. Raise the cutoff to exclude these points. [PR #2119](https://github.com/pymedphys/pymedphys/pull/2119)
- PyMedPhys now requires Python 3.12 or later; v0.41.0 supported Python 3.10 to 3.12. Upgrade Python to 3.12 or later before upgrading PyMedPhys, or keep v0.41.0 on Python 3.10 or 3.11. Python 3.11 reaches end of life in October 2027, and NumPy 2.5 and SciPy 1.18 already require Python 3.12. [PR #2098](https://github.com/pymedphys/pymedphys/pull/2098), [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408)
- PyMedPhys now requires NumPy 2.0 or later and pandas 2.2.2 or later; v0.41.0 required NumPy 1.26 or later and pandas 1.0 or later. Upgrade both before upgrading PyMedPhys, or keep v0.41.0 with NumPy 1. NumPy 1.26.4, released in February 2024, was the last NumPy 1 release; the current releases of SciPy, contourpy, pylibjpeg-openjpeg, and tifffile require NumPy 2; and pandas 2.2.2 is the first pandas release that works with NumPy 2. [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408)
- `pymedphys.data_path` and `pymedphys.zip_data_paths` now reject
  empty, absolute, drive-qualified, and parent paths with `ValueError`.
  Use a relative cache name such as `nested/data.zip`. A separate
  `extract_directory` may still point outside the cache.
  `pymedphys.zenodo_data_paths` checks the record name, every file key,
  and ZIP extraction names before writing, even for a subset. Check the
  full listing for non-text keys, backslashes, empty components, trailing
  spaces or periods, and Windows-reserved names. Give each file a distinct
  destination after case folding and Unicode normalisation. Keep other
  files out of ZIP extraction directories and avoid collisions with cache
  locks or extraction markers. A Zenodo catalogue larger than 8 MiB is
  refused. Ask the record owner to correct the names or
  provide a smaller listing. Use a trusted cache directory without links.
  [PR #2756](https://github.com/pymedphys/pymedphys/pull/2756),
  [PR #2801](https://github.com/pymedphys/pymedphys/pull/2801),
  [PR #2740](https://github.com/pymedphys/pymedphys/pull/2740)
- `pymedphys.data_path`, `pymedphys.zip_data_paths`, and
  `pymedphys.zenodo_data_paths` now raise `NoHashFound` before downloading a
  file without a recorded hash when `check_hash=True` (the default). Downloads
  no longer add hashes to the installed package's `hashes.json`. For custom
  data, pass a maintained hash manifest through `hash_filepath` to
  `data_path` or `zip_data_paths`, or explicitly pass `check_hash=False` to
  accept unverified data. Four download aliases without recorded hashes have
  been removed: `RD.TBB_water_feet_first.dcm`, `RD.TBC_water_feet_first.dcm`,
  `dicomorient_doses_only.zip`, and `plan-tel-monaco-upgrade.zip`. Calls using
  these aliases must supply `url=` as well as a hash manifest or the explicit
  opt-out.
  [PR #2092](https://github.com/pymedphys/pymedphys/pull/2092)
- The `user` extra no longer installs `anthropic` or lists `trio` as a direct dependency. Both are now in a new `ai` extra, with `httpx2`. Only the experimental Mosaiq chat app in the GUI needs them; install them with `pip install "pymedphys[user,ai]"`. The app sends questions and query results to Anthropic's API, so it is now opt-in. Without the extra the rest of the GUI still loads, and the chat app says how to install it; before, a missing AI package stopped the whole GUI from loading. The `all` extra includes the `ai` packages. `anthropic` is no longer pinned to 0.29.0. [PR #1961](https://github.com/pymedphys/pymedphys/pull/1961), [PR #2091](https://github.com/pymedphys/pymedphys/pull/2091)
- The `all`, `dicom`, `tests`, and `user` extras and the `docs` dependency group require `pydicom>=3.0.2`. Update any older pin. In 0.41.0, extras that used pydicom required `>=2.0.0`. PyMedPhys uses `dcmwrite(..., enforce_file_format=True)` introduced in pydicom 3.0. The patch release 3.0.2 fixes CVE-2026-32711, a path traversal flaw when reading DICOMDIR files in 3.0.0 and 3.0.1. [PR #2067](https://github.com/pymedphys/pymedphys/pull/2067), [PR #2195](https://github.com/pymedphys/pymedphys/pull/2195)
- Pinnacle RTPLAN, RTDOSE, and RTSTRUCT exports now raise `MissingCTImageError` when the plan has no primary CT image. RTPLAN and RTDOSE exports raise `MissingTrialBeamsError` when the trial has no beams, and rebuilding either object raises `MissingBeamDoseError` when any beam dose file is empty or zero-filled. Previously a plan without a primary CT image or a trial without beams was logged and skipped, and `pymedphys pinnacle export` went on with its other exports; it now stops at the first of these failures. The exceptions are not yet exported from `pymedphys.pinnacle`; they are defined in the private module `pymedphys._pinnacle.pinnacle_exceptions`. Code that must continue a batch export past these failures needs to catch them. [PR #1960](https://github.com/pymedphys/pymedphys/pull/1960), [PR #2057](https://github.com/pymedphys/pymedphys/pull/2057)
- The `url` argument of `pymedphys.data_path` and `pymedphys.zip_data_paths`
  now accepts only `http`, `https`, and `file` URLs and raises `ValueError` for
  any other scheme. Previously every scheme that `urllib` supports, including
  `ftp`, was passed through unchecked.
  [PR #2034](https://github.com/pymedphys/pymedphys/pull/2034)
- **Configuration encoding.** PyMedPhys reads UTF-8 with an optional
  byte-order mark at every redirect and at the destination. In a legacy
  Windows-1252 file, a lone `F4` raises `UnicodeDecodeError`, while
  `C2 A3` silently changes `Â£` to `£`. Mosaiq setup writes UTF-8 to the
  selected file. Experimental pseudonymisation writes UTF-8 to the
  per-user file. Both lock updates and replace the file after writing a
  complete copy, so simultaneous saves retain unrelated settings. Allow
  Mosaiq setup to create lock files beside every redirect and the final
  file. Both tools need permission to replace their destination. Use
  symbolic links or TOML redirects instead of multiple hard links.
  [PR #2827](https://github.com/pymedphys/pymedphys/pull/2827)
- A relative `redirect` in `~/.pymedphys/config.toml` is now resolved against
  the directory of the config file that contains it. Previously it was
  resolved against the directory PyMedPhys was started from, so the same
  configuration could find different files. A configuration that relied on
  the old behaviour can stop loading, or load a different file, after
  upgrading. To migrate, make the `redirect` an absolute path, or rewrite it
  relative to the config file that contains it.
  [PR #2094](https://github.com/pymedphys/pymedphys/pull/2094)
- The wheel and sdist no longer include the built HTML documentation, which v0.41.0 bundled under `pymedphys/docs/_build/html` and which made up most of its 7.5 MB wheel. The documentation remains at <https://docs.pymedphys.com/en/latest/>. [PR #1961](https://github.com/pymedphys/pymedphys/pull/1961), [PR #2060](https://github.com/pymedphys/pymedphys/pull/2060)
- RT Dose conversion returns ascending patient `(z, y, x)` axes with the dose reordered to match. Its shape or index order can differ from `pixel_array`; index and plot dose/gamma with the returned axes. [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- Gamma and interpolation reject invalid axis structures, including when interpolation uses `skip_checks=True`. Evaluation grids with a single-value axis are searched directly; see [PR #2126](https://github.com/pymedphys/pymedphys/pull/2126). [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- The private `xyz_axes_from_dataset` option for IEC patient coordinates (`'patient'`, `'IEC patient'` or `'p'`) now raises `NotImplementedError`, because its previous output was incorrect. [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- For decubitus grids, the private `get_dose_grid_structure_mask` returns
  `(slices, rows, columns)` instead of `(slices, columns, rows)`, and
  `DicomDose.coords` returns `(3, slices, rows, columns)` instead of
  `(3, slices, columns, rows)`, matching `pixel_array`.
  [PR #2110](https://github.com/pymedphys/pymedphys/pull/2110)
- Experimental pseudonymisation now writes Person Name values within DICOM's limit of 64 characters per component group (PS3.5 Table 6.2-1). Previously the family, given, and middle names were each replaced with a hash of about 40 characters, even when empty, so every pseudonymised name was about 126 characters long and pydicom warned about it. Each non-empty name is now the first 20 characters of the same hash, and empty names stay empty. A retained name prefix or suffix is cut to the room left in the 64 characters. Pseudonymised names therefore differ from those written by earlier versions. To link earlier output to new output, truncate each of its family, given, and middle names to 20 characters, and treat the hash an empty name produced as empty. This applies to `pymedphys.experimental.pseudonymisation`, the `pymedphys experimental dicom pseudonymise` command, and the DICOM Pseudonymisation app. [PR #1944](https://github.com/pymedphys/pymedphys/pull/1944)
- `pymedphys dicom listen` stores objects whose Patient ID contains `% / \ : * ? " < > |` or a control character in a folder with those characters encoded, for example `AB%2F123` for the Patient ID `AB/123`, which earlier versions stored in the nested folders `AB/123`. Objects stored before upgrading stay where they are, so move them, or allow for both layouts, if your workflow finds a patient's files by folder name. [PR #2152](https://github.com/pymedphys/pymedphys/pull/2152)
- On Linux and macOS, `pymedphys icom listen` now names the archive folder of a patient whose ID or name contains a double quote with `%22` in its place, for example `123456_SMITH, JOHN %22JACK%22`, so later deliveries for such a patient go to a new folder. Earlier versions kept the double quote, which Windows does not allow. [PR #2154](https://github.com/pymedphys/pymedphys/pull/2154)
- **iCOM archive access.** On POSIX systems `pymedphys icom listen` now
  creates compressed patient archives with mode `0600` and requests
  `0700` for new archive folders. In 0.41.0 other local users could
  have access through the process defaults. Before upgrading, use one
  recording account per archive root or give each account a separate
  root. A second account may be unable to save deliveries in a private
  folder. Check access for each reader. Review permissions on existing archives,
  directories, and the live capture separately. If an archive name is a
  symbolic link, check `archive_path_collision` for the new recording.
  [PR #2768](https://github.com/pymedphys/pymedphys/pull/2768)
- iCOM now reads 10-byte fields. The listener archives deliveries and patient
  names it previously missed, and `pymedphys.Delivery.from_icom` returns
  previously missing angles. The listener sets aside records with unreadable
  or inconsistent Patient IDs of any length and preserves distinct records
  that share an archive path. See "iCOM fields 10 bytes long" above.
  [PR #2826](https://github.com/pymedphys/pymedphys/pull/2826)

### New features and enhancements

- New `pymedphys.Grid` pairs an array with named dimensions and their coordinates. Call `transpose` with dimension names to move each coordinate vector with its values, and use `with_coordinate_system` to declare the coordinate system of an unlabelled grid. Supply the names in array order. On a square plane, swapping two names can still pass the shape check. The grid holds a read-only view of the supplied NumPy array, so later writes to that array are visible. Prepare masked data before construction. Sequences of timestamps or durations use one kind and unit, and numeric ticks need an explicit temporal dtype. The [reference](https://docs.pymedphys.com/en/latest/users/ref/lib/grid.html) explains input conversion and copying. [PR #2847](https://github.com/pymedphys/pymedphys/pull/2847)
- Select points by name with `grid.isel(z=2)`. The selected position stays in `grid.fixed_coords` until explicitly removed with `drop_fixed("z")`. Use `sel(z=2.5)` for an exact position or `sel(z=3, method="nearest", tolerance=0.5)` for a nearby sample. Inspect `bounds`, `spacing` and `is_uniform` by name. Use `ascending()` to reverse descending dimensions, `reorder_like(other)` to align the same samples by name and `with_values(array)` for a derived quantity. Use `sample` for individual points, `interp` for combinations of coordinates or `resample_like(other)` for another grid's sampling and order. All three use linear interpolation within the source bounds. Exact points and planes keep their finite values beside missing neighbours. The grid methods `interp` and `resample_like` retain the input dtype for exact subsets and reject mixed requests that would round an exact integer sample. [PR #2863](https://github.com/pymedphys/pymedphys/pull/2863), [PR #2866](https://github.com/pymedphys/pymedphys/pull/2866), [PR #2868](https://github.com/pymedphys/pymedphys/pull/2868)
- Use `min`, `max`, `mean`, `std` and `sum` on the entire grid or along named dimensions. They skip NaNs with a warning by default. Pass `skipna=True` to skip them silently or `skipna=False` to propagate them. `min_point()` and `max_point()` retain the sample's location and metadata. [PR #2867](https://github.com/pymedphys/pymedphys/pull/2867)
- Use `coords_known`, `coord_known` (one vector), and `coords_interp` in `pymedphys.interpolate`. Positional order and `axes_known`, `axis_known`, and `axes_interp` are retained in 0.42. The dimension-specific functions take real coordinate arrays convertible exactly to float64, including float32 and representable integers. Values and paired points require native Boolean, integer, float32, or float64 arrays. Resolve masks and complex data explicitly. For large coordinates such as `2**53 + 1`, use `np.array([int(v) - origin for v in vector], dtype=float)` with the same integer origin for both vectors on that dimension. Converting first can move an outside point onto the endpoint. Supplying both spellings for one argument raises `TypeError`. [PR #2873](https://github.com/pymedphys/pymedphys/pull/2873)
- `pymedphys.dicom.dose_grid(dataset)` returns a `DoseGrid` in ascending patient z, y, and x, keeping a single slice as a dimension. Read `dose_units`, `dose_type`, and `summation_type` independently. Relative values retain their scale. Use `storage_order=True` to recover the pixel layout. `zyx_and_dose_from_dataset` still returns writable arrays. Out-of-bounds interpolation errors now name the dimension and its limits. [PR #2863](https://github.com/pymedphys/pymedphys/pull/2863)
- Imported relative doses keep their original scale. Use `dose.relative_to(70)` on a grid in Gy to map 70 Gy to 1.0 and record the reference. Gamma rejects comparisons of such a grid with an imported relative dose of unknown scale. Explicitly normalised grids need compatible source units. Matching fractions can conceal differences in absolute dose. [PR #2869](https://github.com/pymedphys/pymedphys/pull/2869)
- `pymedphys.metersetmap.calculate_grid` and `Delivery.metersetmap_grid` keep jaw and MLC coordinates with the map. Set `spacing` in mm and pass the grid to `pymedphys.metersetmap.display`. For a single cell supply the width with `spacing` when displaying a grid. The existing `grid_resolution` argument still works. An explicit sequence of angles gives a tuple in the requested order. [PR #2864](https://github.com/pymedphys/pymedphys/pull/2864), [PR #2874](https://github.com/pymedphys/pymedphys/pull/2874)
- New `pymedphys.coordinate_systems` converts positions between the "DICOM patient", "IEC patient", and "IEC fixed" coordinate systems: `convert_points` converts points, and `transform` gives the 4 by 4 matrix of a conversion. A conversion between "IEC fixed" and either patient system takes a `PatientSetup`, which holds the Patient Position (one of the eight recumbent head first and feet first positions), the isocentre, and the patient support, table top eccentric, table top pitch, and table top roll angles. Those conversions support a Table Top Eccentric Angle of zero or a whole number of turns, and refuse other values. Points are a NumPy array (an `ndarray`, a `memmap`, or a `MaskedArray` of either with nothing masked), or a list or a tuple of real numbers (Python's `int` and `float`, and NumPy's integer and floating-point scalars), of NumPy arrays, or of such lists or tuples, each of these types itself, not a subclass. Anything else is refused: find which of its values give each point's x, y, and z in mm, by name for a structured array or a DataFrame, whose fields or columns may be stored in another order, deal with any masked or missing values, and give them in that order, as floats or as a NumPy array of floats; convert values such as pydicom's `DSfloat`, in mm, with `float()`. `PatientSetup` takes the isocentre as a list, a tuple, or a pydicom `MultiValue`, or as a NumPy array, each itself, not a subclass, read by position as x, y, and z, so an Isocenter Position read with pydicom's default float values is taken as it is; any other sequence, such as a named tuple, a `sqlite3.Row`, or psycopg2's `DictRow`, which may hold its values in another order, and an `ndarray` subclass or a masked array of one, whose values may be in other units, are refused, with the isocentre's form of the advice for points. By the module's convention, the two patient systems share the origin of "DICOM patient". A conversion between "IEC fixed" and either patient system is for isocentric equipment in the nominal pose, with the patient's axes along the table top's as the Patient Position says (a patient turned relative to the table top by other angles, such as on a pitched or rolled fixation device, is not covered), and takes the setup's isocentre to the origin of "IEC fixed", so the points and the isocentre must be in the same patient frame. The [reference page](https://docs.pymedphys.com/en/latest/users/ref/lib/coordinate-systems.html) gives each definition and its source in DICOM PS3.3, shows how to convert data in a patient frame centred elsewhere, and lists the points that DICOM's text does not settle, with how far each was checked against IEC 61217:2011, which defines the IEC systems. [PR #2845](https://github.com/pymedphys/pymedphys/pull/2845)
- **[Privacy]** Set `PYMEDPHYS_REDACT_TRF_PATHS=1` to omit patient-bearing file paths from TRF-to-CSV conversion progress logs. The default preserves local file-identifying diagnostics for clinical operators. [PR #2642](https://github.com/pymedphys/pymedphys/pull/2642)
- The experimental Mosaiq to CSV app asks for the Mosaiq server's hostname, port, database and site name when no Mosaiq site is configured, instead of failing. After the first successful connection it can save these settings, but not the credentials, to the `config.toml` that PyMedPhys reads, following any `redirect`; settings that fail to connect stay editable in the app. Sites configured in `config.toml` now connect to their `database` entry, which defaults to `MOSAIQ`, and each site's login prompt names its hostname, port and database, so sites that share an alias keep separate logins. [PR #1975](https://github.com/pymedphys/pymedphys/pull/1975)
- **[Security]** Experimental iCOM and iView apps now keep cached
  data and file lists within a browser session. Start a new session
  after replacing an export. Allow memory for separate copies when
  several people use the apps at once.
  [PR #2702](https://github.com/pymedphys/pymedphys/pull/2702),
  [PR #2781](https://github.com/pymedphys/pymedphys/pull/2781)
- **[Privacy]** The Monaco plan picker could reuse an earlier name
  after an export changed. Each session now checks the record on
  every selection. Verify the identity against the source before
  using a plan after replacing an export.
  [PR #2774](https://github.com/pymedphys/pymedphys/pull/2774)
- **[Security]** MOSAIQ Claude Chat keeps user-entered keys and
  clients in the current session. A configured server key still
  applies to everyone. Allow for separate connection pools when several
  sessions use that key. Restart shared servers and rotate keys that
  may have been shared before upgrading.
  [PR #2769](https://github.com/pymedphys/pymedphys/pull/2769)
- **[Privacy]** The MOSAIQ SQL agent behind Claude Chat no longer prints
  prompts, model responses, or SQL results to standard output. Console
  logs kept from 0.41.0 can hold patient data, so store or delete them
  accordingly. [PR #2651](https://github.com/pymedphys/pymedphys/pull/2651)
- **Shared Streamlit servers.** The Mosaiq login form and Claude Chat keep
  sessions on one server further apart. Several chats can run at the same
  time, and their database queries take turns. Chat transcripts have names of their own. The experimental iView
  Explorer opens database tables again.
  [PR #2892](https://github.com/pymedphys/pymedphys/pull/2892)
- **[Security]** DICOM Pseudonymisation offers a numbered download
  button for each successful part. ZIP names now include a random
  preparation identifier. Save all parts before refreshing and check
  their contents before sharing them.
  [PR #2795](https://github.com/pymedphys/pymedphys/pull/2795)
- A reusable gamma benchmark in `examples/gamma_benchmark` compares PyMedPhys versions and branches, or the SciPy and PyMedPhys interpolators in one checkout. Saved workload plans cover grid size, above-cutoff fraction, search settings and resource budgets, with numerical verification and illustrated offline reports. Follow the [comparison guide](https://docs.pymedphys.com/en/latest/contrib/info/gamma-benchmark.html) to prepare a study and run it when ready to measure. [PR #2183](https://github.com/pymedphys/pymedphys/pull/2183)
- Use `exclude_nan_reference=True` in `pymedphys.gamma` for unmeasured reference points represented by NaN. They are excluded from the default normalisation and counts, and their results remain NaN. For missing evaluation points, crop to a valid region or use the measurement as the reference where appropriate. [PR #2124](https://github.com/pymedphys/pymedphys/pull/2124)
- New `pymedphys.gamma_pass_counts` counts the analysed reference points of a gamma array and those that pass (gamma at most 1), and new `pymedphys.gamma_percent_passed` gives the passing points as a percentage of the analysed points. A result from `pymedphys.gamma` carries these counts already; the functions apply the same counting rules to any other gamma array, such as the part of `result.values` within a region of interest. Both leave out the NaN points that were not analysed and any masked values of a masked array. `gamma_pass_counts` returns a `pymedphys.GammaPassCounts` holding `passed`, `analysed`, and `percent_passed`; report the counts with a percentage wherever the number of analysed points could be small. Both count positive infinity as an analysed point that failed. A negative unmasked gamma value raises `ValueError`. A result, a tuple of results, or a mapping raises `TypeError`. Pass the array for the comparison you want to count. When no point was analysed the counts are zero, and asking for the percentage raises `ValueError`. Gamma from other software, or from earlier versions of `pymedphys.gamma`, can be NaN at analysed points, which the counts would leave out; recalculate such gamma with `pymedphys.gamma` first. They replace a private helper that counted only gamma below 1 and divided by zero when there were no points. [PR #2120](https://github.com/pymedphys/pymedphys/pull/2120), [PR #2127](https://github.com/pymedphys/pymedphys/pull/2127), [PR #2658](https://github.com/pymedphys/pymedphys/pull/2658), [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661)
- The MetersetMap app reports the numbers of passing and analysed points with its gamma pass rate, and titles its gamma plots with the normalisation that was used; the titles said "Local Gamma" whatever the configuration. The `[gamma]` table of its configuration takes the option names of `pymedphys.gamma`, and its advanced-mode controls are labelled to match. A configuration file written for an earlier version needs the options in that table renamed; see “(Potentially) breaking changes”. The gamma how-to guides report each pass rate with its counts. [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661)
- MetersetMap reports distinguish eligible and analysed points, label capped values, and omit the mean and maximum when early stopping can leave upper bounds for passing points. [PR #2872](https://github.com/pymedphys/pymedphys/pull/2872)
- The 1D gamma tutorial now downloads its two dose profiles once, checks their contents, and reuses them for offline runs. The files are stored in the PyMedPhys data cache. [PR #2856](https://github.com/pymedphys/pymedphys/pull/2856)
- `pymedphys.gamma` accepts an integer seed or `numpy.random.Generator` as `random_state` for `random_subset`. By default it draws from NumPy's global random state. Only an explicit integer seed is stored for replay. [PR #2120](https://github.com/pymedphys/pymedphys/pull/2120), [PR #2859](https://github.com/pymedphys/pymedphys/pull/2859), [PR #2865](https://github.com/pymedphys/pymedphys/pull/2865)
- PyMedPhys now supports Python 3.13 and 3.14, and CI tests Python 3.12 to 3.14. v0.41.0 required Python 3.12 or earlier. [PR #2098](https://github.com/pymedphys/pymedphys/pull/2098), [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408)
- The interpolation comparison notebook compares PyMedPhys with SciPy's `RegularGridInterpolator`, and the documentation dependencies no longer include EconForge's `interpolation`. The reference page keeps the earlier benchmark image, labelled as a historical result, and links to the executable comparison. [PR #2098](https://github.com/pymedphys/pymedphys/pull/2098)
- New documentation page,
  [DICOM de-identification](https://docs.pymedphys.com/en/latest/users/background/dicom-deidentification.html),
  explaining de-identification, pseudonymisation, and anonymisation, what a
  DICOM conformance claim does and does not establish, and the known
  limitations of `pymedphys.dicom.anonymise` and experimental
  pseudonymisation. Neither tool implements a DICOM confidentiality profile:
  for example, `anonymise` leaves UIDs unchanged, and experimental
  pseudonymisation hashes UIDs without a secret key.
  [PR #2061](https://github.com/pymedphys/pymedphys/pull/2061)
- Data downloads (`pymedphys.data_path`, `pymedphys.zip_data_paths`) now time
  out after 60 seconds without data, and are written to a temporary file that
  is moved into place only once complete, so an interrupted download no longer
  leaves a truncated file in the cache. Network errors, timeouts, and transient
  HTTP statuses (408, 425, 429, and 5xx) are retried; other HTTP errors such as
  404 are raised at once instead of after 21 seconds of retries.
  [PR #2042](https://github.com/pymedphys/pymedphys/pull/2042)
- The `PYMEDPHYS_DATA_DIR` environment variable overrides the location of the
  downloaded data cache, which defaults to `~/.pymedphys/data`.
  For a new cache directory PyMedPhys requests mode 0700 on POSIX.
  Check permissions on existing caches and, for shared use, create the
  directory with the appropriate permissions before the first download.
  [PR #2042](https://github.com/pymedphys/pymedphys/pull/2042),
  [PR #2722](https://github.com/pymedphys/pymedphys/pull/2722)
- `pymedphys --version` prints the installed version. Previously the option
  was not recognised and the help text was printed instead.
  [PR #2060](https://github.com/pymedphys/pymedphys/pull/2060)
- **[Privacy]** Experimental pseudonymisation omits missing clinical input paths from `FileNotFoundError` messages, avoiding disclosure of patient-bearing filenames through exception reporting. [PR #2644](https://github.com/pymedphys/pymedphys/pull/2644)
- **[Security]** Experimental pseudonymisation now warns about its security
  limitations. It hashes UIDs and some numeric values without a secret key,
  so anyone who holds the original UIDs can re-link records, and anyone can
  recover small-range values such as patient weight from the output alone by
  hashing every plausible value; it shifts every patient's dates by the same
  offset; and its output keeps the original file preamble and the original SOP
  Instance UID in the File Meta Information.
  `pymedphys.experimental.pseudonymisation.pseudonymise`,
  `get_default_pseudonymisation_keywords`, and
  `is_valid_strategy_for_keywords` emit a `PseudonymisationLimitationWarning`
  (a `UserWarning`); `pymedphys experimental dicom pseudonymise` prints the
  notice on standard error; and the DICOM Pseudonymisation app shows it as a
  banner. This is not a deprecation: neither legacy tool will be deprecated
  until a replacement is released. Until then, both are changed only to stop
  them disclosing identifying information or to prevent harm to data, and
  their other defects are documented rather than fixed. See
  [DICOM de-identification](https://docs.pymedphys.com/en/latest/users/background/dicom-deidentification.html).
  [PR #2065](https://github.com/pymedphys/pymedphys/pull/2065), [PR #2105](https://github.com/pymedphys/pymedphys/pull/2105)
- **[Security]** `pymedphys.dicom.anonymise` now warns about its limitations.
  It replaces only a list of attributes; its default list keeps every UID and
  most RT attributes, such as plan, structure set, ROI, and beam labels and
  names; it does not rebuild the file preamble or File Meta Information; and
  `pymedphys dicom anonymise` names its output files after the original SOP
  Instance UID. `pymedphys.dicom.anonymise` emits an
  `AnonymisationLimitationWarning` (a `UserWarning`), and the command prints
  the notice on standard error. The docstrings and help text no longer claim
  that output file names contain no identifying information or that
  `is_anonymised_*` confirms anonymisation, and they state which files and
  attributes are processed. This is not a deprecation.
  [PR #2078](https://github.com/pymedphys/pymedphys/pull/2078), [PR #2086](https://github.com/pymedphys/pymedphys/pull/2086)
- The new experimental DICOM RT viewer displays CT with an RT
  Structure Set and optionally RT Dose. Select a slice, adjust the
  window level and width, or toggle individual structures. Run
  `streamlit run` on `pymedphys/_experimental/dicomrtvisualisation/visualise.py`
  in the installed package. The viewer requires conventional
  MONOCHROME2 CT in HU and excludes stored padding from limits and
  hover values. Recheck earlier displays against the original units
  and padding range. Unreadable or unsupported CT slices stop the
  display. If dose loading fails, the CT remains visible without an
  overlay. Check file access and the attributes named in the message.
  Loading errors omit filenames and decoder text. The entered paths
  remain visible. Keep them out of shared screenshots.
  [PR #1885](https://github.com/pymedphys/pymedphys/pull/1885),
  [#1907](https://github.com/pymedphys/pymedphys/pull/1907),
  [#2754](https://github.com/pymedphys/pymedphys/pull/2754)

### Head & neck DVH constraint library

- Added ``pymedphys._constraints.head_neck_dvh``: a head & neck DVH
  constraint library with per-number sourced OAR limits for conventional
  and SBRT fractionations (QUANTEC 2010, AAPM TG-101, UK SABR 2022),
  BED/EQD2 helpers, plan checking that reports hard, soft, incomplete and
  not-evaluated outcomes (an unevaluated check never passes), the QUANTEC
  paired-parotid rule, and a nominal prescription-level re-irradiation
  EQD2 comparison under stated assumptions. Published source roles
  (mandatory, optimal, suggested) are reported separately from the local
  hard/soft grading. [PR #2033](https://github.com/pymedphys/pymedphys/pull/2033)

### Gamma performance

The following measurements describe an earlier optimisation. Re-run
the controlled comparison for the integrated candidate. Runtime depends
on grid layout, repeated dose values, and interpolation backend.

Gamma avoids repeated coordinate copies and interpolator setup. The
[completed workstation audit](https://docs.pymedphys.com/en/latest/contrib/info/gamma-uncertainty-workstation/index.html)
measured 22–26% lower warmed runtime with the PyMedPhys interpolator on two
synthetic SABR-like and prostate/nodal volumes, with unchanged numerical results.
The report includes absolute comparisons with SciPy, runtime-model limitations
and a [reproducible two-hour workflow](https://docs.pymedphys.com/en/latest/contrib/info/gamma-performance-study.html).
[PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)

### Bug fixes

- **[Security]** The mock Mosaiq SQL Server backup restore helper now passes the administrator password to Docker through environment-variable forwarding rather than embedding its value in `docker run` process arguments. This prevents exposure of the password through process command-line listings and logs; Docker still receives it as an environment variable. [PR #2631](https://github.com/pymedphys/pymedphys/pull/2631)

- **[Security]** The `pymedphys` command line no longer retries a subcommand
  after its handler raises an internal `TypeError`. Previously, a command that
  had already written or deleted a file could run a second time after this
  error. The original error now propagates after one invocation. One-argument
  handlers still reject unknown options; two-argument handlers still receive
  the remaining options. [PR #2649](https://github.com/pymedphys/pymedphys/pull/2649)

- **[Security]** Data downloads now reject negative, malformed, or repeated
  `Content-Length` declarations, and responses containing both `Content-Length`
  and `Transfer-Encoding` (even with blank field values). If the transport
  returns more bytes than declared, the excess is refused before writing it.
  These failures leave an existing cached file unchanged.
  [PR #2621](https://github.com/pymedphys/pymedphys/pull/2621)
- With pydicom's `DS_numpy(True)`, `depth_dose`, `profile`, and CT
  extension now accept the same head-first supine orientation as with
  the default reader. The six direction cosines must still match exactly.
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)
- The MetersetMap app now writes the points that gamma did not analyse, such as those below the lower dose cutoff, as pixel value 0 in its saved `gamma.png` on every platform. Gamma is NaN at these points, and the app converted NaN to an integer pixel value, which C does not define, so the value could differ between platforms, and NumPy raised `RuntimeWarning: invalid value encountered in cast`. Images written on x86-64 Linux are unchanged, because the conversion already gave 0 there; where it gave another value, those pixels change to 0. A pixel value of 0 in `gamma.png` marks either a point that was not analysed or a gamma below 2/255 (about 0.008); the gamma plot in the report leaves the points that were not analysed blank. [PR #2656](https://github.com/pymedphys/pymedphys/pull/2656)
- `pymedphys.Delivery.from_dicom` now reads RT Plans in which later control points leave out a beam limiting device whose positions do not change, as the DICOM standard specifies (PS3.3 C.8.8.14). For example, a beam with fixed Y jaws and moving MLC leaves lists the jaws only at its first control point. Such plans raised `ValueError: Expected exactly one item per control point for a given collimator`, and the MetersetMap app stopped with this error. Each device now keeps the positions from the last control point that listed it. A control point whose list of devices is empty, or that leaves out a device and lists one the beam does not define, still raises `ValueError`. Participating beams require precisely the supported ASYMY and MLCX devices. An extra jaw can clip the recorded aperture and is refused even when every position is present. [PR #2614](https://github.com/pymedphys/pymedphys/pull/2614)

- **[Privacy]** `convert_patient_name` now states the expected name format without copying malformed patient-name values into exceptions. [PR #2641](https://github.com/pymedphys/pymedphys/pull/2641)
- `pymedphys.interpolate.interp` now interpolates a query with fewer points than dimensions, such as the dose at a single point of a 3D grid. Its input check read the i-th point where it meant the i-th coordinate, so it raised `IndexError` for one point in 2D or 3D, two points in 3D, `axes_interp` with fewer grid points than dimensions, and an empty query. Interpolating with `skip_checks=True`, or three or more points, was not affected. An empty query now returns an empty array, and the `ValueError` for a `points_interp` that is not two-dimensional names the expected shape, (n, d). **With bounds checks enabled, an out-of-bounds coordinate now raises `ValueError` in a batch containing NaN.** Earlier releases could return the fill value for the out-of-bounds point. [PR #2816](https://github.com/pymedphys/pymedphys/pull/2816)

- The mock Mosaiq database preserves CSV text containing NUL characters across supported pandas versions. SQL Server reconstructs each NUL between parameterised text fragments, so pymssql can insert the complete value without truncating its query. This restores the database integration tests and the experimental chat app's CSV database-fill action with pandas 3.1. [PR #2511](https://github.com/pymedphys/pymedphys/pull/2511)

- `pymedphys._mosaiq.sessions.cluster_sessions` no longer drops whole days and fractions of a second from its `interval`, and handles one or no treatments. `sessions_for_site` and the session offset helpers return no sessions, and a mean offset of `None`, for a site with no treatments, where they raised `IndexError`. `sessions_for_site`, `session_offsets_for_site` and `mean_session_offset_for_site` take the session interval as an argument, defaulting to the department setting from the new `session_interval_for_site`, which raises `ValueError` when a site's treatments come from departments with different settings. `session_offsets_for_site` searches for each session's offset from no earlier than the previous session's last treatment, so a session no longer takes the previous session's offset, and compares offset times to the second rather than to the minute. Session clustering no longer uses scikit-learn. [PR #2430](https://github.com/pymedphys/pymedphys/pull/2430)

- `pymedphys trf detect` works again. Since the TRF decoder began reading each file's row layout from its header, in v0.40.0, the command has failed with `TypeError` before decoding anything. It now prints the header, any item parts that have no column name, and which of the known row layouts fit the file's table, and exits with an error when none do. An item part with no name does not hide the layouts that fit, so the command can show when a file from a newer linac software version needs only a new column name. [PR #2155](https://github.com/pymedphys/pymedphys/pull/2155)

- When PyMedPhys needs an optional dependency that is not installed, its error now names the extra that provides it and a command that works. It used to suggest the smallest extra whose list contained the name the code imported the package under, which was usually wrong: `pymedphys.gamma` suggested `[icom]`, which installs only NumPy, so the next missing package failed straight after, and `pymedphys gui` suggested `[cli]`. It now suggests `user`, which has the dependencies of every feature except the AI app, or `ai` or `tests` for a package only one of those has; for a development tool, it says to run `uv sync` in a source checkout. The command is quoted, so shells such as zsh do not expand the brackets, and it pins the installed release; a development version is told to install the extra from its source checkout instead of from PyPI. The error's `name` is now the missing package. `pymedphys gui` gives the same message when Streamlit is missing, instead of failing in the Streamlit subprocess. The [installation guide](https://docs.pymedphys.com/en/latest/users/get-started/installation-options.html) now explains these messages, and a new contributor page, *Lazy imports and optional dependencies*, describes how optional imports work and the rules for adding them. [PR #2143](https://github.com/pymedphys/pymedphys/pull/2143), [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)
- `inspect`, doctest, and `hasattr` checks of dunder attributes such as `__wrapped__` no longer raise `ModuleNotFoundError` on PyMedPhys modules when an optional dependency is missing; the attribute is reported as absent. Using the missing package still raises `ModuleNotFoundError` with the install instructions. The Mosaiq mock database modules now import `pandas` and `pymssql` only when used, so they can be imported without the `user` extra. [PR #2143](https://github.com/pymedphys/pymedphys/pull/2143)
- Reading a Monaco file, or an iCOM file watched by the iCOM observer, now raises the error from opening the file when it cannot be opened, for example `FileNotFoundError`. The helper that opens these files without locking them replaced that error with `UnboundLocalError`. On Windows with pywin32 installed, a missing file was already reported by pywin32 before this point. [PR #2135](https://github.com/pymedphys/pymedphys/pull/2135)
- `pymedphys.gamma` accepts evaluation axes of which some are read-only arrays and others writable, for example a read-only view of a pandas 3 column, or an axis from a read-only memory-mapped file, beside one made with `np.linspace`. In two and three dimensions with the PyMedPhys interpolator, the default, such a call raised Numba's `TypingError`, whose message includes `No implementation of function Function(<class 'enumerate'>)`. Numba types a read-only array apart from a writable one, and the interpolation code needed every axis to have one type. `pymedphys.interpolate.interp` with `skip_checks=True`, `interp_linear_2d`, and `interp_linear_3d` raised the same error for a tuple of such axes, and now accept a tuple of axes that differ in being read-only or in memory layout, such as a strided view beside a contiguous array. Lists mixing read-only and writable axes also work. Results for calls that worked before are unchanged. [PR #2839](https://github.com/pymedphys/pymedphys/pull/2839)
- `pymedphys.gamma` no longer prints a `--- Logging error ---` traceback on every call when INFO logging is enabled. Its dose-threshold message formatted the threshold arrays as single numbers, which NumPy 2 rejects. A memory budget of `None` (`memory_budget_bytes`, named `ram_available` in v0.41.0) now means the default budget; `ram_available=None` raised `TypeError` when a reference point lay outside the evaluation grid. [PR #2125](https://github.com/pymedphys/pymedphys/pull/2125)
- The experimental iView/iCOM alignment utility again makes iCOM gantry and collimator angles continuous where they cross ±180° when used with pandas 3. It adjusted the angles in place in arrays that pandas 3 makes read-only, so it raised `ValueError: assignment destination is read-only`; it now works on a copy and leaves its input unchanged. [PR #2107](https://github.com/pymedphys/pymedphys/pull/2107)
- `pymedphys.electronfactors.plot_model` and the experimental Electrons app work with pandas 3. They called `Series.ravel`, which pandas 3 removed, so with pandas 3 they failed when given DataFrame columns, as the app does. [PR #2107](https://github.com/pymedphys/pymedphys/pull/2107)
- With pydicom 3, `pymedphys dicom listen` now stores objects received
  with the Explicit VR Big Endian transfer syntax, which it accepts by
  default. Previously, writing the file with pydicom 3 raised an error,
  so the sender received a failure status. The listener also no longer
  logs three pydicom deprecation warnings for every object it receives.
  [PR #2106](https://github.com/pymedphys/pymedphys/pull/2106)
- `pymedphys dicom listen` encodes directory separators, control
  characters, and other unsafe characters in the identifiers it uses
  for storage. Previously, some values could cause writes outside
  storage. Check the layout with `pymedphys dicom listen --help`.
  The listener now refuses series directories resolving outside storage,
  linked conflict folders, and final symlinks. It writes a temporary file
  before installing each object without replacement. On POSIX, check hard
  link support and access to new owner-only files. On Windows, check the
  folder permissions. At a given destination, matching datasets with the
  same known native byte order keep the existing file and its encoding.
  For example, an explicit VR little-endian retransmission preserves
  the original implicit VR little-endian file.
  In 0.41.0 with pydicom 2.4.4, identical pixel bytes in opposite byte
  orders could lead to one file replacing another even when they represented
  different doses.
  Recheck affected receipts against the originals. The listener now
  retains the second object as a conflict. It does the same when a dataset
  has decoded text with characters that its character set lacks, because two
  different texts could look the same. Values kept as bytes are compared as
  bytes. Check for reused instance UIDs
  across destinations separately. It refuses a duplicate if the file's media
  storage SOP class or instance UID is missing or inconsistent.
  Inspect the `orphan` directory before retrying a conflict. Each retry
  can add another copy. Check for temporary files after an interruption.
  Keep the storage tree private and stable during transfers.
  [PR #2152](https://github.com/pymedphys/pymedphys/pull/2152),
  [PR #2742](https://github.com/pymedphys/pymedphys/pull/2742),
  [PR #2744](https://github.com/pymedphys/pymedphys/pull/2744),
  [PR #2763](https://github.com/pymedphys/pymedphys/pull/2763),
  [PR #2764](https://github.com/pymedphys/pymedphys/pull/2764)
- The DICOM listener now sleeps between foreground checks while its
  background server handles requests. Previously the idle loop could
  occupy a CPU core. Start the listener as before.
  [PR #2708](https://github.com/pymedphys/pymedphys/pull/2708)
- The DICOM sender now attempts to release each established connection
  even after failed checks, reads, or sends. Earlier objects may have
  arrived. Check the receiver before retrying a batch. If release also
  fails, Python callers still receive the original transfer error.
  [PR #2712](https://github.com/pymedphys/pymedphys/pull/2712),
  [PR #2759](https://github.com/pymedphys/pymedphys/pull/2759)
- **DICOM transfer diagnostics.** The send and listen commands leave an
  object's identifiers and other values out of their logs, including
  messages from pydicom and pynetdicom. The sender identifies each object
  by its position in the input. An unsuccessful status is now a warning,
  so it shows by default. Use `--verbose` before `dicom` to see successful
  transfers too. Protect earlier logs and review all logs before sharing.
  Python code that uses the transfer classes still receives pynetdicom's
  messages, and other systems can record identifiers.
  [PR #2762](https://github.com/pymedphys/pymedphys/pull/2762)
- DICOM Explorer now stops with a generic upload error. Its server
  warning gives only the exception class. Check earlier screenshots
  and logs for filenames and decoder messages before sharing them.
  The file picker and successfully read headers still show details.
  An upload without a Patient ID or Patient's Name attribute, or with
  more than one Patient ID, also stops with this error.
  [PR #2785](https://github.com/pymedphys/pymedphys/pull/2785),
  [PR #2911](https://github.com/pymedphys/pymedphys/pull/2911)
- `pymedphys icom listen` no longer stops recording when it cannot save a delivery to its patient archive. Previously the error ended the connection to the linac, and the listener waited 15 minutes before reconnecting, so nothing from that linac was recorded in that time. On Windows this happened after every delivery for a patient whose ID or name contains a double quote, which Windows does not allow in folder names. The listener now writes a double quote in the archive folder's name as `%22`, and logs any delivery it cannot archive and keeps recording. [PR #2154](https://github.com/pymedphys/pymedphys/pull/2154)
- **[Security]** `pymedphys pinnacle export` given a TAR archive now checks the whole archive before extracting anything, and refuses it if any member is a link or special file, or would be extracted outside its temporary extraction directory, such as a `../` path. Pinnacle archives contain only files and directories. Previously, on Python 3.13 and earlier, such a member was written wherever it pointed. A leading `/` on a member name is stripped, so the member is extracted inside the directory. The members are then extracted with tarfile's `data` filter, which relies on a Python with CPython's June 2025 tarfile security fixes (3.12.11, 3.13.4, or later, or a distribution build that includes them); refusing links does not depend on those fixes. A regression test imports an original Pinnacle 16.0 TAR from Zenodo and checks its DICOM export against the reference plan and dose. [PR #2098](https://github.com/pymedphys/pymedphys/pull/2098), [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408)
- PyMedPhys now works with NumPy 2. v0.41.0 allowed NumPy 2 to be installed, but several functions could fail under it: Pinnacle DICOM export called `ndarray.tostring()`, which NumPy 2 removed; building a structure mask on a dose grid called `int()` on a one-element array, which NumPy 2 rejects; `pymedphys.electronfactors.parameterise_insert` passed a one-element array as SciPy's basin-hopping temperature and step size, which fails under NumPy 2.4 and later; and delivery, MetersetMap, dose, and mock-profile helpers called `np.array(..., copy=False)`, which NumPy 2 rejects whenever a copy is needed, for example for list input. `Delivery.to_dicom` now writes gantry and beam limiting device rotation directions as plain strings rather than NumPy strings, which NumPy 2 prints as `np.str_('NONE')` when a dataset is displayed. Converting delivery gantry and collimator angles to DICOM also no longer replaces negative angles in a NumPy array passed in. [PR #2097](https://github.com/pymedphys/pymedphys/pull/2097)
- `pymedphys.zip_data_paths` now extracts an archive into the data cache again when the downloaded archive has changed since it was extracted, or when an extracted file is missing or has the wrong size. Previously, files already extracted were never refreshed, so they could keep stale or incomplete contents. Archives extracted by earlier versions are extracted again on first use. Edits that leave a file the same size are not detected. A caller-specified `extract_directory` still only gains missing files, so edits there are kept. [PR #2092](https://github.com/pymedphys/pymedphys/pull/2092)
- Processes that share the data cache, such as parallel test workers, can
  now call `pymedphys.data_path` and `pymedphys.zip_data_paths` for the same
  file at the same time. Previously they could each download or repair it,
  which fails on Windows when another process has the file open, and could
  read or return files that another process was still extracting.
  `data_path` now holds an exclusive lock, on a hidden file beside each
  cached file, while it checks, downloads, or repairs that file; a valid file
  is never modified, so the returned path stays safe to use.
  `zip_data_paths` also holds a lock, beside the archive's extraction
  directory, from checking or downloading the archive until its extraction
  is complete, including when the caller extracts into its own directory.
  The operating system releases each lock when the process ends, so neither
  can be left stale.
  [PR #2099](https://github.com/pymedphys/pymedphys/pull/2099)
- A `redirect` in `~/.pymedphys/config.toml` that leads back to a file already
  read, including itself, now raises `ValueError` instead of hanging every
  command and GUI app that reads the configuration.
  [PR #2094](https://github.com/pymedphys/pymedphys/pull/2094)
- Importing `pymedphys.experimental.pinnacle` no longer changes the names of
  public Pinnacle classes and `export_cli`. This restores class signatures
  and members in the API documentation while retaining legacy deprecation
  warnings, which now name the legacy import path alongside its replacement.
  The deprecated `pymedphys experimental pinnacle export` command calls the
  public `export_cli` directly, so it emits only its existing deprecation
  warning.
  [PR #2059](https://github.com/pymedphys/pymedphys/pull/2059)
- The experimental `pymedphys.experimental.pseudonymisation.pseudonymise`
  now leaves `PatientSex` unchanged, as documented. Previously it replaced the
  value with a hash, which is not a valid value for this attribute, so outputs
  from earlier versions differ in `PatientSex`.
  [PR #2050](https://github.com/pymedphys/pymedphys/pull/2050)
- **[Security]** Explicit application logging and progress output in legacy
  DICOM anonymisation and experimental pseudonymisation now exclude DICOM
  values and file paths. Previously the `pymedphys dicom anonymise` and
  `pymedphys experimental dicom pseudonymise` commands printed every input and
  output path (output file names contain the original SOP Instance UID),
  directory runs logged the path and error message of each failed file and
  the paths of all successful files, the pseudonymisation Streamlit app printed
  the failing file's name and error, and `pymedphys.dicom.anonymise` logged the
  value being replaced when no replacement was defined for its value
  representation. The commands now print only the number of files written
  on standard output, and failures are logged by file number and exception
  type. A failed command prints a one-line error naming only the exception
  type and exits with status 1, instead of a traceback whose messages could
  contain a path or a value, and the app reports any failed file by its
  number and exception type. pydicom issues each of its warnings as a Python
  warning and logs it through the `pydicom` logger, and these messages can
  quote values (for example a malformed time during pseudonymisation) or name
  the file being read. While the commands and the app run, each such log
  record, including those of loggers below `pydicom` such as its pixel
  decoders, is replaced by a fixed summary; a report of an invalid value keeps
  only its VR, as in `Invalid value for VR TM: <value not shown>.`. Each
  warning is shown as Python's warning filters decide, with a fixed summary in
  place of its message and `<pydicom>:0` in place of its location, so a run
  can print such a line on standard error besides the log record. The
  redaction applies only in the thread running the command or the app's
  pseudonymisation, and only while it runs, so other apps in the same process
  see pydicom's warnings unchanged. The library
  functions still raise exceptions unchanged and pass pydicom's messages
  through unchanged.
  [PR #2062](https://github.com/pymedphys/pymedphys/pull/2062), [PR #2082](https://github.com/pymedphys/pymedphys/pull/2082), [PR #2221](https://github.com/pymedphys/pymedphys/pull/2221)
- `pymedphys gui --port` now takes effect. Previously the port was ignored and
  the GUI always used Streamlit's default port. A port that is not an integer
  is now rejected.
  [PR #2080](https://github.com/pymedphys/pymedphys/pull/2080)
- Pinnacle RTDOSE export stops if any beam grid is missing, empty, zero-filled, or truncated, including when RTPLAN is omitted. [PR #1960](https://github.com/pymedphys/pymedphys/pull/1960), [PR #2057](https://github.com/pymedphys/pymedphys/pull/2057)
- Pinnacle RTPLAN, RTDOSE, and RTSTRUCT exports no longer fail with a `KeyError` when the plan has no `ToolType`; Manufacturer's Model Name is then left empty. RTPLAN and RTSTRUCT exports now write Manufacturer's Model Name, which a misspelt attribute name had left out of them. [PR #1956](https://github.com/pymedphys/pymedphys/pull/1956)
- PyMedPhys now works with pydicom 3. With pydicom 3, v0.41.0 failed in code that called the removed `pydicom.read_file` and `pydicom.write_file`, including the `pymedphys dicom adjust-machine-name`, `adjust-RED`, `adjust-RED-by-structure-name`, `merge-contours`, `listen`, and `send` commands, Pinnacle image export, and DICOM input in the MetersetMap app. Datasets that PyMedPhys constructs now declare a Transfer Syntax UID, defaulting to Implicit VR Little Endian, because pydicom 3 needs one to decode pixel data and uses it to choose the encoding when writing. `pymedphys.dicom.zyx_and_dose_from_dataset` no longer overwrites a dataset's Transfer Syntax UID with Implicit VR Little Endian; it sets one only when none is present. [PR #1959](https://github.com/pymedphys/pymedphys/pull/1959), [PR #1964](https://github.com/pymedphys/pymedphys/pull/1964)
- RT Dose conversion accepts rounded cardinal orientations and valid single-slice files, and rejects inconsistent geometry. See the illustrated guide above. [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- Gamma handles descending evaluation axes, uses the SciPy interpolator for unevenly spaced evaluation axes, and bounds its search so disjoint-grid comparisons terminate. [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- The experimental Sum Coincident DICOM Doses app, and `sum_doses_in_datasets`, which it uses, check corresponding voxel positions before adding raw arrays. They reject grids whose voxel centres differ by more than 0.1 mm and sum those within it without resampling; above 0.01 mm the app shows a warning. [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- For decubitus RT Dose grids, whose pixel rows run along x, the private
  `get_dose_grid_structure_mask`, `find_dose_within_structure` and
  `create_dvh` in `pymedphys._dicom.dose`, and `DicomDose.coords` in
  `pymedphys._dicom.collection`, now follow the pixel array's
  `(slice, row, column)` order. Previously they treated rows as y and columns
  as x: rectangular grids received a transposed mask, so
  `find_dose_within_structure` raised `IndexError`, and square grids selected
  the voxels at transposed row and column indices, which can lie anywhere in
  the slice. Supine and prone results are unchanged.
  [PR #2110](https://github.com/pymedphys/pymedphys/pull/2110)
- The private `get_dose_grid_structure_mask` in `pymedphys._dicom.dose`
  applies each contour to the dose slice at its own z. Previously a structure
  whose contours were not listed in ascending z raised `ValueError`, even when
  every contour lay on a dose slice. `find_dose_within_structure` and
  `create_dvh` also accept single-slice RT Dose files, which previously raised
  `IndexError`. Two contours on one slice, or contours beyond the dose grid, now
  raise `ValueError` with the check's own message instead of a NumPy broadcast
  error or `IndexError`.
  [PR #2111](https://github.com/pymedphys/pymedphys/pull/2111)

- `Delivery.to_dicom` supports one fixed-angle field. For multiple
  candidates, template spacing is circular. The matching tolerance is
  half the minimum separation less 0.1°, capped at 3°. Check the MU and
  energy of each exported beam.
  [PR #2615](https://github.com/pymedphys/pymedphys/pull/2615)

- **iCOM sequence checks.** The iCOM listener now keeps just the last
  accepted message from each IP address for sequence checks. In 0.41.0
  it kept every message, so this history kept growing in memory. It still
  collects the whole active delivery separately. Existing archives need
  no conversion. Restart `pymedphys icom listen` after upgrading, between
  deliveries and once the last one has been archived. Stopping the
  listener during a delivery loses the part of that delivery held in
  memory, as it also did in 0.41.0.
  [PR #2713](https://github.com/pymedphys/pymedphys/pull/2713)

- **[Privacy]** `get_file_within_data_zip()` no longer prints matching archive
  paths when it finds zero or multiple files. Those paths can include patient
  identifiers.
  [PR #2623](https://github.com/pymedphys/pymedphys/pull/2623)

- The Pinnacle CLI now removes its temporary copy of the contents of a
  TAR archive when listing or export finishes, including on errors.
  Protect the temporary directory and check for files left by earlier
  versions or interrupted processes.
  [PR #2775](https://github.com/pymedphys/pymedphys/pull/2775)

### iCOM listener buffering and closed connections

While waiting for the first complete timestamp, `pymedphys icom listen`
now keeps at most 25 bytes between reads. A long stream without a
timestamp previously kept growing in memory. A header split across
reads still reaches the listener intact. If data arrive but no messages
are written, check the source and connection. Once a complete header
arrives, the listener still keeps the whole message until the next header.
[PR #2709](https://github.com/pymedphys/pymedphys/pull/2709)

A remote closure of an iCOM connection raises `ConnectionError` and closes
the local socket. The command-line listener then uses its existing delayed
reconnection path. A closed connection no longer leaves the receive loop
running continuously without new data.
[PR #2707](https://github.com/pymedphys/pymedphys/pull/2707)

The iCOM listener now sets the ten-second socket timeout before
connecting and closes the socket if setup fails. If connection attempts
time out, check the linac address and network route. The command-line
listener waits fifteen minutes before retrying a failed connection.
[PR #2718](https://github.com/pymedphys/pymedphys/pull/2718)

### Oversized DICOM contours

Contour merging and structure-coordinate extraction now decode oversized Contour
Data stored as UN in Explicit VR files. This fixes failures in
`pymedphys.dicom.merge_contours`, `pymedphys dicom merge-contours`, and the shared
structure reader used by dose masks. Malformed encoded coordinates raise an error
without disclosing their values. File transfer syntaxes are preserved.
[Issue #2008](https://github.com/pymedphys/pymedphys/issues/2008)
[PR #2480](https://github.com/pymedphys/pymedphys/pull/2480)

### TRF archive integrity

TRF indexing now checks the archived logfile checksum before removing an incoming
duplicate when Python runs with `-O`. A checksum mismatch raises the
existing error and preserves the incoming logfile.
[PR #2394](https://github.com/pymedphys/pymedphys/pull/2394)

TRF directory conversion treats brackets in the input folder name
literally. If you previously used such a folder, check which logfiles
you converted and repeat the conversion if it selected a sibling folder.
Both conversion methods finish writing the header and table before
replacing the CSV files individually. Use a private, writable folder
with room for both temporary files. Run one conversion at a time. If
replacement fails, repeat it and check both outputs. New and replaced
CSV files and the logfile index use owner-only permissions on POSIX.
Check permissions on earlier files and Windows directory access rules.
[PR #2777](https://github.com/pymedphys/pymedphys/pull/2777),
[PR #2779](https://github.com/pymedphys/pymedphys/pull/2779),
[PR #2741](https://github.com/pymedphys/pymedphys/pull/2741)

TRF indexing now saves logfiles that match a Mosaiq record. In 0.41.0 it
stopped with a `TypeError` at the first match, before updating the index
or moving the logfile. Check the `to_be_indexed` folder for logfiles left
behind. Indexing also treats brackets in the data folder's name
literally. Previously it could miss every logfile in a folder such as
`site[1]`, or remove a duplicate from a folder such as `site1`.
[PR #2893](https://github.com/pymedphys/pymedphys/pull/2893)

TRF indexing checks that paths in imported indexes resolve inside the
configured `indexed` folder before checking duplicates. Correct outside
paths or links and retry. New records encode separators and percent signs
in centre names. For example, `Site/North` uses `Site%2FNorth` as one
folder. Check scripts that depend on the old layout. Existing files stay
where they are. Before indexing, check for older centres with literal
percent escapes. Indexing stops if a destination is already occupied
or a folder redirects the new file. Check both copies and the index
before retrying. Use one indexer at a time.
[PR #2735](https://github.com/pymedphys/pymedphys/pull/2735),
[PR #2743](https://github.com/pymedphys/pymedphys/pull/2743),
[PR #2739](https://github.com/pymedphys/pymedphys/pull/2739)

Diagnostic ZIP extraction now checks the archive destination and each
selected TRF path before writing. Use regular ZIP files in the intake
folder, portable member names, and stable folders only trusted operators
can change. An archive is refused if two TRF names differ only in case,
or if one is also used as a folder. In 0.41.0 a diagnostic ZIP could
replace an archived ZIP or a waiting TRF of the same name. On Linux and
macOS, setting aside a logfile that could not be indexed could replace an
earlier one of the same name. If a different TRF, or any archived ZIP,
already has the name, both files now stay in place and the command stops.
Rename one before retrying. A waiting TRF with the same bytes is skipped
instead. Setting aside a copy of a logfile that is already there deletes
only the incoming copy. Check for unexpected directories,
links, or invalid names if extraction stops. Inspect any files left by
earlier attempts.
[PR #2736](https://github.com/pymedphys/pymedphys/pull/2736),
[PR #2737](https://github.com/pymedphys/pymedphys/pull/2737),
[PR #2893](https://github.com/pymedphys/pymedphys/pull/2893),
[PR #2911](https://github.com/pymedphys/pymedphys/pull/2911)

### DICOM listener CLI defaults to local-only binding

`pymedphys dicom listen` now binds to `127.0.0.1` (the local computer)
instead of `0.0.0.0` (all network interfaces) by default. **Sites receiving
DICOM associations from another computer must explicitly supply `--host`**
with the IP address of a trusted network interface, or `--host 0.0.0.0` to
listen on all interfaces. The DICOM listener does not provide authentication;
restrict network access and do not expose it to the public internet. This
change affects the CLI default, not callers configuring `DicomListener`
directly. [PR #2645](https://github.com/pymedphys/pymedphys/pull/2645)

### Download diagnostics

Download progress now shows a byte count without the source name or URL.
Retry logs give the exception type and any HTTP status. PyMedPhys reports
an unsupported scheme or an incomplete download without repeating the URL.
Missing-hash errors omit the filename and manifest path. Earlier output
could include signed URLs. Review shared logs and replace exposed tokens.
Check exceptions from the network library before sharing them.
[PR #2635](https://github.com/pymedphys/pymedphys/pull/2635),
[PR #2701](https://github.com/pymedphys/pymedphys/pull/2701)

### Mosaiq mock-database credential handling

Mosaiq mock-database connections now construct SQLAlchemy URLs from separate
credential and endpoint fields. Passwords containing reserved URL characters
(such as `@`, `:`, `/`, `#` and `%`) are preserved instead of being parsed as
URL delimiters, avoiding connection failures or unintended destinations.
[PR #2634](https://github.com/pymedphys/pymedphys/pull/2634)

### Removing saved Mosaiq credentials

PyMedPhys now tries to delete both the username and the password from
the operating system keyring, even when deleting the username fails.
If removal reported an error, check both entries in the keyring before
signing in again. A missing entry can still raise an error.
[PR #2715](https://github.com/pymedphys/pymedphys/pull/2715)

### Dependency changes

Use Python 3.12 or later. Install `pymedphys[gamma,dicom]` for DICOM
gamma comparisons. The extras require NumPy 2 or later and SciPy. Gamma
also needs Numba, and DICOM requires pydicom 3.0.2 or later, pynetdicom,
Shapely 2.1 or later, and toml.

- Refresh pinned environments to pick up the updated `certifi` CA bundle.
  It restores unaffected emSign roots removed in 2026.10.18. [PR #2424](https://github.com/pymedphys/pymedphys/pull/2424)
- `pymedphys[user]` remains the recommended install. Use
  `pymedphys[user,ai]` for the experimental Mosaiq chat app.
  `pymedphys[tests]` installs `user`, the optional `text-detection` packages
  where available, and the test tools. `pymedphys[all]` combines `user`,
  `ai`, and `tests`. [PR #2091](https://github.com/pymedphys/pymedphys/pull/2091), [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145), [PR #2362](https://github.com/pymedphys/pymedphys/pull/2362)
- The `user` extra replaces `pylibjpeg-libjpeg` with GDCM for JPEG and
  JPEG-LS decoding. It includes `imagecodecs` for additional frames,
  `pylibjpeg-openjpeg` for JPEG 2000 and HTJ2K, and `pypdfium2` for PDF
  rendering. These dependencies also reach `cli`, `tests`, and `all`.
  Check your platform's wheels when updating pinned environments. [PR #2325](https://github.com/pymedphys/pymedphys/pull/2325), [PR #2331](https://github.com/pymedphys/pymedphys/pull/2331), [PR #2533](https://github.com/pymedphys/pymedphys/pull/2533), [PR #2597](https://github.com/pymedphys/pymedphys/pull/2597)
- The feature extras now each install everything their feature uses, and CI installs each one alone and runs its feature's tests. Before, each lacked packages its own feature needed: for example, `pymedphys[dicom]` could not anonymise because it had no NumPy. Combine them as needed, for example `pymedphys[gamma,dicom]` for gamma on DICOM files.
  - New `gamma`: `pymedphys.gamma`, `pymedphys.gamma_pass_counts`, and `pymedphys.gamma_percent_passed`, with NumPy, Numba, and SciPy.
  - `dicom`: `pymedphys.dicom` and the `pymedphys dicom` commands. It adds NumPy, SciPy, Shapely, and toml to pydicom and pynetdicom.
  - `mosaiq`: `pymedphys.mosaiq` and `Delivery.from_mosaiq`. It adds keyring and NumPy, and drops attrs, scikit-learn, SQLAlchemy, and toml, which only TRF identification, private session clustering, and the test database used.
  - `icom`: `pymedphys icom listen` and `Delivery.from_icom`. It adds toml to NumPy.
  - New `trf`: `pymedphys.trf.read`, `Delivery.from_trf`, and the `trf to-csv` and `trf detect` commands. `pymedphys.trf.identify` and `trf orchestrate` also look up Mosaiq, so they need `pymedphys[trf,mosaiq]`.
  - `cli` now installs what `user` installs, because the command line spans every feature.
  [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)

- The minimum pandas version rises from 1.0.0 to 2.2.2, the first
  release that supports NumPy 2. The Mosaiq mock database loader also
  needs the mixed date parsing that pandas 2 introduced. CI checks both
  pandas 2.2.2 and the locked pandas 3 release. [PR #2107](https://github.com/pymedphys/pymedphys/pull/2107), [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408)
- The `user`, `tests`, and `all` extras now install `xlrd`, which reads the Excel 97-2003 workbook in which AAPM publishes the TG-263 structure names. [PR #2108](https://github.com/pymedphys/pymedphys/pull/2108)
- PyMedPhys no longer uses the pydicom APIs that pydicom 3 deprecates for removal in pydicom 4. It writes files with `enforce_file_format` instead of `write_like_original`, and takes a dataset's encoding from its Transfer Syntax UID or `original_encoding` instead of the `is_implicit_VR` and `is_little_endian` attributes. With pydicom 4, the functions that add a missing Transfer Syntax UID, such as the dose functions in `pymedphys.dicom`, would otherwise have labelled a file read without file meta information as Implicit VR Little Endian whatever its encoding, so the dose in a big endian RT Dose file would have been decoded with the wrong byte order. pydicom 4 is not yet released, so this was checked with pydicom 3.0.2's future behaviour, which imitates it. pynetdicom 3.0 still reads the removed attributes when it sends a dataset that was not read from a file, so passing such a dataset to `DicomSender.send` will need a pynetdicom release that supports pydicom 4. [PR #2106](https://github.com/pymedphys/pymedphys/pull/2106)
- The Windows `pywin32` requirement now includes Python 3.13 and 3.14.
  On Python 3.14, installs that include `user` require `altair>=6` because
  Streamlit imports Altair and 5.5.0 fails to import. On macOS with
  Python 3.14, building `watchdog` 6.0.0 requires Apple's Command Line
  Tools. Check the [installation guide](https://docs.pymedphys.com/en/latest/users/get-started/installation-options.html#macos-with-python-3-14)
  if your installer needs to build it from source. [PR #2098](https://github.com/pymedphys/pymedphys/pull/2098)
- The locked development environment moves from NumPy 1.26 to NumPy 2.5. NumPy 2.0 is now the minimum supported version, as “(Potentially) breaking changes” describes, and CI runs the unit tests with NumPy 2.0.2. [PR #2097](https://github.com/pymedphys/pymedphys/pull/2097), [PR #2114](https://github.com/pymedphys/pymedphys/pull/2114), [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408)
- PyMedPhys now requires Streamlit 1.61 or later for the GUI. Update any 1.34 pin
  before using `pymedphys gui`. The GUI needs the `server.allowedHosts`
  setting introduced in 1.61. The security workflow explicitly ignores
  PYSEC-2025-183, a disputed PyJWT advisory without a fix. [PR #2036](https://github.com/pymedphys/pymedphys/pull/2036), [PR #2039](https://github.com/pymedphys/pymedphys/pull/2039), [PR #2041](https://github.com/pymedphys/pymedphys/pull/2041), [PR #2166](https://github.com/pymedphys/pymedphys/pull/2166)
- The lockfile and exported requirements now select Pillow 13.0.0 with compatible Streamlit 1.66.1, addressing the known Pillow image-processing vulnerabilities. Recreate pinned environments from the updated dependency files. [PR #2447](https://github.com/pymedphys/pymedphys/pull/2447)
- The lockfile and exported requirements now select pyarrow 26.0.1, which
  fixes a critical flaw in its bundled Brotli decoder (CVE-2026-111497).
  Streamlit installs pyarrow. In an existing pip installation of this
  release, run `python -m pip install "pymedphys[user]" "pyarrow>=26.0.1"`
  in the GUI environment, then run `python -m pip check`. This lets pip
  update Streamlit too, since each version accepts only some versions of
  pyarrow.
  [PR #2912](https://github.com/pymedphys/pymedphys/pull/2912)
- The experimental iCom, iView, and DICOM RT viewer apps pass `width="stretch"` to `st.altair_chart` and `st.plotly_chart` instead of `use_container_width=True`, which Streamlit deprecates for removal. Their charts look the same, Streamlit no longer logs a deprecation message for each chart, and the apps keep drawing charts once Streamlit removes the keyword. [PR #2414](https://github.com/pymedphys/pymedphys/pull/2414)
- The `user` and `all` extras now install `plotly`, which draws the experimental DICOM RT viewer. [PR #1885](https://github.com/pymedphys/pymedphys/pull/1885), [PR #2138](https://github.com/pymedphys/pymedphys/pull/2138)
- The documentation and gamma-scaling example environments include the
  setuptools fix for a Windows path escape in legacy wheel installation.
  Refresh both environments from their updated dependency files. [PR #2444](https://github.com/pymedphys/pymedphys/pull/2444)

### News around this release

#### Contributor acknowledgements

We thank [Marchant Van der Walt](https://github.com/kkushsyndrome-stack)
for separating the written forms of DICOM names in MetersetMap and
testing the labels in saved reports.
[PR #2829](https://github.com/pymedphys/pymedphys/pull/2829)

Marchant Van der Walt corrected the central region and symmetry
calculation for experimental beam profiles and tested shifted fields
against known shapes.
[PR #2838](https://github.com/pymedphys/pymedphys/pull/2838)

We thank the contributors whose work came together in
[PR #2880](https://github.com/pymedphys/pymedphys/pull/2880).

- [Jeffrey D. Cooney](https://github.com/jdotc1) separated clinical app
  caches and chat credentials by session, stopped the SQL agent printing
  conversations, tightened Monaco and iView file selection, checked that
  revised records are read, and replaced hand-written download links in the
  DICOM Pseudonymisation app.
  [PR #2651](https://github.com/pymedphys/pymedphys/pull/2651),
  [PR #2702](https://github.com/pymedphys/pymedphys/pull/2702),
  [PR #2769](https://github.com/pymedphys/pymedphys/pull/2769),
  [PR #2771](https://github.com/pymedphys/pymedphys/pull/2771),
  [PR #2772](https://github.com/pymedphys/pymedphys/pull/2772),
  [PR #2773](https://github.com/pymedphys/pymedphys/pull/2773),
  [PR #2781](https://github.com/pymedphys/pymedphys/pull/2781),
  [PR #2792](https://github.com/pymedphys/pymedphys/pull/2792),
  [PR #2793](https://github.com/pymedphys/pymedphys/pull/2793),
  [PR #2795](https://github.com/pymedphys/pymedphys/pull/2795),
  [PR #2803](https://github.com/pymedphys/pymedphys/pull/2803)
- [Vishu](https://github.com/httpsVishu) reported that electron insert
  widths could be too small, and replaced the random search.
  [PR #2527](https://github.com/pymedphys/pymedphys/pull/2527)
- [Jeffrey D. Cooney](https://github.com/jdotc1) kept summed RT Dose
  downloads out of shared static files and uploaded filenames out of
  error messages in the dose summation app.
  [PR #2746](https://github.com/pymedphys/pymedphys/pull/2746),
  [PR #2751](https://github.com/pymedphys/pymedphys/pull/2751)
- [Chen-Yang Su](https://github.com/chenyangsu) corrected gantry angle
  selection across ±180° in MetersetMaps and tested that each period
  of irradiation stays together.
  [PR #2765](https://github.com/pymedphys/pymedphys/pull/2765)
- [Marchant Van der Walt](https://github.com/kkushsyndrome-stack)
  contributed fixes and tests for beam selection and rotation
  ([#2813](https://github.com/pymedphys/pymedphys/pull/2813),
  [#2815](https://github.com/pymedphys/pymedphys/pull/2815),
  [#2843](https://github.com/pymedphys/pymedphys/pull/2843)).
  The MetersetMap contributions cover crossed leaves and jaws and
  tests for unequal leaf widths
  ([#2824](https://github.com/pymedphys/pymedphys/pull/2824),
  [#2825](https://github.com/pymedphys/pymedphys/pull/2825)).
  Other contributions cover contour matching, dose summation, and the RT viewer
  ([#2820](https://github.com/pymedphys/pymedphys/pull/2820),
  [#2828](https://github.com/pymedphys/pymedphys/pull/2828),
  [#2832](https://github.com/pymedphys/pymedphys/pull/2832)),
  MapCHECK coordinates ([#2835](https://github.com/pymedphys/pymedphys/pull/2835)),
  and Pinnacle dose geometry ([#2817](https://github.com/pymedphys/pymedphys/pull/2817)).
  Marchant also supplied [examples of rounded beam entry positions and
  keyhole contours](https://github.com/pymedphys/pymedphys/pull/2880#issuecomment-7765568750)
  and identified errors in CT reconstruction from raw Pinnacle pixels.
  Pinnacle CT export requires the original DICOM images.
  [PR #2819](https://github.com/pymedphys/pymedphys/pull/2819),
  [PR #2880](https://github.com/pymedphys/pymedphys/pull/2880)

[Jeffrey D. Cooney](https://github.com/jdotc1) checked the paths used
when importing TRF indexes and unpacking diagnostic ZIPs, protected
logfile index and CSV writes, and kept directory conversion in the
selected folder.
[PR #2735](https://github.com/pymedphys/pymedphys/pull/2735),
[PR #2736](https://github.com/pymedphys/pymedphys/pull/2736),
[PR #2737](https://github.com/pymedphys/pymedphys/pull/2737),
[PR #2739](https://github.com/pymedphys/pymedphys/pull/2739),
[PR #2741](https://github.com/pymedphys/pymedphys/pull/2741),
[PR #2743](https://github.com/pymedphys/pymedphys/pull/2743),
[PR #2777](https://github.com/pymedphys/pymedphys/pull/2777),
[PR #2779](https://github.com/pymedphys/pymedphys/pull/2779)

We also thank the contributors who made these changes in separate pull requests.

[Jeffrey D. Cooney](https://github.com/jdotc1) protected credentials and
benchmark output, tightened the checks on downloaded files and listings,
and made CI catch missing job results. He also restricted which mentions
can start the Claude job.
[PR #2706](https://github.com/pymedphys/pymedphys/pull/2706),
[PR #2710](https://github.com/pymedphys/pymedphys/pull/2710),
[PR #2711](https://github.com/pymedphys/pymedphys/pull/2711),
[PR #2716](https://github.com/pymedphys/pymedphys/pull/2716),
[PR #2723](https://github.com/pymedphys/pymedphys/pull/2723),
[PR #2725](https://github.com/pymedphys/pymedphys/pull/2725),
[PR #2727](https://github.com/pymedphys/pymedphys/pull/2727),
[PR #2728](https://github.com/pymedphys/pymedphys/pull/2728),
[PR #2729](https://github.com/pymedphys/pymedphys/pull/2729),
[PR #2755](https://github.com/pymedphys/pymedphys/pull/2755)

Jeffrey D. Cooney also checked that Imaging Data Commons listings make
progress and limited the memory used to download each object.
[PR #2730](https://github.com/pymedphys/pymedphys/pull/2730),
[PR #2731](https://github.com/pymedphys/pymedphys/pull/2731)

[Jeffrey D. Cooney](https://github.com/jdotc1) protected download and
upload diagnostics, restricted cache names and permissions, and bounded
remote catalogue and archive reads.
[PR #2701](https://github.com/pymedphys/pymedphys/pull/2701),
[PR #2722](https://github.com/pymedphys/pymedphys/pull/2722),
[PR #2724](https://github.com/pymedphys/pymedphys/pull/2724),
[PR #2726](https://github.com/pymedphys/pymedphys/pull/2726),
[PR #2740](https://github.com/pymedphys/pymedphys/pull/2740),
[PR #2756](https://github.com/pymedphys/pymedphys/pull/2756),
[PR #2801](https://github.com/pymedphys/pymedphys/pull/2801),
[PR #2802](https://github.com/pymedphys/pymedphys/pull/2802)

[Jeffrey D. Cooney](https://github.com/jdotc1) reduced idle listener CPU
use, improved DICOM connection cleanup and storage, protected directory
selection and checks, and made exports and upload errors safer.
[PR #2708](https://github.com/pymedphys/pymedphys/pull/2708),
[PR #2712](https://github.com/pymedphys/pymedphys/pull/2712),
[PR #2744](https://github.com/pymedphys/pymedphys/pull/2744),
[PR #2764](https://github.com/pymedphys/pymedphys/pull/2764),
[PR #2770](https://github.com/pymedphys/pymedphys/pull/2770),
[PR #2776](https://github.com/pymedphys/pymedphys/pull/2776),
[PR #2780](https://github.com/pymedphys/pymedphys/pull/2780),
[PR #2785](https://github.com/pymedphys/pymedphys/pull/2785)

Jeffrey D. Cooney also checked C-ECHO responses, removed filenames
and identifiers from transfer messages, and tested failed sends and
duplicate deliveries.
[PR #2759](https://github.com/pymedphys/pymedphys/pull/2759),
[PR #2761](https://github.com/pymedphys/pymedphys/pull/2761),
[PR #2762](https://github.com/pymedphys/pymedphys/pull/2762),
[PR #2763](https://github.com/pymedphys/pymedphys/pull/2763)

- [Vishu](https://github.com/httpsVishu) made the spline bounds explicit
  for both adjusted fits in `calculate_deformability`. The bounds match
  those SciPy inferred in 0.41.0 from the data and the test point.
  The initial fit already used these bounds. Vishu also reported that
  electron insert widths could be too small, and replaced the random search.
  [PR #2255](https://github.com/pymedphys/pymedphys/pull/2255),
  [PR #2527](https://github.com/pymedphys/pymedphys/pull/2527),
  [PR #2914](https://github.com/pymedphys/pymedphys/pull/2914)
- Jeffrey D. Cooney added checks on the files Pinnacle reads and
  writes when exporting images.
  [PR #2805](https://github.com/pymedphys/pymedphys/pull/2805),
  [#2806](https://github.com/pymedphys/pymedphys/pull/2806)
- [Jeffrey D. Cooney](https://github.com/jdotc1) disabled disk caching in
  the RT viewer and made the dose summation app stop at the first
  patient ID mismatch. The Monaco archive filter now
  ignores case when excluding `*.dcm`, `*.dicom`, and `demographic.*`.
  Check archive contents before sharing them.
  [PR #2745](https://github.com/pymedphys/pymedphys/pull/2745),
  [PR #2747](https://github.com/pymedphys/pymedphys/pull/2747),
  [PR #2748](https://github.com/pymedphys/pymedphys/pull/2748)
- Jeffrey D. Cooney bounded how much of an iCOM stream the listener
  keeps before the first complete timestamp and tested every split
  within the header.
  [PR #2709](https://github.com/pymedphys/pymedphys/pull/2709)
- Jeffrey D. Cooney added a shared reader for compressed iCOM archives
  and tested limits on both individual recordings and selections.
  [PR #2778](https://github.com/pymedphys/pymedphys/pull/2778)
- Jeffrey D. Cooney also checked iView frame paths, limited the size
  of frame XML reads, removed caching of DBF readers, and added checks
  against sharing Monaco names between sessions.
  [PR #2774](https://github.com/pymedphys/pymedphys/pull/2774),
  [PR #2782](https://github.com/pymedphys/pymedphys/pull/2782),
  [PR #2783](https://github.com/pymedphys/pymedphys/pull/2783),
  [PR #2791](https://github.com/pymedphys/pymedphys/pull/2791)
- Jeffrey also limited reuse of Mosaiq connections to the current
  Streamlit session and removed shared caching of query rows in the
  Mosaiq to CSV app. The app also reads a table's column names for each export.
  It could previously show another site's column names after a change of
  connection. Sites still control access to the database.
  [PR #2750](https://github.com/pymedphys/pymedphys/pull/2750),
  [PR #2752](https://github.com/pymedphys/pymedphys/pull/2752)
- Jeffrey D. Cooney limited the size of TRF imports and removed shared
  caching from delivery conversion in MetersetMap.
  [PR #2789](https://github.com/pymedphys/pymedphys/pull/2789),
  [PR #2794](https://github.com/pymedphys/pymedphys/pull/2794)
- [Marchant Van der Walt](https://github.com/kkushsyndrome-stack)
  corrected the width and byte order used to read TomoTherapy BIN data
  and tested the positions of individual leaves.
  [PR #2836](https://github.com/pymedphys/pymedphys/pull/2836)
- Jeffrey made new `~/.pymedphys` directories private on POSIX systems.
  Review existing permissions separately. Diagnostic ZIP copies now skip
  occupied filenames, and the DICOM listener rejects series directories
  that resolve outside the configured storage folder.
  [PR #2683](https://github.com/pymedphys/pymedphys/pull/2683),
  [PR #2738](https://github.com/pymedphys/pymedphys/pull/2738),
  [PR #2742](https://github.com/pymedphys/pymedphys/pull/2742)
- Jeffrey D. Cooney reduced the iCOM listener’s sequence history and
  tested duplicate messages and independent senders.
  [PR #2713](https://github.com/pymedphys/pymedphys/pull/2713)

[Marchant Van der Walt](https://github.com/kkushsyndrome-stack)
made the opt-in Anthropic key check independent of the model and the
length of its reply.
[PR #2833](https://github.com/pymedphys/pymedphys/pull/2833)

Jeffrey D. Cooney restricted access to newly written iCOM archives
and added tests for file and directory permissions.
[PR #2768](https://github.com/pymedphys/pymedphys/pull/2768)

Jeffrey D. Cooney protected the Monaco input tree and ZIP creation
and helped keep filenames and decoder messages out of DICOM RT viewer
loading errors.
[PR #2749](https://github.com/pymedphys/pymedphys/pull/2749),
[#2753](https://github.com/pymedphys/pymedphys/pull/2753),
[#2754](https://github.com/pymedphys/pymedphys/pull/2754)

#### Project news

- [Jeffrey D. Cooney](https://github.com/jdotc1) limited iCOM connection
  attempts, improved Mosaiq credential removal, checked Pinnacle plan
  folders, and arranged cleanup of temporary TAR extracts. He also
  bounded reads of TG-263 workbooks and added regression tests for
  Mosaiq exports, Monaco paths, and pseudonymisation.
  [PR #2718](https://github.com/pymedphys/pymedphys/pull/2718),
  [PR #2715](https://github.com/pymedphys/pymedphys/pull/2715),
  [PR #2775](https://github.com/pymedphys/pymedphys/pull/2775),
  [PR #2804](https://github.com/pymedphys/pymedphys/pull/2804),
  [PR #2808](https://github.com/pymedphys/pymedphys/pull/2808),
  [PR #2810](https://github.com/pymedphys/pymedphys/pull/2810),
  [PR #2704](https://github.com/pymedphys/pymedphys/pull/2704),
  [PR #2705](https://github.com/pymedphys/pymedphys/pull/2705),
  [PR #2717](https://github.com/pymedphys/pymedphys/pull/2717),
  [PR #2719](https://github.com/pymedphys/pymedphys/pull/2719),
  [PR #2720](https://github.com/pymedphys/pymedphys/pull/2720)
- The project overview now links to the gamma stability policy and migration examples for 0.41.0 scripts. Its licence summary identifies the terms covering the bundled code and data. [PR #2855](https://github.com/pymedphys/pymedphys/pull/2855)

- The README and documentation home page share a team roster that lists the
  maintainers, thanks recent contributors, and records earlier contributions.
  [PR #2799](https://github.com/pymedphys/pymedphys/pull/2799), [PR #2033](https://github.com/pymedphys/pymedphys/pull/2033),
  [PR #2854](https://github.com/pymedphys/pymedphys/pull/2854),
  [PR #2883](https://github.com/pymedphys/pymedphys/pull/2883)
- PyMedPhys no longer has a Discourse group. Forum-like conversation and
  collaboration have moved to [GitHub Discussions](https://github.com/pymedphys/pymedphys/discussions).
  [PR #1896](https://github.com/pymedphys/pymedphys/pull/1896)
- PyMedPhys's conda-forge feedstock is archived. Its last release is 0.11.0
  (2019), and it will not receive updates. Install current releases from PyPI
  with pip inside a conda environment; see
  [Installation options](https://docs.pymedphys.com/en/latest/users/get-started/installation-options.html#conda-environments).
  [PR #2073](https://github.com/pymedphys/pymedphys/pull/2073)

### Contributor facing changes

- Grid tests now check public names, explicit meshgrid indexing, and row and column spacing in the planar gamma fixtures. [PR #2876](https://github.com/pymedphys/pymedphys/pull/2876)

- **[Contributor facing only]** PyMedPhys has one written convention for the
  order of coordinates and of array dimensions, and for the words that name
  them, which new code follows. The design note *Coordinates, dimensions, and
  grids* gives its three rules and its vocabulary, with examples that run in the
  documentation build, the public names that still depart from it, and the
  decisions behind it. `AGENTS.md` repeats the rules and the vocabulary for
  coding agents, and `CONTRIBUTING.md` points to the note.
  [PR #2846](https://github.com/pymedphys/pymedphys/pull/2846)
- **[Contributor facing only]** The distribution verifier rejects TAR and wheel
  archives with duplicate or aliased member paths before reading metadata,
  including duplicate TAR entries involving links. This avoids accepting
  archives whose contents depend on which entry a reader selects.
  [PR #2624](https://github.com/pymedphys/pymedphys/pull/2624)

- **[Contributor facing only]** The locked pre-commit environment now uses virtualenv 21.14.13, fixing shell-prompt command execution in generated activation scripts. Recreate affected environments with the updated tool to receive the corrected scripts. [PR #2445](https://github.com/pymedphys/pymedphys/pull/2445)
- **[Contributor facing only]** The MIDI benchmark test for retaining UIDs
  now uses fixed synthetic keys. A random replacement could contain the
  original UID and hide the change the test needs to observe.
  [PR #2881](https://github.com/pymedphys/pymedphys/pull/2881)
- **[Contributor facing only]** UID replacement property tests retain valid and invalid inputs while allowing distinct pairs to shrink to small examples. They now pass the input-generation health checks in Hypothesis 6.170.2 used by dependency-update validation. [PR #2411](https://github.com/pymedphys/pymedphys/pull/2411)
- **[Contributor facing only]** The de-identification tests, including the
  series-numbering run test, use short, resolved temporary paths on Windows
  and compact case names for large residual-search inputs. Nested CLI tests
  collect within their own temporary directories, avoiding races with other
  workers' directory cleanup.
  The electron-factor baseline comparison allows
  floating-point round-off across platforms with a tight absolute tolerance.
  These changes restore portable CI checks while retaining the production
  path limits and numerical baseline. [PR #2308](https://github.com/pymedphys/pymedphys/pull/2308), [PR #2356](https://github.com/pymedphys/pymedphys/pull/2356)
- **[Contributor facing only]** CI and the security scan run no jobs on draft pull requests. Marking a pull request ready for review starts both on its current commit, and converting it back to a draft cancels any run in progress, so work in progress uses no Actions runners. The merge queue still runs every check before a change reaches `main`. [PR #2269](https://github.com/pymedphys/pymedphys/pull/2269)
- **[Contributor facing only]** Merge-queue validation uses the quick Ubuntu/Python 3.14 unit matrix while retaining every integration, database and security check. Main, releases and PRs labelled `full-test` retain the full OS/Python matrix. This avoids repeating all 12 environments immediately before and after each merge; platform failures discovered on main are corrected or reverted there. [PR #2249](https://github.com/pymedphys/pymedphys/pull/2249)
- Tests for the experimental Mosaiq CSV exporter check which tables and
  columns can be queried, how filter values reach the database, and
  what replaces password bytes in the saved CSV. Other tests cover
  Monaco export folders with similar names, saved pseudonymisation
  secrets, and failed batches between successful downloads. These
  tests use synthetic data and require no changes to user workflows.
  [PR #2704](https://github.com/pymedphys/pymedphys/pull/2704),
  [PR #2717](https://github.com/pymedphys/pymedphys/pull/2717),
  [PR #2719](https://github.com/pymedphys/pymedphys/pull/2719),
  [PR #2705](https://github.com/pymedphys/pymedphys/pull/2705),
  [PR #2720](https://github.com/pymedphys/pymedphys/pull/2720)
- **[Contributor facing only]** CI no longer runs on a push to `main`: the merge queue updates `main` to the commit its merge group already tested, and each merge's run had put the full OS/Python matrix's jobs ahead of the next merge group, which then reached the queue's two-hour limit. The full matrix, with every other CI check, runs on `main` each night at 15:37 UTC instead, and anyone with write access can start the same run on any branch from the **Actions** tab. A failure of the nightly or a manual run on `main` opens or comments on the "CI failed on main" issue, and a later run waits for a running nightly or manual run instead of cancelling it. The security scan still runs on each push to `main`, and no time limit changes. [PR #2591](https://github.com/pymedphys/pymedphys/pull/2591)
- **[Contributor facing only]** When a merge group drops out of the queue,
  Merge Queue Cleanup cancels its unfinished CI and security runs. This
  frees runners for groups that GitHub has to rebuild. The cleanup
  credential applies only to the original API request. If a redirect
  requires authentication, check the configured endpoint. Merge groups
  skip change selection and run every required check. PRs still select
  checks from the changed files.
  [PR #2686](https://github.com/pymedphys/pymedphys/pull/2686),
  [PR #2716](https://github.com/pymedphys/pymedphys/pull/2716)
- **[Contributor facing only]** The Imaging Data Commons downloader checks
  the whole series listing before downloading. Duplicate names, names
  longer than 255 UTF-8 bytes, and names that Windows cannot safely store
  stop the download on every platform. It rejects XML listing pages over
  8 MiB and stops when a truncated page lacks a fresh continuation token.
  A rejected listing leaves no new series directory. Check the listing
  and retry that series in the same location. The downloader reads each
  object in 1 MiB chunks and retries incomplete HTTP transfers from the
  beginning. A full disk or another write error stops at once with its
  error number. Allow space for the full series on disk and use a fresh
  destination after a partial download.
  The MIDI-B answer-key tool limits TCIA index pages to 1 MiB, refuses
  symbolic links and junctions at the root and inside received packages,
  and opens SQLite filenames literally. Supply ordinary files in a
  trusted directory.
  [PR #2680](https://github.com/pymedphys/pymedphys/pull/2680),
  [PR #2681](https://github.com/pymedphys/pymedphys/pull/2681),
  [PR #2697](https://github.com/pymedphys/pymedphys/pull/2697),
  [PR #2711](https://github.com/pymedphys/pymedphys/pull/2711),
  [PR #2723](https://github.com/pymedphys/pymedphys/pull/2723),
  [PR #2729](https://github.com/pymedphys/pymedphys/pull/2729),
  [PR #2730](https://github.com/pymedphys/pymedphys/pull/2730),
  [PR #2731](https://github.com/pymedphys/pymedphys/pull/2731)
- **[Contributor facing only]** Run benchmark tools in a private directory
  and keep standard error private. On POSIX, `--private-stdout` applies
  owner-only permissions to new and reused logs. A final symbolic link
  is refused where `O_NOFOLLOW` is supported. A text refusal during import
  or execution prints `Command refused; message withheld.` and returns 1. Investigate
  locally and keep the captured output out of public reports.
  [PR #2727](https://github.com/pymedphys/pymedphys/pull/2727),
  [PR #2728](https://github.com/pymedphys/pymedphys/pull/2728)
- **[Contributor facing only]** Merge-group builds no longer run the de-identification corpus with the `dicom` extra alone or at the NumPy and pandas minimum versions. Those twelve jobs took most of each build's runner time, and the risks they check, a package missing from the extra or a behaviour that differs at the minimum versions, change with dependency inputs, so they now run nightly, on manual runs and releases, with the `full-test` label, and on pull requests that change dependency inputs, CI configuration, `_extras.py`, `_imports/` or `_vendor/`. The Ubuntu/Python 3.14 run still runs every corpus test on every pull request and merge group, and a new static test, run with every unit-test run, fails when DICOM code imports an optional package that neither the `dicom` extra nor the base install provides. The DICOM validation jobs' dicom3tools install now has time limits and three attempts, so a hung package-index download no longer holds the job to its time limit. [PR #2688](https://github.com/pymedphys/pymedphys/pull/2688)
- **[Contributor facing only]** Merge groups no longer run the Windows and macOS tests of the CI tooling in `.github/scripts`; on 23 Nov 2026 a shortage of GitHub's macOS runners left one such job without a runner and dropped a merge group. Pull requests that change the tooling, main's nightly and manual runs, and releases still run them on both platforms, and Ubuntu's tooling tests still run in every merge group. [PR #2689](https://github.com/pymedphys/pymedphys/pull/2689)
- **[Contributor facing only]** The unit tests' `ct-defacing-variants` part builds each of its module's runs on one pytest worker. Its tests move, unchanged, into two classes by the runs they share, and the part runs with `--dist loadscope`, which keeps each class on one worker, so only the defaced run that both classes compare with is built on both; with `worksteal`, both workers could build any of the runs, each taking minutes, which took the part past its 30-minute limit at the NumPy and pandas minimum versions. Every other part keeps `worksteal`, and no time limit changes. [PR #2692](https://github.com/pymedphys/pymedphys/pull/2692)
- **[Contributor facing only]** Each set of extras in a CI job keeps its own PyMedPhys data cache. `setup-project` passes its extras to `cache-data`, whose exact key now ends with them. The key was per job, which every combination of a matrix shares, and an exact hit saves nothing, so a combination that read other files than the first to save, such as the narrow-extras job's `trf`, downloaded them from Zenodo on every run and failed when Zenodo refused the request. The restore prefix is unchanged, so a new key starts from any cache of the same manifest. [PR #2693](https://github.com/pymedphys/pymedphys/pull/2693)
- **[Contributor facing only]** De-identification tests reuse immutable conformance setup and file/table digest caches for ordinary assertions, while mutation and cold-read tests retain fresh inputs. Requirements traceability reuses actual pytest collection, and minimum/latest pydicom coverage can reuse the matching locked Ubuntu/Python 3.14 run with recorded evidence. The synthetic corpus's marker search rules out most forms by the 4-byte runs each published file holds before it scans the file, finding exactly what it found before in about a fifth of the time. The CT defacing and visual-features fixtures that review the same first run of the synthetic collection make it once. All test cases and the existing matrix policy remain in place. [PR #2243](https://github.com/pymedphys/pymedphys/pull/2243), [PR #2403](https://github.com/pymedphys/pymedphys/pull/2403), [PR #2416](https://github.com/pymedphys/pymedphys/pull/2416)
- **[Contributor facing only]** CI runs its larger unit-test suites on two
  workers with bounded numerical thread pools and reports the slowest tests.
  Pull requests select integration components by their inputs, CI reuses the
  frozen dependency environment between commands, and newer main pushes
  supersede obsolete CI runs. DICOM test listeners reserve their assigned ports
  before clients connect; the listener exposes the actual port when started
  with port 0. Full OS/Python, dependency and release validation
  remains in place. [PR #2241](https://github.com/pymedphys/pymedphys/pull/2241)
- **[Contributor facing only]** `--ignore` now works with
  `pymedphys dev tests`. Use an absolute path or one relative to
  `lib/pymedphys`. The test command runs pytest from there and resolves
  only positional test paths against the caller's directory. [PR #2422](https://github.com/pymedphys/pymedphys/pull/2422)
- **[Contributor facing only]** Each operating system and Python version
  runs the unit tests in eight parts to limit the time on each runner.
  Four cover CT defacing, two cover the remaining corpus runs, and two
  cover the other tests. On macOS, each job runs four parts in sequence,
  reducing the full matrix's macOS unit jobs from 24 to six. A retry
  repeats all four parts. CI combines the eight reports for each environment
  and rejects missing, empty, or entirely skipped parts. The separate DICOM
  validation job splits its policy checks into two groups by name. [PR #2425](https://github.com/pymedphys/pymedphys/pull/2425), [PR #2438](https://github.com/pymedphys/pymedphys/pull/2438), [PR #2518](https://github.com/pymedphys/pymedphys/pull/2518), [PR #2565](https://github.com/pymedphys/pymedphys/pull/2565), [PR #2589](https://github.com/pymedphys/pymedphys/pull/2589), [PR #2610](https://github.com/pymedphys/pymedphys/pull/2610), [PR #2613](https://github.com/pymedphys/pymedphys/pull/2613), [PR #2521](https://github.com/pymedphys/pymedphys/pull/2521), [PR #2910](https://github.com/pymedphys/pymedphys/pull/2910)
- **[Contributor facing only]** The `dicom` extra and minimum dependency
  jobs each run two parts by default. When CI selects the dependency
  corpus, each runs all eight parts. Check the selected parts before
  interpreting a successful summary. [PR #2422](https://github.com/pymedphys/pymedphys/pull/2422), [PR #2549](https://github.com/pymedphys/pymedphys/pull/2549), [PR #2688](https://github.com/pymedphys/pymedphys/pull/2688)
- **[Contributor facing only]** `pymedphys dev lint` runs Pylint in one process over the package's files in a fixed order, sorted by path, so the same code gets the same messages on every run and machine. With one worker per CPU, Pylint had reported messages on lines that passed on the same code earlier, and the order in which one process reads the files can also change a message. Linting takes about three times as long, about 3 minutes locally on 4 cores. [PR #2497](https://github.com/pymedphys/pymedphys/pull/2497)
- **[Contributor facing only]** Pyright now type-checks the CI scripts in `.github/scripts`, which it had silently skipped: its command line always excludes dot-directories below the project root, so the scripts are a project of their own whose `pyrightconfig.json` extends `pyproject.toml`'s settings. Check them locally with `uv run -- pyright --project .github/scripts`. The type-check job fails if either project checks fewer files than its tree holds. [PR #2428](https://github.com/pymedphys/pymedphys/pull/2428)
- Corrected the documentation dependency-group terminology, the weekly dependency update branch name and the current status of the historical coordinate expected failures. [PR #2246](https://github.com/pymedphys/pymedphys/pull/2246)

- **[Contributor facing only]** CI and security workflows now validate
  `merge_group` commits comprehensively while ordinary pull request checks
  remain selective. The dependency audit stays advisory for queued merges;
  Bandit and zizmor remain blocking. Once the `main-integrity` ruleset enables
  the queue, approved pull requests can enter without merging the latest
  `main` after an unrelated pull request lands. GitHub then validates the
  prospective integrated state and merges each pull request individually.
  [PR #2182](https://github.com/pymedphys/pymedphys/pull/2182)
- **[Contributor facing only]** A stable release pull request has its own template, `.github/PULL_REQUEST_TEMPLATE/release.md`, opened with the `template` and `labels` parameters on the pull request URL. It records the release and next development versions, the preparation steps, a changelog review, and the steps after merging. The release guide has a new "Review the changelog" section with the review criteria and a check that no pull request link was lost in a rewrite, and the default pull request template points to the release template. [PR #2177](https://github.com/pymedphys/pymedphys/pull/2177)
- **[Contributor facing only]** New bug reports use the organisation's `Bug` issue type instead of the `bug` label. Dependabot's GitHub Actions update pull requests carry `dependencies` without the old `CI / CD` label. [PR #2157](https://github.com/pymedphys/pymedphys/pull/2157)
- **[Contributor facing only]** `SECURITY.md`, the workflow guide, and `AGENTS.md` describe the security checks configured in the repository's settings rather than in workflows: CodeQL code scanning through GitHub's default setup for Python and GitHub Actions, secret scanning with push protection, and Dependabot alerts, malware alerts, and security updates. `AGENTS.md` asks for each CodeQL finding to be fixed, or dismissed as won't fix with the reason. [PR #2148](https://github.com/pymedphys/pymedphys/pull/2148)
- **[Contributor facing only]** The redacted diagnostics tests now check that implicit exception contexts reveal only their types and code locations, and that explicitly suppressed contexts do not appear in the report. [PR #2699](https://github.com/pymedphys/pymedphys/pull/2699)
- **[Contributor facing only]** The contributor guide asks for pull request descriptions, issues, and reviews that readers who are not full-time software developers can follow: a plain summary and concrete examples first, with the technical detail in a labelled later section. It also asks reviewers to rely on CI's results for the reviewed commit instead of repeating its checks. [PR #2144](https://github.com/pymedphys/pymedphys/pull/2144)
- **[Contributor facing only]** The pull request template asks for the parts of a description that the contributor guide requires: a plain summary, a concrete example of the problem, the scope and what is deferred, and the detail reviewers need; its checklist includes the changelog entry. A bug report form asks for the steps to reproduce, the expected and actual results, and the PyMedPhys, Python, and operating system versions, and asks the reporter to confirm that nothing in the report identifies a patient. The new-issue page links questions to Discussions and suspected vulnerabilities to the security policy. [PR #2149](https://github.com/pymedphys/pymedphys/pull/2149)
- **[Contributor facing only]** The mock Mosaiq database that the database tests load keeps the decimal places of its CSV data. SQL Server had stored every decimal column as a whole number, so control-point indices, meterset weights, angles, and jaw and couch positions were rounded before any test read them. [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)
- **[Contributor facing only]** The mock Mosaiq restore test checks that Docker's password environment is independent of the parent process, that unrelated inherited variables are preserved, and that the SQL connection receives the requested password. [PR #2698](https://github.com/pymedphys/pymedphys/pull/2698)
- **[Contributor facing only]** A new unit-test job installs each feature extra alone, with only the new `test-runner` dependency group, and runs that feature's tests, so a package missing from an extra fails CI. The Mosaiq database workflow also runs its tests with only the `mosaiq` extra and the new `mosaiq-db-fixtures` group, which loads the test database. Tests of another feature that share a folder skip themselves when that feature's packages are missing; `AGENTS.md` gives the rule. [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)
- **[Contributor facing only]** `uv sync --python 3.14 --locked` now sets up a complete development environment, through the default `dev` dependency group. CI jobs install only the extras and dependency groups they need, never the default group, through the setup action's new `groups` input; the documentation build and Read the Docs use the `docs` group, the lint and type-check jobs the `lint` group, and the security audit covers every extra and group. `pymedphys dev propagate` expands extras that name other extras. [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)
- **[Contributor facing only]** The unit tests check, on every platform, that every module outside the Streamlit apps, the AI modules, and the tests imports when only the standard library and the base dependencies can be imported; that the Streamlit and AI modules import with their extras; and that every package in the lazy-import registry comes from a declared dependency. `pymedphys._dev.import_policy` lists the modules that need an extra at import time, `pymedphys dev imports` checks the same policy with real installs, and `AGENTS.md` describes the rules. [PR #2143](https://github.com/pymedphys/pymedphys/pull/2143)
- **[Contributor facing only]** The weekly dependency update keeps one pull request up to date on the `deps/weekly-update` branch, runs only on `main` and one run at a time, labels its pull request `full-test`, creates its app token just before opening the pull request, and opens or comments on an issue when a scheduled run fails. When CI fails on a push to `main`, a job opens or comments on an issue, so a failure in the slow or database tests, which pull requests run only for their own inputs or the `full-test` label, does not go unnoticed. [PR #2137](https://github.com/pymedphys/pymedphys/pull/2137)
- **[Contributor facing only]** The unused `[tool.pymedphys.extra-groups]` table, the code in `pymedphys dev propagate` that could read it, the lazy-import entries for packages PyMedPhys does not use (`black`, `dash`, `dicompylercore`, `packaging`, `tornado`, and `xlsxwriter`), and `.dockerignore`, left from a Dockerfile removed in 2023, have been removed. [PR #2138](https://github.com/pymedphys/pymedphys/pull/2138)
- **[Contributor facing only]** CI and the `uv-lock` pre-commit hook use uv 0.13.4, removing the compromised emSign root from uv's bundled CA store. Use uv 0.13.4 locally to match CI. [PR #2426](https://github.com/pymedphys/pymedphys/pull/2426)
- **[Contributor facing only]** Pre-commit runs the ruff version pinned in `uv.lock` instead of ruff 0.4.1 from the `ruff-pre-commit` hook, with the rules that applied before (`E4`, `E7`, `E9`, `F`) selected explicitly and on Python files only. One commit reformats 17 files with it, and `.git-blame-ignore-revs` lists that commit. Pyright reports variables that are certainly unbound as errors and possibly unbound ones as warnings; both were silenced. `pymedphys dev imports` exits with status 1 when a module fails to import, finds the virtual environment's interpreter on Windows, and does not count test modules that skip themselves with `pytest.importorskip`. [PR #2135](https://github.com/pymedphys/pymedphys/pull/2135)
- Gamma logs to its module logger, `pymedphys._gamma.implementation.shell`, instead of the root logger. [PR #2125](https://github.com/pymedphys/pymedphys/pull/2125)
- **[Contributor facing only]** The gamma benchmark tooling in `examples/` compares revisions on either side of the new `pymedphys.gamma` interface. The comparison harness in `examples/gamma_benchmark` and the workers of `gamma_performance.py` and the scaling studies keep describing cases with the option names from v0.41.0, pass the renamed options to revisions that take them, and read the gamma array from each result. `gamma_performance.py` and the scaling studies still require each revision to repeat its gamma exactly. Between revisions they require NaN and infinite values in the same places and the same pass or fail at every point, and accept differences in gamma of up to 1e-10, because the search step is now calculated by multiplication and can round differently from earlier revisions. Their results record whether the arrays were equal and the largest difference, and any larger disagreement stops the comparison. [PR #2662](https://github.com/pymedphys/pymedphys/pull/2662)
- **[Contributor facing only]** The MetersetMap app tests run a comparison through `pymedphys.gamma` on the demo data, so the app's use of gamma is tested. The doctest job runs the example in the `pymedphys.gamma` docstring. The private `gamma_shell` and `gamma_dicom` functions are removed. Pass two `pymedphys.dicom.dose_grid` results directly to `pymedphys.gamma`. The private search module, `pymedphys._gamma.implementation.shell`, takes and holds its options under the names that `pymedphys.gamma` gives them, with normalisation as `"global"` or `"local"` and the search step as `search_step_fraction`. Its `DEFAULT_RAM` is now `DEFAULT_MEMORY_BUDGET_BYTES`, and its `multi_thresholds_gamma_calc` is now `multi_criteria_gamma_calc`. [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661), [PR #2865](https://github.com/pymedphys/pymedphys/pull/2865)
- **[Contributor facing only]** CI's documentation build is the only documentation check on pull requests, and its `docs-html` artefact holds the built pages. Read the Docs builds a hosted preview only of a pull request labelled `rtd-preview`, so routine pull requests no longer take its build slots, and it still builds and publishes `main`. Automation rules in the Read the Docs dashboard make this choice; the workflow guide lists them. The documentation guide explains how to download `docs-html` and how to run the `Documentation` workflow on a branch. [PR #2121](https://github.com/pymedphys/pymedphys/pull/2121)
- The private gamma filter implementation (`pymedphys._gamma.implementation.filter`), `gamma_percent_pass`, `convert_to_ravel_index` and `create_point_combination` are removed; nothing in PyMedPhys called them. [PR #2120](https://github.com/pymedphys/pymedphys/pull/2120), [PR #2661](https://github.com/pymedphys/pymedphys/pull/2661)
- **[Contributor facing only]** The `dependency-floors` job checks Python
  3.12 with NumPy 2.0.2 and pandas 2.2.2. It overlays these versions,
  `tifffile`, and `imagecodecs` on the locked environment, selecting
  image packages compatible with NumPy 2.0. It checks the imported
  versions and installed requirements before running the selected
  non-slow tests, including tests that use cached data. [PR #2114](https://github.com/pymedphys/pymedphys/pull/2114), [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408)
- **[Contributor facing only]** Tests now fail on pydicom's "will be removed in v4" deprecation warnings, and the new `pydicom_behaviour` fixture in `tests/dicom/conftest.py` runs a test with pydicom's current behaviour and with its future behaviour, which imitates pydicom 4. The implicit versus explicit VR example notebook now sets the Transfer Syntax UID; with pydicom 3 its explicit VR example was written as implicit VR. [PR #2106](https://github.com/pymedphys/pymedphys/pull/2106)
- **[Contributor facing only]** CI defaults to Python 3.14. The quick
  unit-test run uses it, as do every job that does not choose a version, the
  release workflow's checks of the published files, and Read the Docs builds.
  The minimum NumPy has no wheels for Python 3.13 or later, so its
  compatibility check moves to its own job, which runs alongside both the
  quick and full matrices. The contributor setup guides install Python 3.14.
  [PR #2098](https://github.com/pymedphys/pymedphys/pull/2098), [PR #2408](https://github.com/pymedphys/pymedphys/pull/2408)
- **[Contributor facing only]** CI finishes sooner without dropping a check.
  Selected checks start alongside pre-commit instead of waiting for it. The
  `.github/scripts` tests, Pylint, and the slow tests run in parallel; the
  database tests load their mock tables once per module; and the
  documentation link check runs in its own job without executing notebooks,
  as `pymedphys dev docs --linkcheck` now does locally. The documentation
  build reuses executed notebook outputs when nothing but prose has changed.
  The data cache key hashes `lib/pymedphys/_data/hashes.json` by name: its
  `**/hashes.json` pattern also walked the virtual environment, costing up to
  13 seconds a step on Windows, and matched pydicom's own manifest, so a
  pydicom upgrade discarded every data cache. MyPy runs in the Pyright job,
  and the wheel build in the generated-files job. `pymedphys dev tests -n
  auto` runs tests in parallel with `pytest-xdist`, now in the `tests` and
  `all` extras, and resolves caller-relative test paths in every worker. The
  DICOM networking tests each listen on a port the operating system reports as
  free, so parallel workers no longer collide on one fixed port.
  ReadTheDocs installs the documentation environment with `uv sync` from
  `uv.lock`, as CI does, instead of with pip from `requirements-docs.txt`,
  which `pymedphys dev propagate` no longer generates.
  [PR #2099](https://github.com/pymedphys/pymedphys/pull/2099), [PR #2115](https://github.com/pymedphys/pymedphys/pull/2115)
- **[Contributor facing only]** Removed unmaintained experimental code that
  nothing imports: the `serviceplans` module (with the service plan
  templates), and from `paulking` a second copy of the Profiler
  reader, an unused narrow-PNG reader duplicating `Profile.from_narrow_png`, a
  sinogram-to-PDF script with its sample CSV, and an editor scratch file. The
  clean-imports check no longer ignores the long-removed `pedromartinez`
  module.
  [PR #2089](https://github.com/pymedphys/pymedphys/pull/2089)
- **[Contributor facing only]** The Zenodo upload helper sends the token
  in the `Authorization` header and tries up to three tokens. A retry
  resends the complete file. The helper omits reply bodies and checksums
  from errors for missing or mismatched checksums, invalid deposition JSON,
  and missing deposition IDs. Verify the deposition and file integrity
  before retrying, and keep diagnostics private.
  [PR #2094](https://github.com/pymedphys/pymedphys/pull/2094),
  [PR #2726](https://github.com/pymedphys/pymedphys/pull/2726)
- **[Contributor facing only]** Text Detector Evaluation and Clean Graphics
  refuse Zenodo catalogues above 4 MiB and incomplete or oversized ZIP
  ranges. They discard redirect bodies. Check the catalogue size and
  range support before rerunning these checks. Archive pins are unchanged.
  [PR #2724](https://github.com/pymedphys/pymedphys/pull/2724),
  [PR #2802](https://github.com/pymedphys/pymedphys/pull/2802)
- **[Contributor facing only]** Coding agents have repository guidance. `AGENTS.md` gives every agent the development commands, architecture, conventions, and workflow rules, and points to the pull request rules in `CONTRIBUTING.md`. `CLAUDE.md` points Claude Code to it and adds how the `@claude` workflow runs and how to handle workflow files, which it stages in `claude_created_workflows_preview/` when a push lacks the `workflows` permission. Maintainers' personal preferences stay in their own agent settings, not in the repository. [PR #1928](https://github.com/pymedphys/pymedphys/pull/1928), [PR #2071](https://github.com/pymedphys/pymedphys/pull/2071), [PR #2087](https://github.com/pymedphys/pymedphys/pull/2087)
- **[Contributor facing only]** A development command,
  `pymedphys dev deid-tables`, generates Tables E.1-1, E.1-1a, and E.3.10-1
  of DICOM PS3.15, Tables 6-1 and A-1 to A-4 of PS3.6, Tables 8-1 and 8-2
  and context groups CID 7050 and CID 7005 of PS3.16, Table B.5-1 of PS3.4,
  and the modules of the composite IODs of PS3.3 Annex A with the attribute
  tables of those modules and their macros, as JSON from NEMA's
  HTML publication of the pinned edition, 2026e, the first step towards the
  de-identification rule tables: the attribute confidentiality profile, its
  action codes, the safe private attributes, the data dictionary, the
  registries of UIDs, well-known frames of reference, and the UIDs of context
  groups and templates, the coding schemes and their UIDs, the codes that
  record a de-identification method, the purposes of reference for
  contributing equipment, the IOD of each Storage SOP Class, and each
  attribute's Type in each module and sequence of an IOD. Types are
  generated for 171 of the 174 composite IODs in 2026e, ahead of the
  releases that support them, including 30 of the 33 whose modules include
  Functional Group Macros, such as Enhanced CT Image and Segmentation: each
  such IOD's macros, with their usage, come from the Functional Group Macros
  table that PS3.3 gives it, and their Types apply within both the Shared and
  the Per-Frame Functional Groups Sequences. The pin leaves out the three
  real-time IODs, whose Current Frame Functional Groups Sequence (0006,0001)
  PS3.6 defines outside its data dictionary, and generation fails if an IOD
  it does not leave out cannot be generated, or one it leaves out can be, or
  fails for an attribute other than the one the pin records for it. It
  downloads each source
  page, or reads it from `--source-dir`, and parses it only after checking its
  SHA-256 digest against the pin. The parsers map columns by their header
  text and reject unknown or missing columns, merged cells outside PS3.3, empty or
  otherwise inconsistent rows, a table with no rows, unrecognised tags,
  keywords, VRs, VMs, statuses, UIDs, UID types, parts, and coding scheme
  designators, code values and meanings that are too long for their VRs or
  contain characters those VRs exclude, actions not defined in Table E.1-1a, and repeated tags, UIDs, keywords, context group
  identifiers, designators, or codes. Table E.1-1a must define exactly the action
  codes PyMedPhys implements, so a new edition that adds or removes one fails
  until the engine handles it. Likewise, a UID type in Table A-1 that
  PyMedPhys does not list fails generation until it is reviewed; the list
  includes "Storage SOP Class" and "Image Storage SOP Class", which 2026e
  gives most Storage SOP Classes in place of "SOP Class". The PS3.3
  parser reads the published layouts of the composite IODs: section numbers
  with a letter, such as C.7.6.4b; rows nested below an included macro whose
  only attribute is a sequence; a macro that includes itself within one
  of its sequences, such as the Document Relationship Macro; and the row of
  a module, such as the Multi-frame Functional Groups Module, that includes
  the IOD's Functional Group Macros. Errors in the
  published tables, such as a usage separated from its condition by an
  en dash, a module table whose title differs from the module's name, and a
  module listed with the wrong section, are corrected by named corrections in
  the pin, each of which fails generation once it no longer applies. Each generated file records the edition, its
  source page's digest, a digest of its rows, and the attribution of its part
  and edition, such as "DICOM PS3.15 2026e, © NEMA", with a link to the DICOM
  Standard and NEMA's trademark notice, which the hand-written rule files that
  name the Standard's attributes and codes also carry, and the same input always
  produces the same bytes. The generator also writes
  `_standard/NOTICE-DICOM.txt`, which the package lists among its licence
  files, and the README and the user guide give the same attribution. The generated tables ship in the package, in
  `pymedphys/_dicom/deidentify/_standard/`, with loaders in
  `pymedphys._dicom.deidentify.standard` (`load_table_e1_1`,
  `load_table_e1_1a`, `load_table_e3_10_1`, and `load_data_dictionary`),
  `pymedphys._dicom.deidentify.uid_registry` (`load_uid_values`,
  `load_frames_of_reference`, `load_context_group_uids`, and
  `load_template_uids`), `pymedphys._dicom.deidentify.codes`
  (`load_coding_schemes`, `load_hl7v3_coding_schemes`, and
  `load_context_group`), `pymedphys._dicom.deidentify.iods`
  (`load_iod_tables`), and `pymedphys._dicom.deidentify.sop_classes`
  (`load_storage_sop_classes`) that
  check each row's fields, types, and values and reject a table whose rows no
  longer match their recorded digest. PS3.3's tables are kept as published,
  and its loader expands an IOD's modules when its Types are first needed,
  following every included macro, into each attribute's Type at each place in
  the data set, at any depth of a macro that includes itself.
  `iod_for_sop_class` finds an instance's IOD, with those Types, from its SOP
  Class UID, for every SOP Class of Table B.5-1, and finds none for a UID
  that the table does not list, such as a retired or Private SOP Class.
  `--check` exits with status 1 when the
  committed tables are missing or out of date. `--check-current` generates
  the tables from NEMA's current edition instead, with the same parsers and
  the pin's corrections, and compares each table's rows with the committed
  table's recorded digest without writing anything: it names the edition the
  pages give, the tables that would change, and the pages that could not be
  fetched or parsed, without quoting them, and exits with status 1 when a
  table would change or the pages name a new edition, since every table names
  its edition and is regenerated for each one, and 3 when a page failed;
  `--json` also writes the result as JSON. The `deid-edition-check.yml`
  workflow runs it monthly and opens or updates one issue when a table would
  change, the pages name a new edition, a page fails, or the check stops
  without a result.
  `pymedphys._dicom.deidentify.scope` uses Table B.5-1 to classify an
  instance as de-identified or sequestered: the first supported release
  de-identifies CT Image, RT Structure Set, RT Plan, and RT Dose instances in
  Implicit or Explicit VR Little Endian, and gives the reason for
  sequestering any other.
  [PR #2090](https://github.com/pymedphys/pymedphys/pull/2090), [PR #2093](https://github.com/pymedphys/pymedphys/pull/2093), [PR #2096](https://github.com/pymedphys/pymedphys/pull/2096), [PR #2100](https://github.com/pymedphys/pymedphys/pull/2100), [PR #2104](https://github.com/pymedphys/pymedphys/pull/2104), [PR #2109](https://github.com/pymedphys/pymedphys/pull/2109), [PR #2112](https://github.com/pymedphys/pymedphys/pull/2112), [PR #2130](https://github.com/pymedphys/pymedphys/pull/2130), [PR #2158](https://github.com/pymedphys/pymedphys/pull/2158), [PR #2163](https://github.com/pymedphys/pymedphys/pull/2163), [PR #2173](https://github.com/pymedphys/pymedphys/pull/2173), [PR #2181](https://github.com/pymedphys/pymedphys/pull/2181), [PR #2188](https://github.com/pymedphys/pymedphys/pull/2188), [PR #2611](https://github.com/pymedphys/pymedphys/pull/2611), [PR #2852](https://github.com/pymedphys/pymedphys/pull/2852)
- **[Contributor facing only]** A private module,
  `pymedphys._nomenclature.tg263`, converts a copy of AAPM's TG-263 Structure
  Spreadsheet to JSON, the first step towards descriptor cleaning
  and checks of structure names against TG-263. PyMedPhys
  does not include the spreadsheet. The converter maps columns by their header
  text; rejects unknown or missing columns, empty required values, numbers
  where text is expected, names containing whitespace, FMA identifiers that
  are not positive integers, and repeated names; and records the spreadsheet's
  file name, worksheet version, SHA-256, and AAPM's attribution. Its loader
  rejects a file edited without updating its content digest.
  Use a workbook of at most 16 MiB. The reader checks the size before
  parsing. For the published edition it also checks those same bytes
  against the expected digest. The cache check reads in chunks.
  [PR #2808](https://github.com/pymedphys/pymedphys/pull/2808),
  [PR #2810](https://github.com/pymedphys/pymedphys/pull/2810),
  [PR #2108](https://github.com/pymedphys/pymedphys/pull/2108)
- **[Contributor facing only]** Private modules `pymedphys._dicom.deidentify.keys` and `pymedphys._dicom.deidentify.uids` hold the keys and replacement UIDs of the de-identification engine. A key is 256 bits from the operating system's secure generator, with a non-secret identifier for reports, and derives each value as a domain-separated HMAC-SHA256. A key file is created exclusively, readable only by its owner where the platform enforces file modes, and never inside the PyMedPhys configuration directory or a protected output directory. A replacement UID is the `2.25.` form of a version 5 UUID whose name is the keyed hash of the source UID, so the same key replaces a UID the same way in every file and run without a stored map. Patient ID and Patient's Name are replaced by keyed pseudonyms, `DEID-<code>` and `DEIDENTIFIED^<code>`, derived from the Patient ID and its issuer, or from a curated subject identifier, in `pymedphys._dicom.deidentify.pseudonyms`. Each subject's date offset, 52 to 520 whole weeks backwards and never zero, is derived at first export and persisted in a subject profile, a custodian-held store tied to one key that records subjects under keyed tokens rather than identifiers; `pymedphys._dicom.deidentify.dates` shifts DA values and the dates of DT values by it, keeping times. Reviewed supplementary rules give every UI attribute of the pinned data dictionary a role, `instance` or `definition`, and every date, time, and datetime attribute a role that decides whether Modified Dates shifts it (subject events and radiation sources) or replaces it with a fixed dummy value (device, vocabulary version, and other); Modified Dates writes every time zone offset as `+0000` once each DT value with its own offset is in the instance's local time, which keeps every interval and hides the season that daylight saving would reveal, and shifts the IEEE 1588 seconds of Frame Origin Timestamp; a UID that the pinned tables register is retained whatever the role, and any other UID is replaced; the replaced UIDs of `definition` attributes, which may name a local coding scheme or one that only an earlier edition of DICOM registered, are counted by attribute, without their values, in the release report (format `pymedphys-deid-release-report/88`). `pymedphys._dicom.deidentify.actions` gives each attribute of Table E.1-1 its action under the Basic Profile and the selected options, an option's action overriding the profile's; it reports each attribute to which two selected options give different actions, such as the calibration dates that Retain Device Identity keeps and Retain Longitudinal Temporal Information with Modified Dates cleans, and rejects a selection of both Modified Dates and Full Dates, which PS3.15 makes mutually exclusive. `pymedphys._dicom.deidentify.policy` defines the `basic`, `basic-clean-descriptors`, `tps-import`, and `public-release` presets as their target option sets and validates each policy before processing, rejecting options outside the supported scope, a Table E.1-1 of another edition than the data dictionary, and every conflict between options except the eleven device and beam hold dates and times that `tps-import` deliberately modifies by their temporal role, for which it claims no PS3.15 conformance. No preset is enabled yet, and a custom option set is validated but not enabled. `pymedphys._dicom.deidentify.values` checks a value against the definition of its VR in PS3.5 Table 6.2-1, and a number of values against a VM from PS3.6, and says what is wrong without quoting the value, so that replacement and dummy values can be checked before they are written. `pymedphys._dicom.deidentify.dummy_values` gives the values that the Z and D actions write: Z writes a zero-length value, and D, in general, one conspicuous constant for each VR, the same whatever the source value, such as `DEIDENTIFIED` for text and person names, `19000101` for dates, `000000` for times, and zero for numbers, repeated where the attribute's VM needs several values. Where a source value equals the constant in any form, such as a padded, lower-case, or reduced-precision form, or `0.0` for zero, D writes a second constant, such as `DE-IDENTIFIED`, `19000102`, or one, so the value always changes. A UI value takes its keyed replacement, and D on an attribute of any other VR, such as CS or SQ, is refused, so that the attribute gets a reviewed rule or its instance is sequestered. A required Tracking ID (0062,0020) and the Text Value of a Structured Report's Tracking Identifier (112039, DCM) are the exception to the one constant: D writes `TRACK-` and 32 letters derived with the run's key from each label, without its trailing spaces, whose letters encode the label with its case folded and whose case encodes the label as it is, so that equal labels give equal tokens, labels equal only when case is ignored give tokens equal only when case is ignored, as PS3.16 TID 4108 compares tracking identifiers, and other labels give different tokens, and one label has the same token in every object of a run, as DICOM requires the label to be unique within its domain; an empty label takes the constant. `pymedphys._dicom.deidentify.supplementary_actions` gives reviewed actions to attributes that Table E.1-1 omits, so that every person name the table omits is removed or replaced, and Burned In Annotation and Recognizable Visual Features are kept as received rather than set to NO. It also gives one, with a note giving its reason, to each of the text attributes, 111 in DICOM 2026e, that the CT Image, RT Dose, RT Structure Set, and RT Plan IODs use and the table omits, and refuses to load until every such attribute has one: operator-typed labels and text, such as Beam Name and Dose Comment, are removed by Type and cleaned under Clean Descriptors; accessory and equipment identifiers, such as Wedge ID, are removed, but kept under Retain Device Identity; coded and technical values, such as Code Value, Manufacturer, and Convolution Kernel, are kept; names and identifiers of people, organisations, records, and networks, accessory codes that a device reads, overlay text, and the patient's dates in an alternative calendar are removed under every option; and De-identification Method is kept for the engine to add to. Each of the 15 date, time, and datetime attributes that the table omits, such as Study Update DateTime and dates that PS3.6 marks DICONDE or DICOS, is removed by Type under the Basic Profile, kept under Retain Longitudinal Temporal Information with Full Dates, and cleaned under Modified Dates by its temporal role, and the rules refuse to load until every such attribute has one. Like a row of Table E.1-1, a rule can give an action under an option: only C under Clean Descriptors or K under Retain Device Identity to a text attribute, and only K under Full Dates or C under Modified Dates to a date or time. Each composed policy carries every rule's action under its options. `pymedphys._dicom.deidentify.output_names` gives each instance its path below the output directory, `<Patient ID>/<Study Instance UID>/<Series Instance UID>/<SOP Instance UID>.dcm`, from its replacement values, so no output name contains a source path, file name, or value; it refuses any value that is not a replacement, and reports instances that share a SOP Instance UID rather than renaming them. `pymedphys._dicom.deidentify.file_layout` reads a written file's structure independently of the library that wrote it, and maps each byte to the preamble, a File Meta Information element, a data set element by its path, Data Set Trailing Padding, or the bytes after the last element it could read, so that later checks can say where in the file they find something. Without Retain Safe Private, the engine's rules remove every element of an odd group, including private creators, whether or not they reserve any elements, and the elements that PS3.5 does not allow in private groups, at the top level and in the items of every standard sequence, including a sequence written as UN or without a VR, whose items it reads where the pinned data dictionary gives the attribute VR SQ, and remove a private sequence with everything in it. A source file in which such a sequence's value does not hold only items is refused, and a kept standard sequence that a file stores with a VR that the dictionary does not give it sequesters its instance; a policy that gives Private Attributes another action than X without the option is refused. Under Retain Safe Private, a private attribute is retained only where a safe private rule for its private creator, group, and element retains it, from the reviewed rules or, where a run chooses it, TCIA's Private Tag Dictionary, or the instance's Private Data Element Characteristics Sequence declares it safe and the handling of its VR retains it, and its value passes the check, unless that sequence declares that it may identify, and a private creator only where its block retains something; a private sequence that no rule lists is parsed, and kept only where something in its items is kept or replaced. `pymedphys._dicom.deidentify.compound_actions` resolves each compound action of Table E.1-1a, such as X/Z/D, from the strictest Type that the instance's IOD gives the attribute at its place in the data set, in modules of every usage and with 1C counted as 1 and 2C as 2: Type 1 gives a dummy value (D), Type 2 an empty value (Z), and Type 3 removal (X), or else the next of these that the compound action offers, with U in place of D in X/Z/U*. An attribute that the IOD does not define there counts as Type 3, and X/Z on a Type 1 attribute raises an exception requiring the instance to be sequestered, so a compound action never removes an attribute that the IOD requires. `pymedphys._dicom.deidentify.method_digest` gives the de-identification method digest, which identifies a policy and the PyMedPhys implementation that applies it, and which every de-identified instance is to record in De-identification Method as 64 lowercase hexadecimal digits. It is the SHA-256 of a documented canonical JSON form, labelled `pymedphys-deid-method-digest/1`, of the policy and of everything the engine could apply, whether or not the policy's options use it: PyMedPhys's version, the content digest of every generated table, every reviewed supplementary rule, the entries of the TG-263 vocabulary or the absence of one, the parameters of generated values, such as the dummy values and the range of date offsets, and the engine's own source and rule files, read once per process with LF line endings, so that a change to any of these changes the digest, even between development builds that share a version. The digest stays the same across runtime environments: an unmodified release gives a policy the same digest under any version of Python, pydicom, or tomlkit, and those versions are to be recorded separately, as provenance of each run, in Software Versions of the de-identifying equipment and in the release report. Equal digests identify equal policies and implementations; reproducing a run also needs its recorded runtime environment. Continuous integration runs the de-identification tests with pydicom 3.0.2, the lowest release that `pydicom>=3.0.2` allows, and with the latest pydicom release, which it resolves from PyPI each time, as well as with the locked version. `pymedphys._dicom.deidentify.markers` gives the markers that each de-identified instance is to carry, from its policy, the method digest, and the options the instance satisfies, and adds them to a copy of a data set without changing anything else: Patient Identity Removed set to YES; two values added to De-identification Method after any already there, the method digest and then a readable value such as `PyMedPhys 0.42.0; PS3.15 2026e; basic`; the CID 7050 codes of the Basic Profile and of each satisfied option, added to De-identification Method Code Sequence; Longitudinal Temporal Information Modified set to MODIFIED where Modified Dates is applied, and to REMOVED otherwise; and a Contributing Equipment Sequence item that names PyMedPhys as Manufacturer, gives in Software Versions its full version and then the Python implementation and version, pydicom's version, and tomlkit's version, such as `CPython 3.14.0`, `pydicom 3.0.2`, and `tomlkit 0.15.1`, read when the markers are computed, and has the purpose DCM 109104 "De-identifying Equipment". `tps-import`, which claims no PS3.15 conformance, adds no code and writes `PyMedPhys <version>; no PS3.15 claim; tps-import`. Under every other policy, each selected option must be satisfied except Clean Descriptors, which output whose descriptors receive the Basic Profile's actions does not satisfy, so that the codes name every option whose actions the instance carries. Every value is checked against its VR and VM when the markers are computed and again before they are written, and a readable value longer than 63 characters is refused rather than shortened. The readable value comes last and leaves room for the padding space that can follow it, and the markers are refused where an attribute they write would end in a value of its VR's maximum length with that padding, so that output reads cleanly with pydicom's strict reading. On output that already carries markers, the digest and readable value are added only where that pair is not already present as two consecutive values, and a code or Contributing Equipment Sequence item only where no equal one is present, so output de-identified twice by the same release and policy carries the markers of one run, apart from a Contributing Equipment Sequence item for each other runtime environment; Longitudinal Temporal Information Modified becomes the stricter of the value already present and the new one, in the order UNMODIFIED, MODIFIED, REMOVED, and a present value that is none of these is refused. `pymedphys._dicom.deidentify.elements` reads each element with the VR that the pinned data dictionary gives its attribute, not pydicom's: an element that pydicom reads as UN, such as an RT Plan's RT Assertions Sequence from an Implicit VR file, is decoded as Implicit VR Little Endian, and as a sequence only if, as `file_layout` reads it, items fill it; US or SS follows Pixel Representation, except in a VOI LUT Descriptor, which follows the input to the VOI LUT as PS3.3 Section C.11.2.1.1 gives it, and in a Presentation LUT Descriptor, which is always US, and a LUT Descriptor's first and third values are unsigned even where its VR is SS; OB or OW follows the transfer syntax and Bits Allocated; and text is decoded in the Specific Character Set of its data set, or of the sequence item that has its own. An element whose VR conflicts with the dictionary or with the one the standard decides, that pydicom has already decoded, whose value does not decode exactly, such as a DS that is not a number or text outside ISO 646 where the Default Character Repertoire is the only character set, whose text could not be written back in its character set, as a whole value that pydicom's writer encodes and reads back unchanged, or whose Specific Character Set is neither a Defined Term that pydicom can decode nor `ISO_IR 6` alone, which real data commonly uses for the Default Character Repertoire, is refused with its path and the reason but never its value, and pydicom's warnings and log records while it decodes are redacted. The module also builds each element to be written with a VR from the dictionary and pydicom's own checks off, once its values have been checked against that VR and the attribute's VM, the data set's character set, and the repertoire of a person name's first component group. `pymedphys._dicom.deidentify.source` admits a source file only once `file_layout` has read every byte of it, from the preamble to the end of its data set, in Implicit or Explicit VR Little Endian, with nothing after its last element, and keeps an immutable copy of its bytes with where each element's header and Value Field are and its VR as written, so that the engine reads source values from the file's own bytes even after pydicom has decoded a data set read from it, decodes their text in the character set the source declares, and refuses an element still encoded whose bytes or VR differ from them, an element set in memory, and a decoded sequence with another number of items; a refused file is reported by a reason code and an offset, never a value. `pymedphys._dicom.deidentify.residuals` searches every byte of a written file, from the preamble to any bytes after its last readable element, for the source values that had to be removed or replaced: person names whole and by their parts and words, dates also as YYYY-MM-DD, YYYY:MM:DD, DD/MM/YYYY, MM/DD/YYYY, and DD.MM.YYYY, and UIDs and other text as they are, each as given, composed, decomposed, and with half-width and full-width characters in their other width, in UTF-8, ISO 8859-1, UTF-16LE, and the source's character set, with ASCII letters in either case and other letters in upper, lower, and title case. It reports each value it finds by its kind, source attribute, form, encoding, and place in the file, never by the value itself, and lists what it did not search, such as forms shorter than four characters, and spellings with ISO 2022 escape sequences other than those the character set's codec writes; whether the file may be released is for its caller to decide. It groups the forms of a set of values once, and keeps them grouped until it searches for another set and only while those values are alive, so a subject's values are grouped once rather than once for each of its files; it still judges each match in the order the values are given. `pymedphys._dicom.deidentify.file_meta` builds the File Meta Information that replaces a source file's, as PS3.15 E.1.1 requires: only the six elements that PS3.10 requires and Implementation Version Name, which name the de-identifier by a fixed Implementation Class UID under the PyMedPhys root and by `PYMEDPHYS` with the version where that fits 16 characters, and no Application Entity Title, Presentation Address, or private element. It writes a data set with that File Meta Information and a preamble of 128 zero bytes, whatever the source file held. Hypothesis joins the `tests` and `all` extras for their property tests. [PR #2113](https://github.com/pymedphys/pymedphys/pull/2113), [PR #2116](https://github.com/pymedphys/pymedphys/pull/2116), [PR #2117](https://github.com/pymedphys/pymedphys/pull/2117), [PR #2118](https://github.com/pymedphys/pymedphys/pull/2118), [PR #2123](https://github.com/pymedphys/pymedphys/pull/2123), [PR #2159](https://github.com/pymedphys/pymedphys/pull/2159), [PR #2160](https://github.com/pymedphys/pymedphys/pull/2160), [PR #2161](https://github.com/pymedphys/pymedphys/pull/2161), [PR #2165](https://github.com/pymedphys/pymedphys/pull/2165), [PR #2168](https://github.com/pymedphys/pymedphys/pull/2168), [PR #2171](https://github.com/pymedphys/pymedphys/pull/2171), [PR #2172](https://github.com/pymedphys/pymedphys/pull/2172), [PR #2174](https://github.com/pymedphys/pymedphys/pull/2174), [PR #2175](https://github.com/pymedphys/pymedphys/pull/2175), [PR #2176](https://github.com/pymedphys/pymedphys/pull/2176), [PR #2179](https://github.com/pymedphys/pymedphys/pull/2179), [PR #2180](https://github.com/pymedphys/pymedphys/pull/2180), [PR #2185](https://github.com/pymedphys/pymedphys/pull/2185), [PR #2186](https://github.com/pymedphys/pymedphys/pull/2186), [PR #2187](https://github.com/pymedphys/pymedphys/pull/2187), [PR #2191](https://github.com/pymedphys/pymedphys/pull/2191), [PR #2193](https://github.com/pymedphys/pymedphys/pull/2193), [PR #2195](https://github.com/pymedphys/pymedphys/pull/2195), [PR #2199](https://github.com/pymedphys/pymedphys/pull/2199), [PR #2407](https://github.com/pymedphys/pymedphys/pull/2407), [PR #2852](https://github.com/pymedphys/pymedphys/pull/2852)
- **[Contributor facing only]** Private modules `pymedphys._dicom.deidentify.references` and `pymedphys._dicom.deidentify.reference_graph` hold the first pass of the de-identification engine, which builds a graph of a collection's instances and the references between them before anything is written. It follows each reference that PS3.3 defines inside a sequence of an instance of any IOD whose Types are generated, such as CT Image, RT Plan, or MR Image, finding the places from the generated module tables, and reports each reference that names no instance, series, or study in the collection and each instance without a single SOP Instance UID, Series Instance UID, or Study Instance UID. Referenced SOP Instance UID in a Referenced Study Sequence or RT Referenced Study Sequence names a study, and resolves against the collection's Study Instance UIDs whatever its Referenced SOP Class UID. Elsewhere, a reference whose Referenced SOP Class UID is not a Standard Storage SOP Class of PS3.4 Table B.5-1, such as a Private or retired SOP Class, resolves if it names an instance in the collection; otherwise it is not reported, because such a class may name something that is not a stored instance, such as a performed procedure step, or a patient through a retired or private management class. A UID that the pinned tables register is never reported as dangling, and an empty value where PS3.3 makes the reference optional (Type 3) counts as absent. Sequences that pydicom does not know, which it reads from Implicit VR Little Endian files as UN, are decoded with their VR in the pinned data dictionary, so that references inside them, such as in an RT Plan's RT Assertions Sequence, are found. The first pass also reports an inconsistent hierarchy: instances that share a SOP Instance UID, as identical duplicates where their decoded data sets are equal without the File Meta Information and the preamble, and as conflicting copies otherwise; a series whose instances name several studies; and a study whose instances name several patients, where a patient is a Patient ID with its Issuer of Patient ID (0010,0021), and the instances without a Patient ID together count as one more patient. Copies of an instance are identical only when their data sets, read in full, decode to the same elements with the same VRs and values, without group lengths, so copies in Implicit VR and Explicit VR Little Endian files, or with sequences of defined and undefined length, are identical when a data dictionary gives every element's VR. Copies whose equality cannot be shown are reported as conflicting: any changed value or VR, added or removed element, or changed private element makes copies conflict, as do a private element that pydicom reads from an Implicit VR file as UN, without its VR, the same bytes in another byte order, and compressed and uncompressed Pixel Data. Findings are typed data that name inputs by their position and attributes by their tags, and contain no values. [PR #2169](https://github.com/pymedphys/pymedphys/pull/2169), [PR #2184](https://github.com/pymedphys/pymedphys/pull/2184)
- **[Contributor facing only]** A private module, `pymedphys._dicom.deidentify.conformance`, generates the DICOM PS3.15 conformance statement of a de-identification policy as Markdown, from the policy, the pinned tables, and the engine's parameters, so that the same inputs always give the same text. It names the PS3.15 edition, the preset, its options with their CID 7050 codes, the options that are not supported, and the policy's method digest; lists the supported IODs, their Storage SOP Classes, and their transfer syntaxes; gives the action of every attribute of Table E.1-1, of every supplementary rule, and of every UI attribute that the table omits, with each compound action resolved by Type at every place where a supported IOD defines the attribute; and describes the values that Z, D, and U write, referential integrity within a run, and the absence of Encrypted Attributes. Until the engine decides the markers it inserts and the action for every other element, each statement lists them as not yet described and claims no conformance. [PR #2202](https://github.com/pymedphys/pymedphys/pull/2202)
- **[Contributor facing only]** Private module `pymedphys._dicom.deidentify.pixel_risk` reads an instance's indicators of risk in its pixel data from its attributes, never from the pixel data itself, for review. The engine changes pixel data only under the Clean Pixel Data Option, which blacks out each region of text that a text finder finds in native Pixel Data and holds every instance it cleans for review, so no instance claims that option yet; it claims the Clean Recognizable Visual Features Option only on a second run of the same files, for an instance that cannot show a face or whose source file a reviewer found free of one; and no preset selects either option. Indicators of burned-in text are Burned In Annotation of YES, an Image Type whose second value is SECONDARY, any Conversion Type, and an overlay group without Overlay Data, whose overlay may lie in unused bits of the pixel data; indicators of a reconstructable face include Recognizable Visual Features of YES and the contours of an RT Structure Set ROI whose RT ROI Interpreted Type or ROI Name is EXTERNAL, BODY, or SKIN, whatever its case. A received NO counts for nothing, the absence of an indicator is not evidence that the risk is absent, and an attribute that cannot be read as its VR in the pinned data dictionary is reported as unreadable evidence. Findings name attribute paths, never values, and reading leaves the data set as it was read. [PR #2197](https://github.com/pymedphys/pymedphys/pull/2197), [PR #2383](https://github.com/pymedphys/pymedphys/pull/2383), [PR #2384](https://github.com/pymedphys/pymedphys/pull/2384), [PR #2391](https://github.com/pymedphys/pymedphys/pull/2391)
- **[Contributor facing only]** `CONTRIBUTING.md` now sets out the rules
  every pull request follows: single-concern scope, tests and documentation
  with each change, consolidated changelog entries that describe changes since the last stable release and link their pull requests, descriptions of the state
  being merged, stacked pull requests, no deprecation before a replacement is
  released, dependencies added with their first consumer, and design documents
  and tracking issues for work spanning many pull requests.
  Each author has no more than five pull requests ready for review at once;
  maintainers may set a different pace for their own work. Authors, including
  those using AI, link overlapping work and resolve conflicts through review.
  For changes to scientific behaviour, the pull request template asks for the
  source of the expected result, and a second person familiar with the
  workflow checks the evidence before merge. On a maintainer's own pull
  request, an AI review can perform that check if it confirms the expected
  result, records which inputs or devices it covers, and meets a dated
  minimum model and reasoning level.
  [PR #2076](https://github.com/pymedphys/pymedphys/pull/2076), [PR #2095](https://github.com/pymedphys/pymedphys/pull/2095),
  [PR #2844](https://github.com/pymedphys/pymedphys/pull/2844)
- **[Contributor facing only]** CI now selects Python, documentation, tooling, and security checks from the complete tested pull request diff. Unknown inputs select every standard check; symlinks, submodules, or an unverifiable diff select every check; and the required summaries reject unexpected skips. Integration and database tests are cost-gated: besides running on `main` and on pull requests that carry their labels, they run only for inputs that no standard check validates, such as dependency metadata, CI configuration, packaging filters, slow tests, doctests, shared test data, and the release tooling. Policy tests keep the lists of slow-test and doctest modules equal to what a scan of the package finds. The step summary names the reason for each selected check, including the
  path behind any fallback. Tool-only jobs omit the scientific dependencies.
  Downloaded data are restored only for jobs that use them. CI commits
  auto-fixes before the push step receives its token and disables Git
  hooks for both the commit and the push. A fix needs a fresh passing
  run. An empty dependency mapping now fails the CI, security, or release
  summary. Check the declared job dependencies if this happens.
  [PR #2077](https://github.com/pymedphys/pymedphys/pull/2077),
  [PR #2706](https://github.com/pymedphys/pymedphys/pull/2706),
  [PR #2710](https://github.com/pymedphys/pymedphys/pull/2710)
- **[Contributor facing only]** Added the design document for the DICOM
  de-identification engine that will replace `pymedphys.dicom.anonymise` and
  experimental pseudonymisation
  (`lib/pymedphys/docs/contrib/info/deidentification-design.md`), covering its
  scope, conformance claims, architecture, target presets, decisions, and
  roadmap. Its requirements register,
  `pymedphys/_dicom/deidentify/requirements.toml`, records each "shall"
  paragraph of DICOM PS3.15 Annex E (2026e) verbatim and each best practice
  of the MIDI Task Group report in summary, with its status and the
  decisions, code, and tests that satisfy it. Its loader checks each entry's
  fields and statuses, and tests check that the decisions and code it cites
  exist, that pytest collects the tests it cites, and that it follows the
  edition of the generated tables. `pymedphys dev deid-matrix` generates the
  requirements-to-tests matrix from the register as Markdown, with the
  exclusions and the reason for each, and with each traced test's outcome
  when given pytest JUnit XML reports. The design document sets the scope of the
  first supported release: the Basic Profile with every preset and every
  option, each enabled once validated, through the library and the command
  line.
  [PR #2061](https://github.com/pymedphys/pymedphys/pull/2061), [PR #2101](https://github.com/pymedphys/pymedphys/pull/2101), [PR #2170](https://github.com/pymedphys/pymedphys/pull/2170), [PR #2192](https://github.com/pymedphys/pymedphys/pull/2192), [PR #2200](https://github.com/pymedphys/pymedphys/pull/2200), [PR #2852](https://github.com/pymedphys/pymedphys/pull/2852)
- **[Contributor facing only]** DICOM coordinate and dose tests use local synthetic fixtures; the validation record above retains the historical fixture provenance. [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- **[Contributor facing only]** `examples/` contains the gamma benchmark tooling behind the performance audit. The integration Doctests job runs its unit tests whenever `examples/` changes. [PR #2066](https://github.com/pymedphys/pymedphys/pull/2066)
- **[Contributor facing only]** The test suite now runs with `HOME` and
  `USERPROFILE` pointed at a temporary directory, so running the tests no
  longer rewrites the real `~/.pymedphys/config.toml` (the pseudonymisation
  tests previously stored their secret there) or reads `~/.streamlit`. The
  downloaded data cache is still shared, through `PYMEDPHYS_DATA_DIR`. Tests
  that wrote their outputs beside the cached data files now write to a
  temporary directory. `dev tests` and `dev doctests` bypass user logging
  configuration at startup, so a configured log file is not opened before
  pytest isolates the home directory.
  [PR #2042](https://github.com/pymedphys/pymedphys/pull/2042)
- **[Contributor facing only]** `--include-slow`, `--include-mosaiqdb`,
  and `--include-anthropic` add tests to the default selection. Use
  `--slow`, `--mosaiqdb`, `--pydicom`, and the new `--anthropic` to run
  only the selected groups. Combining them selects their union.
  With the `ai` extra, `--anthropic` checks that the API key can list a
  model without generating a reply. The live test skips when
  `ANTHROPIC_API_KEY` is unset. Older Anthropic SDKs may lack the model
  list API. On failure, retry in the locked development environment
  (Anthropic SDK 2.3.0), then check credentials, network access, and
  model availability locally. The test withholds model identifiers and
  error responses.
  [Issue #1902](https://github.com/pymedphys/pymedphys/issues/1902),
  [PR #1843](https://github.com/pymedphys/pymedphys/pull/1843),
  [PR #2042](https://github.com/pymedphys/pymedphys/pull/2042),
  [PR #2833](https://github.com/pymedphys/pymedphys/pull/2833)
- **[Contributor facing only]** `pymedphys dev tests <path>` now runs only the
  given file, directory, or test ID, relative to `lib/pymedphys` or the current
  directory. Previously the whole suite ran whatever path was given. Values of
  pytest options, including options that plugins register, are not mistaken
  for paths.
  [PR #2042](https://github.com/pymedphys/pymedphys/pull/2042)
- **[Contributor facing only]** `pyproject.toml` now configures pytest with
  strict markers, strict xfail, and a 900 second per-test timeout
  (`pytest-timeout`, added to the `tests` and `all` extras). The repository
  root is now the pytest rootdir, so test IDs in reports start with
  `lib/pymedphys/`.
  [PR #2042](https://github.com/pymedphys/pymedphys/pull/2042)
- **[Contributor facing only]** The Cypress end-to-end scaffolding under
  `lib/pymedphys/tests/e2e`, the `--cypress` option of `pymedphys dev tests`,
  and the `pymedphys dev cypress` command have been removed. The Streamlit GUI
  is now tested headlessly with `streamlit.testing.v1.AppTest` as part of the
  normal `pymedphys dev tests` run (`lib/pymedphys/tests/streamlit`).
  [PR #2035](https://github.com/pymedphys/pymedphys/pull/2035)
- **[Contributor facing only]** Both distributions declare
  `Apache-2.0 AND MIT AND CC-BY-3.0 AND LicenseRef-LOINC` under PEP 639.
  The five licence and notice files cover PyMedPhys, third-party code,
  the TCIA dictionary, LOINC terms, and DICOM content. Version 0.41.0
  declared only Apache-2.0. Build with Hatchling 1.27 or later. The
  distribution check verifies the expression, declarations, and files.
  The vendored logging backport for Python 3.7 and earlier is removed. [PR #2063](https://github.com/pymedphys/pymedphys/pull/2063), [PR #2360](https://github.com/pymedphys/pymedphys/pull/2360), [PR #2515](https://github.com/pymedphys/pymedphys/pull/2515), [PR #2611](https://github.com/pymedphys/pymedphys/pull/2611)
- **[Contributor facing only]** Publishing a GitHub release starts the
  Release workflow, the only route to PyPI. Release validation and one
  build run in parallel. The tag must be `v` followed by the package
  version. The build checks the sdist and its wheel, installs the wheel
  afresh, and checks imports and `pymedphys --version`. Integration
  builds use the same distribution checks. Publishing waits for all gates.
  The workflow verifies the published files against the build on Linux,
  Windows, and macOS, installs both formats, builds from source, tests
  the wheel with freshly resolved dependencies, and checks the GitHub
  release assets after uploading them. The summary requires every job to
  pass. Run `check_distributions.py` locally, adding `--published` for
  the post-publication checks, `--tests` to run the suite, and `--summary`
  for a report. If verification refuses a PyPI JSON listing larger than
  4 MiB or a truncated response, check the index before retrying.
  [PR #1961](https://github.com/pymedphys/pymedphys/pull/1961),
  [PR #2060](https://github.com/pymedphys/pymedphys/pull/2060),
  [PR #2064](https://github.com/pymedphys/pymedphys/pull/2064),
  [PR #2074](https://github.com/pymedphys/pymedphys/pull/2074),
  [PR #2077](https://github.com/pymedphys/pymedphys/pull/2077),
  [PR #2725](https://github.com/pymedphys/pymedphys/pull/2725)
- **[Contributor facing only]** The `pymedphys dev build` command has been
  removed. It drove a PyOxidizer and Electron desktop build whose Electron
  app, PyOxidizer configuration, and `build` extra had already been removed,
  so it could only fail.
  [PR #2053](https://github.com/pymedphys/pymedphys/pull/2053)
- **[Contributor facing only]** A mention of `@claude` in an issue, comment,
  or review can start the Claude Code job if the author is an owner,
  member, or collaborator. On issue assignment the author is the original
  issue writer. The action checks the human triggering the workflow for
  write or admin access. A maintainer can request assistance in a new
  comment. This replaces the Claude 3 Opus assistant that responded to
  any issue comment containing “claude”. Claude Opus 5.5 uses the action’s
  default tools. CI tests the commits it pushes. The action cannot run
  repository code or modify `.github/workflows/`.
  [PR #1928](https://github.com/pymedphys/pymedphys/pull/1928),
  [PR #1997](https://github.com/pymedphys/pymedphys/pull/1997),
  [PR #2071](https://github.com/pymedphys/pymedphys/pull/2071),
  [PR #2755](https://github.com/pymedphys/pymedphys/pull/2755)
- **[Contributor facing only]** Development uses uv instead of Poetry: `uv.lock` pins the development environment, `pymedphys dev propagate` exports the requirements files from it, and hatchling builds the package. Separate GitHub Actions workflows for unit and integration tests, linting, type checking, pre-commit, documentation, security scanning with pip-audit, Bandit, and zizmor, dependency updates, and releases replace the single `Library` workflow. [PR #1961](https://github.com/pymedphys/pymedphys/pull/1961), [PR #2034](https://github.com/pymedphys/pymedphys/pull/2034)
- **[Contributor facing only]** The `lint` dependency group includes `mypy` and the `types-python-dateutil`, `types-PyYAML`, `types-requests`, `types-tabulate`, and `types-toml` stubs, so CI's advisory mypy check uses locked versions. The full unit-test matrix covers every supported Python version on Ubuntu, macOS, and Windows. Dependabot proposes grouped weekly updates of the GitHub Actions, and the weekly Python dependency-update workflow regenerates the derived files and runs the non-slow tests, the documentation build, and the wheel checks before opening its pull request. `SECURITY.md` says how to report a vulnerability. [PR #2037](https://github.com/pymedphys/pymedphys/pull/2037), [PR #2145](https://github.com/pymedphys/pymedphys/pull/2145)

### Executed-test coverage evidence

Pydicom coverage metadata requires at least one executed test; reports containing only skipped cases no longer count as successful validation.
[PR #2714](https://github.com/pymedphys/pymedphys/pull/2714)


## [0.41.0]

### New features and enhancements

- PyMedPhys now includes its own custom, `numba`-accelerated implementation of
  multilinear interpolation. You can find the technical reference
  [here](https://docs.pymedphys.com/en/latest/users/ref/lib/interp.html).
  This was implemented for the following reasons:
    - The PyMedPhys implementation gives a 5-8x speed boost over EconForge's
     `interplation` and 10-70x over Scipy's `RegularGridInterpolator`. See
      the technical reference page for a performance comparison.
    - At the time of writing, EconForge's `interpolation` appears incompatible
      with `numba>=0.60`.
    - Removing an additional dependency (namely, EconForge's `interpolation`)
      is generally better for maintenance, holding all else equal.

### (Potentially) breaking changes.

- **WARNING**: Updating to `scipy >= 1.11` introduced changes to test
  baselines for the electron factors algorithm. This occurred without any
  `pymedphys` code changes. Changes in baseline on the order of ~0.5% have
  been observed to be, but we cannot guarantee that changes in a given
  electron factor calculation do not exceed 0.5%. If you do use this
  algorithm, we strongly recommend that you compare current results with
  previously known results and report any large deviations
  [here](https://github.com/pymedphys/pymedphys/issues/1858)

## [0.40.0]

### New features and enhancements

- The gamma tool now utilises [EconForge's `interpolation`](https://github.com/EconForge/interpolation.py)
  package by default. Initial testing shows improvements in gamma calculation
  times by approximately a factor of 4. [PR #1761](https://github.com/pymedphys/pymedphys/pull/1761)
- Improvements to Elekta TRF decoding. [PR #1773](https://github.com/pymedphys/pymedphys/pull/1773)
- The Pinnacle Export Tool has been added to the stable API and is no longer considered experimental.
  [PR #1803](https://github.com/pymedphys/pymedphys/pull/1803)

### Bug fixes

- The Pinnacle Export Tool now supports the `inverse_grey` ROI display colour. [PR #1784](https://github.com/pymedphys/pymedphys/pull/1784)

### Experimental API changes

- To simplify maintenance, all experimental modules other than `pseudonymise`, `quickcheck` and `streamlit` have been
  removed. These may be added back upon request.

## [0.39.3]

### News around this release

- This is the version of PyMedPhys reviewed for PyMedPhys' first publication
  within the [Journal of Open Source Software (JOSS)](https://joss.theoj.org/).
  The paper can be accessed [here](https://joss.theoj.org/papers/10.21105/joss.04555)

## [0.39.2]

### Bug fixes

- Utilise pylibjpeg-libjpeg 1.3.2 or greater (Current libjpeg version for Apple
  M1 compatibility)
- `pymedphys dicom anonymise` now produces DICOM conformant patient names in
  the anonymised result.
  - Shout out to
    [Rebecca Moylan](https://www.linkedin.com/in/rebecca-moylan-9a4721a3/) and
    [Stephen Smith](https://www.linkedin.com/in/stephen-smith-b17686147/) for
    the bug report! Thank you!

## [0.39.1]

### Release Notes

- A release intended for use by JOSS, however, a subsequent release was
  utilised instead.

## [0.39.0]

### New features and enhancements

- The Gamma tool now utilises the `logging` module. The `quiet` parameter for
  `pymedphys.gamma` is deprecated but its use is non-breaking (for now).
- The `pymedphys.electronfactors` has been added back in to the public API in
  [Pull Request](https://github.com/pymedphys/pymedphys/pull/1719).

### Non-API changing enhancements

- The `dev` extra has been reduced and an additional extra `all` has been added:
  [Pull Request](https://github.com/pymedphys/pymedphys/pull/1710)

## [0.38.0]

### News around this release

- [Phillip Chlap](https://github.com/pchlap) has joined as a pymedphys Maintainer
- Thanks to [Cedric](https://github.com/cedricbelanger) for reporting and fixing DICOM coordinates bug: [Discourse](https://pymedphys.discourse.group/t/gamma-index-calculation-possible-issues/191/2)
- Privacy related bug within the experimental components of pymedphys (not stable) has been fixed. See bug fix notes.

### Bug Fixes

- Pseudonymise was susceptible to brute-force reversal, mitigated in [Pull Request](https://github.com/pymedphys/pymedphys/pull/1580)
- DICOM Coordinates
  - Fix pixel spacing bug [Pull Request](https://github.com/pymedphys/pymedphys/pull/1571)
- Pinnacle Export Tool
  - Write DICOM files to be more compatible with other software [Pull Request](https://github.com/pymedphys/pymedphys/pull/1578)
- Daily Winston-lutz
  - Small workaround [Pull Request](https://github.com/pymedphys/pymedphys/pull/1565)

### New features and enhancements

- Pinnacle Export Tool
  - A new CLI option is provided to append the patient MRN to the output path for convenience. Thanks [crewso](https://github.com/crcrewso) for submitting this [Pull Request](https://github.com/pymedphys/pymedphys/pull/1608)

## [0.37.1]

### Bug fixes

- Make it so that Mephysto files that have non-unicode characters can still
  be opened.
- Varying penumbra and ball bearing diameter within the Monthly WLutz
  application now accepts floating point numbers as well as numbers smaller
  than the default.
- Fixed a bug where `Delivery.from_monaco` wouldn't be able to load beams
  where the stop angle of one beam was +180 and the start angle of the
  subsequent beam was -180 (or visa-versa). The conversion from IEC to bipolar
  is now handled on a "per-beam" basis. This bug affected the MetersetMap
  application.

### Non-API changing enhancements

- The daily WLutz application can now have its bb size configured.
- Site can now be passed as a URL parameter to the daily WLutz application.
- Improved error messaging around the configuration of the iView machine alias.

## [0.37.0]

### News around this release

- [Jake Rembish](https://github.com/rembishj) has been undergoing his PhD with
  the output of his work being contributed to PyMedPhys. This release coincides
  with the culmination of Jake's PhD and this version will be the one
  referenced within his dissertation. It has been brilliant to see both Jake
  and his project grow to be what it is today. Thank you Jake 😊.

### Breaking changes

- The configuration for the TRF CLI now utilises the centralised `config.toml`
  file instead of the prior `CSV` files.

### New features and enhancements

- A range of applications have been added to and improved on within the
  PyMedPhys GUI.
  - A Daily WLutz application was added which utilises the air cavity within
    an iso-cube, combined with morning run-up beams (as arcs) to record the
    beam position at every gantry angle for each photon beam each morning.
  - A range of configuration improvements, making more applications more widely
    able to be utilised. Of particular note are Jake's transfer check and
    weekly check applications which were written as a part of his PhD.
  - A QCL investigator tool, allowing one to produce plots and break downs
    of numbers of QCLs broken down either by QCL type, or the user who
    completed them.
  - An extend ct application was added providing the means to duplicate slices
    superiorly and inferiorly.
  - An application for the viewing of back-end iView jpg images.
  - An application for tweaking the WLutz algorithm options from iView back-end
    jpg images.
  - A range of fixes and improvements within the WLutz Arc and the MetersetMap
    applications.
- The docs are now distributed with the PyMedPhys package. These are accessible
  by opening `http://localhost:8501/docs/index.html` after running
  `pymedphys gui`. In the future it is intended to make this link more
  accessible.
- A range of error messaging has been improved. Of particular benefit to new
  users is the error message that occurs when a dependency is missing.
- The ball-bearing finding component of the WLutz algorithm was tweaked to
  be able to also support the finding of air-cavities within an iso-cube.
- The testing suite around Mosaiq was built upon and extended across the
  breadth of PyMedPhys.
- Fixed a bug which was making `pymedphys.Delivery.from_mosaiq` non functional.
- Fixed a bug where some TRF files where not able to be decoded. Thank you
  LipTeck for [the bug report](https://pymedphys.discourse.group/t/request-to-use-file-name-for-missing-field-id-and-field-name-in-trf/156/6).
- The `pymedphys.trf.identify` interface was moved out of beta. See the
  documentation for this newly stable API over at <https://docs.pymedphys.com/lib/ref/trf.html>.
- Improved the robustness of the internal `extend ct` routines.
- **[Contributor facing only]** created `pymedphys dev mssql` which boots up
  a docker image of the Developer edition of Microsoft SQL. This is for
  utilisation by the Mosaiq testing suite.
- **[Contributor facing only]** made `pymedphys dev tests --cypress`
  automatically include the options `-v` and `-s` for displaying the `cypress`
  printouts during testing as well as `--reruns 5` so that the test
  automatically reruns on failure in alignment with the CI procedure.

## [0.36.1]

### New features and enhancements

- Added the `icom` installation option which can be run by calling
  `pip install pymedphys[icom]==0.36.1`. This will install only the
  dependencies needed for the iCom listener.

## [0.36.0]

### News around this release

- We have a new team member, [Derek Lane](https://github.com/dg1an3) he has
  undergone swathes of work around improving the long term maintenance of the
  Mosaiq SQL code. Thank you Derek! 🎉 🎈 🥳.
- [Matt Jennings](https://github.com/Matthew-Jennings) has rejoined the team,
  picking up his previous hat of Maintainer, great to have you back Matt 😊.

### Breaking changes

- The modules `pymedphys.electronfactors` and `pymedphys.wlutz` were removed
  from the public API.
  - There did not appear to be any usage of these modules outside of Cancer
    Care Associates.
  - The electron factors module can be re-exposed upon request.
  - The Winston Lutz module is undergoing a significant re-work and will be
    re-exposed in its new form once complete.
- There have been a range of changes to the previously undocumented Mosaiq
  database connection and execution API.
  - `pymedphys.mosaiq.connect` now returns a `Connection` object instead of a
    `Cursor` object. This was so as to align with PEP0249. See <https://github.com/pymedphys/pymedphys/pull/1352>.
  - All instances where previously the argument name within a function or
    method was `cursor` have been changed to `connection`.
  - Previously a server and port could be provided to `pymedphys.mosaiq.connect`
    by passing it as a colon separated string, for example `"localhost:1234"`.
    This is no longer the case. Now, hostname and port need to be provided
    separately. There are also three extra arguments, `alias`, `username`, and
    `password`. See either the docs <https://docs.pymedphys.com/lib/ref/mosaiq.html>
    or the docstring for more details <https://github.com/pymedphys/pymedphys/blob/a124bc56fb576456cc6eec44a711ebd478a995f3/lib/pymedphys/_mosaiq/api.py#L33-L79>.
  - Removed `pymedphys.mosaiq.qcls`.
- **[Contributor facing only]** replaced `pymedphys dev tests --pylint` with
  `pymedphys dev lint`.

### New features and enhancements

- Added CLI argument for setting the hostname on the DICOM listen server. For
  example `pymedphys dicom listen 7779 --host 127.0.0.1`.
- Added DICOM send functionality to DICOM connect module and made it available on the CLI. For example `pymedphys dicom send 127.0.0.1 7779 path\to\dicom\*.dcm`
- A range of application changes and improvements. The PyMedPhys app can be
  accessed by running `pymedphys gui`.
- **[Streamlit users only]** A CLI command `pymedphys streamlit run` was added
  to facilitate utilising the custom PyMedPhys patches on the streamlit server
  for arbitrary streamlit apps. See <https://github.com/pymedphys/pymedphys/issues/1422>.
- **[Contributor facing only]** Added the following contributor CLI tools/options:
  - `pymedphys dev tests --mosaiqdb`, to load up the tests that depend on having
    a Microsoft SQL server running. Thanks to [Derek Lane](https://github.com/dg1an3)
    for all of his work building the Mosaiq CI workflow and the first set of
    Mosaiq tests.
  - `pymedphys dev doctests`, run doctests.
  - `pymedphys dev imports`, verify optional import logic by creating a clean
    Python install and attempting to import all modules.
  - `pymedphys dev lint`, run pylint.
  - `pymedphys dev cypress`, load up Cypress for interactively writing and
    running the end-to-end tests.

### Misc changes

- Significant work was undergone to improve the documentation layout. Thanks to
  [Matt Jennings](https://github.com/Matthew-Jennings) for all his work here.
- How Mosaiq username and passwords are saved has been updated. This will
  result in these credentials being requested once more.

## [0.35.0]

### News around this release

- PyMedPhys now has a Discourse group at <https://pymedphys.discourse.group>.
  The goal for this group is to build a community where we can discuss and
  collaborate around all things related to PyMedPhys.

### Breaking changes

- **Developer facing only**: The `--live` parameter within `pymedphys dev docs`
  has been removed.

### New features and enhancements

- `pymedphys dicom listen` stores incoming DICOM objects in a directory
  hierarchy: PatientID/Study Instance UID/Series Instance UID aligning with the
  DICOM Q/R hierarchy, and more suitable for use with tools like dicompyler and
  OnkoDICOM. See PR [#1208](https://github.com/pymedphys/pymedphys/pull/1208)
  for more details.

```{note}
This `pymedphys dicom listen` adjustment changes where a 3rd party or in-house
program would expect to find the DICOM data on the file system compared to the
previous release.

Please raise an issue on GitHub
<https://github.com/pymedphys/pymedphys/issues/new> if you believe changes like
this in the future should be considered a breaking change.
```

- Documentation now uses the new [Jupyter Book](https://jupyterbook.org/) tool
  from the [Executable Book Project](https://executablebooks.org/). Among other
  things this has enabled:
  - Live running of notebook documentation using
    [Thebe](https://thebelab.readthedocs.io/)
  - Discourse commenting now available directly within the hosted documentation
  - The ability to utilise the expanded
    [MyST](https://jupyterbook.org/v1/content/myst.html) Documentation formatting.
- Increased docstring coverage of public functions
- Installation on MacOS (Intel) has been simplified and is now the same as for
  other platforms, thanks to [@termim](https://github.com/termim) who has taken
  on the mantle of maintaining `pymssql`. See PR
  [pymssql#677](https://github.com/pymssql/pymssql/pull/677) for more details.
- Streamlit development now supports reloading during development across the
  whole PyMedPhys library. See PR
  [#1202](https://github.com/pymedphys/pymedphys/pull/1202) for more details.
- A pre-release binary has been built and CI infrastructure around it has begun
  being built. Watch this space for a future release where it will be
  officially distributed. See PR
  [#1192](https://github.com/pymedphys/pymedphys/pull/1192) for more details.
- Create a [`__main__.py`](https://github.com/pymedphys/pymedphys/blob/56667dc84a532179f37a486e61663736c0f43eae/lib/pymedphys/__main__.py#L1-L19)
  so that the PyMedPhys CLI can be called using `python -m pymedphys`.
  - This is to support running the GUI and the tests within the binary.
- Created a `requirements-user.txt`, this will allow users to install PyMedPhys
  from the repo while using the exact dependencies that are being tested within
  the CI. See PR [#1266](https://github.com/pymedphys/pymedphys/pull/1266) for
  more details.
- `pymedphys dev propagate` had the `--copies` and `--pyproject` flags added.
  This allows for subsections of propagate to be undergone instead of the whole
  procedure.

### Bug fixes

- CLI initialisation was delayed by unused tensorflow imports
- Pseudonymisation of Decimal String (e.g. Patient Weight) was failing. See
  [#1244](https://github.com/pymedphys/pymedphys/pull/1244) for more details.
- Pseudonymisation of Date, Time or DateTime elements with embedded UTC offsets
  would fail.
- Improved Mosaiq username and password login. Thank you
  [@nickmenzies](https://github.com/nickmenzies) for reporting. See PR
  [#1199](https://github.com/pymedphys/pymedphys/pull/1199) for more details.
- `pymedphys gui` will use the Python used to run the CLI to boot streamlit as
  opposed to the streamlit able to be found on the user's PATH. See
  [pymedphys/\_gui.py](https://github.com/pymedphys/pymedphys/blob/56667dc84a532179f37a486e61663736c0f43eae/lib/pymedphys/_gui.py#L48-L56) for
  more details. This is to support booting the GUI within the binary.
- `dateutil` dependency was removed for compatibility reasons with Streamlit's
  cache. This tool was replaced with an equivalent tool within `pandas`. See
  [pymedphys/\_trf/manage/identify.py](https://github.com/pymedphys/pymedphys/blob/56667dc84a532179f37a486e61663736c0f43eae/lib/pymedphys/_trf/manage/identify.py#L31-L66)
  for more details.
- A range of fixes for the testing infrastructure for the case where the
  pymedphys CLI isn't on the user's path.
  - This was to support testing within the binary infrastructure.

### Library structure changes

- All GUI tools that are labelled experimental are now appropriately located
  within the experimental part of the library.

## [0.34.0]

### News around this release

- 🚀 Stuart Swerdloff ([@sjswerdloff](https://github.com/sjswerdloff)) has
  agreed to come on board as a maintainer of PyMedPhys. Thank you Stuart! You
  have been a massive help and encouragement.
- Created an online PyMedPhys GUI. It is accessible from
  <https://app.pymedphys.com>. This is in its early stages and most parts of
  the online GUI are not optimised for use in this fashion.
  - Of note, its main purpose is to demonstrate the GUI functionality. If you
    wish to begin using this GUI in your centre install PyMedPhys on your local
    machine and then start it by calling `pymedphys gui` within a
    terminal/command prompt.
  - The online demo GUI should not have sensitive information submitted to it.
- [@matthewdeancooper](https://github.com/matthewdeancooper) uploaded his
  Masters thesis on deep learning auto-segmentation to
  [the docs](https://docs.pymedphys.com/en/latest/users/background/autocontouring.html#details).
- PyMedPhys was featured in a talk at the ACPSEM 2020 Summer School. Both the
  [video](https://simonbiggs.net/acpsem-summer-school-2020-video) and
  [slides](https://simonbiggs.net/acpsem-summer-school-2020-slides) are
  available online.

### "Stable" API changes

#### Breaking changes

- The parameter `fraction_number` within `pymedphys.Delivery.from_dicom` and
  `pymedphys.Delivery.to_dicom` has been changed to `fraction_group_number`.
- The name of the first argument to `pymedphys.Delivery.from_dicom` has been
  changed from `dicom_dataset` to `rtplan`. It now also accepts either a
  `pydicom.Dataset` or a filepath.
- A range of files utilised by `pymedphys.data_path` and related functions
  that contained the words "mudensity", "mu-density", or "mu_density" have
  been replaced with "metersetmap".
- The exceptions that `pymedphys.Delivery.from_mosaiq` raises when either
  no entry in Mosaiq is found (`NoMosaiqEntries`) or multiple entries are found
  (`MultipleMosaiqEntries`) now both inherit from `ValueError` instead of the
  base `Exception` class.

#### Deprecations

- All instances of `mudensity` have been replaced with `metersetmap`. The
  `mudensity` API is still currently available, but it will be removed in a
  future release.
- `pymedphys.Delivery.from_logfile` has been renamed as
  `pymedphys.Delivery.from_trf`. The previous name is still temporarily
  available but it will be removed in a future release.

#### New features

- Added CLI `pymedphys dicom listen` [#1161](https://github.com/pymedphys/pymedphys/pull/1161).
  This begins a DICOM listener which will store the DICOM files sent to it to
  disk. It accepts the arguments `--port`, `--aetitle`, and
  `--storage_directory`. Thanks [@pchlap](https://github.com/pchlap)!

#### Bug fixes

- Sometimes a range of DICOM API calls would require the downloading of a
  baseline DICOM dictionary. This is now distributed with the library.

### GUI changes

#### Logistics changes

- `pymedphys gui` now boots up a multi application index. This index breaks
  applications up into five categories, mature, maturing, raw, beta, and
  experimental.

#### Pseudonymise

- A new pseudonymise application has been created. This allows users to drag
  and drop DICOM files into the GUI and then download the resulting DICOM file
  in its pseudonymised form. Thanks
  [@sjswerdloff](https://github.com/sjswerdloff)!

#### MetersetMap

##### New Features

- The MetersetMap comparison application (which used to be MU density) is now
  able to work with a bare bones configuration file which can be used by just
  dragging and dropping TRF and DICOM files for comparison. See
  [#1117](https://github.com/pymedphys/pymedphys/pull/1117#issue-513765705)
  for details of the configuration file needed.
- Path configuration now supports expansion of `~` to the users home directory.

##### Bug fixes

- In some cases a patient having a middle name would cause the DICOM file
  upload method to crash. Thanks [@mchamberland](https://github.com/mchamberland)
  for reporting in [#1137](https://github.com/pymedphys/pymedphys/issues/1137)
  and thanks [@sjswerdloff](https://github.com/sjswerdloff) for the prompt fix
  in [#1144](https://github.com/pymedphys/pymedphys/pull/1144)!

#### Experimental applications

- A new "anonymise monaco" application has been exposed. This allows the
  back-end Monaco filesystem to be anonymised in such a way that Monaco can
  still open and work with the contents.
- A new "dashboard" application has been exposed. This connects to multiple
  Mosaiq sites and displays the QCLs across each site.
- A new "electrons" application has been exposed. This reads Monaco back-end
  files, extract the electron insert shape and then predicts the corresponding
  insert output factor.
- A new "iviewdb" application has been exposed. This allows for exploration of
  the iView database.
- Work has begun on a new Winston Lutz Arc GUI.

### Configuration changes

#### New keys

- `~/.pymedphys/config.toml` should now include a `version = 1` entry. This
  is to support undergoing breaking changes within `config.toml` but allowing
  PyMedPhys to still read in old configuration files without issue.
- For use within the up-coming Winston-Lutz Arc GUI a new key
  `site.export-directories.iviewdb` has been created.

### Beta API changes

- Nil

### Experimental API changes

#### Breaking changes

- Removed `pymedphys experimental gui`.

#### New Features

- Within `pymedphys.experimental.pseudonymisation` both `pseudonymise` and
  `is_valid_strategy_for_keywords` were added. `pseudonymise` provides
  a convenient simple API for pseudonymisation. See [the API docs](https://docs.pymedphys.com/en/latest/users/ref/lib/experimental/pseudonymisation.html#api)
  for more information. Credit to [@sjswerdloff](https://github.com/sjswerdloff)
  for all his work here.

### Developer facing API changes

- The pymedphys library directory has moved to `lib/pymedphys`.
  After this move you will need to rerun `poetry install -E dev`
- The development branch of pymedphys has moved from [master](https://github.com/pymedphys/pymedphys/tree/master)
  to [main](https://github.com/pymedphys/pymedphys/tree/main)
- Documentation is now stored within the library, moving from `docs` to
  `lib/pymedphys/docs`
- Docs can now be built, viewed, and updated with hot-reloading by running
  `poetry run pymedphys dev docs --live`.
- The output directory for the docs building can now be controlled by passing
  an `--output` flag to `pymedphys dev docs`.
- A new CLI utility that propagates a range of files that depend upon each
  other files within the repo are "propagated" by calling
  `poetry run pymedphys dev propagate`. The files created/updated by this
  command are `lib/pymedphys/_version.py`, `requirements.txt` and
  `requirements-dev.txt`, `lib/pymedphys/.pylintrc`,
  `lib/pymedphys/docs/README.rst`, `lib/pymedphys/docs/CHANGELOG.md`, and the
  'extras' field within `pyproject.toml`.
- `pymedphys dev tests` includes simplified flags. `--run-only-slow` can
  be undergone with `--slow`, `--run-only-yarn` with `--cypress`,
  `--run-only-pydicom` with `--pydicom`, and `--run-only-pylinac` with
  `--pylinac`.
- Within cypress end to end testing the custom `cy.start` command now has a
  parameter `app` which refers to the URL app key of the application to be
  tested `http://localhost:8501/?app=${app}`.

## [0.33.0]

### "Stable" API changes

#### Installation changes

- To install pymedphys with all of its user dependencies now the following
  needs to be run:

```bash
pip install pymedphys[user]
```

- When `pip install pymedphys` is called, PyMedPhys will now be installed with
  minimal/no dependencies.
  - Pull request [#1036](https://github.com/pymedphys/pymedphys/pull/1036)

### Beta API changes

Nil

### Experimental API changes

#### Breaking changes

- Removed a range of unmaintained experimental package APIs; film, collimation,
  sinogram, and Profile. The underlying code has not been removed, but they
  are no longer exposed through the APIs.

#### Bug fixes

- Made it so that `import pymedphys.experimental` does not raise an
  `ImportError` when an optional dependency has not been installed.
  - Issue [#1035](https://github.com/pymedphys/pymedphys/issues/1035)
  - Pull request [#1036](https://github.com/pymedphys/pymedphys/pull/1036)
- Fixed a bug where pseudonymisation wouldn't work when in cases of identifying
  sequences.
  - Issue [#1034](https://github.com/pymedphys/pymedphys/issues/1034)
  - Pull request [#1038](https://github.com/pymedphys/pymedphys/pull/1038)

#### New Features

- Created a Mosaiq QCL dashboard that reads the QCLs from multiple Mosaiq
  installs across multiple sites. [\_gui/streamlit/dashboard.py#L20-L78](https://github.com/pymedphys/pymedphys/blob/d0dbaf3d8ac15690602e3c92ab19704d450dad5a/pymedphys/_gui/streamlit/dashboard.py#L20-L78)

### Internal Changes

- Made it so that when developing streamlit apps an autoreload function can
  be used to have the streamlit app update on dependency changes.
  [\_streamlit/rerun.py#L89-L96](https://github.com/pymedphys/pymedphys/blob/d0dbaf3d8ac15690602e3c92ab19704d450dad5a/pymedphys/_streamlit/rerun.py#L89-L96)
  - See discussion over on [streamlit's issue tracker](https://github.com/streamlit/streamlit/issues/653#issuecomment-678954708)
- Internal Mosaiq connection function now accepts custom functions for
  prompting the user for their database username, password, and prompting the
  user with responses. [\_mosaiq/connect.py#L134-L147](https://github.com/pymedphys/pymedphys/blob/d0dbaf3d8ac15690602e3c92ab19704d450dad5a/pymedphys/_mosaiq/connect.py#L134-L147)
  - This was utilised for connecting to a fresh database within streamlit.
    [\_streamlit/mosaiq.py#L20-L50](https://github.com/pymedphys/pymedphys/blob/d0dbaf3d8ac15690602e3c92ab19704d450dad5a/pymedphys/_streamlit/mosaiq.py#L20-L50)
- Created tool to manage `pyproject.toml` extras. [scripts/propagate-extras.py#L26-L51](https://github.com/pymedphys/pymedphys/blob/d0dbaf3d8ac15690602e3c92ab19704d450dad5a/scripts/propagate-extras.py#L26-L51)
  - See discussion on the poetry
    [issue tracker](https://github.com/python-poetry/poetry/issues/1644#issuecomment-688256688)
    for more details.

## [0.32.0]

### "Stable" API changes

#### Bug fixes

- Fixed bug in the PyMedPhys trf decoding logic where leaf pairs 77, 78, 79,
  and 80 on the Y2 bank were decoded into having the wrong sign.
  - See issue [#968](https://github.com/pymedphys/pymedphys/issues/968) and
    pull request [#970](https://github.com/pymedphys/pymedphys/pull/970) for
    more details.

#### Breaking changes

- `config.toml` has undergone a few breaking changes.
  - See [the example](https://github.com/pymedphys/pymedphys/blob/1241924d027163fccdc95750db0c984805bb83d4/site-specific/cancer-care-associates/config.toml)
    for a working config file.
  - See below for a comparison highlighting the key differences.

```toml
# Previous version
[[site]]
name = "rccc"
escan_directory = '\\pdc\Shared\Scanned Documents\RT\PhysChecks\Logfile PDFs'

    [[site.linac]]
    name = "2619"
    icom_live_directory = '\\rccc-physicssvr\iComLogFiles\live\192.168.100.200'


# New version
[[site]]
name = "rccc"

    [site.export-directories]
    escan = '\\pdc\Shared\Scanned Documents\RT\PhysChecks\Logfile PDFs'
    anonymised_monaco = 'S:\DataExchange\anonymised-monaco'
    icom_live = '\\rccc-physicssvr\iComLogFiles\live'

    [[site.linac]]
    name = "2619"
    ip = '192.168.100.200'
```

#### New Features

- Two new optional keywords were added to `pymedphys.dicom.anonymise`. These
  are `replacement_strategy` and `identifying_keywords`. This was designed to
  support alternative anonymisation methods. The API to the anonymise function
  is being flagged for a rework and simplification for which a breaking change
  is likely to occur in the near future.
- Added ability to configure logging via `config.toml`.

#### Data file changes

Refers to the data files accessible via `pymedphys.data_path`,
`pymedphys.zip_data_paths`, and `pymedphys.zenodo_data_paths`.

- The data file `pinnacle_test_data_no_image.zip` was removed and its contents
  were moved into `pinnacle_test_data.zip`.
- Data files `treatment-record-anonymisation.zip`, `negative-mu-density.trf`,
  and `trf-references-and-baselines.zip` were added.

### Beta API changes

Nil

### Experimental API changes

#### New Features

- Added pseudonymisation as an experimental extension of anonymise.
  - This API is undergoing refinement, however in its current form it is
    accessible via
    `pymedphys.experimental.pseudonymisation.pseudonymisation_dispatch`
    and `pymedphys.experimental.pseudonymisation.get_default_pseudonymisation_keywords`.
    These are designed to be passed to the new keywords `replacement_strategy`
    and `identifying_keywords` within `pymedphys.dicom.anonymise`.
  - The pseudonymisation strategy uses SHA3_256 hashing for text and UIDs, date
    shifting for dates, and jittering for Age. The intent is to enable sets of
    data that are correlated to remain correlated, and to prevent uncorrelated
    patient/study/series from clashing.
- Added experimental pseudonymisation CLI. Callable via
  `pymedphys experimental dicom anonymise --pseudo path/to/dicom.dcm`

- Added `pymedphys experimental gui`. This is a testing ground for new GUIs
  that are intended to appear within `pymedphys gui` in the future. The GUIs
  exposed under this experimental scope are minimally tested.
  - At this point in time, the new GUIs include a GUI index, an electron
    insert factor prediction tool, and a Monaco anonymisation tool.

#### Bug Fixes

- Pinnacle Export Tool now allows for the trial to be set using the CLI.
  See issue [#973](https://github.com/pymedphys/pymedphys/issues/973)
  and pull request [#995](https://github.com/pymedphys/pymedphys/pull/995) for
  more details.
- Fixed bug where the dose grid in the Pinnacle Export Tool was only correct
  when patients were in HFS. See
  [#929](https://github.com/pymedphys/pymedphys/pull/929) for more details.

## [0.31.0]

### "Stable" API changes

#### Critical bug fixes

- Fixed bug where `pymedphys dicom anonymise` and `pymedphys.dicom.anonymise`
  would not anonymise nested tags. Thanks
  [sjswerdloff](https://github.com/sjswerdloff) for finding and fixing
  [#920](https://github.com/pymedphys/pymedphys/pull/920).

#### Breaking changes

- Removed the `--publish` option from CLI `pymedphys dev docs`.
- Moved `pymedphys logfile orchestration` to `pymedphys trf orchestrate`

#### New features

- `pymedphys.zenodo_data_paths` has a new optional parameter `filenames` that
  can be used to only download some files.
- `pymedphys.data_path` has a new optional parameter `hash_filepath` which can
  be used to provide a custom hash record.
- Added usage warning to the MU Density GUI.

#### Deprecations

- `pymedphys.read_trf` has been replaced with `pymedphys.trf.read`. The old
  API is still available, but will be removed in a future version.

#### Bug fixes

- Cache data downloads now also retry when a `ConnectionResetError` occurs.

### Beta API changes

#### New features

- A new `pymedphys.beta` module created. This is intended to allow a section
  of the API to be exposed and iterated on but having breaking changes not
  induce a major version bump (when PyMedPhys goes to `v1.0.0+`)
- Added `pymedphys.beta.trf.identify` to allow the usage of Mosaiq to identify
  a trf logfile.

### Experimental API changes

#### Breaking changes

- Instances of `labs` has been changed to `experimental`. This affects all
  imports from the labs and the CLI usage.

#### Bug fixes

- Fixed issue with Pinnacle Export Tool crashing when an image is missing from
  the archive.

## [0.30.0]

### Breaking changes

- Removed the proof of concept `pymedphys bundle` CLI as well all of its
  associated code.
- Removed a range of unused files from the `pymedphys.data_path` API.
- The previous install options `pip install pymedphys[pytest]` and
  `pip install pymedphys[pylint]` have been removed and replaced with
  `pip install pymedphys[tests]`.

### New Features

- Added a new toolbox for retrieving PTW Quickcheck measurement data and write
  it to a csv file.
  `pymedphys labs quickcheck to-csv your.quickcheck.ip path/to/output.csv`
  - See [labs/quickcheck/qcheck.py](https://github.com/pymedphys/pymedphys/blob/2d5148e2eabce3a6a4fd54e43e7dc8d4e050f5ed/pymedphys/labs/quickcheck/qcheck.py)
- Added `pymedphys dev tests` to the CLI.
  - Moved all of tests into the pymedphys repo itself. Now the automated
    testing suite is able to be run from a pypi install.
  - This CLI has options such as `--run-only-pydicom`, `--run-only-slow`, and
    `--run-only-pylinac` so that upstream tools can run tests on this
    downstream project.
  - These extra options are directly passed through to `pytest`. To achieve
    this, made the `pymedphys` CLI be able to optionally handle arbitrary
    commands.
- Made the Zenodo download tool retry up to four times should the download
  fail.
- Added DICOM helpers functionality and updated the Mosaiq helpers as a part of
  the UTHSCSA TPS/OIS comparison project. Not yet exposed as part of the API.
  See [\_mosaiq/helpers.py#L353-L482](https://github.com/pymedphys/pymedphys/blob/2d5148e2eabce3a6a4fd54e43e7dc8d4e050f5ed/pymedphys/_mosaiq/helpers.py#L353-L482)
- Added more debugging strings to the iCOM CLI. See these outputs by running
  `pymedphys --debug icom listen external.nss.ip.address your/output/directory`
  - These were added to support remotely debugging the iCOM listen software.
    To see the conversation around debugging that tool see the
    [PyMedPhys forum discussion](https://groups.google.com/forum/#!topic/pymedphys/2LczVpmc_Ak)
- Format of MU in logging display now rounded to one decimal.

### Dependency changes

- Now depending on `pylibjpeg-libjpeg` in order to decode lossless-jpeg files.
- `m2r` is no longer used to build the docs.
- No longer using `tox` for tests.

### Bug fixes

- Fixed an issue where the iCOM listener could not handle Machine IDs that
  were not entirely an integer.
  - See [\_icom/mappings.py#L6](https://github.com/pymedphys/pymedphys/blob/2d5148e2eabce3a6a4fd54e43e7dc8d4e050f5ed/pymedphys/_icom/mappings.py#L6)
    for changes.
  - See the [PyMedPhys forum discussion](https://groups.google.com/d/msg/pymedphys/2LczVpmc_Ak/c5nUeUfQAQAJ) for details.
- Fixed a case where on some Windows environments `pymedphys dev docs` would
  not run.
- Fixed a case where on some Windows environments `pymedphys gui` would not
  run.
- Fixed issue where the `pymedphys logfile orchestration` CLI would not be able
  to create an `index.json`, or a range of the needed directories on its first
  run.
  - See the [PyMedPhys forum discussion](https://groups.google.com/d/msg/pymedphys/2LczVpmc_Ak/5mFZig1cAgAJ) for more details.

### Documentation updates

- Fixed an issue where the displayed CSV files for configuring
  `pymedphys logfile orchestration` would actually cause an error due to excess
  spaces used for display purposes.
  - See the [PyMedPhys forum discussion](https://groups.google.com/d/msg/pymedphys/2LczVpmc_Ak/m41v_LVRAgAJ) for more details.

### Development changes

- Removed any file that was larger than 300 kB from the git history bring down
  clone times to a manageable state.
  - The `pre-commit` tool now does not allow commits greater than 300 kB.
  - All testing files that were larger than 300 kB have been moved to Zenodo.
- All tests have been moved from `/tests` into `/pymedphys/tests`, running
  these tests can now be undergone by calling `pymedphys dev tests`
  - No longer using `tox`.

## [0.29.1]

### Bug fixes

- Fix issue in some Windows environments where running `pymedphys gui` would
  not find the streamlit installation. [`_gui/__init__.py`](https://github.com/pymedphys/pymedphys/blob/03ba546b603edcbaf7b2b33c6367146a95142d0d/pymedphys/_gui/__init__.py#L43)

## [0.29.0]

### Breaking changes

- Changed the `patient_directories` icom parameter to accept a list of paths
  instead of a single path within the pymedphys `config.toml`. [config.toml#L67-L72](https://github.com/pymedphys/pymedphys/blob/7a08a94185f94b1f7df304de8bd0274f0f1fcbc9/examples/site-specific/cancer-care-associates/config.toml#L67-L72)
- Changed `pymedphys gui` iCOM path resolution logic to instead search over
  a list of paths instead of just one path as before. [mudensity-compare.py#L668-L670](https://github.com/pymedphys/pymedphys/blob/7a08a94185f94b1f7df304de8bd0274f0f1fcbc9/pymedphys/_gui/streamlit/mudensity-compare.py#L668-L670)

## [0.28.0]

### Overview

This release primarily focused on changes regarding the iCOM listener and the
PyMedPhys GUI that utilises these iCOM records.

### Breaking changes

- Removed the `pymedphys icom archive` CLI command, this archiving is now built
  directly into the listener itself.

### New Features

- The `pymedphys icom listener` CLI command now will collect the icom stream
  into beam delivery batches and index them by patient name. This functionality
  used to be undergone within the `pymedphys icom archive` CLI, but this
  functionality has now been merged into the listener. [listener.py#L79](https://github.com/pymedphys/pymedphys/blob/d40a5ed238b2035bac00da1cb623c7f496ed0950/pymedphys/_icom/listener.py#L79)
- Should an error occur within `pymedphys icom listener` CLI it will now pause
  for 15 minutes and then reattempt a connection.
- Add in extra sanity checks within the iCOM patient indexing tooling.
- Added a `--debug` and `--verbose` flag to the PyMedPhys CLI which allows
  users to set the logging level. These logging levels are currently only
  utilised within the `pymedphys icom listen` CLI. [cli/main.py#L51-L70](https://github.com/pymedphys/pymedphys/blob/9c7c7e3c2d7fb49d30b418dca2fa28e6982ff97e/pymedphys/cli/main.py#L51-L70)

### Bug fixes

- Reduced the buffer size of the iCOM listener. [listener.py#L9](https://github.com/pymedphys/pymedphys/blob/d40a5ed238b2035bac00da1cb623c7f496ed0950/pymedphys/_icom/listener.py#L9)
- If either the listener is turned off and then on again, or it is interrupted
  the next time an iCOM stream socket is opened the Linac appears to send a
  larger batch containing prior irradiations. The listener code was adjusted
  to handle these extra bursts. [listener.py#L57-L83](https://github.com/pymedphys/pymedphys/blob/d40a5ed238b2035bac00da1cb623c7f496ed0950/pymedphys/_icom/listener.py#L57-L83)
- Made PyMedPhys GUI skip name formatting attempt if the original patient name
  format was not as expected. [mudensity-compare.py#L733-L738](https://github.com/pymedphys/pymedphys/blob/d40a5ed238b2035bac00da1cb623c7f496ed0950/pymedphys/_gui/streamlit/mudensity-compare.py#L733-L738)

## [0.27.0]

### New Features

- Added an optional `--structures` flag to `pymedphys dicom merge-contours`.
  This allows you to only compute the merge for those structures named.

## [0.26.0]

### New Features

- Created a function to merge overlapping contours that have the same name
  within a DICOM structure file.
  - Underlying function -- <https://github.com/pymedphys/pymedphys/blob/8b9284a8bc9a948646c9d8c0723d9959c61ae089/pymedphys/_dicom/structure/merge.py#L172-L200>
  - API exposure -- <https://github.com/pymedphys/pymedphys/blob/8b9284a8bc9a948646c9d8c0723d9959c61ae089/pymedphys/dicom.py#L13>
- Exposed the above command as a part of the CLI. It is runnable with `pymedphys dicom merge-contours`
  - CLI exposure -- <https://github.com/pymedphys/pymedphys/blob/8b9284a8bc9a948646c9d8c0723d9959c61ae089/pymedphys/cli/dicom.py#L42-L50>

## [0.25.1]

### Dependency Changes

- Now included `psutil` as an optional dependency.

### Quality of life improvements

- Now raises a descriptive error when a DICOM RT plan file's control point is
  missing a cumulative meterset weight.
  <https://github.com/pymedphys/pymedphys/blob/dfd418a6dd1b8b57ba6bbfd27a498596477ceb6f/pymedphys/_dicom/delivery/core.py#L180-L196>
- When running `pymedphys gui` for the first time, no longer does `streamlit`
  request credentials.
  <https://github.com/pymedphys/pymedphys/blob/dfd418a6dd1b8b57ba6bbfd27a498596477ceb6f/pymedphys/_gui/__init__.py#L24-L36>

### Development changes

- Implemented Cypress GUI testing infrastructure into the CI workflow. See
  details at <https://dashboard.cypress.io/projects/tgt8f6/runs>.
  - Tests -- <https://github.com/pymedphys/pymedphys/blob/dfd418a6dd1b8b57ba6bbfd27a498596477ceb6f/tests/e2e/cypress/integration/streamlit/mudensity-compare.js>
  - CI config -- <https://github.com/pymedphys/pymedphys/blob/dfd418a6dd1b8b57ba6bbfd27a498596477ceb6f/.github/workflows/cypress.yml>

## [0.25.0]

### New Features

- Created the command line tool `pymedphys gui` which boots the GUI for
  PyMedPhys within your browser. GUI at this stage is quite minimal.
- Created a tool to handle a PyMedPhys config file, by default stored within
  `~/.pymedphys/.config.toml`. That config file can have a `redirect` field
  to allow configuration to be stored in a different location such as
  within a git repo, or a network drive.
- `pymedphys.zip_data_paths` now has a new optional parameter
  `extract_directory`. When this parameter is passed the contents of the zip
  downloaded zip data will be extracted to the provided directory. For example
  now the following is possible:

```python
import pathlib

import pymedphys

CWD = pathlib.Path.cwd()
pymedphys.zip_data_paths("mu-density-gui-e2e-data.zip", extract_directory=CWD)
```

- `pymedphys.Delivery.from_dicom()` now supports step and shoot and 3DCRT DICOM
  plan files.
- Work on `pymedphys.Delivery.from_monaco()` was undergone with an attempt to
  support step and shoot plans. This work was preliminary.
- Created a utility to pretty print patient names
- Added ground work for e2e testing of `pymedphys gui` with the cypress tool.

## [0.24.3]

### Bug Fixes

- Within the bundle created by `pymedphys bundle` fixed a bug where
  the streamlit server will not start due stdout not flushing.

## [0.24.2]

### Bug Fixes

- Within the bundle created by `pymedphys bundle` fixed a bug where sometimes
  the streamlit server would not start should a stdout race condition occur.

## [0.24.1]

### Bug Fixes

- Include `matplotlib` within `streamlit` bundle. Streamlit requires this but
  has not labeled it as a dependency.
- Call `yarn` from `os.system`, for some reason on Windows
  `subprocess.check_call` could not find `yarn` on the path, although on Linux
  this worked fine.

## [0.24.0]

### Breaking Changes

- If `pymedphys.mosaiq.connect` is passed a list of length one, it will now
  return a cursor within a list of length 1 instead of just returning a cursor
  by itself.

### New Features

- Added a `pymedphys bundle` cli function which creates an electron streamlit
  installation bundle.
- Added the 'all' fractions option to `Delivery.from_dicom` which can be used
  as `pymedphys.Delivery.from_dicom(dicom_file, fraction_number='all')`
- Made the iCOM patient archiving only save the data if MU was delivered.
- Added wlutz mock image generation functions
- Handle more Monaco `tel.1` cases within `Delivery.from_monaco`
- `get_patient_name` added to `pymedphys._mosaiq.helpers`

### Algorithm Adjustments

- Wlutz bb finding cost function adjusted
  - Note, wlutz algorithm still not ready for the prime time

## [0.23.0]

### Breaking Changes

- Removed `jupyter`, `bundle`, and `app` sub commands from the CLI.
- Removed the `gui` and `jupyter` optional extra installation commands.
- In order to support Python 3.8, the `pymssql` dependency needed to be
  removed for that Python version. All tools that make SQL calls to Mosaiq
  will not currently work on Python 3.8.

### New Features

- PyMedPhys now is able to be installed on Python 3.8.

### Dependency Changes

- No longer depend upon `pymssql` for Python 3.8.

### Bug Fixes

- Fix `pymedphys._monaco` package path.
- Fixed issue where the following header adjustment DICOM CLI tools may not
  work with `pydicom==1.4.2`. See
  <https://github.com/pymedphys/pymedphys/pull/747> and
  <https://github.com/pymedphys/pymedphys/pull/748>.
  - `pymedphys dicom adjust-machine-name`
  - `pymedphys dicom adjust-RED`
  - `pymedphys dicom adjust-RED-by-structure-name`

## [0.22.0]

### New Features

- Implemented `from_icom` method on the `pymedphys.Delivery` object. This
  was to support calculating an MU Density from an iCOM stream.
  - See <https://github.com/pymedphys/pymedphys/pull/733>

## [0.21.0]

### Dependency Changes

- Once again made `shapely` a default dependency with the aim to make
  installation be "batteries included".
  - `Shapely` now ships wheels for Windows. This means `shapely` will install
    normally with pip. See
    <https://github.com/Toblerity/Shapely/issues/815#issuecomment-579945334>
- Pinned `pydicom` due to a currently unknown issue with a new version breaking
  a `pymedphys` test.

## [0.20.0]

### New Features

- Expose some portions of the Winston Lutz API.
- Add iCom listener CLI.

## [0.19.0]

### Breaking Changes

- Made shapely an optional dependency once more. No longer depending on
  `shapely-helper`.
  - Shapely can be installed by running `pip install pymedphys[difficult]==0.19.0`
  - This fixes an issue where `pip` refuses to install due to the
    `shapely-helper` workaround.

## [0.18.0]

### Breaking Changes

- Removed the optional extras tags of `library`, `labs`, and `difficult`. All
  of these now install by default. For example PyMedPhys can no longer be
  installed with `pip install pymedphys[library]`.

### Quality of life improvements

- Installation of PyMedPhys has been reverted to including all of its primary
  dependencies. This was done to make the default install less confusing.
  Nevertheless, these dependencies are mostly optional and if you wish you can
  install with `pip install pymedphys --no-deps` to have a minimal
  installation.
- Made a `shapely-helpers` package which automatically handles installation
  of `shapely` on Windows. PyMedPhys now depends on `shapely-helpers` instead
  of `shapely`.

## [0.17.1]

### Quality of life improvements

- Made wlutz determination less fussy.

## [0.17.0]

### New Features

- Initial alpha release of an experimental JupyterLab application bundler.
  Run with `pymedphys bundle` in a directory that contains a `notebooks` dir
  and a `requirements.txt` file.

## [0.16.3]

### Bug Fixes

- Gracefully reject ipython inspection for optional modules by returning `None`
  for `__file__` attribute requests for modules that are not currently
  installed.

## [0.16.2]

### Bug Fixes

- Fixed bug with optional dependency logic within `apipkg`. Occurred whenever
  an optional submodule was called, for example `scipy.interpolate`.

## [0.16.1]

### Aesthetic Changes

- Updated the badges reported within the README.

## [0.16.0]

### Package changes

- The license of the package has changed from `AGPL-3.0-or-later` to
  `Apache-2.0`.

### New Features

- Expose `pymedphys.electronfactors.plot_model` as part of the public API.

## [0.15.0]

### New Features

- Experimental support for Elekta Unity trf log file decoding.

## [0.14.3]

### Package changes

- Updated wheel to correctly handle optional dependencies.

## [0.14.2]

### Bug Fixes

- Vendored in `apipkg` due to PyPI installation issues.

## [0.14.1]

### Bug Fixes

- Given the input to `pymedphys.gamma` is unitless, removed the units from
  the logging output of gamma. See <https://github.com/pymedphys/pymedphys/issues/611>

## [0.14.0]

### Breaking Changes

- Moved `pymedphys pinnacle` cli command to be nested under
  `pymedphys labs pinnacle`

### Dependency Changes

- Made the greater majority of the pymedphys dependencies optional. Should a
  dependency be required during usage an error is raised informing the user to
  install the package. To install all pymedphys dependencies as before now run
  `pip install pymedphys[library,labs]==0.14.0`.

## [0.13.2]

### Bug Fix

- Fixed issue where `pymedphys.mosaiq.connect` would not work for just one
  hostname.

## [0.13.1]

### Bug Fix

- Fixed issue where `pymedphys.mosaiq.connect` would not work for just one
  hostname.

## [0.13.0]

### New Feature

- Made `pymedphys.mosaiq.execute` a part of the API.

## [0.12.2]

### Package changes

- Fixed version number within package.

## [0.12.1]

### Package changes

- Re-added the license classifier to the PyPI upload.

## [0.12.0]

### Breaking Changes

- The API has undergone a complete redesign. Expect most code to be broken with
  this release.

## [0.11.0]

### Breaking Changes

- Within `dose_from_dataset` the `reshape` parameter has been removed.
- Removed the following functions:
  - `load_dicom_data`
  - `axes_and_dose_from_dicom`
  - `extract_depth_dose`
  - `extract_profiles`

### New Features

- Added functions `pymedphys.dicom.depth_dose` and `pymedphys.dicom.profiles`.
- Exposed the `trf2pandas` function via `pymedphys.fileformats.trf2pandas`.

### Improvements

- Made the resolution detection of `pymedphys.plt.pcolormesh_grid` more robust.

## [0.10.0]

### New Features

- Re-exposed `convert2_ratio_perim_area` and `create_transformed_mesh` from
  `pymedphys.electronfactors`.
- Pinnacle module providing a tool to export raw Pinnacle data to DICOM
  objects.
  - A CLI is provided: See
    [the Pinnacle CLI docs](https://docs.pymedphys.com/en/latest/users/ref/cli/pinnacle.html).
  - As well as an API: See
    [the Pinnacle library docs](https://docs.pymedphys.com/en/latest/users/ref/lib/experimental/pinnacle.html).

## [0.9.0] -- 2019/06/06

### New Features

- Re-exposed `multi_mosaiq_connect`, `multi_fetch_and_verify_mosaiq`,
  `get_qcls_by_date`, and `get_staff_name` from `pymedphys.msq`.

## [0.8.4] -- 2019/06/04

### Package changes

- Made `xlwings` not install by default if system is `Linux` within `setup.py`
- Removed unreleased `jupyter` based GUI

## [0.8.3] -- 2019/06/04

### Package changes

- Updated MANIFEST file within `pymedphys_fileformats` to appropriately include
  LICENSE files.

## [0.8.2] -- 2019/06/01

### Package changes

- Included license files within the subpackage distributions

## [0.8.1] -- 2019/06/01

### Dependency changes

- Removed numpy version upper-limit

## [0.8.0] -- 2019/06/01

### Breaking Changes

- `DeliveryData` has been renamed to `Delivery` and is now importable by
  running `from pymedphys import Delivery`
  - A range of functions that used to use `DeliveryData` are now instead
    accessible as methods on the `Delivery` object.
- A large number of functions that were previously exposed have now been made
  private in preparation for eventually stabilising the API. No function that
  was within the documentation has been removed. If there is a function that
  you were using that you would like to be exposed via `import` again, please
  let us know by
  [opening an issue on GitHub](https://github.com/pymedphys/pymedphys/issues)
  and we will happily re-expose it! However, please bear in mind that the
  entire API that is currently exposed will likely change before a 1.0.0
  release.
- `anonymise_dicom_dataset()` has been renamed to `anonymise_dataset()` to
  remove redundant labelling.
- `mu_density_from_delivery_data` moved from the `msq` module to the
  `mudensity` module.
- `compare_mosaiq_fields` moved from the `msq` module into the `plancompare`
  module.
- `pymedphys.dicom.get_structure_aligned_cube` has had its `x0` parameter
  changed from required to optional. It is no longer the first parameter
  passed to the function. By default `x0` is now determined using the min/max
  bounds of the structure.
- The DICOM coordinate extraction functions - `extract_dicom_patient_xyz()`,
  `extract_iec_patient_xyz()` and `extract_iec_fixed_xyz()` - have been
  combined into a single function called `xyz_from_dataset()`. The x, y, z axes
  can still be returned in either the DICOM, IEC fixed or IEC patient
  coordinate systems by passing the following case-insensitive strings to the
  `coord_system=` parameter of `xyz_from_dataset()`:
  - DICOM: `'d'` or `'DICOM'`
  - IEC fixed: `'f'`, `'fixed'` or `'IEC fixed'`
  - IEC patient: `'p'`, `'patient'` or `'IEC patient'`
- `gamma_dicom` now take datasets as opposed to filenames

### New Features

- A DICOM anonymisation CLI! See
  [the DICOM Files CLI docs](https://docs.pymedphys.com/users/ref/cli/dicom.html).
- `anonymise_file()` and `anonymise_directory()`:
  - two new DICOM anonymisation
    wrapper functions that take a DICOM file and a directory as respective
    arguments.
- `is_anonymised_dataset()`, `is_anonymised_file()` and
  `is_anonymised_directory()`:
  - three new functions that check whether a pydicom
    dataset, a DICOM file or all files within a directory have been anonymised,
    respectively.
- `coords_from_xyz_axes()` is a previously internal function that has now been
  exposed in the API. It converts x, y, z axes returned by `xyz_from_dataset()`
  into a full grid of coordinate triplets that correspond to the original grid
  (pixel array or dose grid).

## [0.7.2] -- 2019/04/05

### Dependency changes

- Removed numpy version upper-limit

## [0.7.1] -- 2019/04/05

### Performance Improvements

- reduced PyPI package size by removing unnecessary development testing files.

## [0.7.0] -- 2019/04/05

### Breaking Changes

- `anonymise_dicom` has been renamed to `anonymise_dicom_dataset`
- The CLI interface `trf2csv` has been replaced with `pymedphys trf to-csv`.
  This has the same usage, just a changed name to come in line with the rest of
  the CLI interfaces exposed by PyMedPhys.

### New Features

- Implementing a suite of Dicom objects, currently a work in progress:
  - `DicomBase`, a base DICOM class that wraps `pydicom`'s `Dataset` object.
    This class includes additions such as an anonymisation method.
  - `DicomImage`, designed to hold a single DICOM image slice. Might someday
    contain methods such as `resample` and the like.
  - `DicomSeries`, a series of `DicomImage` objects creating a CT dataset.
  - `DicomStructure`, designed to house DICOM structure datasets.
  - `DicomPlan`, a class that holds RT plan DICOM datasets.
  - `DicomDose`, a class that to hold RT DICOM dose datasets. It has helper
    functions and parameters such as coordinate transforms built into it.
  - `DicomStudy`, a class designed to hold an interrelated set of `DicomDose`,
    `DicomPlan`, `DicomStructure`, and `DicomSeries`. Not every type is
    required to create a `DicomStudy`. Certain methods will be
    available on `DicomStudy` depending what is housed within it. For example
    having both `DicomDose` and `DicomStructure` should enable DVH based
    methods.
  - `DicomCollection`, a class that can hold multiple studies, interrelated or
    not. A common use case that will likely be implemented is
    `DicomCollection.from_directory(directory_path)` which would pull all DICOM
    files nested within a directory and sort them into `DicomStudy` objects
    based on their header UIDs.
- Added CLI commands for a WIP docker server, logfile orchestration, and DICOM
  editor tools.
- Added a range of xlwings tools that allow the use of PyMedPhys functions
  within Excel
- Added rudimentary code to pull profiles from Mephysto
  files.
- The previously separate `decodetrf` library is now distributed within
  PyMedPhys. You can now simply install PyMedPhys and run
  `pymedphys trf to-csv` within the command line to convert `.trf` files into
  `.csv` files.

## [0.6.0] -- 2019/03/15

### Breaking Changes

- All uses of "dcm" in directory names, module names, function names, etc.
  have been converted to "dicom". Anything that makes use of this code will
  need to be adjusted accordingly. Required changes include:
  - `pymedphys.dcm` --> `pymedphys.dicom`
  - `coords_and_dose_from_dcm()` --> `coords_and_dose_from_dicom()`
  - `dcmfromdict()` --> `dicom_dataset_from_dict()`
  - `gamma_dcm()` --> `gamma_dicom()`
- MU Density related functions are no longer available under the
  `pymedphys.coll` package, instead they are found within `pymedphys.mudensity`
  package.
- The DICOM coordinate extraction functions now return simple tuples rather
  than `Coords` namedtuples:
  - `extract_dicom_patient_xyz()`
  - `extract_iec_patient_xyz()`
  - `extract_iec_fixed_xyz()`

### New Features

- DICOM anonymisation now permits replacing deidentified values with suitable
  "dummy" values. This helps to maintain compatibility with DICOM software that
  includes checks (beyond those specified in the DICOM Standard) of valid DICOM
  tag values. Replacing tags with dummy values upon anonymisation is now the
  default behaviour.
- A set of 3D coordinate transformation functions, including rotations (passive
  or active) and translations. Transformations may be applied to a single
  coordinate triplet (an `ndarray`) or a list of arbitrarily many coordinate
  triplets (a 3 x n `ndarray`). **NB**: Documentation forthcoming.

### Code Refactoring

- All uses of `dcm` as a variable name for instances of PyDicom Datasets have
  been converted to `ds` to match PyDicom convention.

## [0.5.1] -- 2019/01/05

### New Features

- Began keeping record of changes in `changelog.md`

[unreleased]: https://github.com/pymedphys/pymedphys/compare/v0.40.0...main
[0.41.0]: https://github.com/pymedphys/pymedphys/compare/v0.40.0...v0.41.0
[0.40.0]: https://github.com/pymedphys/pymedphys/compare/v0.39.3...v0.40.0
[0.39.3]: https://github.com/pymedphys/pymedphys/compare/v0.39.2...v0.39.3
[0.39.2]: https://github.com/pymedphys/pymedphys/compare/v0.39.1...v0.39.2
[0.39.1]: https://github.com/pymedphys/pymedphys/compare/v0.39.0...v0.39.1
[0.39.0]: https://github.com/pymedphys/pymedphys/compare/v0.38.0...v0.39.0
[0.38.0]: https://github.com/pymedphys/pymedphys/compare/v0.37.1...v0.38.0
[0.37.1]: https://github.com/pymedphys/pymedphys/compare/v0.37.0...v0.37.1
[0.37.0]: https://github.com/pymedphys/pymedphys/compare/v0.36.1...v0.37.0
[0.36.1]: https://github.com/pymedphys/pymedphys/compare/v0.36.0...v0.36.1
[0.36.0]: https://github.com/pymedphys/pymedphys/compare/v0.35.0...v0.36.0
[0.35.0]: https://github.com/pymedphys/pymedphys/compare/v0.34.0...v0.35.0
[0.34.0]: https://github.com/pymedphys/pymedphys/compare/v0.33.0...v0.34.0
[0.33.0]: https://github.com/pymedphys/pymedphys/compare/v0.32.0...v0.33.0
[0.32.0]: https://github.com/pymedphys/pymedphys/compare/v0.31.0...v0.32.0
[0.31.0]: https://github.com/pymedphys/pymedphys/compare/v0.30.0...v0.31.0
[0.30.0]: https://github.com/pymedphys/pymedphys/compare/v0.29.1...v0.30.0
[0.29.1]: https://github.com/pymedphys/pymedphys/compare/v0.29.0...v0.29.1
[0.29.0]: https://github.com/pymedphys/pymedphys/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/pymedphys/pymedphys/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/pymedphys/pymedphys/compare/v0.26.0...v0.27.0
[0.26.0]: https://github.com/pymedphys/pymedphys/compare/v0.25.1...v0.26.0
[0.25.1]: https://github.com/pymedphys/pymedphys/compare/v0.25.0...v0.25.1
[0.25.0]: https://github.com/pymedphys/pymedphys/compare/v0.24.3...v0.25.0
[0.24.3]: https://github.com/pymedphys/pymedphys/compare/v0.24.2...v0.24.3
[0.24.2]: https://github.com/pymedphys/pymedphys/compare/v0.24.1...v0.24.2
[0.24.1]: https://github.com/pymedphys/pymedphys/compare/v0.24.0...v0.24.1
[0.24.0]: https://github.com/pymedphys/pymedphys/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/pymedphys/pymedphys/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/pymedphys/pymedphys/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/pymedphys/pymedphys/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/pymedphys/pymedphys/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/pymedphys/pymedphys/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/pymedphys/pymedphys/compare/v0.17.1...v0.18.0
[0.17.1]: https://github.com/pymedphys/pymedphys/compare/v0.17.0...v0.17.1
[0.17.0]: https://github.com/pymedphys/pymedphys/compare/v0.16.3...v0.17.0
[0.16.3]: https://github.com/pymedphys/pymedphys/compare/v0.16.2...v0.16.3
[0.16.2]: https://github.com/pymedphys/pymedphys/compare/v0.16.1...v0.16.2
[0.16.1]: https://github.com/pymedphys/pymedphys/compare/v0.16.0...v0.16.1
[0.16.0]: https://github.com/pymedphys/pymedphys/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/pymedphys/pymedphys/compare/v0.14.3...v0.15.0
[0.14.3]: https://github.com/pymedphys/pymedphys/compare/v0.14.2...v0.14.3
[0.14.2]: https://github.com/pymedphys/pymedphys/compare/v0.14.1...v0.14.2
[0.14.1]: https://github.com/pymedphys/pymedphys/compare/v0.14.0...v0.14.1
[0.14.0]: https://github.com/pymedphys/pymedphys/compare/v0.13.2...v0.14.0
[0.13.2]: https://github.com/pymedphys/pymedphys/compare/v0.13.1...v0.13.2
[0.13.1]: https://github.com/pymedphys/pymedphys/compare/v0.13.0...v0.13.1
[0.13.0]: https://github.com/pymedphys/pymedphys/compare/v0.12.2...v0.13.0
[0.12.2]: https://github.com/pymedphys/pymedphys/compare/v0.12.1...v0.12.2
[0.12.1]: https://github.com/pymedphys/pymedphys/compare/v0.12.0...v0.12.1
[0.12.0]: https://github.com/pymedphys/pymedphys/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/pymedphys/pymedphys/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/pymedphys/pymedphys/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/pymedphys/pymedphys/compare/v0.8.4...v0.9.0
[0.8.4]: https://github.com/pymedphys/pymedphys/compare/v0.8.3...v0.8.4
[0.8.3]: https://github.com/pymedphys/pymedphys/compare/v0.8.2...v0.8.3
[0.8.2]: https://github.com/pymedphys/pymedphys/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/pymedphys/pymedphys/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/pymedphys/pymedphys/compare/v0.7.2...v0.8.0
[0.7.2]: https://github.com/pymedphys/pymedphys/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/pymedphys/pymedphys/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/pymedphys/pymedphys/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/pymedphys/pymedphys/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/pymedphys/pymedphys/compare/v0.4.3...v0.5.1
