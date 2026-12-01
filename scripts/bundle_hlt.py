"""Embed reviewed HLT modules in an existing Rev.22 updater target.
The old updater's exact allowlist stays valid; no bootstrap migration is required.
"""
import argparse
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
START='# BEGIN REVIEWED HLT BUNDLE\n'
END='# END REVIEWED HLT BUNDLE\n'
NAMES={'local':'app/hlt_local.py','desktop':'app/hlt_desktop.py',
       'v2_codec':'app/hlt_v2_codec.py','v2_contract':'app/hlt_v2_contract.py',
       'v2_client':'app/hlt_v2_client.py','v2_provider':'app/hlt_v2_provider.py'}

def block():
    sources={name:(ROOT/path).read_text(encoding='utf-8') for name,path in NAMES.items()}
    return START+'HLT_SOURCES = '+json.dumps(sources,ensure_ascii=False,separators=(',',':'))+'\n'+END

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    p=ROOT/'app/integrated_ui.py'
    raw=p.read_text(encoding='utf-8')
    expected=block()
    if START in raw:
        before,tail=raw.split(START,1);_,after=tail.split(END,1)
        updated=before+expected+after
    else:
        updated=raw.replace('def chat_provider(chat):',expected+"""
def hlt_modules():
    # Signed/pinned application source only. No sys.path installation or model code.
    import types
    modules={}
    for name,source in HLT_SOURCES.items():
        module=types.ModuleType('app._bundled_hlt_'+name)
        exec(compile(source,'<reviewed-hlt/'+name+'>','exec'),module.__dict__)
        modules[name]=module
    return modules

def chat_provider(chat):""",1)
    if args.check:
        if raw!=updated:raise SystemExit('HLT bundle differs from reviewed source')
        print('HLT reviewed sources match the existing updater target')
    else:p.write_text(updated,encoding='utf-8',newline='')

if __name__=='__main__':main()
