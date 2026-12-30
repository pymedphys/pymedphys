---
file_format: mystnb
kernelspec:
  name: python3
  display_name: Python 3
  language: python
---

# Coordinates, dimensions, and grids

This note sets out PyMedPhys's convention for the order of coordinates and of array dimensions, and for the words that name them. It records the problem the convention solves, its three rules, its vocabulary, what it cannot catch, and the decisions behind it. This note is the reference for each term: other documentation links here rather than restating it, and [`AGENTS.md`](https://github.com/pymedphys/pymedphys/blob/main/AGENTS.md#coordinates-dimensions-and-grids) repeats the rules and the vocabulary for coding agents (decision 1). Change the two together. The plan that applies the convention, and the audit behind it, are in [#2811](https://github.com/pymedphys/pymedphys/issues/2811), and the convention answers "Axis order needs one documented convention" in the 1.0 roadmap ([#2140](https://github.com/pymedphys/pymedphys/issues/2140)).

The examples on this page run when the documentation is built, and the build fails if a result they print no longer holds. To run them yourself, download the page as a notebook (`.ipynb`) from the download button at the top of the page.

## Status

The maintainers adopted the convention on 1 December 2026. From then on:

- **New code follows it**, public and private, with its tests and documentation, and so does what a change adds to existing code.
- **Existing private names that depart from it are left to the sweep** of decision 7: gamma's change as gamma moves to grids, and the rest change in one pass, from an inventory the maintainers review first.
- **Existing public names that depart from it change only through their replacements**, listed under "Where the stable surface departs".

Correcting code that gets an order wrong is a fix of its own, made in a pull request of its own.

Rule 3's grid type is `pymedphys.Grid` ([#2847](https://github.com/pymedphys/pymedphys/pull/2847)). Its constructor checks that every dimension has a unique, non-empty name and coordinates that fit the values along it; `transpose` and `with_coordinate_system` derive grids from it; and its [reference page](../../users/ref/lib/grid.rst) documents it for users. A new public function that takes or returns a gridded array takes or returns a `pymedphys.Grid`. Functions comparing two grids match coordinates by name and require equal `coordinate_system` values (decision 12). Use `reorder_like` for pointwise alignment of existing samples. Gamma compares two grids by dimension name. DICOM dose and MetersetMap can be read or calculated as grids. The remaining array-based interfaces are listed under "Where the stable surface departs".

The existing functions of `pymedphys.interpolate` are an exception to rule 3. They take and return bare arrays. Use `coords_known`, `coord_known` (one vector), and `coords_interp` in array dimension order. The previous keyword spellings remain aliases until a separate deprecation. Supplying both spellings of one argument raises `TypeError`. The compiled kernels rely on matching shapes and ascending coordinates. The public wrappers check these before dispatch.

`Grid.sample` takes named positions. It is pointwise and returns the value at each position it is given, shaped as the positions broadcast, and not a grid. Given positions that form a grid, as in the replacement for `dicom_dose_interpolate` under "Where the stable surface departs", it returns a gridded array without names, in the order in which the caller built the positions.

Sample statistics use the same NaN policy on all grid types. Skip and warn once by default. Explicit `skipna=True` skips silently and `False` propagates. A reduction removes the reduced dimensions and returns a scalar or a plain grid. An extremum point selects one actual sample and preserves its state. Ties use the search order in decision 9.

The grid operations implement named selection, reversal, value replacement, pointwise alignment and interpolation. `isel` retains fixed positions in `fixed_coords`. Only `drop_fixed` discards a selected coordinate. `sel` finds existing samples by position. Its nearest mode stores the actual sample position, with ties resolved towards the lower coordinate. Fixed coordinates must match exactly, even with a tolerance. Bounds describe sample centres. Uniformity compares each interval to the first ascending one, as in gamma. `reorder_like` requires matching dimensions, fixed names and coordinate systems. Its default tolerance is zero and it never resamples. `with_values` returns a plain grid. `dose_grid(dataset, storage_order=True)` describes the original pixel layout for alignment.

`sample` broadcasts point coordinates. `interp` evaluates a Cartesian product, preserving omitted dimensions and fixing scalar positions. `resample_like` takes the target grid's geometry, checking all physical names and the coordinate system. Both grid methods interpolate within the source bounds and preserve the source dose interpretation. Interpolating gamma cannot produce new pass counts, so it returns a plain grid.

`DoseGrid.relative_to` divides by a stated reference in the source units. Its result has units `RELATIVE` with the reference mapped to 1.0. Imported relative dose has no inferred scale. Gamma rejects comparisons between the two conventions. When both grids have explicit references, their values are compared as fractions. The references may differ. Gamma checks the source units even for fractions, allowing recognised scales of gray after normalisation. It still requires matching dose types and modifiers.

## The problem

There was no written rule for the order of axes, and PyMedPhys's code follows at least seven. Two of those orders are each right for what they describe. A position is written (x, y, z). A multi-frame RT Dose pixel array, as pydicom reads it, is indexed (slice, row, column), which for the usual head-first supine transverse grid is (z, y, x). Functions have settled on one or the other case by case, and a caller has to remember which applies where. The audit in #2811 lists the seven orders and where each is used.

### A wrong order passes silently on a square grid

`image` below holds the same dose as `dose`, indexed [y, x] as an image is, and as a DICOM slice is stored when its Image Orientation (Patient) is (1, 0, 0, 0, 1, 0). Label the image in (y, x) order and gamma matches it to the dose by name. Labelling it in (x, y) order would still compare the wrong physical points.

```{code-cell} ipython3
import numpy as np

import pymedphys

x = np.linspace(-10, 10, 21)
y = np.linspace(-10, 10, 21)
xx, yy = np.meshgrid(x, y, indexing="ij")
dose = 100 * np.exp(-((xx - 3) ** 2 / 18 + yy**2 / 72))  # dose[i_x, i_y]

image = dose.T  # the same dose laid out as an image: image[i_y, i_x]

dose_grid = pymedphys.Grid(dose, {"x": x, "y": y})
image_grid = pymedphys.Grid(image, {"y": y, "x": x})
right = pymedphys.gamma(image_grid, dose_grid, 2, 2)
wrong = pymedphys.gamma(pymedphys.Grid(image, {"x": x, "y": y}), dose_grid, 2, 2)
print(right)
print(wrong)
```

```{code-cell} ipython3
:tags: [remove-cell]

assert (right.passed, right.analysed) == (179, 179)
# Three of the 84 passing points lie on the search's pass threshold: a grid
# point exactly 2 mm away has exactly their dose, and no sample the search
# takes gives less, so the search gives them 1, which passes. Computed, it is
# one rounding step below 1, so a change in rounding that put it above 1 would
# move this count.
assert (wrong.passed, wrong.analysed) == (84, 179)
```

A dose compared with itself passes 84 of 179 points, where the right call passes 179 of 179, with no error and no warning. Both arrays are 21 by 21, so the check that each coordinate array fits its dimension passes. A 512 by 512 CT slice, a square film scan, and many dose slices are square. On a grid that is not square the same mistake is caught:

```{code-cell} ipython3
y_short = np.linspace(-8, 8, 17)
xx, yy = np.meshgrid(x, y_short, indexing="ij")
dose_short = 100 * np.exp(-((xx - 3) ** 2 / 18 + yy**2 / 72))  # [i_x, i_y]

try:
    pymedphys.Grid(dose_short.T, {"x": x, "y": y_short})
except ValueError as error:
    message = str(error)
print(message)
```

```{code-cell} ipython3
:tags: [remove-cell]

assert "coords" in message and "x" in message
```

### Layout-independent gamma

With the previous array interface, search directions depended on the dimension order. For the field below, the sampled result was 0.999612 in (x, y) order and 1.000764 in (y, x) order. Gamma now matches names and searches a fixed working order. Both layouts give the same sampled result.

```{code-cell} ipython3
x = y = np.linspace(-2, 2, 5)
xx, _ = np.meshgrid(x, y, indexing="ij")
evaluation = 102.235 - 2 * xx  # evaluation[i_x, i_y]

reference = pymedphys.Grid([[100.0]], {"x": [0.0], "y": [0.0]})
evaluation_xy = pymedphys.Grid(evaluation, {"x": x, "y": y})

stored_xy = pymedphys.gamma(reference, evaluation_xy, 1, 1)
stored_yx = pymedphys.gamma(
    reference.transpose("y", "x"), evaluation_xy.transpose("y", "x"), 1, 1
)
exact = 2.235 / np.sqrt(5)

print(f"stored [x, y]: {stored_xy.values[0, 0]:.6f}")
print(f"stored [y, x]: {stored_yx.values[0, 0]:.6f}")
print(f"exact:         {exact:.6f}")
```

```{code-cell} ipython3
:tags: [remove-cell]

assert f"{stored_xy.values[0, 0]:.6f}" == "1.000764"
assert f"{stored_yx.values[0, 0]:.6f}" == "1.000764"
assert f"{exact:.6f}" == "0.999522"
assert stored_xy.passed == 0 and stored_yx.passed == 0

# The exact value describes this fixture: the evaluated dose is 102.235 at
# x = 0, falls by 2 for each mm of x, and does not vary with y, so linear
# interpolation leaves it a plane. The minimum of
# sqrt(x**2 + y**2 + (2.235 - 2 * x)**2) is at y = 0 and x = 2 * 2.235 / 5,
# which lie inside the grid.
assert np.all(evaluation == evaluation[:, :1])
assert np.allclose(np.diff(evaluation, axis=0), -2, rtol=0, atol=1e-12)
assert np.isclose(evaluation[2, 0], 102.235, rtol=0, atol=1e-12)
minimiser = 2 * 2.235 / 5
assert x[0] <= minimiser <= x[-1] and y[0] <= 0 <= y[-1]
assert f"{minimiser:.3f}" == "0.894"
```

The exact value is 0.999522, reached at x = 0.894 mm inside the grid. The shell search reports 1.000764 in either layout and the point fails at 1%/1 mm. A common working order removes layout dependence. The sampled search still has finite resolution.

### An order has a meaning in one coordinate system only

For one head-first supine dose array in the usual orientation, the stored dimensions run along (z, y, x) of the DICOM patient coordinate system. With the patient treated head first supine and every table angle at zero, they run along (y, z, x) of the IEC fixed system, whose y points towards the gantry and whose z points upwards. A rule of the form "arrays are (z, y, x)" is therefore true in one coordinate system only. The order of an array's dimensions cannot carry their meaning; their names can.

## The three rules

1. **A position or direction is ordered (x, y, z).** An array of positions holds the components along its last dimension, shape `(..., 3)`. DICOM writes three-dimensional positions this way (Image Position (Patient), Contour Data, Isocenter Position), and so do `_geometry` and the de-identification engine. A position in a two-dimensional system keeps that system's two components in its order, shape `(..., 2)`, such as the (x, y) of RT Image Position, and is not padded to three.
2. **Anything with one entry per array dimension follows the array.** Coordinates, shape, spacing, index tuples, and the rows or columns of a direction matrix: entry *i* describes dimension *i* of the array it belongs to. `pymedphys.gamma`, `pymedphys.interpolate.interp`, and SciPy's `RegularGridInterpolator` already work this way. No function returns per-dimension values in (x, y, z) order for an array that is not laid out (x, y, z).
3. **A grid carries a name for each dimension, and functions match by name.** A public function that returns a gridded array returns a grid: the array with its dimension names, its coordinates, and its coordinate system. A public function that takes two grids matches their dimensions by name and refuses grids in different coordinate systems. No public function needs its caller to know the order of a grid's dimensions, so one that acts along a dimension of a grid takes its name and not its number.

Rules 1 and 2 describe what most of the library already does. Rule 3 is the change: it stops the two orders meeting in the caller's code.

## Default layout

A function that reads patient data into a scalar grid aligned with the axes of the DICOM patient coordinate system returns dimensions `("z", "y", "x")` with ascending coordinates, as `pymedphys.dicom.zyx_and_dose_from_dataset` has since [#2066](https://github.com/pymedphys/pymedphys/pull/2066). A transverse array that has no slice dimension has dimensions `("y", "x")`, also with ascending coordinates. A single-slice RT Dose is not such an array: `zyx_and_dose_from_dataset` keeps its z as a dimension of length one, whereas a slice selected from a grid keeps its z as a scalar coordinate (decision 10). Data that no such grid represents is never resampled or relabelled to fit this default. A reader either refuses it, as `zyx_and_dose_from_dataset` refuses an RT Dose that is oblique by more than the 1e-4 within which it snaps direction cosines (see "What names cannot catch"), or keeps its geometry and names its own dimensions. The de-identification previews keep the encoded directions of an oblique RT Dose, and sample it only to draw it. An array whose dimensions are not patient axes, such as the colour samples of an RGB image or cine frames in time, names them for what they are. The stored-layout grid returned by `dose_grid(dataset, storage_order=True)` does not follow this default either: it keeps `pixel_array` as stored, names each dimension by the patient axis it runs along, such as `("z", "x", "y")` for a decubitus RT Dose, and leaves descending coordinates descending. The `("z", "y", "x")` layout needs the least rearrangement and matches the tools around the library:

- DICOM encodes each image plane row by row from its top-left pixel ([PS3.3 C.7.6.3.1.4](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.7.6.3.html#sect_C.7.6.3.1.4)), and pydicom returns a multi-frame RT Dose pixel array, which has one sample per pixel ([PS3.3 C.8.8.3.4.1](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.8.3.4.html#sect_C.8.8.3.4.1)), as `(slices, rows, columns)`. An RT Dose whose Image Orientation (Patient) is within 1e-4 of (1, 0, 0, 0, 1, 0) in each value, the usual orientation for head-first supine, is therefore used as stored when its slice offsets increase. Where they decrease, `zyx_and_dose_from_dataset` reverses the slices together with their z coordinates, since ascending coordinates paired with the stored slices would reverse the dose along z. Slice offsets increase along the cross product of the row and column directions ([PS3.3 C.8.8.3.2](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.8.3.2.html)), which points to the feet in the four orientations usual for feet-first patients, so for those it reverses the slices where the offsets increase. It accepts only the eight transverse orientations, within the same 1e-4 (see "What names cannot catch"), and in the seven other than (1, 0, 0, 0, 1, 0) it also reverses or swaps the in-plane dimensions. It decides from Image Orientation (Patient) and the slice offsets, never from Patient Position, which is nominal: an RT Dose of a head-first supine patient encoded as (-1, 0, 0, 0, -1, 0) has both in-plane dimensions reversed.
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
| `points` | Positions, with their components along the last array dimension. In a named three-dimensional coordinate system they are (x, y, z), shape `(..., 3)`, and in a two-dimensional one they are its two components, shape `(..., 2)`. For a function that takes bare arrays they follow its coords, as `points_interp` does. | PyMedPhys |
| `coordinate_system` | Which x, y, and z are meant, such as "DICOM patient" or "IEC fixed". Spelt in full. | DICOM and IEC 61217 |
| spacing | The distance between neighbouring coordinates along a dimension. | DICOM |
| x, y, z | The directions of a named coordinate system, and the names of dimensions that run along them. Not "first, second, third". | DICOM and IEC 61217 |
| slice, row, column | The spatial dimensions of an image or dose as stored, in the order of its `pixel_array`: (slice, row, column) for a multi-frame RT Dose. Used only for storage order. | DICOM |

As names of dimensions, slice, row, and column describe storage order only. In other names and in prose, a 2D section of an image or a dose is still called a slice.

These uses end:

- **`axes` and `axis` for coordinates**, as in `axes_reference` and `axes_known`. `axis` is NumPy's word for the number of a dimension, and `Axes` is Matplotlib's word for a plot, so a script that also calls NumPy with `axis=`, or plots on Matplotlib `Axes`, would use the word in two senses.
- **`coords` for anything else.** The coordinates of every voxel are a `meshgrid`, a list of positions is `points`, and a coordinate system is a `coordinate_system`.
- **`grid` for coordinates without values**, as `pymedphys.metersetmap.grid` returns, and for meshgrid arrays.
- **`mesh` for a meshgrid.** A mesh is a surface of points and triangles, as in DICOM's Surface Mesh module.
- **"DICOM order" and `zyx` for (z, y, x).** DICOM's own order for a position is (x, y, z), and a grid carries its order in its names.
- **"resolution" for spacing**, as in `grid_resolution`.

A docstring states a layout one way: "indexed `[z, y, x]`" for an array, and "dimensions `("z", "y", "x")`" for a grid.

A call of `numpy.meshgrid` takes `indexing="ij"` and its arguments in the order of the array's dimensions, as `yy, xx = np.meshgrid(y, x, indexing="ij")` for an array indexed `[y, x]`. Converting a call that uses "xy" indexing, by default or by name, also swaps its first two arguments and its first two outputs: adding `indexing="ij"` alone swaps the first two dimensions of every output, which no check of shape catches on a square grid.

### What the vocabulary does not rename

- **Names that a standard or another library owns**, used in its meaning: DICOM's attribute names and module names, such as Grid Frame Offset Vector, Dose Grid Scaling, Deformable Registration Grid, and Surface Mesh; Matplotlib's `Axes`; NumPy's `axis=`; and SciPy's own parameter names.
- **Other senses of a word that the vocabulary does not use**: the resolution of an image in pixels, "resolution" in the sense of resolving a file pattern, and the CIE XYZ colour space.
- **Serialised names**: a key in a report, an input to a digest, a field of a stored format, or a fixture on disk. Changing one is a format change, made in a pull request of its own that says so.

## Where the stable surface departs

The 1.0 roadmap ([#2140](https://github.com/pymedphys/pymedphys/issues/2140)) defines the stable surface: every public name importable from `pymedphys` and its public modules, except those under `pymedphys.beta` and `pymedphys.experimental`, together with the command-line interface and the documented configuration keys. This table covers its Python names, and lists every departure found in the signatures of the public modules and in the documentation's examples. Each departure stays until its replacement exists, and an interface is deprecated only after its replacement and migration guidance are released, as [CONTRIBUTING.md](https://github.com/pymedphys/pymedphys/blob/main/CONTRIBUTING.md#open-and-review-a-pull-request) requires.

| Name today | Departure | What replaces it |
| --- | --- | --- |
| Previous `pymedphys.gamma` signature | Coordinates and values travel separately and are matched by position | `pymedphys.gamma(reference, evaluation, ...)`, with two grids matched by name, and no other call form (decision 11) |
| `pymedphys.dicom.zyx_and_dose_from_dataset` | An order in its name, and coordinates and values returned separately | `pymedphys.dicom.dose_grid`, which returns a grid with dimensions `("z", "y", "x")` and ascending coordinates, in the DICOM patient coordinate system |
| `pymedphys.dicom.dicom_dose_interpolate` | Coordinates taken as a tuple in (z, y, x) order, which it calls "DICOM order" | `grid.sample(z=zz, y=yy, x=xx)`, with `grid = pymedphys.dicom.dose_grid(dataset)` and `zz, yy, xx = np.meshgrid(z, y, x, indexing="ij", sparse=True)`. `Grid.sample` takes positions by dimension name and is pointwise: given `z`, `y`, and `x` as they are, two coordinates on each dimension give two values, where `dicom_dose_interpolate` gives all eight combinations |
| `axes_known`, `axis_known`, and `axes_interp` in `pymedphys.interpolate` | `axes` for coordinates | `coords_known`, `coord_known`, and `coords_interp`. The functions themselves stay on bare arrays, as #2811 plans, so `interp` with `coords_interp` and `keep_dims=True` still returns a gridded array: an exception to rule 3 (see "Status") |
| `pymedphys.metersetmap.calculate`, `grid`, `grid_resolution`, `grid` in `display`, and `Delivery.metersetmap` | `grid` for a dict of coordinates, listed as mlc then jaw for an array indexed [jaw, mlc]; "resolution" for spacing | `pymedphys.metersetmap.calculate_grid` and `Delivery.metersetmap_grid`, which return a grid with dimensions `("jaw", "mlc")` and take `spacing`, and `display`, which accepts such a grid as its first argument with `metersetmap` left out and an optional `spacing` in mm (decision 5) |
| `pymedphys.electronfactors`: `create_transformed_mesh`, and `x_test`, `y_test`, `x_data`, `y_data`, and `z_data` in `calculate_deformability` | `mesh` for coordinates and values, which it returns separately, as 1D coordinates in (x, y) order for values indexed [y, x]; x, y, and z for the variables of a fitted model | Settled with the roadmap's decision on `electronfactors` |

The deprecated shims `pymedphys.mudensity` (`calculate`, `grid`, and `display`) and `Delivery.mudensity` carry MetersetMap's departures, and are removed rather than replaced, as the roadmap plans.

These already comply: `slice_axis`, `points_interp`, `keep_dims`, and `interp_coords`. `pymedphys.dicom.depth_dose` and `profile` return the dose at the depths or displacements they are given, in that order, and stay as they are.

## What names cannot catch

- **A mislabelled square array.** A grid refuses coordinates without names, and coordinates whose length does not match the array along their dimension. In the first example above, `image` labelled `{"x": x, "y": y}` passes both checks, because the grid is square. Names move the statement of what each dimension is to one place, normally the function that reads a file, and away from every call that uses the array. They cannot check that statement.
- **Tilted, sheared, or oblique grids.** A grid has one 1D array of coordinates for each dimension, so each of its dimensions runs along one direction of its coordinate system, and it cannot represent other geometry. The RT Dose loader accepts only the eight transverse orientations, whose rows and columns run along x and y, and refuses every other, including coronal and sagittal ones that a grid could represent. It snaps direction cosines that are each within 1e-4 of one of the eight to it. A tilt of 1e-4 radians passes, and moves a voxel 1 m from the first voxel by up to 0.1 mm, so equal coordinates from two datasets do not show that their voxels coincide. Code that compares the geometry of two datasets uses their direction cosines as encoded, as the check that RT Doses share a grid before they are summed does.
- **Frames of reference.** Two grids can have the same dimension names, the same coordinates, and the same "DICOM patient" label in different frames of reference, and nothing in a grid shows it. Gamma compares coordinates as given. Before comparing doses, the caller establishes that both grids are in one physical frame, applying any registration needed to bring them into it (decision 6).

## Decisions

The maintainers made these decisions on 1 December 2026. Decisions 1 to 10 answer #2811's, with its numbering, and where #2811's text differs from a decision recorded here, this note holds. This note and its `AGENTS.md` section record decision 1, and decision 3's rename has merged. [#2847](https://github.com/pymedphys/pymedphys/pull/2847) implements decision 2's carrier, `pymedphys.Grid`, with its reference page; decision 3's names `Grid`, `dims`, `coords`, `values`, and `coordinate_system`; decision 12's `with_coordinate_system`; and decision 14's names of dimensions. [#2845](https://github.com/pymedphys/pymedphys/pull/2845) implements decision 13's conversion of positions, `pymedphys.coordinate_systems.convert_points` and `transform`, with `PatientSetup`; its conversion of grids is not implemented yet. The initial #2811 migration adds the DICOM and MetersetMap grid producers and two-grid gamma. Later grid operations, the conversion of grids between coordinate systems, and the remaining vocabulary sweep are tracked separately.

| # | Decision | Why |
| --- | --- | --- |
| 1 | The three rules and the vocabulary, as written above, and repeated in `AGENTS.md` for coding agents. | Rules 1 and 2 keep what most of the library does. Rule 3 stops the two orders meeting in the caller's code, where the first example goes wrong, instead of documenting the hazard. |
| 2 | The carrier is PyMedPhys's own `Grid`, not an `xarray.DataArray`. A grid converts in one line, `xarray.DataArray(grid.values, coords=grid.coords, dims=grid.dims, attrs={"coordinate_system": grid.coordinate_system})`, which carries the coordinate system only as metadata in `attrs`. A grid's `coords` holds only its dimensions, so converting a slice that keeps a coordinate fixed by selection (decision 10) also passes that coordinate, or the slice loses its position. | Returning a `DataArray` would put a type that PyMedPhys does not control into the stable surface before the internal trial that #1771 made a condition. xarray requires pandas, which the `gamma` and `dicom` extras do not install. xarray's arithmetic aligns its operands by coordinate and by default keeps only their intersection, which is unsafe for a dose difference. |
| 3 | The names: `Grid`, `GammaGrid`, `dims`, `coords`, `values`, `coordinate_system`, `meshgrid`, and `pymedphys.dicom.dose_grid`. The private `qc_surfaces.Grid` of the de-identification engine was renamed `AlignedGrid` ([#2840](https://github.com/pymedphys/pymedphys/pull/2840)) to free the name `Grid`. It holds coordinates without values, which the vocabulary does not call a grid, so its name is reviewed with the engine's other private names in the sweep of decision 7. | xarray's and NumPy's words in their meanings where they have one, and otherwise PyMedPhys's own (`Grid`) or the standards' (`coordinate_system`), as under "Vocabulary". |
| 4 | `pymedphys.gamma` returns a `GammaGrid`: a grid of the gamma values that keeps its settings through every selection and rearrangement, and counts `passed` and `analysed` from the values it holds. `eligible` moves into the settings. A list for either criterion returns a tuple of `GammaGrid`s, one for each pair of criteria, and a list of one returns a tuple of one. | A slice then reports its own counts, and nothing stored can go stale. A result that held a plain grid would lose its criteria in every slice. |
| 5 | MetersetMap gains `pymedphys.metersetmap.calculate_grid` and `Delivery.metersetmap_grid`, which return a grid; the method returns a tuple of grids, one for each angle, when gantry angles are given. `display` accepts one of these grids as its first argument, with `metersetmap` left out. For a grid, `display` takes `spacing` in mm or the existing `grid_resolution`. A single cell needs an explicit width. Giving both spellings raises `TypeError`. The functions that return arrays are deprecated once these are released. | Callers who compare MetersetMaps with gamma change their code once. The array functions are deprecated only after their replacements are released, as `CONTRIBUTING.md` requires. |
| 6 | Frames of reference are neither compared nor carried. Gamma compares coordinates as supplied, and before comparing doses the caller establishes a common physical frame and applies any required registration. | A Frame of Reference UID identifies the frame that a dataset declares ([PS3.3 C.7.4.1.1.1](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.7.4.html#sect_C.7.4.1.1.1)). Two different UIDs identify two declared frames, which the caller may still know how to align, for example through a phantom registration. The UIDs do not carry that alignment, and gamma receives only the two grids, so establishing a common frame stays with the caller. |
| 7 | The vocabulary reaches all private code, in one sweep. Gamma's private names change as gamma moves to grids. The rest are renamed from one inventory that the maintainers review first. A rename never changes behaviour, and a private function whose behaviour breaks rule 1 or 2 is renamed to say what it does, with its behaviour listed as a follow-up. | One vocabulary throughout, rather than two meanings of `axes` side by side until each module is next changed. |
| 8 | [#1771](https://github.com/pymedphys/pymedphys/issues/1771) stays open, narrowed to Patient Position and the orientation of the patient relative to the equipment, and closes when `pymedphys.coordinate_systems` and reading the patient setup from an RT Plan have merged. | A grid carries the coordinates and their system that #1771 asked for. What remains of it is how the patient lies relative to the treatment equipment, which those two additions provide. |
| 9 | Gamma puts both grids into one working order, with ascending coordinates: `z`, `y`, `x` for those names, then any other name in alphabetical order. It returns the gamma values in the reference's layout. | Values, and the points a seed draws for a random subset, no longer depend on how either grid is stored. A dose as a loader returns it, and a MetersetMap as it is stored, `("jaw", "mlc")`, are searched exactly as today. |
| 10 | A coordinate fixed by selecting one index is kept, as a scalar coordinate, and gamma treats it as a dimension with one coordinate. Dropping it takes an explicit call. | Otherwise two slices of equal dose 10 mm apart compare as coincident, with gamma 0 where it is 5 at 2 mm. |
| 11 | The call of `pymedphys.gamma` with coordinates and doses is removed. A call in that form raises a `TypeError` that shows the new call. A reference with repeated coordinates, which that call accepts and a grid refuses, is combined by the caller, which changes the number of points analysed; nothing in the library does it for them. | Keeping it would leave the first example reachable from every existing script. |
| 12 | Two grids must state the same coordinate system, or both state none. A stated system against an unstated one is refused. `with_coordinate_system` states a system on a grid that has none, and never removes or replaces one; its refusal says how to rebuild the grid instead. | An unstated system is not evidence of a match. Removing a true label would be the easiest way past the refusal, and replacing one would be a false statement about the coordinates. |
| 13 | `pymedphys.coordinate_systems` converts positions and grids between "DICOM patient", "IEC patient", and "IEC fixed". A conversion to or from IEC fixed takes a patient setup, as an RT Plan states it: the Patient Position, the isocentre, which the conversion takes as IEC fixed's origin, and the table angles. The Patient Position is nominal ([PS3.3 C.7.3.1.1.2](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.7.3.html#sect_C.7.3.1.1.2)), so such a conversion is exact only for a patient lying as it states. Converting a grid transforms its coordinates, with any change of sign and origin, and renames its dimensions; it never resamples the values. That needs a rotation that takes each dimension of the grid to one axis of the target system. A rotation that nearly does so is snapped to the nearest one that does, where the snap moves no corner of the grid more than 0.1 mm, with a warning above 0.01 mm: the limits of the check that RT Doses share a grid before they are summed. Any other rotation is refused for a grid, and the refusal points to converting positions instead. | Rule 3 refuses grids in different systems, so a caller needs a way to bring them into one. |
| 14 | A dimension name is any non-empty string, unique within its grid, and names are compared exactly, so `"X"` and `"x"` differ. | A restriction to Python identifiers bought nothing, since a name can always be passed as `**{"crossline position": 0}`. |

## How the convention is checked

`pymedphys.Grid` refuses coordinates without names, a name that is empty or repeated, and coordinates whose length does not fit the values along their dimension. Beyond that, the convention is checked in review, against this note. The following checks apply to the 0.42 grid interfaces.

- a function that takes a separate argument for each dimension takes each by name, as a keyword, as `Grid.sample(x=..., y=..., z=...)` does;
- a test of the grid, DICOM, interpolation, MetersetMap, and delivery interfaces fails on `axes`, `zyx`, `mesh`, or `resolution` as a word in a name, except in the names listed under "Where the stable surface departs", which it allows until they are removed. It checks words and not meanings, so it backs the vocabulary and does not replace review;
- a test checks that library code calls `numpy.meshgrid` with `indexing="ij"`;
- when the inventory of decision 7 has been reviewed and applied, add a check for reintroduced private names.

A test of code that could get an order wrong uses grids with a different length along every dimension, and values that no flip or transpose preserves, in every supported orientation. On a square or cubic grid a transpose passes every check of shape and length, and only values that it does not preserve can show it. Square or isotropic test data hid the wrong orders recorded for the MapCHECK reader in [#2133](https://github.com/pymedphys/pymedphys/issues/2133) and for the Pinnacle exporters in [#1653](https://github.com/pymedphys/pymedphys/issues/1653).
