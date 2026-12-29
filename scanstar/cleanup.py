"""Remove only ScanStar job directories while holding the service lock."""
import logging
from pathlib import Path
import re
import shutil
import sys


def purge(store, path):
    if path.parent != store or not re.fullmatch(r"[a-f0-9]{32}", path.name) or path.is_symlink():
        return
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError:
        logging.exception("Could not remove expired ScanStar job")


def sweep(store):
    for path in store.iterdir():
        if path.is_dir():
            purge(store, path)


if __name__ == "__main__":
    # The inherited lock prevents a new instance starting during crash cleanup.
    import os
    store = Path(sys.argv[1])
    if os.path.samestat(os.fstat(int(sys.argv[2])), (store / ".service.lock").stat()):
        sys.stdin.buffer.read()
        sweep(store)
