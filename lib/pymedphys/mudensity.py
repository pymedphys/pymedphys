from functools import wraps as _wraps

from ._vendor.deprecated import deprecated as _deprecated
from .metersetmap import WARNING_MESSAGE as _WARNING_MESSAGE
from .metersetmap import calculate as _calculate
from .metersetmap import display as _display
from .metersetmap import grid as _grid


def _legacy_alias(function, name):
    # The decorator reads the wrapped function's name for each warning.
    # Only rename this module's copy, since the live API shares the original.
    @_wraps(function)
    def forward(*args, **kwargs):
        return function(*args, **kwargs)

    forward.__name__ = f"pymedphys.mudensity.{name}"
    forward.__qualname__ = name
    forward.__module__ = __name__
    return _deprecated(
        reason=f"This has been replaced with `pymedphys.metersetmap.{name}`"
    )(forward)


calculate = _legacy_alias(_calculate, "calculate")
display = _legacy_alias(_display, "display")
grid = _legacy_alias(_grid, "grid")
WARNING_MESSAGE = _WARNING_MESSAGE
