###########
MetersetMap
###########

*******
Summary
*******

.. automodule:: pymedphys.metersetmap
    :no-members:


***
API
***

Each MLC pair needs one physical width. The calculation assigns rows
using cumulative leaf edges, including where the width changes. Check
maps calculated with earlier versions near those transitions.

An angle selection must split fields at a zero-MU interval. For example,
a split between cumulative MU 10 and 20 would omit 10 MU. Both delivery
methods reject it. Calculate the whole arc for a continuous delivery.

.. autofunction:: pymedphys.metersetmap.calculate

.. autofunction:: pymedphys.metersetmap.calculate_grid

.. automethod:: pymedphys.Delivery.metersetmap_grid

.. autofunction:: pymedphys.metersetmap.grid

.. autofunction:: pymedphys.metersetmap.display
