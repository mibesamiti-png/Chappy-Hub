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

def prepare_acceptance_profile(local_appdata,installation):
    """Separate private state for one candidate installation; never copy production state."""
    import hashlib,os
    from app.foundation_projects import reject_link,validate_root
    from app.siwc_protocol import ProtocolError
    base=validate_root(local_appdata)
    install=validate_root(installation)
    identity=hashlib.sha256(os.path.normcase(str(install)).encode("utf-8")).hexdigest()[:24]
    profile=base/"ChappyHubAcceptance"/identity
    if install.is_relative_to(profile) or profile.is_relative_to(install):
        raise ProtocolError("候補版と専用保存領域を分離してください")
    for part in (profile.parent,profile):
        reject_link(part);part.mkdir(exist_ok=True);reject_link(part)
    # Existing vault and lock files may not be links into another profile.
    for p in profile.rglob("*"):reject_link(p)
    return profile

def factory(root,vault,original,*,acceptance_profile=False,acceptance_base=None):
    from dev_siwc_live_probe import WindowsVault
    from app.integrated_ui import IntegratedApp
    target=WindowsVault()
    target.path=original.path.parent/"integrated-conversations.dpapi"
    initialize_history(original,target)
    app=IntegratedApp(root,vault,target,original)
    app.acceptance_profile=bool(acceptance_profile)
    app.acceptance_base=acceptance_base
    if acceptance_profile:
        enabled=app.update_channel_available()
        root.title("Chappy Hub — 独立した受入候補（専用更新）" if enabled else "Chappy Hub — 独立した受入候補（更新停止）")
    return app

if __name__=="__main__":
    import os,sys
    from app.integrated_update import recover,PENDING,launch_channel,ACCEPTANCE_CHANNEL
    root=Path(__file__).resolve().parent
    isolated=sys.argv[1:]==["--isolated-acceptance"]
    if sys.argv[1:] and not isolated:raise SystemExit("unknown launch option")
    with exclusive(root):
        channel=launch_channel(root,isolated)
        local=None
        if isolated:
            if channel==ACCEPTANCE_CHANNEL:recover(root)
            elif (root/PENDING).exists():raise SystemExit("更新保留中の導入先は使用できません。候補ZIPを別フォルダに展開してください。")
            local=os.environ.get("LOCALAPPDATA")
            if not local:raise SystemExit("LOCALAPPDATA unavailable")
            local=str(Path(local).resolve())
            os.environ["LOCALAPPDATA"]=str(prepare_acceptance_profile(local,root))
        else:recover(root)
        from dev_siwc_desktop import _main_foundation
        _main_foundation(lambda r,v,h:factory(r,v,h,acceptance_profile=isolated,acceptance_base=local))
