"""Separate integrated launch entry; original conversations remain unchanged."""
from pathlib import Path
from copy import deepcopy
from hub_launch import exclusive

def initialize_history(original,target):
    """Copy once, never overwrite an existing target or mutate the source."""
    if target.path.exists():return False
    if original.path.exists():
        state=deepcopy(original.load())
        # Historical results are kept, but a copied run must not resume in
        # another installation. Keep all original data in the source vault.
        for r in state.get("runs",{}).values():
            if r.get("state") in ("queued","running","paused","stopped","interrupted"):
                r["state"]="copied_read_only"
        target.save(state)
    else:target.load()
    return True

def factory(root,vault,original):
    from dev_siwc_live_probe import WindowsVault
    from app.integrated_ui import IntegratedApp
    target=WindowsVault()
    target.path=original.path.parent/"integrated-conversations.dpapi"
    initialize_history(original,target)
    return IntegratedApp(root,vault,target,original)

if __name__=="__main__":
    from dev_siwc_desktop import _main_foundation
    from app.integrated_update import recover
    root=Path(__file__).resolve().parent
    with exclusive(root):
        recover(root)
        _main_foundation(factory)
