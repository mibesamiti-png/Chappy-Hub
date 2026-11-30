"""Run the unchanged Lab release against its isolated artificial data root."""
import hashlib, importlib.machinery, importlib.util, json, os, pathlib, tkinter as tk
ROOT=pathlib.Path(__file__).resolve().parent
def main():
    expected=json.loads((ROOT/'expected-release.json').read_text())['files']
    if not all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest for name,digest in expected.items()):
        raise RuntimeError('RELEASE_HASH_MISMATCH')
    if not (ROOT/'synthetic_data'/'research_store.sqlite').is_file():
        raise RuntimeError('SYNTHETIC_STORE_MISSING')
    loader=importlib.machinery.SourceFileLoader('ji01_release',str(ROOT/'START_GUI.pyw'))
    spec=importlib.util.spec_from_loader(loader.name,loader)
    release=importlib.util.module_from_spec(spec);loader.exec_module(release)
    from vault import Vault, VaultError
    class ExistingReadOnlyVault(Vault):
        def save(self,*_):raise VaultError('JI01_EXISTING_CREDENTIAL_READ_ONLY')
        def clear(self):raise VaultError('JI01_EXISTING_CREDENTIAL_READ_ONLY')
    existing=pathlib.Path(os.environ['LOCALAPPDATA'])/'CTL_Synthetic_Mailbox_v1'/'token.dpapi'
    vault=ExistingReadOnlyVault(existing)
    root=tk.Tk()
    app=release.DataDesktop(root,ROOT/'synthetic_data'/'jobs.sqlite3',vault=vault)
    root.title('Chappy Trading Lab | Runner 0.8.61 | JI-01 SYNTHETIC ONLY')
    root.mainloop()
try:
    main()
except Exception as exc:
    (ROOT/'launch-error.txt').write_text(type(exc).__name__,encoding='utf-8')
    raise
