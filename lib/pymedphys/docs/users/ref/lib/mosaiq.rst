######
Mosaiq
######

*******
Summary
*******

.. automodule:: pymedphys.mosaiq
    :no-members:



Saved credentials
-----------------

The operating system keyring stores the username and password separately.
If you tried to clear saved credentials and saw an error, check both
entries in the keyring before signing in again. PyMedPhys now attempts
both deletions even if the first fails. A missing entry can still cause
an error. A rejected deletion can leave the entry in place.


***
API
***

Connect and Query the Mosaiq Database
-------------------------------------

.. autofunction:: pymedphys.mosaiq.connect

.. autofunction:: pymedphys.mosaiq.execute
