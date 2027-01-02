# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2019 Simon Biggs, Matt Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import contextlib
import os
import pathlib
import tempfile
from copy import deepcopy

from pymedphys._imports import pydicom

from . import anonymise, coords, create
from .compat import ensure_transfer_syntax
from .coords import _DoseGridGeometry
from .dose_io import dose_from_dataset

# pylint: disable=W0201


class DicomBase:
    def __init__(self, dataset, copy=True):
        if copy:
            dataset = deepcopy(dataset)

        ensure_transfer_syntax(dataset)

        self.dataset = dataset

    @classmethod
    def from_file(cls, fp):
        """Instantiate a DicomBase instance from a filepath or file-like
        object.
        """
        dataset = pydicom.dcmread(fp, force=True)

        return cls(dataset)

    def to_file(self, fp):
        """Write the dataset to a path or open binary stream.

        On POSIX the destination directory must allow creating and
        renaming files. Stage a complete file with mode 0600 subject to
        the creation mask, then replace the destination. This replaces
        its permissions and any final symlink, leaving the link target
        alone. The last successful replacement wins.

        On Windows, write directly to retain existing file access rules.
        Protect the destination directory and check for incomplete output
        if a direct write fails. For open streams the caller controls
        permissions, error recovery, and closing the stream.
        """
        if os.name != "posix" or not isinstance(fp, (str, bytes, os.PathLike)):
            self.dataset.save_as(fp)
            return

        # Splitting before normalisation preserves a final slash or dot.
        parent, name = os.path.split(os.fsdecode(fp))
        if name in {"", ".", ".."}:
            raise OSError("A file destination is required for DICOM export.")
        try:
            directory = pathlib.Path(parent).resolve(strict=True)
            destination = directory / name
            descriptor, temporary = tempfile.mkstemp(
                prefix=".pmp-dicom-", suffix=".tmp", dir=directory
            )
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    self.dataset.save_as(stream)
                os.replace(temporary, destination)
            except BaseException:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(temporary)
                raise
        except OSError as error:
            raise OSError(error.errno, "Could not write DICOM export.") from None

    @classmethod
    def from_dict(cls, dictionary):
        """Instantiate a DicomBase instance from a dictionary of
        DICOM keyword/value pairs.
        """
        dataset = create.dicom_dataset_from_dict(dictionary)

        return cls(dataset)

    def _pydicom_eq(self, other):
        return self.dataset == other.dataset

    def __repr__(self):
        return self.dataset.__repr__()

    def __eq__(self, other):
        self_elems = sorted(list(self.dataset.iterall()), key=lambda x: x.tag)
        other_elems = sorted(list(other.dataset.iterall()), key=lambda x: x.tag)
        return self_elems == other_elems

    def __ne__(self, other):
        return not self == other

    def anonymise(  # pylint: disable = inconsistent-return-statements
        self, inplace=False
    ):
        to_copy = not inplace
        anonymised = anonymise.anonymise_dataset(self.dataset, copy_dataset=to_copy)

        if not inplace:
            return self.__class__(anonymised)


class DicomDose(DicomBase):
    def __init__(self, dataset, copy=True):
        super().__init__(dataset, copy=copy)

        self.mask = None

    @property
    def values(self):
        return dose_from_dataset(self.dataset)

    @property
    def units(self):
        return self.dataset.DoseUnits

    # TODO: Need to refactor the following to still be a view to the dataset
    # but not needlessly call the entire function.
    @property
    def x(self):
        x_value, _, _ = coords.xyz_axes_from_dataset(self.dataset, "DICOM")
        return x_value

    @property
    def y(self):
        _, y_value, _ = coords.xyz_axes_from_dataset(self.dataset, "DICOM")
        return y_value

    @property
    def z(self):
        _, _, z_value = coords.xyz_axes_from_dataset(self.dataset, "DICOM")
        return z_value

    @property
    def coords(self):
        """DICOM (x, y, z) of every voxel, indexed [xyz, slice, row, column]."""
        # Decubitus rows run along x, so follow the dataset's own mapping.
        geometry = _DoseGridGeometry.from_dataset(self.dataset)
        return coords.coords_from_xyz_axes(
            geometry.dicom_axes(), geometry.xyz_to_pixel_dimensions
        )


class DicomImage(DicomBase):
    pass


class DicomSeries:
    """A series of DicomImages within the same study set."""


class DicomStructure(DicomBase):
    pass


class DicomPlan(DicomBase):
    pass


class DicomStudy:
    """A DICOM study can hold one DICOM CT, one DICOM structure, one
    DICOM plan and one DICOM dose. These DICOM files must align via UID
    declaration.

    Not all types are required to create a DicomStudy.
    """


class DicomCollection:
    """A DicomCollection can hold an arbitrary number of DicomStudy objects."""
