---
file_format: mystnb
kernelspec:
  name: python3
  display_name: Python 3
---

# Coordinates, dimensions, and grids

This note sets out PyMedPhys's convention for the order of coordinates and of array dimensions, and for the words that name them. It records the problem the convention solves, its three rules, its vocabulary, what it cannot catch, and the decisions behind it. This note is the reference for each term: other documentation links here rather than restating it, and [`AGENTS.md`](https://github.com/pymedphys/pymedphys/blob/main/AGENTS.md#coordinates-dimensions-and-grids) repeats the rules and the vocabulary for coding agents (decision 1). Change the two together. The plan that applies the convention, and the audit behind it, are in [#2811](https://github.com/pymedphys/pymedphys/issues/2811), and the convention answers "Axis order needs one documented convention" in the 1.0 roadmap ([#2140](https://github.com/pymedphys/pymedphys/issues/2140)).

The examples on this page run when the documentation is built, and the build fails if a result they print no longer holds.

## Status

The maintainers adopted the convention on 1 December 2026. From then on:

- **New code follows it**, public and private, with its tests and documentation, and so does what a change adds to existing code.
- **Existing private names that depart from it are left to the sweep**, which renames them in one pass over all private code, from an inventory the maintainers review first (decision 7).
- **Existing public names that depart from it change only through their replacements**, listed under "Where the stable surface departs".

Correcting code that gets an order wrong is a fix of its own, made in a pull request of its own.

Rule 3 needs a grid type, `pymedphys.Grid`, which #2811 is adding. Until it exists, no public function can follow rule 3, and one added in the meantime that takes or returns a gridded array is a departure: list it in that table in the same pull request, with its grid form as what replaces it.

## The problem

There was no written rule for the order of axes, and PyMedPhys's code follows at least seven. Two of those orders are each right for what they describe. A position is written (x, y, z). A DICOM pixel array, and the NumPy array read from it, is indexed (slice, row, column), which for the usual head-first supine transverse grid is (z, y, x). Functions have settled on one or the other case by case, and a caller has to remember which applies where. The audit in #2811 lists the seven orders and where each is used.

### A wrong order passes silently on a square grid

`image` below holds the same dose as `dose`, indexed [y, x] as an image or a DICOM slice is. Passing it with its coordinates in (x, y) order transposes the dose.

```{code-cell} ipython3
import numpy as np

import pymedphys

x = np.linspace(-10, 10, 21)
y = np.linspace(-10, 10, 21)
xx, yy = np.meshgrid(x, y, indexing="ij")
dose = 100 * np.exp(-((xx - 3) ** 2 / 18 + yy**2 / 72))  # dose[i_x, i_y]

image = dose.T  # the same dose laid out as an image: image[i_y, i_x]

right = pymedphys.gamma((x, y), dose, (x, y), dose, 2, 2)
wrong = pymedphys.gamma((x, y), image, (x, y), dose, 2, 2)
print(right)
print(wrong)
```

```{code-cell} ipython3
:tags: [remove-cell]

assert (right.passed, right.analysed) == (179, 179)
# Three of the 84 passing points have gamma one rounding step below 1, so a
# change in floating-point rounding alone can move this count.
assert (wrong.passed, wrong.analysed) == (84, 179)
```

A dose compared with itself passes 84 of 179 points, where the right call passes 179 of 179, with no error and no warning. Both arrays are 21 by 21, so the check that each coordinate array fits its dimension passes. A 512 by 512 CT slice, a square film scan, and many dose slices are square. On a grid that is not square the same mistake is caught:

```{code-cell} ipython3
y_short = np.linspace(-8, 8, 17)
xx, yy = np.meshgrid(x, y_short, indexing="ij")
dose_short = 100 * np.exp(-((xx - 3) ** 2 / 18 + yy**2 / 72))  # [i_x, i_y]

try:
    pymedphys.gamma((x, y_short), dose_short.T, (x, y_short), dose_short, 2, 2)
except ValueError as error:
    message = str(error)
print(message)
```

```{code-cell} ipython3
:tags: [remove-cell]

assert message.startswith("Length of items in axes_reference")
```

### One question, two answers

The order of an array changes gamma even when nothing is mislabelled. The directions of the shell search's samples start from the first dimension of the arrays, so one physical question, asked of one dose stored two ways, gives two values. Here a single reference point of dose 100 at the origin is compared with an evaluated dose of $102.235 - 2x$ on a 5 by 5 grid of 1 mm spacing, at 1%/1 mm. Both calls state their coordinates correctly.

```{code-cell} ipython3
x = y = np.linspace(-2, 2, 5)
xx, _ = np.meshgrid(x, y, indexing="ij")
evaluation = 102.235 - 2 * xx  # evaluation[i_x, i_y]

origin = (np.array([0.0]), np.array([0.0]))
reference = np.array([[100.0]])

stored_xy = pymedphys.gamma(origin, reference, (x, y), evaluation, 1, 1)
stored_yx = pymedphys.gamma(origin, reference, (y, x), evaluation.T, 1, 1)
exact = 2.235 / np.sqrt(5)

print(f"stored [x, y]: {stored_xy.gamma[0, 0]:.6f}")
print(f"stored [y, x]: {stored_yx.gamma[0, 0]:.6f}")
print(f"exact:         {exact:.6f}")
```

```{code-cell} ipython3
:tags: [remove-cell]

assert f"{stored_xy.gamma[0, 0]:.6f}" == "0.999612"
assert f"{stored_yx.gamma[0, 0]:.6f}" == "1.000764"
assert f"{exact:.6f}" == "0.999522"
assert stored_xy.passed == 1 and stored_yx.passed == 0

# The exact value from the fixture itself: the dose does not vary with y, so
# the minimum lies on y = 0. Searching only inside the grid also shows that
# the minimum is reached inside it.
fine = np.linspace(x[0], x[-1], 400_001)
dose_difference = np.interp(fine, x, evaluation[:, 2]) - 100
exact_on_grid = np.hypot(fine, dose_difference)
assert f"{exact_on_grid.min():.6f}" == f"{exact:.6f}"
assert f"{fine[exact_on_grid.argmin()]:.3f}" == "0.894"
```

Stored [x, y] the point passes with 0.999612, and stored [y, x] it fails with 1.000764. With positions in units of the distance criterion and the dose difference $d = 2.235 - 2x$ in units of the dose criterion, the exact value is the distance from the origin to that plane, $\min_{x,y} \sqrt{x^2 + y^2 + (2.235 - 2x)^2} = 2.235/\sqrt{5} \approx 0.999522$, reached at $x = 0.894$ mm, inside the grid. Once gamma takes grids, it searches both in one working order (decision 9), so this question will get one answer however either grid is stored. For dimensions named x and y that order is (y, x), so the answer will be the second value above. The search's sampling error remains: the working order makes the answer unique, not exact.

### An order has a meaning in one coordinate system only

For one head-first supine dose array, the stored dimensions run along (z, y, x) of the DICOM patient coordinate system and along (y, z, x) of the IEC fixed system, whose y points towards the gantry and whose z points upwards. A rule of the form "arrays are (z, y, x)" is therefore true in one coordinate system only. The order of an array's dimensions cannot carry their meaning; their names can.

## The three rules

1. **A position or direction is ordered (x, y, z).** An array of positions holds the components along its last dimension, shape `(..., 3)`. DICOM writes every position this way (Image Position (Patient), Contour Data, Isocenter Position), and so do `_geometry` and the de-identification engine.
2. **Anything with one entry per array dimension follows the array.** Coordinates, shape, spacing, index tuples, and the rows or columns of a direction matrix: entry *i* describes dimension *i* of the array it belongs to. `pymedphys.gamma`, `pymedphys.interpolate.interp`, and SciPy's `RegularGridInterpolator` already work this way. No function returns per-dimension values in (x, y, z) order for an array that is not laid out (x, y, z).
3. **A grid carries a name for each dimension, and functions match by name.** A public function that returns a gridded array returns a grid: the array with its dimension names, its coordinates, and its coordinate system. A public function that takes two grids matches their dimensions by name and refuses grids in different coordinate systems. No public function needs its caller to know the order of a grid's dimensions, so one that acts along a dimension of a grid takes its name and not its number.

Rules 1 and 2 describe what most of the library already does. Rule 3 is the change: it stops the two orders meeting in the caller's code.

## Default layout

A function that reads patient data returns dimensions `("z", "y", "x")`, or `("y", "x")` for a single slice, with ascending coordinates, as `pymedphys.dicom.zyx_and_dose_from_dataset` has since [#2066](https://github.com/pymedphys/pymedphys/pull/2066). This layout needs the least rearrangement and matches the tools around the library:

- DICOM encodes each image plane row by row from its top-left pixel ([PS3.3 C.7.6.3.1.4](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.7.6.3.html#sect_C.7.6.3.1.4)), and pydicom returns a multi-frame pixel array as `(slices, rows, columns)`, so head-first supine data is used as stored.
- `dose.values[k]` is a transverse slice, which is the expectation stated in [#1771](https://github.com/pymedphys/pymedphys/issues/1771).
- Matplotlib's `contourf(x, y, C)` and `pcolormesh(x, y, C)` take `C` indexed [y, x].

Under rule 3 this default is a convenience and not a contract: a function that receives a grid reads its names.

## Vocabulary

Where NumPy or xarray already has a word for one of these things, PyMedPhys uses it with their meaning, and it invents a word only where neither has one. Users already know those words, and code written from habit then follows the convention without being told to. These meanings hold in all PyMedPhys code, public and private, and in its documentation (decision 7).

| Word | Meaning | Whose word |
| --- | --- | --- |
| `dims` | The names of an array's dimensions, in the array's order: `("z", "y", "x")`, `("jaw", "mlc")`, `("depth",)`. | xarray |
| `coords` | For each dimension, the coordinate of every index along it: a 1D array. On a grid, `coords` maps each dimension's name to that array, in the order of the dimensions. A function that takes bare arrays takes them as a sequence in that order. | xarray |
| `values` | The array itself. | xarray |
| `axis` | The number of a dimension of a bare array, as in `axis=0`. A function that takes a grid takes the dimension's name instead. | NumPy |
| `meshgrid` | The coordinates of every grid point: for each dimension, an array that broadcasts to the grid's shape. Always with "ij" indexing. | NumPy |
| grid | Values with coords: a `Grid`. Coordinates without values are `coords`. | PyMedPhys |
| `points` | Positions, with their components along the last array dimension. In a named coordinate system they are (x, y, z), shape `(..., 3)`. For a function that takes bare arrays they follow its coords, as `points_interp` does. | PyMedPhys |
| `coordinate_system` | Which x, y, and z are meant, such as "DICOM patient" or "IEC fixed". Spelt in full. | DICOM and IEC 61217 |
| spacing | The distance between neighbouring coordinates along a dimension. | DICOM |
| x, y, z | The directions of a named coordinate system, and the names of dimensions that run along them. Not "first, second, third". | DICOM and IEC 61217 |
| slice, row, column | The dimensions of an array as stored: the order of `pixel_array`. Used only for storage order. | DICOM |

As names of dimensions, slice, row, and column describe storage order only; in prose, a slice of an image or a dose is still a slice.

These uses end:

- **`axes` and `axis` for coordinates**, as in `axes_reference` and `axes_known`. `axis` is NumPy's word for the number of a dimension, and `Axes` is Matplotlib's word for a plot, so a script that also calls NumPy with `axis=`, or plots on Matplotlib `Axes`, would use the word in two senses.
- **`coords` for anything else.** The coordinates of every voxel are a `meshgrid`, a list of positions is `points`, and a coordinate system is a `coordinate_system`.
- **`grid` for coordinates without values**, as `pymedphys.metersetmap.grid` returns, and for meshgrid arrays.
- **`mesh` for a meshgrid.** A mesh is a surface of points and triangles, as in DICOM's Surface Mesh module.
- **"DICOM order" and `zyx` for (z, y, x).** DICOM's own order for a position is (x, y, z), and a grid carries its order in its names.
- **"resolution" for spacing**, as in `grid_resolution`.

A docstring states a layout one way: "indexed `[z, y, x]`" for an array, and "dimensions `("z", "y", "x")`" for a grid.

### What the vocabulary does not rename

- **Names that a standard or another library owns**, used in its meaning: DICOM's attribute names and module names, such as Grid Frame Offset Vector, Dose Grid Scaling, Deformable Registration Grid, and Surface Mesh; Matplotlib's `Axes`; NumPy's `axis=`; and SciPy's own parameter names.
- **Other senses of a word that the vocabulary does not use**: the resolution of an image in pixels, "resolution" in the sense of resolving a file pattern, and the CIE XYZ colour space.
- **Serialised names**: a key in a report, an input to a digest, a field of a stored format, or a fixture on disk. Changing one is a format change, made in a pull request of its own that says so.

## Where the stable surface departs

The stable surface is the set of names that the 1.0 roadmap ([#2140](https://github.com/pymedphys/pymedphys/issues/2140)) defines: every public name importable from `pymedphys` and its public modules, except those under `pymedphys.beta` and `pymedphys.experimental`. This is the whole list of its departures, from the signatures of the public modules and the documentation's examples. Each departure stays until its replacement exists, and an interface is deprecated only after its replacement and migration guidance are released, as [CONTRIBUTING.md](https://github.com/pymedphys/pymedphys/blob/main/CONTRIBUTING.md#open-and-review-a-pull-request) requires.

| Name today | Departure | What replaces it |
| --- | --- | --- |
| `pymedphys.gamma(axes_reference, dose_reference, axes_evaluation, dose_evaluation, ...)` | Coordinates and values travel separately and are matched by position | `pymedphys.gamma(reference, evaluation, ...)`, with two grids matched by name, and no other call form (decision 11) |
| `GammaResult.gamma` and `.axes` | An array and a tuple, where a grid holds both | `pymedphys.gamma` returns a `GammaGrid` (decision 4) |
| `pymedphys.dicom.zyx_and_dose_from_dataset` | An order in its name, and coordinates and values returned separately | `pymedphys.dicom.dose_grid`, which returns a grid with dimensions `("z", "y", "x")` and ascending coordinates, in the DICOM patient coordinate system |
| `pymedphys.dicom.dicom_dose_interpolate` | Coordinates taken as a tuple in (z, y, x) order, which it calls "DICOM order" | `Grid.sample`, which takes positions by dimension name |
| `axes_known`, `axis_known`, and `axes_interp` in `pymedphys.interpolate` | `axes` for coordinates | `coords_known`, `coord_known`, and `coords_interp` |
| `pymedphys.metersetmap.calculate`, `grid`, `grid_resolution`, `grid` in `display`, and `Delivery.metersetmap` | `grid` for a dict of coordinates, listed as mlc then jaw for an array indexed [jaw, mlc]; "resolution" for spacing | `pymedphys.metersetmap.metersetmap_grid` and `Delivery.metersetmap_grid`, which return a grid with dimensions `("jaw", "mlc")` and take `spacing` (decision 5) |
| `pymedphys.electronfactors`: `create_transformed_mesh`, and `x_test`, `y_test`, `x_data`, `y_data`, and `z_data` in `calculate_deformability` | `mesh` for a meshgrid, whose coordinates it returns in (x, y) order for values indexed [y, x]; x, y, and z for the variables of a fitted model | Settled with the roadmap's decision on `electronfactors` |

The deprecated shims `pymedphys.mudensity` (`calculate`, `grid`, and `display`) and `Delivery.mudensity` carry MetersetMap's departures, and are removed rather than replaced, as the roadmap plans.

These already comply: `slice_axis`, `points_interp`, `keep_dims`, and `interp_coords`.

## What names cannot catch

- **A mislabelled square array.** A grid refuses coordinates without names, and coordinates whose length does not match the array along their dimension. In the first example above, `image` labelled `{"x": x, "y": y}` passes both checks, because the grid is square. Names move the statement of what each dimension is to one place, normally the function that reads a file, and away from every call that uses the array. They cannot check that statement.
- **Tilted, sheared, or oblique grids.** A grid has one 1D array of coordinates for each dimension, so each of its dimensions runs along one direction of its coordinate system. It cannot represent other geometry, which the public dose functions refuse today.
- **Frames of reference.** Two grids can have the same dimension names, the same coordinates, and the same "DICOM patient" label in different frames of reference, and nothing in a grid shows it. Gamma compares coordinates as given, and whether two doses share a frame stays with the caller (decision 6).

## Decisions

The maintainers made these decisions on 1 December 2026. Decisions 1 to 10 answer #2811's, with its numbering, and where #2811's text differs from a decision recorded here, this note holds. This note and its `AGENTS.md` section record decision 1, and decision 3's rename has merged. The rest, including rule 3 and the documentation for users, are not implemented yet; the pull requests that implement them refer to #2811.

| # | Decision | Why |
| --- | --- | --- |
| 1 | The three rules and the vocabulary, as written above, and repeated in `AGENTS.md` for coding agents. | Rules 1 and 2 keep what most of the library does. Rule 3 stops the two orders meeting in the caller's code, where the first example goes wrong, instead of documenting the hazard. |
| 2 | The carrier is PyMedPhys's own `Grid`, not an `xarray.DataArray`. A grid converts in one line, `xarray.DataArray(grid.values, coords=grid.coords, dims=grid.dims)`. | Returning a `DataArray` would put a type that PyMedPhys does not control into the stable surface before the internal trial that #1771 made a condition. xarray requires pandas, which the `gamma` and `dicom` extras do not install. xarray's arithmetic aligns its operands by coordinate and by default keeps only their intersection, which is unsafe for a dose difference. |
| 3 | The names: `Grid`, `GammaGrid`, `dims`, `coords`, `values`, `coordinate_system`, `meshgrid`, and `pymedphys.dicom.dose_grid`. The private `qc_surfaces.Grid` of the de-identification engine is now `AlignedGrid` ([#2840](https://github.com/pymedphys/pymedphys/pull/2840)). | xarray's and NumPy's words in their meanings where they have one, and otherwise PyMedPhys's own (`Grid`) or the standards' (`coordinate_system`), as under "Vocabulary". |
| 4 | `pymedphys.gamma` returns a `GammaGrid`: a grid of the gamma values that keeps its settings through every selection and rearrangement, and counts `passed` and `analysed` from the values it holds. `eligible` moves into the settings. | A slice then reports its own counts, and nothing stored can go stale. A result that held a plain grid would lose its criteria in every slice. |
| 5 | MetersetMap gains `pymedphys.metersetmap.metersetmap_grid` and `Delivery.metersetmap_grid`, which return a grid; the method returns a tuple of grids, one for each angle, when gantry angles are given. The functions that return arrays are deprecated once these are released. | Callers who compare MetersetMaps with gamma change their code once. The array functions are deprecated only after their replacements are released, as `CONTRIBUTING.md` requires. |
| 6 | Frames of reference are neither compared nor carried. | Every RT Dose states a Frame of Reference UID ([PS3.3 A.18.3](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_A.18.3.html)), so a dose measured on a phantom and a dose calculated on that phantom's scan come from two frames with a UID each. Refusing a mismatch would stop most comparisons. |
| 7 | The vocabulary reaches all private code, in one sweep. Gamma's private names change as gamma moves to grids. The rest are renamed from one inventory that the maintainers review first. A rename never changes behaviour, and a private function whose behaviour breaks rule 1 or 2 is renamed to say what it does, with its behaviour listed as a follow-up. | One vocabulary throughout, rather than two meanings of `axes` side by side until each module is next changed. |
| 8 | [#1771](https://github.com/pymedphys/pymedphys/issues/1771) stays open, narrowed to Patient Position and the orientation of the patient relative to the equipment, and closes when `pymedphys.coordinate_systems` and reading the patient setup from an RT Plan have merged. | A grid carries the coordinates and their system that #1771 asked for. What remains of it is how the patient lies relative to the treatment equipment, which those two additions provide. |
| 9 | Gamma puts both grids into one working order, with ascending coordinates: `z`, `y`, `x` for those names, then any other name in alphabetical order. It returns the gamma values in the reference's layout. | Values, and the points a seed draws for a random subset, no longer depend on how either grid is stored. A dose as a loader returns it, and a MetersetMap as it is stored, `("jaw", "mlc")`, are searched exactly as today. |
| 10 | A coordinate fixed by selecting one index is kept, as a scalar coordinate, and gamma treats it as a dimension with one coordinate. Dropping it takes an explicit call. | Otherwise two slices of equal dose 10 mm apart compare as coincident, with gamma 0 where it is 5 at 2 mm. |
| 11 | The call of `pymedphys.gamma` with coordinates and doses is removed. A call in that form raises a `TypeError` that shows the new call. A reference with repeated coordinates, which that call accepts and a grid refuses, is combined by the caller, which changes the number of points analysed; nothing in the library does it for them. | Keeping it would leave the first example reachable from every existing script. |
| 12 | Two grids must state the same coordinate system, or both state none. A stated system against an unstated one is refused. `with_coordinate_system` states a system on a grid that has none, and never removes or replaces one; its refusal says how to rebuild the grid instead. | An unstated system is not evidence of a match. Removing a true label would be the easiest way past the refusal, and replacing one would be a false statement about the coordinates. |
| 13 | `pymedphys.coordinate_systems` converts positions and grids between "DICOM patient", "IEC patient", and "IEC fixed". Converting a grid relabels it and never resamples it, so it refuses a rotation that does not take each dimension of the grid to an axis of the target system, beyond the displacement the DICOM loader accepts at the grid's corners; positions can still be converted. | Rule 3 refuses grids in different systems, so a caller needs a way to bring them into one. |
| 14 | A dimension name is any non-empty string, unique within its grid, and names are compared exactly, so `"X"` and `"x"` differ. | A restriction to Python identifiers bought nothing, since a name can always be passed as `**{"crossline position": 0}`. |

## How the convention is checked

Today the convention is checked in review, against this note. These checks are planned:

- a grid refuses coordinates without names, and coordinates whose length does not fit the array;
- functions that take one value for each dimension take them by name, as keywords;
- a test of the stable surface's names fails on `axes`, `zyx`, `mesh`, or `resolution` as a word in a name. It checks words and not meanings, so it backs the vocabulary and does not replace review;
- a test that library code calls `numpy.meshgrid` with `indexing="ij"`;
- for the sweep of decision 7, a test that fails if a name it retired is defined again.

A test of code that could get an order wrong uses grids with a different length along every dimension, and values that no flip or transpose preserves, in every supported orientation. On a square or cubic grid a transpose passes every check of shape and length, and only values that it does not preserve can show it. Square or isotropic test data hid the wrong orders recorded for the MapCHECK reader in [#2133](https://github.com/pymedphys/pymedphys/issues/2133) and for the Pinnacle exporters in [#1653](https://github.com/pymedphys/pymedphys/issues/1653).
