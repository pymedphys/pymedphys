This module calculates plan complexity metrics for an RT Plan: the modulation
complexity score (McNiven et al, Med Phys 37(2) 2010; Masi et al, Med Phys 40(7)
2013) and the beam area, irregularity and modulation (Du et al, Med Phys 41(2)
2014). It is experimental, and the formulas are described in info.py.

To try it, run

    python -m pymedphys._experimental.plancomplexity.complexity

This opens a tkinter file dialog to choose an RT Plan file locally, and prints
the metrics of each beam.

Supported plans:
- Beams of type STATIC (step and shoot) or DYNAMIC (VMAT or sliding window). The
  plan must contain only such beams.
- A beam that declares an MLCX whose Leaf Position Boundaries (300A,00BE) are
  those of the 60 leaf pairs of the Millennium 120 MLC (leaf widths in data.py).
  Any other MLC, including an HD120, is rejected with a ValueError.
- ASYMX or X jaws and ASYMY or Y jaws, as declared in the Beam Limiting Device
  Sequence. A jaw pair that a beam does not declare does not limit the field.
  A declared device that the first control point does not give is rejected.
- A device that moves anywhere in the beam is listed at every control point; a
  device that never moves may be listed at the first control point only.

Limits:
- A beam whose aperture is closed while it delivers meterset, for example a
  sliding-window beam whose leaves start closed, makes the beam irregularity
  calculation raise ZeroDivisionError.
- The original code, before this revision, was tested on plans exported by
  Pinnacle. Native exports from other
  systems have not been checked.
- Beam area, irregularity and modulation take an interval's aperture at its
  first control point, so they approximate the aperture swept by an arc.
- The 1 mm leaf gap below which a leaf pair is closed is a convention of this
  module.
