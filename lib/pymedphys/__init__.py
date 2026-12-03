# ruff: noqa: F401

"""Module docstring."""

from . import (
    coordinate_systems,
    dicom,
    electronfactors,
    interpolate,
    metersetmap,
    mosaiq,
    mudensity,
    pinnacle,
    trf,
)
from ._data import data_path, zenodo_data_paths, zip_data_paths
from ._delivery import Delivery
from ._gamma.calculate import gamma
from ._gamma.counts import GammaPassCounts, gamma_pass_counts, gamma_percent_passed
from ._gamma.result import GammaProvenance, GammaResult, GammaSettings
from ._grid.grid import Grid
from ._trf.decode import read_trf as _read_trf
from ._vendor.deprecated import deprecated as _deprecated
from ._version import __version__, version_info

_read_trf.__name__ = "pymedphys.read_trf"
read_trf = _deprecated(reason="This has been replaced with `pymedphys.trf.read`")(
    _read_trf
)
