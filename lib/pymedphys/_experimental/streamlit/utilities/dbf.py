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
