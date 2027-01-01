===================
Library Reference
===================

PyMedPhys has a range of modules that are able to be exposed from within Python
itself. Below is the documentation for a range of these libraries.

.. toctree::
    :maxdepth: 2

    ../../../genindex
    coordinate-systems
    dicom
    delivery
    rechecking
    gamma
    grid
    interp
    mosaiq
    metersetmap
    trf
    electronfactors
    pinnacle
    experimental/index

Downloaded reference data
-------------------------

For a private cache, set ``PYMEDPHYS_DATA_DIR`` to a directory you control
without links to other locations. PyMedPhys requests owner-only access on
POSIX when it creates the cache directory. It leaves existing permissions
alone. Check the directory permissions yourself on Windows, or if other
people already use the cache.

Use relative names such as ``examples/data.zip``. Before downloading from
Zenodo, check the whole listing for unsafe names even when selecting a
subset. Give each file a distinct path. For example, ``File`` and ``file``
conflict on every platform, as do ``x`` and ``x/y``. The archive
``data.zip`` reserves ``data`` and everything under it. File names must
also leave room for the cache's locks and extraction markers.

If the 8 MiB record limit is exceeded, check the catalogue or
ask the record owner for a smaller listing. Download size and archive
member names are separate from these catalogue checks. Keep the default
hash checks enabled when working with registered data.

.. autofunction:: pymedphys.data_path

.. autofunction:: pymedphys.zip_data_paths

.. autofunction:: pymedphys.zenodo_data_paths
