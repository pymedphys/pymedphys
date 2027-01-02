import struct

from pymedphys._imports import dbfread


def get_dbf_table(path):
    """Open a fresh DBF reader. Later iteration reads the records lazily."""
    try:
        return dbfread.DBF(path)
    except (dbfread.DBFNotFound, FileNotFoundError):
        # Preserve the XML fallback when FRAME.DBF is absent.
        raise FileNotFoundError("DBF table could not be opened") from None
    except PermissionError:
        raise PermissionError("Cannot access DBF table") from None
    except OSError:
        raise OSError("Cannot open DBF table") from None
    except (ValueError, LookupError, struct.error):
        raise ValueError("Invalid DBF table header") from None


def read_dbf_records(table):
    """Read every record of a table, without quoting a field in an error."""
    try:
        # list(table) would count the records first, which never ends if a
        # damaged header says that they have no length.
        return list(iter(table))
    except OSError:
        raise OSError("Cannot read DBF table") from None
    except (ValueError, LookupError, TypeError, struct.error):
        raise ValueError(
            "Cannot read a record in the DBF table. Check the table for damage."
        ) from None
