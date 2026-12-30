=====
Gamma
=====

Start with two dose profiles from CSV files, or read a pair of DICOM RT
Dose files. Both examples compare grids with named coordinates in mm.
The result follows the reference grid and records the settings, analysed
points, and pass count.

.. toctree::
    :maxdepth: 2

    1D-from-csv
    from-dicom
    speed-up
    effect-of-noise

See the :doc:`grid reference </users/ref/lib/grid>` for selecting and
aligning samples, the :doc:`DICOM reference </users/ref/lib/dicom>` for
dose geometry, and the :doc:`gamma reference </users/ref/lib/gamma>` for
criteria, sampling, and search accuracy.

For a measured old-versus-new implementation comparison and a runnable
workstation benchmark, see
:doc:`/contrib/info/gamma-performance`.
