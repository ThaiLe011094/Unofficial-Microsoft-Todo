import logging
import os
import shutil
from pathlib import Path

from plan_chat.config import DATA_DIR, LEGACY_DATA_DIR

logger = logging.getLogger(__name__)


def move_legacy_data(legacy: Path = LEGACY_DATA_DIR, target: Path = DATA_DIR) -> bool:
    """Move the data older versions kept in the source folder (<repo>/data) to the per-user
    data folder, the first time this version runs. Only into an empty folder, so nothing
    there is ever overwritten. Returns whether anything moved."""
    if not legacy.is_dir() or legacy.resolve() == target.resolve() or not any(legacy.iterdir()):
        return False
    if target.exists():
        if any(target.iterdir()):
            logger.warning("Not moving %s: %s already has data. Remove one of them.", legacy, target)
            return False
        target.rmdir()  # just created empty on startup; the rename below replaces it
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        legacy.rename(target)  # a single step on the same disk, so it can't half-happen
    except OSError:
        # Another disk: copy, and leave the old folder as it is rather than deleting anything.
        shutil.copytree(legacy, target)
        logger.warning("Copied app data from %s to %s - the old folder can be deleted.", legacy, target)
    else:
        logger.info("Moved app data from %s to %s", legacy, target)
    if os.name == "posix":
        target.chmod(0o700)  # it holds sign-in tokens
    return True
