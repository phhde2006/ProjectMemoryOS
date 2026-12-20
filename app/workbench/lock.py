"""Per-database process leases. OS releases the byte lock on process death."""

import os
from pathlib import Path


def exclusive(db: Path, name: str):
    f = db.with_name(db.name + "." + name + ".lock").open("a+b")
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None
