"""State locations for VEYL, with conservative legacy compatibility."""
from pathlib import Path


def select_state(home):
    home = Path(home)
    old, new = home / ".nexus", home / ".veyl"
    old_present = old.exists() or old.is_symlink()
    new_present = new.exists() or new.is_symlink()
    if old_present and new_present:
        raise RuntimeError("Both legacy and VEYL state directories exist. Resolve this manually before using VEYL.")
    return old if old_present else new


def select_workspace(home, state):
    home = Path(home)
    legacy = home / "nexus_test"
    return legacy if state == home / ".nexus" or legacy.exists() or legacy.is_symlink() else home / "veyl_test"


STATE_DIR = select_state(Path.home())
DEFAULT_WORKSPACE = select_workspace(Path.home(), STATE_DIR)
