"""Small fixed update bootstrap. The development manifest cannot replace this file."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
from hub_launch import exclusive, BusyError
from app.integrated_update import apply,launch_channel,ACCEPTANCE_CHANNEL

def main():
    p=argparse.ArgumentParser();p.add_argument('--manifest-hash',required=True)
    p.add_argument('--isolated-acceptance',action='store_true');args=p.parse_args()
    root=Path(__file__).resolve().parent
    deadline=time.monotonic()+30
    while True:
        try:
            with exclusive(root):
                channel=launch_channel(root,args.isolated_acceptance)
                if args.isolated_acceptance:
                    if channel!=ACCEPTANCE_CHANNEL or not os.environ.get('LOCALAPPDATA'):
                        raise ValueError('Acceptance update requires explicit isolated package and original appdata')
                    apply(root,args.manifest_hash,channel=channel)
                else:apply(root,args.manifest_hash)
            break
        except BusyError:
            if time.monotonic()>deadline:raise
            time.sleep(.2)
    flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}
    command=[sys.executable,str(root/'hub_integrated.py')]
    if args.isolated_acceptance:command.append('--isolated-acceptance')
    subprocess.Popen(command,cwd=root,**flags)

if __name__=='__main__':
    try:main()
    except Exception:
        # No account state or response bodies. Keep the installed app available.
        if os.name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'更新に失敗しました。バックアップとインストール先を確認して再起動してください。','Chappy Hub 更新',16)
        raise
